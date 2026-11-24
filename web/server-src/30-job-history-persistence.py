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
        "last_output_at": job.get("last_output_at"),
        "cancel_requested": bool(job.get("cancel_requested", False)),
        "runner_pid": job.get("runner_pid") if isinstance(job.get("runner_pid"), int) else None,
        "server_pid": job.get("server_pid") if isinstance(job.get("server_pid"), int) else None,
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


def _runner_process_matches(pid: object, script_name: str = "job_runner.py") -> bool:
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 1:
        return False
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, PermissionError, OSError):
        return False
    try:
        arguments = Path(f"/proc/{pid}/cmdline").read_bytes().split(bytes([0]))
        return any(Path(item.decode("utf-8", "replace")).name == script_name
                   for item in arguments if item)
    except OSError:
        return False


def _read_job_runner_state(state_root: Path, job_id: str) -> dict:
    path = state_root / "job-runners" / (job_id + ".json")
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 64 * 1024:
            return {}
        payload = json.loads(path.read_text(encoding="utf-8"))
        return payload if isinstance(payload, dict) and payload.get("job_id") == job_id else {}
    except (OSError, UnicodeError, json.JSONDecodeError):
        return {}


def _runner_process_tree_alive(runner_state: dict) -> bool:
    """Check the CLI and recorded Gradle descendants after a runner disappears."""
    pids = set()
    child_pid = runner_state.get("child_pid")
    if isinstance(child_pid, int):
        pids.add(child_pid)
    gradle_pids = runner_state.get("gradle_pids", [])
    if isinstance(gradle_pids, list):
        pids.update(pid for pid in gradle_pids if isinstance(pid, int))
    process_tree = runner_state.get("process_tree", [])
    if isinstance(process_tree, list):
        pids.update(
            item.get("pid") for item in process_tree
            if isinstance(item, dict) and isinstance(item.get("pid"), int)
        )
    for pid in pids:
        if pid <= 1:
            continue
        try:
            os.kill(pid, 0)
            return True
        except PermissionError:
            return True
        except OSError:
            continue
    return False


def _restore_job_index(state_root: Path) -> None:
    """Restore history and reattach to detached command runners that survived the HTTP server."""
    try:
        state_root.mkdir(parents=True, exist_ok=True)
        log_dir = state_root / "logs"
        runner_dir = state_root / "job-runners"
        log_dir.mkdir(parents=True, exist_ok=True)
        runner_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(state_root, 0o700)
        os.chmod(log_dir, 0o700)
        os.chmod(runner_dir, 0o700)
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
        runner_state = _read_job_runner_state(state_root, job_id) if status in ("queued", "running") else {}
        runner_pid = runner_state.get("runner_pid") if isinstance(runner_state.get("runner_pid"), int) else record.get("runner_pid")
        child_pid = runner_state.get("child_pid")
        runner_alive = _runner_process_matches(runner_pid)
        exit_code = runner_state.get("exit_code")
        if status == "queued":
            status = "interrupted"
            finished_at = now_iso()
            current_task = "Queued operation interrupted when Studio restarted"
        elif status == "running":
            runner_status = runner_state.get("status")
            if runner_status in ("completed", "failed") and isinstance(exit_code, int):
                status = "cancelled" if record.get("cancel_requested") else (
                    "completed" if exit_code == 0 else "failed"
                )
                finished_at = runner_state.get("finished_at") or now_iso()
                current_task = "Finished with exit code " + str(exit_code)
            elif runner_alive:
                status = "running"
                current_task = current_task or "Resuming detached operation"
            else:
                status = "interrupted"
                finished_at = now_iso()
                if _runner_process_tree_alive(runner_state):
                    current_task = "Runner exited while its CLI/Gradle process tree may still be active; outcome unknown"
                else:
                    current_task = "Detached runner disappeared without a final exit status"
        log_file = log_dir / f"dashboard-{job_id}.log"
        output = deque(maxlen=MAX_OUTPUT_LINES)
        output_bytes = 0
        output_truncated = False
        log_offset = 0
        try:
            with log_file.open("rb") as stream:
                stream.seek(0, os.SEEK_END)
                end = stream.tell()
                log_offset = end
                stream.seek(max(0, end - MAX_OUTPUT_BYTES))
                tail = stream.read().decode("utf-8", errors="replace")
            lines = tail.splitlines()[-MAX_OUTPUT_LINES:]
            output.extend(line + "\\n" for line in lines)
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
            "exit_code": int(exit_code) if isinstance(exit_code, int) else (
                record.get("exit_code") if isinstance(record.get("exit_code"), int) else None
            ),
            "log_file": str(log_file),
            "output": output,
            "output_bytes": output_bytes,
            "output_truncated": output_truncated,
            "log_truncated": False,
            "current_task": current_task,
            "last_output_at": runner_state.get("last_output_at") or (
                record.get("last_output_at") if isinstance(record.get("last_output_at"), str) else None
            ),
            "cancel_requested": bool(record.get("cancel_requested", False)),
            "process": None,
            "runner_pid": runner_pid if isinstance(runner_pid, int) else None,
            "runner_state_file": str(runner_dir / (job_id + ".json")),
            "server_pid": (
                record.get("server_pid") if status == "running" and isinstance(record.get("server_pid"), int)
                else os.getpid()
            ),
            "runner_log_offset": log_offset,
            "runner_log_pending": b"",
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


