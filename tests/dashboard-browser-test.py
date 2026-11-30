#!/usr/bin/env python3
"""Real Chromium smoke coverage for the Studio workflow at phone and desktop widths."""
from __future__ import annotations

import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
TOKEN = "studio-browser-test-token"
PROFILE = {
    "name": "Browser QA Project",
    "slug": "browser-qa",
    "profiles": [{"name": "Browser QA Project", "slug": "browser-qa", "active": True}, {"name": "Second Project", "slug": "second-project", "active": False}],
    "repo": "example/android-app",
    "project_dir": "/tmp/android-app",
    "build_dir": "/tmp/android-app/.devconsole-worktree",
    "branch": "main",
    "source_branch": "main",
    "source_commit": "a" * 40,
    "build_head": "a" * 40,
    "build_commit": "a" * 40,
    "last_sync_at": "",
    "last_sync_branch": "",
    "network_mode": "online",
    "gradle_tasks": {"build": ":app:assembleDebug", "validate": ":app:testDebugUnitTest :app:lintDebug", "release": ":app:assembleRelease"},
    "github_release_ref": "production",
    "signing_mode": "unsigned",
    "local_keystore_configured": False,
    "local_keystore_alias": "",
    "debug_apk": {"path": "/tmp/android-app/app/build/outputs/apk/debug/app-debug.apk", "exists": True, "size": 81920},
    "release_apk": {"path": "/tmp/android-app/app/build/outputs/apk/release/app-release.apk", "exists": False},
    "release_aab": {"path": "/tmp/android-app/app/build/outputs/bundle/release/app-release.aab", "exists": True, "size": 90112},
}


class StudioHandler(BaseHTTPRequestHandler):
    jobs: dict[str, dict] = {}
    history: list[dict] = []
    last_update_request: dict = {}
    job_poll_sequences: dict[str, list[str]] = {}

    def log_message(self, _fmt, *_args):
        return

    def send_payload(self, status: int, payload, content_type: str = "application/json; charset=utf-8",
                     cache_control: str = "no-store"):
        raw = payload if isinstance(payload, bytes) else (
            payload.encode("utf-8") if isinstance(payload, str) else json.dumps(payload).encode("utf-8")
        )
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", cache_control)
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
            # Studio's production dashboard is split into external assets. The browser
            # fixture must serve the same files or Chromium silently renders raw HTML.
            "/studio.css": (WEB / "studio.css", "text/css; charset=utf-8"),
            "/studio.js": (WEB / "studio.js", "application/javascript; charset=utf-8"),
            "/offline.html": (ROOT / "web" / "offline.html", "text/html; charset=utf-8"),
            "/sw.js": (WEB / "sw.js", "application/javascript; charset=utf-8"),
            "/manifest.webmanifest": (WEB / "manifest.webmanifest", "application/manifest+json; charset=utf-8"),
            "/app-icon.svg": (WEB / "app-icon.svg", "image/svg+xml; charset=utf-8"),
        }
        if path in static:
            file_path, mime = static[path]
            cache_control = "public, max-age=86400" if path == "/app-icon.svg" else "no-cache"
            return self.send_payload(200, file_path.read_bytes(), mime, cache_control)
        if path == "/api/health":
            return self.send_payload(200, {
                "ok": True, "app": "DevConsole Studio", "api_version": 3,
                "capabilities": ["project_profile_removal", "configurable_project_concurrency",
                                 "operation_scoped_locking", "queued_job_admission",
                                 "client_diagnostics", "diagnostics_bundle"],
                "active_project_jobs": 0,
            })
        if path.startswith("/api/") and not self.authorized():
            return self.send_payload(403, {"error": "Unauthorized"})
        if path == "/api/state":
            delay = float(getattr(self.server, "next_state_delay", 0) or 0)
            if delay:
                self.server.next_state_delay = 0
                time.sleep(delay)
            requested = parse_qs(urlparse(self.path).query).get("profile", [""])[0]
            removed = getattr(self.server, "removed_projects", set())
            visible_profiles = [item for item in PROFILE["profiles"] if item["slug"] not in removed]
            if requested == "second-project" and requested not in removed:
                selected_profile = {
                    **PROFILE,
                    "name": "Second Project",
                    "slug": "second-project",
                    "repo": "example/second-app",
                    "project_dir": "/tmp/second-app",
                    "build_dir": "/tmp/second-app/.devconsole-worktree",
                    "profiles": visible_profiles,
                }
            else:
                selected_profile = {**PROFILE, "profiles": visible_profiles}
            return self.send_payload(200, {"profile": selected_profile, "port": self.server.server_port})
        if path == "/api/settings":
            return self.send_payload(200, {
                "max_concurrent_project_jobs": self.server.concurrency_limit,
                "default_max_concurrent_project_jobs": 5,
                "minimum_max_concurrent_project_jobs": 1,
                "maximum_max_concurrent_project_jobs": 10,
                "active_project_jobs": 0,
            })
        if path == "/api/device-readiness":
            return self.send_payload(200, {
                "termux_open_available": True, "termux_reload_available": True,
                "allow_external_apps": False, "downloads_ready": True,
                "java_available": True, "keytool_available": True,
                "git_available": True, "ssh_available": True, "gh_available": True,
            })
        if path == "/api/jdk":
            return self.send_payload(200, {
                "ok": True,
                "project": {
                    "gradle_version": "8.5.0", "agp_version": None,
                    "minimum_java": 17, "requirements": [],
                },
                "selected": {
                    "home": "/opt/test-jdk-17", "version": "17.0.1", "major": 17,
                    "healthy": True, "compatible": True,
                },
                "candidates": [{
                    "home": "/opt/test-jdk-17", "version": "17.0.1", "major": 17,
                    "healthy": True, "compatible": True,
                }],
                "warnings": [],
            })
        if path == "/api/update-branches":
            self.server.update_branch_list_calls += 1
            if self.server.update_branch_error:
                return self.send_payload(200, {"ok": False, "error": self.server.update_branch_error})
            return self.send_payload(200, {"ok": True, "installed_branch": "main",
                                           "branches": list(self.server.update_source_branches)})
        if path == "/api/update-check":
            selected = parse_qs(urlparse(self.path).query).get("branch", ["main"])[0]
            self.server.last_checked_update_branch = selected
            switching = selected != "main"
            return self.send_payload(200, {
                "ok": True, "update_available": switching, "branch_switch": switching,
                "installed_branch": "main", "branch": selected,
                "installed_sha": "a" * 40, "latest_sha": ("d" if switching else "a") * 40,
                "installed_short": "aaaaaaa", "latest_short": "ddddddd" if switching else "aaaaaaa",
            })
        if path == "/api/workflows":
            return self.send_payload(200, {"available": True, "workflows": [
                {"name": "Test workflow", "path": ".github/workflows/build.yml"},
                {"name": "Nightly", "path": ".github/workflows/nightly.yml"},
                {"name": "Release QA", "path": ".github/workflows/release-qa.yml"},
                {"name": "Lint", "path": ".github/workflows/lint.yml"},
                {"name": "Unit tests", "path": ".github/workflows/unit-tests.yml"},
                {"name": "Instrumented tests", "path": ".github/workflows/instrumented.yml"},
                {"name": "Snapshot checks", "path": ".github/workflows/snapshot.yml"},
                {"name": "Performance", "path": ".github/workflows/performance.yml"},
            ]})
        if path == "/api/branches":
            return self.send_payload(200, {"current_branch": "main", "branches": [
                {"name": "main", "remote": True, "last_commit_at": 1793500000, "sha": "a" * 40},
                {"name": "feature/latest", "remote": True, "last_commit_at": 1793600000, "sha": "b" * 40}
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
        if path == "/api/history/build-browser-1/artifacts/1":
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Disposition", 'attachment; filename="app-release.aab"')
            self.send_header("Content-Length", "16")
            self.end_headers()
            self.wfile.write(b"browser-test-aab")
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
            sequence = getattr(self.server, "job_poll_sequences", {}).get(job_id, [])
            if sequence:
                job["status"] = sequence.pop(0)
                job["last_output_at"] = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())
                if job["status"] == "queued":
                    job["current_task"] = "Waiting for build worker"
                    job["output"] = ""
                    job["exit_code"] = None
                elif job["status"] == "running":
                    job["current_task"] = "Assembling current APK"
                    job["output"] = "CURRENT RUN OUTPUT: Gradle is assembling the APK."
                    job["exit_code"] = None
                elif job["status"] == "completed":
                    job["current_task"] = "Build completed"
                    job["output"] = "BUILD SUCCESSFUL - CURRENT RUN COMPLETED"
                    job["exit_code"] = 0
                    job["finished_at"] = job["last_output_at"]
                if job["status"] == "completed" and job.get("action") == "branch-sync":
                    PROFILE["last_sync_at"] = job.get("finished_at") or job.get("last_output_at") or stamp
                    PROFILE["last_sync_branch"] = job.get("branch", "")
                elif job["status"] in ("failed", "cancelled", "interrupted"):
                    job["artifacts"] = []
                    job["current_task"] = "Build " + job["status"]
                    job["output"] = "CURRENT RUN " + job["status"].upper()
                    job["exit_code"] = 1 if job["status"] == "failed" else None
                    job["finished_at"] = job["last_output_at"]
                if not sequence:
                    self.server.job_poll_sequences.pop(job_id, None)
            return self.send_payload(200, {"job": job})
        return self.send_payload(404, {"error": "Not found"})

    def do_POST(self):
        path = urlparse(self.path).path
        if not self.authorized():
            return self.send_payload(403, {"error": "Unauthorized"})
        size = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(size).decode("utf-8")) if size else {}
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())
        if path == "/api/client-diagnostics":
            events = body.get("events", [])
            self.server.client_diagnostics = getattr(self.server, "client_diagnostics", [])
            self.server.client_diagnostics.extend(events if isinstance(events, list) else [])
            return self.send_payload(202, {"accepted": len(events) if isinstance(events, list) else 0})
        if path == "/api/projects/remove":
            self.server.project_remove_requests = getattr(self.server, "project_remove_requests", 0) + 1
            self.server.removed_projects.add(body.get("slug", ""))
            return self.send_payload(200, {
                "removed": True, "slug": body.get("slug", ""),
                "name": "Browser QA Project",
                "message": "Browser QA Project was removed from DevConsole.",
                "source_and_build_files_preserved": True,
                "keystore_files_preserved": True,
                "build_history_preserved": True,
            })
        if path == "/api/settings/concurrency":
            value = body.get("max_concurrent_project_jobs")
            if type(value) is not int or not 1 <= value <= 10:
                return self.send_payload(400, {"error": "Choose a concurrency limit from 1 to 10."})
            self.server.concurrency_limit = value
            return self.send_payload(200, {
                "max_concurrent_project_jobs": value,
                "default_max_concurrent_project_jobs": 5,
                "minimum_max_concurrent_project_jobs": 1,
                "maximum_max_concurrent_project_jobs": 10,
                "active_project_jobs": 0,
            })
        if path == "/api/update":
            self.server.last_update_request = body
            job = {"id": "source-update-browser-1", "action": "self-update",
                   "label": "Switch DevConsole to " + body.get("branch", "unknown"),
                   "status": "completed", "started_at": stamp, "finished_at": stamp,
                   "exit_code": 0, "current_task": "Updated", "last_output_at": stamp,
                   "elapsed_seconds": 2, "output": "DevConsole source updated."}
            self.jobs[job["id"]] = job
            return self.send_payload(202, {"job_id": job["id"]})
        if path == "/api/branches/fetch":
            scenarios = getattr(self.server, "branch_fetch_scenarios", [])
            statuses = list(scenarios.pop(0)) if scenarios else ["queued", "running", "completed"]
            job = {"id": "branch-fetch-browser-1", "action": "branch-fetch", "label": "Fetch remote branches",
                   "status": "queued", "started_at": stamp, "exit_code": None,
                   "current_task": "Waiting for fetch worker", "last_output_at": stamp, "elapsed_seconds": 0,
                   "output": ""}
            self.jobs[job["id"]] = job
            self.server.job_poll_sequences[job["id"]] = statuses
            return self.send_payload(202, {"job_id": job["id"]})
        if path == "/api/branches/sync":
            PROFILE["branch"] = body.get("branch", PROFILE["branch"])
            selected = next((item for item in PROFILE.get("branches", []) if item.get("name") == PROFILE["branch"]), None)
            if selected and selected.get("sha"):
                PROFILE["build_head"] = selected["sha"]
                PROFILE["build_commit"] = selected["sha"][:12]
            scenarios = getattr(self.server, "sync_scenarios", [])
            statuses = list(scenarios.pop(0)) if scenarios else ["queued", "running", "completed"]
            job = {"id": "sync-browser-1", "action": "branch-sync", "label": "Prepare main",
                   "status": "queued", "started_at": stamp, "exit_code": None,
                   "current_task": "Waiting for sync worker", "last_output_at": stamp, "elapsed_seconds": 0,
                   "branch": body.get("branch", ""), "output": ""}
            self.jobs[job["id"]] = job
            self.server.job_poll_sequences[job["id"]] = statuses
            return self.send_payload(202, {"job_id": job["id"]})
        if path == "/api/build":
            scenarios = getattr(self.server, "build_scenarios", [])
            scenario = dict(scenarios.pop(0)) if scenarios else {}
            poll_statuses = scenario.pop("poll_statuses", [])
            job = {"id": "build-browser-1", "action": "local-build", "label": "Local Online: build",
                   "status": "completed", "started_at": stamp, "finished_at": stamp, "exit_code": 0,
                   "current_task": "Build completed", "last_output_at": stamp, "elapsed_seconds": 7,
                   "mode": "online", "profile_name": PROFILE["name"], "branch": "main", "commit": "a" * 40,
                   "artifacts": [{"label": "Debug APK", "filename": "app-debug.apk",
                                  "relative_path": "app/build/outputs/apk/debug/app-debug.apk", "size_bytes": 81920},
                                 {"label": "Release AAB", "filename": "app-release.aab",
                                  "relative_path": "app/build/outputs/bundle/release/app-release.aab", "size_bytes": 90112}],
                   "output": "BUILD SUCCESSFUL\nQA_ARTIFACT app-debug.apk", **scenario}
            if poll_statuses:
                self.server.job_poll_sequences[job["id"]] = list(poll_statuses)
            self.jobs[job["id"]] = job
            self.history.append(job)
            if not any(item.get("id") == "github-build-browser-1" for item in self.history):
                self.history.append({
                    "id": "github-build-browser-1", "action": "github-build",
                    "label": "GitHub Actions: build", "status": "completed",
                    "started_at": stamp, "finished_at": stamp, "exit_code": 0,
                    "current_task": "Build completed", "last_output_at": stamp, "elapsed_seconds": 4,
                    "mode": "github", "profile_name": PROFILE["name"], "branch": "main", "commit": "b" * 40,
                    "remote_run_id": "123456789",
                    "remote_run_url": "https://github.com/example/android-app/actions/runs/123456789",
                    "artifacts": [], "output": "Workflow completed.",
                })
            if not any(item.get("id") == "invalid-run-browser-1" for item in self.history):
                self.history.append({
                    "id": "invalid-run-browser-1", "action": "github-build",
                    "label": "Invalid run link fixture", "status": "completed",
                    "started_at": stamp, "finished_at": stamp, "exit_code": 0,
                    "mode": "github", "profile_name": PROFILE["name"], "branch": "main", "commit": "c" * 40,
                    "remote_run_id": "987654321",
                    "remote_run_url": "javascript:alert(1)", "artifacts": [],
                })
            return self.send_payload(200, {"job_id": job["id"]})
        if path == "/api/history/clear":
            count = len(self.history)
            self.history.clear()
            return self.send_payload(200, {"cleared": count, "message": "History records cleared."})
        if path == "/api/action":
            action = body.get("action", "")
            self.server.last_action = action
            label = "Complete DevConsole verification suite" if action == "selftest" else "Copy Debug APK"
            job = {"id": "copy-browser-1", "action": action, "label": label,
                   "status": "completed", "started_at": stamp, "finished_at": stamp, "exit_code": 0,
                   "current_task": "Copied", "last_output_at": stamp, "elapsed_seconds": 1,
                   "output": "APK_COPY_PATH=/sdcard/Download/example-1.2.3.apk"}
            self.jobs[job["id"]] = job
            return self.send_payload(202, {"job_id": job["id"]})
        return self.send_payload(404, {"error": "Not found"})


