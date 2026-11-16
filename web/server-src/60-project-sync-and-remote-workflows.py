    def _profile_or_error(self, profile_slug: str | None = None) -> tuple[dict, dict[str, str], Path]:
        state = _profile_state(self.server.config_root, profile_slug)
        candidate, values = _active_profile(self.server.config_root, profile_slug)
        if not candidate or not state["project_dir"]: raise ValueError("Select a configured project profile first.")
        project = Path(state["project_dir"]).resolve()
        if _run_capture(["git", "-C", str(project), "rev-parse", "--is-inside-work-tree"]).returncode:
            raise ValueError("The configured source checkout is missing or is not a Git repository.")
        return state, values, candidate

    def _run_fetch_branches(self, job_id: str, profile_slug: str | None = None):
        state, values, _ = self._profile_or_error(profile_slug); remote = values.get("REMOTE_NAME", "origin")
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", remote): raise ValueError("The configured Git remote name is invalid.")
        return self._run_stream(job_id, ["git","-C",state["project_dir"],"fetch","--prune","--no-tags",remote,
                                         f"+refs/heads/*:refs/remotes/{remote}/*"], cwd=str(Path.home()))

    @staticmethod
    def _valid_branch(branch: str) -> bool:
        return isinstance(branch, str) and bool(BRANCH_RE.fullmatch(branch)) and not (
            branch.startswith("-") or ".." in branch or branch.endswith("/") or branch.endswith(".")
            or any(part in ("", ".", "..") for part in branch.split("/")))

    def _update_profile_source(self, profile_file: Path, branch: str, root: Path, worktree: Path):
        original = profile_file.read_text(encoding="utf-8")
        updates = {"TARGET_BRANCH": branch, "BUILD_WORKTREE_ROOT": str(root), "BUILD_WORKTREE_DIR": str(worktree),
                   "LAST_SYNC_AT": now_iso(), "LAST_SYNC_BRANCH": branch}
        lines = original.splitlines(); seen = set(); out = []
        for line in lines:
            match = re.match(r"^([A-Z][A-Z0-9_]*)=", line)
            if match and match.group(1) in updates:
                key = match.group(1); out.append(f'{key}="{updates[key]}"'); seen.add(key)
            else: out.append(line)
        for key, value in updates.items():
            if key not in seen: out.append(f'{key}="{value}"')
        tmp = profile_file.with_name(profile_file.name + f".tmp-{uuid.uuid4().hex}")
        tmp.write_text("\n".join(out).rstrip() + "\n", encoding="utf-8")
        os.chmod(tmp, 0o600); os.replace(tmp, profile_file)

    def _run_sync_branch(self, job_id: str, branch: str, profile_slug: str | None = None):
        state, values, profile_file = self._profile_or_error(profile_slug)
        if not self._valid_branch(branch): raise ValueError("The selected branch name is invalid.")
        if _run_capture(["git","check-ref-format","--branch",branch],cwd=state["project_dir"]).returncode:
            raise ValueError("Git rejected this branch name.")
        project = Path(state["project_dir"]).resolve(); remote = values.get("REMOTE_NAME", "origin")
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}",remote): raise ValueError("The configured Git remote name is invalid.")
        remote_ref = f"refs/remotes/{remote}/{branch}"
        local_ref = f"refs/heads/{branch}"
        if _git_output(str(project), "rev-parse", "--verify", remote_ref):
            code = self._run_stream(job_id,["git","-C",str(project),"fetch","--no-tags",remote,
                                           f"+refs/heads/{branch}:{remote_ref}"],cwd=str(Path.home()))
            if code: return code
            target_ref = remote_ref
            source_label = f"{remote}/{branch}"
        elif _git_output(str(project), "rev-parse", "--verify", local_ref):
            # Local-only branches are valid picker choices. Build directly from the
            # local ref; never guess a remote branch or silently substitute main.
            target_ref = local_ref
            source_label = f"local {branch}"
            self._append_job_message(job_id, f"Selected branch {branch} exists only in the local checkout; using its local commit.")
        else:
            raise ValueError("The selected branch no longer exists locally or on the configured remote. Fetch branches and select an available branch.")
        target_sha = _git_output(str(project),"rev-parse","--verify",target_ref)
        if not re.fullmatch(r"[0-9a-f]{40}",target_sha): raise ValueError("Git did not resolve the selected branch to a commit.")
        root_value = state.get("build_worktree_root") or state.get("build_worktree_dir")
        if not root_value: raise ValueError("The profile does not define a separate build worktree path.")
        root = Path(root_value).expanduser().resolve()
        if root == project or _path_is_within(root,project) or _path_is_within(project,root):
            raise ValueError("The build worktree must be separate from and outside the source checkout.")
        slug = re.sub(r"[^A-Za-z0-9_-]+","-",branch).strip("-")[:72] or "branch"
        branch_root = root.parent / (root.name + "-branches")
        candidates = [root,branch_root/slug,branch_root/(slug+"-"+target_sha[:8])]
        chosen = None
        source_common = _git_output(str(project),"rev-parse","--path-format=absolute","--git-common-dir")
        for candidate in candidates:
            if candidate.exists():
                candidate_real=candidate.resolve()
                if candidate_real==project or _path_is_within(candidate_real,project) or _path_is_within(project,candidate_real): continue
                if _run_capture(["git","-C",str(candidate_real),"rev-parse","--git-common-dir"]).returncode: continue
                if source_common!=_git_output(str(candidate_real),"rev-parse","--path-format=absolute","--git-common-dir"): continue
                head=_git_output(str(candidate_real),"rev-parse","HEAD")
                if head==target_sha: chosen=candidate_real; break
                dirty=_git_output(str(candidate_real),"status","--porcelain")
                ancestor=_run_capture(["git","-C",str(candidate_real),"merge-base","--is-ancestor","HEAD",target_sha])
                if not dirty and ancestor.returncode==0:
                    merge_code=self._run_stream(job_id,["git","-C",str(candidate_real),"merge","--ff-only",target_sha],cwd=str(candidate_real))
                    if merge_code==0: chosen=candidate_real; break
            else:
                candidate.parent.mkdir(parents=True,exist_ok=True)
                add_code=self._run_stream(job_id,["git","-C",str(project),"worktree","add","--detach",str(candidate),target_sha],cwd=str(project))
                if add_code==0: chosen=candidate.resolve(); break
        if chosen is None: raise RuntimeError("Could not prepare an isolated worktree. Existing worktree changes were preserved.")
        self._update_profile_source(profile_file,branch,root,chosen)
        self._append_job_message(job_id,f"Prepared {source_label} at {target_sha[:12]} in {chosen}")
        return 0

    def _run_gh_workflow(self, job_id: str, repo: str, workflow: str, branch: str):
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+",repo) or ".." in repo:
            raise ValueError("The configured GitHub repository is invalid.")
        if not WORKFLOW_RE.fullmatch(workflow) or workflow.startswith("-") or ".." in workflow.split("/"):
            raise ValueError("Select a valid GitHub Actions workflow.")

        list_command = [
            "gh", "run", "list", "--repo", repo, "--workflow", workflow,
            "--branch", branch, "--limit", "50",
            "--json", "databaseId,event,headBranch,createdAt,url,displayTitle",
        ]
        previous_run_ids: set[str] = set()
        baseline = _run_capture(list_command, timeout=15)
        if baseline.returncode != 0:
            raise RuntimeError(
                "Could not list existing GitHub Actions runs before dispatch. "
                "Check GitHub CLI authentication and workflow read access; no workflow was dispatched."
            )
        try:
            previous = json.loads(baseline.stdout)
        except json.JSONDecodeError as exc:
            raise RuntimeError(
                "GitHub returned invalid workflow-run data before dispatch; no workflow was dispatched."
            ) from exc
        if not isinstance(previous, list):
            raise RuntimeError(
                "GitHub returned an unexpected workflow-run response before dispatch; no workflow was dispatched."
            )
        previous_run_ids = {
            str(item.get("databaseId")) for item in previous
            if isinstance(item, dict) and str(item.get("databaseId", "")).isdigit()
        }

        dispatch_started_at = datetime.now(timezone.utc).replace(microsecond=0)
        code = self._run_stream(
            job_id,
            ["gh", "workflow", "run", workflow, "--repo", repo, "--ref", branch],
            cwd=str(Path.home()),
        )
        if code:
            return code
        self._append_job_message(job_id, f"GitHub accepted the workflow dispatch for {branch}. Looking up this run…")
        for _ in range(30):
            result = _run_capture(list_command, timeout=15)
            if result.returncode == 0:
                try:
                    runs = json.loads(result.stdout)
                except json.JSONDecodeError:
                    runs = []
                matched = _match_dispatched_workflow_run(
                    runs, previous_run_ids, branch, dispatch_started_at
                )
                if matched:
                    run_id = str(matched["databaseId"])
                    run_url = matched["url"]
                    with JOBS_LOCK:
                        JOBS[job_id]["remote_run_id"] = run_id
                        JOBS[job_id]["remote_run_url"] = run_url
                    _persist_job_index(self.server.state_root)
                    with JOBS_LOCK: cancel_requested=JOBS[job_id]["cancel_requested"]
                    if cancel_requested:
                        cancelled=_run_capture(["gh","run","cancel",run_id,"--repo",repo],timeout=20)
                        self._append_job_message(job_id,f"Cancellation was requested before run discovery completed; GitHub cancellation {'succeeded' if cancelled.returncode==0 else 'was not confirmed'} for run {run_id}.")
                        return 130
                    self._append_job_message(job_id, f"Matching GitHub Actions run {run_id}: {run_url}")
                    return self._run_stream(job_id,["gh","run","watch",run_id,"--exit-status","--repo",repo],cwd=str(Path.home()))
            with JOBS_LOCK: cancel_requested=JOBS[job_id]["cancel_requested"]
            if cancel_requested: self._append_job_message(job_id,"Cancellation requested. Waiting for GitHub to expose the new run ID so Studio can cancel it…")
            time.sleep(2)
        with JOBS_LOCK: cancel_requested=JOBS[job_id]["cancel_requested"]
        if cancel_requested:
            self._append_job_message(job_id,"Cancellation was requested, but GitHub did not expose the matching run within 60 seconds. The remote workflow may still be running; cancel it manually from Actions.")
            return 130
        self._append_job_message(job_id,"GitHub accepted the dispatch, but Studio could not identify a new matching workflow_dispatch run. Build success is unconfirmed; open the workflow page and verify the run manually.")
        return 2

