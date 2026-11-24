#!/usr/bin/env bash
# Run DevConsole's verification suite locally in Termux or a desktop shell.
# This script never dispatches GitHub Actions, uploads artifacts or calls GitHub APIs.
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

for tool in bash python3 git; do
  command -v "$tool" >/dev/null 2>&1 || {
    printf 'Missing required local tool: %s\n' "$tool" >&2
    exit 2
  }
done

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
export PYTHONPYCACHEPREFIX="$TMP/pycache"
PASS_COUNT=0
SKIP_COUNT=0

run_check() {
  local label="$1"
  shift
  printf '\n==> %s\n' "$label"
  "$@"
  PASS_COUNT=$((PASS_COUNT + 1))
  printf 'PASS: %s\n' "$label"
}

skip_check() {
  SKIP_COUNT=$((SKIP_COUNT + 1))
  printf 'SKIP: %s\n' "$1"
}

printf 'DevConsole local verification\n'
printf 'Repository: %s\n' "$ROOT"
printf 'Network use: none required; GitHub Actions are not invoked.\n'

run_check "Shell syntax" bash -c '
  set -Eeuo pipefail
  for script in bin/android-devconsole install.sh tools/*.sh tests/*.sh; do
    [[ -f "$script" ]] || continue
    bash -n "$script"
  done
'

run_check "Python syntax for every maintained module and test" python3 -c '
from pathlib import Path
server_fragments = Path("web/server-src")
for folder in ("web", "tools", "tests"):
    for path in sorted(Path(folder).rglob("*.py")):
        # These intentionally indented files are ordered class-body fragments;
        # their assembled runtime bundle is compiled below instead.
        if path.is_relative_to(server_fragments):
            continue
        compile(path.read_text(encoding="utf-8"), str(path), "exec")
compile(Path("web/server.py").read_text(encoding="utf-8"), "web/server.py", "exec")
wrapper = Path("tools/aapt2-compat")
compile(wrapper.read_text(encoding="utf-8"), str(wrapper), "exec")
'

run_check "DevConsole CLI, server and Studio runtime bundles are current" python3 tests/studio-assets-bundle-test.py

if command -v node >/dev/null 2>&1; then
  run_check "Dashboard JavaScript syntax" node --check web/studio.js
  run_check "Service-worker JavaScript syntax" node --check web/sw.js
else
  skip_check "JavaScript syntax check (install Node.js locally with pkg install nodejs-lts)"
fi
run_check "Expected production signer pin and rotation audit tests" python3 tests/signer-policy-test.py
run_check "Encrypted Termux backup/restore safety tests" python3 tests/backup-test.py
run_check "Remembered local Release-signing credential storage tests" python3 tests/signing-credentials-test.py
run_check "Diagnostics export secret and path redaction tests" python3 tests/diagnostics-redaction-test.py
run_check "Dashboard process supervision, health monitoring and stale-session recovery" python3 tests/dashboard-supervisor-test.py
run_check "AAPT2 compatibility wrapper" bash tests/aapt2-compat-test.sh
run_check "Installer, dashboard startup/shutdown and signing-profile smoke tests" bash tests/smoke-test.sh
run_check "Local signing safety integration" bash tests/signing-integration-test.sh
run_check "Release wrapper and bounded-log source regressions" python3 tests/release-wrapper-source-test.py
run_check "Keystore creation, replacement and device export safety" bash tests/keystore-manager-test.sh
run_check "Gradle network-mode and nested-project tests" bash tests/gradle-network-mode-test.sh
run_check "Legacy Gradle profile auto-repair" bash tests/gradle-profile-repair-test.sh
run_check "Gradle distribution cache, offline, checksum, resume and failover tests" python3 tests/gradle-distribution-test.py
run_check "APK/AAB validation state and signer-pinning tests" python3 tests/artifact-validation-test.py
run_check "Bounded CLI streaming log writer" python3 tests/bounded-log-test.py
run_check "Detached build runner and restart recovery" python3 tests/job-runner-test.py
run_check "Project-aware JDK compatibility, health and selection tests" python3 tests/jdk-manager-test.py
run_check "Termux device setup and APK export tests" bash tests/termux-device-setup-test.sh
run_check "Dashboard API and multi-project concurrency tests" python3 tests/dashboard-test.py
run_check "Studio audit regressions (glass UI, workflow copy, signing cleanup and API boundary)" python3 tests/studio-audit-regression-test.py
run_check "Offline project import and profile creation tests" python3 tests/project-import-test.py
run_check "Project execution trust-state regression tests" python3 tests/project-security-test.py
run_check "Offline reconnect backoff, visibility pause and manual retry tests" node tests/offline-backoff-test.js
run_check "Persistent operation progress UI regression" python3 tests/operation-progress-test.py
run_check "Updater safety tests" python3 tests/update-test.py
run_check "Offline GitHub-run correlation unit tests" python3 tests/github-run-correlation-test.py
run_check "Bounded job-history and log-retention tests" python3 tests/job-history-test.py

# The Chromium UI suite is optional on Android/Termux. Run it only when both
# Playwright and a working local Chromium binary are already installed.
if python3 - <<'PY' >/dev/null 2>&1
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    browser.close()
PY
then
  run_check "Mobile and desktop Chromium dashboard tests" python3 tests/dashboard-browser-test.py
else
  skip_check "Chromium browser tests (optional; Playwright and Chromium are not both installed)"
fi

printf '\nLocal verification complete: %s passed, %s skipped.\n' "$PASS_COUNT" "$SKIP_COUNT"
printf 'No GitHub Actions workflow was started and no artifacts were uploaded.\n'
