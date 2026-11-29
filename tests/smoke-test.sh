#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

bash -n "$ROOT/bin/android-devconsole"
bash -n "$ROOT/install.sh"
python3 - "$ROOT" <<'PY'
from pathlib import Path
import sys

root = Path(sys.argv[1])
server_fragments = root / "web" / "server-src"
for folder in ("web", "tools", "tests"):
    for path in sorted((root / folder).rglob("*.py")):
        # server-src files are intentionally indented class-body fragments;
        # compile the generated runtime bundle instead of compiling each part.
        if path.is_relative_to(server_fragments):
            continue
        compile(path.read_text(encoding="utf-8"), str(path.relative_to(root)), "exec")
compile((root / "web" / "server.py").read_text(encoding="utf-8"), "web/server.py", "exec")
wrapper = root / "tools" / "aapt2-compat"
compile(wrapper.read_text(encoding="utf-8"), str(wrapper.relative_to(root)), "exec")
PY

# A stale source checkout must refuse to overwrite an installed Studio runtime.
STUDIO_HOME="$TMP/studio-home"
STUDIO_PREFIX="$TMP/studio-prefix"
STUDIO_WEB="$STUDIO_PREFIX/share/android-devconsole/web"
STALE_SOURCE="$TMP/stale-source"
cp -a "$ROOT" "$STALE_SOURCE"
printf '<!doctype html><title>Android Termux DevConsole</title>\n' > "$STALE_SOURCE/web/index.html"
mkdir -p "$STUDIO_WEB" "$STUDIO_PREFIX/bin"
printf '<!doctype html><title>DevConsole Studio</title>\n' > "$STUDIO_WEB/index.html"
printf 'STUDIO_SERVER_SENTINEL\n' > "$STUDIO_WEB/server.py"
printf 'STUDIO_CLI_SENTINEL\n' > "$STUDIO_PREFIX/bin/android-devconsole"
if HOME="$STUDIO_HOME" PREFIX="$STUDIO_PREFIX" XDG_CONFIG_HOME="$STUDIO_HOME/.config" \
  bash "$STALE_SOURCE/install.sh" > "$TMP/studio-install.log" 2>&1; then
  echo 'FAIL: older source checkout replaced the installed Studio runtime.' >&2
  exit 1
fi
grep -q 'DevConsole Studio' "$STUDIO_WEB/index.html"
grep -q 'STUDIO_SERVER_SENTINEL' "$STUDIO_WEB/server.py"
grep -q 'STUDIO_CLI_SENTINEL' "$STUDIO_PREFIX/bin/android-devconsole"

ANDROID_DEVCONSOLE_CONFIG_ROOT="$TMP/config" \
ANDROID_DEVCONSOLE_STATE_ROOT="$TMP/state" \
  bash "$ROOT/bin/android-devconsole" --self-check >/dev/null

# Exercise a clean install and prove that repeat installs preserve custom profiles.
mkdir -p "$TMP/termux-home"
HOME="$TMP/termux-home" XDG_CONFIG_HOME="$TMP/termux-home/.config" PREFIX="$TMP/prefix" DEVCONSOLE_INSTALL_EXAMPLE_PROFILE=1 bash "$ROOT/install.sh" >/dev/null
PROFILE="$TMP/termux-home/.config/android-devconsole/profiles/localvault.conf"
[[ -x "$TMP/prefix/bin/android-devconsole" ]]
[[ -s "$TMP/prefix/share/android-devconsole/web/server.py" ]]
[[ -s "$TMP/prefix/share/android-devconsole/web/dashboard_supervisor.py" ]]
[[ -s "$TMP/prefix/share/android-devconsole/web/project_import.py" ]]
[[ -s "$TMP/prefix/share/android-devconsole/web/project_security.py" ]]
[[ -s "$TMP/prefix/share/android-devconsole/web/signer_policy.py" ]]
[[ -s "$TMP/prefix/share/android-devconsole/web/diagnostics_export.py" ]]
[[ -s "$TMP/prefix/share/android-devconsole/web/workflow_runs.py" ]]
[[ -s "$TMP/prefix/share/android-devconsole/web/index.html" ]]
[[ -s "$TMP/prefix/share/android-devconsole/web/studio.css" ]]
[[ -s "$TMP/prefix/share/android-devconsole/web/studio.js" ]]
[[ -s "$TMP/prefix/share/android-devconsole/web/manifest.webmanifest" ]]
[[ -s "$TMP/prefix/share/android-devconsole/web/tools/gradle_distribution.py" ]]
[[ -s "$TMP/prefix/share/android-devconsole/web/tools/artifact_validation.py" ]]
[[ -s "$TMP/prefix/share/android-devconsole/web/tools/bounded_log.py" ]]
[[ -s "$TMP/prefix/share/android-devconsole/web/tools/job_runner.py" ]]
# Source the installed CLI without opening the interactive menu and exercise the real helper.
HOME="$TMP/termux-home" PREFIX="$TMP/prefix" ANDROID_DEVCONSOLE_SOURCE_ONLY=1 \
  bash -c '
    source "$PREFIX/bin/android-devconsole"
    expected="$PREFIX/share/android-devconsole/web/tools/bounded_log.py"
    actual="$(resolve_bounded_log_helper)"
    [[ "$actual" == "$expected" ]]
    printf "bounded logger smoke test\n" | bounded_log_stream "$HOME/bounded-log-smoke.log" >/dev/null
    grep -q "bounded logger smoke test" "$HOME/bounded-log-smoke.log"
  '
