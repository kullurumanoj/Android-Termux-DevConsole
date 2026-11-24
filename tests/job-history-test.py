#!/usr/bin/env python3
"""Regression test for bounded history and matching orphaned log cleanup."""
import json
import sys
import tempfile
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "web"))
import server  # noqa: E402

with tempfile.TemporaryDirectory(prefix="devconsole-history-retention-") as temp:
    state_root = Path(temp)
    log_dir = state_root / "logs"
    log_dir.mkdir()
    server.JOBS.clear()
    build_ids = []
    operation_ids = []
    for action, count, ids in (
        ("local-build", server.MAX_HISTORY_BUILDS + 5, build_ids),
        ("status", server.MAX_HISTORY_OPERATIONS + 5, operation_ids),
    ):
        for index in range(count):
            job_id = str(uuid.uuid4())
            ids.append(job_id)
            log_file = log_dir / f"dashboard-{job_id}.log"
            log_file.write_text(f"{action} {index}\n", encoding="utf-8")
            server.JOBS[job_id] = {
                "id": job_id, "action": action, "label": f"{action} {index}",
                "status": "completed", "started_at": server.now_iso(), "finished_at": server.now_iso(),
                "exit_code": 0, "current_task": "Completed", "last_output_at": server.now_iso(),
                "remote_run_id": None, "remote_run_url": None,
                "context": {"profile_slug": f"history-project-{index % 2}"}, "artifacts": [],
                "log_file": str(log_file),
            }
    assert server._persist_job_index(state_root)
    records = json.loads((state_root / "job-history.json").read_text(encoding="utf-8"))
    assert len(records) == server.MAX_HISTORY_JOBS
    assert sum(item["action"] == "local-build" for item in records) == server.MAX_HISTORY_BUILDS
    retained_build_counts = {}
    for item in records:
        if item["action"] == "local-build":
            slug = item["context"]["profile_slug"]
            retained_build_counts[slug] = retained_build_counts.get(slug, 0) + 1
    assert retained_build_counts == {"history-project-0": 30, "history-project-1": 30}
    assert sum(item["action"] == "status" for item in records) == server.MAX_HISTORY_OPERATIONS
    for job_id in build_ids[:5] + operation_ids[:5]:
        assert not (log_dir / f"dashboard-{job_id}.log").exists()
    assert (log_dir / f"dashboard-{build_ids[-1]}.log").is_file()
    assert (log_dir / f"dashboard-{operation_ids[-1]}.log").is_file()
    assert len(list(log_dir.glob("dashboard-*.log"))) == server.MAX_HISTORY_JOBS

# A noisy or stuck Gradle process must not grow private job logs or live API memory without bound.
# Use a separate live temporary directory: the history-pruning fixture above has
# already exited its TemporaryDirectory context by this point.
with tempfile.TemporaryDirectory(prefix="devconsole-large-log-") as large_temp:
    large_log = Path(large_temp) / "large-output.log"
    large_job = {
        "id": str(uuid.uuid4()), "action": "local-build", "label": "large output",
        "status": "running", "started_at": server.now_iso(), "finished_at": None,
        "exit_code": None, "current_task": "Running", "last_output_at": server.now_iso(),
        "remote_run_id": None, "remote_run_url": None, "context": {}, "artifacts": [],
        "log_file": str(large_log), "output": __import__("collections").deque(maxlen=server.MAX_OUTPUT_LINES),
        "output_bytes": 0, "output_truncated": False, "log_truncated": False,
    }
    with large_log.open("w+", encoding="utf-8") as stream:
        server._append_job(large_job, stream, "HEAD_MARKER " + ("x" * (server.MAX_DURABLE_LOG_BYTES + 128)))
        server._append_job(large_job, stream, "TAIL_MARKER")
    assert large_log.stat().st_size <= server.MAX_DURABLE_LOG_BYTES
    saved_log = large_log.read_text(encoding="utf-8")
    assert server.DURABLE_LOG_TRUNCATION_MARKER in saved_log
    assert "TAIL_MARKER" in saved_log
    assert "HEAD_MARKER" not in saved_log
    assert large_job["log_truncated"] is True
    assert large_job["output_truncated"] is True
    assert large_job["output_bytes"] <= server.MAX_OUTPUT_BYTES
    assert len("".join(large_job["output"]).encode("utf-8")) <= server.MAX_OUTPUT_BYTES
    public_output = server.Handler._public_job(large_job, include_output=True)["output"]
    assert public_output.startswith(server.LIVE_OUTPUT_TRUNCATION_MARKER)

