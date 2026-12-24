#!/usr/bin/env python3
"""Regression checks for the dashboard's persistent operation status UI."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
RUNTIME = (ROOT / "web" / "studio.js").read_text(encoding="utf-8")
CSS = (ROOT / "web" / "studio.css").read_text(encoding="utf-8")
APP = HTML + "\n" + RUNTIME
IMPORTER = (ROOT / "web" / "project_import.py").read_text(encoding="utf-8")
SERVER = (ROOT / "web" / "server.py").read_text(encoding="utf-8")

required_elements = (
    'id="operationDock"', 'id="operationTitle"', 'id="operationStatus"',
    'id="operationTask"', 'id="operationElapsed"', 'id="operationLastOutput"',
    'id="operationLog"', 'id="operationCopyLog"', 'id="operationActivity"',
)
for element in required_elements:
    if HTML.count(element) != 1:
        raise SystemExit("Expected exactly one " + element)

if '<symbol id="i-close" viewBox="0 0 24 24">' not in HTML:
    raise SystemExit("The shared close icon must use a 24x24 SVG viewBox.")
if '<svg class="icon close-icon" viewBox="0 0 24 24"' not in HTML or 'href="#i-close"' not in HTML:
    raise SystemExit("The operation dismiss control must use the shared close icon.")
if ".operation-dismiss .close-icon{" not in CSS or "stroke-width:2.15" not in CSS:
    raise SystemExit("The shared close icon must have consistent sizing and stroke weight.")

required_behaviours = (
    "function beginOperation(", "function updateOperation(", "function mountOperationDock(",
    "function visibleOperationLogText(", "visibleOperationLogText(content,activeOperationPurpose)",
    'filter(line=>!/^DEVCONSOLE_PROGRESS\\|\\d{1,3}\\|/.test(line))',
    'const visibleOutput=visibleOperationLogText(output,purpose);',
    "async function copyOperationLogs(", '$("operationCopyLog").onclick',
    "updateOperation(job,purpose)", 'pollJob(started.job_id,"studio-update")',
    'beginOperation(purpose,purpose==="import"',
    'beginOperation("install","Opening Android Package Installer for "+label',
    'pollJob(started.job_id,"install")',
    'else if(purpose==="jdk-install"){host=$("jdkPanel");before=$("jdkFeedback");}',
    'else if(purpose==="validate"){host=$("step4");before=host?host.querySelector(".navrow"):null;}',
    'run_validation:runValidation',
    'function resetValidationProgressForNewRun(',
    'function validationFailure(',
    'if(purpose==="build"||purpose==="validate"){',
    'purpose==="jdk-install"?"Installing compatible JDK"',
)
for behaviour in required_behaviours:
    if behaviour not in APP:
        raise SystemExit("Missing operation progress behaviour: " + behaviour)
if '!signingPanel.classList.contains("hidden")&&signingPanel.open&&!signingForm.classList.contains("hidden")' not in RUNTIME:
    raise SystemExit("Step 4 action progress must not mount inside a collapsed or hidden release signing form.")
if 'if run_validation and action in ("build", "release"):' not in SERVER or 'input_text=""' not in SERVER:
    raise SystemExit("Server must run pre-build validation inside the build job without passing signing passwords.")

if 'env["ANDROID_DEVCONSOLE_PROGRESS_PROTOCOL"] = "1"' not in SERVER:
    raise SystemExit("The Studio worker must explicitly enable machine-readable backup progress.")
if 'if action in ("backup-local", "backup-github", "restore-local", "restore-github"):' not in SERVER:
    raise SystemExit("Machine-readable progress must be limited to dashboard backup/restore workers.")

for style in (".operation-dock{", ".progress-activity span{", ".operation-rail", "@media(prefers-reduced-motion:reduce)"):
    if style not in CSS:
        raise SystemExit("Missing shared responsive status style: " + style)

for importer_feature in ("def _stream_clone_output(", 'emit=log,', '"--progress"', "select.select("):
    if importer_feature not in IMPORTER:
        raise SystemExit("Missing streamed Git clone feature: " + importer_feature)

if 'JOBS[job_id]["status"] = "running"' not in SERVER:
    raise SystemExit("GitHub imports must change from queued to running.")

expected_disclosures = (
    'class="update-controls"', 'class="project-management-details"',
    'class="technical-disclosure jdk-technical"', 'id="backupCreateDetails"',
    'id="backupRestoreDetails"',
)
for disclosure in expected_disclosures:
    if disclosure not in HTML:
        raise SystemExit("Missing intentional progressive disclosure: " + disclosure)

for removed in ("projectLearnMore", "syncLearnMore", "modeLearnMore", "buildLearnMore"):
    if 'id="' + removed + '"' in HTML:
        raise SystemExit("Routine guidance should remain visible, not expandable: " + removed)
for visible in ("releaseLearnMore", "artifactLearnMore", "deviceLearnMore", "historyLearnMore"):
    if '<aside class="inline-guidance" id="' + visible + '"' not in HTML:
        raise SystemExit("Expected visible inline guidance: " + visible)
intentional_project_disclosures = (
    (
        'const technicalDetails=document.createElement("details");technicalDetails.className="technical-details project-technical-details";',
        '"Detected project details"',
    ),
    (
        'const metadataEditor=document.createElement("details");metadataEditor.className="project-metadata-editor";',
        '"Project metadata · manual overrides"',
    ),
)
for creation, summary in intentional_project_disclosures:
    if RUNTIME.count(creation) != 1 or summary not in RUNTIME:
        raise SystemExit("Missing intentional project-level disclosure: " + summary.strip('"'))
if RUNTIME.count('createElement("details")') != len(intentional_project_disclosures):
    raise SystemExit("Only the two named project-level disclosures may be generated dynamically; history/project list controls must remain inline.")
if 'createElement("details")' in HTML:
    raise SystemExit("Static dashboard disclosures should remain authored in the HTML.")
if 'id="operationDetailsToggle"' not in HTML or '"View output"' not in APP:
    raise SystemExit("The operation panel must expose one clear output control.")
if 'class="progress-activity operation-rail" id="operationActivity"' not in HTML:
    raise SystemExit("Contextual operations must reuse the build screen progress animation.")
if "position:fixed;z-index:950" in CSS:
    raise SystemExit("The old fixed bottom operation dock must be removed.")
if 'beginOperation("build"' in APP:
    raise SystemExit("Builds must use their native in-screen progress panel only.")
if "function mountOperationDock(" not in APP or "function buildFailure(" not in APP:
    raise SystemExit("Inline operation placement and build error routing are required.")
if 'historyLog.append(controls,pre)' not in APP or 'copyText(await loadHistoryLog())' not in APP:
    raise SystemExit("Each saved build log must have a direct Copy log action.")
if 'id="operationCopyLog"' not in HTML or "copyOperationLogs" not in APP:
    raise SystemExit("Non-build operations need a direct Copy logs action.")
if 'id="copyBranchFetchLog"' not in HTML or '$("copyBranchFetchLog").onclick' not in APP:
    raise SystemExit("Branch fetch diagnostics need a direct Copy log action.")
if 'id="copyInstallLog"' not in HTML or '$("copyInstallLog").onclick' not in APP:
    raise SystemExit("APK transfer diagnostics need a direct Copy log action.")
if 'await copyText(content);notify("Logs copied.","success");' not in APP:
    raise SystemExit("Build log copy must use the shared clipboard fallback.")
if "Operation completed successfully." in APP:
    raise SystemExit("Generic completion commentary should not repeat the Completed status.")
if 'class="stats sync-stats hidden" id="syncStats"' not in HTML:
    raise SystemExit("Source revisions and timestamps should stay out of the routine sync screen.")
if 'class="notice hidden" id="modeNote"' not in HTML or '$("modeNote").classList.toggle("hidden",executionMode==="github")' not in APP:
    raise SystemExit("Online/offline dependency guidance should be hidden for GitHub Actions.")
if 'id="branchCurrent"' in HTML:
    raise SystemExit("The active branch row should be the sole Current target indicator.")
if 'classList.toggle("hidden",status==="completed"&&purpose!=="studio-update"&&!isBackup)' not in RUNTIME:
    raise SystemExit("Completed non-backup operations should hide the duplicate task sentence.")
if 'isBackup?"Operation completed successfully":""' not in RUNTIME:
    raise SystemExit("Completed backup operations must retain their explicit completion message.")
if 'id="startBuild" type="button" disabled aria-disabled="true"' not in HTML:
    raise SystemExit("Start build must begin disabled until readiness has been established.")
if "function renderBuildAvailability()" not in RUNTIME:
    raise SystemExit("Start build must use a single central readiness decision.")
if "jdkLoading||jdkInstalling||jdkRepairing" not in RUNTIME:
    raise SystemExit("JDK detection, install and repair must block local builds.")
if "jdkLastLoadedSlug!==selectedProfileSlug" not in RUNTIME:
    raise SystemExit("The JDK inspection must belong to the currently selected project.")
if 'button.disabled=!!reason;' not in RUNTIME or '$("startBuild").disabled=' in RUNTIME:
    raise SystemExit("Only the central readiness renderer may change the Start build disabled state.")
if 'else if(purpose==="jdk-install"){host=$("jdkPanel");before=$("jdkFeedback");}' not in RUNTIME:
    raise SystemExit("JDK install progress must render inside the Java version panel.")
resume_storage = RUNTIME[RUNTIME.index("function setSelectedProject(slug)"):RUNTIME.index("function isTerminalJob(status)")]
if "sessionStorage.setItem(buildJobStorageKey(),jobId)" not in resume_storage:
    raise SystemExit("Build job IDs must remain in per-tab sessionStorage.")
if "localStorage" in resume_storage:
    raise SystemExit("Project selection and build-job pointers must not leak across tabs.")
restore_function = RUNTIME[RUNTIME.index("async function restoreBuildProgress"):RUNTIME.index("function updateJobUi")]
if 'api("/api/jobs")' in restore_function:
    raise SystemExit("Build recovery must not enumerate server-wide jobs owned by other tabs.")
if 'api("/api/jobs/"+encodeURIComponent(rememberedId))' not in restore_function or "rememberedBuildJob()" not in restore_function:
    raise SystemExit("Build recovery must fetch only the job ID remembered by this tab.")
backup_restore_function = RUNTIME[
    RUNTIME.index("async function restoreBackupProgress"):
    RUNTIME.index("let backupFolderRelative", RUNTIME.index("async function restoreBackupProgress"))
]
if 'const history=await api("/api/jobs")' not in backup_restore_function or 'filter(item=>BACKUP_ACTIONS.has(item.action)' not in backup_restore_function:
    raise SystemExit("Server-wide job discovery must remain limited to backup and restore operations.")
if 'window.addEventListener("storage"' in RUNTIME:
    raise SystemExit("Build recovery must not react to another tab's storage changes.")
if 'rememberBuildJob(started.job_id);\n   recordClientDiagnostic("build-start"' not in RUNTIME or 'showStep(4,false);' not in RUNTIME:
    raise SystemExit("An accepted build must remember its run, log the event and navigate immediately to its Build screen.")
if 'document.addEventListener("visibilitychange",()=>{recordClientDiagnostic("visibility-change"' not in RUNTIME or 'window.addEventListener("pageshow",event=>{recordClientDiagnostic("pageshow"' not in RUNTIME:
    raise SystemExit("Returning to the same tab must reconcile its remembered build and record lifecycle diagnostics.")
if "let resumeBuildCheck=null,studioReady=false;" not in RUNTIME or "if(!studioReady||document.hidden||resumeBuildCheck)return;" not in RUNTIME:
    raise SystemExit("Foreground recovery must wait until initial page restoration is complete.")
if "restoreBuildProgress()" not in RUNTIME:
    raise SystemExit("The same-tab resume handler must use the tab's remembered build ID.")
if 'const NAVIGATION_STORAGE_KEY="devconsole.navigationState.v1"' not in RUNTIME or 'sessionStorage.setItem(NAVIGATION_STORAGE_KEY' not in RUNTIME:
    raise SystemExit("Workflow and utility navigation must persist in this tab's sessionStorage.")
if 'rememberedTabNavigation()' not in RUNTIME or 'showStep(navigation.step,false,false)' not in RUNTIME:
    raise SystemExit("A restored tab must return to its own last screen instead of always opening Build.")
if "showStep(4,false)" in restore_function:
    raise SystemExit("Restoring a build ID must not redirect a tab that was on Home or another screen.")
if 'const serverReportsActive=jobData.status==="queued"||jobData.status==="running";' not in restore_function:
    raise SystemExit("Only server-reported queued/running jobs may be treated as active during recovery.")
if "await ensureUniqueBrowserTabContext()" not in RUNTIME or "BroadcastChannel" not in RUNTIME or "duplicatedTabContext" not in RUNTIME:
    raise SystemExit("Duplicated tabs must be isolated when their browser copies sessionStorage.")
if 'const active=job.status==="queued"||job.status==="running";' not in RUNTIME:
    raise SystemExit("The cancel control must reflect the actual server status rather than stale UI state.")

if "function recordClientDiagnostic(" not in RUNTIME or "async function flushClientDiagnostics(" not in RUNTIME:
    raise SystemExit("Browser lifecycle, connection and JavaScript errors must be buffered for later diagnostics upload.")
if 'path == "/api/client-diagnostics"' not in SERVER or 'def _send_diagnostics_bundle(self)' not in SERVER:
    raise SystemExit("The server must persist browser diagnostics and export a complete diagnostics bundle.")
if 'id="downloadDiagnostics"' not in HTML or 'async function downloadDiagnostics(triggerButton=$("downloadDiagnostics"))' not in RUNTIME:
    raise SystemExit("Build history must provide the diagnostics download control and its optional button-aware handler.")
if '$("downloadDiagnostics").onclick=()=>downloadDiagnostics().catch' not in RUNTIME:
    raise SystemExit("Build history diagnostics must be wired to the one-tap download handler.")
if "pendingBuildScreenRestore" not in RUNTIME or 'recordClientDiagnostic("build-screen-restored"' not in RUNTIME:
    raise SystemExit("A tab disconnected during a build must return to that build screen after reconnection.")
if 'if(restored&&lastJobPurpose==="build"&&rememberedBuildJob())' not in RUNTIME:
    raise SystemExit("A tab with a remembered build must reopen its Build screen on return, even when navigation previously pointed at Home.")
if 'async function openRunningBuild(job)' not in RUNTIME or 'openBuild.textContent="Open build"' not in RUNTIME:
    raise SystemExit("Recent Builds must offer an Open build action for running or queued builds.")
if 'BACKUP_PREFS_APPLIED_KEY' not in RUNTIME or '"backupView"' in SERVER.split('if path == "/api/studio-preferences":', 1)[1].split('self._json(200, {"preferences": {', 1)[0]:
    raise SystemExit("Backup & restore view must not hijack startup navigation and restored prefs must apply once per restore job.")

print("PASS: operation tracking, readiness gating, per-tab navigation and run recovery, duplicate-tab isolation, automatic Build navigation, contextual progress and disclosures.")