[[ -s "$TMP/prefix/share/android-devconsole/web/tools/termux_backup.py" ]]
[[ -x "$TMP/prefix/share/android-devconsole/web/tools/keystore-manager.sh" ]]
[[ "$(stat -c '%a' "$TMP/prefix/share/android-devconsole/web/tools/keystore-manager.sh")" == 700 ]]
[[ -s "$TMP/prefix/share/android-devconsole/web/app-icon.svg" ]]
[[ -x "$TMP/termux-home/.shortcuts/Android Dev Console" ]]
[[ "$(stat -c '%a' "$PROFILE")" == 600 ]]
printf '# preserve-existing-profile\n' >> "$PROFILE"
HOME="$TMP/termux-home" XDG_CONFIG_HOME="$TMP/termux-home/.config" PREFIX="$TMP/prefix" DEVCONSOLE_INSTALL_EXAMPLE_PROFILE=1 bash "$ROOT/install.sh" >/dev/null
grep -q '^# preserve-existing-profile$' "$PROFILE"

# A failed mid-transaction upgrade must restore the previous runtime files.
ROLLBACK_SOURCE="$TMP/rollback-source"
cp -a "$ROOT" "$ROLLBACK_SOURCE"
printf '\n# rollback-upgrade-sentinel\n' >> "$ROLLBACK_SOURCE/bin/android-devconsole"
printf '\n# rollback-upgrade-sentinel\n' >> "$ROLLBACK_SOURCE/web/server.py"
INSTALL_CLI="$TMP/prefix/bin/android-devconsole"
INSTALL_SERVER="$TMP/prefix/share/android-devconsole/web/server.py"
INSTALL_HTML="$TMP/prefix/share/android-devconsole/web/index.html"
INSTALL_CSS="$TMP/prefix/share/android-devconsole/web/studio.css"
INSTALL_JS="$TMP/prefix/share/android-devconsole/web/studio.js"
INSTALL_GRADLE_HELPER="$TMP/prefix/share/android-devconsole/web/tools/gradle_distribution.py"
BEFORE_CLI="$(sha256sum "$INSTALL_CLI" | cut -d' ' -f1)"
BEFORE_SERVER="$(sha256sum "$INSTALL_SERVER" | cut -d' ' -f1)"
BEFORE_HTML="$(sha256sum "$INSTALL_HTML" | cut -d' ' -f1)"
BEFORE_CSS="$(sha256sum "$INSTALL_CSS" | cut -d' ' -f1)"
BEFORE_JS="$(sha256sum "$INSTALL_JS" | cut -d' ' -f1)"
BEFORE_GRADLE_HELPER="$(sha256sum "$INSTALL_GRADLE_HELPER" | cut -d' ' -f1)"
FAIL_BIN="$TMP/fail-bin"
mkdir -p "$FAIL_BIN"
REAL_MV="$(command -v mv)"
cat > "$FAIL_BIN/mv" <<'SH'
#!/usr/bin/env bash
if [[ "${1:-}" == "-f" && "${2:-}" == "--" && "${3:-}" == *.stage.* ]]; then
  count="$(cat "$INSTALL_MV_COUNT_FILE" 2>/dev/null || printf 0)"
  count=$((count + 1))
  printf "%s" "$count" > "$INSTALL_MV_COUNT_FILE"
  if (( count == 12 )); then
    printf "Injected failure on staged replacement %s.\n" "$count" >&2
    exit 73
  fi
fi
exec "$REAL_MV" "$@"
SH
chmod 755 "$FAIL_BIN/mv"
[[ "$(PATH="$FAIL_BIN:$PATH" command -v mv)" == "$FAIL_BIN/mv" ]]
if HOME="$TMP/termux-home" XDG_CONFIG_HOME="$TMP/termux-home/.config" PREFIX="$TMP/prefix" REAL_MV="$REAL_MV" INSTALL_MV_COUNT_FILE="$TMP/install-mv-count" PATH="$FAIL_BIN:$PATH" bash "$ROLLBACK_SOURCE/install.sh" > "$TMP/rollback-install.log" 2>&1; then
  echo 'FAIL: installer unexpectedly succeeded during the injected mid-transaction failure.' >&2
  exit 1
