#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

bash -n "$ROOT/bin/android-devconsole"
bash -n "$ROOT/install.sh"
python3 -m py_compile "$ROOT/web/server.py"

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
HOME="$TMP/termux-home" XDG_CONFIG_HOME="$TMP/termux-home/.config" PREFIX="$TMP/prefix" bash "$ROOT/install.sh" >/dev/null
PROFILE="$TMP/termux-home/.config/android-devconsole/profiles/localvault.conf"
[[ -x "$TMP/prefix/bin/android-devconsole" ]]
[[ -s "$TMP/prefix/share/android-devconsole/web/server.py" ]]
[[ -s "$TMP/prefix/share/android-devconsole/web/index.html" ]]
[[ -s "$TMP/prefix/share/android-devconsole/web/manifest.webmanifest" ]]
[[ -s "$TMP/prefix/share/android-devconsole/web/app-icon.svg" ]]
[[ -x "$TMP/termux-home/.shortcuts/Android Dev Console" ]]
[[ "$(stat -c '%a' "$PROFILE")" == 600 ]]
printf '# preserve-existing-profile\n' >> "$PROFILE"
HOME="$TMP/termux-home" XDG_CONFIG_HOME="$TMP/termux-home/.config" PREFIX="$TMP/prefix" bash "$ROOT/install.sh" >/dev/null
grep -q '^# preserve-existing-profile$' "$PROFILE"

# A failed mid-transaction upgrade must restore the previous runtime files.
ROLLBACK_SOURCE="$TMP/rollback-source"
cp -a "$ROOT" "$ROLLBACK_SOURCE"
printf '\n# rollback-upgrade-sentinel\n' >> "$ROLLBACK_SOURCE/bin/android-devconsole"
printf '\n# rollback-upgrade-sentinel\n' >> "$ROLLBACK_SOURCE/web/server.py"
INSTALL_CLI="$TMP/prefix/bin/android-devconsole"
INSTALL_SERVER="$TMP/prefix/share/android-devconsole/web/server.py"
INSTALL_HTML="$TMP/prefix/share/android-devconsole/web/index.html"
BEFORE_CLI="$(sha256sum "$INSTALL_CLI" | cut -d' ' -f1)"
BEFORE_SERVER="$(sha256sum "$INSTALL_SERVER" | cut -d' ' -f1)"
BEFORE_HTML="$(sha256sum "$INSTALL_HTML" | cut -d' ' -f1)"
FAIL_BIN="$TMP/fail-bin"
mkdir -p "$FAIL_BIN"
REAL_MV="$(command -v mv)"
cat > "$FAIL_BIN/mv" <<'SH'
#!/usr/bin/env bash
if [[ "${1:-}" == "-f" && "${2:-}" == "--" && "${3:-}" == *.stage.* ]]; then
  count="$(cat "$INSTALL_MV_COUNT_FILE" 2>/dev/null || printf 0)"
  count=$((count + 1))
  printf "%s" "$count" > "$INSTALL_MV_COUNT_FILE"
  if (( count == 10 )); then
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
[[ "$(cat "$TMP/install-mv-count")" == 10 ]]
[[ "$(sha256sum "$INSTALL_CLI" | cut -d' ' -f1)" == "$BEFORE_CLI" ]]
[[ "$(sha256sum "$INSTALL_SERVER" | cut -d' ' -f1)" == "$BEFORE_SERVER" ]]
[[ "$(sha256sum "$INSTALL_HTML" | cut -d' ' -f1)" == "$BEFORE_HTML" ]]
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
bash "$ROOT/tests/termux-device-setup-test.sh"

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
  python3 -c 'import urllib.request; d=urllib.request.urlopen("http://127.0.0.1:8765/api/health",timeout=3).read(); assert b"DevConsole Studio" in d'
HOME="$TEST_HOME" PREFIX="$TEST_PREFIX" \
  XDG_CONFIG_HOME="$TEST_HOME/.config" XDG_STATE_HOME="$TEST_HOME/.local/state" \
  bash "$TEST_PREFIX/bin/android-devconsole" --web-stop > /dev/null

printf 'PASS: shell syntax, installation, dashboard startup/shutdown and signing-profile safety checks.\n'

