#!/usr/bin/env python3
"""Unit tests for GitHub Actions dispatch-to-run correlation and safe URLs."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "web"))
import server  # noqa: E402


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

selected = server._match_dispatched_workflow_run(
    [old_run, old_recent_run, wrong_event, wrong_branch, wrong_url_id, unsafe_host, matching],
    {"100"}, "main", dispatch_at,
)
assert selected is not None and selected["databaseId"] == "106", selected
assert selected["url"] == "https://github.com/example/android-app/actions/runs/106"

assert server._match_dispatched_workflow_run(
    [old_run, old_recent_run, wrong_event, wrong_branch], {"100"}, "main", dispatch_at
) is None
assert server._match_dispatched_workflow_run(
    [matching], {"106"}, "main", dispatch_at
) is None
assert server._safe_remote_run_url(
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
    assert server._safe_remote_run_url(unsafe, "106") is None, unsafe

print("GitHub run correlation and URL safety tests passed.")
