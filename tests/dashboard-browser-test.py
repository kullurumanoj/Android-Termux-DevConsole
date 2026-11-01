#!/usr/bin/env python3
"""Real Chromium smoke coverage for the Studio workflow at phone and desktop widths."""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
TOKEN = "studio-browser-test-token"
PROFILE = {
    "name": "Browser QA Project",
    "slug": "browser-qa",
    "profiles": [{"name": "Browser QA Project", "slug": "browser-qa", "active": True}],
    "repo": "example/android-app",
    "project_dir": "/tmp/android-app",
    "build_dir": "/tmp/android-app/.devconsole-worktree",
    "branch": "main",
    "source_branch": "main",
    "source_commit": "a" * 40,
    "build_head": "a" * 40,
    "build_commit": "a" * 40,
    "network_mode": "online",
    "github_release_ref": "main",
    "signing_mode": "unsigned",
    "local_keystore_configured": False,
    "local_keystore_alias": "",
    "debug_apk": {"path": "/tmp/android-app/app/build/outputs/apk/debug/app-debug.apk", "exists": True, "size": 81920},
    "release_apk": {"path": "/tmp/android-app/app/build/outputs/apk/release/app-release.apk", "exists": False},
}


class StudioHandler(BaseHTTPRequestHandler):
    jobs: dict[str, dict] = {}
    history: list[dict] = []

    def log_message(self, _fmt, *_args):
        return

    def send_payload(self, status: int, payload, content_type: str = "application/json; charset=utf-8"):
        raw = payload if isinstance(payload, bytes) else (
            payload.encode("utf-8") if isinstance(payload, str) else json.dumps(payload).encode("utf-8")
        )
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def authorized(self) -> bool:
        return self.headers.get("X-DevConsole-Token") == TOKEN

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            page = (WEB / "index.html").read_text(encoding="utf-8").replace("__DEVCONSOLE_TOKEN__", TOKEN)
            return self.send_payload(200, page, "text/html; charset=utf-8")
        static = {
            "/offline.html": (ROOT / "web" / "offline.html", "text/html; charset=utf-8"),
            "/sw.js": (WEB / "sw.js", "application/javascript; charset=utf-8"),
            "/manifest.webmanifest": (WEB / "manifest.webmanifest", "application/manifest+json; charset=utf-8"),
            "/app-icon.svg": (WEB / "app-icon.svg", "image/svg+xml; charset=utf-8"),
        }
        if path in static:
            file_path, mime = static[path]
            return self.send_payload(200, file_path.read_bytes(), mime)
        if path.startswith("/api/") and not self.authorized():
            return self.send_payload(403, {"error": "Unauthorized"})
        if path == "/api/health":
            return self.send_payload(200, {"ok": True, "app": "DevConsole Studio"})
        if path == "/api/state":
            return self.send_payload(200, {"profile": PROFILE, "port": self.server.server_port})
        if path == "/api/device-readiness":
            return self.send_payload(200, {
                "termux_open_available": True, "termux_reload_available": True,
                "allow_external_apps": False, "downloads_ready": True,
                "java_available": True, "keytool_available": True,
                "git_available": True, "ssh_available": True, "gh_available": True,
            })
        if path == "/api/update-check":
            return self.send_payload(200, {"ok": True, "update_available": False,
                                           "installed_short": "browser", "latest_short": "browser", "branch": "test"})
        if path == "/api/branches":
            return self.send_payload(200, {"current_branch": "main", "branches": [
                {"name": "main", "remote": True, "last_commit_at": 1793500000, "sha": "a" * 40}
            ]})
        if path == "/api/jobs":
            return self.send_payload(200, {"jobs": list(self.jobs.values())})
        if path == "/api/history":
            return self.send_payload(200, {"jobs": list(reversed(self.history)), "retained": len(self.history)})
        if path == "/api/history/build-browser-1/artifacts/0":
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Disposition", 'attachment; filename="app-debug.apk"')
            self.send_header("Content-Length", "12")
            self.end_headers()
            self.wfile.write(b"browser-test")
            return
        if path.startswith("/api/jobs/"):
            tail = path[len("/api/jobs/"):]
            job_id, _, suffix = tail.partition("/")
            if suffix == "log":
                job = self.jobs.get(job_id)
                if not job:
                    return self.send_payload(404, {"error": "Job not found"})
                return self.send_payload(200, job.get("output", ""), "text/plain; charset=utf-8")
            job = self.jobs.get(job_id)
            if not job:
                return self.send_payload(404, {"error": "Job not found"})
            return self.send_payload(200, {"job": job})
        return self.send_payload(404, {"error": "Not found"})

    def do_POST(self):
        path = urlparse(self.path).path
        if not self.authorized():
            return self.send_payload(403, {"error": "Unauthorized"})
        size = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(size).decode("utf-8")) if size else {}
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())
        if path == "/api/branches/sync":
            job = {"id": "sync-browser-1", "action": "branch-sync", "label": "Prepare main",
                   "status": "completed", "started_at": stamp, "finished_at": stamp, "exit_code": 0,
                   "current_task": "Prepared", "last_output_at": stamp, "elapsed_seconds": 1,
                   "output": "Prepared isolated worktree at main."}
            self.jobs[job["id"]] = job
            return self.send_payload(200, {"job_id": job["id"]})
        if path == "/api/build":
            job = {"id": "build-browser-1", "action": "local-build", "label": "Local Online: build",
                   "status": "completed", "started_at": stamp, "finished_at": stamp, "exit_code": 0,
                   "current_task": "Build completed", "last_output_at": stamp, "elapsed_seconds": 7,
                   "mode": "online", "profile_name": PROFILE["name"], "branch": "main", "commit": "a" * 40,
                   "artifacts": [{"label": "Debug APK", "filename": "app-debug.apk",
                                  "relative_path": "app/build/outputs/apk/debug/app-debug.apk", "size_bytes": 81920}],
                   "output": "BUILD SUCCESSFUL\nQA_ARTIFACT app-debug.apk"}
            self.jobs[job["id"]] = job
            self.history.append(job)
            return self.send_payload(200, {"job_id": job["id"]})
        if path == "/api/history/clear":
            count = len(self.history)
            self.history.clear()
            return self.send_payload(200, {"cleared": count, "message": "History records cleared."})
        if path == "/api/action":
            action = body.get("action", "")
            job = {"id": "copy-browser-1", "action": action, "label": "Copy Debug APK",
                   "status": "completed", "started_at": stamp, "finished_at": stamp, "exit_code": 0,
                   "current_task": "Copied", "last_output_at": stamp, "elapsed_seconds": 1,
                   "output": "APK_COPY_PATH=/sdcard/Download/example-1.2.3.apk"}
            self.jobs[job["id"]] = job
            return self.send_payload(202, {"job_id": job["id"]})
        return self.send_payload(404, {"error": "Not found"})


