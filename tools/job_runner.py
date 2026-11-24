#!/usr/bin/env python3
"""Run one DevConsole CLI operation independently of the HTTP server.

The runner owns the command's stdout pipe and writes it directly to the private,
durable job log. The dashboard process may exit without closing Gradle's output
pipe. A small atomic state file lets a replacement dashboard reconcile the job.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import select
import signal
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

MAX_LOG_BYTES = 4 * 1024 * 1024
TRUNCATION_MARKER = (
    b"[Earlier job output was truncated to keep this saved log within 4 MiB. "
    b"The most recent output is retained.]\n"
)
STATE_WRITE_SECONDS = 5.0
PROCESS_TREE_SCAN_SECONDS = 0.5
_REQUESTED_SIGNAL: int | None = None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _write_state(path: Path, state: dict) -> None:
    if path.is_symlink() or path.parent.is_symlink():
        raise OSError("Refusing to write job-runner state through a symlink.")
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=".job-runner-", suffix=".tmp", dir=str(path.parent)
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(state, stream, ensure_ascii=True, separators=(",", ":"))
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
        os.chmod(path, 0o600)
    except Exception:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _append_bounded(log, chunk: bytes) -> None:
    if not chunk:
        return
    log.seek(0, os.SEEK_END)
    current_size = log.tell()
    if current_size + len(chunk) <= MAX_LOG_BYTES:
        log.write(chunk)
        log.flush()
        return

    marker = TRUNCATION_MARKER
    keep_bytes = MAX_LOG_BYTES - len(marker)
    keep_from_log = max(0, keep_bytes - len(chunk))
    log.seek(max(0, current_size - keep_from_log))
    previous_tail = log.read(keep_from_log) if keep_from_log else b""
    tail = (previous_tail + chunk)[-keep_bytes:]
    first_newline = tail.find(b"\n")
    # Drop a partial leading line only when complete content follows it.
    # If the only newline is the final byte, preserve that last output line.
    if 0 <= first_newline < len(tail) - 1:
        tail = tail[first_newline + 1:]
    log.seek(0)
    log.truncate(0)
    log.write(marker)
    log.write(tail[-keep_bytes:])
    log.flush()



def _capture_process_tree(root_pid: int) -> dict:
    """Record descendant PIDs and identify Gradle JVMs without persisting argv or secrets."""
    pending = [root_pid]
    seen: set[int] = set()
    processes = []
    gradle_pids = []
    while pending and len(seen) < 64:
        pid = pending.pop(0)
        if pid in seen or pid <= 1:
            continue
        seen.add(pid)
        proc = Path(f"/proc/{pid}")
        try:
            raw = (proc / "cmdline").read_bytes().split(b"\0")
            arguments = [item.decode("utf-8", "replace") for item in raw if item]
            name = Path(arguments[0]).name if arguments else ""
        except OSError:
            arguments = []
            name = ""
        if not name:
            try:
                name = (proc / "comm").read_text(encoding="utf-8").strip()[:80]
            except OSError:
                name = "unavailable"
        marker_text = " ".join(arguments[1:])[:8192]
        is_gradle = (
            name.lower() in ("gradle", "gradlew")
            or "org.gradle.launcher.daemon.bootstrap.GradleDaemon" in marker_text
            or "org.gradle.wrapper.GradleWrapperMain" in marker_text
            or "org.gradle.launcher.GradleMain" in marker_text
        )
        state = "unknown"
        try:
            for line in (proc / "status").read_text(encoding="ascii").splitlines():
                key, _, value = line.partition(":")
                if key == "State":
                    state = value.strip()[:40]
                    break
        except OSError:
            state = "unavailable"
        processes.append({
            "pid": pid,
            "name": name[:80],
            "state": state,
            "role": "gradle" if is_gradle else ("cli" if pid == root_pid else "child"),
        })
        if is_gradle:
            gradle_pids.append(pid)
        try:
            children = (proc / "task" / str(pid) / "children").read_text(encoding="ascii").split()
            pending.extend(int(value) for value in children if value.isdigit())
        except (OSError, ValueError):
            pass
    return {"process_tree": processes, "gradle_pids": gradle_pids}



def _request_shutdown(received_signal: int, _frame: object) -> None:
    global _REQUESTED_SIGNAL
    _REQUESTED_SIGNAL = received_signal


def _load_spec(path: Path) -> dict:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 128 * 1024:
        raise ValueError("Job-runner launch specification is missing or unsafe.")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("Job-runner launch specification must be an object.")
    job_id = str(value.get("job_id", ""))
    if not re.fullmatch(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", job_id):
        raise ValueError("Invalid job ID in job-runner launch specification.")
    command = value.get("command")
    if not isinstance(command, list) or not command or len(command) > 64 or any(
        not isinstance(item, str) or not item or len(item) > 8192 for item in command
    ):
        raise ValueError("Invalid command in job-runner launch specification.")
    state_root = Path(str(value.get("state_root", ""))).resolve()
    state_path = Path(str(value.get("state_file", "")))
    log_path = Path(str(value.get("log_file", "")))
    expected_state = state_root / "job-runners" / (job_id + ".json")
    expected_log = state_root / "logs" / ("dashboard-" + job_id + ".log")
    if state_path != expected_state or log_path != expected_log:
        raise ValueError("Job-runner paths do not match the expected private state locations.")
    if state_root.is_symlink() or (state_root / "job-runners").is_symlink() or (state_root / "logs").is_symlink():
        raise ValueError("Refusing to use a symlinked DevConsole state directory.")
    cwd = str(value.get("cwd") or "")
    if not cwd or not Path(cwd).is_absolute() or not Path(cwd).is_dir():
        raise ValueError("The job working directory is unavailable.")
    return {
        "job_id": job_id,
        "command": command,
        "cwd": cwd,
        "state_root": state_root,
        "state_file": state_path,
        "log_file": log_path,
    }


def run(spec_path: Path) -> int:
    spec = _load_spec(spec_path)
    try:
        spec_path.unlink()
    except OSError:
        # The directory is private and the file is mode 0600. A cleanup failure
        # is recorded below but must not discard the already-read operation.
        pass

    state_path: Path = spec["state_file"]
    log_path: Path = spec["log_file"]
    state_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(state_path.parent, 0o700)
    os.chmod(log_path.parent, 0o700)
    if state_path.is_symlink() or log_path.is_symlink():
        raise OSError("Refusing to use a symlinked job-runner state or log file.")

    state = {
        "schema": 1,
        "job_id": spec["job_id"],
        "status": "starting",
        "runner_pid": os.getpid(),
        "process_group_id": os.getpgrp(),
        "child_pid": None,
        "gradle_pids": [],
        "process_tree": [],
        "started_at": _now(),
        "heartbeat_at": _now(),
        "last_output_at": None,
        "finished_at": None,
        "exit_code": None,
        "exit_signal": None,
        "error_type": "",
    }
    _write_state(state_path, state)
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, _request_shutdown)

    child: subprocess.Popen | None = None
    try:
        with log_path.open("a+b", buffering=0) as log:
            os.chmod(log_path, 0o600)
            child = subprocess.Popen(
                spec["command"],
                cwd=spec["cwd"],
                env=os.environ.copy(),
                stdin=None,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                bufsize=0,
                close_fds=True,
            )
            state["status"] = "running"
            state["child_pid"] = child.pid
            state["process_group_id"] = os.getpgid(child.pid)
            state.update(_capture_process_tree(child.pid))
            state["heartbeat_at"] = _now()
            _write_state(state_path, state)
            assert child.stdout is not None
            last_state_write = time.monotonic()
            last_process_scan = last_state_write
            while True:
                readable, _, _ = select.select([child.stdout], [], [], PROCESS_TREE_SCAN_SECONDS)
                chunk = os.read(child.stdout.fileno(), 64 * 1024) if readable else b""
                if chunk:
                    _append_bounded(log, chunk)
                    state["last_output_at"] = _now()
                return_code = child.poll()
                now_mono = time.monotonic()

                if now_mono - last_process_scan >= PROCESS_TREE_SCAN_SECONDS:
                    process_snapshot = _capture_process_tree(child.pid)
                    last_process_scan = now_mono
                    previous_identity = tuple(
                        (item.get("pid"), item.get("name"), item.get("role"))
                        for item in state.get("process_tree", [])
                        if isinstance(item, dict)
                    )
                    current_identity = tuple(
                        (item.get("pid"), item.get("name"), item.get("role"))
                        for item in process_snapshot.get("process_tree", [])
                        if isinstance(item, dict)
                    )
                    if current_identity != previous_identity:
                        state.update(process_snapshot)
                        state["heartbeat_at"] = _now()
                        state["signal_received"] = (
                            signal.Signals(_REQUESTED_SIGNAL).name if _REQUESTED_SIGNAL else None
                        )
                        _write_state(state_path, state)
                        last_state_write = now_mono

                if now_mono - last_state_write >= STATE_WRITE_SECONDS:
                    state.update(_capture_process_tree(child.pid))
                    state["heartbeat_at"] = _now()
                    state["signal_received"] = (
                        signal.Signals(_REQUESTED_SIGNAL).name if _REQUESTED_SIGNAL else None
                    )
                    _write_state(state_path, state)
                    last_state_write = now_mono
                if return_code is not None and readable and not chunk:
                    # read1() returned EOF after the child closed its pipe.
                    break
            child.stdout.close()
            return_code = child.wait()
            state["exit_code"] = int(return_code)
            state["exit_signal"] = (
                signal.Signals(-return_code).name if return_code < 0 else None
            )
            state["status"] = "completed" if return_code == 0 else "failed"
            state["finished_at"] = _now()
            state["heartbeat_at"] = state["finished_at"]
            _write_state(state_path, state)
            return int(return_code)
    except BaseException as exc:
        state["error_type"] = type(exc).__name__
        state["status"] = "failed"
        if child is not None and child.poll() is None:
            try:
                child.terminate()
                child.wait(timeout=3)
            except Exception:
                try:
                    child.kill()
                    child.wait(timeout=2)
                except Exception:
                    pass
        if child is not None and child.returncode is not None:
            state["exit_code"] = int(child.returncode)
        state["finished_at"] = _now()
        state["heartbeat_at"] = state["finished_at"]
        try:
            with log_path.open("ab", buffering=0) as log:
                _append_bounded(log, (
                    "\nDevConsole job runner failed: " + type(exc).__name__ + "\n"
                ).encode("utf-8"))
            _write_state(state_path, state)
        except OSError:
            pass
        return int(state["exit_code"] if state["exit_code"] is not None else 127)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec", required=True)
    args = parser.parse_args()
    try:
        return run(Path(args.spec))
    except Exception as exc:
        print(
            "DevConsole job runner could not start: " + type(exc).__name__,
            file=sys.stderr,
            flush=True,
        )
        return 127


if __name__ == "__main__":
    raise SystemExit(main())
