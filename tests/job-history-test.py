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
    job_ids = []
    for index in range(server.MAX_HISTORY_JOBS + 5):
        job_id = str(uuid.uuid4())
        job_ids.append(job_id)
        log_file = log_dir / f"dashboard-{job_id}.log"
        log_file.write_text(f"job {index}\n", encoding="utf-8")
        server.JOBS[job_id] = {
            "id": job_id, "action": "local-build", "label": f"Build {index}",
            "status": "completed", "started_at": server.now_iso(), "finished_at": server.now_iso(),
            "exit_code": 0, "current_task": "Completed", "last_output_at": server.now_iso(),
            "remote_run_id": None, "remote_run_url": None, "context": {}, "artifacts": [],
            "log_file": str(log_file),
        }
    assert server._persist_job_index(state_root)
    records = json.loads((state_root / "job-history.json").read_text(encoding="utf-8"))
    assert len(records) == server.MAX_HISTORY_JOBS
    assert not (log_dir / f"dashboard-{job_ids[0]}.log").exists()
    assert not (log_dir / f"dashboard-{job_ids[1]}.log").exists()
    assert (log_dir / f"dashboard-{job_ids[-1]}.log").is_file()
    assert len(list(log_dir.glob("dashboard-*.log"))) == server.MAX_HISTORY_JOBS

print("Bounded history and orphaned log cleanup tests passed.")