def main():
    StudioHandler.jobs = {}
    StudioHandler.history = []
    StudioHandler.last_update_request = {}
    StudioHandler.job_poll_sequences = {}
    server = ThreadingHTTPServer(("127.0.0.1", 0), StudioHandler)
    server.last_update_request = {}
    server.concurrency_limit = 5
    server.project_remove_requests = 0
    server.removed_projects = set()
    server.next_state_delay = 0
    server.update_branch_error = ""
    server.update_source_branches = [
        {"name": "main", "sha": "a" * 40, "installed": True, "last_commit_at": "2026-11-04T08:15:00Z", "message": "Update Studio source picker"},
        {"name": "security-hardening/phase-1-to-6", "sha": "c" * 40, "installed": False, "last_commit_at": "2026-11-07T08:15:00Z", "message": "Latest DevConsole update track"},
        {"name": "audit/studio-full-review-and-progressive-disclosure", "sha": "d" * 40, "installed": False, "last_commit_at": "2026-11-03T12:30:00Z", "message": "Complete full project audit"},
    ]
    server.update_branch_list_calls = 0
    server.last_checked_update_branch = ""
    server.job_poll_sequences = {}
    server.branch_fetch_scenarios = []
    server.sync_scenarios = []
    server.build_scenarios = []
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    artifacts = ROOT / "artifacts"
    artifacts.mkdir(exist_ok=True)
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)

            # A fresh tab must not adopt another tab's active build. It restores only its own remembered job ID.
            StudioHandler.jobs = {
                "build-previous-failed": {
                    "id": "build-previous-failed", "action": "local-build", "label": "Local Online: build",
                    "status": "failed", "started_at": "2026-11-06T10:00:00+00:00",
                    "finished_at": "2026-11-06T10:01:00+00:00", "exit_code": 1,
                    "current_task": "Previous compile failed", "last_output_at": "2026-11-06T10:01:00+00:00",
                    "elapsed_seconds": 61, "output": "PREVIOUS RUN FAILURE", "mode": "online",
                },
                "build-current-running": {
                    "id": "build-current-running", "action": "local-build", "label": "Local Online: build",
                    "status": "running", "started_at": "2026-11-07T10:05:00+00:00",
                    "current_task": "Assembling current APK", "last_output_at": "2026-11-07T10:05:20+00:00",
                    "exit_code": None, "elapsed_seconds": 20, "output": "CURRENT ACTIVE BUILD OUTPUT",
                    "mode": "online",
                },
            }
            # A fresh session should choose the project of the last accepted build.
            last_run_context = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=1)
            last_run_page = last_run_context.new_page()
            last_run_page.add_init_script("localStorage.setItem('devconsole.lastRunProjectSlug.v1', 'second-project');")
            last_run_page.goto(base, wait_until="load")
            expect(last_run_page.locator("#profileSelect")).to_have_value("second-project")
            expect(last_run_page.locator("#projectSummary .card-title")).to_have_text("Second Project")
            assert last_run_page.evaluate("sessionStorage.getItem('devconsole.selectedProjectSlug')") == "second-project"
            assert last_run_page.evaluate("localStorage.getItem('devconsole.lastRunProjectSlug.v1')") == "second-project"

            # A project selected in this tab remains its override; it does not rewrite
            # the last-built-project preference used by a brand-new tab.
            last_run_trigger = last_run_page.locator("#profileSelectPickerTrigger")
            last_run_trigger.click()
            last_run_page.locator("#profileSelectPickerMenu [data-value='browser-qa']").click()
            expect(last_run_page.locator("#projectSummary .card-title")).to_have_text("Browser QA Project")
            assert last_run_page.evaluate("localStorage.getItem('devconsole.lastRunProjectSlug.v1')") == "second-project"
            last_run_page.reload(wait_until="load")
            expect(last_run_page.locator("#profileSelect")).to_have_value("browser-qa")

            fresh_tab = last_run_context.new_page()
            fresh_tab.goto(base, wait_until="load")
            expect(fresh_tab.locator("#profileSelect")).to_have_value("second-project")
            expect(fresh_tab.locator("#projectSummary .card-title")).to_have_text("Second Project")
            fresh_tab.close()
            last_run_context.close()

            # A fresh DevConsole launcher navigation starts at Project/Home,
            # even when this tab previously left the dashboard in Advanced settings.
            launch_context = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=1)
            launch_page = launch_context.new_page()
            launch_page.add_init_script("""() => sessionStorage.setItem(
                "devconsole.navigationState.v1",
                JSON.stringify({version: 1, view: "tools", utilityView: "advancedView", step: 2})
            )""")
            launch_page.goto(base, wait_until="load")
            expect(launch_page.locator("#step1")).to_be_visible()
            expect(launch_page.locator("#advancedView")).to_be_hidden()
            assert json.loads(launch_page.evaluate("sessionStorage.getItem('devconsole.navigationState.v1')")) == {
                "version": 1, "view": "workflow", "step": 1
            }

            # A normal reload remains in Settings, but opening the launcher URL
            # again is a fresh navigation and returns to Project/Home.
            launch_page.locator("#workspaceTools").click()
            launch_page.locator("#openAdvancedTools").click()
            expect(launch_page.locator("#advancedView")).to_be_visible()
            launch_page.reload(wait_until="load")
            expect(launch_page.locator("#advancedView")).to_be_visible()
            launch_page.goto(base + "?fresh_launch=1", wait_until="load")
            expect(launch_page.locator("#step1")).to_be_visible()
            expect(launch_page.locator("#advancedView")).to_be_hidden()
            assert json.loads(launch_page.evaluate("sessionStorage.getItem('devconsole.navigationState.v1')")) == {
                "version": 1, "view": "workflow", "step": 1
            }
            launch_context.close()

            restore_page = browser.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=1)
            restore_page.goto(base, wait_until="load")
            expect(restore_page.locator("#step1")).to_be_visible()
            expect(restore_page.locator("#progressPanel")).to_be_hidden()
            assert restore_page.evaluate("getComputedStyle(document.querySelector('.hidden')).display") == "none", (
                "the external Studio stylesheet must load and apply the hidden-state utility"
            )
            expect(restore_page.locator("#projectSummary .card-title")).to_have_text("Browser QA Project")
            assert restore_page.evaluate("sessionStorage.getItem('devconsole.lastBuildJobId.browser-qa')") is None

            # Navigation is tab-scoped too: restore the build screen only when this
            # same tab last had the Build screen open.
            restore_page.evaluate("""() => {
                sessionStorage.setItem('devconsole.navigationState.v1', JSON.stringify({
                    version: 1, view: 'workflow', step: 4
                }));
                sessionStorage.setItem('devconsole.lastBuildJobId.browser-qa', 'build-previous-failed');
            }""")
            restore_page.reload(wait_until="load")
            expect(restore_page.locator("#step4")).to_be_visible()
            expect(restore_page.locator("#progressStatus")).to_have_text("Failed")
            expect(restore_page.locator("#buildLog")).to_contain_text("PREVIOUS RUN FAILURE")
            assert restore_page.evaluate("sessionStorage.getItem('devconsole.lastBuildJobId.browser-qa')") == "build-previous-failed"

            # A tab that remembers a running build reconnects to that exact run ID.
            restore_page.evaluate("sessionStorage.setItem('devconsole.lastBuildJobId.browser-qa', 'build-current-running')")
            restore_page.reload(wait_until="load")
            expect(restore_page.locator("#step4")).to_be_visible()
            expect(restore_page.locator("#progressStatus")).to_have_text("Running")
            expect(restore_page.locator("#progressTitle")).to_have_text("Local Online: build")
            expect(restore_page.locator("#currentTask")).to_have_text("Packaging app")
            expect(restore_page.locator("#buildLog")).to_contain_text("CURRENT ACTIVE BUILD OUTPUT")

            # A fresh launcher navigation must still recover this tab's active build.
            restore_page.goto(base + "?fresh_build_launch=1", wait_until="load")
            expect(restore_page.locator("#step4")).to_be_visible()
            expect(restore_page.locator("#progressStatus")).to_have_text("Running")
            expect(restore_page.locator("#buildLog")).to_contain_text("CURRENT ACTIVE BUILD OUTPUT")

            # A tab that still owns a remembered build must return to Build even
            # when its saved navigation was Home. The run remains tab-local.
            restore_page.evaluate("""() => sessionStorage.setItem(
                'devconsole.navigationState.v1',
                JSON.stringify({version: 1, view: 'workflow', step: 1})
            )""")
            restore_page.reload(wait_until="load")
            expect(restore_page.locator("#step4")).to_be_visible()
            expect(restore_page.locator("#step1")).to_have_attribute("aria-hidden", "true")
            expect(restore_page.locator("#progressStatus")).to_have_text("Running")
            restore_page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
            expect(restore_page.locator("#step4")).to_be_visible()
            assert restore_page.evaluate("sessionStorage.getItem('devconsole.lastBuildJobId.browser-qa')") == "build-current-running"

            # Returning the same tab to Build restores the very same run.
            restore_page.evaluate("""() => sessionStorage.setItem(
                'devconsole.navigationState.v1',
                JSON.stringify({version: 1, view: 'workflow', step: 4})
            )""")
            restore_page.reload(wait_until="load")
            expect(restore_page.locator("#step4")).to_be_visible()
            expect(restore_page.locator("#progressStatus")).to_have_text("Running")
            expect(restore_page.locator("#buildLog")).to_contain_text("CURRENT ACTIVE BUILD OUTPUT")

            # If the browser recorded a dashboard disconnect while this tab owned
            # a build, reconnecting must restore the Build screen rather than Home.
            restore_page.evaluate("""() => {
                sessionStorage.setItem('devconsole.navigationState.v1', JSON.stringify({
                    version: 1, view: 'workflow', step: 1
                }));
                const tabId = sessionStorage.getItem('devconsole.browserTabId.v1');
                localStorage.setItem('devconsole.clientDiagnostics.v1.' + tabId, JSON.stringify([{
                    id: 'offline-event', at: '2026-11-12T09:00:00.000Z',
                    event: 'api-connection-lost', detail: 'Failed to fetch', online: true,
                    visibility: 'visible', view: 'workflow', step: 4,
                    profile: 'browser-qa', job_id: 'build-current-running'
                }]));
            }""")
            restore_page.reload(wait_until="load")
            expect(restore_page.locator("#step4")).to_be_visible()
            expect(restore_page.locator("#progressStatus")).to_have_text("Running")
            expect(restore_page.locator("#buildLog")).to_contain_text("CURRENT ACTIVE BUILD OUTPUT")
            assert restore_page.evaluate("JSON.parse(sessionStorage.getItem('devconsole.navigationState.v1')).step") == 4

            second_tab = browser.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=1)
            second_tab.goto(base, wait_until="load")
            expect(second_tab.locator("#step1")).to_be_visible()
            expect(second_tab.locator("#progressPanel")).to_be_hidden()
            assert second_tab.evaluate("sessionStorage.getItem('devconsole.lastBuildJobId.browser-qa')") is None
            assert second_tab.evaluate("sessionStorage.getItem('devconsole.navigationState.v1')") is None
            second_tab.close()

            # Duplicating a tab can copy sessionStorage in Chromium. Detect that
            # collision and give the new tab fresh navigation/run state.
            duplicate_context = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=1)
            duplicate_seed = [
                ["devconsole.browserTabId.v1", "duplicate-session-tab"],
                ["devconsole.selectedProjectSlug", "browser-qa"],
                ["devconsole.navigationState.v1", json.dumps({"version": 1, "view": "workflow", "step": 4})],
                ["devconsole.lastBuildJobId.browser-qa", "build-current-running"],
            ]
            seed_script = "for (const [key, value] of " + json.dumps(duplicate_seed) + ") sessionStorage.setItem(key, value);"
            original_tab = duplicate_context.new_page()
            original_tab.add_init_script(seed_script)
            original_tab.goto(base, wait_until="load")
            expect(original_tab.locator("#step4")).to_be_visible()
            duplicate_tab = duplicate_context.new_page()
            duplicate_tab.add_init_script(seed_script)
            duplicate_tab.goto(base, wait_until="load")
            duplicate_tab.wait_for_function(
                "sessionStorage.getItem('devconsole.navigationState.v1') === null",
                timeout=5000,
            )
            expect(duplicate_tab.locator("#step1")).to_be_visible()
            expect(duplicate_tab.locator("#step4")).to_have_attribute("aria-hidden", "true")
            assert duplicate_tab.evaluate("sessionStorage.getItem('devconsole.navigationState.v1')") is None
            assert duplicate_tab.evaluate("sessionStorage.getItem('devconsole.lastBuildJobId.browser-qa')") is None
            assert duplicate_tab.evaluate("sessionStorage.getItem('devconsole.browserTabId.v1')") != "duplicate-session-tab"
            expect(original_tab.locator("#step4")).to_be_visible()
            duplicate_context.close()

            restore_page.close()
            StudioHandler.jobs = {}
            StudioHandler.history = []
            StudioHandler.job_poll_sequences = {}

            mobile = browser.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=1, has_touch=True)
            mobile.goto(base, wait_until="load")
            expect(mobile.locator("#projectSummary .card-title")).to_have_text("Browser QA Project")
            refresh_button = mobile.locator("#refresh")
            expect(refresh_button).to_have_accessible_name("Refresh workspace")
            expect(refresh_button).to_have_attribute("title", "Refresh project state, build status and recent builds")
            server.next_state_delay = 0.25
            refresh_button.click()
            expect(refresh_button).to_be_disabled()
            expect(refresh_button).to_have_attribute("aria-busy", "true")
            expect(refresh_button).to_have_attribute("title", "Refreshing workspace…")
            expect(refresh_button).to_be_enabled(timeout=5000)
            expect(refresh_button).not_to_have_attribute("aria-busy", "true")
            update_manage = mobile.locator("#studioUpdates .update-controls")
            expect(update_manage).not_to_have_attribute("open", "")
            update_manage.locator("summary").click()
            expect(update_manage).to_have_attribute("open", "")
            expect(mobile.locator("#studioUpdates")).to_have_class(re.compile("manage-open"))
            manage_layout = mobile.locator("#studioUpdates").evaluate("""host => {
                const menu = host.querySelector(".update-controls-body");
                const stepper = document.querySelector("#stepper");
                const body = menu.getBoundingClientRect(), workflow = stepper.getBoundingClientRect();
                const hostRect = host.getBoundingClientRect();
                return {
                    position: getComputedStyle(menu).position,
                    bodyBottom: body.bottom,
                    workflowTop: workflow.top,
                    gap: workflow.top - body.bottom,
                    workflowAfterPanel: workflow.top >= hostRect.bottom - 1
                };
            }""")
            assert manage_layout["position"] == "static", (
                f"mobile Manage panel must remain in normal document flow: {manage_layout}"
            )
            assert manage_layout["gap"] >= 0 and manage_layout["workflowAfterPanel"], (
                f"mobile Manage panel must push the workflow down without covering it: {manage_layout}"
            )
            mobile.screenshot(path=str(artifacts / "studio-manage-mobile.png"), full_page=True)
            update_manage.locator("summary").click()
            expect(update_manage).not_to_have_attribute("open", "")
            expect(mobile.locator("#studioUpdates")).not_to_have_class(re.compile("manage-open"))
            update_manage.locator("summary").click()
            mobile.locator("#projectSummary").click()
            expect(update_manage).not_to_have_attribute("open", "")
            update_manage.locator("summary").click()
            mobile.keyboard.press("Escape")
            expect(update_manage).not_to_have_attribute("open", "")
            expect(update_manage.locator("summary")).to_be_focused()
            header_layout = mobile.evaluate("""() => {
                const brand = document.querySelector(".brand").getBoundingClientRect();
                const actions = document.querySelector(".top-actions").getBoundingClientRect();
                const overlap = !(brand.right <= actions.left || brand.bottom <= actions.top ||
                                  actions.bottom <= brand.top || actions.right <= brand.left);
                return {scrollWidth: document.documentElement.scrollWidth, width: innerWidth, overlap, brand, actions};
            }""")
            assert header_layout["scrollWidth"] <= header_layout["width"], (
                f"mobile header must not create horizontal overflow: {header_layout}"
            )
            assert not header_layout["overlap"], f"mobile title and top controls must not overlap: {header_layout}"
            profile_select = mobile.locator("#profileSelect")
            profile_trigger = mobile.locator("#profileSelectPickerTrigger")
            expect(profile_trigger).to_contain_text("Browser QA Project")
            expect(mobile.locator("#projectSummary details")).to_have_count(0)
            expect(mobile.locator("#projectSummary .project-repository")).to_be_visible()
            expect(mobile.locator("#projectSummary .project-summary-meta")).to_be_visible()
            expect(profile_trigger).to_have_accessible_name("Project Browser QA Project · Active")
            profile_trigger.focus()
            profile_trigger.press("ArrowDown")
            profile_menu = mobile.locator("#profileSelectPickerMenu")
            expect(profile_menu).to_be_visible()
            mobile.keyboard.press("Escape")
            expect(profile_menu).not_to_be_visible()
            expect(profile_trigger).to_be_focused()
            profile_trigger.click()
            expect(profile_menu.locator('[data-value="browser-qa"]')).to_have_attribute("aria-selected", "true")
            expect(profile_menu.locator('[data-value="second-project"]')).to_be_visible()
            profile_menu.locator('[data-value="second-project"]').click()
            expect(profile_select).to_have_value("second-project")
            expect(mobile.locator("#projectSummary .card-title")).to_have_text("Second Project")
            expect(mobile.locator("#projectSummary .project-repository")).to_contain_text("example/second-app")

            profile_trigger.click()
            profile_menu.locator('[data-value="browser-qa"]').click()
            expect(profile_select).to_have_value("browser-qa")
            expect(mobile.locator("#projectSummary .card-title")).to_have_text("Browser QA Project")
            expect(mobile.locator("#projectSummary .project-repository")).to_contain_text("example/android-app")
            project_actions = mobile.locator(".project-management-details")
            expect(project_actions).not_to_have_attribute("open", "")
            expect(mobile.locator("#removeProject")).to_be_hidden()
            project_actions.locator("summary").click()
            expect(project_actions).to_have_attribute("open", "")
            expect(mobile.locator("#removeProject")).to_be_visible()
            mobile.locator("#removeProject").click()
            expect(mobile.locator("#confirmDialog")).to_be_visible()
            expect(mobile.locator("#confirmMessage")).to_contain_text("source checkout")
            mobile.locator('#confirmDialog button[value="cancel"]').click()
            expect(mobile.locator("#confirmDialog")).not_to_be_visible()
            assert server.project_remove_requests == 0, "cancelling project removal must not call the remove API"
            expect(project_actions).not_to_have_attribute("open", "")
            project_actions.locator("summary").click()
            mobile.keyboard.press("Escape")
            expect(project_actions).not_to_have_attribute("open", "")
            expect(project_actions.locator("summary")).to_be_focused()
            project_actions.locator("summary").click()
            mobile.locator("#stepper").click()
            expect(project_actions).not_to_have_attribute("open", "")
            profile_trigger.click()
            profile_menu.locator('[data-value="second-project"]').click()
            expect(profile_select).to_have_value("second-project")
            expect(mobile.locator("#projectSummary .card-title")).to_have_text("Second Project")
            project_actions.locator("summary").click()
            expect(project_actions).to_have_attribute("open", "")
            mobile.locator("#removeProject").click()
            expect(project_actions).not_to_have_attribute("open", "")
            expect(mobile.locator("#confirmDialog")).to_be_visible()
            mobile.locator('#confirmDialog button[value="confirm"]').click()
            expect(mobile.locator("#confirmDialog")).not_to_be_visible()
            expect(project_actions).not_to_have_attribute("open", "")
            expect(mobile.locator("#profileSelect option")).to_have_count(1)
            expect(profile_select).to_have_value("browser-qa")
            expect(mobile.locator("#projectSummary .card-title")).to_have_text("Browser QA Project")
            assert server.project_remove_requests == 1, "confirming project removal must call the remove API exactly once"
            project_safety_notice = mobile.locator("#step1 .notice")
            expect(project_safety_notice).to_be_visible()
            expect(project_safety_notice).to_contain_text("Builds use a separate working copy")
            expect(project_safety_notice).to_contain_text("do not switch or reset your source folder")
            mobile.evaluate("navigator.serviceWorker.ready.then(() => true)")
            mobile.reload(wait_until="load")
            mobile.wait_for_function("!!navigator.serviceWorker.controller", timeout=10000)
            mobile.context.set_offline(True)
            mobile.goto(base + "/", wait_until="domcontentloaded")
            expect(mobile.locator("h1")).to_have_text("DevConsole is not running")
            expect(mobile.locator(".offline-banner")).to_contain_text("OFFLINE · DEVCONSOLE UNAVAILABLE")
            expect(mobile.locator(".offline-banner")).to_contain_text("not the live dashboard")
            offline_banner_style = mobile.locator(".offline-banner").evaluate(
                "(node) => ({background: getComputedStyle(node).backgroundImage, color: getComputedStyle(node).color})"
            )
            assert "rgb(167, 46, 22)" in offline_banner_style["background"] and "rgb(199, 70, 22)" in offline_banner_style["background"], (
                f"offline banner must use the high-contrast red/orange outage treatment: {offline_banner_style}"
            )
            assert offline_banner_style["color"] == "rgb(255, 255, 255)", (
                f"offline status text must remain white on its red/orange banner: {offline_banner_style}"
            )
            expect(mobile.locator("body")).to_contain_text("android-devconsole --web")
            expect(mobile.locator("#termux-recovery-guide")).to_have_attribute("open", "")
            expect(mobile.locator("#recovery-quickstart")).to_contain_text("Already reinstalled Termux?")
            expect(mobile.locator("#recovery-quickstart")).to_contain_text("restore.sh")
            expect(mobile.locator("#recovery-preflight")).to_contain_text("Create local backup")
            expect(mobile.locator("#recovery-verify-command")).to_contain_text("sha256sum -c")
            offline_copy_heights = mobile.locator(".copy-btn").evaluate_all(
                "(nodes) => nodes.map(node => node.getBoundingClientRect().height)"
            )
            assert len(offline_copy_heights) >= 5 and min(offline_copy_heights) >= 40, (
                f"offline recovery copy actions must keep at least 40px touch targets: {offline_copy_heights}"
            )
            mobile.evaluate("""() => {
                window.__devConsoleCopiedText = "";
                Object.defineProperty(navigator, "clipboard", {
                    configurable: true,
                    value: { writeText: async (text) => { window.__devConsoleCopiedText = text; } }
                });
            }""")
            mobile.locator('[data-copy-target="recovery-restore-now-command"]').click()
            expect(mobile.locator("#recovery-restore-now-feedback")).to_contain_text("Command copied to your clipboard")
            assert "restore.sh" in mobile.evaluate("window.__devConsoleCopiedText")
            assert "$HOME/storage/shared/TermuxPortable" in mobile.evaluate("window.__devConsoleCopiedText")
            mobile.locator('[data-copy-target="launch-command"]').click()
            expect(mobile.locator("#launch-feedback")).to_contain_text("Command copied to your clipboard")
            assert mobile.evaluate("window.__devConsoleCopiedText") == "android-devconsole --web"
            mobile.locator('[data-copy-target="update-command"]').click()
            expect(mobile.locator("#update-feedback")).to_contain_text("Command copied to your clipboard")
            copied_recovery = mobile.evaluate("window.__devConsoleCopiedText")
            assert "UPDATE_BRANCH" in copied_recovery
            assert "git check-ref-format --branch" in copied_recovery
            assert 'git clone --branch "$BRANCH"' in copied_recovery
            assert "git switch main" not in copied_recovery
            assert "git pull --ff-only origin main" not in copied_recovery
            mobile.emulate_media(reduced_motion="reduce")
            offline_motion = mobile.locator(".offline-banner").evaluate(
                "(node) => getComputedStyle(node).animationDuration"
            )
            assert offline_motion in ("0s", "0.01ms"), (
                f"offline recovery must not animate under reduced-motion preference: {offline_motion}"
            )
            mobile.emulate_media(reduced_motion="no-preference")
            mobile.context.set_offline(False)
            mobile.goto(base, wait_until="load")
            expect(mobile.locator("#projectSummary .card-title")).to_have_text("Browser QA Project")
            mobile.emulate_media(color_scheme="light")
            theme = mobile.locator("#themeSelect")
            theme_trigger = mobile.locator("#themeSelectPickerTrigger")
            theme_menu = mobile.locator("#themeSelectPickerMenu")
            expect(theme_trigger).to_be_visible()
            expect(theme_trigger).to_have_accessible_name("Appearance: System")
            expect(theme.locator("option").nth(1)).to_have_text("Light")
            expect(theme.locator("option").nth(2)).to_have_text("Dark")
            trigger_metrics = theme_trigger.evaluate("""node => ({
                minHeight: node.getBoundingClientRect().height,
                pickerAttached: Boolean(document.querySelector("#themeSelect")._studioPicker),
                expanded: node.getAttribute("aria-expanded")
            })""")
            assert trigger_metrics["minHeight"] >= 44 and trigger_metrics["pickerAttached"], (
                f"Appearance must use a visible, touch-sized Studio picker trigger: {trigger_metrics}"
            )
            theme_trigger.tap()
            expect(theme_menu).to_be_visible()
            glass_menu = theme_menu.evaluate("""node => {
                const style = getComputedStyle(node), rect = node.getBoundingClientRect();
                const rgba = style.backgroundColor.match(/[0-9.]+/g) || [];
                return {
                    portal: node.parentElement === document.body,
                    position: style.position, zIndex: Number(style.zIndex),
                    backdropFilter: style.backdropFilter,
                    alpha: rgba.length >= 4 ? Number(rgba[3]) : 1,
                    rect: {left:rect.left, top:rect.top, right:rect.right, bottom:rect.bottom}
                };
            }""")
            assert glass_menu["portal"] and glass_menu["position"] == "fixed" and glass_menu["zIndex"] >= 1100, (
                f"Appearance menu must be portalled above header/card stacking contexts: {glass_menu}"
            )
            assert glass_menu["backdropFilter"] != "none" and glass_menu["alpha"] < 1, (
                f"Appearance menu should use the translucent glass surface: {glass_menu}"
            )
            assert glass_menu["rect"]["left"] >= 0 and glass_menu["rect"]["right"] <= mobile.evaluate("window.innerWidth"), (
                f"Appearance menu must remain inside the visible viewport: {glass_menu}"
            )
            theme_menu_metrics = theme_menu.evaluate("""node => {
                const rect = node.getBoundingClientRect();
                const trigger = document.querySelector("#themeSelectPickerTrigger").getBoundingClientRect();
                return {
                    width: rect.width,
                    rightAlignment: Math.abs(rect.right - trigger.right),
                    iconCount: node.querySelectorAll(".studio-theme-icon").length,
                    optionHeights: [...node.querySelectorAll(".studio-select-option")].map(item => item.getBoundingClientRect().height)
                };
            }""")
            assert 196 <= theme_menu_metrics["width"] <= 220 and theme_menu_metrics["rightAlignment"] <= 1, (
                f"Appearance menu should be compact and right-aligned to its trigger: {theme_menu_metrics}"
            )
            assert theme_menu_metrics["iconCount"] == 3 and min(theme_menu_metrics["optionHeights"]) >= 44, (
                f"Each theme option should have a matching icon and a comfortable touch target: {theme_menu_metrics}"
            )
            mobile.keyboard.press("Escape")
            expect(theme_menu).to_be_hidden()
            expect(theme_trigger).to_have_attribute("aria-expanded", "false")
            expect(theme_trigger).to_be_focused()
            theme_trigger.press("ArrowDown")
            expect(theme_menu).to_be_visible()
            mobile.keyboard.press("ArrowDown")
            mobile.keyboard.press("Enter")
            expect(theme).to_have_value("light")
            expect(theme_trigger).to_contain_text("Light")
            expect(mobile.locator("html")).to_have_attribute("data-theme", "light")
            assert mobile.evaluate("localStorage.getItem('devconsole.colorTheme')") == "light"
            theme_trigger.tap()
            expect(theme_menu).to_be_visible()
            theme_menu.get_by_role("option", name="Dark").tap()
            expect(theme).to_have_value("dark")
            expect(theme_trigger).to_contain_text("Dark")
            expect(mobile.locator("html")).to_have_attribute("data-theme", "dark")
            assert mobile.evaluate("localStorage.getItem('devconsole.colorTheme')") == "dark"
            theme_trigger.press("ArrowDown")
            expect(theme_menu).to_be_visible()
            mobile.keyboard.press("Tab")
            expect(theme_menu).to_be_hidden()
            expect(theme_trigger).to_have_attribute("aria-expanded", "false")
            theme_trigger.tap()
            expect(theme_menu).to_be_visible()
            mobile.locator(".brand").tap()
            expect(theme_menu).to_be_hidden()
            expect(theme_trigger).to_have_attribute("aria-expanded", "false")
            mobile_ui_metrics = mobile.evaluate("""() => {
                const rect = selector => {
                    const r = document.querySelector(selector).getBoundingClientRect();
                    return {left:r.left,right:r.right,top:r.top,bottom:r.bottom,width:r.width,height:r.height};
                };
                const header = rect(".top");
                const brand = rect(".brand");
                const actions = rect(".top-actions");
                const stepper = rect(".stepper");
                const steps = [...document.querySelectorAll(".stepmark")].map(node => {
                    const r = node.getBoundingClientRect();
                    return {left:r.left,right:r.right,width:r.width,height:r.height};
                });
                const panel = document.querySelector("#workspace-content");
                const tapTargets = ["#themeSelectPickerTrigger","#refresh","#workspaceTools"]
                    .map(selector => {
                        const r = document.querySelector(selector).getBoundingClientRect();
                        return {selector,width:r.width,height:r.height};
                    });
                const rowsOverlap = brand.top < actions.bottom && actions.top < brand.bottom;
                return {
                    viewportWidth:document.documentElement.clientWidth,
                    documentWidth:document.documentElement.scrollWidth,
                    header,brand,actions,rowsOverlap,
                    stepper,stepCount:steps.length,steps,
                    stepperScrollWidth:document.querySelector(".stepper").scrollWidth,
                    stepperClientWidth:document.querySelector(".stepper").clientWidth,
                    panelRadius:getComputedStyle(panel).borderRadius,
                    panelPadding:getComputedStyle(panel).padding,
                    tapTargets
                };
            }""")
            assert mobile_ui_metrics["documentWidth"] <= mobile_ui_metrics["viewportWidth"], (
                f"premium mobile layout must not create horizontal page overflow: {mobile_ui_metrics}"
            )
            assert not mobile_ui_metrics["rowsOverlap"] or mobile_ui_metrics["brand"]["right"] <= mobile_ui_metrics["actions"]["left"] + 1, (
                f"brand and header controls must not collide: {mobile_ui_metrics}"
            )
            assert mobile_ui_metrics["stepCount"] == 5, f"workflow must retain all five steps: {mobile_ui_metrics}"
            assert mobile_ui_metrics["stepperScrollWidth"] <= mobile_ui_metrics["stepperClientWidth"] + 1, (
                f"five-step navigation must fit without horizontal scrolling: {mobile_ui_metrics}"
            )
            assert mobile_ui_metrics["stepper"]["height"] <= 82, (
                f"mobile workflow navigation should remain compact: {mobile_ui_metrics}"
            )
            assert all(step["width"] >= 40 and step["height"] >= 54 for step in mobile_ui_metrics["steps"]), (
                f"workflow steps must remain comfortably tappable: {mobile_ui_metrics}"
            )
            assert all(item["width"] >= 42 and item["height"] >= 42 for item in mobile_ui_metrics["tapTargets"]), (
                f"header touch targets must remain accessible: {mobile_ui_metrics}"
            )
            theme.select_option("dark")
            expect(theme).to_have_value("dark")
            dark_secondary_action = mobile.locator("#workspaceTools").evaluate("(node) => ({width: node.getBoundingClientRect().width, height: node.getBoundingClientRect().height})")
            assert dark_secondary_action["width"] >= 44 and dark_secondary_action["height"] >= 44, (
                f"mobile header controls should keep 44px touch targets: {dark_secondary_action}"
            )
            assert mobile.locator("html").get_attribute("data-theme") == "dark"
            dark_button_text = mobile.locator("#continue1").evaluate("(node) => getComputedStyle(node).color")
            assert dark_button_text == "rgb(16, 33, 31)", (
                f"default primary buttons need dark foreground on the light dark-theme accent: {dark_button_text}"
            )
            active_step_icon_text = mobile.locator(".stepmark.active .num").evaluate("(node) => getComputedStyle(node).color")
            assert active_step_icon_text == "rgb(16, 33, 31)", (
                f"active-step icon needs sufficient contrast on the light dark-theme accent: {active_step_icon_text}"
            )
            dark_footer_text = mobile.locator(".footer").evaluate("(node) => getComputedStyle(node).color")
            assert dark_footer_text == "rgb(170, 179, 189)", (
                f"footer text should use the dark theme muted token: {dark_footer_text}"
            )
            dark_palette = mobile.evaluate("""() => ({
                background: getComputedStyle(document.documentElement).getPropertyValue("--bg").trim(),
                surface: getComputedStyle(document.documentElement).getPropertyValue("--surface").trim(),
                text: getComputedStyle(document.documentElement).getPropertyValue("--text").trim()
            })""")
            assert dark_palette == {"background": "#121519", "surface": "#1b2025", "text": "#edf0f3"}, (
                f"dark mode should use neutral graphite surfaces: {dark_palette}"
            )

            dark_glass_surfaces = mobile.evaluate("""() => {
                const selectors = ["#workspace-content", "#projectSummary", "#studioUpdates",
                                   ".stepmark.active", "#settings",
                                   "#updateBranchMenu", "#releaseDialog"];
                const pseudoLayer = new Set(["#workspace-content", "#projectSummary", "#studioUpdates", "#settings"]);
                return selectors.map(selector => {
                    const node = document.querySelector(selector);
                    if (!node) return {selector, missing: true};
                    const style = pseudoLayer.has(selector) ? getComputedStyle(node, "::before") : getComputedStyle(node);
                    const host = getComputedStyle(node);
                    const parts = style.backgroundColor.match(/[0-9.]+/g) || [];
                    return {selector, missing: false, layer: pseudoLayer.has(selector) ? "before" : "self",
                            filter: style.backdropFilter, background: style.backgroundColor,
                            alpha: parts.length >= 4 ? Number(parts[3]) : 1,
                            border: host.borderTopColor, shadow: style.boxShadow};
                });
            }""")
            assert all(not item["missing"] for item in dark_glass_surfaces), dark_glass_surfaces
            assert all(item["filter"] != "none" for item in dark_glass_surfaces), (
                f"shared dark-theme glass layers should receive blur/saturation without filtering popup ancestors: {dark_glass_surfaces}"
            )
            assert all(item["alpha"] < 1 for item in dark_glass_surfaces if item["selector"] in
                       ("#workspace-content", "#projectSummary", "#studioUpdates", "#settings", "#releaseDialog")), (
                f"dark-theme glass surfaces should retain translucent fills: {dark_glass_surfaces}"
            )
            assert all("inset" in item["shadow"] for item in dark_glass_surfaces
                       if item["selector"] in ("#workspace-content", "#projectSummary", "#studioUpdates", "#settings", "#releaseDialog")), (
                f"dark-theme glass surfaces should retain a subtle inner rim highlight: {dark_glass_surfaces}"
            )

            opaque_log_surface = mobile.evaluate("""() => {
                const node = document.querySelector(".log");
                if (!node) return null;
                const style = getComputedStyle(node);
                return {filter: style.backdropFilter, background: style.backgroundColor, color: style.color};
            }""")
            assert opaque_log_surface and opaque_log_surface["filter"] == "none", (
                f"streaming build logs must remain opaque and avoid backdrop blur: {opaque_log_surface}"
            )

            assert mobile.evaluate("localStorage.getItem('devconsole.colorTheme')") == "dark"
            mobile.screenshot(path=str(artifacts / "studio-mobile-dark.png"), full_page=True)
            theme.select_option("system")
            expect(theme).to_have_value("system")
            assert mobile.evaluate("localStorage.getItem('devconsole.colorTheme')") == "system"
            mobile.emulate_media(color_scheme="dark")
            expect(mobile.locator("html")).to_have_attribute("data-theme", "dark")
            mobile.emulate_media(color_scheme="light")
            expect(mobile.locator("html")).to_have_attribute("data-theme", "light")
            theme.select_option("light")
            expect(theme).to_have_value("light")
            mobile.emulate_media(color_scheme="dark")
            assert mobile.locator("html").get_attribute("data-theme") == "light", (
                "an explicit Light preference must not be overridden by Android's dark preference"
            )
            mobile.emulate_media(color_scheme="light")
            assert mobile.locator("html").get_attribute("data-theme") == "light"
            light_palette = mobile.evaluate("""() => ({
                background: getComputedStyle(document.documentElement).getPropertyValue("--bg").trim(),
                surface: getComputedStyle(document.documentElement).getPropertyValue("--surface").trim(),
                text: getComputedStyle(document.documentElement).getPropertyValue("--text").trim()
            })""")
            assert light_palette == {"background": "#f3f4f6", "surface": "#fff", "text": "#20262d"}, (
                f"light mode should use neutral grey-white surfaces: {light_palette}"
            )

            light_glass_surfaces = mobile.evaluate("""() => {
                const selectors = ["#workspace-content", "#projectSummary", "#studioUpdates",
                                   ".stepmark.active", "#settings",
                                   "#updateBranchMenu", "#releaseDialog"];
                const pseudoLayer = new Set(["#workspace-content", "#projectSummary", "#studioUpdates", "#settings"]);
                return selectors.map(selector => {
                    const node = document.querySelector(selector);
                    if (!node) return {selector, missing: true};
                    const style = pseudoLayer.has(selector) ? getComputedStyle(node, "::before") : getComputedStyle(node);
                    const host = getComputedStyle(node);
                    const parts = style.backgroundColor.match(/[0-9.]+/g) || [];
                    return {selector, missing: false, layer: pseudoLayer.has(selector) ? "before" : "self",
                            filter: style.backdropFilter, background: style.backgroundColor,
                            alpha: parts.length >= 4 ? Number(parts[3]) : 1,
                            border: host.borderTopColor, shadow: style.boxShadow};
                });
            }""")
            assert all(not item["missing"] for item in light_glass_surfaces), light_glass_surfaces
            assert all(item["filter"] != "none" for item in light_glass_surfaces), (
                f"shared light-theme glass layers should receive blur/saturation without filtering popup ancestors: {light_glass_surfaces}"
            )
            assert all(item["alpha"] < 1 for item in light_glass_surfaces if item["selector"] in
                       ("#workspace-content", "#projectSummary", "#studioUpdates", "#settings", "#releaseDialog")), (
                f"light-theme glass surfaces should retain translucent fills: {light_glass_surfaces}"
            )
            assert all("inset" in item["shadow"] for item in light_glass_surfaces
                       if item["selector"] in ("#workspace-content", "#projectSummary", "#studioUpdates", "#settings", "#releaseDialog")), (
                f"light-theme glass surfaces should retain a subtle inner rim highlight: {light_glass_surfaces}"
            )

            mobile.screenshot(path=str(artifacts / "studio-mobile-light.png"), full_page=True)
            expect(mobile.locator("#historyHeading")).to_be_attached()
            expect(mobile.locator("#historyHeading")).not_to_be_visible()
            skip_link = mobile.locator(".skip-link")
            initial_skip_box = skip_link.bounding_box()
            assert initial_skip_box and initial_skip_box["x"] < -1000, "skip link should start off-canvas"
            mobile.reload(wait_until="load")
            skip_link = mobile.locator(".skip-link")
            mobile.keyboard.press("Tab")
            expect(skip_link).to_be_focused()
            focused_skip_box = skip_link.bounding_box()
            assert focused_skip_box and focused_skip_box["x"] >= 0, "keyboard focus should reveal the skip link"
            mobile.keyboard.press("Tab")
            next_skip_box = skip_link.bounding_box()
            assert next_skip_box and next_skip_box["x"] < -1000, "skip link should hide after focus advances"
            expect(mobile.locator("#deviceSetupCard")).to_be_attached()
            expect(mobile.locator("#deviceSetupCard")).not_to_be_visible()
            expect(mobile.locator("#historyHeading")).to_be_attached()
            expect(mobile.locator("#historyHeading")).not_to_be_visible()
            expect(mobile.locator("#continue1")).to_be_visible()
            mobile.locator("#workspaceTools").click()
            expect(mobile.locator("#utilities-content")).to_be_visible()
            expect(mobile.locator("#utilityHome")).to_be_visible()
            expect(mobile.locator("#utilityHome h1")).to_be_focused()
            expect(mobile.locator("#utilities-content")).to_have_attribute("aria-hidden", "false")
            expect(mobile.locator("#workspace-content")).to_have_attribute("aria-hidden", "true")
            expect(mobile.locator("#stepper")).not_to_be_visible()
            expect(mobile.locator("#utilityModeBar")).to_be_visible()
            expect(mobile.locator("#utilityModeBar")).to_contain_text("WORKSPACE")
            expect(mobile.locator("#workspaceTools")).to_have_attribute("aria-label", "Back to build workflow")
            expect(mobile.locator("body")).to_have_attribute("data-app-view", "tools")
            tools_panel_style = mobile.locator("#utilities-content").evaluate(
                """node => ({
                    borderTopWidth: getComputedStyle(node).borderTopWidth,
                    borderRadius: parseFloat(getComputedStyle(node).borderTopLeftRadius),
                    backgroundImage: getComputedStyle(node).backgroundImage,
                    backdropFilter: getComputedStyle(node).backdropFilter,
                    beforeDisplay: getComputedStyle(node, "::before").display
                })"""
            )
            assert tools_panel_style["borderTopWidth"] == "1px", f"Workspace Tools outer frame must use the same uniform border as other workflow screens: {tools_panel_style}"
            assert tools_panel_style["borderRadius"] >= 20, f"Workspace Tools outer frame must remain rounded: {tools_panel_style}"
            assert "linear-gradient" in tools_panel_style["backgroundImage"], f"Workspace Tools outer frame must retain its surface: {tools_panel_style}"
            assert tools_panel_style["backdropFilter"] == "none", f"outer frame must not introduce a nested backdrop filter: {tools_panel_style}"
            assert tools_panel_style["beforeDisplay"] == "none", f"Workspace Tools must render one outer border, not an extra inherited glass outline: {tools_panel_style}"
            mode_bar_style = mobile.locator("#utilityModeBar").evaluate(
                """node => ({
                    backgroundColor: getComputedStyle(node).backgroundColor,
                    borderTopWidth: getComputedStyle(node).borderTopWidth,
                    borderRadius: parseFloat(getComputedStyle(node).borderTopLeftRadius),
                    boxShadow: getComputedStyle(node).boxShadow
                })"""
            )
            assert mode_bar_style["backgroundColor"] == "rgba(0, 0, 0, 0)", f"the inner mode bar must not create another background panel: {mode_bar_style}"
            assert mode_bar_style["borderTopWidth"] == "0px", f"the inner mode bar must not draw a card border: {mode_bar_style}"
            assert mode_bar_style["borderRadius"] == 0, f"the inner mode bar must not have a separate card shape: {mode_bar_style}"
            assert mode_bar_style["boxShadow"] == "none", f"the inner mode bar must not add a separate card shadow: {mode_bar_style}"
            utility_surface_filter = mobile.locator("#utilityHome .utility-option").first.evaluate(
                "node => getComputedStyle(node).backdropFilter"
            )
            assert utility_surface_filter == "none", f"mobile utility cards must not stack backdrop filters: {utility_surface_filter}"
            utility_surface_style = mobile.locator("#utilityHome .utility-option").first.evaluate(
                """node => {
                    const style = getComputedStyle(node);
                    return {
                        backgroundImage: style.backgroundImage,
                        boxShadow: style.boxShadow,
                        radius: parseFloat(style.borderTopLeftRadius)
                    };
                }"""
            )
            assert "linear-gradient" in utility_surface_style["backgroundImage"], f"utility cards must retain a layered surface: {utility_surface_style}"
            assert utility_surface_style["boxShadow"] != "none", f"utility cards must retain visual depth: {utility_surface_style}"
            assert utility_surface_style["radius"] >= 18, f"utility cards must retain rounded corners: {utility_surface_style}"
            mobile.locator("#toolsHeaderBack").click()
            expect(mobile.locator("#step1")).to_be_visible()
            expect(mobile.locator("body")).to_have_attribute("data-app-view", "workflow")
            expect(mobile.locator("#workspaceTools")).to_have_attribute("aria-label", "Open workspace tools")
            mobile.locator("#workspaceTools").click()
            expect(mobile.locator("#utilityHome")).to_be_visible()
            project_path_wrap = mobile.locator("#projectSummary .project-repository").evaluate(
                "(node) => getComputedStyle(node).overflowWrap"
            )
            assert project_path_wrap == "anywhere", f"long project paths must wrap inside the card: {project_path_wrap}"
            mobile.wait_for_function("window.scrollY < 2", timeout=3000)
            mobile.locator("#openDeviceTools").click()
            expect(mobile.locator("#deviceChecksView")).to_be_visible()
            expect(mobile.locator("#deviceChecksView h1")).to_be_focused()
            expect(mobile.locator("#utilities-content")).to_have_attribute("aria-hidden", "false")
            expect(mobile.locator("#workspace-content")).to_have_attribute("aria-hidden", "true")
            expect(mobile.locator("#stepper")).to_have_attribute("aria-hidden", "true")
            mobile.wait_for_function("window.scrollY < 2", timeout=3000)
            expect(mobile.locator("#deviceSetupCard")).to_contain_text("Android Downloads is ready for APK exports")
            file_sharing_button = mobile.locator("#enableTermuxFileSharing")
            file_sharing_button.click()
            dialog = mobile.locator("#confirmDialog")
            expect(dialog).to_be_visible()
            expect(mobile.locator("#confirmMessage")).to_contain_text("RUN_COMMAND permission")
            dialog_metrics = dialog.evaluate("""node => ({
                bottom: node.getBoundingClientRect().bottom,
                height: node.getBoundingClientRect().height,
                viewportHeight: window.innerHeight,
                maxHeight: getComputedStyle(node).maxHeight,
                overflowY: getComputedStyle(node).overflowY
            })""")
            assert dialog_metrics["bottom"] <= dialog_metrics["viewportHeight"] + 1, (
                f"confirmation dialog must remain within the visible viewport: {dialog_metrics}"
            )
            assert dialog_metrics["overflowY"] == "auto", f"dialog must scroll when the phone viewport is short: {dialog_metrics}"
            mobile.set_viewport_size({"width": 390, "height": 360})
            short_dialog_metrics = dialog.evaluate("""node => ({
                top: node.getBoundingClientRect().top,
                bottom: node.getBoundingClientRect().bottom,
                height: node.getBoundingClientRect().height,
                viewportHeight: window.innerHeight,
                maxHeight: getComputedStyle(node).maxHeight,
                overflowY: getComputedStyle(node).overflowY
            })""")
            assert short_dialog_metrics["top"] >= 0 and short_dialog_metrics["bottom"] <= short_dialog_metrics["viewportHeight"] + 1, (
                f"confirmation dialog must fit after the Android keyboard reduces the viewport: {short_dialog_metrics}"
            )
            mobile.set_viewport_size({"width": 390, "height": 844})
            assert mobile.evaluate("document.querySelector('#confirmDialog').contains(document.activeElement)"), (
                "confirmation dialog must move keyboard focus inside itself"
            )
            mobile.keyboard.press("Escape")
            expect(dialog).not_to_be_visible()
            expect(file_sharing_button).to_be_focused()
            mobile.locator("#deviceChecksView [data-workflow-return]").click()
            expect(mobile.locator("#step1")).to_be_visible()
            expect(mobile.locator("body")).to_have_attribute("data-app-view", "workflow")
            expect(mobile.locator("#workspaceTools")).to_have_attribute("aria-label", "Open workspace tools")
            mobile.locator("#workspaceTools").click()
            expect(mobile.locator("#utilities-content")).to_be_visible()
            mobile.locator("#openGuideTools").click()
            expect(mobile.locator("#guideView")).to_be_visible()
            expect(mobile.locator("#guideView h1")).to_have_text("How to use Studio")
            expect(mobile.locator("#guideView h1")).to_be_focused()
            expect(mobile.locator("#deviceChecksView")).to_have_attribute("aria-hidden", "true")
            expect(mobile.locator("#guideView")).to_have_attribute("aria-hidden", "false")
            for section in ("guide-setup", "guide-workflow", "guide-signing", "guide-results",
                            "guide-tools", "guide-updates", "guide-troubleshoot"):
                expect(mobile.locator("#" + section)).to_be_attached()
            expect(mobile.locator("#guideView")).to_contain_text("On this phone · Offline")
            expect(mobile.locator("#guideView")).to_contain_text("GITHUB_RELEASE_REF")
            expect(mobile.locator("#guideView")).to_contain_text("android-devconsole --web")
            guide_anchor = mobile.locator('#guideView .guide-toc a[href="#guide-signing"]')
            expect(guide_anchor).to_be_visible()
            guide_anchor.click()
            expect(mobile.locator("#guide-signing")).to_be_attached()
            mobile.wait_for_function(
                "document.querySelector('#guide-signing').getBoundingClientRect().top < 300",
                timeout=4000
            )
            assert mobile.locator("#guide-signing").evaluate("(node) => node.getBoundingClientRect().top") < 300, (
                "guide table-of-contents links should move the selected section into view"
            )
            assert mobile.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), (
                "in-app guide should not overflow the mobile viewport horizontally"
            )
            mobile.locator("#guideView [data-workflow-return]").click()
            expect(mobile.locator("#step1")).to_be_visible()
            mobile.locator("#workspaceTools").click()
            mobile.locator("#openAdvancedTools").click()
            expect(mobile.locator("#advancedView")).to_be_visible()
            expect(mobile.locator("#advancedView h1")).to_be_focused()
            expect(mobile.locator("#utilityModeBar")).to_be_visible()
            expect(mobile.locator("#workspaceTools")).to_have_attribute("aria-label", "Back to build workflow")
            expect(mobile.locator("#settings")).to_be_attached()
            expect(mobile.locator("#maxConcurrentJobs")).to_have_value("5")
            mobile.locator("#maxConcurrentJobs").fill("7")
            mobile.locator("#saveConcurrencySettings").click()
            expect(mobile.locator("#concurrencyFeedback")).to_contain_text("Saved")
            assert server.concurrency_limit == 7, "the settings UI must persist the selected concurrency limit"
            mobile.locator("#advancedView [data-tool-home]").click()
            mobile.locator("#openAdvancedTools").click()
            expect(mobile.locator("#maxConcurrentJobs")).to_have_value("7")
            mobile.locator("#settings summary").click()
            expect(mobile.locator("#settings")).to_have_attribute("open", "")
            expect(mobile.locator("#ghStorePassword")).to_be_visible()
            mobile.locator("#settings summary").click()
            expect(mobile.locator("#settings")).not_to_have_attribute("open", "")
            mobile.locator("#advancedView [data-workflow-return]").click()
            expect(mobile.locator("#step1")).to_be_visible()
            mobile.wait_for_function("""() => {
                const content = document.querySelector("#workspace-content");
                const step = document.querySelector("#step1");
                return content && step &&
                    !content.classList.contains("surface-enter") &&
                    !step.classList.contains("step-enter");
            }""")
            mobile.wait_for_function("document.querySelectorAll('#toastRegion .toast').length === 0")
            mobile.screenshot(path=str(artifacts / "studio-mobile.png"), full_page=True)
            assert mobile.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "mobile viewport overflows horizontally"
            compact_workflow_metrics = mobile.evaluate("""() => ({
                width:document.documentElement.clientWidth,
                scrollWidth:document.documentElement.scrollWidth,
                stepperWidth:document.querySelector(".stepper").getBoundingClientRect().width,
                stepperContentWidth:document.querySelector(".stepper").scrollWidth,
                stepLabels:[...document.querySelectorAll(".stepmark .stepname")].map(n => n.textContent.trim()),
                smallestStep:[...document.querySelectorAll(".stepmark")].reduce((v,n) => Math.min(v,n.getBoundingClientRect().width),Infinity)
            })""")
            assert compact_workflow_metrics["scrollWidth"] <= compact_workflow_metrics["width"], (
                f"compact 320px/200% layout must not overflow: {compact_workflow_metrics}"
            )
            assert compact_workflow_metrics["stepperContentWidth"] <= compact_workflow_metrics["stepperWidth"] + 1, (
                f"all five workflow steps should stay visible at narrow widths: {compact_workflow_metrics}"
            )
            assert compact_workflow_metrics["stepLabels"] == ["Project","Branch","Sync","Build","Result"], (
                f"workflow labels must remain complete and in order: {compact_workflow_metrics}"
            )
            assert compact_workflow_metrics["smallestStep"] >= 40, (
                f"workflow steps must keep usable minimum widths: {compact_workflow_metrics}"
            )
            assert float(mobile.locator(".stepmark .stepname").first.evaluate("(node) => getComputedStyle(node).fontSize").replace("px", "")) >= 10, (
                "mobile workflow step labels should remain readable"
            )
            assert mobile.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--accent').trim()") == "#147968"
            assert mobile.locator("svg.icon use").count() >= 12
            icon_audit = mobile.evaluate("""() => {
                const symbols = new Set([...document.querySelectorAll("svg.icon-sprite symbol")].map(node => node.id));
                const references = [...document.querySelectorAll("svg use")].map(node =>
                    (node.getAttribute("href") || node.getAttribute("xlink:href") || "").replace(/^#/, "")
                ).filter(Boolean);
                const size = selector => {
                    const node = document.querySelector(selector);
                    const style = getComputedStyle(node);
                    return {width: parseFloat(style.width), height: parseFloat(style.height), flexShrink: style.flexShrink};
                };
                return {missing: references.filter(id => !symbols.has(id)),
                        normal: size("svg.icon:not(.small):not(.large)"),
                        small: size("svg.icon.small"), large: size("svg.icon.large")};
            }""")
            assert not icon_audit["missing"], f"SVG icons must resolve to a bundled symbol: {icon_audit['missing']}"
            assert icon_audit["normal"] == {"width": 17, "height": 17, "flexShrink": "0"}, icon_audit
            assert icon_audit["small"] == {"width": 15, "height": 15, "flexShrink": "0"}, icon_audit
            assert icon_audit["large"] == {"width": 22, "height": 22, "flexShrink": "0"}, icon_audit

            mobile.locator("#continue1").click()
            expect(mobile.locator("#step2")).to_be_visible()
            step_motion = mobile.locator("#step2").evaluate("(node) => ({animation: getComputedStyle(node).animationName, transition: getComputedStyle(document.querySelector('.stepmark.active')).transitionDuration})")
            assert step_motion["animation"] == "workflow-arrive", f"workflow navigation should animate the active step: {step_motion}"
            assert float(step_motion["transition"].split(",")[0].strip().removesuffix("s")) > 0, f"stepper state should transition smoothly: {step_motion}"
            expect(mobile.locator("#branchList .branch-item")).to_have_count(1)
            expect(mobile.locator("#branchList .branch-item.active .branch-name")).to_have_text("feature/latest")
            expect(mobile.locator("#branchList .branch-item.active")).to_have_attribute("aria-pressed", "true")
            expect(mobile.locator("#branchSelect")).to_have_value("feature/latest")
            branch_meta = mobile.locator("#branchList .branch-item").first.locator(".branch-meta").evaluate("""node => {
                const timestamp = node.querySelector("time");
                const date = new Date(1793600000 * 1000);
                return {
                    text: node.textContent.trim(),
                    datetime: timestamp?.dateTime || "",
                    expectedDatetime: date.toISOString(),
                    expectedLabel: new Intl.DateTimeFormat(undefined, {dateStyle: "medium", timeStyle: "medium"}).format(date)
                };
            }""")
            assert branch_meta["datetime"] == branch_meta["expectedDatetime"], branch_meta
            assert branch_meta["text"].startswith(
                "Remote branch · Last updated " + branch_meta["expectedLabel"]
            ), f"Step 2 branch rows should show the full local commit timestamp: {branch_meta}"
            mobile.locator("#branchList .branch-item").first.click()
            expect(mobile.locator("#continue2")).to_be_enabled()
            server.branch_fetch_scenarios = [["queued", "running", "failed"], ["queued", "running", "completed"]]
            mobile.locator("#fetchBranches").click()
            expect(mobile.locator("#continue2")).to_be_disabled()
            expect(mobile.locator("#operationDock")).to_be_visible()
            expect(mobile.locator("#operationStatus")).to_have_text("Running", timeout=5000)
            expect(mobile.locator("#branchNotice")).to_be_hidden()
            expect(mobile.locator("#continue2")).to_be_disabled()
            expect(mobile.locator("#branchNotice")).to_be_visible()
            expect(mobile.locator("#branchNotice")).to_contain_text("Remote branch fetch did not complete", timeout=5000)
            expect(mobile.locator("#operationDock")).to_be_hidden()
            expect(mobile.locator("#operationDetailsToggle")).to_be_hidden()
            expect(mobile.locator("#operationCopyLog")).to_be_hidden()
            expect(mobile.locator("#operationDismiss")).to_be_hidden()
            expect(mobile.locator("#branchFetchDetails")).not_to_have_attribute("open", "")
            expect(mobile.locator("#branchFetchDiagnostic")).to_contain_text("CURRENT RUN FAILED")
            expect(mobile.locator("#continue2")).to_be_disabled()
            expect(mobile.locator("#fetchBranches")).to_be_enabled()
            mobile.locator("#fetchBranches").click()
            expect(mobile.locator("#continue2")).to_be_disabled()
            expect(mobile.locator("#operationDock")).to_be_visible()
            expect(mobile.locator("#operationStatus")).to_have_text("Running", timeout=5000)
            expect(mobile.locator("#branchNotice")).to_be_hidden()
            expect(mobile.locator("#continue2")).to_be_disabled()
            expect(mobile.locator("#continue2")).to_be_enabled(timeout=5000)
            expect(mobile.locator("#branchNotice")).to_be_hidden()
            expect(mobile.locator("#operationDock")).to_be_hidden()
            expect(mobile.locator("#operationDetailsToggle")).to_be_hidden()
            expect(mobile.locator("#operationCopyLog")).to_be_hidden()
            expect(mobile.locator("#operationDismiss")).to_be_hidden()
            mobile.locator("#continue2").click()
            expect(mobile.locator("#step3")).to_be_visible()
            expect(mobile.locator("#operationDock")).to_be_hidden()
            expect(mobile.locator("#continue3")).to_be_disabled()
            server.sync_scenarios = [["queued", "running", "failed"], ["queued", "running", "completed"]]
            mobile.locator("#syncSource").click()
            expect(mobile.locator("#syncState")).to_have_text("Running", timeout=5000)
            expect(mobile.locator("#continue3")).to_be_disabled()
            expect(mobile.locator("#syncState")).to_have_text("Not ready", timeout=5000)
            expect(mobile.locator("#continue3")).to_be_disabled()
            expect(mobile.locator("#operationDock")).to_be_visible()
            expect(mobile.locator("#operationDetailsToggle")).to_be_visible()
            expect(mobile.locator("#operationCopyLog")).to_be_hidden()
            expect(mobile.locator("#operationDismiss")).to_be_visible()
            mobile.locator("#operationDetailsToggle").click()
            expect(mobile.locator("#operationCopyLog")).to_be_visible()
            mobile.locator("#operationDismiss").click()
            expect(mobile.locator("#operationDock")).to_be_hidden()
            mobile.locator("#syncSource").click()
            expect(mobile.locator("#syncState")).to_have_text("Running", timeout=5000)
            expect(mobile.locator("#continue3")).to_be_disabled()
            expect(mobile.locator("#continue3")).to_be_enabled(timeout=5000)
            expect(mobile.locator("#syncStats")).to_be_hidden()
            assert "feature/latest" in mobile.locator("#syncTimestamp").evaluate("(node) => node.textContent")
            assert mobile.locator("#syncTimestamp").get_attribute("datetime"), "successful sync should expose a machine-readable timestamp"
            assert mobile.locator("#syncTimestamp").get_attribute("title").startswith("Last successful sync:")
            expect(mobile.locator("#syncFeedback")).to_be_hidden()
            expect(mobile.locator("#operationDock")).to_be_hidden()
            expect(mobile.locator("#operationTask")).to_be_hidden()
            mobile.locator("#continue3").click()
            expect(mobile.locator("#step4")).to_be_visible()
            expect(mobile.locator("#operationDock")).to_be_hidden()
            expect(mobile.locator("#modeNote")).to_be_visible()
            expect(mobile.locator("#modeNote")).to_contain_text("download missing Gradle dependencies")
            mobile.locator('input[name="executionMode"][value="github"]').check()
            expect(mobile.locator("#modeNote")).to_be_hidden()
            expect(mobile.locator("#workflowPanel")).to_be_visible()
            workflow_trigger = mobile.locator("#workflowSelectPickerTrigger")
            expect(workflow_trigger).to_contain_text("Test workflow", timeout=5000)
            workflow_trigger.click()
            workflow_menu = mobile.locator("#workflowSelectPickerMenu")
            workflow_search = workflow_menu.locator(".studio-select-search")
            expect(workflow_search).to_be_visible()
            assert mobile.evaluate("document.activeElement.id") != "workflowSelectPickerSearch", (
                "opening a searchable dropdown on a phone should not summon the keyboard before the user taps Search"
            )
            workflow_search.fill("Release QA")
            mobile.set_viewport_size({"width": 390, "height": 340})
            mobile.evaluate("""() => {
                window.dispatchEvent(new Event("resize"));
                if (window.visualViewport) window.visualViewport.dispatchEvent(new Event("resize"));
            }""")
            mobile.wait_for_function("""() => {
                const menu = document.querySelector("#workflowSelectPickerMenu");
                const viewport = window.visualViewport;
                return menu && parseFloat(getComputedStyle(menu).maxHeight) <=
                    Math.min(window.innerHeight, viewport ? viewport.height : window.innerHeight) * .56;
            }""", timeout=4000)
            keyboard_menu_metrics = workflow_menu.evaluate("""node => {
                const rect = node.getBoundingClientRect();
                const viewport = window.visualViewport;
                const visibleTop = viewport ? Math.max(0, viewport.offsetTop) : 0;
                const visibleBottom = visibleTop + (viewport ? viewport.height : window.innerHeight);
                return {position: getComputedStyle(node).position, top: rect.top, bottom: rect.bottom,
                        visibleTop, visibleBottom, menuMaxHeight: getComputedStyle(node).maxHeight};
            }""")
            assert keyboard_menu_metrics["position"] == "fixed", (
                f"dropdown should detach from document flow while open: {keyboard_menu_metrics}"
            )
            assert keyboard_menu_metrics["top"] >= keyboard_menu_metrics["visibleTop"] + 8, (
                f"dropdown must remain below the visible viewport's top edge: {keyboard_menu_metrics}"
            )
            assert keyboard_menu_metrics["bottom"] <= keyboard_menu_metrics["visibleBottom"] - 8, (
                f"dropdown must remain above the keyboard/visible viewport bottom: {keyboard_menu_metrics}"
            )
            mobile.set_viewport_size({"width": 390, "height": 844})
            release_qa_option = workflow_menu.locator('[data-value=".github/workflows/release-qa.yml"]')
            expect(release_qa_option).to_be_visible()
            release_qa_option.click()
            expect(mobile.locator("#workflowSelect")).to_have_value(".github/workflows/release-qa.yml")
            expect(mobile.locator("#workflowSelect option:checked")).to_have_text("Release QA")
            expect(mobile.locator(".workflow-file-inline")).to_be_hidden()
            expect(mobile.locator("#workflowFilePath")).to_be_hidden()
            expect(workflow_trigger).to_contain_text("Release QA")
            expect(workflow_trigger.locator(".studio-select-value")).to_have_attribute("title", "Release QA")
            workflow_value_metrics = workflow_trigger.locator(".studio-select-value").evaluate("""node => ({
                whiteSpace: getComputedStyle(node).whiteSpace,
                overflow: getComputedStyle(node).overflow,
                textOverflow: getComputedStyle(node).textOverflow
            })""")
            assert workflow_value_metrics == {
                "whiteSpace": "nowrap", "overflow": "hidden", "textOverflow": "ellipsis"
            }, f"long selected values should truncate without stretching dropdown controls: {workflow_value_metrics}"
            expect(mobile.locator("#step4")).to_be_visible()
            jdk_panel = mobile.locator("#jdkPanel")
            expect(jdk_panel).to_be_hidden()  # GitHub Actions does not expose local Java controls.
            mobile.locator('input[name="executionMode"][value="offline"]').check()
            expect(jdk_panel).to_be_visible()
            expect(mobile.locator("#jdkFeedback")).to_contain_text("Project-compatible JDK detected.")
            assert mobile.locator("#stepper").get_attribute("aria-label").endswith("Build")
            mobile.screenshot(path=str(artifacts / "studio-jdk-mobile.png"), full_page=True)
            mobile.locator('input[name="executionMode"][value="github"]').check()
            expect(jdk_panel).to_be_hidden()
            expect(mobile.locator("#projectValidationOption")).to_be_hidden()
            expect(mobile.locator("#workflowPanel")).to_be_visible()
            build_trigger = mobile.locator("#buildKindPickerTrigger")
            build_trigger.click()
            build_menu = mobile.locator("#buildKindPickerMenu")
            expect(build_menu).to_be_visible()
            build_menu.locator('[data-value="release"]').click()
            expect(mobile.locator("#buildKind")).to_have_value("release")
            expect(build_trigger).to_contain_text("Release APK")
            expect(mobile.locator("#releaseSigningContext")).to_contain_text("GitHub Release must use")
            expect(mobile.locator("#createReleaseKeyDetails")).to_be_visible()
            expect(mobile.locator("#createReleaseKeyDetails summary")).to_be_visible()
            workflow_corner_radii = mobile.evaluate(
                """() => {
                    const radius = selector => {
                        const node = document.querySelector(selector);
                        return node ? parseFloat(getComputedStyle(node).borderTopLeftRadius) : -1;
                    };
                    return {
                        workspace: radius("#workspace-content"),
                        java: radius("#jdkPanel"),
                        releaseSigning: radius("#releaseSigningPanel")
                    };
                }"""
            )
            assert workflow_corner_radii["workspace"] >= 20, f"build workspace should retain rounded outer corners: {workflow_corner_radii}"
            assert workflow_corner_radii["java"] >= 16, f"Java card should retain rounded corners: {workflow_corner_radii}"
            assert workflow_corner_radii["releaseSigning"] >= 16, f"Release signing card should retain rounded corners: {workflow_corner_radii}"
            expect(mobile.locator("#saveReleaseKeyToDevice")).to_be_hidden()
            mobile.locator("#createReleaseKeyDetails summary").click()
            expect(mobile.locator("#newReleaseKeyPath")).to_be_visible()
            expect(mobile.locator("#newReleaseKeyAlias")).to_be_visible()
            expect(mobile.locator("#newReleaseKeyValidity")).to_have_value("25")
            for field_id in ("newReleaseFirstName", "newReleaseLastName", "newReleaseUnit",
                             "newReleaseOrganization", "newReleaseCity", "newReleaseState",
                             "newReleaseCountry", "newReleaseStorePasswordConfirm",
                             "newReleaseKeyPassword", "newReleaseKeyPasswordConfirm"):
                expect(mobile.locator("#" + field_id)).to_be_visible()
            release_file = mobile.locator("#releaseKeystoreFile")
            release_alias = mobile.locator("#releaseKeyAlias")
            expect(release_file).to_be_visible()
            theme.select_option("dark")
            expect(theme).to_have_value("dark")
            dark_release_palette = mobile.evaluate("""() => {
                const file = document.querySelector("#releaseKeystoreFile");
                const alias = document.querySelector("#releaseKeyAlias");
                const warning = document.querySelector("#releaseSigningNotice");
                const hint = document.querySelector("#releaseSigningFeedback");
                const style = node => {
                    const css = getComputedStyle(node);
                    return {background: css.backgroundColor, color: css.color, border: css.borderColor};
                };
                return {file: style(file), alias: style(alias), warning: style(warning), hint: style(hint)};
            }""")
            assert dark_release_palette["file"]["background"] == "rgb(27, 32, 37)", (
                f"release keystore file input should use the dark surface: {dark_release_palette}"
            )
            assert dark_release_palette["alias"]["background"] == "rgb(27, 32, 37)"
            assert dark_release_palette["alias"]["color"] == "rgb(237, 240, 243)"
            assert dark_release_palette["warning"]["background"] == "rgba(146, 96, 29, 0.2)", (
                f"dark warning surfaces should retain the translucent semantic glass treatment: {dark_release_palette}"
            )
            assert dark_release_palette["warning"]["color"] == "rgb(232, 200, 144)"
            theme.select_option("light")
            expect(theme).to_have_value("light")
            light_release_palette = mobile.evaluate("""() => ({
                fileBackground: getComputedStyle(document.querySelector("#releaseKeystoreFile")).backgroundColor,
                aliasBackground: getComputedStyle(document.querySelector("#releaseKeyAlias")).backgroundColor,
                warningBackground: getComputedStyle(document.querySelector("#releaseSigningNotice")).backgroundColor
            })""")
            assert light_release_palette == {
                "fileBackground": "rgba(255, 255, 255, 0.86)",
                "aliasBackground": "rgba(255, 255, 255, 0.86)",
                "warningBackground": "rgb(255, 245, 223)"
            }, f"release signing should return cleanly to the light glass palette: {light_release_palette}"
            mobile.locator('input[name="executionMode"][value="online"]').check()
            expect(mobile.locator("#projectValidationOption")).to_be_visible()
            expect(mobile.locator("#runProjectValidation")).to_be_enabled()
            expect(mobile.locator("#projectValidationHelp")).to_have_text("Runs this project’s checks before building.")
            expect(mobile.locator("#runProjectValidation")).not_to_be_checked()
            expect(mobile.locator("#step4")).to_be_visible()
            build_trigger.click()
            build_menu.locator('[data-value="build"]').click()
            expect(mobile.locator("#buildKind")).to_have_value("build")
            mobile.locator("#startBuild").click()
            expect(mobile.locator("#progressStatus")).to_have_text("Completed", timeout=8000)
            assert mobile.evaluate("localStorage.getItem('devconsole.lastRunProjectSlug.v1')") == "browser-qa", (
                "an accepted build should persist its project as the default for the next session"
            )
            expect(mobile.locator("#progressActivity")).to_have_attribute("data-state", "completed")
            activity_finish = mobile.locator("#progressActivity span").evaluate("(node) => ({animation: getComputedStyle(node).animationName, width: node.getBoundingClientRect().width})")
            assert activity_finish["animation"] == "none" and activity_finish["width"] > 0, (
                f"completed builds should settle the indeterminate activity indicator: {activity_finish}"
            )
            expect(mobile.locator("#viewResult")).to_be_enabled()
            mobile.locator("#viewResult").click()
            expect(mobile.locator("#resultHeading")).to_have_text("Build completed")
            expect(mobile.locator("#resultLogDetails")).not_to_have_attribute("open", "")
            expect(mobile.locator("#artifactOverviewStatus")).to_have_text("2 available")
            expect(mobile.locator("#artifactOverview")).to_have_text("From the latest successful build.")
            expect(mobile.locator("#resultSummary")).to_have_text("Available artifacts are listed below.")
            expect(mobile.locator("#artifactResultsCard .artifact-entry:visible")).to_have_count(2)
            expect(mobile.locator("#artifactLearnMore")).to_have_count(0)
            debug_path_details = mobile.locator("#debugArtifactDetails")
            expect(debug_path_details).to_be_visible()
            expect(debug_path_details).to_have_class(re.compile("artifact-path-detail"))
            expect(debug_path_details.locator("summary")).to_be_visible()
            expect(debug_path_details.locator("#debugPath")).to_be_hidden()
            debug_path_details.locator("summary").click()
            expect(debug_path_details.locator("#debugPath")).to_be_visible()
            expect(debug_path_details.locator("#debugPath")).to_contain_text("app-debug.apk")
            expect(debug_path_details.locator("#copyDebugPath")).to_be_enabled()
            expect(mobile.locator("#releaseArtifactDetails")).to_be_hidden()
            expect(mobile.locator("#aabArtifactCard")).to_be_visible()
            expect(mobile.locator("#aabArtifactMeta")).to_contain_text("app-release.aab")
            expect(mobile.locator("#downloadAab")).to_be_enabled()
            expect(mobile.locator("#aabCopyHint")).to_contain_text("cannot be installed directly")
            with mobile.expect_download() as aab_download_info:
                mobile.locator("#downloadAab").click()
            aab_download = aab_download_info.value
            assert aab_download.suggested_filename == "app-release.aab"
            expect(mobile.locator("#resultStatus")).to_have_class(re.compile("status-result-success"))
            assert mobile.locator("#copyDebug").evaluate("(node) => node.classList.contains('green')")
            expect(mobile.locator("#copyDebug")).to_be_enabled()
            expect(mobile.locator("#debugCopyHint")).to_contain_text("Ready to copy into Android Downloads")
            expect(mobile.locator("#copyRelease")).to_be_disabled()
            expect(mobile.locator("#releaseArtifactCard")).to_be_hidden()
            mobile.locator("#copyDebug").click()
            expect(mobile.locator("#installFeedback")).to_contain_text("copied to Android Downloads")
            expect(mobile.locator("#installFeedback")).to_have_class(re.compile("ok"))
            expect(mobile.locator("#debugCopyHint")).to_contain_text("Copied to Android Downloads")
            expect(mobile.locator("#operationDock")).to_be_hidden()
            expect(mobile.locator("#operationDetailsToggle")).to_be_hidden()
            expect(mobile.locator("#operationCopyLog")).to_be_hidden()
            expect(mobile.locator("#operationDismiss")).to_be_hidden()
            expect(mobile.locator("#installDiagnostics")).to_be_visible()
            expect(mobile.locator("#copyInstallLog")).to_be_visible()
            expect(mobile.locator("#installLog")).not_to_be_empty()
            mobile.locator("#buildAgain").click()
            expect(mobile.locator("#step4")).to_be_visible()
            server.build_scenarios.append({"poll_statuses": ["queued", "running", "failed"]})
            mobile.locator("#startBuild").click()
            expect(mobile.locator("#progressStatus")).to_have_text("Failed", timeout=8000)
            mobile.locator("#viewResult").click()
            expect(mobile.locator("#resultHeading")).to_have_text("Build failed")
            expect(mobile.locator("#artifactResultsCard .artifact-entry:visible")).to_have_count(0)
            expect(mobile.locator("#artifactOverview")).to_contain_text("Outputs from earlier builds are not shown as current results")
            expect(mobile.locator("#debugArtifactCard")).to_be_hidden()
            expect(mobile.locator("#aabArtifactCard")).to_be_hidden()
            expect(mobile.locator("#step5")).to_be_visible()
            expect(mobile.locator("#workspaceTools")).to_be_disabled()
            expect(mobile.locator("#newWorkflow")).to_be_visible()
            expect(mobile.locator("#newWorkflow")).to_be_enabled()
            assert mobile.evaluate("sessionStorage.getItem('devconsole.lastBuildJobId.browser-qa')"), (
                "a failed build must retain its workflow lock and resume pointer"
            )
            mobile.reload(wait_until="load")
            expect(mobile.locator("#step1")).to_be_visible()
            expect(mobile.locator("#step5")).to_have_attribute("aria-hidden", "true")
            mobile.locator("#refresh").click()
            expect(mobile.locator("#step1")).to_be_visible()
            mobile.locator("#workspaceTools").click()
            mobile.locator("#openHistoryTools").click()
            expect(mobile.locator("#historyView")).to_be_visible()
            expect(mobile.locator("#historyView h1")).to_be_focused()
            expect(mobile.locator("#historyView")).to_have_attribute("aria-hidden", "false")
            expect(mobile.locator("#advancedView")).to_have_attribute("aria-hidden", "true")
            expect(mobile.locator("#historyList")).to_contain_text("Local Online: build")
            expect(mobile.locator("#historyList")).to_contain_text("app-debug.apk")
            mobile.reload(wait_until="load")
            expect(mobile.locator("#historyView")).to_be_visible()
            expect(mobile.locator("#historyList")).to_contain_text("Local Online: build")
            artifact_rows = mobile.locator("#historyList article", has_text="Local Online: build").locator(".history-artifacts li")
            expect(artifact_rows).to_have_count(2)
            artifact_downloads = artifact_rows.locator("button", has_text="Download")
            expect(artifact_downloads).to_have_count(2)
            for index in range(2):
                download_button = artifact_downloads.nth(index)
                metrics = download_button.evaluate("""node => ({
                    whiteSpace: getComputedStyle(node).whiteSpace,
                    width: node.getBoundingClientRect().width,
                    scrollWidth: node.scrollWidth,
                    clientWidth: node.clientWidth
                })""")
                assert metrics["whiteSpace"] == "nowrap", f"artifact download label wraps: {metrics}"
                assert metrics["width"] >= 88, f"artifact download button is too narrow: {metrics}"
                assert metrics["scrollWidth"] <= metrics["clientWidth"] + 1, (
                    f"artifact download label is clipped: {metrics}"
                )
            history_scroll = mobile.locator("#historyList").evaluate("""node => ({
                maxHeight: getComputedStyle(node).maxHeight,
                overflowY: getComputedStyle(node).overflowY
            })""")
            assert history_scroll == {"maxHeight": "none", "overflowY": "visible"}, (
                f"history should use the page scroll instead of a nested scroll box: {history_scroll}"
            )
            history_artifact_item = mobile.locator("#historyList article:has(.history-artifacts li)").first
            history_status = history_artifact_item.locator(".history-status")
            history_artifact_text = history_artifact_item.locator(".history-artifacts li").first
            theme.select_option("dark")
            expect(theme).to_have_value("dark")
            expect(history_artifact_item).to_have_css("border-color", "rgb(52, 70, 61)")
            dark_history_palette = mobile.evaluate("""() => {
                const panel = document.querySelector("#historyView .history-panel");
                const item = document.querySelector("#historyList article:has(.history-artifacts li)");
                const status = item.querySelector(".history-status");
                const artifact = item.querySelector(".history-artifacts li");
                const style = (node, pseudo = false) => {
                    const css = pseudo ? getComputedStyle(node, "::before") : getComputedStyle(node);
                    return {
                        background: css.backgroundColor,
                        color: css.color,
                        border: css.borderColor,
                        opacity: css.opacity,
                        display: css.display,
                        visibility: css.visibility,
                        content: css.content,
                        position: css.position,
                        zIndex: css.zIndex
                    };
                };
                const rect = panel.getBoundingClientRect();
                const probe = document.elementFromPoint(rect.left + 8, rect.top + 8);
                const tokenProbe = document.createElement("span");
                tokenProbe.style.backgroundColor = "var(--glass-panel)";
                document.body.append(tokenProbe);
                const panelSurfaceToken = getComputedStyle(tokenProbe).backgroundColor;
                tokenProbe.remove();
                return {
                    panel: style(panel),
                    panelSurface: style(panel, true),
                    panelSurfaceToken,
                    item: style(item),
                    status: style(status),
                    artifact: style(artifact),
                    surfaceRect: (() => {
                        const css = getComputedStyle(panel, "::before");
                        return {
                            width: css.width,
                            height: css.height,
                            top: css.top,
                            right: css.right,
                            bottom: css.bottom,
                            left: css.left,
                            pointerEvents: css.pointerEvents
                        };
                    })(),
                    panelRect: {width: rect.width, height: rect.height},
                    hitTestInsidePanel: !!probe && (probe === panel || panel.contains(probe))
                };
            }""")
            assert dark_history_palette["panel"]["background"] == "rgba(0, 0, 0, 0)", (
                f"glass host should remain transparent so its backdrop layer supplies the visible surface: {dark_history_palette}"
            )
            assert dark_history_palette["panelSurface"]["background"] == dark_history_palette["panelSurfaceToken"], (
                f"build history visible glass layer should match the shared translucent glass-panel token: {dark_history_palette}"
            )
            dark_panel_alpha = (dark_history_palette["panelSurface"]["background"].rsplit(",", 1)[-1]
                                .strip().rstrip(")"))
            assert float(dark_panel_alpha) < 1, (
                f"dark history panel should retain its translucent glass fill: {dark_history_palette}"
            )
            assert dark_history_palette["panelSurface"]["display"] != "none"
            assert dark_history_palette["panelSurface"]["visibility"] == "visible"
            assert float(dark_history_palette["panelSurface"]["opacity"]) > 0
            assert dark_history_palette["panelSurface"]["content"] == '""'
            assert dark_history_palette["panelSurface"]["position"] == "absolute"
            assert dark_history_palette["surfaceRect"]["width"] != "0px"
            assert dark_history_palette["surfaceRect"]["height"] != "0px"
            assert dark_history_palette["surfaceRect"]["pointerEvents"] == "none"
            assert dark_history_palette["panelRect"]["width"] > 0
            assert dark_history_palette["panelRect"]["height"] > 0
            assert dark_history_palette["hitTestInsidePanel"], (
                f"history panel should retain its interactive contents above a non-interactive glass surface: {dark_history_palette}"
            )
            assert dark_history_palette["item"]["background"] == "rgb(26, 36, 32)"
            assert dark_history_palette["item"]["border"] == "rgb(52, 70, 61)", f"dark history item border should use the glass token: {dark_history_palette}"
            assert dark_history_palette["status"]["background"] == "rgb(25, 61, 42)"
            assert dark_history_palette["status"]["color"] == "rgb(117, 211, 156)"
            assert dark_history_palette["artifact"]["color"] == "rgb(237, 240, 243)"
            theme.select_option("light")
            expect(theme).to_have_value("light")
            expect(history_artifact_item).to_have_css("border-color", "rgb(220, 230, 224)")
            light_history_palette = mobile.evaluate("""() => {
                const panel = document.querySelector("#historyView .history-panel");
                const item = document.querySelector("#historyList article:has(.history-artifacts li)");
                const status = item.querySelector(".history-status");
                const artifact = item.querySelector(".history-artifacts li");
                const style = (node, pseudo = false) => {
                    const css = pseudo ? getComputedStyle(node, "::before") : getComputedStyle(node);
                    return {
                        background: css.backgroundColor,
                        color: css.color,
                        border: css.borderColor,
                        opacity: css.opacity,
                        display: css.display,
                        visibility: css.visibility,
                        content: css.content,
                        position: css.position
                    };
                };
                const tokenProbe = document.createElement("span");
                tokenProbe.style.backgroundColor = "var(--glass-panel)";
                document.body.append(tokenProbe);
                const panelSurfaceToken = getComputedStyle(tokenProbe).backgroundColor;
                tokenProbe.remove();
                return {
                    panel: style(panel),
                    panelSurface: style(panel, true),
                    panelSurfaceToken,
                    item: style(item),
                    status: style(status),
                    artifact: style(artifact)
                };
            }""")
            assert light_history_palette["panel"]["background"] == "rgba(0, 0, 0, 0)", (
                f"light glass host should remain transparent so its backdrop layer supplies the visible surface: {light_history_palette}"
            )
            assert light_history_palette["panelSurface"]["background"] == light_history_palette["panelSurfaceToken"], (
                f"light history visible glass layer should match the shared translucent glass-panel token: {light_history_palette}"
            )
            light_panel_alpha = (light_history_palette["panelSurface"]["background"].rsplit(",", 1)[-1]
                                 .strip().rstrip(")"))
            assert float(light_panel_alpha) < 1, (
                f"light history panel should retain its translucent glass fill: {light_history_palette}"
            )
            assert light_history_palette["panelSurface"]["display"] != "none"
            assert light_history_palette["panelSurface"]["visibility"] == "visible"
            assert float(light_history_palette["panelSurface"]["opacity"]) > 0
            assert light_history_palette["panelSurface"]["content"] == '""'
            assert light_history_palette["panelSurface"]["position"] == "absolute"
            assert light_history_palette["item"]["background"] == "rgb(255, 255, 255)"
            assert light_history_palette["item"]["border"] == "rgb(220, 230, 224)"
            assert light_history_palette["status"]["background"] == "rgb(232, 245, 237)"
            assert light_history_palette["status"]["color"] == "rgb(24, 115, 79)"
            assert light_history_palette["artifact"]["color"] == "rgb(32, 38, 45)"
            run_link = mobile.locator("#historyList a", has_text="Open GitHub Actions run")
            expect(run_link).to_have_attribute(
                "href", "https://github.com/example/android-app/actions/runs/123456789"
            )
            expect(run_link).to_have_attribute("target", "_blank")
            expect(run_link).to_have_attribute("rel", "noopener noreferrer")
            invalid_fixture = mobile.locator("#historyList article", has_text="Invalid run link fixture")
            expect(invalid_fixture.locator("a", has_text="Open GitHub Actions run")).to_have_count(0)
            with mobile.expect_download(timeout=5000) as download_info:
                mobile.locator("#historyList button", has_text="Download").first.click()
            download = download_info.value
            assert download.suggested_filename == "app-debug.apk"
            mobile.locator("#historyView [data-workflow-return]").click()
            expect(mobile.locator("#step1")).to_be_visible()
            assert mobile.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "mobile workflow overflows horizontally"
            mobile.emulate_media(reduced_motion="reduce")
            reduced_transition = mobile.locator("#continue1").evaluate("(node) => getComputedStyle(node).transitionDuration")
            assert float(reduced_transition.replace("s", "")) <= 0.00002, (
                f"reduced-motion transition duration is not reduced: {reduced_transition}"
            )
            mobile.locator("#workspaceTools").click()
            reduced_view_animation = mobile.locator("#utilities-content").evaluate("(node) => getComputedStyle(node).animationDuration")
            reduced_view_seconds = (float(reduced_view_animation.removesuffix("ms")) / 1000
                                   if reduced_view_animation.endswith("ms")
                                   else float(reduced_view_animation.removesuffix("s")))
            assert reduced_view_seconds <= 0.00002, (
                f"workspace page motion must respect reduced-motion: {reduced_view_animation}"
            )
            expect(mobile.locator("#utilityHome")).to_be_visible()
            mobile.emulate_media(reduced_motion="no-preference")
            mobile.set_viewport_size({"width": 844, "height": 390})
            assert mobile.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), (
                "landscape viewport overflows horizontally"
            )
            mobile.add_style_tag(content="html { font-size: 200% !important; }")
            assert mobile.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), (
                "200% text scaling causes horizontal overflow"
            )
            mobile.set_viewport_size({"width": 320, "height": 640})
            narrow_layout = mobile.evaluate("""() => {
                const brand = document.querySelector(".brand").getBoundingClientRect();
                const actions = document.querySelector(".top-actions").getBoundingClientRect();
                const overlap = !(brand.right <= actions.left || brand.bottom <= actions.top ||
                                  actions.bottom <= brand.top || actions.right <= brand.left);
                return {scrollWidth: document.documentElement.scrollWidth, width: innerWidth,
                        overlap, brand, actions};
            }""")
            assert narrow_layout["scrollWidth"] <= narrow_layout["width"], (
                f"320px viewport with 200% text must not scroll horizontally: {narrow_layout}"
            )
            assert not narrow_layout["overlap"], f"header brand and controls must not overlap: {narrow_layout}"
            small_touch = mobile.locator("#themeSelectPickerTrigger").evaluate("(node) => node.getBoundingClientRect().height")
            assert small_touch >= 44, f"theme selector trigger should remain a comfortable touch target: {small_touch}"
            short_targets = mobile.locator('button, summary, [role="button"], a.btn').evaluate_all("""nodes =>
                nodes.filter(node => node.getClientRects().length).map(node => ({
                    tag: node.tagName, id: node.id, label: (node.getAttribute("aria-label") || node.textContent || "").trim().slice(0, 40),
                    height: node.getBoundingClientRect().height
                })).filter(item => item.height < 44)
            """)
            assert not short_targets, f"visible compact controls must retain 44px hit areas: {short_targets}"

            desktop = browser.new_page(viewport={"width": 1365, "height": 900}, device_scale_factor=1)
            desktop.goto(base, wait_until="load")
            expect(desktop.locator("#projectSummary .card-title")).to_have_text("Browser QA Project")
            desktop_manage = desktop.locator("#studioUpdates .update-controls")
            desktop_manage.locator("summary").click()
            expect(desktop_manage).to_have_attribute("open", "")
            expect(desktop.locator("#studioUpdates")).to_have_class(re.compile("manage-open"))
            desktop_manage_layout = desktop.locator("#studioUpdates").evaluate("""host => {
                const menu = host.querySelector(".update-controls-body");
                const stepper = document.querySelector("#stepper");
                const body = menu.getBoundingClientRect(), workflow = stepper.getBoundingClientRect();
                const hostRect = host.getBoundingClientRect();
                return {
                    position: getComputedStyle(menu).position,
                    bodyBottom: body.bottom,
                    workflowTop: workflow.top,
                    gap: workflow.top - body.bottom,
                    workflowAfterPanel: workflow.top >= hostRect.bottom - 1
                };
            }""")
            assert desktop_manage_layout["position"] == "static", (
                f"desktop Manage panel must remain in normal document flow: {desktop_manage_layout}"
            )
            assert desktop_manage_layout["gap"] >= 0 and desktop_manage_layout["workflowAfterPanel"], (
                f"desktop Manage panel must push the workflow down without covering it: {desktop_manage_layout}"
            )
            desktop.screenshot(path=str(artifacts / "studio-manage-desktop.png"), full_page=True)
            desktop_manage.locator("summary").click()
            expect(desktop_manage).not_to_have_attribute("open", "")
            expect(desktop.locator("#studioUpdates")).not_to_have_class(re.compile("manage-open"))
            desktop.screenshot(path=str(artifacts / "studio-desktop.png"), full_page=True)
            assert desktop.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "desktop viewport overflows horizontally"
            assert desktop.locator(".stepmark").count() == 5

            # Backup & Restore stays compact and exposes saved-backup management immediately.
            backup_page = browser.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=1, has_touch=True)
            saved_backup = {
                "name": "termux-devconsole-20261115T100000Z.tar.gz.gpg",
                "relative_path": "TermuxPortable/termux-devconsole-20261115T100000Z.tar.gz.gpg",
                "size_bytes": 123456,
                "created_at": "2026-11-15T10:00:00+00:00",
                "checksum_present": True,
            }
            backup_state = {"deleted": False, "delete_payloads": []}

            def list_backups(route):
                items = [] if backup_state["deleted"] else [saved_backup]
                route.fulfill(status=200, content_type="application/json", body=json.dumps({
                    "items": items, "total_bytes": sum(item["size_bytes"] for item in items),
                    "relative_folder": "TermuxPortable",
                }))

            def delete_backup(route):
                backup_state["delete_payloads"].append(route.request.post_data_json)
                backup_state["deleted"] = True
                route.fulfill(status=200, content_type="application/json", body=json.dumps({"ok": True}))

            backup_page.route("**/api/backups*", list_backups)
            backup_page.route("**/api/backup/delete", delete_backup)
            backup_page.goto(base, wait_until="load")
            backup_page.locator("#workspaceTools").click()
            backup_page.locator("#openBackupTools").click()
            expect(backup_page.locator("#backupView")).to_be_visible()
            expect(backup_page.locator("#backupSnapshotList")).to_contain_text(saved_backup["name"])
            expect(backup_page.locator("#backupSnapshotManager")).to_be_visible()
            expect(backup_page.locator(".backup-safety-note")).to_contain_text("passphrase")
            expect(backup_page.locator(".backup-inventory")).to_have_count(0)
            expect(backup_page.locator("#toolchainDoctorDetails")).to_have_count(0)
            create_backup = backup_page.locator("#backupCreateDetails")
            expect(create_backup).not_to_have_attribute("open", "")
            expect(backup_page.locator("#backupRestoreDetails")).not_to_have_attribute("open", "")
            expect(backup_page.locator("#backupDestinationPath")).to_be_hidden()
            backup_layers = backup_page.evaluate(
                """() => ({
                    shellFilter: getComputedStyle(document.querySelector("#utilities-content")).backdropFilter,
                    safetyFilter: getComputedStyle(document.querySelector(".backup-safety-note")).backdropFilter,
                    createCardFilter: getComputedStyle(document.querySelector("#backupCreateDetails")).backdropFilter,
                    createCardShadow: getComputedStyle(document.querySelector("#backupCreateDetails")).boxShadow,
                    safetyRadius: parseFloat(getComputedStyle(document.querySelector(".backup-safety-note")).borderTopLeftRadius),
                    createCardRadius: parseFloat(getComputedStyle(document.querySelector("#backupCreateDetails")).borderTopLeftRadius),
                    createCardBackground: getComputedStyle(document.querySelector("#backupCreateDetails")).backgroundImage
                })"""
            )
            assert backup_layers["shellFilter"] == "none", f"backup view wrapper must not stack a glass layer: {backup_layers}"
            assert backup_layers["safetyFilter"] == "none", f"backup safety notice must use a stable mobile surface: {backup_layers}"
            assert backup_layers["createCardFilter"] == "none", f"backup card must use a stable mobile surface: {backup_layers}"
            assert backup_layers["createCardShadow"] == "none", f"backup card shadow must not bleed across adjacent content: {backup_layers}"
            assert backup_layers["safetyRadius"] >= 14, f"backup safety notice should remain rounded: {backup_layers}"
            assert backup_layers["createCardRadius"] >= 16, f"backup create card should remain rounded: {backup_layers}"
            assert "linear-gradient" in backup_layers["createCardBackground"], f"backup cards must retain layered surfaces: {backup_layers}"
            expect(backup_page.locator("#backupPassphrase")).to_be_hidden()
            expect(backup_page.locator("#backupLocalPath")).to_be_hidden()
            assert backup_page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "backup screen overflows on mobile"
            backup_page.screenshot(path=str(artifacts / "studio-backup-mobile.png"), full_page=True)
            backup_page.locator("#refreshBackupSnapshots").click()
            expect(backup_page.locator("#backupSnapshotSummary")).to_contain_text("1 backup")
            delete_button = backup_page.locator("#backupSnapshotList .backup-snapshot-delete")
            expect(delete_button).to_be_visible()
            delete_button.click()
            expect(backup_page.locator("#confirmDialog")).to_be_visible()
            backup_page.locator("#confirmAccept").click()
            expect(backup_page.locator("#backupSnapshotList")).to_contain_text("No backups saved")
            assert backup_state["delete_payloads"] == [{"folder": "", "name": saved_backup["name"]}], backup_state
            create_backup.locator(":scope > summary.backup-flow-summary").click()
            expect(create_backup).to_have_attribute("open", "")
            expect(backup_page.locator("#backupDestinationPath")).to_be_visible()
            expect(backup_page.locator("#backupPassphrase")).to_be_visible()
            expect(backup_page.locator("#backupPassphraseConfirm")).to_be_visible()
            create_backup.locator(":scope > summary.backup-flow-summary").click()
            expect(create_backup).not_to_have_attribute("open", "")
            expect(backup_page.locator("#backupDestinationPath")).to_be_hidden()
            restore_details = backup_page.locator("#backupRestoreDetails")
            restore_details.locator(":scope > summary.backup-flow-summary").click()
            expect(backup_page.locator("#backupLocalPath")).to_be_visible()
            expect(backup_page.locator("#backupRestorePassphrase")).to_be_visible()

            # A running backup exposes a Cancel control; the control requests
            # cancellation for the exact job and disappears after terminal state.
            backup_job_state = {
                "action": "", "label": "", "job_id": "",
                "cancel_requested": False, "cancel_posts": [],
            }

            def start_backup_action(route):
                payload = route.request.post_data_json
                backup_job_state["action"] = payload.get("action", "")
                backup_job_state["job_id"] = (
                    "11111111-1111-4111-8111-111111111111"
                    if backup_job_state["action"] == "backup-local"
                    else "22222222-2222-4222-8222-222222222222"
                )
                backup_job_state["label"] = (
                    "Create encrypted local Termux snapshot"
                    if backup_job_state["action"] == "backup-local"
                    else "Restore encrypted local Termux snapshot"
                )
                backup_job_state["cancel_requested"] = False
                route.fulfill(status=202, content_type="application/json", body=json.dumps({"job_id": backup_job_state["job_id"]}))

            def backup_job_api(route):
                path = route.request.url.split("?", 1)[0]
                if path.endswith("/cancel"):
                    backup_job_state["cancel_posts"].append(path)
                    backup_job_state["cancel_requested"] = True
                    route.fulfill(status=202, content_type="application/json", body=json.dumps({"cancel_requested": True}))
                    return
                if path.rstrip("/").endswith("/api/jobs"):
                    route.fulfill(status=200, content_type="application/json", body=json.dumps({"jobs": []}))
                    return
                status = "cancelled" if backup_job_state["cancel_requested"] else "running"
                route.fulfill(status=200, content_type="application/json", body=json.dumps({
                    "job": {
                        "id": backup_job_state["job_id"],
                        "action": backup_job_state["action"] or "backup-local",
                        "label": backup_job_state["label"],
                        "status": status,
                        "cancel_requested": backup_job_state["cancel_requested"],
                        "current_task": "Creating encrypted backup",
                        "elapsed_seconds": 1,
                        "output": "BACKUP_TEST_RUNNING\\n",
                        "tail": "BACKUP_TEST_RUNNING\\n",
                        "finished_at": "2026-11-16T00:00:01+00:00" if status == "cancelled" else None,
                    }
                }))

            backup_page.route("**/api/action*", start_backup_action)
            backup_page.route("**/api/jobs*", backup_job_api)
            create_backup.locator(":scope > summary.backup-flow-summary").click()
            backup_page.locator("#backupPassphrase").fill("browser-test-backup-passphrase")
            backup_page.locator("#backupPassphraseConfirm").fill("browser-test-backup-passphrase")
            backup_page.locator("#backupLocalButton").click()
            expect(backup_page.locator("#confirmDialog")).to_be_visible()
            backup_page.locator("#confirmAccept").click()
            expect(backup_page.locator("#operationCancel")).to_be_visible(timeout=5000)
            expect(backup_page.locator("#operationCancel")).to_be_enabled()
            backup_page.locator("#operationCancel").click()
            expect(backup_page.locator("#confirmDialog")).to_be_visible()
            expect(backup_page.locator("#confirmTitle")).to_have_text("Cancel backup?")
            backup_page.locator("#confirmAccept").click()
            expect(backup_page.locator("#operationStatus")).to_have_text("Cancelled", timeout=5000)
            expect(backup_page.locator("#operationCancel")).to_be_hidden()
            assert backup_job_state["cancel_posts"] == ["/api/jobs/11111111-1111-4111-8111-111111111111/cancel"], backup_job_state

            # Restore uses the same operation dock and cancellation endpoint,
            # but presents restore-specific confirmation and rollback language.
            backup_page.locator("#backupLocalPath").fill(saved_backup["relative_path"])
            backup_page.locator("#backupRestorePassphrase").fill("browser-test-backup-passphrase")
            backup_page.locator("#restoreLocalButton").click()
            expect(backup_page.locator("#confirmDialog")).to_be_visible()
            backup_page.locator("#confirmAccept").click()
            expect(backup_page.locator("#operationCancel")).to_be_visible(timeout=5000)
            expect(backup_page.locator("#operationCancel")).to_be_enabled()
            backup_page.locator("#operationCancel").click()
            expect(backup_page.locator("#confirmDialog")).to_be_visible()
            expect(backup_page.locator("#confirmTitle")).to_have_text("Cancel restore?")
            expect(backup_page.locator("#confirmMessage")).to_contain_text("roll back the file transaction")
            backup_page.locator("#confirmAccept").click()
            expect(backup_page.locator("#operationStatus")).to_have_text("Cancelled", timeout=5000)
            expect(backup_page.locator("#operationCancel")).to_be_hidden()
            assert backup_job_state["cancel_posts"] == [
                "/api/jobs/11111111-1111-4111-8111-111111111111/cancel",
                "/api/jobs/22222222-2222-4222-8222-222222222222/cancel",
            ], backup_job_state

            backup_page.set_viewport_size({"width": 1365, "height": 900})
            assert backup_page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "backup screen overflows on desktop"
            backup_page.screenshot(path=str(artifacts / "studio-backup-desktop.png"), full_page=True)
            backup_page.locator('#backupView [data-tool-home]').click()
            expect(backup_page.locator("#utilityHome")).to_be_visible()
            expect(backup_page.locator("#runDevConsoleTests")).to_contain_text("DevConsole verification")
            backup_page.locator("#runDevConsoleTests").click()
            expect(backup_page.locator("#operationTitle")).to_have_text("Complete DevConsole verification suite")
            expect(backup_page.locator("#operationStatus")).to_have_text("Completed", timeout=8000)
            assert server.last_action == "selftest"
            backup_page.close()

            # A failed branch discovery must keep its actionable error visible, and Check must retry discovery.
            server.update_branch_error = "GitHub CLI is not authenticated. Run gh auth login in Termux."
            branch_retry = browser.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=1)
            branch_retry.goto(base, wait_until="load")
            retry_select = branch_retry.locator("#updateBranch")
            expect(retry_select).to_be_disabled()
            expect(retry_select).to_contain_text("Branches unavailable")
            expect(branch_retry.locator("#updateTechnicalText")).to_contain_text("GitHub CLI is not authenticated")
            retry_manage = branch_retry.locator("#studioUpdates .update-controls")
            expect(retry_manage).not_to_have_attribute("open", "")
            expect(branch_retry.locator("#checkUpdates")).to_be_visible()
            server.update_branch_error = ""
            branch_retry.locator("#checkUpdates").click()
            expect(retry_select).to_be_enabled(timeout=5000)
            expect(retry_select).to_contain_text("security-hardening/phase-1-to-6")
            expect(branch_retry.locator("#updateBranchMeta")).to_contain_text("Last updated")
            expect(branch_retry.locator("#updateText")).to_contain_text("update available")
            expect(branch_retry.locator("#applyUpdate")).to_have_text("Update")
            expect(branch_retry.locator("#applyUpdate")).to_be_visible()
            branch_retry.close()

            # The source branch picker changes DevConsole itself, not Step 2's project branch.
            source_switch = browser.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=1)
            source_switch.goto(base, wait_until="load")
            source_branch = source_switch.locator("#updateBranch")
            expect(source_switch.locator("#studioUpdates")).to_be_visible()
            expect(source_branch).to_contain_text("security-hardening/phase-1-to-6")
            expect(source_switch.locator("#updateBranchMeta")).to_contain_text("Last updated")
            expect(source_switch.locator("#updateText")).to_contain_text("update available")
            expect(source_switch.locator("#applyUpdate")).to_have_text("Update")
            assert server.last_checked_update_branch == "security-hardening/phase-1-to-6", (
                "the first automatic update check must use the active DevConsole update track"
            )
            source_manage = source_switch.locator("#studioUpdates .update-controls")
            expect(source_manage).not_to_have_attribute("open", "")
            expect(source_switch.locator("#checkUpdates")).to_be_visible()
            initial_branch_list_calls = server.update_branch_list_calls
            server.update_source_branches = [
                {"name": "main", "sha": "a" * 40, "installed": True, "last_commit_at": "2026-11-06T08:15:00Z", "message": "Latest main commit"},
                {"name": "security-hardening/phase-1-to-6", "sha": "c" * 40, "installed": False, "last_commit_at": "2026-11-07T08:15:00Z", "message": "Latest DevConsole update track"},
                {"name": "audit/studio-full-review-and-progressive-disclosure", "sha": "d" * 40, "installed": False, "last_commit_at": "2026-11-05T12:30:00Z", "message": "Audit metadata refreshed after a new push"},
                {"name": "feature/live-refresh", "sha": "e" * 40, "installed": False, "last_commit_at": "2026-11-07T09:45:00Z", "message": "New branch created after Studio loaded"},
            ]
            source_switch.locator("#checkUpdates").click()
            expect(source_switch.locator("#updateBranch")).to_contain_text("security-hardening/phase-1-to-6")
            expect(source_switch.locator("#updateText")).to_contain_text("update available")
            expect(source_switch.locator("#updateBranchCount")).to_have_text("4 branches")
            assert server.update_branch_list_calls > initial_branch_list_calls, "Check must request a fresh GitHub branch list"
            assert server.last_checked_update_branch == "security-hardening/phase-1-to-6", (
                "Check must update-check the automatic track without a manual branch selection"
            )
            source_manage.locator(":scope > summary").click()
            expect(source_manage).to_have_attribute("open", "")
            source_branch.click()
            branch_menu = source_switch.locator("#updateBranchMenu")
            expect(branch_menu).to_be_visible()
            expect(source_switch.locator("#studioUpdates")).to_have_class(re.compile("branch-menu-open"))
            updatebar_stack_level = source_switch.locator("#studioUpdates").evaluate(
                "(node) => Number(getComputedStyle(node).zIndex)"
            )
            assert updatebar_stack_level > 1000, (
                f"the open source menu container must paint above the glass workflow panel: {updatebar_stack_level}"
            )
            branch_menu_metrics = branch_menu.evaluate("""node => {
                const rect = node.getBoundingClientRect();
                return {width: rect.width, left: rect.left, right: rect.right,
                        expectedWidth: Math.min(320, window.innerWidth - 24)};
            }""")
            assert branch_menu_metrics["width"] >= branch_menu_metrics["expectedWidth"] - 1, (
                f"mobile source menu should not inherit the narrow trigger width: {branch_menu_metrics}"
            )
            assert branch_menu_metrics["left"] >= 0 and branch_menu_metrics["right"] <= 390, (
                f"mobile source menu must stay within viewport bounds: {branch_menu_metrics}"
            )
            audit_option = source_switch.locator('[data-branch="audit/studio-full-review-and-progressive-disclosure"]')
            audit_timestamp = audit_option.locator(".branch-option-date").evaluate("""node => {
                const date = new Date("2026-11-05T12:30:00Z");
                return {
                    text: node.textContent,
                    datetime: node.dateTime,
                    expectedDatetime: date.toISOString(),
                    expectedLabel: new Intl.DateTimeFormat(undefined, {dateStyle: "medium", timeStyle: "medium"}).format(date)
                };
            }""")
            assert audit_timestamp["datetime"] == audit_timestamp["expectedDatetime"], audit_timestamp
            assert audit_timestamp["text"].startswith(
                "Last updated " + audit_timestamp["expectedLabel"]
            ), f"Studio Updates branch options should show the full local commit timestamp: {audit_timestamp}"
            expect(audit_option).to_contain_text("Audit metadata refreshed after a new push")
            expect(source_switch.locator('[data-branch="feature/live-refresh"]')).to_contain_text("New branch created after Studio loaded")
            branch_menu.locator("[data-branch]").last.focus()
            source_switch.keyboard.press("Tab")
            expect(branch_menu).not_to_be_visible()
            expect(source_branch).to_have_attribute("aria-expanded", "false")
            source_branch.click()
            expect(branch_menu).to_be_visible()
            audit_option.click()
            expect(branch_menu).not_to_be_visible()
            expect(source_switch.locator("#studioUpdates")).not_to_have_class(re.compile("branch-menu-open"))
            expect(source_branch).to_contain_text("audit/studio-full-review-and-progressive-disclosure")
            branch_trigger_metrics = source_branch.evaluate("""node => ({
                height: node.getBoundingClientRect().height,
                nameWhiteSpace: getComputedStyle(node.querySelector(".branch-trigger-copy strong")).whiteSpace,
                nameOverflow: getComputedStyle(node.querySelector(".branch-trigger-copy strong")).textOverflow,
                subtitleWhiteSpace: getComputedStyle(node.querySelector(".branch-trigger-copy small")).whiteSpace
            })""")
            assert branch_trigger_metrics["height"] <= 50, (
                f"long source branch names must not expand the Studio Updates action row: {branch_trigger_metrics}"
            )
            assert branch_trigger_metrics["nameWhiteSpace"] == "nowrap"
            assert branch_trigger_metrics["nameOverflow"] == "ellipsis"
            assert branch_trigger_metrics["subtitleWhiteSpace"] == "nowrap"
            assert source_switch.locator("#updateBranchLabel").get_attribute("title") == "audit/studio-full-review-and-progressive-disclosure"
            assert source_branch.get_attribute("aria-label") == (
                "DevConsole source branch: audit/studio-full-review-and-progressive-disclosure"
            )
            for control_id in ("checkUpdates", "applyUpdate"):
                control_height = source_switch.locator("#" + control_id).evaluate(
                    "(node) => node.getBoundingClientRect().height"
                )
                assert control_height <= 50, f"{control_id} should remain compact beside a long branch: {control_height}"
            expect(source_switch.locator("#updateBranchMeta")).to_contain_text("Last updated")
            expect(source_switch.locator("#updateTechnicalText")).to_contain_text("Installed: main")
            expect(source_switch.locator("#updateTechnicalText")).to_contain_text("audit/studio-full-review-and-progressive-disclosure")
            source_switch.locator("#continue1").click()
            expect(source_switch.locator("#studioUpdates")).not_to_be_visible()
            source_switch.locator("#workspaceTools").click()
            expect(source_switch.locator("#studioUpdates")).not_to_be_visible()
            source_switch.locator("#returnToWorkflow").click()
            expect(source_switch.locator("#studioUpdates")).not_to_be_visible()
            source_switch.locator('[data-back="1"]').click()
            expect(source_switch.locator("#studioUpdates")).to_be_visible()
            switch_button = source_switch.locator("#applyUpdate")
            expect(switch_button).to_have_text("Switch & update")
            source_switch.evaluate("""() => {
                const native = window.setTimeout;
                window.setTimeout = (callback, delay, ...args) => {
                    if (typeof callback === "function" && callback.toString().includes("location.reload")) return 0;
                    return native(callback, delay, ...args);
                };
            }""")
            switch_button.click()
            expect(source_switch.locator("#confirmDialog")).to_be_visible()
            expect(source_switch.locator("#confirmMessage")).to_contain_text("project branches, build worktrees")
            source_switch.locator("#confirmAccept").click()
            expect(source_switch.locator("#updateText")).to_contain_text("DevConsole source switched to audit/studio-full-review-and-progressive-disclosure")
            assert server.last_update_request == {
                "branch": "audit/studio-full-review-and-progressive-disclosure",
                "commit_sha": "d" * 40,
            }, server.last_update_request
            expect(source_switch.locator("#updateBranch")).to_be_disabled()

            # The release-password dialog must expose its heading/description and return focus on Escape.
            original_release_settings = {
                "local_keystore_configured": PROFILE["local_keystore_configured"],
                "signing_mode": PROFILE["signing_mode"],
                "local_keystore_alias": PROFILE["local_keystore_alias"],
            }
            release_dialog_page = browser.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=1)
            try:
                PROFILE["local_keystore_configured"] = True
                PROFILE["signing_mode"] = "local"
                PROFILE["local_keystore_alias"] = "browser-qa"
                release_dialog_page.goto(base, wait_until="load")
                release_dialog_page.locator("#continue1").click()
                release_dialog_page.locator("#branchList .branch-item").first.click()
                release_dialog_page.locator("#continue2").click()
                release_dialog_page.locator("#syncSource").click()
                expect(release_dialog_page.locator("#continue3")).to_be_enabled(timeout=5000)
                release_dialog_page.locator("#continue3").click()
                release_dialog_page.locator("#buildKindPickerTrigger").click()
                release_dialog_page.locator("#buildKindPickerMenu [data-value='release']").click()
                release_dialog_page.locator("#startBuild").click()
                release_dialog = release_dialog_page.locator("#releaseDialog")
                expect(release_dialog).to_be_visible()
                expect(release_dialog_page.locator("#saveReleaseKeyToDevice")).to_be_visible()
                expect(release_dialog).to_have_attribute("aria-labelledby", "releaseDialogTitle")
                expect(release_dialog).to_have_attribute("aria-describedby", "releaseDialogDescription")
                expect(release_dialog).to_have_accessible_name("Release signing passwords")
                expect(release_dialog).to_have_accessible_description(
                    "These are passed to the local Termux process through standard input and are not saved in a profile or log."
                )
                expect(release_dialog_page.locator("#releaseStore")).to_be_focused()
                release_dialog_page.keyboard.press("Escape")
                expect(release_dialog).not_to_be_visible()
                expect(release_dialog_page.locator("#startBuild")).to_be_focused()
            finally:
                PROFILE.update(original_release_settings)
                release_dialog_page.close()

            # A failed attempt followed by a new attempt must show only the new attempt's state and logs.
            StudioHandler.jobs = {}
            StudioHandler.history = []
            server.job_poll_sequences = {}
            server.build_scenarios = [
                {
                    "id": "build-browser-previous-failed", "status": "failed", "exit_code": 1,
                    "current_task": "compileDebugKotlin", "elapsed_seconds": 12,
                    "output": "PREVIOUS RUN FAILURE: compileDebugKotlin",
                },
                {
                    "id": "build-browser-current-run", "status": "queued", "exit_code": None,
                    "current_task": "Waiting for build worker", "elapsed_seconds": 0,
                    "output": "", "poll_statuses": ["queued", "running", "running", "running", "running", "running", "completed"],
                },
            ]
            build_retry_page = browser.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=1)
            build_retry_page.goto(base, wait_until="load")
            build_retry_page.locator("#continue1").click()
            build_retry_page.locator("#branchList .branch-item").first.click()
            build_retry_page.locator("#continue2").click()
            build_retry_page.locator("#syncSource").click()
            expect(build_retry_page.locator("#continue3")).to_be_enabled(timeout=5000)
            build_retry_page.locator("#continue3").click()
            build_retry_page.locator("#startBuild").click()
            expect(build_retry_page.locator("#progressStatus")).to_have_text("Failed", timeout=8000)
            expect(build_retry_page.locator("#progressTitle")).to_have_text("Build failed")
            expect(build_retry_page.locator("#viewResult")).to_be_enabled()
            build_retry_page.locator("#viewResult").click()
            expect(build_retry_page.locator("#resultHeading")).to_have_text("Build failed")
            build_retry_page.locator("#buildAgain").click()
            expect(build_retry_page.locator("#step4")).to_be_visible()
            build_retry_page.locator("#startBuild").click()
            expect(build_retry_page.locator("#progressStatus")).to_have_text("Running", timeout=5000)
            expect(build_retry_page.locator("#progressTitle")).to_have_text("Local Online: build")
            expect(build_retry_page.locator("#currentTask")).to_have_text("Packaging app")
            expect(build_retry_page.locator("#buildLog")).to_contain_text("CURRENT RUN OUTPUT")
            expect(build_retry_page.locator("#buildLog")).not_to_contain_text("PREVIOUS RUN FAILURE")

            # Returning to a tab with a remembered active build always reopens Build.
            expect(build_retry_page.locator("#back4")).to_be_disabled()
            expect(build_retry_page.locator("#workspaceTools")).to_be_disabled()
            expect(build_retry_page.locator("#step4")).to_be_visible()
            build_retry_page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
            expect(build_retry_page.locator("#step4")).to_be_visible()
            expect(build_retry_page.locator("#step3")).to_have_attribute("aria-hidden", "true")
            assert build_retry_page.evaluate(
                "sessionStorage.getItem('devconsole.lastBuildJobId.browser-qa')"
            ) == "build-browser-current-run"

            expect(build_retry_page.locator("#progressStatus")).not_to_have_class(re.compile("status-danger"))
            expect(build_retry_page.locator("#viewResult")).to_be_disabled()
            expect(build_retry_page.locator("#startBuild")).to_be_disabled()
            expect(build_retry_page.locator("#progressStatus")).to_have_text("Completed", timeout=5000)
            expect(build_retry_page.locator("#progressTitle")).to_have_text("Build completed")
            expect(build_retry_page.locator("#buildLog")).to_contain_text("CURRENT RUN COMPLETED")
            expect(build_retry_page.locator("#newWorkflow")).to_be_hidden()
            build_retry_page.locator("#viewResult").click()
            expect(build_retry_page.locator("#step5")).to_be_visible()
            expect(build_retry_page.locator("#newWorkflow")).to_be_visible()
            expect(build_retry_page.locator("#newWorkflow")).to_be_enabled()
            expect(build_retry_page.locator("#buildAgain")).to_be_enabled()
            build_retry_page.locator("#newWorkflow").click()
            expect(build_retry_page.locator("#step1")).to_be_visible()
            expect(build_retry_page.locator("#continue1")).to_be_enabled()
            assert build_retry_page.evaluate("sessionStorage.getItem('devconsole.lastBuildJobId.browser-qa')") is None, "starting a new build must clear only the previous workflow resume pointer"
            build_retry_page.close()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


if __name__ == "__main__":
    main()
