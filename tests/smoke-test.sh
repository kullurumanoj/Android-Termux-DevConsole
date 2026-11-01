#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

bash -n "$ROOT/bin/android-devconsole"
bash -n "$ROOT/install.sh"
python3 -m py_compile "$ROOT/web/server.py"
ANDROID_DEVCONSOLE_CONFIG_ROOT="$TMP/config" \
ANDROID_DEVCONSOLE_STATE_ROOT="$TMP/state" \
  bash "$ROOT/bin/android-devconsole" --self-check >/dev/null

# Exercise a clean install and prove that repeat installs preserve custom profiles.
mkdir -p "$TMP/termux-home"
HOME="$TMP/termux-home" XDG_CONFIG_HOME="$TMP/termux-home/.config" PREFIX="$TMP/prefix" bash "$ROOT/install.sh" >/dev/null
PROFILE="$TMP/termux-home/.config/android-devconsole/profiles/localvault.conf"
[[ -x "$TMP/prefix/bin/android-devconsole" ]]
[[ -s "$TMP/prefix/share/android-devconsole/web/server.py" ]]
[[ -s "$TMP/prefix/share/android-devconsole/web/index.html" ]]
[[ -x "$TMP/termux-home/.shortcuts/Android Dev Console" ]]
[[ "$(stat -c '%a' "$PROFILE")" == 600 ]]
printf '# preserve-existing-profile\n' >> "$PROFILE"
HOME="$TMP/termux-home" XDG_CONFIG_HOME="$TMP/termux-home/.config" PREFIX="$TMP/prefix" bash "$ROOT/install.sh" >/dev/null
grep -q '^# preserve-existing-profile$' "$PROFILE"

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

# Exercise the installed default command: start the loopback dashboard and stop it cleanly.
TEST_HOME="$TMP/dashboard-home"
TEST_PREFIX="$TMP/dashboard-prefix"
mkdir -p "$TEST_HOME"
HOME="$TEST_HOME" PREFIX="$TEST_PREFIX" \
  XDG_CONFIG_HOME="$TEST_HOME/.config" XDG_STATE_HOME="$TEST_HOME/.local/state" \
  bash "$ROOT/install.sh" >/dev/null
# Replace only the Termux-specific shebang in this disposable host test installation.
sed -i '1c#!/usr/bin/env bash' "$TEST_PREFIX/bin/android-devconsole"
HOME="$TEST_HOME" PREFIX="$TEST_PREFIX" \
  XDG_CONFIG_HOME="$TEST_HOME/.config" XDG_STATE_HOME="$TEST_HOME/.local/state" \
  bash "$TEST_PREFIX/bin/android-devconsole" --web > "$TMP/dashboard-start.log" 2>&1
HOME="$TEST_HOME" PREFIX="$TEST_PREFIX" \
  XDG_CONFIG_HOME="$TEST_HOME/.config" XDG_STATE_HOME="$TEST_HOME/.local/state" \
  python3 -c 'import urllib.request; d=urllib.request.urlopen("http://127.0.0.1:8765/api/health",timeout=3).read(); assert b"Android Termux DevConsole" in d'
HOME="$TEST_HOME" PREFIX="$TEST_PREFIX" \
  XDG_CONFIG_HOME="$TEST_HOME/.config" XDG_STATE_HOME="$TEST_HOME/.local/state" \
  bash "$TEST_PREFIX/bin/android-devconsole" --web-stop > /dev/null

printf 'PASS: shell syntax, installation, dashboard startup/shutdown and signing-profile safety checks.\n'
