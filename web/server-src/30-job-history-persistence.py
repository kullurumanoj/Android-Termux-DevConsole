def _job_index_record(job: dict) -> dict:
    """Serialize only non-secret, bounded job metadata; never include output or process objects."""
    artifacts = _safe_job_artifacts(job.get("artifacts", []))
    return {
        "id": job.get("id", ""),
        "action": str(job.get("action", "unknown"))[:64],
        "label": str(job.get("label", "Previous operation"))[:160],
        "status": job.get("status", "interrupted"),
        "started_at": job.get("started_at", now_iso()),
        "finished_at": job.get("finished_at"),
        "exit_code": job.get("exit_code"),
        "current_task": str(job.get("current_task", ""))[:160],
        "current_task_started_at": job.get("current_task_started_at"),
        "last_output_at": job.get("last_output_at"),
        "remote_run_id": job.get("remote_run_id"),
        "remote_run_url": _safe_remote_run_url(job.get("remote_run_url"), job.get("remote_run_id")),
        "context": _safe_job_context(job.get("context", {})),
        "lock_scope": _job_lock_scope(job),
        "lock_key": _job_lock_key(job),
        "queue_order": job.get("queue_order", 0),
        "queue_reason": str(job.get("queue_reason", ""))[:240],
        "blocked_by_label": str(job.get("blocked_by_label", ""))[:160],
        "artifacts": artifacts,
    }


def _prune_job_logs(state_root: Path, records: list[dict]) -> None:
    """Remove only orphaned DevConsole dashboard job logs after index persistence."""
    keep = set()
    for record in records:
        job_id = record.get("id") if isinstance(record, dict) else None
        try:
            uuid.UUID(job_id)
        except (ValueError, TypeError, AttributeError):
            continue
        keep.add(f"dashboard-{job_id}.log")
    log_dir = state_root / "logs"
    pattern = re.compile(r"dashboard-[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}\.log$")
    try:
        for path in log_dir.glob("dashboard-*.log"):
            if pattern.fullmatch(path.name) and path.name not in keep and not path.is_symlink():
                try:
                    path.unlink()
                except OSError:
                    pass
    except OSError:
        pass


def _persist_job_index(state_root: Path) -> bool:
    """Atomically save private, bounded history metadata."""
    temporary = None
    try:
        state_root.mkdir(parents=True, exist_ok=True)
        os.chmod(state_root, 0o700)
        path = state_root / "job-history.json"
        with JOB_INDEX_LOCK:
            with JOBS_LOCK:
                _trim_job_history_locked()
                records = [_job_index_record(job) for job in JOBS.values()]
            temporary = path.with_name(path.name + f".tmp-{uuid.uuid4().hex}")
            temporary.write_text(json.dumps(records, ensure_ascii=False, separators=(",", ":")) + "\n",
                                 encoding="utf-8")
            os.chmod(temporary, 0o600)
            os.replace(temporary, path)
        _prune_job_logs(state_root, records)
        return True
    except OSError:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
        return False


def _restore_job_index(state_root: Path) -> None:
    """Restore completed history and mark jobs active at shutdown as interrupted."""
    try:
        state_root.mkdir(parents=True, exist_ok=True)
        log_dir = state_root / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(state_root, 0o700)
        os.chmod(log_dir, 0o700)
    except OSError:
        return
    index_path = state_root / "job-history.json"
    try:
        if index_path.stat().st_size > 1024 * 1024:
            return
        records = json.loads(index_path.read_text(encoding="utf-8"))
        if not isinstance(records, list):
            return
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return

    restored = []
    allowed_statuses = {"queued", "running", "completed", "failed", "cancelled", "interrupted"}
    for record in records[-MAX_HISTORY_JOBS:]:
        if not isinstance(record, dict):
            continue
        job_id = record.get("id", "")
        try:
            uuid.UUID(job_id)
        except (ValueError, TypeError, AttributeError):
            continue
        status = record.get("status")
        if status not in allowed_statuses:
            continue
        finished_at = record.get("finished_at")
        current_task = str(record.get("current_task", status))[:160]
        if status in ("queued", "running"):
            status = "interrupted"
            finished_at = now_iso()
            current_task = "Interrupted when Studio restarted"
        log_file = log_dir / f"dashboard-{job_id}.log"
        output = deque(maxlen=MAX_OUTPUT_LINES)
        output_bytes = 0
        output_truncated = False
        try:
            with log_file.open("r", encoding="utf-8", errors="replace") as stream:
                stream.seek(0, os.SEEK_END)
                end = stream.tell()
                stream.seek(max(0, end - MAX_OUTPUT_BYTES))
                tail = stream.read()
            lines = tail.splitlines()[-MAX_OUTPUT_LINES:]
            output.extend(line + "\n" for line in lines)
            output_bytes = sum(len(line.encode("utf-8")) for line in output)
            output_truncated = end > MAX_OUTPUT_BYTES or len(tail.splitlines()) > MAX_OUTPUT_LINES
        except OSError:
            pass
        context = _safe_job_context(record.get("context", {}))
        job = {
            "id": job_id,
            "action": str(record.get("action", "unknown"))[:64],
            "label": str(record.get("label", "Previous operation"))[:160],
            "status": status,
            "started_at": record.get("started_at") if isinstance(record.get("started_at"), str) else now_iso(),
            "finished_at": finished_at if isinstance(finished_at, str) else None,
            "exit_code": record.get("exit_code") if isinstance(record.get("exit_code"), int) else None,
            "log_file": str(log_file),
            "output": output,
            "output_bytes": output_bytes,
            "output_truncated": output_truncated,
            "log_truncated": False,
            "current_task": current_task,
            "current_task_started_at": record.get("current_task_started_at") if isinstance(record.get("current_task_started_at"), str) else (record.get("last_output_at") if isinstance(record.get("last_output_at"), str) else None),
            "last_output_at": record.get("last_output_at") if isinstance(record.get("last_output_at"), str) else None,
            "cancel_requested": False,
            "process": None,
            "remote_run_id": (str(record.get("remote_run_id"))
                              if str(record.get("remote_run_id", "")).isdigit() else None),
            "remote_run_url": _safe_remote_run_url(
                record.get("remote_run_url"), record.get("remote_run_id")
            ),
            "context": context,
            "lock_scope": record.get("lock_scope") if record.get("lock_scope") in ("global", "project", "independent") else "",
            "lock_key": str(record.get("lock_key", ""))[:80],
            "queue_order": record.get("queue_order") if isinstance(record.get("queue_order"), int) else 0,
            "queue_reason": str(record.get("queue_reason", ""))[:240],
            "blocked_by_label": str(record.get("blocked_by_label", ""))[:160],
            "artifacts": [],
        }
        if status == "completed" and job["action"] == "local-build":
            job["artifacts"] = _collect_job_artifacts(job)
        else:
            job["artifacts"] = _safe_job_artifacts(record.get("artifacts", []))
        restored.append(job)
    with JOBS_LOCK:
        JOBS.clear()
        for job in restored:
            JOBS[job["id"]] = job
        _trim_job_history_locked()
    _persist_job_index(state_root)