# A failed mid-transaction upgrade must restore the previous runtime files.
ROLLBACK_SOURCE="$TMP/rollback-source"
cp -a "$ROOT" "$ROLLBACK_SOURCE"
printf '\n# rollback-upgrade-sentinel\n' >> "$ROLLBACK_SOURCE/bin/android-devconsole"
printf '\n# rollback-upgrade-sentinel\n' >> "$ROLLBACK_SOURCE/web/server.py"
INSTALL_CLI="$TMP/prefix/bin/android-devconsole"
INSTALL_SERVER="$TMP/prefix/share/android-devconsole/web/server.py"
INSTALL_HTML="$TMP/prefix/share/android-devconsole/web/index.html"
BEFORE_CLI="$(sha256sum "$INSTALL_CLI" | cut -d' ' -f1)"
BEFORE_SERVER="$(sha256sum "$INSTALL_SERVER" | cut -d' ' -f1)"
BEFORE_HTML="$(sha256sum "$INSTALL_HTML" | cut -d' ' -f1)"
FAIL_BIN="$TMP/fail-bin"
mkdir -p "$FAIL_BIN"
REAL_MV="$(command -v mv)"
cat > "$FAIL_BIN/mv" <<'SH'
#!/usr/bin/env bash
source_path="${@: -2:1}"
target_path="${@: -1}"
if [[ "$source_path" == *.stage.* && "$target_path" == */tools/setup-aapt2-compat.sh && ! -e "$INSTALL_FAIL_MARKER" ]]; then
  : > "$INSTALL_FAIL_MARKER"
  printf 'Injected install failure for rollback regression test.\n' >&2
  exit 73
fi
exec "$REAL_MV" "$@"
SH
chmod 755 "$FAIL_BIN/mv"
if HOME="$TMP/termux-home" XDG_CONFIG_HOME="$TMP/termux-home/.config" PREFIX="$TMP/prefix" REAL_MV="$REAL_MV" INSTALL_FAIL_MARKER="$TMP/install-fail-once" PATH="$FAIL_BIN:$PATH" bash "$ROLLBACK_SOURCE/install.sh" > "$TMP/rollback-install.log" 2>&1; then
  echo 'FAIL: installer unexpectedly succeeded during the injected mid-transaction failure.' >&2
  exit 1
fi
[[ "$(sha256sum "$INSTALL_CLI" | cut -d' ' -f1)" == "$BEFORE_CLI" ]]
[[ "$(sha256sum "$INSTALL_SERVER" | cut -d' ' -f1)" == "$BEFORE_SERVER" ]]
[[ "$(sha256sum "$INSTALL_HTML" | cut -d' ' -f1)" == "$BEFORE_HTML" ]]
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
bash "$ROOT/tests/termux-device-setup-test.sh"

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
  python3 -c 'import urllib.request; d=urllib.request.urlopen("http://127.0.0.1:8765/api/health",timeout=3).read(); assert b"DevConsole Studio" in d'
HOME="$TEST_HOME" PREFIX="$TEST_PREFIX" \
  XDG_CONFIG_HOME="$TEST_HOME/.config" XDG_STATE_HOME="$TEST_HOME/.local/state" \
  bash "$TEST_PREFIX/bin/android-devconsole" --web-stop > /dev/null

printf 'PASS: shell syntax, installation, dashboard startup/shutdown and signing-profile safety checks.\n'
 "$PROFILE"

# A failed mid-transaction upgrade must restore the previous runtime files.
ROLLBACK_SOURCE="$TMP/rollback-source"
cp -a "$ROOT" "$ROLLBACK_SOURCE"
printf '\n# rollback-upgrade-sentinel\n' >> "$ROLLBACK_SOURCE/bin/android-devconsole"
printf '\n# rollback-upgrade-sentinel\n' >> "$ROLLBACK_SOURCE/web/server.py"
INSTALL_CLI="$TMP/prefix/bin/android-devconsole"
INSTALL_SERVER="$TMP/prefix/share/android-devconsole/web/server.py"
INSTALL_HTML="$TMP/prefix/share/android-devconsole/web/index.html"
BEFORE_CLI="$(sha256sum "$INSTALL_CLI" | cut -d' ' -f1)"
BEFORE_SERVER="$(sha256sum "$INSTALL_SERVER" | cut -d' ' -f1)"
BEFORE_HTML="$(sha256sum "$INSTALL_HTML" | cut -d' ' -f1)"
FAIL_BIN="$TMP/fail-bin"
mkdir -p "$FAIL_BIN"
REAL_MV="$(command -v mv)"
cat > "$FAIL_BIN/mv" <<'SH'
#!/usr/bin/env bash
source_path="${@: -2:1}"
target_path="${@: -1}"
if [[ "$source_path" == *.stage.* && "$target_path" == */tools/setup-aapt2-compat.sh && ! -e "$INSTALL_FAIL_MARKER" ]]; then
  : > "$INSTALL_FAIL_MARKER"
  printf 'Injected install failure for rollback regression test.\n' >&2
  exit 73
fi
exec "$REAL_MV" "$@"
SH
chmod 755 "$FAIL_BIN/mv"
if HOME="$TMP/termux-home" XDG_CONFIG_HOME="$TMP/termux-home/.config" PREFIX="$TMP/prefix" \
   REAL_MV="$REAL_MV" INSTALL_FAIL_MARKER="$TMP/install-fail-once" PATH="$FAIL_BIN:$PATH" \
   bash "$ROLLBACK_SOURCE/install.sh" > "$TMP/rollback-install.log" 2>&1; then
  echo 'FAIL: installer unexpectedly succeeded during the injected mid-transaction failure.' >&2
  exit 1
