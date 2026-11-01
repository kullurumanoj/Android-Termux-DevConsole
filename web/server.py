#!/usr/bin/env python3
"""Loopback-only mobile dashboard for Android Termux DevConsole."""
from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import uuid
from collections import deque
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from update_support import UpdateError, apply_update, check_for_updates, read_install_state

ROOT = Path(__file__).resolve().parent
HTML_PATH = ROOT / "index.html"
TOKEN = secrets.token_urlsafe(32)
JOBS: dict[str, dict] = {}
JOBS_LOCK = threading.Lock()
ALLOWED_ACTIONS = {
    "status", "sync", "build", "validate", "release", "signmode",
    "localkey", "ghsecrets", "ghstatus", "install", "installrelease",
    "sshtest", "remotessh", "profile",
}
MAX_BODY = 32 * 1024
MAX_OUTPUT_LINES = 160


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def parse_profile(config_root: Path) -> dict:
    profiles = config_root / "profiles"
    active_file = config_root / "active-profile"
    candidate: Path | None = None
    try:
        selected = active_file.read_text(encoding="utf-8").strip()
        p = Path(selected).resolve()
        if p.parent == profiles.resolve() and p.suffix == ".conf" and p.is_file():
            candidate = p
    except OSError:
        pass
    if candidate is None:
        try:
            candidate = sorted(profiles.glob("*.conf"))[0]
        except (OSError, IndexError):
            candidate = None

    values: dict[str, str] = {}
    if candidate:
        try:
            for line in candidate.read_text(encoding="utf-8").splitlines():
                m = re.match(r'^([A-Z][A-Z0-9_]*)="(.*)"\s*$', line)
                if m:
                    values[m.group(1)] = m.group(2)
        except OSError:
            pass
        slug = candidate.stem
        state = config_root / "signing" / f"{slug}.conf"
        try:
            for line in state.read_text(encoding="utf-8").splitlines():
                m = re.match(r'^SIGNING_MODE=(?:"([^"]+)"|([^\s]+))', line)
                if m:
                    values["SIGNING_MODE"] = m.group(1) or m.group(2)
        except OSError:
            pass
    profile_options = []
    try:
        for entry in sorted(profiles.glob("*.conf")):
            label = entry.stem
            try:
                for line in entry.read_text(encoding="utf-8").splitlines():
                    match = re.match(r'^PROFILE_NAME="(.*)"\s*$', line)
                    if match:
                        label = match.group(1)
                        break
            except OSError:
                pass
            profile_options.append({"slug": entry.stem, "name": label, "active": bool(candidate and entry.resolve() == candidate.resolve())})
    except OSError:
        pass
    return {
        "name": values.get("PROFILE_NAME", candidate.stem if candidate else "No project profile"),
        "profiles": profile_options,
        "branch": values.get("TARGET_BRANCH", "Not configured"),
        "repo": values.get("GITHUB_REPO", "Not configured"),
        "signing_mode": values.get("SIGNING_MODE", "unsigned"),
        "project_dir": values.get("PROJECT_DIR", ""),
        "profile_file": str(candidate) if candidate else "",
    }


class DevConsoleServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class Handler(BaseHTTPRequestHandler):
    server_version = "AndroidDevConsole/2.0"

    def log_message(self, *_args):
        # Request URLs and bodies are deliberately not written to logs.
        return

    def _send(self, status: int, payload: bytes, content_type: str, extra: dict | None = None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:")
        if extra:
            for key, value in extra.items():
                self.send_header(key, value)
        self.end_headers()
        self.wfile.write(payload)

    def _json(self, status: int, obj: dict):
        self._send(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _authorized(self) -> bool:
        if self.client_address[0] not in ("127.0.0.1", "::1"):
            return False
        host = self.headers.get("Host", "")
        if host not in (f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}", f"[::1]:{self.server.server_port}"):
            return False
        origin = self.headers.get("Origin")
        if origin and origin not in (f"http://127.0.0.1:{self.server.server_port}", f"http://localhost:{self.server.server_port}"):
            return False
        return secrets.compare_digest(self.headers.get("X-DevConsole-Token", ""), TOKEN)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/api/health":
            self._json(200, {"ok": True, "app": "Android Termux DevConsole"})
            return
        if path == "/":
            try:
                html = HTML_PATH.read_text(encoding="utf-8").replace("__DEVCONSOLE_TOKEN__", TOKEN)
            except OSError:
                self._json(500, {"error": "Dashboard assets are missing. Run install.sh again."})
                return
            self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
            return
        if path.startswith("/api/") and not self._authorized():
            self._json(403, {"error": "Local dashboard authorization failed. Reopen it from Termux."})
            return
        if path == "/api/state":
            self._json(200, {"profile": parse_profile(self.server.config_root), "port": self.server.server_port})
            return
        if path == "/api/update-check":
            try:
                data = check_for_updates(self.server.config_root / "install-state")
                self._json(200, {"ok": True, **data})
            except UpdateError as exc:
                self._json(200, {"ok": False, "error": str(exc)})
            return
        if path == "/api/jobs":
            with JOBS_LOCK:
                jobs = [self._public_job(v) for v in list(JOBS.values())[-12:]]
            self._json(200, {"jobs": jobs})
            return
        match = re.fullmatch(r"/api/jobs/([a-f0-9-]{36})", path)
        if match:
            with JOBS_LOCK:
                job = JOBS.get(match.group(1))
                if not job:
                    self._json(404, {"error": "Job not found"})
                    return
                self._json(200, {"job": self._public_job(job, include_output=True)})
            return
        self._json(404, {"error": "Not found"})

    @staticmethod
    def _public_job(job: dict, include_output: bool = False) -> dict:
        data = {k: job[k] for k in ("id", "action", "status", "started_at", "finished_at", "exit_code", "log_file") if k in job}
        if include_output:
            data["output"] = "".join(job.get("output", []))
        else:
            data["tail"] = "".join(list(job.get("output", []))[-8:])
        return data

    def do_POST(self):
        path = urlparse(self.path).path
        if not self._authorized():
            self._json(403, {"error": "Local dashboard authorization failed. Reload the page."})
            return
        if path == "/api/update":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0 or length > 4096:
                    self._json(400, {"error": "Invalid update request"})
                    return
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
            except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
                self._json(400, {"error": "Invalid update request"})
                return
            commit_sha = payload.get("commit_sha", "")
            if not isinstance(commit_sha, str) or not re.fullmatch(r"[0-9a-f]{40}", commit_sha):
                self._json(400, {"error": "Check for updates again before applying."})
                return
            job_id = str(uuid.uuid4())
            log_dir = self.server.state_root / "logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            log_file = log_dir / f"dashboard-{job_id}.log"
            job = {"id": job_id, "action": "self-update", "status": "queued", "started_at": now_iso(), "finished_at": None, "exit_code": None, "log_file": str(log_file), "output": deque(maxlen=MAX_OUTPUT_LINES)}
            with JOBS_LOCK:
                JOBS[job_id] = job
            worker = threading.Thread(target=self._run_self_update, args=(job_id, commit_sha), daemon=True)
            worker.start()
            self._json(202, {"job_id": job_id})
            return
        if path != "/api/action":
            self._json(404, {"error": "Not found"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > MAX_BODY:
                self._json(413, {"error": "Request is empty or too large"})
                return
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
            self._json(400, {"error": "Invalid request"})
            return

        action = payload.get("action")
        inputs = payload.get("inputs", [])
        if action not in ALLOWED_ACTIONS:
            self._json(400, {"error": "Unsupported action"})
            return
        if not isinstance(inputs, list) or len(inputs) > 8 or any(not isinstance(x, str) or len(x) > 4096 or "\n" in x or "\r" in x for x in inputs):
            self._json(400, {"error": "Invalid action input"})
            return
        if action == "localkey" and (len(inputs) != 3 or not inputs[0].strip() or not inputs[1].strip() or not inputs[2]):
            self._json(400, {"error": "Enter the keystore path, alias and password."})
            return
        if action == "ghsecrets" and (len(inputs) != 3 or any(not x for x in inputs)):
            self._json(400, {"error": "Enter all three signing secret values. The keystore must already be configured locally."})
            return
        if action == "signmode" and (len(inputs) != 1 or inputs[0] not in ("local", "github", "unsigned")):
            self._json(400, {"error": "Select a valid signing mode."})
            return
        if action == "profile" and (len(inputs) != 1 or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", inputs[0])):
            self._json(400, {"error": "Select a valid project profile."})
            return

        job_id = str(uuid.uuid4())
        state_dir = self.server.state_root
        log_dir = state_dir / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_file = log_dir / f"dashboard-{job_id}.log"
        job = {
            "id": job_id,
            "action": action,
            "status": "queued",
            "started_at": now_iso(),
            "finished_at": None,
            "exit_code": None,
            "log_file": str(log_file),
            "output": deque(maxlen=MAX_OUTPUT_LINES),
        }
        with JOBS_LOCK:
            JOBS[job_id] = job
            while len(JOBS) > 20:
                oldest = next(iter(JOBS))
                if JOBS[oldest]["status"] in ("queued", "running"):
                    break
                JOBS.pop(oldest, None)

        confirmed = bool(payload.get("confirmed", False))
        # Inputs such as passwords are passed through stdin only. They are never
        # included in argv, process titles, output, or persistent state.
        input_blob = "".join(value + "\n" for value in inputs)
        worker = threading.Thread(target=self._run_job, args=(job_id, action, input_blob, confirmed), daemon=True)
        worker.start()
        self._json(202, {"job_id": job_id})

    def _run_self_update(self, job_id: str, commit_sha: str):
        with JOBS_LOCK:
            job = JOBS[job_id]
            job["status"] = "running"
        try:
            with open(job["log_file"], "w", encoding="utf-8") as log:
                os.chmod(job["log_file"], 0o600)
                def write_line(message: str):
                    line = message.rstrip("\n") + "\n"
                    log.write(line)
                    log.flush()
                    with JOBS_LOCK:
                        job["output"].append(line)
                state = read_install_state(self.server.config_root / "install-state")
                result = apply_update(
                    Path(self.server.cli_path), Path(__file__).resolve(), HTML_PATH,
                    Path(__file__).with_name("update_support.py"), self.server.config_root / "install-state", state["UPDATE_BRANCH"],
                    commit_sha, write_line,
                )
            with JOBS_LOCK:
                job["exit_code"] = 0
                job["status"] = "completed"
                job["finished_at"] = now_iso()
                job["updated_sha"] = result["commit_sha"]
            # Replace the running server process with the newly installed Python server.
            threading.Timer(2.0, self._restart_server).start()
        except Exception as exc:
            message = f"DevConsole update failed: {type(exc).__name__}: {exc}\n"
            with JOBS_LOCK:
                job["output"].append(message)
                job["exit_code"] = 1
                job["status"] = "failed"
                job["finished_at"] = now_iso()

    @staticmethod
    def _restart_server():
        os.execv(sys.executable, [sys.executable, *sys.argv])

    def _run_job(self, job_id: str, action: str, input_blob: str, confirmed: bool):
        with JOBS_LOCK:
            job = JOBS[job_id]
            job["status"] = "running"
        env = os.environ.copy()
        env["ANDROID_DEVCONSOLE_NONINTERACTIVE"] = "1"
        env["ANDROID_DEVCONSOLE_CONFIRM"] = "1" if confirmed else "0"
        cli = self.server.cli_path
        try:
            with open(job["log_file"], "w", encoding="utf-8") as log:
                os.chmod(job["log_file"], 0o600)
                proc = subprocess.Popen(
                    [cli, "--web-action", action],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    cwd=str(Path.home()),
                    env=env,
                )
                assert proc.stdin is not None and proc.stdout is not None
                try:
                    if input_blob:
                        proc.stdin.write(input_blob)
                        proc.stdin.flush()
                finally:
                    proc.stdin.close()
                    input_blob = ""  # drop references to any typed secrets as early as possible
                for line in proc.stdout:
                    log.write(line)
                    log.flush()
                    with JOBS_LOCK:
                        job["output"].append(line)
                code = proc.wait()
            with JOBS_LOCK:
                job["exit_code"] = code
                job["status"] = "completed" if code == 0 else "failed"
                job["finished_at"] = now_iso()
        except Exception as exc:  # never include action inputs in exception text
            safe = f"Dashboard action failed to start: {type(exc).__name__}: {exc}\n"
            with JOBS_LOCK:
                job["output"].append(safe)
                job["status"] = "failed"
                job["exit_code"] = 127
                job["finished_at"] = now_iso()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cli", required=True)
    parser.add_argument("--config-root", required=True)
    parser.add_argument("--state-root", required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if args.host not in ("127.0.0.1", "::1"):
        raise SystemExit("Refusing to bind the dashboard to a non-loopback address.")
    if not Path(args.cli).is_file() or not os.access(args.cli, os.X_OK):
        raise SystemExit("DevConsole CLI was not found or is not executable. Run install.sh again.")
    server = DevConsoleServer((args.host, args.port), Handler)
    server.cli_path = args.cli
    server.config_root = Path(args.config_root)
    server.state_root = Path(args.state_root)
    print(f"DevConsole dashboard listening on http://127.0.0.1:{args.port}", flush=True)
    server.serve_forever(poll_interval=0.5)


if __name__ == "__main__":
    main()
