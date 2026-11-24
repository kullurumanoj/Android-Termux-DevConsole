def _trim_job_log(job: dict) -> None:
    """Keep the durable job log bounded, preserving its most recent output."""
    try:
        log_path = Path(job["log_file"])
        if log_path.stat().st_size <= MAX_DURABLE_LOG_BYTES:
            return
        marker_bytes = DURABLE_LOG_TRUNCATION_MARKER.encode("utf-8")
        keep_bytes = MAX_DURABLE_LOG_BYTES - len(marker_bytes)
        with log_path.open("rb") as saved_log:
            saved_log.seek(0, os.SEEK_END)
            current_size = saved_log.tell()
            offset = max(0, current_size - keep_bytes)
            saved_log.seek(offset)
            tail_bytes = saved_log.read()
        if offset:
            first_newline = tail_bytes.find(b"\n")
            if first_newline >= 0:
                tail_bytes = tail_bytes[first_newline + 1:]
        tail_bytes = tail_bytes[-keep_bytes:]
        # Truncate the existing inode in place: the Gradle child and the live
        # reader already hold file descriptors to it while the build is running.
        with log_path.open("r+b") as output:
            output.seek(0)
            output.truncate(0)
            output.write(marker_bytes + tail_bytes)
            output.flush()
        job["log_truncated"] = True
    except OSError:
        # A transient trim failure must not terminate the Gradle worker.
        logging.exception("Could not trim the durable output log for job %s", job.get("id", "unknown"))


def _publish_job_output(job: dict, text: str) -> None:
    """Publish output already written to disk into the bounded live dashboard tail."""
    if not text:
        return
    if not text.endswith("\n"):
        text += "\n"
    live_text = text
    live_bytes = live_text.encode("utf-8", errors="replace")
    if len(live_bytes) > MAX_OUTPUT_BYTES:
        prefix = "[An oversized output line was shortened in the live view.]\n"
        available = max(0, MAX_OUTPUT_BYTES - len(prefix.encode("utf-8")))
        live_text = prefix + live_bytes[-available:].decode("utf-8", errors="replace")
    live_size = len(live_text.encode("utf-8"))
    with JOBS_LOCK:
        output = job.setdefault("output", deque(maxlen=MAX_OUTPUT_LINES))
        output_bytes = job.get("output_bytes")
        if not isinstance(output_bytes, int):
            output_bytes = sum(len(item.encode("utf-8")) for item in output)
        while output and (output_bytes + live_size > MAX_OUTPUT_BYTES or len(output) >= MAX_OUTPUT_LINES):
            removed = output.popleft()
            output_bytes -= len(removed.encode("utf-8"))
            job["output_truncated"] = True
        output.append(live_text)
        job["output_bytes"] = output_bytes + live_size
        job["last_output_at"] = now_iso()
        last = text.rstrip()
        task_match = re.search(r"> Task ([^\s]+)", last)
        if task_match: job["current_task"] = task_match.group(1)
        elif last.startswith("> Configure project"): job["current_task"] = "Configure project"
        elif last.startswith("FAILURE:"): job["current_task"] = "Build failed"
        elif last.startswith("BUILD SUCCESSFUL"): job["current_task"] = "Finishing build"


def _append_job(job: dict, log, text: str) -> None:
    """Append generated output to the private log and publish it to the live tail."""
    if not text:
        return
    if not text.endswith("\n"):
        text += "\n"
    log.write(text)
    log.flush()
    _trim_job_log(job)
    try:
        # Keep caller-owned handles positioned at EOF after an in-place trim.
        log.seek(0, os.SEEK_END)
    except (OSError, AttributeError):
        pass
    _publish_job_output(job, text)

class DevConsoleServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def handle_error(self, request, client_address):
        exc_type, exc, _ = sys.exc_info()
        if exc_type and issubclass(exc_type, (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)):
            logging.debug("Browser connection closed while serving %s", client_address)
            return
        logging.exception("Unhandled HTTP request error from %s", client_address)

