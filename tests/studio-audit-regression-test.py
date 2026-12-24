#!/usr/bin/env python3
"""Source-level regression checks for the DevConsole Studio audit fixes."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]


class StudioAuditRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "web/index.html").read_text(encoding="utf-8")
        cls.js = (ROOT / "web/studio.js").read_text(encoding="utf-8")
        cls.css = (ROOT / "web/studio.css").read_text(encoding="utf-8")
        cls.server = (ROOT / "web/server.py").read_text(encoding="utf-8")
        cls.design = (ROOT / "docs/STUDIO-DESIGN-SYSTEM.md").read_text(encoding="utf-8")
        cls.core = (ROOT / "web/studio-src/00-core.js").read_text(encoding="utf-8")
        cls.jobs = (ROOT / "web/studio-src/30-jobs-and-jdk.js").read_text(encoding="utf-8")
        cls.build = (ROOT / "web/studio-src/40-build-and-results.js").read_text(encoding="utf-8")
        cls.backup = (ROOT / "web/studio-src/50-updates-signing-backup.js").read_text(encoding="utf-8")
        cls.bindings = (ROOT / "web/studio-src/70-bindings-and-startup.js").read_text(encoding="utf-8")

    def test_workflow_stepper_uses_prepare(self):
        self.assertIn('data-step="3"', self.html)
        self.assertIn('<span class="stepname">Prepare</span>', self.html)
        self.assertNotIn('<span class="stepname">Sync</span>', self.html)

    def test_help_copy_matches_visible_branch_metadata(self):
        self.assertIn("Search your available local and remote branches", self.html)
        self.assertNotIn("last commit date and short SHA", self.html)
        self.assertNotIn("original checkout and separate build-worktree path", self.html)
        self.assertNotIn("Set <code>GRADLE_VALIDATE_TASKS</code>", self.html)
        self.assertIn("backupRestoreRepo", self.html)

    def test_branch_refresh_is_prominent_and_required_before_continue(self):
        step = self.html.split('<section class="step-panel hidden" id="step2">', 1)[1].split("</section>", 1)[0]
        self.assertLess(step.index('id="branchRefreshTitle"'), step.index('id="branchSelect"'))
        self.assertIn("Local branches ready", step)
        self.assertIn('id="branchRefreshTitle"', step)
        self.assertIn("function autoFetchBranchesIfStale()", self.js)
        self.assertIn("branchFetchCompletedAt=Date.now()", self.js)
        fetch_logic = self.js[self.js.index("async function fetchBranches(silent=false)"):self.js.index("async function loadBranches")]
        self.assertIn("branchFetchCompletedAt=Date.now()", fetch_logic)
        self.assertIn("Prepare the selected branch before starting a build", self.js)
        branch_logic = self.js[self.js.index("async function loadBranches"):self.js.index("function renderBranches")]
        self.assertIn("profile.build_head", branch_logic)
        self.assertIn("function selectedBranchRevision()", self.js)
        self.assertIn("function isSelectedBranchPrepared()", self.js)
        self.assertIn("actualHead===expectedHead", self.js)
        self.assertIn("synced=!forceFreshSync&&isSelectedBranchPrepared()", branch_logic)
        self.assertIn('"Update available"', branch_logic)
        quick_rebuild = self.bindings[self.bindings.index('if(quickBtn)quickBtn.onclick'):self.bindings.index('document.querySelectorAll(".stepmark")')]
        self.assertIn('await ensureLatestBranches(executionMode!=="offline")', quick_rebuild)
        self.assertIn("synced=isSelectedBranchPrepared()", quick_rebuild)
        self.assertIn("async function ensureLatestBranches(requireRemote=false)", self.js)
        refresh_handler = self.bindings[self.bindings.index('$("refresh").onclick'):self.bindings.index('$("checkUpdates").onclick')]
        self.assertIn('if(activeStep===2)await ensureLatestBranches(executionMode!=="offline")', refresh_handler)
        start_build_start = self.build.index("async function startBuild")
        start_build_end = self.build.index("async function cancelBuild", start_build_start)
        start_build = self.build[start_build_start:start_build_end]
        self.assertIn('await ensureLatestBranches(executionMode!=="offline")', start_build)
        prepare_source = self.jobs[self.jobs.index("async function prepareSource()"):self.jobs.index("function projectHasMissingJdkToolchain")]
        self.assertIn("await loadBranches(true)", prepare_source)
        self.assertIn("synced=isSelectedBranchPrepared()", prepare_source)
        self.assertIn("The selected branch has advanced since its build worktree was prepared", self.server)
        self.assertIn('state.get("build_head")!=current_branch_head', self.server)
        self.assertIn('"branch_revision_preflight"', self.server)
        self.assertIn('"branch_revision_preflight"', self.js)
        self.assertIn("devconsole.branchWorkflowState.v1", self.js)
        self.assertIn("saveBranchWorkflowState()", self.js)
        self.assertIn("sessionStorage.setItem(branchWorkflowStorageKey", self.js)
        self.assertIn("selectedBranch=branches[0]?.name||\"\"", branch_logic)
        self.assertNotIn("selectedBranch=branches.some(b=>b.name===profile.branch)", branch_logic)
        self.assertIn("manual:!!branchSelectionManual", self.js)
        self.assertIn("branchSelectionManual=!!(saved&&saved.manual&&selectedBranch)", self.js)
        self.assertIn('id="fetchBranches"', step)
        self.assertIn("Remote updates happen automatically when online.", step)
        self.assertIn("let branchFetchInProgress=false,branchFetchRequired=false", self.js)
        self.assertIn("!branches.some(b=>b.name===selectedBranch)", self.js)
        self.assertIn(".branch-refresh-card{display:grid", self.css)

    def test_signing_passwords_clear_in_finally(self):
        start = self.js.index('$("uploadSecrets").onclick')
        end = self.js.index('$("testSsh").onclick', start)
        handler = self.js[start:end]
        self.assertRegex(handler, r"finally\s*\{[^}]*\$\(\"ghStorePassword\"\)\.value=\"\";[^}]*\$\(\"ghKeyPassword\"\)\.value=\"\";")
        self.assertIn('catch(e){notify(e.message);}', handler)

    def test_remembered_release_passwords_are_opt_in_and_device_scoped(self):
        self.assertIn('id="rememberSigning"', self.html)
        self.assertIn('id="useSavedSigning"', self.html)
        self.assertIn('id="forgetSavedSigning"', self.html)
        self.assertIn('id="savedSigningNotice"', self.html)
        self.assertIn('$("savedSigningNotice")', self.js)
        self.assertNotIn('$("releaseSavedNotice")', self.js)
        self.assertIn("remember_signing_credentials:!!rememberSigningCredentials", self.js)
        self.assertIn('if path == "/api/signing-credentials/forget":', self.server)
        self.assertIn("def _write_signing_credentials(", self.server)
        self.assertIn("def _read_signing_credentials(", self.server)
        self.assertIn('state["remembered_signing_credentials"]', self.server)
        self.assertIn("SIGNING_CREDENTIALS_DIRECTORY = \"signing-credentials\"", self.server)
        self.assertNotIn('localStorage.setItem("releaseStore"', self.js)
        self.assertIn("not separately encrypted", self.html)

    def test_each_top_level_panel_uses_only_one_outer_outline(self):
        import re
        shells = re.findall(r'<main class="panel(?: hidden)?" id="([^"]+)"', self.html)
        self.assertEqual(shells, ["workspace-content"])
        for shell in shells:
            selector = f"#{shell}.panel::before"
            self.assertIn(selector, self.css)
            rule = self.css.split(selector, 1)[1].split("}", 1)[0]
            self.assertIn("content:none!important", rule)
            self.assertIn("display:none!important", rule)

    def test_glass_layers_have_depth_and_fallback(self):
        self.assertIn("--dc-glass-bg", self.css)
        self.assertNotIn("backdrop-filter:blur(22px)", self.css)
        self.assertIn("inset 0 1px 0", self.css)
        self.assertIn("@supports not ((backdrop-filter:blur(1px))", self.css)
        self.assertIn(':root[data-theme="dark"] .panel', self.css)

    def test_compact_controls_keep_touch_target(self):
        self.assertRegex(self.css, r"\.btn\.small[^{}]*\{[^}]*min-height:44px")
        self.assertIn(".update-actions .btn{min-height:44px}", self.css)

    def test_server_adds_resource_policy(self):
        self.assertIn('self.send_header("Cross-Origin-Resource-Policy", "same-origin")', self.server)

    def test_api_retains_same_origin_fetch_metadata_and_token_checks(self):
        self.assertIn('fetch_site = self.headers.get("Sec-Fetch-Site", "")', self.server)
        self.assertIn('if fetch_site and fetch_site != "same-origin": return False', self.server)
        self.assertIn("secrets.compare_digest", self.server)

    def test_dashboard_root_does_not_reject_cross_site_navigation(self):
        root_handler = self.server.split('if path=="/":', 1)[1].split('if path=="/studio.css":', 1)[0]
        self.assertNotIn("Sec-Fetch-Site", root_handler)
        self.assertNotIn("Cross-site dashboard navigation is not allowed", root_handler)

    def test_css_uses_one_authoritative_theme_palette(self):
        self.assertIn("--bg:var(--dc-canvas)", self.css)
        self.assertIn("--surface:var(--dc-surface)", self.css)
        self.assertIn("--glass-panel:var(--dc-glass-bg-strong)", self.css)
        self.assertIn("--dc-glass-bg:rgba(255,255,255,.62)", self.css)
        self.assertIn("--dc-glass-bg:rgba(29,37,44,.62)", self.css)
        self.assertNotIn("--glass-panel:rgba(", self.css)
        self.assertNotIn("--bg:#121519", self.css)

    def test_all_compact_interactive_controls_keep_44px_targets(self):
        self.assertIn(':root button.btn.btn,:root button:not(.btn),:root summary,:root [role="button"],:root a.btn,:root .guide-toc a{min-height:44px}', self.css)
        self.assertIn(".iconbtn,.branch-picker-trigger,.studio-select-trigger{min-width:44px;min-height:44px}", self.css)

    def test_user_facing_copy_stays_concise_without_hiding_logs(self):
        start = self.html.index('id="guideView"')
        end = self.html.index('id="deviceChecksView"', start)
        guide = self.html[start:end]
        for stage in ("Project", "Branch", "Prepare", "Build", "Result"):
            self.assertIn(f"<strong>{stage}:", guide)
        self.assertNotIn("guide-advanced", guide)
        self.assertNotIn("GRADLE_VALIDATE_TASKS", guide)
        self.assertNotIn("Validity (years)", guide)
        self.assertNotIn("signing-choice-copy", self.html)
        self.assertIn('<aside class="inline-guidance" id="artifactLearnMore">', self.html)
        self.assertIn('<aside class="inline-guidance" id="releaseLearnMore">', self.html)
        self.assertIn('id="liveLogDetails"', self.html)
        self.assertIn('id="resultLogDetails"', self.html)
        self.assertIn('id="buildLog"', self.html)
        self.assertIn("Use the original key to update an installed app.", self.html)
        self.assertIn("Stored in Termux. Not separately encrypted or included in backups.", self.html)

    def test_last_run_project_is_the_persistent_default(self):
        self.assertIn('const LAST_RUN_PROJECT_STORAGE_KEY="devconsole.lastRunProjectSlug.v1"', self.core)
        self.assertIn('if(!selectedProfileSlug)selectedProfileSlug=rememberedLastRunProject();', self.core)
        self.assertIn('function rememberLastRunProject(slug=selectedProfileSlug)', self.core)
        self.assertIn('if(started.job_id)rememberLastRunProject(selectedProfileSlug);', self.jobs)
        self.assertIn('rememberLastRunProject(selectedProfileSlug);', self.jobs)
        self.assertIn('forgetLastRunProject(expectedSlug)', (ROOT / "web/studio-src/20-project-branch.js").read_text(encoding="utf-8"))
        self.assertIn('forgetLastRunProject(slug)', (ROOT / "web/studio-src/20-project-branch.js").read_text(encoding="utf-8"))
        self.assertIn('selectedProfileSlug=rememberedLastRunProject();', self.core)

    def test_security_headers_and_unrestricted_dashboard_bootstrap(self):
        self.assertIn('self.send_header("X-Frame-Options", "DENY")', self.server)
        self.assertIn('"Cache-Control":"no-store"', self.server)
        self.assertIn('self.send_header("Referrer-Policy", "no-referrer")', self.server)
        root_handler = self.server.split('if path=="/":', 1)[1].split('if path=="/studio.css":', 1)[0]
        self.assertNotIn("Sec-Fetch-Site", root_handler)

    def test_public_health_does_not_disclose_process_identity_or_uptime(self):
        start = self.server.index('if path=="/api/health":')
        end = self.server.index('if path=="/":', start)
        health = self.server[start:end]
        self.assertNotIn('"pid": os.getpid()', health)
        self.assertNotIn('"uptime_seconds":', health)
        self.assertIn('"active_project_jobs": active_jobs', health)

    def test_release_artifacts_are_validated_before_download(self):
        self.assertIn("def _validate_job_artifact", self.server)
        self.assertIn('"tools" / "artifact_validation.py"', self.server)
        self.assertIn('"--require-signature", "--require-metadata", "--require-release-tools"', self.server)
        self.assertIn("validation_state", self.server)
        self.assertIn("validationState", self.js)

    def test_manual_metadata_override_is_profile_scoped_and_validated(self):
        self.assertIn('if path=="/api/profile/metadata":', self.server)
        self.assertIn("user-verified manual override", self.server)
        self.assertIn("project-metadata-editor", self.js)
        self.assertIn("Save verified metadata", self.js)
        self.assertIn("manual overrides", self.js.lower())

    def test_dashboard_bindings_reference_existing_html_ids(self):
        html_ids = set(re.findall(r'\bid="([^"]+)"', self.html))
        binding_ids = set(re.findall(r'\$\("([^"]+)"\)', self.bindings))
        self.assertEqual(sorted(binding_ids - html_ids), [])
        for action, button_id in (
            ("backup-local", "backupLocalButton"),
            ("backup-github", "backupGithubButton"),
            ("restore-local", "restoreLocalButton"),
            ("restore-github", "restoreGithubButton"),
        ):
            self.assertIn(f'bindBackupAction("{action}","{button_id}")', self.bindings)

    def test_backup_uses_a_consistent_backup_icon_not_the_security_shield(self):
        self.assertIn('<symbol id="i-backup"', self.html)
        backup_tools = self.html.split('id="openBackupTools"', 1)[1].split("</button>", 1)[0]
        create_backup = self.html.split('id="backupCreateHeading"', 1)[0].rsplit('<details class="card backup-flow-card"', 1)[-1]
        progress_bubble = self.html.split('id="operationBubble"', 1)[1].split("</button>", 1)[0]
        self.assertIn("#i-backup", backup_tools)
        self.assertIn("#i-backup", create_backup)
        self.assertIn("#i-backup", progress_bubble)
        self.assertIn('id="openDeviceTools"', self.html)
        device_tools = self.html.split('id="openDeviceTools"', 1)[1].split("</button>", 1)[0]
        self.assertIn("#i-shield", device_tools)
        restore_backup = self.html.split('id="backupRestoreHeading"', 1)[0].rsplit('<details class="card backup-flow-card"', 1)[-1]
        self.assertIn("#i-refresh", restore_backup)


    def test_backup_orb_centers_percentage_over_watermark_and_progress_ring(self):
        self.assertIn('style.setProperty("--backup-progress",percent+"%")', self.core)
        self.assertIn('style.setProperty("--backup-progress","0%")', self.core)
        self.assertIn('Final backup orb: centered percentage over a visible watermark icon.', self.css)
        self.assertIn('conic-gradient(var(--backup-status-color,var(--accent)) var(--backup-progress,0%)', self.css)
        self.assertIn('.operation-bubble-icon{', self.css)
        self.assertIn('opacity:.30;pointer-events:none;', self.css)
        self.assertIn('z-index:2;display:block;min-width:0;height:auto;padding:0;', self.css)
        self.assertIn('font-size:21px;font-weight:950', self.css)
        self.assertIn('.operation-bubble-copy,', self.css)

    def test_backup_minimized_indicator_is_compact_and_status_aware(self):
        self.assertIn('function syncBackupBubbleStatus(status)', self.core)
        self.assertIn('bubble.dataset.state=state', self.core)
        self.assertIn('label+". "+(percent.textContent||"0%")', self.core)
        self.assertIn('if(["failed","cancelled","interrupted"].includes(d.dataset.state)&&!terminal)return;', self.core)
        self.assertIn('#operationDock[data-purpose="backup"][data-compact="true"]', self.css)
        self.assertIn('.operation-bubble[data-state="failed"]', self.css)
        self.assertIn('.operation-bubble[data-state="completed"]', self.css)

    def test_backup_job_can_be_polled_while_another_job_is_active(self):
        sources = self.core + self.jobs + self.backup + self.bindings
        self.assertIn("const pollingJobs=new Map();", self.core)
        poll_start = self.jobs.index("async function pollJob(jobId,purpose)")
        loop_start = self.jobs.index("async function pollJobLoop(jobId,purpose)", poll_start)
        restore_start = self.jobs.index("async function restoreBuildProgress()", loop_start)
        poll_wrapper = self.jobs[poll_start:loop_start]
        poll_loop = self.jobs[loop_start:restore_start]
        self.assertIn("pollingJobs.get(jobId)", poll_wrapper)
        self.assertIn("pollingJobs.set(jobId,pending)", poll_wrapper)
        self.assertIn("pollingJobs.delete(jobId)", poll_wrapper)
        self.assertNotIn("Another operation is already being monitored.", sources)
        self.assertNotIn("pollingJobId", sources)
        self.assertNotIn('lastJobId="";lastJobPurpose=activeOperationPurpose;lastLog=""', self.core)
        self.assertIn('activeOperationJobId="";mountOperationDock(activeOperationPurpose)', self.core)
        self.assertIn('if(purpose==="build"){\n   activeJob=started.job_id;lastJobId=started.job_id;lastJobPurpose="build";lastLog="";', self.jobs)
        self.assertNotIn('lastJobPurpose=purpose;lastLog=""', self.jobs)
        self.assertIn('if(serverReportsActive)pollJob(jobId,restoredPurpose)', self.jobs)
        self.assertRegex(self.backup, r'if\(active\)\s*\{\s*pollJob\(jobId,"backup"\)')
        self.assertIn('if(!job||purpose==="build"||purpose!==activeOperationPurpose)return;', self.core)
        self.assertIn("if(job.id&&job.id!==activeOperationJobId)return;", self.core)
        self.assertIn('function operationFailure(message,unknown=false,purpose=activeOperationPurpose,jobId="")', self.core)
        self.assertIn('operationFailure(error.message,true,"backup",jobId)', self.backup)
        self.assertIn("operationFailure(error.message,true,purpose,jobId)", self.jobs)
        self.assertIn("function bindBackupAction(action,buttonId)", self.backup)
        self.assertIn('bindBackupAction("backup-local","backupLocalButton")', self.bindings)
        self.assertIn('bindBackupAction("backup-github","backupGithubButton")', self.bindings)
        self.assertIn("pollingJobs.get(jobId)", self.js)
        self.assertIn("if(serverReportsActive)pollJob(jobId,restoredPurpose)", self.js)
        self.assertRegex(self.js, r'if\(active\)\s*\{\s*pollJob\(jobId,"backup"\)')
        self.assertNotIn('lastJobPurpose="backup"', self.backup)
        self.assertNotIn("lastJobId=jobId", self.backup)
        self.assertIn('lastJobId=jobId;lastJobPurpose="build";lastBuildJobId=jobId;', poll_loop)
        self.assertIn('if(purpose==="build"||purpose==="validate")lastLog=job.output||lastLog;', self.jobs)
        self.assertIn('if(purpose==="build"||purpose==="validate")lastLog=job.output||lastLog;', self.js)
        self.assertIn('job=(await api("/api/jobs/"+encodeURIComponent(jobId))).job;', self.backup)
        self.assertIn('updateOperation(job,"backup");', self.backup)
        self.assertIn("if(serverReportsActive)pollJob(jobId,restoredPurpose)", self.js)
        self.assertIn('}else pollJob(jobId,purpose)', self.js)

    def test_password_fields_have_accessible_in_field_visibility_controls(self):
        init = (ROOT / "web/studio-src/80-init.js").read_text(encoding="utf-8")
        password_inputs = re.findall(r'<input\b[^>]*\btype="password"[^>]*>', self.html)
        self.assertGreaterEqual(len(password_inputs), 10)
        self.assertIn("function enhancePasswordInput(input)", init)
        self.assertIn("root.querySelectorAll('input[type=\"password\"]')", init)
        self.assertIn("new MutationObserver", init)
        self.assertIn('button.className="password-toggle"', init)
        self.assertIn('button.setAttribute("aria-pressed","false")', init)
        self.assertIn('button.setAttribute("aria-label",visible?"Hide password":"Show password")', init)
        self.assertIn('wrapper.addEventListener("focusout"', init)
        self.assertIn(".password-field>input", self.css)
        self.assertIn(".password-toggle:focus-visible", self.css)

    def test_backup_screen_is_compact_and_backup_management_is_reachable(self):
        backup = self.html.split('id="backupView"', 1)[1].split('id="guideView"', 1)[0]
        for element_id in (
            "backupSnapshotManager", "backupSnapshotSummary", "backupSnapshotLocation",
            "backupSnapshotList", "refreshBackupSnapshots",
        ):
            self.assertIn(f'id="{element_id}"', backup)
        self.assertNotIn("backup-inventory", backup)
        self.assertNotIn("backup-restore-technical", backup)
        self.assertNotIn("toolchainDoctorDetails", backup)
        self.assertNotIn("backup-recovery-details", backup)
        self.assertIn("Keep your backup passphrase safe", backup)
        self.assertIn('select.textContent="Restore"', self.backup)
        self.assertIn('remove.textContent="Delete"', self.backup)
        self.assertIn('api("/api/backup/delete"', self.backup)
        self.assertIn('remove.disabled=backupManagementBusy', self.backup)
        self.assertIn('feedback.textContent=label+" completed."', self.backup)
        self.assertNotIn("output.slice(-1800)", self.backup)
        self.assertIn("A GitHub Release copy is not affected", self.backup)
        self.assertIn('loadBackupSnapshots(true)', self.bindings)
        self.assertIn('$("refreshBackupSnapshots").onclick=()=>loadBackupSnapshots()', self.bindings)
        self.assertIn('if path == "/api/backup/delete":', self.server)
        self.assertIn("def _delete_backup_snapshot(", self.server)
        self.assertIn("Create, restore or delete encrypted backups", backup)
        self.assertIn("checksum.unlink()", self.server)

    def test_design_system_documents_glass_and_trust_boundary(self):
        self.assertIn("### Glass surfaces", self.design)
        self.assertIn("not an isolation boundary", self.design)
        self.assertIn("44 CSS pixel", self.design)


if __name__ == "__main__":
    unittest.main(verbosity=2)
