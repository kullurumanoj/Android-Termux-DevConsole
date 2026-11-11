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

required_behaviours = (
    "function beginOperation(", "function updateOperation(", "function mountOperationDock(",
    "async function copyOperationLogs(", '$("operationCopyLog").onclick',
    "updateOperation(job,purpose)", 'pollJob(started.job_id,"studio-update")',
    'beginOperation(purpose,purpose==="import"',
    'beginOperation("install","Opening Android Package Installer for "+label',
    'pollJob(started.job_id,"install")',
    'else if(purpose==="jdk-install"){host=$("jdkPanel");before=$("jdkFeedback");}',
    'purpose==="jdk-install"?"Installing compatible JDK"',
)
for behaviour in required_behaviours:
    if behaviour not in APP:
        raise SystemExit("Missing operation progress behaviour: " + behaviour)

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
    'id="backupRestoreDetails"', 'class="backup-inventory"',
)
for disclosure in expected_disclosures:
    if disclosure not in HTML:
        raise SystemExit("Missing intentional progressive disclosure: " + disclosure)

for removed in ("projectLearnMore", "syncLearnMore", "modeLearnMore", "buildLearnMore"):
    if 'id="' + removed + '"' in HTML:
        raise SystemExit("Routine guidance should remain visible, not expandable: " + removed)
for visible in ("branchLearnMore", "releaseLearnMore", "artifactLearnMore", "deviceLearnMore", "historyLearnMore"):
    if '<aside class="inline-guidance" id="' + visible + '"' not in HTML:
        raise SystemExit("Expected visible inline guidance: " + visible)
if 'createElement("details")' in APP:
    raise SystemExit("Generated history/project accordions should use the cleaner inline controls.")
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
if 'classList.toggle("hidden",status==="completed"&&purpose!=="studio-update")' not in APP:
    raise SystemExit("Completed operations should not render a duplicate task sentence.")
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
if "localStorage.getItem(key)" not in RUNTIME or "localStorage.setItem(key,value)" not in RUNTIME:
    raise SystemExit("Project and build resume pointers must survive a fresh browser tab.")
if 'const listing=await api("/api/jobs")' not in RUNTIME:
    raise SystemExit("Build recovery must discover active jobs from the server when the tab pointer is missing.")
if 'job.profile_slug===selectedProfileSlug' not in RUNTIME:
    raise SystemExit("Active build recovery must remain scoped to the selected project.")
if '["local-build","github-build"].includes(job.action)' not in RUNTIME:
    raise SystemExit("Only local and GitHub build jobs may be auto-resumed.")
if "showStep(4,false);" not in RUNTIME:
    raise SystemExit("An accepted build and a foreground resume must navigate to the live Build step.")
if 'document.addEventListener("visibilitychange",resumeVisibleBuild)' not in RUNTIME or 'window.addEventListener("pageshow",resumeVisibleBuild)' not in RUNTIME:
    raise SystemExit("Returning to Studio must reconcile active build state.")
if 'window.addEventListener("storage",event=>' not in RUNTIME:
    raise SystemExit("Other tabs must notice a newly started build for the same project.")
print("PASS: operation tracking, readiness gating, persistent cross-tab build recovery, automatic Build navigation, contextual progress and disclosures.")