class Handler(BaseHTTPRequestHandler):
    server_version = "DevConsoleStudio/3.0"
    def log_message(self, fmt, *args):
        message = fmt % args if args else str(fmt)
        if re.search(r"\s[45][0-9]{2}\s", message):
            logging.warning("HTTP %s", message[:400])

    def _html_with_nonce(self, html: str) -> tuple[str, str]:
        nonce = base64.b64encode(secrets.token_bytes(18)).decode("ascii")
        def add_nonce(match):
            tag, attributes = match.group(1), match.group(2)
            if re.search(r"\bnonce\s*=", attributes, flags=re.I):
                return match.group(0)
            if tag.lower() == "script" and re.search(r"\bsrc\s*=", attributes, flags=re.I):
                return match.group(0)
            return f'<{tag}{attributes} nonce="{nonce}">'
        html = re.sub(r"<(script|style)(\b[^>]*)>", add_nonce, html, flags=re.I)
        policy = ("default-src 'self'; base-uri 'none'; object-src 'none'; frame-ancestors 'none'; "
                  "form-action 'self'; connect-src 'self'; img-src 'self' data:; "
                  f"script-src 'self' 'nonce-{nonce}'; script-src-attr 'none'; "
                  f"style-src 'self' 'nonce-{nonce}'; style-src-attr 'none'")
        return html, policy

    def _send(self, status: int, payload: bytes, content_type: str, extra: dict | None = None):
        self.send_response(status); self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        cache_control = next((value for key, value in (extra or {}).items() if key.lower() == "cache-control"), "no-store")
        self.send_header("Cache-Control", cache_control)
        self.send_header("X-Content-Type-Options", "nosniff"); self.send_header("Referrer-Policy", "no-referrer"); self.send_header("Cross-Origin-Resource-Policy", "same-origin"); self.send_header("X-Frame-Options", "DENY")
        csp_value = next((value for key, value in (extra or {}).items() if key.lower() == "content-security-policy"), DEFAULT_CSP)
        self.send_header("Content-Security-Policy", csp_value)
        if extra:
            for key, value in extra.items():
                if key.lower() not in ("content-security-policy", "cache-control"): self.send_header(key, value)
        self.end_headers(); self.wfile.write(payload)

    def _json(self, status: int, obj: dict):
        self._send(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _authorized(self) -> bool:
        if self.client_address[0] not in ("127.0.0.1", "::1"): return False
        host = self.headers.get("Host", "")
        if host not in (f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}", f"[::1]:{self.server.server_port}"): return False
        origin = self.headers.get("Origin")
        if origin and origin not in (f"http://127.0.0.1:{self.server.server_port}", f"http://localhost:{self.server.server_port}"): return False
        # Fetch Metadata provides an additional browser CSRF boundary. Older clients
        # may omit the header; when present, API requests must be same-origin.
        fetch_site = self.headers.get("Sec-Fetch-Site", "")
        if fetch_site and fetch_site != "same-origin": return False
        return secrets.compare_digest(self.headers.get("X-DevConsole-Token", ""), TOKEN)

    def _body_json(self, limit: int = MAX_BODY) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > limit: raise ValueError("Request is empty or too large.")
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        if not isinstance(payload, dict): raise ValueError("Invalid request object.")
        return payload

    def _requested_profile_slug(self) -> str | None:
        values = parse_qs(urlparse(self.path).query, keep_blank_values=True).get("profile", [])
        if len(values) > 1:
            raise ValueError("Choose exactly one project profile.")
        if not values or not values[0]:
            return None
        slug = values[0]
        if not PROFILE_SLUG_RE.fullmatch(slug):
            raise ValueError("The selected project profile is invalid.")
        return slug


    def _new_job(self, action, label, context=None, lock_scope="global", lock_key=""):
        job_id = str(uuid.uuid4())
        log_dir = self.server.state_root / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.server.state_root, 0o700)
        os.chmod(log_dir, 0o700)
        job = {
            "id": job_id, "action": action, "label": label, "status": "queued",
            "started_at": now_iso(), "finished_at": None, "exit_code": None,
            "log_file": str(log_dir / f"dashboard-{job_id}.log"),
            "output": deque(maxlen=MAX_OUTPUT_LINES), "output_bytes": 0,
            "output_truncated": False, "log_truncated": False,
            "current_task": "Queued", "last_output_at": now_iso(),
            "cancel_requested": False, "process": None, "runner_pid": None,
            "runner_state_file": "", "server_pid": os.getpid(),
            "remote_run_id": None, "remote_run_url": None,
            "context": _safe_job_context(context or {}),
            "artifacts": [], "lock_scope": lock_scope, "lock_key": lock_key,
            "queue_order": time.time_ns(), "queue_reason": "", "blocked_by_label": "",
        }
        with JOBS_LOCK:
            JOBS[job_id] = job
            _trim_job_history_locked()
        return job

    @staticmethod
    def _scope_conflicts(requested_scope, requested_slug, requested_key,
                         existing_scope, existing_slug, existing_key):
        if requested_scope == "global" or existing_scope == "global":
            return True
        if requested_scope == "project" and existing_scope == "project":
            return bool(requested_slug and requested_slug == existing_slug)
        if requested_scope == "independent" and existing_scope == "independent":
            return bool(requested_key and requested_key == existing_key)
        return False

    def _job_blocker_locked(self, lock_scope, lock_key, profile_slug, queue_order, exclude_job_id=""):
        """Find the earliest conflicting job. Caller must hold JOBS_LOCK."""
        active = []
        for item in JOBS.values():
            if item.get("id") == exclude_job_id or item.get("status") not in ("queued", "running"):
                continue
            # Running jobs own their locks; earlier queued jobs hold queue priority.
            if item.get("status") == "queued" and int(item.get("queue_order", 0) or 0) >= queue_order:
                continue
            active.append(item)
        active.sort(key=lambda item: int(item.get("queue_order", 0) or 0))
        for item in active:
            item_context = _safe_job_context(item.get("context", {}))
            if self._scope_conflicts(
                lock_scope, profile_slug, lock_key,
                _job_lock_scope(item), item_context.get("profile_slug", ""), _job_lock_key(item),
            ):
                return item
        if lock_scope == "project":
            occupied = [item for item in active if _job_lock_scope(item) == "project"]
            limit = _read_max_concurrent_project_jobs(self.server.state_root)
            if len(occupied) >= limit:
                return {
                    "id": "", "label": f"Parallel project-job limit ({limit})",
                    "status": "running", "action": "project-capacity", "lock_scope": "capacity",
                }
        return None

    @staticmethod
    def _busy_message(blocker, requested_scope, profile_slug):
        label = str(blocker.get("label") or blocker.get("action") or "Another operation")
        status = str(blocker.get("status") or "active")
        if blocker.get("action") == "project-capacity":
            return f"{label} is currently full. Queue this project operation or wait for a slot to open."
        if _job_lock_scope(blocker) == "global":
            return f"{label} is {status}. It needs exclusive access to shared Termux resources."
        if requested_scope == "project":
            return f"{label} is {status} for this project. Only one active operation per project is allowed."
        if requested_scope == "independent":
            return f"{label} is {status}. Another operation of this type is already in progress."
        return f"{label} is {status}. This operation needs all project jobs to finish first."

    @staticmethod
    def _public_blocker(blocker):
        if not blocker:
            return {}
        scope = blocker.get("lock_scope")
        if scope not in ("global", "project", "independent", "capacity"):
            scope = _job_lock_scope(blocker)
        return {
            "id": str(blocker.get("id") or ""),
            "label": str(blocker.get("label") or blocker.get("action") or "Another operation")[:160],
            "status": str(blocker.get("status") or "active"),
            "scope": scope,
        }

    def _dispatch_job(self, job_id, target, args):
        """Wait for the scoped lock/worker slot, then run the admitted operation."""
        last_reason = ""
        while True:
            admitted = cancelled = changed = False
            with JOB_START_LOCK:
                with JOBS_LOCK:
                    job = JOBS.get(job_id)
                    if not job or job.get("status") not in ("queued", "running"):
                        return
                    if job.get("cancel_requested"):
                        cancelled = True
                    else:
                        context = _safe_job_context(job.get("context", {}))
                        scope = _job_lock_scope(job)
                        blocker = self._job_blocker_locked(
                            scope, _job_lock_key(job), context.get("profile_slug", ""),
                            int(job.get("queue_order", 0) or 0), exclude_job_id=job_id,
                        )
                        if blocker is None:
                            job["status"] = "running"
                            job["current_task"] = "Starting operation…"
                            job["queue_reason"] = ""
                            job["blocked_by_label"] = ""
                            admitted = changed = True
                        else:
                            reason = self._busy_message(blocker, scope, context.get("profile_slug", ""))
                            if reason != last_reason:
                                job["current_task"] = "Waiting for: " + reason
                                job["queue_reason"] = reason[:240]
                                job["blocked_by_label"] = str(blocker.get("label") or blocker.get("action") or "")[:160]
                                last_reason = reason
                                changed = True
            if cancelled:
                self._finish_job(job_id, 130, "Operation cancelled while waiting in the queue.")
                return
            if changed:
                _persist_job_index(self.server.state_root)
            if admitted:
                try:
                    with JOBS_LOCK:
                        admitted_job = JOBS.get(job_id)
                    if admitted_job and admitted_job.get("action") == "local-build":
                        _snapshot_job_artifacts(admitted_job)
                        _persist_job_index(self.server.state_root)
                    target(job_id, *args)
                except Exception as exc:
                    self._finish_job(job_id, 1, f"DevConsole operation failed: {type(exc).__name__}: {exc}")
                return
            time.sleep(0.25)

    def _start_job(self, action, label, target, args=(), context=None,
                   lock_scope=None, lock_key=None, queue_if_busy=False, allow_duplicate=False):
        safe_context = _safe_job_context(context or {})
        requested_slug = safe_context.get("profile_slug", "")
        if lock_scope is None:
            if action in GLOBAL_JOB_ACTIONS:
                lock_scope = "global"
            elif action in INDEPENDENT_JOB_KEYS:
                lock_scope = "independent"
            elif requested_slug:
                lock_scope = "project"
            else:
                lock_scope = "global"
        if lock_scope not in ("global", "project", "independent"):
            raise ValueError("Invalid DevConsole operation lock scope.")
        if lock_scope == "project" and not requested_slug:
            raise ValueError("A project-scoped operation requires a selected project profile.")
        if lock_key is None:
            lock_key = INDEPENDENT_JOB_KEYS.get(action, "")
        with JOB_START_LOCK:
            # Imports and removals share this registry lock with project admission.
            # If an import is resolving/reusing an existing profile, a build cannot
            # enter that profile in the middle of its settings update (and vice versa).
            registry_guard = PROJECT_REGISTRY_LOCK if lock_scope == "project" else nullcontext()
            with registry_guard:
                with JOBS_LOCK:
                    queued_count = sum(1 for item in JOBS.values() if item.get("status") == "queued")
                    if queued_count >= MAX_QUEUED_JOBS:
                        raise OperationBusyError(
                            f"The DevConsole job queue is full ({MAX_QUEUED_JOBS} waiting jobs). Wait for a slot before submitting more work.",
                            {"action": "queue-capacity", "label": "Job queue capacity", "status": "full", "lock_scope": "capacity"},
                            can_queue=False,
                        )
                    if action in ("local-build", "github-build") and not allow_duplicate:
                        requested = safe_context
                        duplicate = next((item for item in JOBS.values()
                            if item.get("status") in ("queued", "running")
                            and item.get("action") == action
                            and (existing := _safe_job_context(item.get("context", {}))).get("profile_slug") == requested.get("profile_slug")
                            and existing.get("branch") == requested.get("branch")
                            and existing.get("task") == requested.get("task")
                            and existing.get("mode") == requested.get("mode")), None)
                        if duplicate:
                            raise OperationBusyError(
                                "An equivalent build is already queued or running for this project, branch and task.",
                                self._public_blocker(duplicate),
                            )
                job = self._new_job(action, label, safe_context, lock_scope, lock_key or "")
                with JOBS_LOCK:
                    blocker = self._job_blocker_locked(
                        lock_scope, lock_key or "", requested_slug,
                        int(job["queue_order"]), exclude_job_id=job["id"],
                    )
                    if blocker and not queue_if_busy:
                        JOBS.pop(job["id"], None)
                        raise OperationBusyError(
                            self._busy_message(blocker, lock_scope, requested_slug),
                            self._public_blocker(blocker),
                        )
                    if blocker:
                        reason = self._busy_message(blocker, lock_scope, requested_slug)
                        job["current_task"] = "Waiting for: " + reason
                        job["queue_reason"] = reason[:240]
                        job["blocked_by_label"] = str(blocker.get("label") or blocker.get("action") or "")[:160]
                if not _persist_job_index(self.server.state_root):
                    with JOBS_LOCK:
                        JOBS.pop(job["id"], None)
                    raise OSError("Cannot save job history in Termux storage. Check the DevConsole state directory permissions.")
                JOB_EXECUTOR.submit(self._dispatch_job, job["id"], target, args)
                return job["id"]

    @staticmethod
    def _public_job(job: dict, include_output: bool = False) -> dict:
        data = {key: job.get(key) for key in ("id","action","label","status","started_at","finished_at",
               "exit_code","log_file","current_task","last_output_at","cancel_requested","remote_run_id",
               "lock_scope","queue_reason","blocked_by_label")}
        data["remote_run_url"] = _safe_remote_run_url(
            job.get("remote_run_url"), data.get("remote_run_id")
        )
        try:
            started = datetime.fromisoformat(job["started_at"])
            ended_raw = job.get("finished_at")
            ended = datetime.fromisoformat(ended_raw) if ended_raw else datetime.now(timezone.utc)
            data["elapsed_seconds"] = max(0, int((ended - started).total_seconds()))
        except (KeyError, ValueError, TypeError): data["elapsed_seconds"] = 0
        context = job.get("context", {})
        for key in ("profile_slug", "profile_name", "branch", "commit", "mode", "task"):
            data[key] = context.get(key, "")
        data["artifacts"] = job.get("artifacts", [])
        truncation_note = LIVE_OUTPUT_TRUNCATION_MARKER if job.get("output_truncated") else ""
        if include_output: data["output"] = truncation_note + "".join(job.get("output", []))
        else: data["tail"] = truncation_note + "".join(list(job.get("output", []))[-8:])
        return data

    def _append_job_message(self, job_id: str, message: str):
        job = JOBS[job_id]
        with open(job["log_file"], "a", encoding="utf-8") as log: _append_job(job, log, message)

    def _run_stream(self, job_id: str, command: list[str], cwd: str | None = None,
                    env: dict | None = None, input_text: str | None = None) -> int:
        """Run a detached CLI worker and tail its durable log while it runs.

        The runner owns the child stdout pipe and persists its PID/exit state.
        If this HTTP server exits, the runner and Gradle process keep running.
        """
        state_root = self.server.state_root
        runner_dir = state_root / "job-runners"
        runner_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(state_root, 0o700)
        os.chmod(runner_dir, 0o700)
        with JOBS_LOCK:
            job = JOBS[job_id]
            if job["cancel_requested"]:
                return 130
            job["status"] = "running"
            job["current_task"] = command[0] if command else "Starting"
            log_file = Path(job["log_file"])
        runner_state = runner_dir / (job_id + ".json")
        spec_path = runner_dir / ("." + job_id + ".launch.json")
        if runner_dir.is_symlink() or runner_state.is_symlink() or spec_path.is_symlink() or log_file.is_symlink():
            raise OSError("Refusing to use a symlinked DevConsole job-runner path.")
        runner_script = Path(__file__).resolve().parent / "tools" / "job_runner.py"
        if not runner_script.is_file():
            # Repository tests run the source server directly; the Termux
            # installer places the helper under the installed web/tools folder.
            runner_script = Path(__file__).resolve().parent.parent / "tools" / "job_runner.py"
        if not runner_script.is_file() or runner_script.is_symlink():
            raise FileNotFoundError("The detached DevConsole job runner is missing. Update DevConsole and run bash install.sh.")
        launch = {
            "job_id": job_id,
            "command": [str(item) for item in command],
            "cwd": str(Path(cwd or Path.home()).resolve()),
            "environment": {str(key): str(value) for key, value in (env or os.environ).items()},
            "state_root": str(state_root.resolve()),
            "state_file": str(runner_state),
            "log_file": str(log_file),
        }
        temporary = spec_path.with_name(spec_path.name + ".tmp")
        try:
            temporary.write_text(json.dumps(launch, ensure_ascii=True, separators=(",", ":")) + "\\n",
                                 encoding="utf-8")
            os.chmod(temporary, 0o600)
            os.replace(temporary, spec_path)
            os.chmod(spec_path, 0o600)
        except Exception:
            temporary.unlink(missing_ok=True)
            raise
        _persist_job_index(state_root)
        start_offset = log_file.stat().st_size if log_file.exists() else 0
        runner_output = log_file.open("ab", buffering=0)
        try:
            proc = subprocess.Popen(
                [sys.executable, "-u", str(runner_script), "--spec", str(spec_path)],
                cwd=str(Path.home()),
                stdin=subprocess.PIPE if input_text is not None else subprocess.DEVNULL,
                stdout=runner_output,
                stderr=subprocess.STDOUT,
                bufsize=64 * 1024,
                close_fds=True,
                start_new_session=True,
            )
        except Exception:
            runner_output.close()
            spec_path.unlink(missing_ok=True)
            raise
        with JOBS_LOCK:
            job["process"] = proc
            job["runner_pid"] = proc.pid
            job["runner_state_file"] = str(runner_state)
            job["server_pid"] = os.getpid()
        _persist_job_index(state_root)
        if input_text is not None and proc.stdin is not None:
            try:
                proc.stdin.write(input_text.encode("utf-8"))
                proc.stdin.flush()
            except (BrokenPipeError, OSError):
                pass
            finally:
                proc.stdin.close()
                input_text = None

        offset = start_offset
        pending = b""
        try:
            while True:
                try:
                    current_size = log_file.stat().st_size
                except OSError:
                    current_size = offset
                if current_size < offset:
                    # The detached runner may have rolled the bounded log over.
                    offset = 0
                    pending = b""
                chunk = b""
                try:
                    with log_file.open("rb") as stream:
                        stream.seek(offset)
                        chunk = stream.read(64 * 1024)
                except OSError:
                    pass
                if chunk:
                    offset += len(chunk)
                    pending += chunk
                    while b"\\n" in pending:
                        line, pending = pending.split(b"\\n", 1)
                        _publish_job_output(job, line.decode("utf-8", errors="replace"))
                return_code = proc.poll()
                if return_code is not None:
                    # The runner has exited and closed its log descriptor. Drain
                    # the final bytes before returning to the outer job worker.
                    try:
                        final_size = log_file.stat().st_size
                        if final_size < offset:
                            offset = 0
                        with log_file.open("rb") as stream:
                            stream.seek(offset)
                            tail = stream.read()
                        pending += tail
                    except OSError:
                        pass
                    if pending:
                        _publish_job_output(job, pending.decode("utf-8", errors="replace"))
                        pending = b""
                    break
                time.sleep(0.15)
            code = proc.wait()
            _trim_job_log(job)
        finally:
            runner_output.close()
            spec_path.unlink(missing_ok=True)
            with JOBS_LOCK:
                current = JOBS.get(job_id)
                if current is not None:
                    current["process"] = None
            _persist_job_index(state_root)
        try:
            runner_result = json.loads(runner_state.read_text(encoding="utf-8"))
            if isinstance(runner_result, dict) and isinstance(runner_result.get("exit_code"), int):
                code = int(runner_result["exit_code"])
        except (OSError, UnicodeError, json.JSONDecodeError):
            pass
        return code

    def _run_jdk_install(self, job_id: str, project_dir: str, profile_slug: str) -> int:
        manager = _jdk_manager_path(self.server.config_root)
        if manager is None:
            raise FileNotFoundError(
                "The project JDK manager is missing and could not be restored. "
                "Update the DevConsole source checkout and run bash install.sh once."
            )
        command = [
            sys.executable, str(manager), "install", "--project", project_dir,
        ]
        code = self._run_stream(job_id, command, cwd=str(Path.home()))
        if code:
            return code
        state, values, _ = self._profile_or_error(profile_slug)
        inspection = _inspect_project_jdk(values, state, self.server.config_root)
        if not inspection.get("ok"):
            self._append_job_message(
                job_id,
                "The package installation ended, but the project still has no compatible, healthy JDK: "
                + str(inspection.get("error") or "JDK verification failed."),
            )
            return 1
        selected = inspection["selected"]
        self._append_job_message(
            job_id,
            f"Verified JDK {selected['version']} at {selected['home']}. The project is ready for a local build.",
        )
        return 0

    def _finish_job(self, job_id: str, code: int, error: str = ""):
        with JOBS_LOCK:
            job = JOBS.get(job_id)
        if not job:
            return
        if error:
            with open(job["log_file"], "a", encoding="utf-8") as log:
                _append_job(job, log, error.rstrip())
        with JOBS_LOCK:
            job["exit_code"] = code
            job["finished_at"] = now_iso()
            job["status"] = "cancelled" if job["cancel_requested"] else ("completed" if code == 0 else "failed")
            job["process"] = None
            if job["status"] != "cancelled" and job.get("current_task") in ("Queued", ""):
                job["current_task"] = "Completed" if code == 0 else "Failed"
            completed_local_build = job["status"] == "completed" and job.get("action") == "local-build"
        if completed_local_build:
            artifacts = _collect_job_artifacts(job)
            failed_release_validation = [
                item for item in artifacts
                if item.get("label") in ("Release APK", "Release AAB")
                and item.get("validation_state") not in ("signature_valid", "fully_validated")
            ]
            try:
                _write_artifact_manifest(self.server.state_root, job, artifacts)
            except (OSError, ValueError) as exc:
                artifacts = []
                self._append_job_message(job_id, "Artifact provenance manifest could not be saved; no artifacts were published: " + str(exc))
            with JOBS_LOCK:
                current = JOBS.get(job_id)
                if current is not None:
                    current["artifacts"] = artifacts
                    if failed_release_validation:
                        current["status"] = "failed"
                        current["exit_code"] = 1
                        current["current_task"] = "Release artifact validation failed"
            if failed_release_validation:
                details = "; ".join(
                    item.get("label", "Release artifact") + ": " + item.get("validation_state", "not_verified")
                    for item in failed_release_validation
                )
                self._append_job_message(
                    job_id,
                    "Release build was not accepted because artifact validation was invalid or incomplete. "
                    + details + ". Install the required Android SDK/bundletool validation tools or correct the artifact before distribution."
                )
            if not artifacts:
                self._append_job_message(job_id, "No new APK/AAB output was produced by this job. Existing files from earlier builds were not attached.")
        _persist_job_index(self.server.state_root)

    def _guard_worker(self, job_id: str, worker, *args):
        try: self._finish_job(job_id, worker(job_id, *args))
        except Exception as exc: self._finish_job(job_id, 1, f"DevConsole operation failed: {type(exc).__name__}: {exc}")

