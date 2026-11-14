#!/usr/bin/env python3
"""Unit tests for GitHub Actions dispatch-to-run correlation and safe URLs."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import json
import tempfile
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "web"))
import server  # noqa: E402\nimport workflow_runs  # noqa: E402


dispatch_at = datetime(2026, 11, 1, 10, 0, 0, tzinfo=timezone.utc)


def make_run(run_id, created_at, *, branch="main", event="workflow_dispatch", url=None):
    return {
        "databaseId": run_id,
        "headBranch": branch,
        "event": event,
        "createdAt": created_at.isoformat().replace("+00:00", "Z"),
        "url": url or f"https://github.com/example/android-app/actions/runs/{run_id}",
    }


old_run = make_run("100", dispatch_at - timedelta(minutes=4))
old_recent_run = make_run("101", dispatch_at - timedelta(seconds=3))
wrong_event = make_run("102", dispatch_at + timedelta(seconds=1), event="push")
wrong_branch = make_run("103", dispatch_at + timedelta(seconds=2), branch="release")
wrong_url_id = make_run(
    "104", dispatch_at + timedelta(seconds=3),
    url="https://github.com/example/android-app/actions/runs/999",
)
unsafe_host = make_run(
    "105", dispatch_at + timedelta(seconds=4),
    url="https://github.example.invalid/example/android-app/actions/runs/105",
)
matching = make_run("106", dispatch_at + timedelta(seconds=5))

selected = workflow_runs.match_dispatched_workflow_run(
    [old_run, old_recent_run, wrong_event, wrong_branch, wrong_url_id, unsafe_host, matching],
    {"100"}, "main", dispatch_at,
)
assert selected is not None and selected["databaseId"] == "106", selected
assert selected["url"] == "https://github.com/example/android-app/actions/runs/106"

assert workflow_runs.match_dispatched_workflow_run(
    [old_run, old_recent_run, wrong_event, wrong_branch], {"100"}, "main", dispatch_at
) is None
assert workflow_runs.match_dispatched_workflow_run(
    [matching], {"106"}, "main", dispatch_at
) is None
assert workflow_runs.safe_remote_run_url(
    "https://github.com/example/android-app/actions/runs/106", "106"
) == "https://github.com/example/android-app/actions/runs/106"
for unsafe in (
    "javascript:alert(1)",
    "http://github.com/example/android-app/actions/runs/106",
    "https://github.example.invalid/example/android-app/actions/runs/106",
    "https://user@github.com/example/android-app/actions/runs/106",
    "https://github.com/example/android-app/actions/runs/999",
    "https://github.com/example/android-app/actions/runs/106?redirect=elsewhere",
    "https://[",
):
    assert workflow_runs.safe_remote_run_url(unsafe, "106") is None, unsafe


assert server._safe_artifact_relative_path("app/build/outputs/apk/release/app-release.apk")
for invalid_path in ("/tmp/file.apk", "../outside.apk", "app/../../outside.apk", ""):
    assert not server._safe_artifact_relative_path(invalid_path), invalid_path

# Cancellation may arrive after dispatch returns but before GitHub exposes the run ID.
job_id = "00000000-0000-4000-8000-000000000099"
with tempfile.TemporaryDirectory(prefix="devconsole-gh-cancel-test-") as temp:
    handler = object.__new__(server.Handler)
    handler.server = SimpleNamespace(state_root=Path(temp))
    handler._run_stream = Mock(return_value=0)
    handler._append_job_message = Mock()
    calls = {"list": 0, "cancel": 0}

    def fake_capture(command, timeout=15, cwd=None):
        if command[:3] == ["gh", "run", "list"]:
            calls["list"] += 1
            if calls["list"] == 1:
                return SimpleNamespace(returncode=0, stdout="[]", stderr="")
            late = make_run("200", datetime.now(timezone.utc) + timedelta(seconds=1))
            return SimpleNamespace(returncode=0, stdout=json.dumps([late]), stderr="")
        if command[:3] == ["gh", "run", "cancel"]:
            calls["cancel"] += 1
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        raise AssertionError(command)

    server.JOBS.clear()
    server.JOBS[job_id] = {
        "id": job_id, "action": "github-build", "label": "Remote build", "status": "running",
        "started_at": server.now_iso(), "finished_at": None, "exit_code": None,
        "current_task": "Dispatch", "last_output_at": server.now_iso(), "cancel_requested": True,
        "process": None, "remote_run_id": None, "remote_run_url": None, "context": {}, "artifacts": [],
        "log_file": str(Path(temp) / "logs" / f"dashboard-{job_id}.log"),
    }
    with patch.object(server, "_run_capture", side_effect=fake_capture), \
         patch.object(server.time, "sleep", return_value=None):
        result = handler._run_gh_workflow(job_id, "example/android-app", "build.yml", "main")
    assert result == 130
    assert calls == {"list": 2, "cancel": 1}, calls
    assert handler._run_stream.call_count == 1
    assert server.JOBS[job_id]["remote_run_id"] == "200"

print("GitHub run correlation, delayed cancellation, artifact-path and URL safety tests passed.")