fi
[[ "$(cat "$TMP/install-mv-count")" == 12 ]]
[[ "$(sha256sum "$INSTALL_CLI" | cut -d' ' -f1)" == "$BEFORE_CLI" ]]
[[ "$(sha256sum "$INSTALL_SERVER" | cut -d' ' -f1)" == "$BEFORE_SERVER" ]]
[[ "$(sha256sum "$INSTALL_HTML" | cut -d' ' -f1)" == "$BEFORE_HTML" ]]
[[ "$(sha256sum "$INSTALL_CSS" | cut -d' ' -f1)" == "$BEFORE_CSS" ]]
[[ "$(sha256sum "$INSTALL_JS" | cut -d' ' -f1)" == "$BEFORE_JS" ]]
[[ "$(sha256sum "$INSTALL_GRADLE_HELPER" | cut -d' ' -f1)" == "$BEFORE_GRADLE_HELPER" ]]
grep -q 'restoring the previous DevConsole runtime' "$TMP/rollback-install.log"


# The distributed profile must carry both local and GitHub signing mappings,
# but never actual password values or a machine-specific keystore path.
grep -q '^SIGNING_MODE="unsigned"$' "$ROOT/profiles/localvault.example.conf"
grep -q '^LOCAL_SIGNING_KEYSTORE_PATH_ENV="LOCALVAULT_KEYSTORE_PATH"$' "$ROOT/profiles/localvault.example.conf"
grep -q '^GITHUB_KEYSTORE_SECRET="LOCALVAULT_KEYSTORE_BASE64"$' "$ROOT/profiles/localvault.example.conf"
if grep -Eq '(^|_)(PASSWORD|PASSWD)=' "$ROOT/profiles/localvault.example.conf"; then
  echo 'FAIL: profile contains a password assignment.' >&2
  exit 1
fi

python3 "$ROOT/tests/dashboard-test.py"
python3 "$ROOT/tests/project-import-test.py"
bash "$ROOT/tests/termux-device-setup-test.sh"

# Exercise the installed default command: start the loopback dashboard and stop it cleanly.
TEST_HOME="$TMP/dashboard-home"
TEST_PREFIX="$TMP/dashboard-prefix"
mkdir -p "$TEST_HOME"
HOME="$TEST_HOME" PREFIX="$TEST_PREFIX" \
  XDG_CONFIG_HOME="$TEST_HOME/.config" XDG_STATE_HOME="$TEST_HOME/.local/state" \
  DEVCONSOLE_INSTALL_EXAMPLE_PROFILE=1 bash "$ROOT/install.sh" >/dev/null
# Replace only the Termux-specific shebang in this disposable host test installation.
sed -i '1c#!/usr/bin/env bash' "$TEST_PREFIX/bin/android-devconsole"
HOME="$TEST_HOME" PREFIX="$TEST_PREFIX" \
  XDG_CONFIG_HOME="$TEST_HOME/.config" XDG_STATE_HOME="$TEST_HOME/.local/state" \
  bash "$TEST_PREFIX/bin/android-devconsole" --web > "$TMP/dashboard-start.log" 2>&1
HOME="$TEST_HOME" PREFIX="$TEST_PREFIX" \
  XDG_CONFIG_HOME="$TEST_HOME/.config" XDG_STATE_HOME="$TEST_HOME/.local/state" \
  python3 - <<'PY'
import json
import urllib.request

base = "http://127.0.0.1:8765"
with urllib.request.urlopen(base + "/api/health", timeout=3) as response:
    health = json.loads(response.read().decode("utf-8"))
assert health["app"] == "DevConsole Studio"
assert "encrypted_termux_backup_restore" in health["capabilities"]

with urllib.request.urlopen(base + "/", timeout=3) as response:
    html = response.read().decode("utf-8")
assert '<link rel="stylesheet" href="/studio.css">' in html
assert '<script src="/studio.js" defer></script>' in html

for path, expected_type, marker in (
    ("/studio.css", "text/css", ".hidden{display:none!important}"),
    ("/studio.js", "application/javascript", "function renderProject()"),
):
    with urllib.request.urlopen(base + path, timeout=3) as response:
        payload = response.read().decode("utf-8")
        assert response.status == 200
        assert response.headers.get_content_type() == expected_type
    assert len(payload) > 1000, f"{path} response is unexpectedly small"
    assert marker in payload, f"{path} is missing a critical dashboard feature"
print("PASS: production dashboard serves the linked CSS and JavaScript assets with correct content types and workflow behavior.")
PY
HOME="$TEST_HOME" PREFIX="$TEST_PREFIX" \
  XDG_CONFIG_HOME="$TEST_HOME/.config" XDG_STATE_HOME="$TEST_HOME/.local/state" \
  bash "$TEST_PREFIX/bin/android-devconsole" --web-stop > /dev/null

printf 'PASS: shell syntax, installation, dashboard startup/shutdown and signing-profile safety checks.\n'