def _refresh_restored_runner_job(state_root: Path, job_id: str) -> None:
    """Refresh a runner owned by an earlier server process while a tab polls it."""
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if not job or job.get("server_pid") == os.getpid() or job.get("status") not in ("queued", "running"):
            return
        runner_pid = job.get("runner_pid")
        log_file = Path(job["log_file"])
        offset = int(job.get("runner_log_offset", 0) or 0)
        pending = job.get("runner_log_pending", b"")
        cancel_requested = bool(job.get("cancel_requested"))
        snapshot = dict(job)
    runner_state = _read_job_runner_state(state_root, job_id)
    runner_status = runner_state.get("status")
    state_pid = runner_state.get("runner_pid")
    if isinstance(state_pid, int):
        runner_pid = state_pid
    runner_alive = _runner_process_matches(runner_pid)
    changed = False
    if runner_status in ("completed", "failed") and isinstance(runner_state.get("exit_code"), int):
        # Drain the runner's final bytes before changing the visible job to terminal.
        try:
            size = log_file.stat().st_size
            if size < offset:
                offset = 0
                pending = b""
            with log_file.open("rb") as stream:
                stream.seek(offset)
                pending += stream.read()
            if pending:
                _publish_job_output(snapshot, pending.decode("utf-8", errors="replace"))
                pending = b""
        except OSError:
            pass
        exit_code = int(runner_state["exit_code"])
        final_status = "cancelled" if cancel_requested else ("completed" if exit_code == 0 else "failed")
        with JOBS_LOCK:
            current = JOBS.get(job_id)
            if current and current.get("server_pid") != os.getpid() and current.get("status") in ("queued", "running"):
                current["status"] = final_status
                current["exit_code"] = exit_code
                current["finished_at"] = runner_state.get("finished_at") or now_iso()
                current["last_output_at"] = runner_state.get("last_output_at") or current.get("last_output_at")
                current["current_task"] = "Finished with exit code " + str(exit_code)
                current["server_pid"] = os.getpid()
                current["runner_pid"] = runner_pid
                current["output"] = snapshot.get("output", current.get("output"))
                current["output_bytes"] = snapshot.get("output_bytes", current.get("output_bytes", 0))
                current["output_truncated"] = snapshot.get("output_truncated", current.get("output_truncated", False))
                changed = True
                job = current
        if changed and final_status == "completed" and job.get("action") == "local-build":
            job["artifacts"] = _collect_job_artifacts(job)
            with JOBS_LOCK:
                current = JOBS.get(job_id)
                if current:
                    current["artifacts"] = job["artifacts"]
    elif runner_alive:
        try:
            size = log_file.stat().st_size
            if size < offset:
                offset = 0
                pending = b""
            with log_file.open("rb") as stream:
                stream.seek(offset)
                chunk = stream.read(64 * 1024)
            if chunk:
                offset += len(chunk)
                pending += chunk
                while b"\n" in pending:
                    line, pending = pending.split(b"\n", 1)
                    _publish_job_output(snapshot, line.decode("utf-8", errors="replace"))
                with JOBS_LOCK:
                    current = JOBS.get(job_id)
                    if current and current.get("server_pid") != os.getpid():
                        current["output"] = snapshot.get("output", current.get("output"))
                        current["output_bytes"] = snapshot.get("output_bytes", current.get("output_bytes", 0))
                        current["output_truncated"] = snapshot.get("output_truncated", current.get("output_truncated", False))
                        current["last_output_at"] = runner_state.get("last_output_at") or current.get("last_output_at")
                        current["runner_log_offset"] = offset
                        current["runner_log_pending"] = pending
        except OSError:
            pass
    else:
        with JOBS_LOCK:
            current = JOBS.get(job_id)
            if current and current.get("server_pid") != os.getpid() and current.get("status") in ("queued", "running"):
                current["status"] = "interrupted"
                current["finished_at"] = now_iso()
                current["current_task"] = (
                    "Runner exited while its CLI/Gradle process tree may still be active; outcome unknown"
                    if _runner_process_tree_alive(runner_state)
                    else "Detached runner disappeared without a final exit status"
                )
                current["server_pid"] = os.getpid()
                changed = True
    if changed:
        _persist_job_index(state_root)


def _refresh_restored_runner_jobs(state_root: Path) -> None:
    with JOBS_LOCK:
        job_ids = [
            job.get("id") for job in JOBS.values()
            if job.get("server_pid") != os.getpid() and job.get("status") in ("queued", "running")
        ]
    for job_id in job_ids:
        if isinstance(job_id, str):
            _refresh_restored_runner_job(state_root, job_id)
