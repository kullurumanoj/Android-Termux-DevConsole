#!/usr/bin/env python3
from datetime import datetime
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
assert (ROOT / "tools" / "artifact_validation.py").is_file(), (
    "dashboard test requires the repository's shared APK/AAB validator"
)

def run(command, cwd=None, env=None):
    return subprocess.run(command, cwd=cwd, env=env, check=True, capture_output=True, text=True)

def request(base, token, path, body=None, method=None, extra_headers=None, timeout=5):
    headers = {"X-DevConsole-Token": token}
    if extra_headers:
        headers.update(extra_headers)
    data = None
    if body is not None:
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        if not isinstance(body, bytes):
            headers["Content-Type"] = "application/json"
    req = urllib.request.Request(base + path, data=data, method=method, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as response:
        raw = response.read()
        content_type = response.headers.get("Content-Type", "")
        return raw if "text/plain" in content_type else json.loads(raw.decode("utf-8"))

def wait_job(base, token, job_id, timeout=12):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = request(base, token, "/api/jobs/" + job_id)["job"]
        if job["status"] not in ("queued", "running"):
            return job
        time.sleep(0.1)
    raise AssertionError("job did not finish: " + job_id)

def wait_for_job_artifacts(base, token, job_id, timeout=10):
    """Wait until completed-build artifact collection has published its result."""
    deadline = time.time() + timeout
    latest = None
    while time.time() < deadline:
        latest = request(base, token, "/api/jobs/" + job_id)["job"]
        if latest.get("artifacts"):
            return latest
        if latest.get("status") in ("failed", "cancelled"):
            return latest
        time.sleep(0.1)
    return latest

def accept_project_trust(base, token, profile_slug):
    """Grant the same explicit project-execution consent required by the dashboard."""
    trust_path = "/api/trust?profile=" + profile_slug
    trust = request(base, token, trust_path)
    if not trust.get("identity"):
        raise AssertionError(
            f"project {profile_slug!r} has no verifiable trust identity: {trust.get('reason', trust)}"
        )
    if not trust.get("trusted"):
        trust = request(
            base, token, "/api/trust/accept?profile=" + profile_slug,
            {"identity": trust["identity"]}, "POST",
        )
    assert trust.get("trusted") is True, (
        f"project {profile_slug!r} trust was not accepted: {trust.get('reason', trust)}"
    )
    return trust


def prepare_trusted_profile(base, token, profile_slug, branch):
    """Prepare an isolated worktree and explicitly trust its current identity."""
    sync_job_id = request(
        base, token, "/api/branches/sync?profile=" + profile_slug,
        {"branch": branch}, "POST",
    )["job_id"]
    sync_job = wait_job(base, token, sync_job_id, timeout=15)
    assert sync_job["status"] == "completed", (
        f"could not prepare {profile_slug!r} worktree for {branch!r}: {sync_job['output']}"
    )
    trust = accept_project_trust(base, token, profile_slug)
    assert trust.get("branch") == branch, (
        f"trusted branch mismatch for {profile_slug!r}: {trust.get('branch')!r}"
    )
    return trust

with tempfile.TemporaryDirectory(prefix="devconsole-dashboard-test-") as temp:
    tmp = Path(temp)
    config = tmp / "config"
    state = tmp / "state"
    profiles = config / "profiles"
    profiles.mkdir(parents=True)

    # Create a real source checkout with a remote branch to exercise worktree isolation.
    bare = tmp / "remote.git"
    source = tmp / "source"
    run(["git", "init", "--bare", "--initial-branch=main", str(bare)])
    run(["git", "clone", str(bare), str(source)])
    run(["git", "config", "user.name", "DevConsole Test"], cwd=source)
    run(["git", "config", "user.email", "devconsole-test@example.invalid"], cwd=source)
    (source / "README.md").write_text("main source checkout\n", encoding="utf-8")
    (source / "gradlew").write_text("#!/usr/bin/env sh\nexit 0\n", encoding="utf-8")
    (source / "gradlew").chmod(0o755)
    wrapper_dir = source / "gradle" / "wrapper"
    wrapper_dir.mkdir(parents=True)
    (wrapper_dir / "gradle-wrapper.properties").write_text(
        "distributionUrl=https\\://services.gradle.org/distributions/gradle-8.5.0-bin.zip\n",
        encoding="utf-8",
    )
    run(["git", "add", "."], cwd=source)
    run(["git", "commit", "-m", "Initial main"], cwd=source, env={**os.environ, "GIT_AUTHOR_DATE": "2024-01-01T00:00:00+0000", "GIT_COMMITTER_DATE": "2024-01-01T00:00:00+0000"})
    run(["git", "push", "-u", "origin", "main"], cwd=source)
    main_sha = run(["git", "rev-parse", "HEAD"], cwd=source).stdout.strip()
    run(["git", "switch", "-c", "feature/workspace-test"], cwd=source)
    (source / "README.md").write_text("feature worktree\n", encoding="utf-8")
    run(["git", "commit", "-am", "Feature branch"], cwd=source, env={**os.environ, "GIT_AUTHOR_DATE": "2024-02-01T00:00:00+0000", "GIT_COMMITTER_DATE": "2024-02-01T00:00:00+0000"})
    run(["git", "push", "-u", "origin", "feature/workspace-test"], cwd=source)
    feature_sha = run(["git", "rev-parse", "HEAD"], cwd=source).stdout.strip()
    run(["git", "switch", "main"], cwd=source)
    run(["git", "fetch", "--no-tags", "origin"], cwd=source)

    build_root = tmp / "LocalVault-termux-devconsole"
    profile = profiles / "test.conf"
    profile.write_text(
        'PROFILE_NAME="Dashboard Test"\n'
        f'PROJECT_DIR="{source}"\n'
        'REMOTE_NAME="origin"\n'
        'TARGET_BRANCH="main"\n'
        f'BUILD_WORKTREE_DIR="{build_root}"\n'
        'GRADLE_BUILD_TASKS="assembleDebug"\n'
        'GRADLE_VALIDATE_TASKS="testDebugUnitTest lintDebug"\n'
        'GRADLE_RELEASE_TASKS="assembleRelease"\n'
        'GRADLE_ARGS="--no-daemon"\n'
        'APK_RELATIVE_PATH="app/build/outputs/apk/debug/app-debug.apk"\n'
        'RELEASE_APK_RELATIVE_PATH="app/build/outputs/apk/release/app-release.apk"\n'
        'SIGNING_MODE="unsigned"\n',
        encoding="utf-8",
    )
    (config / "active-profile").write_text(str(profile), encoding="utf-8")

    # A second independent checkout/profile proves that jobs are scoped to a
    # project, not to whichever project is globally active in the terminal.
    parallel_source = tmp / "parallel-source"
    run(["git", "clone", str(bare), str(parallel_source)])
    parallel_build_root = tmp / "ParallelProject-termux-devconsole"
    parallel_profile = profiles / "parallel.conf"
    parallel_profile.write_text(
        'PROFILE_NAME="Parallel Project"\n'
        f'PROJECT_DIR="{parallel_source}"\n'
        'REMOTE_NAME="origin"\n'
        'TARGET_BRANCH="main"\n'
        f'BUILD_WORKTREE_DIR="{parallel_build_root}"\n'
        'GRADLE_BUILD_TASKS="assembleDebug"\n'
        'GRADLE_VALIDATE_TASKS="testDebugUnitTest lintDebug"\n'
        'GRADLE_RELEASE_TASKS="assembleRelease"\n'
        'GRADLE_ARGS="--no-daemon"\n'
        'APK_RELATIVE_PATH="app/build/outputs/apk/debug/app-debug.apk"\n'
        'RELEASE_APK_RELATIVE_PATH="app/build/outputs/apk/release/app-release.apk"\n'
        'SIGNING_MODE="unsigned"\n',
        encoding="utf-8",
    )

    # More isolated fixtures prove that five distinct project profiles can run concurrently.
    for extra_slug in ("parallel3", "parallel4", "parallel5", "parallel6"):
        extra_source = tmp / f"{extra_slug}-source"
        run(["git", "clone", str(bare), str(extra_source)])
        extra_profile = profiles / f"{extra_slug}.conf"
        extra_profile.write_text(
            f'PROFILE_NAME="{extra_slug.title()} Project"\n'
            f'PROJECT_DIR="{extra_source}"\n'
            'REMOTE_NAME="origin"\n'
            'TARGET_BRANCH="main"\n'
            f'BUILD_WORKTREE_DIR="{tmp / (extra_slug + "-devconsole")}"\n'
            'GRADLE_BUILD_TASKS="assembleDebug"\n'
            'GRADLE_VALIDATE_TASKS="testDebugUnitTest lintDebug"\n'
            'GRADLE_RELEASE_TASKS="assembleRelease"\n'
            'GRADLE_ARGS="--no-daemon"\n'
            'APK_RELATIVE_PATH="app/build/outputs/apk/debug/app-debug.apk"\n'
            'RELEASE_APK_RELATIVE_PATH="app/build/outputs/apk/release/app-release.apk"\n'
            'SIGNING_MODE="unsigned"\n',
            encoding="utf-8",
        )

    fake_cli = tmp / "fake-cli"
    fake_cli.write_text(
        "#!/usr/bin/env python3\n"
        "import os, shlex, sys, time, zipfile\n"
        "from pathlib import Path\n"
        "action=sys.argv[2] if len(sys.argv)>2 else ''\n"
        "data=sys.stdin.read()\n"
        "print('PROFILE_SLUG='+os.environ.get('ANDROID_DEVCONSOLE_PROFILE_SLUG','missing'), flush=True)\n"
        "if action == 'localkey': sys.exit(7 if 'FAIL_LOCALKEY' in data else 0)\n"
        "if action == 'createkey': print('CREATE_KEY_INPUTS='+str(len(data.splitlines())))\n"
        "if action == 'exportkey': print('KEY_EXPORT_ACTION')\n"
        "if action == 'selftest': print('DEVCONSOLE_SELFTEST_ACTION')\n"
        "if action == 'status': print('DASHBOARD_ACTION_OK')\n"
        "elif action == 'sync': print('STDIN_SECRET_RECEIVED' if data == 'TEST_SECRET\\n' else 'STDIN_MISMATCH')\n"
        "elif action == 'build':\n"
        " print('GRADLE_MODE='+os.environ.get('ANDROID_DEVCONSOLE_GRADLE_MODE','missing'), flush=True)\n"
        " print('TERMUX_EXEC_MODE='+os.environ.get('TERMUX_EXEC__SYSTEM_LINKER_EXEC__MODE','missing'), flush=True)\n"
        " config_root=Path(os.environ['DASHBOARD_TEST_CONFIG_ROOT'])\n"
        " profile_path=config_root/'profiles'/(os.environ['ANDROID_DEVCONSOLE_PROFILE_SLUG']+'.conf')\n"
        " build_dir=''\n"
        " for config_line in profile_path.read_text(encoding='utf-8').splitlines():\n"
        "  if config_line.startswith('BUILD_WORKTREE_DIR='):\n"
        "   build_dir=shlex.split(config_line.split('=',1)[1])[0]\n"
        "   break\n"
        " if not build_dir: raise SystemExit('test fixture could not resolve the build worktree')\n"
        " artifact=Path(build_dir)/'app/build/outputs/apk/debug/app-debug.apk'\n"
        " artifact.parent.mkdir(parents=True, exist_ok=True)\n"
        " with zipfile.ZipFile(artifact, 'w', zipfile.ZIP_STORED) as package:\n"
        "  package.writestr('AndroidManifest.xml', b'dashboard-test-binary-manifest')\n"
        "  package.writestr('classes.dex', b'dex\\n035\\x00test-fixture')\n"
        " print('BUILD_DONE')\n"
        "elif action in ('backup-local', 'backup-github', 'restore-local', 'restore-github'):\n"
        " print('BACKUP_RESTORE_JOB_STARTED', flush=True)\n"
        " if 'dashboard-cancel-test-passphrase' in data: time.sleep(20)\n"
        " print('BACKUP_RESTORE_JOB_FINISHED')\n"
        " print('ACTION_' + action.upper())\n"
        "elif action == 'validate': print('LONG_JOB_STARTED', flush=True); time.sleep(20); print('LONG_JOB_FINISHED')\n"
        "else: print('ACTION_' + action.upper())\n",
        encoding="utf-8",
    )
    fake_cli.chmod(0o755)

    # Keep artifact-download tests deterministic even when the host has a
    # partial or incompatible Android SDK installed. These stubs exercise the
    # server's validation/download contract, not real APK cryptography.
    fake_android_tools = tmp / "fake-android-tools"
    fake_android_tools.mkdir()
    fake_tool_shebang = "#!" + sys.executable + "\n"
    fake_tools = {
        "zipalign": (
            fake_tool_shebang
            + "raise SystemExit(0)\n"
        ),
        "apksigner": (
            fake_tool_shebang
            + "print('Signer #1 certificate SHA-256 digest: ' + 'a' * 64)\n"
            + "raise SystemExit(0)\n"
        ),
        "aapt": (
            fake_tool_shebang
            + "print(\"package: name='org.example.manualapp' versionCode='20401' versionName='2.4.1'\")\n"
            + "raise SystemExit(0)\n"
        ),
    }
    for tool_name, tool_source in fake_tools.items():
        tool_path = fake_android_tools / tool_name
        tool_path.write_text(tool_source, encoding="utf-8")
        tool_path.chmod(0o755)

    # Execute each shim now so a broken interpreter path or script is reported
    # here, rather than surfacing later as an opaque artifact-download 409.
    fake_tool_probes = {
        "zipalign": ["-c", "-v", "4", "fixture.apk"],
        "apksigner": ["verify", "--verbose", "--print-certs", "fixture.apk"],
        "aapt": ["dump", "badging", "fixture.apk"],
    }
    for tool_name, arguments in fake_tool_probes.items():
        probe = subprocess.run(
            [str(fake_android_tools / tool_name), *arguments],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=5, check=False,
        )
        assert probe.returncode == 0, (
            f"fake Android validator tool {tool_name!r} could not execute: "
            f"{probe.stderr or probe.stdout}"
        )
        if tool_name == "apksigner":
            assert "certificate SHA-256 digest" in probe.stdout
        elif tool_name == "aapt":
            assert "org.example.manualapp" in probe.stdout

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    termux_home = tmp / "termux-home"
    termux_home.mkdir()
    server_env = {
        **os.environ,
        "HOME": str(termux_home),
        "DASHBOARD_TEST_CONFIG_ROOT": str(config),
        "PATH": str(fake_android_tools) + os.pathsep + os.environ.get("PATH", ""),
    }
    server = subprocess.Popen(
        [sys.executable, str(ROOT / "web" / "server.py"), "--cli", str(fake_cli),
         "--config-root", str(config), "--state-root", str(state), "--host", "127.0.0.1", "--port", str(port)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=server_env,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(50):
            try:
                health = urllib.request.urlopen(base + "/api/health", timeout=1)
                assert health.status == 200
                health_payload = json.loads(health.read().decode("utf-8"))
                assert health_payload["api_version"] == 3
                assert "pid" not in health_payload and "uptime_seconds" not in health_payload
                assert {
                    "project_profile_removal", "configurable_project_concurrency",
                    "jdk_manager_self_repair", "termux_jdk_auto_install",
                    "operation_scoped_locking", "queued_job_admission",
                    "client_diagnostics", "diagnostics_bundle",
                    "remembered_local_signing_credentials", "server_supervision_diagnostics",
                    "detached_job_runner", "detached_gradle_process_tracking",
                    "safe_server_auto_recovery", "android_memory_pressure_diagnostics",
                    "prebuild_validation",
                }.issubset(set(health_payload["capabilities"]))
                break
            except Exception:
                time.sleep(0.1)
        else:
            raise AssertionError("dashboard server did not start")

        with urllib.request.urlopen(base + "/", timeout=2) as response:
            html = response.read().decode("utf-8")
            dashboard_csp = response.headers.get("Content-Security-Policy", "")
            assert response.headers.get("Cache-Control") == "no-store"
            assert response.headers.get("X-Frame-Options") == "DENY"
            assert response.headers.get("Cross-Origin-Resource-Policy") == "same-origin"
        cross_site = urllib.request.Request(base + "/", headers={"Sec-Fetch-Site": "cross-site"})
        with urllib.request.urlopen(cross_site, timeout=2) as response:
            assert response.status == 200
            assert "__DEVCONSOLE_TOKEN__" not in response.read().decode("utf-8")
        with urllib.request.urlopen(base + "/studio.css", timeout=2) as response:
            studio_css = response.read().decode("utf-8")
            assert response.headers.get("Content-Type", "").startswith("text/css")
            assert response.headers.get("Cache-Control") == "no-cache"
        with urllib.request.urlopen(base + "/studio.js", timeout=2) as response:
            studio_js = response.read().decode("utf-8")
            assert response.headers.get("Content-Type", "").startswith("application/javascript")
            assert response.headers.get("Cache-Control") == "no-cache"
        with urllib.request.urlopen(base + "/offline.html", timeout=2) as response:
            offline_html = response.read().decode("utf-8")
            offline_csp = response.headers.get("Content-Security-Policy", "")
            assert "DevConsole is not running" in offline_html
            assert "android-devconsole --web" in offline_html
        with urllib.request.urlopen(base + "/sw.js", timeout=2) as response:
            service_worker = response.read().decode("utf-8")
            assert "offline.html" in service_worker
            assert "manifest.webmanifest" in service_worker and "app-icon.svg" in service_worker
            assert response.headers.get("Service-Worker-Allowed") == "/"
        with urllib.request.urlopen(base + "/manifest.webmanifest", timeout=2) as response:
            manifest = json.loads(response.read().decode("utf-8"))
            assert response.headers.get("Content-Type", "").startswith("application/manifest+json")
            assert manifest["name"] == "DevConsole Studio" and manifest["start_url"] == "/"
            assert "orientation" not in manifest
        with urllib.request.urlopen(base + "/app-icon.svg", timeout=2) as response:
            icon = response.read().decode("utf-8")
            assert "<svg" in icon and "</svg>" in icon
        marker = 'name="devconsole-token" content="'
        token = html.split(marker, 1)[1].split('"', 1)[0]
        trust_status = request(base, token, "/api/trust?profile=test")
        assert isinstance(trust_status.get("trusted"), bool), "project trust route must resolve its selected profile"
        dashboard_nonce = dashboard_csp.split("nonce-", 1)[1].split("'", 1)[0]
        offline_nonce = offline_csp.split("nonce-", 1)[1].split("'", 1)[0]
        assert dashboard_nonce and f"nonce-{dashboard_nonce}" in dashboard_csp
        assert '<link rel="stylesheet" href="/studio.css">' in html
        assert '<script src="/studio.js" defer></script>' in html
        assert "<style" not in html and "<script nonce=" not in html
        assert "function renderMode()" in studio_js
        assert 'id="backupRestoreDetails"' in html
        assert '$("backupRestoreDetails").open=true' in studio_js
        assert "--dc-accent:#087b65" in studio_css and ".backup-flow-card" in studio_css
        assert offline_nonce and f'<style nonce="{offline_nonce}">' in offline_html
        html += "\n" + studio_js + "\n" + studio_css
        for policy in (dashboard_csp, offline_csp):
            assert "unsafe-inline" not in policy and "frame-ancestors 'none'" in policy
            assert "script-src-attr 'none'" in policy and "style-src-attr 'none'" in policy
        assert token and "__DEVCONSOLE_TOKEN__" not in html

        client_events = {
            "client_id": "test-browser-tab",
            "events": [{
                "at": "2026-11-12T09:00:00.000Z", "event": "api-connection-lost",
                "detail": "Failed to fetch", "online": True, "visibility": "visible",
                "view": "workflow", "step": 4, "profile": "test", "job_id": "",
            }],
        }
        accepted = request(base, token, "/api/client-diagnostics", client_events, "POST")
        assert accepted["accepted"] == 1
        client_log = state / "logs" / "dashboard-client.log"
        assert client_log.is_file() and "api-connection-lost" in client_log.read_text(encoding="utf-8")
        assert client_log.stat().st_mode & 0o777 == 0o600
        lifecycle_log = state / "logs" / "dashboard-lifecycle.log"
        lifecycle_log.write_text('{"event":"server_exited","cause":"terminated_by_signal","signal_name":"SIGKILL"}\n', encoding="utf-8")
        lifecycle_state = state / "dashboard-supervisor-state.json"
        lifecycle_state.write_text(json.dumps({"status": "server_exited", "health_state": "degraded", "server_exit_signal": "SIGKILL"}), encoding="utf-8")
        runner_dir = state / "job-runners"
        runner_dir.mkdir(parents=True, exist_ok=True)
        (runner_dir / "12345678-1234-1234-1234-123456789abc.json").write_text(json.dumps({
            "job_id": "12345678-1234-1234-1234-123456789abc",
            "status": "running", "runner_pid": 1234, "child_pid": 1235,
            "process_group_id": 1234, "gradle_pids": [1235],
            "process_tree": [{"pid": 1235, "name": "java", "role": "gradle"}],
        }), encoding="utf-8")
        diagnostics_req = urllib.request.Request(base + "/api/diagnostics", headers={"X-DevConsole-Token": token})
        with urllib.request.urlopen(diagnostics_req, timeout=5) as diagnostics_response:
            assert diagnostics_response.headers.get("Content-Type", "").startswith("application/zip")
            diagnostics_archive = zipfile.ZipFile(io.BytesIO(diagnostics_response.read()))
        diagnostic_names = set(diagnostics_archive.namelist())
        assert "diagnostics.json" in diagnostic_names
        assert "logs/dashboard-runtime.log" in diagnostic_names
        assert "logs/dashboard-client.log" in diagnostic_names
        assert "logs/dashboard-lifecycle.log" in diagnostic_names
        assert "server_exited" in diagnostics_archive.read("logs/dashboard-lifecycle.log").decode("utf-8")
        diagnostics_metadata = json.loads(diagnostics_archive.read("diagnostics.json").decode("utf-8"))
        assert "job-runners/index.json" in diagnostic_names
        runner_states = json.loads(diagnostics_archive.read("job-runners/index.json").decode("utf-8"))
        assert runner_states[0]["gradle_pids"] == [1235]
        assert diagnostics_metadata["job_runner_states"][0]["process_group_id"] == 1234
        assert diagnostics_metadata["server_supervision"]["status"] == "server_exited"
        assert diagnostics_metadata["server_supervision"]["server_exit_signal"] == "SIGKILL"
        assert "api-connection-lost" in diagnostics_archive.read("logs/dashboard-client.log").decode("utf-8")
        assert "DevConsole Studio" in html and 'id="branchSelect"' in html
        assert 'id="updateBranch"' in html and 'aria-label="DevConsole source branch"' in html
        assert 'id="studioUpdates"' in html and 'id="updateBranchMenu"' in html
        assert 'function branchUpdatedLabel(value)' in html and 'id="updateBranchMeta"' in html
        assert 'id="syncTimestamp"' in html and 'function renderSyncTimestamp()' in html
        assert 'async function refreshUpdateBranchList(preserveSelection=true)' in html
        assert 'const studioVisible=n===1' in html and '$("studioUpdates").setAttribute("aria-hidden",studioVisible?"false":"true")' in html
        assert '$("studioUpdates").classList.add("hidden")' in html
        assert '"/api/update-branches"' in html and '"/api/update-check?branch="+encodeURIComponent(selectedBranch)' in html
        assert 'postWithQueue("/api/update",{branch:target,commit_sha:updateCommit},"DevConsole update")' in html
        assert ".style.color" not in html and ".style.minWidth" not in html
        assert 'id="deviceSetupCard"' in html and 'id="enableTermuxFileSharing"' in html
        assert 'id="jdkPanel"' in html and 'id="jdkSelection"' in html
        assert '<summary>Compatibility details</summary>' in html and 'class="technical-disclosure jdk-technical"' in html
        assert 'id="studioUpdates"' in html and '<details class="update-controls">' in html
        assert 'id="removeProject"' in html and 'class="project-management-details"' in html
        assert 'id="backupCreateDetails"' in html and 'id="backupRestoreDetails"' in html
        assert 'id="backupSnapshotManager"' in html and 'id="backupSnapshotList"' in html
        assert 'id="backupDestinationPath"' in html and 'id="backupRestorePassphrase"' in html
        assert '--dc-accent:#087b65' in html and '.backup-flow-card' in html
        assert '$("jdkPanel").classList.toggle("hidden",executionMode==="github")' in html
        assert '$("stepper").style.setProperty("--step-progress"' in html
        assert 'async function loadJdkSettings(force=false)' in html
        assert 'async function saveJdkPreference()' in html
        assert 'id="releaseSigningPanel"' in html and 'id="configureReleaseKey"' in html
        assert 'id="newReleaseKeyOptions"' in html and 'id="newReleaseStorePasswordConfirm"' in html
        assert 'id="saveReleaseKeyToDevice"' in html and 'id="runDevConsoleTests"' in html
        assert 'id="projectValidationOption"' in html and 'id="runProjectValidation"' in html
        assert 'id="githubReleaseBranchOverrideOption"' in html and 'id="allowNonReleaseRef"' in html
        assert 'allow_non_release_ref:allowNonReleaseRef' in html
        assert 'allow_override=payload.get("allow_non_release_ref") is True' in (ROOT / "web" / "server.py").read_text(encoding="utf-8")
        assert 'async function createNewReleaseKeystore()' in html
        assert 'await startAction("selftest",[],"Self-check"' in html
        assert '!["studio-update","selftest","backup"].includes(purpose)' in html
        assert 'id="installFeedback"' in html and 'id="installLog"' in html
        assert 'id="debugCopyHint"' in html and 'id="releaseCopyHint"' in html
        assert 'function renderArtifactActions()' in html
        assert 'function setInstallFeedbackTone(tone)' in html
        assert '.pill.status-success' in html and '.pill.status-danger' in html
        assert 'id="copyDebug"' in html and 'id="copyRelease"' in html
        assert 'async function copyApk(kind)' in html
        assert '--accent:var(--dc-accent)' in html and 'id="i-terminal"' in html
        assert 'id="historyList"' in html and 'async function loadHistory()' in html
        assert 'function confirmAction' in html and 'function notify' in html
        assert 'pollJob(started.job_id,"install")' in html
        assert 'id="signingMode"' not in html and 'id="keystoreFile"' not in html
        assert 'navigator.serviceWorker.register("/sw.js"' in html
        assert 'sessionStorage.getItem(buildJobStorageKey())' in html
        assert 'return await pollJob(started.job_id,purpose)' in html
        assert 'return await pollJob(activeJob,purpose)' not in html
        assert 'if(error.status===404)' in html
        assert 'last_commit_at' in html and 'Number(b.last_commit_at||0)-Number(a.last_commit_at||0)' in html
        assert 'branchSelectionManual' in html and 'branches[0]?.name||""' in html
        assert 'new Intl.DateTimeFormat(undefined,{dateStyle:"medium",timeStyle:"medium"}).format(date)' in html
        assert 'node.dateTime=date.toISOString()' in html
        assert 'node.title="Last synced "+date.toLocaleString()' in html
        assert '"--prune","--no-tags"' in (ROOT / "web" / "server.py").read_text(encoding="utf-8")
        assert '%(upstream:track)' in (ROOT / "web" / "server.py").read_text(encoding="utf-8")
        assert 'id="projectLearnMore"' not in html and 'id="buildLearnMore"' not in html
        assert "Open DevConsole in separate browser tabs" not in html
        assert 'class="stats sync-stats hidden" id="syncStats"' in html
        assert 'class="notice hidden" id="modeNote"' in html
        assert '$("modeNote").classList.toggle("hidden",executionMode==="github")' in html
        assert 'function enhanceAllSelects(){document.querySelectorAll("select")' in html
        assert 'id="operationDetailsToggle"' in html and 'class="btn ghost small hidden" id="operationDetailsToggle"' in html
        assert 'id="operationCopyLog"' in html and 'class="operation-log-head"' in html
        assert 'id="operationDismiss" type="button" aria-label="Dismiss operation notice"' in html
        assert 'function hasInlineOperationDiagnostics(purpose)' in html
        assert '["branch-fetch","install","copy"].includes(String(purpose||""))' in html
        assert 'function shouldHideTerminalOperation(purpose,status)' in html
        assert 'd.classList.toggle("hidden",shouldHideTerminalOperation(purpose,status)||dismissed)' in html
        assert 'const canInspectOutput=!!hasOutput&&!inlineDiagnostics' in html
        assert 'function closeProjectActionMenu(restoreFocus=false)' in html
        assert 'closeProjectActionMenu(true)' in html
        assert 'projectActions&&projectActions.open&&!projectActions.contains(event.target)' in html
        assert 'workspaceRefreshInProgress=true' in html
        assert 'button.setAttribute("aria-busy","true")' in html
        assert 'safeGitHubRunUrl(value)' in html
        assert '$("operationDismiss").classList.toggle("hidden",!canDismiss||inlineDiagnostics)' in html
        assert 'themeSelect.addEventListener("change",()=>applyTheme(themeSelect.value,true))' in html
        assert '.theme-control .studio-select-trigger' in html
        assert 'const themeLabel=select.closest(".theme-control")' in html
        assert 'document.body.append(picker.menu)' in html
        assert '!active.menu.contains(event.target)' in html
        assert 'picker.menu.parentNode!==picker.wrapper' in html
        assert all(f'id="step{number}"' in html for number in range(1, 6))
        assert 'id="step6"' not in html and 'id="viewResult"' in html
        assert 'data-back="3" id="back4"' in html
        assert 'id="continue5"' not in html
        assert 'data-step="4"' in html and 'data-step="5"' in html
        assert 'const workflowPosition=n;' in html
        assert 'const ready=lastBuildStatus==="completed"&&!!record' in html
        assert 'record.label===item.label' in html
        assert 'lastBuildArtifacts=Array.isArray(job.artifacts)?job.artifacts.slice():[]' in html
        assert 'class="artifact-path-detail hidden" id="debugArtifactDetails"' in html
        assert 'class="artifact-path-detail hidden" id="releaseArtifactDetails"' in html
        assert 'class="artifact-path-detail hidden" id="aabArtifactDetails"' in html
        assert 'id="aabArtifactCard"' in html and 'id="downloadAab"' in html
        assert 'async function downloadCurrentArtifact(label,button)' in html
        assert 'fetch("/api/history/"+encodeURIComponent(lastBuildJobId)+"/artifacts/"+index' in html
        assert 'id="githubResultCard"' in html and 'id="githubResultUrl"' in html
        assert 'return readyCount;' in html
        assert 'theme-select-picker' not in html and 'theme-menu-open' not in html
        assert "Operation completed successfully." not in html
        assert "devconsole.selectedProjectSlug" in html and "function buildJobStorageKey()" in html
        assert '<aside class="inline-guidance" id="historyLearnMore">' in html
        assert 'id="updateBranch"' in html and 'aria-label="DevConsole source branch"' in html
        assert '"/api/update-branches"' in html and '"/api/update-check?branch="+encodeURIComponent(selectedBranch)' in html
        assert 'postWithQueue("/api/update",{branch:target,commit_sha:updateCommit},"DevConsole update")' in html
        assert 'id="removeProject"' in html
        assert '$("profileSelect").addEventListener("change"' in html
        assert 'projectSelectionPromise&&projectSelectionSlug===slug' in html
        assert 'if(expectedSlug!==selectedProfileSlug)return profile;' in html
        assert 'profile.slug!==slug' in html
        assert 'async function removeSelectedProject()' in html
        assert 'Your project files, keystores, APKs and build history stay on your phone.' in html
        assert 'if path=="/api/projects/remove":' in (ROOT / "web" / "server.py").read_text(encoding="utf-8")
        assert 'if path=="/api/jdk":' in (ROOT / "web" / "server.py").read_text(encoding="utf-8")
        assert 'if path=="/api/profile/jdk":' in (ROOT / "web" / "server.py").read_text(encoding="utf-8")
        server_source = (ROOT / "web" / "server.py").read_text(encoding="utf-8")
        launcher_source = (ROOT / "bin" / "android-devconsole").read_text(encoding="utf-8")
        assert '"operation_scoped_locking"' in server_source and '"queued_job_admission"' in server_source
        assert '"shared_storage_backup_locations"' in launcher_source
        assert 'if path=="/api/jdk/repair":' in server_source
        assert 'if path=="/api/jdk/install":' in server_source
        assert 'id="repairJdkManager"' in html and 'id="installCompatibleJdk"' in html
        assert 'async function repairJdkManager()' in html and 'async function installCompatibleJdk()' in html
        assert 'class="card jdk-panel"' in html and 'class="jdk-settings-grid"' in html
        assert 'class="jdk-details"' in html and 'class="jdk-actions"' in html
        assert '.jdk-heading{display:flex;align-items:flex-start;justify-content:space-between' in html
        assert '.jdk-actions{display:flex;align-items:stretch;gap:9px;flex-wrap:wrap;margin:0}' in html
        assert '@media(max-width:560px){' in html and '.jdk-actions{display:grid;grid-template-columns:minmax(0,1fr)}' in html
        assert 'jdkPanel").classList.toggle("jdk-manual"' in html
        assert 'backup-local' in server_source and 'restore-github' in server_source
        assert 'id="backupView"' in html and 'id="openBackupTools"' in html
        assert 'id="backupGithubButton"' in html and 'id="restoreGithubButton"' in html
        assert 'id="backupDestinationPath"' in html and 'id="chooseBackupFolder"' in html
        assert 'id="chooseRestoreFolder"' in html and 'id="backupLocalPath"' in html
        assert 'id="backupFolderDialog"' in html and 'async function loadBackupFolder(relativePath="")' in html
        assert 'openBackupFolderPicker("backupLocalPath")' in html
        assert 'id="backupDestinationPath"' in html and 'id="backupDefaultFolder"' in html
        assert 'inputs=[passphrase,backupDestination,createPortableStudioPreferences()]' in html and 'inputs=[repoName,passphrase,backupDestination,createPortableStudioPreferences()]' in html
        assert 'if path=="/api/backup/locations":' in server_source
        assert 'def _backup_shared_directory(relative_path: str = "")' in server_source
        assert 'def backup_root(destination: str | Path | None = None)' in (ROOT / "tools" / "termux_backup.py").read_text(encoding="utf-8")
        assert '"/api/backup/locations?path="+encodeURIComponent(relativePath)' in html
        assert 'if path=="/api/backup/locations":' in server_source
        assert 'def _backup_shared_directory(relative_path: str = "")' in server_source
        assert 'backup_args=(backup local --passphrase-stdin --studio-preferences-stdin)' in launcher_source
        assert 'backup_args=(backup github --repo "$repo" --passphrase-stdin --studio-preferences-stdin)' in launcher_source
        assert launcher_source.count('[[ -n "$destination" ]] && backup_args+=(--path "$destination")') == 2
        assert 'async function submitBackupAction' in html
        assert 'restore github [--repo owner/name] [--tag tag]' in launcher_source
        assert 'backup|restore|doctor)' in launcher_source
        assert 'dashboard_api_compatible() {' in launcher_source
        assert 'dashboard_api_compatible "$url"' in launcher_source
        assert "complete dashboard API and UI assets" in launcher_source
        assert '("/studio.css", "text/css")' in launcher_source
        assert '("/studio.js", "application/javascript")' in launcher_source
        assert "Required dashboard asset is missing or empty" in launcher_source
        assert 'id="utilityModeBar"' in html and 'WORKSPACE' in html
        assert 'id="toolsHeaderBack"' in html and 'function setAppView(view)' in html
        assert 'data-app-view="tools"' in html and 'Back to build workflow' in html
        assert '#projectSummary .card-copy' in html and 'overflow-wrap:anywhere' in html

        assert 'async function restoreBuildProgress()' in html
        assert 'id="maxConcurrentJobs"' in html and 'id="saveConcurrencySettings"' in html
        assert 'async function loadConcurrencySettings()' in html
        assert 'async function saveConcurrencySettings()' in html
        assert 'async function postWithQueue(path,payload,label)' in html
        assert 'queue_when_busy:true' in html
        restore_start = html.index('async function restoreBuildProgress()')
        restore_end = html.index('function updateJobUi(job,purpose)', restore_start)
        restore_logic = html[restore_start:restore_end]
        assert 'const rememberedId=rememberedBuildJob();' in restore_logic
        assert 'if(!rememberedId)return false;' in restore_logic
        assert 'api("/api/jobs")' not in restore_logic
        assert 'if(!jobDone||!isTerminalJob(lastBuildStatus))return' in html
        assert '$("viewResult").disabled=true;$("viewResult").textContent="Build running…"' in html
        invalid_update_check = request(base, token, "/api/update-check?branch=../../outside")
        assert invalid_update_check["ok"] is False
        assert "valid DevConsole source branch" in invalid_update_check["error"]
        try:
            request(base, token, "/api/update", {
                "branch": "../../outside", "commit_sha": "a" * 40
            }, "POST")
            raise AssertionError("invalid DevConsole source branch was accepted for update")
        except urllib.error.HTTPError as exc:
            assert exc.code == 400

        concurrency = request(base, token, "/api/settings")
        assert concurrency["max_concurrent_project_jobs"] == 5
        assert concurrency["default_max_concurrent_project_jobs"] == 5
        assert concurrency["minimum_max_concurrent_project_jobs"] == 1
        assert concurrency["maximum_max_concurrent_project_jobs"] == 10
        assert concurrency["active_project_jobs"] == 0
        configured = request(base, token, "/api/settings/concurrency", {
            "max_concurrent_project_jobs": 7
        }, "POST")
        assert configured["max_concurrent_project_jobs"] == 7
        assert json.loads((state / "settings.json").read_text(encoding="utf-8"))["max_concurrent_project_jobs"] == 7
        assert (state / "settings.json").stat().st_mode & 0o777 == 0o600
        assert request(base, token, "/api/settings")["max_concurrent_project_jobs"] == 7
        for invalid_limit in (0, 11, True, "5"):
            try:
                request(base, token, "/api/settings/concurrency", {
                    "max_concurrent_project_jobs": invalid_limit
                }, "POST")
                raise AssertionError(f"invalid concurrency limit was accepted: {invalid_limit!r}")
            except urllib.error.HTTPError as exc:
                assert exc.code == 400
        request(base, token, "/api/settings/concurrency", {
            "max_concurrent_project_jobs": 5
        }, "POST")

        readiness = request(base, token, "/api/device-readiness")
        assert readiness["allow_external_apps"] is False
        # Device capabilities vary; a real Termux install may provide termux-open.
        assert isinstance(readiness["termux_open_available"], bool)
        assert set(readiness) == {
            "termux_open_available", "termux_reload_available", "allow_external_apps",
            "downloads_ready", "java_available", "keytool_available", "git_available", "ssh_available", "gh_available",
        }
        assert readiness["downloads_ready"] is False
        file_sharing_job = request(base, token, "/api/action", {
            "action": "fileshare", "inputs": [], "confirmed": True
        }, "POST")["job_id"]
        file_sharing_result = wait_job(base, token, file_sharing_job)
        assert file_sharing_result["status"] == "completed"
        assert "ACTION_FILESHARE" in file_sharing_result["output"]
        initial_profile = request(base, token, "/api/state")["profile"]
        assert initial_profile["jdk_selection"] == "auto" and initial_profile["jdk_home"] == ""
        assert initial_profile["local_keystore_configured"] is False
        assert initial_profile["local_keystore_alias"] == ""
        parallel_state = request(base, token, "/api/state?profile=parallel")["profile"]
        assert parallel_state["slug"] == "parallel"
        assert parallel_state["project_dir"] == str(parallel_source)
        assert parallel_state["project_dir"] != initial_profile["project_dir"]
        assert (config / "active-profile").read_text(encoding="utf-8") == str(profile)

        # The API requires the per-server token.
        req = urllib.request.Request(base + "/api/state", headers={"X-DevConsole-Token": "wrong"})
        try:
            urllib.request.urlopen(req, timeout=2)
            raise AssertionError("unauthorized API call was accepted")
        except urllib.error.HTTPError as exc:
            assert exc.code == 403

        # Existing dashboard CLI actions still use stdin for sensitive inputs.
        job_id = request(base, token, "/api/action", {"action": "status", "inputs": [], "confirmed": True}, "POST")["job_id"]
        job = wait_job(base, token, job_id)
        assert job["status"] == "completed" and "DASHBOARD_ACTION_OK" in job["output"]
        assert "PROFILE_SLUG=test" in job["output"]

        secret = "TEST_SECRET"
        job_id = request(base, token, "/api/action", {"action": "sync", "inputs": [secret], "confirmed": True}, "POST")["job_id"]
        job = wait_job(base, token, job_id)
        assert job["status"] == "completed" and "STDIN_SECRET_RECEIVED" in job["output"]
        assert secret not in job["output"] and secret not in Path(job["log_file"]).read_text(encoding="utf-8")

        # All four backup/restore actions are cancellable through the same job endpoint.
        backup_passphrase = "dashboard-cancel-test-passphrase"
        backup_preferences = json.dumps({"version": 1})
        cancellable_backup_actions = (
            ("backup-local", [backup_passphrase, "", backup_preferences]),
            ("backup-github", ["owner/private-backups", backup_passphrase, "", backup_preferences]),
            ("restore-local", ["TermuxPortable/snapshot.tar.gz.gpg", backup_passphrase]),
            ("restore-github", ["owner/private-backups", "", backup_passphrase]),
        )
        for action, inputs in cancellable_backup_actions:
            cancel_job_id = request(base, token, "/api/action", {
                "action": action, "inputs": inputs, "confirmed": True,
            }, "POST")["job_id"]
            deadline = time.time() + 5
            while time.time() < deadline:
                active_job = request(base, token, "/api/jobs/" + cancel_job_id)["job"]
                if active_job["status"] == "running" and "BACKUP_RESTORE_JOB_STARTED" in active_job["output"]:
                    break
                time.sleep(0.1)
            else:
                raise AssertionError(action + " did not reach its running state")
            cancel_response = request(base, token, "/api/jobs/" + cancel_job_id + "/cancel", {}, "POST")
            assert cancel_response["cancel_requested"] is True
            cancelled_job = wait_job(base, token, cancel_job_id, timeout=8)
            assert cancelled_job["status"] == "cancelled", action + " did not cancel"
            assert cancelled_job["cancel_requested"] is True
            assert "BACKUP_RESTORE_JOB_STARTED" in cancelled_job["output"]

        # New signing-key operations require explicit confirmation and keep credentials out of logs.
        for payload in (
            {"action": "createkey", "inputs": ["~/keys/test.jks", "test-alias", "3650", "DevConsole", "Test", "QA", "Disposable Fixture", "Hyderabad", "Telangana", "IN", "create-store-secret", "create-key-secret"]},
            {"action": "exportkey", "inputs": []},
        ):
            try:
                request(base, token, "/api/action", payload, "POST")
                raise AssertionError("signing-key action was accepted without explicit confirmation")
            except urllib.error.HTTPError as exc:
                assert exc.code == 400
        try:
            request(base, token, "/api/action", {
                "action": "createkey", "inputs": ["~/keys/invalid.jks", "invalid alias!", "3650", "DevConsole", "Test", "", "", "", "", "IN", "long-password", "long-password"],
                "confirmed": True,
            }, "POST")
            raise AssertionError("invalid signing-key alias was accepted")
        except urllib.error.HTTPError as exc:
            assert exc.code == 400
        create_job_id = request(base, token, "/api/action", {
            "action": "createkey",
            "inputs": ["~/keys/test.jks", "test-alias", "3650", "DevConsole", "Test", "QA", "Disposable Fixture", "Hyderabad", "Telangana", "IN", "create-store-secret", "create-key-secret"],
            "confirmed": True,
        }, "POST")["job_id"]
        create_job = wait_job(base, token, create_job_id)
        assert create_job["status"] == "completed" and "CREATE_KEY_INPUTS=12" in create_job["output"]
        create_log = Path(create_job["log_file"]).read_text(encoding="utf-8")
        assert "create-store-secret" not in create_log and "create-key-secret" not in create_log
        try:
            request(base, token, "/api/action", {
                "action": "createkey",
                "inputs": ["~/keys/test.jks", "test-alias", "3650", "DevConsole", "Test", "QA", "Disposable Fixture", "Hyderabad", "Telangana", "IN", "create-store-secret", "create-key-secret", "unexpected"],
                "confirmed": True,
            }, "POST")
            raise AssertionError("unrecognized key replacement flag was accepted")
        except urllib.error.HTTPError as exc:
            assert exc.code == 400
        replace_job_id = request(base, token, "/api/action", {
            "action": "createkey",
            "inputs": ["~/keys/test-replacement.jks", "test-alias", "3650", "DevConsole", "Test", "QA", "Disposable Fixture", "Hyderabad", "Telangana", "IN", "replace-store-secret", "replace-key-secret", "replace"],
            "confirmed": True,
        }, "POST")["job_id"]
        replace_job = wait_job(base, token, replace_job_id)
        assert replace_job["status"] == "completed" and "CREATE_KEY_INPUTS=13" in replace_job["output"]
        replace_log = Path(replace_job["log_file"]).read_text(encoding="utf-8")
        assert "replace-store-secret" not in replace_log and "replace-key-secret" not in replace_log
        export_job_id = request(base, token, "/api/action", {
            "action": "exportkey", "inputs": [], "confirmed": True,
        }, "POST")["job_id"]
        export_job = wait_job(base, token, export_job_id)
        assert export_job["status"] == "completed" and "KEY_EXPORT_ACTION" in export_job["output"]
        selftest_job_id = request(base, token, "/api/action", {
            "action": "selftest", "inputs": [], "confirmed": True,
        }, "POST")["job_id"]
        selftest_job = wait_job(base, token, selftest_job_id)
        assert selftest_job["status"] == "completed" and "DEVCONSOLE_SELFTEST_ACTION" in selftest_job["output"]

        # Branches are listed from remote-tracking refs, without switching the source checkout.
        branch_data = request(base, token, "/api/branches")
        names = {item["name"] for item in branch_data["branches"]}
        assert "main" in names and "feature/workspace-test" in names
        branch_rows = branch_data["branches"]
        commit_dates = [item["last_commit_at"] for item in branch_rows]
        assert commit_dates == sorted(commit_dates, reverse=True)
        assert next(i for i, item in enumerate(branch_rows) if item["name"] == "feature/workspace-test") < next(
            i for i, item in enumerate(branch_rows) if item["name"] == "main"
        )
        assert branch_data["current_branch"] == "main"
        try:
            request(base, token, "/api/branches/sync", {"branch": "../../outside"}, "POST")
            raise AssertionError("invalid branch name was accepted")
        except urllib.error.HTTPError as exc:
            assert exc.code == 400

        # Sync prepares a detached worktree at the requested branch and persists its profile path.
        job_id = request(base, token, "/api/branches/sync", {"branch": "feature/workspace-test"}, "POST")["job_id"]
        job = wait_job(base, token, job_id, timeout=15)
        assert job["status"] == "completed", job["output"]
        profile_state = request(base, token, "/api/state")["profile"]
        assert profile_state["branch"] == "feature/workspace-test"
        assert profile_state["build_head"] == feature_sha
        assert profile_state["last_sync_branch"] == "feature/workspace-test"

        # The project JDK endpoint resolves against the isolated worktree and persists only this profile.
        jdk_state = request(base, token, "/api/jdk", timeout=90)
        assert jdk_state["project"]["gradle_version"] == "8.5.0"
        repaired_jdk_state = request(base, token, "/api/jdk/repair", {}, "POST", timeout=90)
        assert repaired_jdk_state["project"]["gradle_version"] == "8.5.0"
        metadata_saved = request(base, token, "/api/profile/metadata", {
            "package": "org.example.manualapp", "version_name": "2.4.1",
            "version_code": "20401", "flavor": "free", "build_type": "release",
        }, "POST")
        assert metadata_saved["saved"]
        manual_metadata = request(base, token, "/api/state")["profile"]
        assert manual_metadata["package"] == "org.example.manualapp"
        assert manual_metadata["package_confidence"] == "user-verified"
        assert manual_metadata["version_name"] == "2.4.1"
        assert manual_metadata["version_code"] == "20401"
        assert manual_metadata["flavor"] == "free"
        assert manual_metadata["build_type"] == "release"
        assert manual_metadata["version_name_source"] == "user-verified manual override"
        for invalid in (
            {"package": "com..bad", "version_name": "", "version_code": "", "flavor": "", "build_type": ""},
            {"package": "org.example.app", "version_name": "", "version_code": "-1", "flavor": "", "build_type": ""},
            {"package": "org.example.app", "version_name": "", "version_code": "", "flavor": "../escape", "build_type": ""},
        ):
            try:
                request(base, token, "/api/profile/metadata", invalid, "POST")
            except urllib.error.HTTPError as error:
                assert error.code == 400
            else:
                raise AssertionError("invalid manual metadata was accepted")
        saved_jdk = request(base, token, "/api/profile/jdk", {"selection": "auto", "jdk_home": ""}, "POST", timeout=90)
        assert saved_jdk["saved"] is True and saved_jdk["selection"] == "auto"
        profile_state = request(base, token, "/api/state")["profile"]
        assert profile_state["jdk_selection"] == "auto" and profile_state["jdk_home"] == ""
        parallel_state = request(base, token, "/api/state?profile=parallel")["profile"]
        assert parallel_state["jdk_selection"] == "auto" and parallel_state["jdk_home"] == ""
        parsed_sync_at = datetime.fromisoformat(profile_state["last_sync_at"])
        assert parsed_sync_at.tzinfo is not None and profile_state["last_sync_at"].endswith("+00:00"), profile_state["last_sync_at"]
        assert Path(profile_state["build_dir"]).is_dir()
        debug_artifact = Path(profile_state["build_dir"]) / "app/build/outputs/apk/debug/app-debug.apk"
        assert not debug_artifact.exists(), (
            "artifact provenance fixture must start without a pre-existing APK"
        )
        assert run(["git", "branch", "--show-current"], cwd=source).stdout.strip() == "main"
        assert run(["git", "rev-parse", "HEAD"], cwd=source).stdout.strip() == main_sha

        # A second branch fetch is a background job and returns live job metadata.
        job_id = request(base, token, "/api/branches/fetch", {}, "POST")["job_id"]
        job = wait_job(base, token, job_id)
        assert job["status"] == "completed"

        # A newly prepared worktree is deliberately untrusted until the user accepts it.
        untrusted_project = request(base, token, "/api/trust?profile=test")
        assert untrusted_project.get("trusted") is False
        try:
            request(base, token, "/api/build", {
                "task": "build", "mode": "offline", "branch": "feature/workspace-test", "inputs": []
            }, "POST")
            raise AssertionError("build execution was accepted before project trust consent")
        except urllib.error.HTTPError as exc:
            assert exc.code == 400
            trust_error = json.loads(exc.read().decode("utf-8"))
            assert "not trusted" in trust_error.get("error", "").lower()

        accepted_test_trust = accept_project_trust(base, token, "test")
        assert accepted_test_trust.get("branch") == "feature/workspace-test"
        assert accepted_test_trust.get("commit") == feature_sha
        # A refreshed remote branch must invalidate an older build worktree, and
        # Sync must fetch again so a push between Refresh and Prepare is not missed.
        remote_writer = tmp / "remote-writer"
        run(["git", "clone", str(bare), str(remote_writer)])
        run(["git", "config", "user.name", "DevConsole Remote Writer"], cwd=remote_writer)
        run(["git", "config", "user.email", "remote-writer@example.invalid"], cwd=remote_writer)
        run(["git", "switch", "--track", "-c", "feature/workspace-test", "origin/feature/workspace-test"], cwd=remote_writer)
        (remote_writer / "README.md").write_text("feature branch advanced once\n", encoding="utf-8")
        run(["git", "commit", "-am", "Advance feature branch once"], cwd=remote_writer)
        run(["git", "push", "origin", "HEAD:feature/workspace-test"], cwd=remote_writer)
        first_remote_sha = run(["git", "rev-parse", "HEAD"], cwd=remote_writer).stdout.strip()
        refresh_job_id = request(base, token, "/api/branches/fetch", {}, "POST")["job_id"]
        refresh_job = wait_job(base, token, refresh_job_id, timeout=15)
        assert refresh_job["status"] == "completed", refresh_job["output"]
        refreshed_branches = request(base, token, "/api/branches")["branches"]
        refreshed_feature = next(item for item in refreshed_branches if item["name"] == "feature/workspace-test")
        assert refreshed_feature["sha"] == first_remote_sha
        stale_state = request(base, token, "/api/state")["profile"]
        assert stale_state["build_head"] == feature_sha
        try:
            request(base, token, "/api/build", {
                "task": "build", "mode": "offline", "branch": "feature/workspace-test", "inputs": []
            }, "POST")
            raise AssertionError("a build was allowed from a stale branch worktree after branch refresh")
        except urllib.error.HTTPError as exc:
            assert exc.code == 400
            stale_build_error = json.loads(exc.read().decode("utf-8"))
            assert "advanced since its build worktree was prepared" in stale_build_error.get("error", "")
        (remote_writer / "README.md").write_text("feature branch advanced twice\n", encoding="utf-8")
        run(["git", "commit", "-am", "Advance feature branch again"], cwd=remote_writer)
        run(["git", "push", "origin", "HEAD:feature/workspace-test"], cwd=remote_writer)
        latest_remote_sha = run(["git", "rev-parse", "HEAD"], cwd=remote_writer).stdout.strip()
        sync_latest_id = request(base, token, "/api/branches/sync", {
            "branch": "feature/workspace-test"
        }, "POST")["job_id"]
        sync_latest = wait_job(base, token, sync_latest_id, timeout=15)
        assert sync_latest["status"] == "completed", sync_latest["output"]
        latest_state = request(base, token, "/api/state")["profile"]
        assert latest_state["build_head"] == latest_remote_sha
        assert (Path(latest_state["build_dir"]) / "README.md").read_text(encoding="utf-8") == "feature branch advanced twice\n"
        latest_trust = accept_project_trust(base, token, "test")
        assert latest_trust.get("commit") == latest_remote_sha

        # Gradle mode is propagated to the CLI, and invalid modes are rejected.
        try:
            request(base, token, "/api/build", {"task": "build", "mode": "all", "branch": "feature/workspace-test"}, "POST")
            raise AssertionError("invalid execution mode was accepted")
        except urllib.error.HTTPError as exc:
            assert exc.code == 400
        job_id = request(base, token, "/api/build", {
            "task": "build", "mode": "offline", "branch": "feature/workspace-test", "inputs": []
        }, "POST")["job_id"]
        build_job_id = job_id
        job = wait_job(base, token, job_id)
        assert job["status"] == "completed" and "GRADLE_MODE=offline" in job["output"]
        job = wait_for_job_artifacts(base, token, job_id)
        assert job.get("artifacts"), (
            "completed build did not publish its newly created APK; "
            f"job status={job.get('status')!r}, output={job.get('output', '')!r}"
        )
        assert "TERMUX_EXEC_MODE=disable" in job["output"]
        assert "ACTION_COPYDEBUG" in job["output"]
        history = request(base, token, "/api/history")["jobs"]
        build_record = next((item for item in history if item["id"] == build_job_id), None)
        assert build_record is not None and build_record["status"] == "completed"
        # Recent Builds must stay global even when the client supplies a different
        # selected profile in its automatically scoped API request.
        other_profile_history = request(base, token, "/api/history?profile=parallel")["jobs"]
        assert any(item["id"] == build_job_id for item in other_profile_history), (
            "Recent Builds hid a build from another project when a profile filter was supplied"
        )
        assert build_record["branch"] == "feature/workspace-test" and build_record["mode"] == "offline"
        validated_debug_artifact = next(
            (
                item for item in build_record["artifacts"]
                if item.get("filename") == "app-debug.apk"
                and item.get("size_bytes") == debug_artifact.stat().st_size
            ),
            None,
        )
        assert validated_debug_artifact is not None, (
            "the newly created debug APK was not recorded with its actual size; "
            f"artifact records={json.dumps(build_record['artifacts'], sort_keys=True)}"
        )
        assert validated_debug_artifact.get("validation_state") in ("signature_valid", "fully_validated"), (
            "the debug APK did not pass the deterministic test validator; "
            f"validation={json.dumps(validated_debug_artifact.get('validation', {}), sort_keys=True)}, "
            f"state={validated_debug_artifact.get('validation_state')!r}"
        )
        artifact_request = urllib.request.Request(
            base + "/api/history/" + build_job_id + "/artifacts/0",
            headers={"X-DevConsole-Token": token},
        )
        with urllib.request.urlopen(artifact_request, timeout=3) as artifact_response:
            assert artifact_response.headers.get("Content-Disposition", "").endswith('filename="app-debug.apk"')
            downloaded_artifact = artifact_response.read()
            assert downloaded_artifact == debug_artifact.read_bytes()
            assert zipfile.is_zipfile(io.BytesIO(downloaded_artifact))
        history_index = state / "job-history.json"
        assert history_index.is_file() and history_index.stat().st_mode & 0o777 == 0o600
        saved_history = history_index.read_text(encoding="utf-8")
        assert "TEST_SECRET" not in saved_history and "release-test-alias" not in saved_history

        # Manual APK export actions are registered and run as isolated dashboard jobs.
        copy_job = request(base, token, "/api/action", {
            "action": "copyrelease", "inputs": [], "confirmed": True
        }, "POST")["job_id"]
        copy_result = wait_job(base, token, copy_job)
        assert copy_result["status"] == "completed"
        assert "ACTION_COPYRELEASE" in copy_result["output"]

        # New signing-key creation, device export and DevConsole self-tests are
        # separate allowlisted actions with their own input and lock policies.
        try:
            request(base, token, "/api/action?profile=test", {
                "action": "createkey",
                "inputs": ["~/keys/release-test.jks", "release-test", "3650", "Dashboard", "Test", "QA", "DevConsole", "Hyderabad", "Telangana", "IN", "store-pass-1", "key-pass-1"]
            }, "POST")
            raise AssertionError("unconfirmed key creation was accepted")
        except urllib.error.HTTPError as exc:
            assert exc.code == 400
        invalid_key = {
            "action": "createkey", "inputs": ["~/keys/bad.jks", "bad alias!", "3650", "Test", "Invalid", "", "", "", "", "IN", "secret1", "secret2"],
            "confirmed": True
        }
        try:
            request(base, token, "/api/action?profile=test", invalid_key, "POST")
            raise AssertionError("invalid signing alias was accepted")
        except urllib.error.HTTPError as exc:
            assert exc.code == 400
        create_key_job = request(base, token, "/api/action?profile=test", {
            "action": "createkey",
            "inputs": ["~/keys/release-test.jks", "release-test", "3650", "Dashboard", "Test", "QA", "DevConsole", "Hyderabad", "Telangana", "IN", "store-pass-1", "key-pass-1"],
            "confirmed": True
        }, "POST")["job_id"]
        create_key_result = wait_job(base, token, create_key_job)
        assert create_key_result["status"] == "completed"
        assert "CREATE_KEY_INPUTS=12" in create_key_result["output"]
        export_key_job = request(base, token, "/api/action?profile=test", {
            "action": "exportkey", "inputs": [], "confirmed": True
        }, "POST")["job_id"]
        assert wait_job(base, token, export_key_job)["status"] == "completed"
        selftest_job = request(base, token, "/api/action", {
            "action": "selftest", "inputs": [], "confirmed": True
        }, "POST")["job_id"]
        selftest_result = wait_job(base, token, selftest_job)
        assert selftest_result["status"] == "completed"
        assert "DEVCONSOLE_SELFTEST_ACTION" in selftest_result["output"]

        # Build outputs must not invalidate consent for unchanged project source.
        current_test_trust = request(base, token, "/api/trust?profile=test")
        assert current_test_trust.get("trusted") is True, (
            "Gradle-generated files unexpectedly invalidated project trust: "
            f"{current_test_trust.get('reason', current_test_trust)}"
        )

        # Every independent fixture must have its own prepared worktree and explicit
        # trust consent; a capacity test must reach admission, not fail at trust.
        for profile_slug in ("parallel", "parallel3", "parallel4", "parallel5", "parallel6"):
            prepare_trusted_profile(base, token, profile_slug, "main")

        # The default limit admits five distinct project jobs, serializes a given
        # project, and rejects a sixth job until capacity becomes available.
        job_ids = []
        try:
            job_id = request(base, token, "/api/build?profile=test", {
                "task": "validate", "mode": "online", "branch": "feature/workspace-test", "inputs": []
            }, "POST")["job_id"]
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise AssertionError(
                f"first project job was rejected: HTTP {exc.code}: {detail}"
            ) from exc
        job_ids.append(("test", job_id))
        deadline = time.time() + 5
        while time.time() < deadline:
            job = request(base, token, "/api/jobs/" + job_id)["job"]
            if job["status"] == "running" and "LONG_JOB_STARTED" in job["output"]:
                break
            time.sleep(0.1)
        else:
            raise AssertionError("first long-running project job did not start")
        try:
            request(base, token, "/api/projects/remove", {"slug": "test"}, "POST")
            raise AssertionError("a project profile with an active job was removed")
        except urllib.error.HTTPError as exc:
            assert exc.code == 409

        try:
            request(base, token, "/api/action?profile=test", {
                "action": "status", "inputs": [], "confirmed": True
            }, "POST")
            raise AssertionError("a second job for the same project was admitted")
        except urllib.error.HTTPError as exc:
            assert exc.code == 409

        parallel_job_id = request(base, token, "/api/build?profile=parallel", {
            "task": "validate", "mode": "online", "branch": "main", "inputs": []
        }, "POST")["job_id"]
        job_ids.append(("parallel", parallel_job_id))
        for extra_slug in ("parallel3", "parallel4", "parallel5"):
            extra_job_id = request(base, token, f"/api/build?profile={extra_slug}", {
                "task": "validate", "mode": "online", "branch": "main", "inputs": []
            }, "POST")["job_id"]
            job_ids.append((extra_slug, extra_job_id))

        deadline = time.time() + 8
        while time.time() < deadline:
            running = []
            for slug, active_id in job_ids:
                active_job = request(base, token, "/api/jobs/" + active_id)["job"]
                if active_job["status"] == "running" and "LONG_JOB_STARTED" in active_job["output"]:
                    running.append(active_id)
            if len(running) == 5:
                break
            time.sleep(0.1)
        else:
            raise AssertionError(f"five project jobs did not run concurrently: {len(running)}")

        assert request(base, token, "/api/settings")["active_project_jobs"] == 5
        try:
            request(base, token, "/api/build?profile=parallel6", {
                "task": "validate", "mode": "online", "branch": "main", "inputs": []
            }, "POST")
            raise AssertionError("a sixth project job exceeded the configured limit")
        except urllib.error.HTTPError as exc:
            assert exc.code == 409

        first_project_jobs = request(base, token, "/api/jobs?profile=test")["jobs"]
        second_project_jobs = request(base, token, "/api/jobs?profile=parallel")["jobs"]
        assert any(item["id"] == job_id for item in first_project_jobs)
        assert all(item["profile_slug"] == "test" for item in first_project_jobs)
        assert any(item["id"] == parallel_job_id for item in second_project_jobs)
        assert all(item["profile_slug"] == "parallel" for item in second_project_jobs)
        assert "PROFILE_SLUG=parallel" in request(base, token, "/api/jobs/" + parallel_job_id)["job"]["output"]
        assert (config / "active-profile").read_text(encoding="utf-8") == str(profile)

        for slug, active_id in job_ids:
            request(base, token, "/api/jobs/" + active_id + "/cancel", {}, "POST")
        for slug, active_id in job_ids:
            cancelled_job = wait_job(base, token, active_id, timeout=8)
            assert cancelled_job["status"] == "cancelled", f"{slug} job did not cancel safely"

        # A single long-running/stuck build must not hold a product-wide build
        # lock. A different project can start and complete while it is still alive.
        stuck_build_id = request(base, token, "/api/build?profile=test", {
            "task": "validate", "mode": "online", "branch": "feature/workspace-test", "inputs": []
        }, "POST")["job_id"]
        deadline = time.time() + 5
        while time.time() < deadline:
            stuck_build = request(base, token, "/api/jobs/" + stuck_build_id)["job"]
            if stuck_build["status"] == "running" and "LONG_JOB_STARTED" in stuck_build["output"]:
                break
            time.sleep(0.1)
        else:
            raise AssertionError("stuck-build fixture did not start")

        parallel_build_id = request(base, token, "/api/build?profile=parallel", {
            "task": "build", "mode": "online", "branch": "main", "inputs": []
        }, "POST")["job_id"]
        assert parallel_build_id != stuck_build_id, "every build must receive a unique run ID"
        parallel_build_result = wait_job(base, token, parallel_build_id, timeout=8)
        assert parallel_build_result["status"] == "completed"
        assert "BUILD_DONE" in parallel_build_result["output"]
        assert request(base, token, "/api/jobs/" + stuck_build_id)["job"]["status"] == "running", (
            "the first build should remain active while the other project finishes"
        )
        request(base, token, "/api/jobs/" + stuck_build_id + "/cancel", {}, "POST")
        assert wait_job(base, token, stuck_build_id, timeout=8)["status"] == "cancelled"

        # An unrelated project-scoped operation queues behind the same project,
        # while independent Termux file operations can still run concurrently.
        scope_build_id = request(base, token, "/api/build?profile=test", {
            "task": "validate", "mode": "online", "branch": "feature/workspace-test", "inputs": []
        }, "POST")["job_id"]
        deadline = time.time() + 5
        while time.time() < deadline:
            scope_build = request(base, token, "/api/jobs/" + scope_build_id)["job"]
            if scope_build["status"] == "running" and "LONG_JOB_STARTED" in scope_build["output"]:
                break
            time.sleep(0.1)
        else:
            raise AssertionError("operation-scope build did not start")

        same_project_job_id = request(base, token, "/api/action?profile=test", {
            "action": "status", "inputs": [], "confirmed": True, "queue_when_busy": True
        }, "POST")["job_id"]
        same_project_queued = request(base, token, "/api/jobs/" + same_project_job_id)["job"]
        assert same_project_queued["status"] == "queued"
        assert same_project_queued["lock_scope"] == "project"
        assert "Waiting for" in same_project_queued["current_task"]

        independent_job_id = request(base, token, "/api/action", {
            "action": "fileshare", "inputs": [], "confirmed": True
        }, "POST")["job_id"]
        independent_result = wait_job(base, token, independent_job_id)
        assert independent_result["status"] == "completed"
        assert "ACTION_FILESHARE" in independent_result["output"]

        # Global maintenance is queued behind the project work and then starts
        # automatically when the earlier project jobs have completed.
        global_job_id = request(base, token, "/api/action", {
            "action": "backup-local", "inputs": ["operation-scope-test-passphrase"], "confirmed": True,
            "queue_when_busy": True
        }, "POST")["job_id"]
        global_queued = request(base, token, "/api/jobs/" + global_job_id)["job"]
        assert global_queued["status"] == "queued"
        assert global_queued["lock_scope"] == "global"

        request(base, token, "/api/jobs/" + scope_build_id + "/cancel", {}, "POST")
        scope_build_result = wait_job(base, token, scope_build_id, timeout=8)
        assert scope_build_result["status"] == "cancelled"
        same_project_result = wait_job(base, token, same_project_job_id, timeout=8)
        global_result = wait_job(base, token, global_job_id, timeout=8)
        assert same_project_result["status"] == "completed"
        assert "DASHBOARD_ACTION_OK" in same_project_result["output"]
        assert global_result["status"] == "completed"
        assert "ACTION_BACKUP-LOCAL" in global_result["output"]

        # Removing a project unregisters its profile only. Its local source,
        # build files and external signing keystore are retained.
        parallel_signing_dir = config / "signing"
        parallel_signing_dir.mkdir(parents=True, exist_ok=True)
        parallel_keystore = tmp / "parallel-release.jks"
        parallel_keystore.write_bytes(b"KEEP-PARALLEL-KEYSTORE")
        parallel_build_root.mkdir(parents=True, exist_ok=True)
        parallel_build_sentinel = parallel_build_root / "keep-build-output.txt"
        parallel_build_sentinel.write_text("KEEP-BUILD-WORKTREE", encoding="utf-8")
        parallel_signing = parallel_signing_dir / "parallel.conf"
        parallel_signing.write_text(
            'SIGNING_MODE="local"\n'
            f'LOCAL_KEYSTORE_PATH="{parallel_keystore}"\n'
            'LOCAL_KEY_ALIAS="parallel-release"\n',
            encoding="utf-8",
        )
        removed_parallel = request(base, token, "/api/projects/remove", {
            "slug": "parallel"
        }, "POST")
        assert removed_parallel["removed"] is True
        assert removed_parallel["slug"] == "parallel"
        assert not parallel_profile.exists()
        assert not parallel_signing.exists()
        assert parallel_source.is_dir() and (parallel_source / ".git").is_dir()
        assert parallel_keystore.read_bytes() == b"KEEP-PARALLEL-KEYSTORE"
        assert parallel_build_sentinel.read_text(encoding="utf-8") == "KEEP-BUILD-WORKTREE"
        assert removed_parallel["source_and_build_files_preserved"] is True
        assert removed_parallel["keystore_files_preserved"] is True
        assert removed_parallel["build_history_preserved"] is True
        try:
            request(base, token, "/api/state?profile=parallel")
            raise AssertionError("removed project profile remained available through the API")
        except urllib.error.HTTPError as exc:
            assert exc.code == 404
        assert all(item["slug"] != "parallel" for item in request(base, token, "/api/state")["profile"]["profiles"])

        # The selected limit is kept in the state directory and survives a server restart.
        request(base, token, "/api/settings/concurrency", {
            "max_concurrent_project_jobs": 6
        }, "POST")

        # The native-picker upload endpoint stores only a private Termux file, never a user-entered path.
        uploaded = request(base, token, "/api/keystore-upload", b"test-keystore-bytes", "POST",
                           {"Content-Type": "application/octet-stream", "X-File-Name": "release.jks"})
        uploaded_path = Path(uploaded["path"])
        assert uploaded_path.is_file() and uploaded_path.read_bytes() == b"test-keystore-bytes"
        assert uploaded_path.stat().st_mode & 0o777 == 0o600

        # Signing setup is surfaced to Step 5 without returning the private keystore path.
        signing_dir = config / "signing"
        signing_dir.mkdir(parents=True, exist_ok=True)
        signing_state = signing_dir / "test.conf"
        signing_state.write_text(
            'SIGNING_MODE="local"\n'
            f'LOCAL_KEYSTORE_PATH="{uploaded_path}"\n'
            'LOCAL_KEY_ALIAS="release-test-alias"\n',
            encoding="utf-8",
        )
        profile_state = request(base, token, "/api/state")["profile"]
        assert profile_state["signing_mode"] == "local"
        assert profile_state["local_keystore_configured"] is True
        assert profile_state["local_keystore_alias"] == "release-test-alias"
        assert str(uploaded_path) not in json.dumps(profile_state)

        # The local-key action must consume and remove its transient picker upload.
        local_key_job = request(base, token, "/api/action", {
            "action": "localkey", "inputs": [str(uploaded_path), "release-test-alias", "TEST_PASSWORD"], "confirmed": True
        }, "POST")["job_id"]
        assert wait_job(base, token, local_key_job)["status"] == "completed"
        assert not uploaded_path.exists()

        # A failed local-key action must also remove its transient native-picker upload.
        retry_upload = request(base, token, "/api/keystore-upload", b"temporary-failure-keystore", "POST",
                               {"Content-Type": "application/octet-stream", "X-File-Name": "release.jks"})
        failed_upload = Path(retry_upload["path"])
        failed_key_job = request(base, token, "/api/action", {
            "action": "localkey", "inputs": [str(failed_upload), "FAIL_LOCALKEY", "TEST_PASSWORD"], "confirmed": True
        }, "POST")["job_id"]
        assert wait_job(base, token, failed_key_job)["status"] == "failed"
        assert not failed_upload.exists()

        # New signing-key, device-export and full local self-test actions are admitted only
        # with their validated inputs and run through the same queued job system.
        try:
            request(base, token, "/api/action", {
                "action": "createkey",
                "inputs": ["~/keys/release.jks", "release", "10000", "Test", "User", "Engineering", "Example", "Hyderabad", "Telangana", "IN", "store-password", "key-password"],
                "confirmed": False,
            }, "POST")
            raise AssertionError("new-key creation must require explicit confirmation")
        except urllib.error.HTTPError as exc:
            assert exc.code == 400
        create_key_job = request(base, token, "/api/action", {
            "action": "createkey",
            "inputs": ["~/keys/release.jks", "release", "10000", "Test", "User", "Engineering", "Example", "Hyderabad", "Telangana", "IN", "store-password", "key-password"],
            "confirmed": True,
        }, "POST")["job_id"]
        created_key = wait_job(base, token, create_key_job)
        assert created_key["status"] == "completed"
        assert "CREATE_KEY_INPUTS=12" in created_key["output"]

        export_key_job = request(base, token, "/api/action", {
            "action": "exportkey", "inputs": [], "confirmed": True,
        }, "POST")["job_id"]
        exported_key = wait_job(base, token, export_key_job)
        assert exported_key["status"] == "completed"
        assert "KEY_EXPORT_ACTION" in exported_key["output"]

        selftest_job = request(base, token, "/api/action", {
            "action": "selftest", "inputs": [], "confirmed": True,
        }, "POST")["job_id"]
        selftest_result = wait_job(base, token, selftest_job)
        assert selftest_result["status"] == "completed"
        assert "DEVCONSOLE_SELFTEST_ACTION" in selftest_result["output"]

        # A real detached runner keeps its command alive after the HTTP server exits.
        detached_job_id = request(base, token, "/api/build?profile=test", {
            "task": "validate", "mode": "online", "branch": "feature/workspace-test", "inputs": []
        }, "POST")["job_id"]
        deadline = time.time() + 5
        while time.time() < deadline:
            detached_job = request(base, token, "/api/jobs/" + detached_job_id)["job"]
            if detached_job["status"] == "running" and "LONG_JOB_STARTED" in detached_job["output"]:
                break
            time.sleep(0.1)
        else:
            raise AssertionError("detached-runner fixture did not start")
        runner_state_path = state / "job-runners" / (detached_job_id + ".json")
        deadline = time.time() + 5
        while time.time() < deadline:
            if runner_state_path.is_file():
                runner_state = json.loads(runner_state_path.read_text(encoding="utf-8"))
                if runner_state.get("status") == "running" and runner_state.get("child_pid"):
                    break
            time.sleep(0.05)
        else:
            raise AssertionError("detached runner did not persist its child PID")

        # Restart recovery: the replacement server reconnects while the detached command is still running.
        server.terminate()
        try:
            server.wait(timeout=3)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait(timeout=3)
        recovery_id = "00000000-0000-4000-8000-000000000001"
        records = json.loads(history_index.read_text(encoding="utf-8"))
        template = next(item for item in records if item.get("id") == build_job_id)
        interrupted = dict(template)
        interrupted.update({
            "id": recovery_id,
            "action": "local-build",
            "label": "Restart Recovery Test",
            "status": "running",
            "finished_at": None,
            "current_task": "Gradle assembleDebug",
        })
        records.append(interrupted)
        history_index.write_text(json.dumps(records), encoding="utf-8")
        recovery_log = state / "logs" / f"dashboard-{recovery_id}.log"
        recovery_log.write_text("RECOVERY_LOG_LINE\n", encoding="utf-8")
        server = subprocess.Popen(
            [sys.executable, str(ROOT / "web" / "server.py"), "--cli", str(fake_cli),
             "--config-root", str(config), "--state-root", str(state), "--host", "127.0.0.1", "--port", str(port)],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=server_env,
        )
        for _ in range(60):
            try:
                with urllib.request.urlopen(base + "/api/health", timeout=1) as health:
                    assert health.status == 200
                break
            except Exception:
                time.sleep(0.1)
        else:
            raise AssertionError("dashboard server did not restart")
        with urllib.request.urlopen(base + "/", timeout=2) as response:
            restarted_html = response.read().decode("utf-8")
        token = restarted_html.split(marker, 1)[1].split('"', 1)[0]
        assert request(base, token, "/api/settings")["max_concurrent_project_jobs"] == 6
        restored = request(base, token, "/api/history")["jobs"]
        assert any(item["id"] == build_job_id and item["status"] == "completed" for item in restored)
        detached_restored = request(base, token, "/api/jobs/" + detached_job_id)["job"]
        assert detached_restored["status"] == "running", (
            "the replacement dashboard did not reattach to the still-running detached build"
        )
        assert "LONG_JOB_STARTED" in detached_restored["output"]
        detached_restored = wait_job(base, token, detached_job_id, timeout=25)
        assert detached_restored["status"] == "completed"
        assert "LONG_JOB_FINISHED" in detached_restored["output"]
        assert detached_restored["exit_code"] == 0
        recovered = request(base, token, "/api/jobs/" + recovery_id)["job"]
        assert recovered["status"] == "interrupted"
        assert "RECOVERY_LOG_LINE" in recovered["output"]
        preserved_job_id = request(base, token, "/api/action", {
            "action": "status", "inputs": [], "confirmed": True
        }, "POST")["job_id"]
        preserved_job = wait_job(base, token, preserved_job_id)
        assert preserved_job["status"] == "completed"
        preserved_operation_log = Path(preserved_job["log_file"])
        build_operation_log = Path(request(base, token, "/api/jobs/" + build_job_id)["job"]["log_file"])
        cleared = request(base, token, "/api/history/clear", {}, "POST")
        assert cleared["cleared"] >= 1
        assert request(base, token, "/api/history")["jobs"] == []
        assert any(item["id"] == preserved_job_id for item in request(base, token, "/api/jobs")["jobs"])
        assert preserved_operation_log.is_file(), "clearing build history must preserve other operation logs"
        assert not build_operation_log.exists(), "clearing build history must remove matching build logs"
        assert debug_artifact.is_file() and not recovery_log.exists()

        # Fetching branches prunes deleted remote refs and hides their stale local tracking branches,
        # while keeping genuinely local-only branches available without deleting any local refs.
        run(["git", "branch", "devconsole/local-only"], cwd=source)
        run(["git", "push", "origin", "--delete", "feature/workspace-test"], cwd=source)
        prune_job_id = request(base, token, "/api/branches/fetch", {}, "POST")["job_id"]
        prune_job = wait_job(base, token, prune_job_id)
        assert prune_job["status"] == "completed", prune_job["output"]
        after_prune = request(base, token, "/api/branches")
        after_prune_names = {item["name"] for item in after_prune["branches"]}
        assert "feature/workspace-test" not in after_prune_names
        assert "main" in after_prune_names and "devconsole/local-only" in after_prune_names
        assert run(["git", "branch", "--list", "feature/workspace-test"], cwd=source).stdout.strip() == "feature/workspace-test"

        # Local-only branch entries must be buildable without guessing a remote ref.
        local_branch_sha = run(["git", "rev-parse", "devconsole/local-only"], cwd=source).stdout.strip()
        local_sync_id = request(base, token, "/api/branches/sync", {
            "branch": "devconsole/local-only"
        }, "POST")["job_id"]
        local_sync = wait_job(base, token, local_sync_id, timeout=15)
        assert local_sync["status"] == "completed", local_sync["output"]
        local_profile = request(base, token, "/api/state")["profile"]
        assert local_profile["branch"] == "devconsole/local-only"
        assert local_profile["build_head"] == local_branch_sha

        # Removing the active profile selects another configured profile and
        # still leaves the original checkout intact.
        removed_active = request(base, token, "/api/projects/remove", {"slug": "test"}, "POST")
        assert removed_active["removed"] is True
        assert not profile.exists()
        assert source.is_dir() and (source / ".git").is_dir()
        active_after_remove = Path((config / "active-profile").read_text(encoding="utf-8").strip())
        assert active_after_remove.name == "parallel3.conf"
        fallback_state = request(base, token, "/api/state")["profile"]
        assert fallback_state["slug"] == "parallel3"

        print("PASS: Studio routes, PWA assets, per-tab multi-project selection, five-project concurrent jobs, configurable concurrency persistence, same-project serialization, CLI profile pinning, Termux readiness/APK export, private bounded history, restart recovery, artifacts, branch sync and worktree safety, cancellation, private keystore upload and signing readiness.")
    finally:
        server.terminate()
        try:
            server.wait(timeout=3)
        except subprocess.TimeoutExpired:
            server.kill()