fi
[[ "$(sha256sum "$INSTALL_CLI" | cut -d' ' -f1)" == "$BEFORE_CLI" ]]
[[ "$(sha256sum "$INSTALL_SERVER" | cut -d' ' -f1)" == "$BEFORE_SERVER" ]]
[[ "$(sha256sum "$INSTALL_HTML" | cut -d' ' -f1)" == "$BEFORE_HTML" ]]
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
bash "$ROOT/tests/termux-device-setup-test.sh"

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
  python3 -c 'import urllib.request; d=urllib.request.urlopen("http://127.0.0.1:8765/api/health",timeout=3).read(); assert b"DevConsole Studio" in d'
HOME="$TEST_HOME" PREFIX="$TEST_PREFIX" \
  XDG_CONFIG_HOME="$TEST_HOME/.config" XDG_STATE_HOME="$TEST_HOME/.local/state" \
  bash "$TEST_PREFIX/bin/android-devconsole" --web-stop > /dev/null

printf 'PASS: shell syntax, installation, dashboard startup/shutdown and signing-profile safety checks.\n'
 "$PROFILE"

# A failed mid-transaction upgrade must restore the previous runtime files.
ROLLBACK_SOURCE="$TMP/rollback-source"
cp -a "$ROOT" "$ROLLBACK_SOURCE"
printf '\n# rollback-upgrade-sentinel\n' >> "$ROLLBACK_SOURCE/bin/android-devconsole"
printf '\n# rollback-upgrade-sentinel\n' >> "$ROLLBACK_SOURCE/web/server.py"
INSTALL_CLI="$TMP/prefix/bin/android-devconsole"
INSTALL_SERVER="$TMP/prefix/share/android-devconsole/web/server.py"
INSTALL_HTML="$TMP/prefix/share/android-devconsole/web/index.html"
BEFORE_CLI="$(sha256sum "$INSTALL_CLI" | cut -d' ' -f1)"
BEFORE_SERVER="$(sha256sum "$INSTALL_SERVER" | cut -d' ' -f1)"
BEFORE_HTML="$(sha256sum "$INSTALL_HTML" | cut -d' ' -f1)"
FAIL_BIN="$TMP/fail-bin"
mkdir -p "$FAIL_BIN"
REAL_MV="$(command -v mv)"
cat > "$FAIL_BIN/mv" <<'SH'
#!/usr/bin/env bash
source_path="${@: -2:1}"
target_path="${@: -1}"
if [[ "$source_path" == *.stage.* && "$target_path" == */tools/setup-aapt2-compat.sh && ! -e "$INSTALL_FAIL_MARKER" ]]; then
  : > "$INSTALL_FAIL_MARKER"
  printf 'Injected install failure for rollback regression test.\n' >&2
  exit 73
fi
exec "$REAL_MV" "$@"
SH
chmod 755 "$FAIL_BIN/mv"
if HOME="$TMP/termux-home" XDG_CONFIG_HOME="$TMP/termux-home/.config" PREFIX="$TMP/prefix" \\
   REAL_MV="$REAL_MV" INSTALL_FAIL_MARKER="$TMP/install-fail-once" PATH="$FAIL_BIN:$PATH" \\
   bash "$ROLLBACK_SOURCE/install.sh" > "$TMP/rollback-install.log" 2>&1; then
  echo 'FAIL: installer unexpectedly succeeded during the injected mid-transaction failure.' >&2
  exit 1
fi
[[ "$(sha256sum "$INSTALL_CLI" | cut -d' ' -f1)" == "$BEFORE_CLI" ]]
[[ "$(sha256sum "$INSTALL_SERVER" | cut -d' ' -f1)" == "$BEFORE_SERVER" ]]
[[ "$(sha256sum "$INSTALL_HTML" | cut -d' ' -f1)" == "$BEFORE_HTML" ]]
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
bash "$ROOT/tests/termux-device-setup-test.sh"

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
  python3 -c 'import urllib.request; d=urllib.request.urlopen("http://127.0.0.1:8765/api/health",timeout=3).read(); assert b"DevConsole Studio" in d'
HOME="$TEST_HOME" PREFIX="$TEST_PREFIX" \
  XDG_CONFIG_HOME="$TEST_HOME/.config" XDG_STATE_HOME="$TEST_HOME/.local/state" \
  bash "$TEST_PREFIX/bin/android-devconsole" --web-stop > /dev/null

printf 'PASS: shell syntax, installation, dashboard startup/shutdown and signing-profile safety checks.\n'