# The actual subprocess reader also routes high-volume child output through the bounded writer.
with tempfile.TemporaryDirectory(prefix="devconsole-stream-log-") as stream_temp:
    from types import SimpleNamespace
    import subprocess
    import sys
    stream_root = Path(stream_temp)
    stream_log_dir = stream_root / "logs"
    stream_log_dir.mkdir()
    stream_job_id = str(uuid.uuid4())
    stream_log = stream_log_dir / f"dashboard-{stream_job_id}.log"
    server.JOBS[stream_job_id] = {
        "id": stream_job_id, "action": "local-build", "label": "stream test",
        "status": "queued", "started_at": server.now_iso(), "finished_at": None,
        "exit_code": None, "current_task": "Queued", "last_output_at": server.now_iso(),
        "cancel_requested": False, "process": None, "context": {}, "artifacts": [],
        "log_file": str(stream_log), "output": __import__("collections").deque(maxlen=server.MAX_OUTPUT_LINES),
        "output_bytes": 0, "output_truncated": False, "log_truncated": False,
    }
    handler = server.Handler.__new__(server.Handler)
    handler.server = SimpleNamespace(state_root=stream_root)
    code = handler._run_stream(
        stream_job_id,
        [sys.executable, "-c", "import sys; sys.stdout.write('A' * 6000000); sys.stdout.flush(); print('STREAM_TAIL_MARKER')"],
        cwd=str(stream_root),
    )
    assert code == 0
    assert stream_log.stat().st_size <= server.MAX_DURABLE_LOG_BYTES
    streamed = stream_log.read_text(encoding="utf-8")
    assert server.DURABLE_LOG_TRUNCATION_MARKER in streamed
    assert "STREAM_TAIL_MARKER" in streamed
    assert server.JOB_EXECUTOR._max_workers == server.MAX_JOB_WORKERS
    server.JOBS.pop(stream_job_id, None)

# Artifact provenance excludes stale files and detects same-path content changes.
with tempfile.TemporaryDirectory(prefix="devconsole-artifact-provenance-") as artifact_temp:
    root = Path(artifact_temp)
    build = root / "build"
    build.mkdir()
    output = build / "app-release.apk"
    output.write_bytes(b"old-release-output")
    before = server._sha256_file(output)
    context = {
        "profile_slug": "fixture", "profile_name": "Fixture", "branch": "main",
        "commit": "a" * 40, "mode": "online", "task": "release",
        "github_repo": "owner/repo", "build_dir": str(build),
        "artifact_candidates": [{"label": "Release APK", "relative_path": "app-release.apk"}],
        "artifact_snapshot": [{"relative_path": "app-release.apk", "exists": True,
                               "size_bytes": output.stat().st_size, "mtime_ns": output.stat().st_mtime_ns,
                               "sha256": before}],
        "build_started_at": server.now_iso(), "build_started_ns": __import__("time").time_ns(),
    }
    job = {"id": str(uuid.uuid4()), "action": "local-build", "context": context,
           "started_at": server.now_iso(), "finished_at": server.now_iso()}
    assert server._collect_job_artifacts(job) == []
    output.write_bytes(b"new-debug-or-release-artifact")
    changed = server._collect_job_artifacts(job)
    assert len(changed) == 1
    assert changed[0]["sha256"] == server._sha256_file(output)
    assert changed[0]["job_id"] == job["id"]
    assert changed[0]["provenance_state"] == "created_or_changed_by_this_job"

print("Bounded history, log storage and live-output retention tests passed.")