def main():
    StudioHandler.jobs = {}
    StudioHandler.history = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), StudioHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    artifacts = ROOT / "artifacts"
    artifacts.mkdir(exist_ok=True)
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            mobile = browser.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=1)
            mobile.goto(base, wait_until="networkidle")
            expect(mobile.locator("#projectSummary .card-title")).to_have_text("Browser QA Project")
            mobile.emulate_media(color_scheme="light")
            theme = mobile.locator("#themeSelect")
            expect(theme.locator("option")).to_have_count(3)
            expect(theme.locator("option").nth(0)).to_have_text("System")
            theme.select_option("dark")
            assert mobile.locator("html").get_attribute("data-theme") == "dark"
            assert mobile.evaluate("localStorage.getItem('devconsole.colorTheme')") == "dark"
            mobile.screenshot(path=str(artifacts / "studio-mobile-dark.png"), full_page=True)
            theme.select_option("system")
            assert mobile.locator("html").get_attribute("data-theme") == "light"
            assert mobile.evaluate("localStorage.getItem('devconsole.colorTheme')") == "system"
            theme.select_option("light")
            assert mobile.locator("html").get_attribute("data-theme") == "light"
            expect(mobile.locator("#historyList")).to_contain_text("No saved builds yet")
            skip_link = mobile.locator(".skip-link")
            initial_skip_box = skip_link.bounding_box()
            assert initial_skip_box and initial_skip_box["x"] < -1000, "skip link should start off-canvas"
            mobile.keyboard.press("Tab")
            expect(skip_link).to_be_focused()
            focused_skip_box = skip_link.bounding_box()
            assert focused_skip_box and focused_skip_box["x"] >= 0, "keyboard focus should reveal the skip link"
            mobile.keyboard.press("Tab")
            next_skip_box = skip_link.bounding_box()
            assert next_skip_box and next_skip_box["x"] < -1000, "skip link should hide after focus advances"
            expect(mobile.locator("#deviceSetupCard")).to_contain_text("APK export to Android Downloads is ready")
            mobile.locator("#enableTermuxFileSharing").click()
            expect(mobile.locator("#confirmDialog")).to_be_visible()
            expect(mobile.locator("#confirmMessage")).to_contain_text("RUN_COMMAND permission")
            mobile.locator("#confirmDialog button[value='cancel']").click()
            mobile.screenshot(path=str(artifacts / "studio-mobile.png"), full_page=True)
            assert mobile.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "mobile viewport overflows horizontally"
            assert mobile.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--accent').trim()") == "#147968"
            assert mobile.locator("svg.icon use").count() >= 12

            mobile.locator("#continue1").click()
            expect(mobile.locator("#step2")).to_be_visible()
            expect(mobile.locator("#branchList .branch-item")).to_have_count(1)
            mobile.locator("#branchList .branch-item").first.click()
            mobile.locator("#continue2").click()
            expect(mobile.locator("#step3")).to_be_visible()
            mobile.locator("#syncSource").click()
            expect(mobile.locator("#continue3")).to_be_enabled(timeout=5000)
            mobile.locator("#continue3").click()
            expect(mobile.locator("#step4")).to_be_visible()
            mobile.locator("#continue4").click()
            expect(mobile.locator("#step5")).to_be_visible()
            mobile.locator("#startBuild").click()
            expect(mobile.locator("#progressStatus")).to_have_text("completed", timeout=8000)
            expect(mobile.locator("#continue5")).to_be_enabled()
            mobile.locator("#continue5").click()
            expect(mobile.locator("#resultHeading")).to_have_text("Build completed")
            mobile.locator("#copyDebug").click()
            expect(mobile.locator("#installFeedback")).to_contain_text("copied to Android Downloads")
            mobile.locator("#newWorkflow").click()
            expect(mobile.locator("#historyList")).to_contain_text("Local Online: build")
            expect(mobile.locator("#historyList")).to_contain_text("app-debug.apk")
            expect(mobile.locator("#historyList button", has_text="Download")).to_be_visible()
            with mobile.expect_download(timeout=5000) as download_info:
                mobile.locator("#historyList button", has_text="Download").click()
            download = download_info.value
            assert download.suggested_filename == "app-debug.apk"
            assert mobile.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "mobile workflow overflows horizontally"

            desktop = browser.new_page(viewport={"width": 1365, "height": 900}, device_scale_factor=1)
            desktop.goto(base, wait_until="networkidle")
            expect(desktop.locator("#projectSummary .card-title")).to_have_text("Browser QA Project")
            desktop.screenshot(path=str(artifacts / "studio-desktop.png"), full_page=True)
            assert desktop.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "desktop viewport overflows horizontally"
            assert desktop.locator(".stepmark").count() == 6
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


if __name__ == "__main__":
    main()
