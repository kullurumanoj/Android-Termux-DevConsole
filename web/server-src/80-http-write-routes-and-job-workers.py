    def do_POST(self):
        path=urlparse(self.path).path
        if not self._authorized(): self._json(403,{"error":"Local dashboard authorization failed. Reload the page."}); return
        if path == "/api/signing-credentials/forget":
            try:
                payload = self._body_json(4096)
                if payload != {}:
                    raise ValueError("This action does not accept input values.")
                profile_slug = self._requested_profile_slug()
                state, _values, _profile_path = self._profile_or_error(profile_slug)
                slug = state["slug"]
                with JOB_START_LOCK:
                    with JOBS_LOCK:
                        active_release = next((
                            job for job in JOBS.values()
                            if job.get("action") == "local-build"
                            and job.get("status") in ("queued", "running")
                            and _safe_job_context(job.get("context", {})).get("profile_slug") == slug
                            and _safe_job_context(job.get("context", {})).get("task") == "release"
                        ), None)
                    if active_release:
                        raise OperationBusyError("A local Release build is active. Forget saved signing passwords after it finishes.")
                    removed = _delete_signing_credentials(self.server.state_root, slug)
                self._json(200, {"removed": removed})
            except OperationBusyError as exc:
                self._json(409, {"error": str(exc)})
            except (ValueError, OSError) as exc:
                self._json(400, {"error": str(exc)})
            return
        if path == "/api/backup/delete":
            try:
                payload = self._body_json(4096)
                folder = payload.get("folder", "")
                name = payload.get("name", "")
                if not isinstance(folder, str) or not isinstance(name, str):
                    raise ValueError("Invalid backup selection.")
                with JOBS_LOCK:
                    active_backup = any(
                        job.get("action") in ("backup-local", "backup-github", "restore-local", "restore-github")
                        and job.get("status") in ("queued", "running")
                        for job in JOBS.values()
                    )
                    if active_backup:
                        self._json(409, {"error": "Wait for the current backup or restore to finish before deleting a snapshot."})
                        return
                    deleted = _delete_backup_snapshot(folder, name)
                self._json(200, {"ok": True, **deleted})
            except FileNotFoundError as exc:
                self._json(404, {"error": str(exc)})
            except PermissionError as exc:
                self._json(403, {"error": str(exc)})
            except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                self._json(400, {"error": str(exc)})
            except OSError as exc:
                self._json(500, {"error": "Could not delete the backup: " + str(exc)})
            return
        if path == "/api/client-diagnostics":
            try:
                diagnostic_payload = self._body_json(16 * 1024)
            except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                self._json(400, {"error": str(exc)}); return
            client_id = str(diagnostic_payload.get("client_id", ""))
            events = diagnostic_payload.get("events", [])
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", client_id) or not isinstance(events, list):
                self._json(400, {"error": "Invalid client diagnostics payload."}); return
            safe_lines = []
            for item in events[:25]:
                if not isinstance(item, dict):
                    continue
                event_name = str(item.get("event", ""))[:48]
                if not re.fullmatch(r"[a-z0-9_-]{1,48}", event_name):
                    continue
                detail = _redact_diagnostic_text(re.sub(r"[\r\n\t]+", " ", str(item.get("detail", "")))[:320])
                profile = str(item.get("profile", ""))
                if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", profile):
                    profile = ""
                job_id = str(item.get("job_id", ""))
                try:
                    job_id = str(uuid.UUID(job_id)) if job_id else ""
                except (ValueError, TypeError, AttributeError):
                    job_id = ""
                step = item.get("step")
                if type(step) is not int or not 1 <= step <= 5:
                    step = None
                safe_lines.append(json.dumps({
                    "server_received_at": now_iso(),
                    "client_at": str(item.get("at", ""))[:40],
                    "client_id": client_id,
                    "event": event_name,
                    "detail": detail,
                    "online": item.get("online") if type(item.get("online")) is bool else None,
                    "visibility": item.get("visibility") if item.get("visibility") in ("visible", "hidden", "prerender", "unloaded") else "",
                    "view": item.get("view") if item.get("view") in ("workflow", "tools") else "",
                    "step": step,
                    "profile": profile,
                    "job_id": job_id,
                }, ensure_ascii=False))
            if not safe_lines:
                self._json(202, {"accepted": 0}); return
            log_dir = self.server.state_root / "logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            client_log = log_dir / "dashboard-client.log"
            try:
                os.chmod(self.server.state_root, 0o700); os.chmod(log_dir, 0o700)
                with client_log.open("a", encoding="utf-8") as stream:
                    os.chmod(client_log, 0o600)
                    stream.write("\n".join(safe_lines) + "\n"); stream.flush()
                if client_log.stat().st_size > MAX_CLIENT_DIAGNOSTIC_BYTES:
                    with client_log.open("rb") as stream:
                        stream.seek(-MAX_CLIENT_DIAGNOSTIC_BYTES, os.SEEK_END)
                        tail = stream.read()
                    newline = tail.find(b"\n")
                    if newline >= 0:
                        tail = tail[newline + 1:]
                    temporary = client_log.with_name(client_log.name + ".tmp")
                    temporary.write_bytes(b"[Earlier browser diagnostics were trimmed to the most recent 1 MiB.]\n" + tail)
                    os.chmod(temporary, 0o600); os.replace(temporary, client_log)
            except OSError as exc:
                logging.exception("Could not persist browser diagnostics")
                self._json(500, {"error": "Could not save browser diagnostics: " + str(exc)}); return
            self._json(202, {"accepted": len(safe_lines)}); return
        try:
            profile_slug = self._requested_profile_slug()
        except ValueError as exc:
            self._json(400, {"error": str(exc)}); return

        if path == "/api/trust/accept":
            try:
                payload = self._body_json(8192)
                state, values, _ = self._profile_or_error(profile_slug)
                trust = accept_project_trust(
                    self.server.config_root, state["slug"], values.get("GITHUB_REPO") or state["project_dir"],
                    values.get("TARGET_BRANCH", "main"), state.get("build_head", ""), state["build_dir"],
                    payload.get("identity", ""),
                )
                self._json(200, trust)
            except (ValueError, OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                self._json(409, {"error": str(exc)})
            return

        if path == "/api/profile/signer":
            try:
                payload = self._body_json(8192)
                if not isinstance(payload, dict) or set(payload) - {"sha256", "confirmed"}:
                    raise ValueError("Submit only the signer SHA-256 fingerprint and explicit confirmation.")
                new_fingerprint = normalize_fingerprint(payload.get("sha256", ""))
                confirmed = payload.get("confirmed") is True
                with JOB_START_LOCK:
                    with PROJECT_REGISTRY_LOCK:
                        state, values, profile_path = self._profile_or_error(profile_slug)
                        slug = state["slug"]
                        try:
                            old_fingerprint = normalize_fingerprint(values.get("RELEASE_EXPECTED_SIGNER_SHA256", ""))
                        except ValueError as exc:
                            raise ValueError("The existing signer fingerprint is malformed. Correct RELEASE_EXPECTED_SIGNER_SHA256 in the profile before changing the pin.") from exc
                        with JOBS_LOCK:
                            active = [
                                job for job in JOBS.values()
                                if job.get("status") in ("queued", "running")
                                and _safe_job_context(job.get("context", {})).get("profile_slug") == slug
                            ]
                        if active:
                            raise OperationBusyError("This project's operation is still running. Change the signer pin after it finishes.")
                        if old_fingerprint != new_fingerprint:
                            if not confirmed:
                                raise ValueError("Explicit confirmation is required to add, rotate or clear the expected signer fingerprint.")
                            previous_history = read_rotation_history(self.server.config_root, slug)
                            updated_history = (previous_history + [make_rotation_record(old_fingerprint, new_fingerprint)])[-100:]
                            write_rotation_history(self.server.config_root, slug, updated_history)
                            try:
                                _write_profile_values(profile_path, {"RELEASE_EXPECTED_SIGNER_SHA256": new_fingerprint})
                            except Exception:
                                write_rotation_history(self.server.config_root, slug, previous_history)
                                raise
                self._json(200, {"saved": True, "profile": _profile_state(self.server.config_root, slug)})
            except OperationBusyError as exc:
                self._json(409, {"error": str(exc)})
            except (ValueError, OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                self._json(400, {"error": str(exc)})
            return

        if path=="/api/jdk/repair":
            try:
                state, values, _ = self._profile_or_error(profile_slug)
                if _jdk_manager_path(self.server.config_root) is None:
                    raise FileNotFoundError(
                        "The JDK manager could not be restored. Open the DevConsole source checkout "
                        "in Termux and run bash install.sh, then retry."
                    )
                self._json(200, _inspect_project_jdk(values, state, self.server.config_root))
            except FileNotFoundError as exc:
                self._json(503, {"error": str(exc)})
            except (ValueError, RuntimeError, OSError) as exc:
                self._json(400, {"error": str(exc)})
            return

        if path=="/api/jdk/install":
            try:
                state, values, _ = self._profile_or_error(profile_slug)
                if values.get("JDK_SELECTION", "auto") != "auto":
                    raise ValueError("Switch this project's JDK selection to Auto before installing a compatible JDK.")
                project = _jdk_project_directory(values, state)
                if _jdk_manager_path(self.server.config_root) is None:
                    raise FileNotFoundError(
                        "The JDK manager is unavailable. Repair the DevConsole installation before installing Java."
                    )
                # pkg updates the Termux package index globally, so this maintenance
                # operation waits until every project job has finished.
                queue_payload = self._body_json(4096)
                job_id = self._start_job(
                    "jdk-install", "Install compatible Termux JDK",
                    self._guard_worker,
                    (self._run_jdk_install, str(project), state["slug"]),
                    context={"profile_slug": state["slug"], "profile_name": state["name"]},
                    lock_scope="global", queue_if_busy=queue_payload.get("queue_when_busy") is True,
                )
                self._json(202, {"job_id": job_id})
            except OperationBusyError as exc:
                self._json(409, {"error": str(exc), "code": "operation_busy", "can_queue": exc.can_queue, "blocker": exc.blocker})
            except FileNotFoundError as exc:
                self._json(503, {"error": str(exc)})
            except (ValueError, OSError) as exc:
                self._json(400, {"error": str(exc)})
            return

        if path=="/api/profile/jdk":
            try:
                payload = self._body_json(8192)
                selection = payload.get("selection", "auto")
                jdk_home = payload.get("jdk_home", "")
                if selection not in ("auto", "custom"):
                    raise ValueError("Choose automatic selection or a manual JDK override.")
                if not isinstance(jdk_home, str) or len(jdk_home) > 4096 or any(ch in jdk_home for ch in ("\n", "\r", "\x00")):
                    raise ValueError("The selected JDK path is invalid.")
                if selection == "custom" and (not jdk_home or not Path(jdk_home).expanduser().is_absolute()):
                    raise ValueError("Choose an absolute path for the manual JDK override.")
                with JOB_START_LOCK:
                    # Serialize profile writes with GitHub import/reuse and project removal.
                    with PROJECT_REGISTRY_LOCK:
                        state, values, profile_path = self._profile_or_error(profile_slug)
                        slug = state["slug"]
                        with JOBS_LOCK:
                            active = [
                                job for job in JOBS.values()
                                if job.get("status") in ("queued", "running")
                                and _safe_job_context(job.get("context", {})).get("profile_slug") == slug
                            ]
                        if active:
                            raise OperationBusyError("This project's build or operation is still running. Change its JDK setting after it finishes.")
                        if selection == "custom":
                            manager = _jdk_manager_path(self.server.config_root)
                            if manager is None:
                                raise FileNotFoundError("The project JDK manager is not installed. Update DevConsole and run bash install.sh again.")
                            project = _jdk_project_directory(values, state)
                            check = subprocess.run(
                                [sys.executable, str(manager), "inspect", "--project", str(project),
                                 "--selection", "custom", "--jdk-home", jdk_home, "--json"],
                                capture_output=True, text=True, encoding="utf-8", errors="replace",
                                timeout=90, check=False,
                            )
                            try:
                                checked = json.loads(check.stdout)
                            except json.JSONDecodeError as exc:
                                raise RuntimeError("JDK manager returned an invalid response. " + (check.stderr or check.stdout)[:1000]) from exc
                            if not checked.get("ok"):
                                raise ValueError(checked.get("error") or "The selected JDK is not compatible with this project.")
                        _write_profile_values(profile_path, {
                            "JDK_SELECTION": selection,
                            "JDK_HOME": jdk_home if selection == "custom" else "",
                        })
                updated_state, updated_values, _ = self._profile_or_error(slug)
                result = _inspect_project_jdk(updated_values, updated_state)
                self._json(200, {"saved": True, **result})
            except OperationBusyError as exc:
                self._json(409, {"error": str(exc)})
            except FileNotFoundError as exc:
                self._json(503, {"error": str(exc)})
            except (ValueError, RuntimeError, OSError, UnicodeDecodeError, json.JSONDecodeError, subprocess.TimeoutExpired) as exc:
                self._json(400, {"error": str(exc)})
            return

        if path=="/api/profile/metadata":
            try:
                payload = self._body_json(8192)
                allowed_fields = {"package", "version_name", "version_code", "flavor", "build_type"}
                if not isinstance(payload, dict) or set(payload) - allowed_fields:
                    raise ValueError("Submit only supported Android metadata fields.")
                raw_values = {}
                for field in allowed_fields:
                    value = payload.get(field, "")
                    if not isinstance(value, str) or len(value) > 160 or any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
                        raise ValueError(f"The {field.replace('_', ' ')} value is invalid or too long.")
                    raw_values[field] = value.strip()
                package = raw_values["package"]
                if package and not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+", package):
                    raise ValueError("Application ID must use dot-separated Android package segments.")
                if raw_values["version_code"] and not re.fullmatch(r"[1-9][0-9]{0,11}", raw_values["version_code"]):
                    raise ValueError("Version code must be a positive integer.")
                for field in ("flavor", "build_type"):
                    value = raw_values[field]
                    if value and not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", value):
                        raise ValueError(f"{field.replace('_', ' ').title()} may contain letters, numbers, dot, underscore and hyphen only.")
                field_keys = {
                    "package": "ANDROID_PACKAGE", "version_name": "ANDROID_VERSION_NAME",
                    "version_code": "ANDROID_VERSION_CODE", "flavor": "ANDROID_FLAVOR",
                    "build_type": "ANDROID_BUILD_TYPE",
                }
                updates = {field_keys[field]: value for field, value in raw_values.items()}
                for field, value in raw_values.items():
                    key = field_keys[field]
                    updates[key + "_SOURCE"] = "user-verified manual override" if value else "not configured"
                updates["ANDROID_PACKAGE_CONFIDENCE"] = "user-verified" if package else "unknown"
                with JOB_START_LOCK:
                    with PROJECT_REGISTRY_LOCK:
                        state, _values, profile_path = self._profile_or_error(profile_slug)
                        slug = state["slug"]
                        with JOBS_LOCK:
                            active = [
                                job for job in JOBS.values()
                                if job.get("status") in ("queued", "running")
                                and _safe_job_context(job.get("context", {})).get("profile_slug") == slug
                            ]
                        if active:
                            raise OperationBusyError("This project's operation is still running. Save metadata after it finishes.")
                        _write_profile_values(profile_path, updates)
                self._json(200, {"saved": True, "profile": _profile_state(self.server.config_root, slug)})
            except OperationBusyError as exc:
                self._json(409, {"error": str(exc)})
            except (ValueError, OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                self._json(400, {"error": str(exc)})
            return

        if path=="/api/projects/remove":
            try:
                payload = self._body_json(4096)
                slug = payload.get("slug")
                if not isinstance(slug, str) or not PROFILE_SLUG_RE.fullmatch(slug):
                    raise ValueError("Choose a valid configured project to remove.")
                # Profile registry writes are serialized with imports. Removal only
                # conflicts with a global operation or work on the selected project.
                with JOB_START_LOCK:
                    with PROJECT_REGISTRY_LOCK:
                        with JOBS_LOCK:
                            active = [
                                job for job in JOBS.values()
                                if job.get("status") in ("queued", "running")
                                and (
                                    _job_lock_scope(job) == "global"
                                    or (_job_lock_scope(job) == "project"
                                        and _safe_job_context(job.get("context", {})).get("profile_slug") == slug)
                                )
                            ]
                        if active:
                            blocker = active[0]
                            label = blocker.get("label") or blocker.get("action") or "A project operation"
                            raise OperationBusyError(
                                f"{label} is still {blocker['status']}. Finish the conflicting operation before removing this project.",
                                self._public_blocker(blocker),
                            )
                        _delete_signing_credentials(self.server.state_root, slug)
                        result = _remove_project_profile(self.server.config_root, slug)
                self._json(200, {
                    "removed": True,
                    "message": result["name"] + " was removed from DevConsole. Its source checkout, build worktree, APK/AAB files, keystore files and build history were left untouched.",
                    **result,
                })
            except OperationBusyError as exc:
                self._json(409, {"error": str(exc), "code": "project_busy", "blocker": exc.blocker})
            except FileNotFoundError as exc:
                self._json(404, {"error": str(exc)})
            except (ValueError, OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                self._json(400, {"error": str(exc)})
            return
        if path=="/api/settings/concurrency":
            try:
                payload = self._body_json(4096)
                value = payload.get("max_concurrent_project_jobs")
                if type(value) is not int:
                    raise ValueError("Concurrency limit must be a whole number.")
                if not MIN_MAX_CONCURRENT_PROJECT_JOBS <= value <= MAX_MAX_CONCURRENT_PROJECT_JOBS:
                    raise ValueError(
                        f"Choose a concurrency limit from {MIN_MAX_CONCURRENT_PROJECT_JOBS} "
                        f"to {MAX_MAX_CONCURRENT_PROJECT_JOBS}."
                    )
                # Serialize preference changes with job admission so new starts
                # always observe the saved limit.
                with JOB_START_LOCK:
                    if not _write_max_concurrent_project_jobs(self.server.state_root, value):
                        raise OSError("Could not save the concurrency setting in Termux storage.")
                self._json(200, _concurrency_settings_payload(self.server.state_root))
            except (ValueError, OSError, UnicodeDecodeError) as exc:
                self._json(400, {"error": str(exc)})
            return
        if path=="/api/github/import":
            try:
                payload = self._body_json(4096)
                repository = validate_repository(payload.get("repository"))
                job_id = self._start_job(
                    "github-import", "Import GitHub repository: " + repository,
                    self._guard_worker, (self._github_import_worker, repository),
                    lock_scope="independent", lock_key="github-import",
                    queue_if_busy=payload.get("queue_when_busy") is True,
                )
                self._json(202, {"job_id": job_id})
            except OperationBusyError as exc:
                self._json(409, {"error": str(exc), "code": "operation_busy", "can_queue": exc.can_queue, "blocker": exc.blocker})
            except (GitHubImportError,ValueError,UnicodeDecodeError,json.JSONDecodeError) as exc:
                self._json(400,{"error":str(exc)})
            return
        if path=="/api/keystore-upload":
            try:
                length=int(self.headers.get("Content-Length","0"))
                if length<=0 or length>MAX_KEYSTORE_BYTES: self._json(413,{"error":"Keystore must be between 1 byte and 20 MB."}); return
                filename=unquote(self.headers.get("X-File-Name","keystore.jks")); suffix=Path(filename).suffix.lower()
                if suffix not in (".jks",".keystore",".p12",".pfx"): self._json(400,{"error":"Choose a .jks, .keystore, .p12 or .pfx file."}); return
                state=_profile_state(self.server.config_root, profile_slug); slug=state.get("slug","")
                if not slug: self._json(400,{"error":"Select a project before uploading a keystore."}); return
                content=self.rfile.read(length)
                if len(content)!=length: self._json(400,{"error":"The keystore upload was incomplete."}); return
                directory=self.server.config_root/"keystores"/slug; directory.mkdir(parents=True,exist_ok=True)
                os.chmod(self.server.config_root,0o700); os.chmod(directory.parent,0o700); os.chmod(directory,0o700)
                cutoff=time.time()-24*60*60
                for prior in directory.glob("picker-*"):
                    try:
                        if re.fullmatch(r"picker-[0-9a-f]{32}\.(jks|keystore|p12|pfx)",prior.name) and prior.is_file() and not prior.is_symlink() and prior.stat().st_mtime<cutoff:
                            prior.unlink()
                    except OSError:
                        pass
                destination=directory/f"picker-{uuid.uuid4().hex}{suffix}"
                destination.write_bytes(content); os.chmod(destination,0o600)
                self._json(201,{"path":str(destination),"name":Path(filename).name,"size":length})
            except (ValueError,OSError) as exc: self._json(400,{"error":str(exc)})
            return
        if path=="/api/history/clear":
            with JOBS_LOCK:
                removable = [job_id for job_id, job in JOBS.items()
                             if job.get("action") in ("local-build", "github-build")
                             and job.get("status") not in ("queued", "running")]
                for job_id in removable:
                    JOBS.pop(job_id, None)
            if not _persist_job_index(self.server.state_root):
                self._json(500, {"error": "Could not persist the cleared build history. No build outputs or logs were deleted."}); return
            self._json(200, {"cleared": len(removable),
                             "message": "Build records and their matching DevConsole logs were cleared. APK/AAB outputs in worktrees and Downloads were left untouched; other operation logs were preserved."})
            return
        if path=="/api/update":
            try: payload=self._body_json(4096)
            except (ValueError,UnicodeDecodeError,json.JSONDecodeError) as exc: self._json(400,{"error":str(exc)}); return
            commit_sha=payload.get("commit_sha","")
            requested_branch=payload.get("branch")
            installed_state=read_install_state(self.server.config_root/"install-state")
            selected_branch=requested_branch if requested_branch is not None else installed_state["UPDATE_BRANCH"]
            if not self._valid_branch(selected_branch):
                self._json(400,{"error":"Choose a valid DevConsole source branch."}); return
            if not isinstance(commit_sha,str) or not re.fullmatch(r"[0-9a-f]{40}",commit_sha):
                self._json(400,{"error":"Check the selected source branch again before applying."}); return
            try:
                label=("Switch DevConsole to " if selected_branch!=installed_state["UPDATE_BRANCH"] else "Update DevConsole from ")+selected_branch
                job_id = self._start_job(
                    "self-update", label, self._update_worker, (selected_branch, commit_sha),
                    lock_scope="global", queue_if_busy=payload.get("queue_when_busy") is True,
                )
            except OperationBusyError as exc:
                self._json(409, {"error": str(exc), "code": "operation_busy", "can_queue": exc.can_queue, "blocker": exc.blocker})
                return
            self._json(202,{"job_id":job_id}); return
        if path in ("/api/branches/fetch", "/api/branches/sync"):
            try:
                payload = self._body_json(4096)
                state, _, _ = self._profile_or_error(profile_slug)
                context = {"profile_slug": state["slug"], "profile_name": state["name"]}
                if path.endswith("/sync"):
                    branch = payload.get("branch")
                    if not self._valid_branch(branch): raise ValueError("Select a valid branch.")
                    job_id = self._start_job(
                        "branch-sync", "Prepare isolated source worktree", self._guard_worker,
                        (self._run_sync_branch, branch, state["slug"]), context=context,
                        lock_scope="project", queue_if_busy=payload.get("queue_when_busy") is True,
                    )
                else:
                    job_id = self._start_job(
                        "branch-fetch", "Fetch remote branches", self._guard_worker,
                        (self._run_fetch_branches, state["slug"]), context=context,
                        lock_scope="project", queue_if_busy=payload.get("queue_when_busy") is True,
                    )
                self._json(202, {"job_id": job_id})
            except OperationBusyError as exc:
                self._json(409, {"error": str(exc), "code": "operation_busy", "can_queue": exc.can_queue, "blocker": exc.blocker})
            except (ValueError,UnicodeDecodeError,json.JSONDecodeError) as exc: self._json(400,{"error":str(exc)})
            return
        if path=="/api/build":
            try:
                payload=self._body_json(32 * 1024); task=payload.get("task","build"); mode=payload.get("mode","online")
                branch=payload.get("branch",""); workflow=payload.get("workflow",""); inputs=payload.get("inputs",[])
                if task not in ("build","validate","release"): raise ValueError("Choose a valid build task.")
                if mode not in ("offline","online","github"): raise ValueError("Choose Local Offline, Local Online or GitHub Actions.")
                if not isinstance(inputs,list) or len(inputs)>3 or any(not isinstance(v,str) or len(v)>4096 or "\n" in v or "\r" in v for v in inputs):
                    raise ValueError("Invalid build input.")
                state,values,_=self._profile_or_error(profile_slug)
                if not isinstance(branch,str) or not self._valid_branch(branch) or branch!=state["branch"]:
                    raise ValueError("Prepare the selected branch before starting a build.")
                remote=values.get("REMOTE_NAME","origin")
                if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}",remote):
                    raise ValueError("The configured Git remote name is invalid.")
                remote_ref=f"refs/remotes/{remote}/{branch}"
                local_ref=f"refs/heads/{branch}"
                current_branch_head=(
                    _git_output(state["project_dir"],"rev-parse","--verify",remote_ref)
                    or _git_output(state["project_dir"],"rev-parse","--verify",local_ref)
                )
                if not current_branch_head or state.get("build_head")!=current_branch_head:
                    raise ValueError("The selected branch has advanced since its build worktree was prepared. Refresh branches and prepare the branch again before building.")
                remember_signing_credentials = payload.get("remember_signing_credentials") is True
                if remember_signing_credentials and not (
                    task == "release" and mode != "github" and state.get("signing_mode") == "local"
                ):
                    raise ValueError("Remembered passwords are available only for local Release signing.")
                expected_signer = str(values.get("RELEASE_EXPECTED_SIGNER_SHA256", "")).replace(":", "").strip().lower()
                if expected_signer and not re.fullmatch(r"[0-9a-f]{64}", expected_signer):
                    raise ValueError("RELEASE_EXPECTED_SIGNER_SHA256 must be a SHA-256 certificate fingerprint with exactly 64 hexadecimal characters (colons are optional).")
                trust = project_trust_status(
                    self.server.config_root, state["slug"], values.get("GITHUB_REPO") or state["project_dir"],
                    values.get("TARGET_BRANCH", "main"), state.get("build_head", ""), state["build_dir"],
                )
                if not trust.get("trusted"):
                    raise ValueError("Project execution is not trusted for this branch, commit and working tree. Review and accept the project trust warning before running Gradle.")
                if task == "release" and mode != "github" and state.get("signing_mode") == "local" and payload.get("signing_consent") is not True:
                    raise ValueError("Explicit local Release signing consent is required. Gradle build logic can access the configured keystore and passwords.")
                artifact_defaults = {"APK_RELATIVE_PATH": "app/build/outputs/apk/debug/app-debug.apk",
                    "RELEASE_APK_RELATIVE_PATH": "app/build/outputs/apk/release/app-release.apk",
                    "RELEASE_AAB_RELATIVE_PATH": "app/build/outputs/bundle/release/app-release.aab"}
                for key, default in artifact_defaults.items():
                    if not _safe_artifact_relative_path(values.get(key, default)):
                        raise ValueError(f"{key} must be a relative path inside the build worktree.")
                if mode=="github":
                    if not branch or branch!=state["branch"]: raise ValueError("The selected branch must be synchronized before a GitHub Actions build.")
                    if not workflow: raise ValueError("Select a GitHub Actions workflow.")
                    if task=="release":
                        release_ref=(values.get("GITHUB_RELEASE_REF","main").strip() or "main")
                        allow_override=payload.get("allow_non_release_ref") is True
                        if branch!=release_ref and not allow_override:
                            raise ValueError(
                                f"This project's GitHub Release ref is configured as {release_ref}. "
                                "Select that branch, allow a non-release branch in Studio, or change GITHUB_RELEASE_REF in the project profile."
                            )
                    history_context = {
                        "profile_slug": state["slug"], "profile_name": state["name"],
                        "branch": branch, "commit": state["build_commit"], "mode": mode, "task": task,
                        "github_repo": values.get("GITHUB_REPO", ""),
                        "expected_package": values.get("ANDROID_PACKAGE", ""),
                        "expected_signer_sha256": expected_signer,
                        "bundletool_path": values.get("BUNDLETOOL_PATH", ""),
                        "bundletool_sha256": values.get("BUNDLETOOL_SHA256", "").replace(":", "").lower(),
                        "expected_version_name": values.get("ANDROID_VERSION_NAME", ""),
                        "expected_version_code": values.get("ANDROID_VERSION_CODE", ""),
                        "artifact_candidates": [
                            {"label": "Debug APK", "relative_path": values.get("APK_RELATIVE_PATH", "app/build/outputs/apk/debug/app-debug.apk")},
                            {"label": "Release APK", "relative_path": values.get("RELEASE_APK_RELATIVE_PATH", "app/build/outputs/apk/release/app-release.apk")},
                            {"label": "Release AAB", "relative_path": values.get("RELEASE_AAB_RELATIVE_PATH", "app/build/outputs/bundle/release/app-release.aab")},
                        ],
                    }
                    job_id=self._start_job(
                        "github-build", "GitHub Actions: " + task, self._guard_worker,
                        (self._run_gh_workflow, values.get("GITHUB_REPO", ""), workflow, branch),
                        context=history_context, lock_scope="project",
                        queue_if_busy=payload.get("queue_when_busy") is True)
                else:
                    if task == "release" and state["signing_mode"] == "local":
                        if len(inputs) == 0:
                            saved_credentials = _read_signing_credentials(self.server.state_root, state["slug"], values)
                            if not saved_credentials:
                                raise ValueError("No usable remembered signing passwords were found for this keystore. Enter both passwords again.")
                            inputs = [saved_credentials["store_password"], saved_credentials["key_password"]]
                        elif len(inputs) == 2:
                            if remember_signing_credentials:
                                _write_signing_credentials(
                                    self.server.state_root, state["slug"], values, inputs[0], inputs[1]
                                )
                            else:
                                _delete_signing_credentials(self.server.state_root, state["slug"])
                        else:
                            raise ValueError("Enter both Release signing passwords or choose the saved passwords.")
                    elif task != "release":
                        inputs = []
                    input_blob="".join(value+"\n" for value in inputs)
                    history_context = {
                        "profile_slug": state["slug"], "profile_name": state["name"],
                        "branch": branch, "commit": state["build_commit"], "mode": mode, "task": task,
                        "build_dir": state["build_dir"],
                        "github_repo": values.get("GITHUB_REPO", ""),
                        "expected_package": values.get("ANDROID_PACKAGE", ""),
                        "expected_signer_sha256": expected_signer,
                        "bundletool_path": values.get("BUNDLETOOL_PATH", ""),
                        "bundletool_sha256": values.get("BUNDLETOOL_SHA256", "").replace(":", "").lower(),
                        "expected_version_name": values.get("ANDROID_VERSION_NAME", ""),
                        "expected_version_code": values.get("ANDROID_VERSION_CODE", ""),
                        "artifact_candidates": [
                            {"label": "Debug APK", "relative_path": values.get("APK_RELATIVE_PATH", "app/build/outputs/apk/debug/app-debug.apk")},
                            {"label": "Release APK", "relative_path": values.get("RELEASE_APK_RELATIVE_PATH", "app/build/outputs/apk/release/app-release.apk")},
                            {"label": "Release AAB", "relative_path": values.get("RELEASE_AAB_RELATIVE_PATH", "app/build/outputs/bundle/release/app-release.aab")},
                        ],
                    }
                    run_validation = payload.get("run_validation") is True and task in ("build", "release")
                    if run_validation and not str(values.get("GRADLE_VALIDATE_TASKS", "")).strip():
                        raise ValueError("No project validation tasks are configured. Set GRADLE_VALIDATE_TASKS in this project's profile before enabling extra checks.")
                    job_id=self._start_job(
                        "local-build", "Local " + mode.title() + ": " + task, self._guard_worker,
                        (self._cli_worker, task, input_blob, True, mode, run_validation), context=history_context,
                        lock_scope="project", queue_if_busy=payload.get("queue_when_busy") is True,
                        allow_duplicate=payload.get("allow_duplicate") is True)
                self._json(202,{"job_id":job_id})
            except OperationBusyError as exc:
                self._json(409, {"error": str(exc), "code": "operation_busy", "can_queue": exc.can_queue, "blocker": exc.blocker})
            except (ValueError,OSError,UnicodeDecodeError,json.JSONDecodeError) as exc: self._json(400,{"error":str(exc)})
            return
        match=re.fullmatch(r"/api/jobs/([a-f0-9-]{36})/cancel",path)
        if match:
            job_id=match.group(1)
            with JOBS_LOCK:
                job=JOBS.get(job_id)
                if not job: self._json(404,{"error":"Job not found"}); return
                if job["status"] not in ("queued","running"): self._json(409,{"error":"This job has already finished."}); return
                job["cancel_requested"]=True
                process=job.get("process")
                runner_pid=job.get("runner_pid")
                remote_run_id=job.get("remote_run_id")
                action=job.get("action")
                github_repo=_safe_job_context(job.get("context", {})).get("github_repo", "")
            _persist_job_index(self.server.state_root)
            target_pid = process.pid if process is not None else (
                runner_pid if isinstance(runner_pid, int) and _runner_process_matches(runner_pid) else None
            )
            if target_pid is not None:
                def target_alive():
                    if process is not None:
                        return process.poll() is None
                    return _runner_process_matches(target_pid)
                try:
                    os.killpg(target_pid, signal.SIGINT)
                except (ProcessLookupError, PermissionError, OSError):
                    pass
                if action not in ("backup-local", "backup-github", "restore-local", "restore-github"):
                    def escalate_cancel(pid, job_ref):
                        # A detached runner survives HTTP-server restarts. Signal its
                        # process group directly and only escalate while cancellation
                        # is still requested for this exact job.
                        for _ in range(32):
                            if not target_alive(): return
                            with JOBS_LOCK:
                                still_cancelling = JOBS.get(job_ref, {}).get("cancel_requested", False)
                            if not still_cancelling: return
                            time.sleep(0.25)
                        if not target_alive(): return
                        try: os.killpg(pid, signal.SIGTERM)
                        except (ProcessLookupError, PermissionError, OSError): return
                        for _ in range(12):
                            if not target_alive(): return
                            time.sleep(0.25)
                        try: os.killpg(pid, signal.SIGKILL)
                        except (ProcessLookupError, PermissionError, OSError): pass
                    threading.Thread(target=escalate_cancel,args=(target_pid,job_id),daemon=True).start()
            if remote_run_id and action=="github-build" and github_repo:
                threading.Thread(target=lambda:_run_capture(["gh","run","cancel",str(remote_run_id),"--repo",github_repo],timeout=20),daemon=True).start()
            self._json(202,{"cancel_requested":True}); return
        if path!="/api/action": self._json(404,{"error":"Not found"}); return
        try: payload=self._body_json()
        except (ValueError,UnicodeDecodeError,json.JSONDecodeError) as exc: self._json(400,{"error":str(exc)}); return
        action=payload.get("action"); inputs=payload.get("inputs",[])
        if action not in ALLOWED_ACTIONS: self._json(400,{"error":"Unsupported action"}); return
        if not isinstance(inputs,list) or len(inputs)>16 or any(not isinstance(v,str) or len(v)>16_384 or "\n" in v or "\r" in v for v in inputs):
            self._json(400,{"error":"Invalid action input"}); return
        if action in ("fileshare","copydebug","copyrelease") and inputs:
            self._json(400,{"error":"This Termux file operation does not accept input values."}); return
        if action=="localkey" and (len(inputs)!=3 or not inputs[0].strip() or not inputs[1].strip() or not inputs[2]):
            self._json(400,{"error":"Choose a keystore file, enter the alias and password."}); return
        if action=="createkey" and (
            len(inputs) not in (12, 13)
            or not inputs[0].strip() or len(inputs[0])>1024
            or not (inputs[0].startswith("~/") or inputs[0].startswith("/") or re.fullmatch(r"[A-Za-z0-9_.-][A-Za-z0-9_./-]*", inputs[0]))
            or not re.search(r"\.(jks|keystore)$", inputs[0], re.I)
            or not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", inputs[1])
            or not re.fullmatch(r"[0-9]{1,6}", inputs[2]) or int(inputs[2])<365 or int(inputs[2])>36500
            or not inputs[3].strip() or not inputs[4].strip()
            or any(len(value)>128 or re.search(r'[,+=<>#;"\\]', value) for value in inputs[3:9])
            or (inputs[9] and not re.fullmatch(r"[A-Za-z]{2}", inputs[9]))
            or len(inputs[10])<6 or len(inputs[11])<6
            or (len(inputs)==13 and inputs[12] != "replace")
        ):
            self._json(400,{"error":"Enter a valid keystore path, alias, certificate identity, validity of 1–100 years and passwords of at least 6 characters. Use a two-letter country code. Replacement must be explicitly confirmed."}); return
        if action in ("exportkey","selftest") and inputs:
            self._json(400,{"error":"This action does not accept input values."}); return
        if action in ("createkey", "exportkey") and payload.get("confirmed") is not True:
            self._json(400,{"error":"Explicit confirmation is required for this signing-key operation."}); return
        if action=="ghsecrets" and (len(inputs)!=3 or any(not v for v in inputs)):
            self._json(400,{"error":"Enter all three signing secret values."}); return
        if action=="signmode" and (len(inputs)!=1 or inputs[0] not in ("local","github","unsigned")):
            self._json(400,{"error":"Select a valid signing mode."}); return
        if action in ("build", "validate", "release"):
            try:
                state, values, _ = self._profile_or_error(profile_slug)
                trust = project_trust_status(
                    self.server.config_root, state["slug"], values.get("GITHUB_REPO") or state["project_dir"],
                    values.get("TARGET_BRANCH", "main"), state.get("build_head", ""), state["build_dir"],
                )
                if not trust.get("trusted"):
                    self._json(428, {"error": "Project execution is not trusted for this branch, commit and working tree. Review and accept the project trust warning before running Gradle."}); return
            except (ValueError, OSError) as exc:
                self._json(400, {"error": str(exc)}); return
        if action=="profile" and (len(inputs)!=1 or not PROFILE_SLUG_RE.fullmatch(inputs[0])):
            self._json(400,{"error":"Select a valid project profile."}); return
        backup_repo_pattern = re.compile(r"^[A-Za-z0-9-]{1,39}/[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$")
        backup_tag_pattern = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,100}$")
        backup_actions = {"backup-local", "backup-github", "restore-local", "restore-github"}
        if action == "backup-local":
            valid_length = len(inputs) in (1, 2, 3, 4)
            valid_path = len(inputs) < 2 or len(inputs[1]) <= 2048
            valid_preferences = True
            if len(inputs) == 3:
                try:
                    preferences = json.loads(inputs[2])
                    valid_preferences = len(inputs[2].encode("utf-8")) <= 16_384 and isinstance(preferences, dict) and preferences.get("version") == 1
                except (json.JSONDecodeError, UnicodeError):
                    valid_preferences = False
            if not valid_length or len(inputs[0]) < 12 or not valid_path or not valid_preferences:
                self._json(400, {"error":"Use a passphrase of at least 12 characters, an optional shared-storage folder and valid portable Studio preferences."}); return
        if action == "backup-github":
            valid_length = len(inputs) in (2, 3, 4, 5)
            valid_path = len(inputs) < 3 or len(inputs[2]) <= 2048
            valid_preferences = True
            if len(inputs) == 4:
                try:
                    preferences = json.loads(inputs[3])
                    valid_preferences = len(inputs[3].encode("utf-8")) <= 16_384 and isinstance(preferences, dict) and preferences.get("version") == 1
                except (json.JSONDecodeError, UnicodeError):
                    valid_preferences = False
            if not valid_length or len(inputs[1]) < 12 or (inputs[0] and not backup_repo_pattern.fullmatch(inputs[0])) or not valid_path or not valid_preferences:
                self._json(400, {"error":"Enter a valid private repository, passphrase of at least 12 characters, optional folder and portable Studio preferences."}); return
        if action == "restore-local" and (
            len(inputs) != 2 or not inputs[0].strip() or len(inputs[1]) < 12
        ):
            self._json(400, {"error":"Select a specific local snapshot from Saved backups (or enter its exact archive path) and enter its encryption passphrase."}); return
        if action == "restore-github" and (
            len(inputs) != 3 or len(inputs[2]) < 12
            or (inputs[0] and not backup_repo_pattern.fullmatch(inputs[0]))
            or (inputs[1] and not backup_tag_pattern.fullmatch(inputs[1]))
        ):
            self._json(400, {"error":"Enter an optional GitHub owner/repository, optional release tag and encryption passphrase of at least 12 characters."}); return
        if action == "doctor-toolchain" and inputs:
            self._json(400, {"error":"Toolchain verification does not accept input values."}); return
        network_mode=payload.get("network_mode","online")
        if network_mode not in ("offline","online"): self._json(400,{"error":"Invalid local Gradle network mode."}); return
        input_blob="".join(v+"\n" for v in inputs)
        context = None
        if action not in ("fileshare", "profile", "backup-local", "backup-github", "restore-local", "restore-github", "doctor-toolchain", "selftest"):
            try:
                state, _, _ = self._profile_or_error(profile_slug)
            except ValueError as exc:
                self._json(400, {"error": str(exc)}); return
            context = {"profile_slug": state["slug"], "profile_name": state["name"]}
            if action in ("localkey", "createkey"):
                _delete_signing_credentials(self.server.state_root, state["slug"])
        if action in ("backup-local", "backup-github", "restore-local", "restore-github", "profile", "selftest"):
            lock_scope, lock_key = "global", ""
        elif action in ("fileshare", "doctor-toolchain"):
            lock_scope, lock_key = "independent", INDEPENDENT_JOB_KEYS[action]
        else:
            lock_scope, lock_key = "project", ""
        try:
            job_id = self._start_job(
                action, action.title(), self._guard_worker,
                (self._cli_worker, action, input_blob, bool(payload.get("confirmed", False)), network_mode),
                context=context, lock_scope=lock_scope, lock_key=lock_key,
                queue_if_busy=payload.get("queue_when_busy") is True,
            )
        except OperationBusyError as exc:
            self._json(409, {"error": str(exc), "code": "operation_busy", "can_queue": exc.can_queue, "blocker": exc.blocker})
            return
        self._json(202, {"job_id": job_id})

    def _cleanup_uploaded_keystore(self, input_blob: str, profile_slug: str = "") -> None:
        """Delete a transient native-picker upload, never a permanent signing copy."""
        try:
            source = input_blob.splitlines()[0] if input_blob else ""
            slug = _profile_state(self.server.config_root, profile_slug or None).get("slug", "")
            if not source or not slug:
                return
            directory = (self.server.config_root / "keystores" / slug).resolve()
            candidate = Path(os.path.abspath(source))
            if candidate.parent.resolve() != directory or candidate.is_symlink():
                return
            if not re.fullmatch(r"picker-[0-9a-f]{32}\.(jks|keystore|p12|pfx)", candidate.name):
                return
            if candidate.is_file():
                candidate.unlink()
        except (OSError, ValueError, IndexError):
            pass

    def _cli_worker(self,job_id:str,action:str,input_blob:str,confirmed:bool,network_mode:str="online",run_validation:bool=False):
        with JOBS_LOCK:
            profile_slug = _safe_job_context(JOBS[job_id].get("context", {})).get("profile_slug", "")
        env=os.environ.copy(); env["ANDROID_DEVCONSOLE_NONINTERACTIVE"]="1"
        env["ANDROID_DEVCONSOLE_CONFIRM"]="1" if confirmed else "0"
        env["ANDROID_DEVCONSOLE_GRADLE_MODE"]=network_mode
        if action in ("backup-local", "backup-github", "restore-local", "restore-github"):
            env["ANDROID_DEVCONSOLE_PROGRESS_PROTOCOL"] = "1"
            if action in ("backup-local", "backup-github"):
                lines = input_blob.splitlines()
                if lines and lines[-1] == "lightweight":
                    env["ANDROID_DEVCONSOLE_BACKUP_LIGHTWEIGHT"] = "1"
                    input_blob = "".join(line + "\n" for line in lines[:-1])
        if action in ("build", "validate", "release"):
            # Some Termux SDK tools are static ET_EXEC binaries. The default
            # termux-exec system-linker interception rejects them with
            # "has unexpected e_type: 2"; let the Android kernel launch them.
            env["TERMUX_EXEC__SYSTEM_LINKER_EXEC__MODE"] = "disable"
        if profile_slug: env["ANDROID_DEVCONSOLE_PROFILE_SLUG"] = profile_slug
        try:
            if run_validation and action in ("build", "release"):
                self._append_job_message(job_id, "Running extra checks before building…")
                with JOBS_LOCK:
                    if JOBS[job_id]["status"] != "cancelled":
                        JOBS[job_id]["current_task"] = "Running checks"
                # Never pass Release signing passwords into pre-build validation.
                validate_code = self._run_stream(
                    job_id, [self.server.cli_path, "--web-action", "validate"],
                    cwd=str(Path.home()), env=env.copy(), input_text="",
                )
                with JOBS_LOCK:
                    cancelled = JOBS[job_id]["status"] == "cancelled"
                if validate_code != 0 or cancelled:
                    with JOBS_LOCK:
                        if JOBS[job_id]["status"] != "cancelled":
                            JOBS[job_id]["current_task"] = "Finished with exit code " + str(validate_code)
                    return validate_code
                self._append_job_message(job_id, "Extra checks passed. Starting " + ("Release" if action == "release" else "Debug") + " build…")
                with JOBS_LOCK:
                    if JOBS[job_id]["status"] != "cancelled":
                        JOBS[job_id]["current_task"] = "Starting " + ("Release" if action == "release" else "Debug") + " build"
            code=self._run_stream(job_id,[self.server.cli_path,"--web-action",action],cwd=str(Path.home()),env=env,input_text=input_blob)
            if code==0 and action in ("build","release"):
                copy_action="copyrelease" if action=="release" else "copydebug"
                with JOBS_LOCK:
                    cancelled=JOBS[job_id]["status"]=="cancelled"
                if not cancelled:
                    self._append_job_message(job_id,"Build succeeded. Copying the versioned APK to Android Downloads when shared-storage access is available…")
                    copy_env=os.environ.copy(); copy_env["ANDROID_DEVCONSOLE_NONINTERACTIVE"]="1"
                    if profile_slug: copy_env["ANDROID_DEVCONSOLE_PROFILE_SLUG"] = profile_slug
                    copy_code=self._run_stream(job_id,[self.server.cli_path,"--web-action",copy_action],
                                                cwd=str(Path.home()),env=copy_env)
                    if copy_code!=0:
                        self._append_job_message(job_id,"Automatic APK copy was skipped. Run termux-setup-storage in the Termux app, grant shared-storage access, then use Copy to Downloads on the Result screen.")
            with JOBS_LOCK:
                if JOBS[job_id]["status"]!="cancelled": JOBS[job_id]["current_task"]="Finished with exit code "+str(code)
            return code
        except Exception as exc: raise RuntimeError(f"Dashboard action could not start: {type(exc).__name__}: {exc}") from exc
        finally:
            if action=="localkey": self._cleanup_uploaded_keystore(input_blob, profile_slug)
            input_blob=""

    def _github_import_worker(self,job_id:str,repository:str):
        with JOBS_LOCK:
            JOBS[job_id]["status"] = "running"
            JOBS[job_id]["current_task"] = "Authenticating with GitHub"
        _persist_job_index(self.server.state_root)
        def emit(message:str): self._append_job_message(job_id,message)
        def profile_is_busy(slug: str) -> bool:
            with JOBS_LOCK:
                return any(
                    job.get("status") in ("queued", "running")
                    and _job_lock_scope(job) == "project"
                    and _safe_job_context(job.get("context", {})).get("profile_slug") == slug
                    for job in JOBS.values()
                )
        try:
            result = import_repository(
                self.server.config_root, repository, emit=emit,
                profile_lock=PROJECT_REGISTRY_LOCK, profile_is_busy=profile_is_busy,
            )
            reset_project_trust(self.server.config_root, result["slug"])
            emit("Project re-imported. Any previous execution trust was revoked; review the repository again before building.")
            return 0
        except Exception as exc:
            emit("Import failed: "+str(exc))
            raise

    def _update_worker(self,job_id:str,selected_branch:str,commit_sha:str):
        with JOBS_LOCK: JOBS[job_id]["status"]="running"
        _persist_job_index(self.server.state_root)
        try:
            with open(JOBS[job_id]["log_file"],"a",encoding="utf-8") as log:
                os.chmod(JOBS[job_id]["log_file"],0o600)
                def write_line(message:str): _append_job(JOBS[job_id],log,message.rstrip("\n"))
                state=read_install_state(self.server.config_root/"install-state")
                write_line(f"Installed source branch: {state['UPDATE_BRANCH']}")
                write_line(f"Selected source branch: {selected_branch}")
                result=apply_update(Path(self.server.cli_path),Path(__file__).resolve(),HTML_PATH,
                    Path(__file__).with_name("update_support.py"),self.server.config_root/"install-state",
                    selected_branch,commit_sha,write_line)
            with JOBS_LOCK: JOBS[job_id]["updated_sha"]=result["commit_sha"]
            self._finish_job(job_id,0)
            threading.Timer(2.0,self._restart_server).start()
        except Exception as exc: self._finish_job(job_id,1,f"DevConsole update failed: {type(exc).__name__}: {exc}")

    @staticmethod
    def _restart_server():
        logging.warning("Restarting DevConsole server after a self-update.")
        os.execv(sys.executable,[sys.executable,*sys.argv])

