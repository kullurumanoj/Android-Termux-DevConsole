    def do_GET(self):
        path=urlparse(self.path).path
        if path=="/api/health":
            with JOBS_LOCK:
                active_jobs = sum(1 for job in JOBS.values()
                                  if job.get("status") == "running" and _job_lock_scope(job) == "project")
            self._json(200, {
                "ok": True, "app": "DevConsole Studio", "api_version": 3,
                "capabilities": ["project_profile_removal", "configurable_project_concurrency",
                                 "encrypted_termux_backup_restore",
                                  "local_backup_management", "project_aware_jdk",
                                 "jdk_manager_self_repair", "termux_jdk_auto_install",
                                 "shared_storage_backup_locations", "portable_studio_preferences",
                                 "measurable_backup_restore_progress", "remembered_local_signing_credentials",
                                 "operation_scoped_locking", "branch_revision_preflight",
                                 "queued_job_admission", "client_diagnostics", "diagnostics_bundle", "server_supervision_diagnostics",
                                 "detached_job_runner", "detached_gradle_process_tracking",
                                 "safe_server_auto_recovery", "android_memory_pressure_diagnostics",
                                 "prebuild_validation"] + (["on_demand_thread_dump"] if THREAD_DUMP_SIGNAL_READY else []),
                "active_project_jobs": active_jobs,
            }); return
        if path=="/":
            # The dashboard is loopback-only; allow normal browser entry points to load it.
            # API mutations retain their own token and same-origin Fetch Metadata checks.
            try: html=HTML_PATH.read_text(encoding="utf-8").replace("__DEVCONSOLE_TOKEN__",TOKEN)
            except OSError: self._json(500,{"error":"Dashboard assets are missing. Run install.sh again."}); return
            html,csp_value=self._html_with_nonce(html)
            self._send(200,html.encode("utf-8"),"text/html; charset=utf-8",{"Content-Security-Policy":csp_value,"Cache-Control":"no-store"}); return
        if path=="/studio.css":
            try: payload=CSS_PATH.read_bytes()
            except OSError: self._json(404,{"error":"Studio stylesheet is missing. Run install.sh again."}); return
            self._send(200,payload,"text/css; charset=utf-8",{"Cache-Control":"no-cache"}); return
        if path=="/studio.js":
            try: payload=SCRIPT_PATH.read_bytes()
            except OSError: self._json(404,{"error":"Studio dashboard runtime is missing. Run install.sh again."}); return
            self._send(200,payload,"application/javascript; charset=utf-8",{"Cache-Control":"no-cache"}); return
        if path=="/manifest.webmanifest":
            try: payload=MANIFEST_PATH.read_bytes()
            except OSError: self._json(404,{"error":"App manifest is missing. Run install.sh again."}); return
            self._send(200,payload,"application/manifest+json; charset=utf-8",{"Cache-Control":"no-cache"}); return
        if path=="/app-icon.svg":
            try: payload=APP_ICON_PATH.read_bytes()
            except OSError: self._json(404,{"error":"App icon is missing. Run install.sh again."}); return
            self._send(200,payload,"image/svg+xml; charset=utf-8",{"Cache-Control":"public, max-age=86400"}); return
        if path=="/offline.html":
            try: html=OFFLINE_HTML_PATH.read_text(encoding="utf-8")
            except OSError: self._json(404,{"error":"Offline help page is missing. Run install.sh again."}); return
            html,csp_value=self._html_with_nonce(html)
            self._send(200,html.encode("utf-8"),"text/html; charset=utf-8",{"Cache-Control":"no-cache","Content-Security-Policy":csp_value}); return
        if path=="/sw.js":
            try: payload=SERVICE_WORKER_PATH.read_bytes()
            except OSError: self._json(404,{"error":"Offline service worker is missing. Run install.sh again."}); return
            self._send(200,payload,"application/javascript; charset=utf-8",
                       {"Cache-Control":"no-cache","Service-Worker-Allowed":"/"}); return
        if path.startswith("/api/") and not self._authorized():
            self._json(403,{"error":"Local dashboard authorization failed. Reopen it from Termux."}); return
        if path == "/api/studio-preferences":
            preference_path = self.server.config_root / "studio-preferences.json"
            try:
                if preference_path.is_symlink() or not preference_path.is_file():
                    self._json(200, {"preferences": None}); return
                raw_preferences = json.loads(preference_path.read_text(encoding="utf-8"))
                if not isinstance(raw_preferences, dict) or raw_preferences.get("version") != 1:
                    self._json(200, {"preferences": None}); return
                theme = raw_preferences.get("theme", "system")
                selected = raw_preferences.get("selected_project", "")
                backup_location = raw_preferences.get("backup_location", "")
                if (
                    theme not in ("light", "dark", "system")
                    or (selected and not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,47}", str(selected)))
                    or not isinstance(backup_location, str)
                    or len(backup_location) > 2048
                    or any(ord(char) < 32 for char in backup_location)
                ):
                    self._json(200, {"preferences": None}); return
                branches = raw_preferences.get("branches", {})
                builds = raw_preferences.get("build_tasks", {})
                if not isinstance(branches, dict) or not isinstance(builds, dict):
                    self._json(200, {"preferences": None}); return
                safe_branches = {
                    slug: branch for slug, branch in list(branches.items())[:40]
                    if isinstance(slug, str) and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,47}", slug)
                    and isinstance(branch, str) and len(branch) <= 255
                }
                safe_builds = {
                    slug: task for slug, task in list(builds.items())[:40]
                    if isinstance(slug, str) and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,47}", slug)
                    and task in ("build", "release")
                }
                navigation = raw_preferences.get("navigation", {})
                step = navigation.get("step", 1) if isinstance(navigation, dict) else 1
                if not isinstance(step, int) or isinstance(step, bool) or step not in (1, 2, 3, 4, 5):
                    step = 1
                utility_view = navigation.get("utilityView", "") if isinstance(navigation, dict) else ""
                if isinstance(navigation, dict) and navigation.get("view") == "tools" and utility_view in (
                    "utilityHome", "guideView", "deviceChecksView", "historyView", "advancedView", "backupView"
                ):
                    safe_navigation = {"view": "tools", "utilityView": utility_view, "step": step}
                else:
                    safe_navigation = {"view": "workflow", "step": step}
                self._json(200, {"preferences": {
                    "version": 1, "theme": theme, "selected_project": selected,
                    "backup_location": backup_location,
                    "branches": safe_branches, "build_tasks": safe_builds,
                    "navigation": safe_navigation,
                }})
            except (OSError, UnicodeError, json.JSONDecodeError):
                self._json(200, {"preferences": None})
            return
        if path == "/api/trust":
            try:
                profile_slug = self._requested_profile_slug()
                state, values, _ = self._profile_or_error(profile_slug)
                trust = project_trust_status(
                    self.server.config_root, state["slug"], values.get("GITHUB_REPO") or state["project_dir"],
                    values.get("TARGET_BRANCH", "main"), state.get("build_head", ""), state["build_dir"],
                )
                self._json(200, trust)
            except (ValueError, OSError) as exc:
                self._json(400, {"error": str(exc)})
            return
        if path == "/api/diagnostics":
            if parse_qs(urlparse(self.path).query).get("preview") == ["1"]:
                self._send_diagnostics_preview()
            else:
                self._send_diagnostics_bundle()
            return
        try:
            profile_slug = self._requested_profile_slug()
        except ValueError as exc:
            self._json(400, {"error": str(exc)}); return
        if path=="/api/backups":
            try:
                query = parse_qs(urlparse(self.path).query, keep_blank_values=True)
                requested = query.get("path", [""])
                if len(requested) != 1:
                    raise ValueError("Choose exactly one backup folder.")
                self._json(200, _list_backup_snapshots(requested[0]))
            except FileNotFoundError as exc:
                self._json(404, {"error": str(exc)})
            except PermissionError as exc:
                self._json(403, {"error": str(exc)})
            except (ValueError, OSError, RuntimeError) as exc:
                self._json(400, {"error": str(exc)})
            return
        if path=="/api/backup/locations":
            try:
                query = parse_qs(urlparse(self.path).query, keep_blank_values=True)
                requested = query.get("path", [""])
                if len(requested) != 1:
                    raise ValueError("Choose exactly one shared-storage folder.")
                self._json(200, _backup_shared_directory(requested[0]))
            except FileNotFoundError as exc:
                self._json(404, {"error": str(exc)})
            except PermissionError as exc:
                self._json(403, {"error": str(exc)})
            except (ValueError, OSError) as exc:
                self._json(400, {"error": str(exc)})
            return
        if path=="/api/settings":
            self._json(200, _concurrency_settings_payload(self.server.state_root)); return
        if path=="/api/state":
            state = _profile_state(self.server.config_root, profile_slug)
            if profile_slug and not state["slug"]:
                self._json(404, {"error": "The selected project profile no longer exists."}); return
            state["remembered_signing_credentials"] = bool(state.get("slug")) and _has_signing_credentials(self.server.state_root, state["slug"])
            self._json(200,{"profile":state,"port":self.server.server_port}); return
        if path=="/api/jdk":
            try:
                state, values, _ = self._profile_or_error(profile_slug)
                self._json(200, _inspect_project_jdk(values, state, self.server.config_root))
            except FileNotFoundError as exc: self._json(503, {"error":str(exc)})
            except (ValueError, RuntimeError, OSError) as exc: self._json(400, {"error":str(exc)})
            return
        if path=="/api/github/repositories":
            try: self._json(200,{"repositories":list_repositories()})
            except GitHubImportError as exc: self._json(400,{"error":str(exc)})
            return
        if path=="/api/device-readiness":
            self._json(200,_device_readiness()); return
        if path=="/api/update-branches":
            try: self._json(200,{"ok":True,**list_source_branches(self.server.config_root/"install-state")})
            except UpdateError as exc: self._json(200,{"ok":False,"error":str(exc)})
            return
        if path=="/api/update-check":
            try:
                query=parse_qs(urlparse(self.path).query,keep_blank_values=True)
                requested=query.get("branch",[])
                if len(requested)>1: raise UpdateError("Choose exactly one DevConsole source branch.")
                selected_branch=requested[0] if requested else None
                self._json(200,{"ok":True,**check_for_updates(self.server.config_root/"install-state",selected_branch)})
            except UpdateError as exc: self._json(200,{"ok":False,"error":str(exc)})
            return
        if path=="/api/branches":
            try:
                state,values,_=self._profile_or_error(profile_slug); project=state["project_dir"]; remote=values.get("REMOTE_NAME","origin"); prefix=remote+"/"
                local={}; remote_branches={}
                for ref in ("refs/heads",f"refs/remotes/{remote}"):
                    result=_run_capture(["git","-C",project,"for-each-ref","--format=%(refname:short)%09%(objectname)%09%(committerdate:unix)%09%(upstream:track)",ref])
                    if result.returncode: continue
                    for line in result.stdout.splitlines():
                        name,_,details=line.partition("\t")
                        sha,_,metadata=details.partition("\t")
                        timestamp_raw,_,upstream_track=metadata.partition("\t")
                        if not name or name.endswith("/HEAD"): continue
                        try: last_commit_at=int(timestamp_raw)
                        except ValueError: last_commit_at=0
                        branch_info={"sha":sha,"last_commit_at":last_commit_at}
                        if ref=="refs/heads":
                            # Keep genuine local-only branches, but hide a local branch whose
                            # configured upstream was deleted from the selected remote.
                            if upstream_track.strip()=="[gone]": continue
                            local[name]=branch_info
                        elif name.startswith(prefix): remote_branches[name[len(prefix):]]=branch_info
                items=[]
                for name in set(local)|set(remote_branches):
                    branch_info=remote_branches.get(name) or local.get(name,{})
                    items.append({"name":name,"local":name in local,"remote":name in remote_branches,
                                  "sha":branch_info.get("sha",""),"last_commit_at":branch_info.get("last_commit_at",0),
                                  "source":"remote" if name in remote_branches else "local","selected":name==state["branch"]})
                items.sort(key=lambda item:(-item["last_commit_at"],item["name"].casefold()))
                self._json(200,{"branches":items,"current_branch":state["branch"],"source_branch":state["source_branch"],
                                "source_sha":state["source_head"],"build_sha":state["build_head"],"remote":remote})
            except (ValueError,OSError) as exc: self._json(400,{"error":str(exc)})
            return
        if path=="/api/workflows":
            try:
                state,values,_=self._profile_or_error(profile_slug); repo=values.get("GITHUB_REPO","")
                if not repo: self._json(200,{"available":False,"workflows":[],"error":"Set GITHUB_REPO in this project profile."}); return
                result=_run_capture(["gh","workflow","list","--repo",repo,"--json","name,path,state"],timeout=20)
                if result.returncode:
                    self._json(200,{"available":False,"workflows":[],"error":result.stderr.strip() or "GitHub CLI is not installed or authenticated."}); return
                workflows=json.loads(result.stdout)
                self._json(200,{"available":True,"workflows":[{"name":item.get("name",item.get("path","Workflow")),
                    "path":item.get("path",""),"state":item.get("state","")} for item in workflows if item.get("path")]})
            except (ValueError,OSError,json.JSONDecodeError) as exc: self._json(200,{"available":False,"workflows":[],"error":str(exc)})
            return
        if path=="/api/history":
            _refresh_restored_runner_jobs(self.server.state_root)
            # Recent Builds is intentionally global across every project. The client
            # appends its selected profile to API requests, but this history endpoint
            # must ignore it; the 60-build retention limit is global as well.
            with JOBS_LOCK:
                builds = [job for job in JOBS.values() if job.get("action") in ("local-build", "github-build")]
                jobs = [self._public_job(job) for job in builds[-MAX_HISTORY_BUILDS:]][::-1]
            self._json(200, {"jobs": jobs, "retained": len(jobs)}); return
        if path=="/api/jobs":
            _refresh_restored_runner_jobs(self.server.state_root)
            with JOBS_LOCK:
                visible = list(JOBS.values())
                if profile_slug:
                    visible = [job for job in visible
                               if _safe_job_context(job.get("context", {})).get("profile_slug") == profile_slug]
                jobs=[self._public_job(job) for job in visible[-MAX_HISTORY_JOBS:]]
            self._json(200,{"jobs":jobs}); return
        artifact_match = re.fullmatch(r"/api/history/([a-f0-9-]{36})/artifacts/([0-5])", path)
        if artifact_match:
            with JOBS_LOCK:
                job = JOBS.get(artifact_match.group(1))
                if not job or job.get("action") != "local-build" or job.get("status") != "completed":
                    self._json(404, {"error": "Build artifact not found."}); return
                context = _safe_job_context(job.get("context", {}))
                artifacts = job.get("artifacts", [])
                artifact_index = int(artifact_match.group(2))
                if not isinstance(artifacts, list) or artifact_index >= len(artifacts):
                    self._json(404, {"error": "Build artifact not found."}); return
                selected = artifacts[artifact_index]
                validation_state = selected.get("validation_state", "not_verified")
                allowed_validation = ("signature_valid", "fully_validated") if selected.get("label") in ("Release APK", "Release AAB") else ("structurally_valid", "signature_valid", "fully_validated")
                if validation_state not in allowed_validation:
                    self._json(409, {
                        "error": "This artifact is not downloadable because its validation is " + str(validation_state) + ". Review the validation report and install the missing tools or rebuild."
                    }); return
            try:
                root = Path(context.get("build_dir", "")).resolve()
                relative = selected.get("relative_path", "")
                candidate = Path(relative)
                if not relative or candidate.is_absolute() or ".." in candidate.parts:
                    self._json(404, {"error": "Build artifact path is invalid."}); return
                artifact_path = (root / candidate).resolve()
                if not _path_is_within(artifact_path, root) or not artifact_path.is_file():
                    self._json(404, {"error": "Build artifact is no longer available."}); return
                size = artifact_path.stat().st_size
                expected_sha256 = selected.get("sha256", "")
                if not re.fullmatch(r"[0-9a-f]{64}", expected_sha256):
                    self._json(409, {"error": "This historical artifact has no verified provenance record."}); return
                if _sha256_file(artifact_path) != expected_sha256:
                    self._json(409, {"error": "The artifact changed after this build. It will not be downloaded as the historical job output."}); return
                if size > 256 * 1024 * 1024:
                    self._json(413, {"error": "Artifact exceeds the 256 MB download limit."}); return
                payload = artifact_path.read_bytes()
                safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", artifact_path.name)[:180] or "devconsole-artifact.apk"
                self._send(200, payload, "application/octet-stream",
                           {"Content-Disposition": f'attachment; filename="{safe_name}"'})
            except OSError:
                self._json(404, {"error": "Could not read the saved build artifact."})
            return
        match=re.fullmatch(r"/api/jobs/([a-f0-9-]{36})(/log)?",path)
        if match:
            _refresh_restored_runner_job(self.server.state_root, match.group(1))
            with JOBS_LOCK:
                job=JOBS.get(match.group(1))
                if not job: self._json(404,{"error":"Job not found"}); return
                log_file=Path(job["log_file"]); public=self._public_job(job,include_output=True)
            if match.group(2)=="/log":
                try: payload=log_file.read_bytes()
                except OSError: payload=(public.get("output") or "").encode("utf-8")
                if len(payload) > MAX_RETURNED_LOG_BYTES:
                    payload = LOG_DOWNLOAD_TRUNCATION_MARKER.encode("utf-8") + payload[-MAX_RETURNED_LOG_BYTES:]
                self._send(200,payload,"text/plain; charset=utf-8",
                           {"Content-Disposition":'attachment; filename="devconsole-build.log"'})
            else: self._json(200,{"job":public})
            return
        self._json(404,{"error":"Not found"})

    def _diagnostics_inventory(self):
        """Return a bounded, path-free inventory shared by preview and export."""
        log_dir = self.server.state_root / "logs"
        if log_dir.is_symlink():
            raise OSError("Refusing to read diagnostics through a symlinked log directory.")
        log_dir.mkdir(parents=True, exist_ok=True)
        priority = ["dashboard-lifecycle.log", "dashboard-lifecycle-previous.log", "dashboard-supervisor.log", "dashboard-faults.log", "dashboard-server.log", "dashboard-runtime.log", "dashboard-client.log"]
        candidates = []
        seen = set()
        for name in priority:
            candidate = log_dir / name
            if candidate.is_file() and not candidate.is_symlink():
                candidates.append(candidate)
                seen.add(candidate.name)
        try:
            others = sorted(
                (path for path in log_dir.glob("*.log")
                 if path.name not in seen and path.is_file() and not path.is_symlink()),
                key=lambda path: path.stat().st_mtime,
                reverse=True,
            )
        except OSError:
            others = []
        candidates.extend(others[:max(0, MAX_DIAGNOSTIC_FILES - len(candidates))])
        index_path = self.server.state_root / "job-history.json"
        history_available = index_path.is_file() and not index_path.is_symlink()
        return log_dir, candidates[:MAX_DIAGNOSTIC_FILES], index_path, history_available

    def _send_diagnostics_preview(self):
        """Show which local data classes will be included before export."""
        _log_dir, candidates, _index_path, history_available = self._diagnostics_inventory()
        with JOBS_LOCK:
            job_count = min(len(JOBS), MAX_HISTORY_JOBS)
        files = []
        for candidate in candidates:
            try:
                files.append({
                    "name": candidate.name,
                    "included_tail_bytes_max": MAX_DIAGNOSTIC_FILE_BYTES,
                    "current_size_bytes": candidate.stat().st_size,
                })
            except OSError:
                continue
        self._json(200, {
            "preview": True,
            "job_count": job_count,
            "logs": files,
            "history_included": history_available,
            "history_max_bytes": MAX_HISTORY_INDEX_BYTES if history_available else 0,
            "redactions": [
                "Password/passphrase/token/API-key/authorization values",
                "Bearer/basic credentials and common provider token formats",
                "URL userinfo, signed URL query credentials and private-key blocks",
                "GitHub repository URLs and common private local path prefixes",
            ],
            "note": "The preview lists files and limits; export content is redacted automatically. Inspect the bundle before sharing it.",
        })

    def _send_diagnostics_bundle(self):
        """Download a bounded diagnostics bundle with explicit user-selected data classes."""
        _log_dir, candidates, index_path, history_available = self._diagnostics_inventory()
        options = parse_qs(urlparse(self.path).query)
        include_logs = options.get("logs", ["1"])[0] == "1"
        include_history = options.get("history", ["1"])[0] == "1"
        include_repository_metadata = options.get("repo", ["1"])[0] == "1"
        with JOBS_LOCK:
            jobs = list(JOBS.values())
            job_summary = [{
                "id": str(job.get("id", "")),
                "action": str(job.get("action", ""))[:64],
                "label": _redact_diagnostic_text(str(job.get("label", ""))[:160]),
                "status": str(job.get("status", ""))[:32],
                "started_at": job.get("started_at"),
                "finished_at": job.get("finished_at"),
                "current_task": _redact_diagnostic_text(str(job.get("current_task", ""))[:160]),
            } for job in jobs[-MAX_HISTORY_JOBS:]]
        metadata = {
            "app": "Android Termux DevConsole Studio",
            "api_version": 3,
            "generated_at": now_iso(),
            "export_options": {
                "logs": include_logs,
                "history": include_history and history_available,
                "repository_metadata": include_repository_metadata,
            },
            "python": sys.version.split()[0],
            "platform": _redact_diagnostic_text(platform.platform()),
            "uptime_seconds": max(0, int(time.time() - getattr(self.server, "started_at", time.time()))),
            "jobs": job_summary,
            "notes": [
                "Sensitive values, private-key blocks, URL userinfo, GitHub repository URLs and common local path prefixes are redacted.",
                "The export is local and user-triggered; inspect it before sharing.",
                "Each included log is limited to its most recent 512 KiB and redacted before packaging.",
            ],
        }
        supervisor_state_path = self.server.state_root / "dashboard-supervisor-state.json"
        if supervisor_state_path.is_file() and not supervisor_state_path.is_symlink():
            try:
                supervisor_state = json.loads(supervisor_state_path.read_text(encoding="utf-8"))
                if isinstance(supervisor_state, dict):
                    metadata["server_supervision"] = _redact_diagnostic_json(supervisor_state)
            except (OSError, UnicodeError, json.JSONDecodeError):
                metadata["server_supervision"] = {"available": False}
        runner_states = []
        runner_dir = self.server.state_root / "job-runners"
        if runner_dir.is_dir() and not runner_dir.is_symlink():
            try:
                runner_paths = sorted(
                    (path for path in runner_dir.glob("*.json")
                     if not path.name.startswith(".")
                     and path.is_file() and not path.is_symlink() and path.stat().st_size <= 64 * 1024),
                    key=lambda path: path.stat().st_mtime,
                    reverse=True,
                )[:MAX_HISTORY_BUILDS]
                for runner_path in runner_paths:
                    try:
                        runner_state = json.loads(runner_path.read_text(encoding="utf-8"))
                        if isinstance(runner_state, dict):
                            runner_states.append(_redact_diagnostic_json(runner_state))
                    except (OSError, UnicodeError, json.JSONDecodeError):
                        continue
            except OSError:
                pass
        metadata["job_runner_states"] = runner_states
        payload = io.BytesIO()
        with zipfile.ZipFile(payload, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("diagnostics.json", json.dumps(metadata, ensure_ascii=False, indent=2) + "\n")
            if include_history and history_available:
                try:
                    raw_history = index_path.read_bytes()[-MAX_HISTORY_INDEX_BYTES:]
                    try:
                        history = json.loads(raw_history.decode("utf-8"))
                        if not include_repository_metadata:
                            history = _without_diagnostic_repository_metadata(history)
                        sanitized_history = json.dumps(
                            _redact_diagnostic_json(history), ensure_ascii=False, indent=2
                        ) + "\n"
                    except (UnicodeError, json.JSONDecodeError):
                        sanitized_history = _redact_diagnostic_text(raw_history.decode("utf-8", errors="replace"))
                    archive.writestr("job-history.json", sanitized_history)
                except OSError:
                    pass
            if runner_states:
                archive.writestr(
                    "job-runners/index.json",
                    json.dumps(runner_states, ensure_ascii=False, indent=2) + "\n",
                )
            if include_logs:
                for candidate in candidates:
                    try:
                        with candidate.open("rb") as stream:
                            stream.seek(0, os.SEEK_END)
                            size = stream.tell()
                            stream.seek(max(0, size - MAX_DIAGNOSTIC_FILE_BYTES))
                            content = stream.read(MAX_DIAGNOSTIC_FILE_BYTES)
                        text = content.decode("utf-8", errors="replace")
                        archive.writestr("logs/" + candidate.name, _redact_diagnostic_text(text))
                    except OSError:
                        continue
        self._send(
            200, payload.getvalue(), "application/zip",
            {"Content-Disposition": 'attachment; filename="devconsole-diagnostics-redacted.zip"'},
        )

