#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

TEST_HOME="$TMP/home"
TEST_PREFIX="$TMP/prefix"
FAKE_BIN="$TMP/fake-bin"
mkdir -p "$TEST_HOME/.termux" "$TEST_PREFIX/bin" "$FAKE_BIN"
cat > "$TEST_HOME/.termux/termux.properties" <<'PROPERTIES'
# Keep user settings unchanged.
hide-soft-keyboard-on-startup = true
allow-external-apps = false
# This commented example must remain commented.
# allow-external-apps = true
PROPERTIES

cat > "$FAKE_BIN/termux-open" <<'STUB'
#!/usr/bin/env bash
exit 0
STUB
cat > "$FAKE_BIN/termux-reload-settings" <<'STUB'
#!/usr/bin/env bash
printf 'reloaded\n' > "$HOME/reload-sentinel"
STUB
chmod 755 "$FAKE_BIN/termux-open" "$FAKE_BIN/termux-reload-settings"

run_setup() {
  local confirm_value=1
  if [[ $# -gt 0 ]]; then confirm_value="$1"; fi
  HOME="$TEST_HOME" PREFIX="$TEST_PREFIX" XDG_CONFIG_HOME="$TEST_HOME/.config" \
    ANDROID_DEVCONSOLE_CONFIG_ROOT="$TEST_HOME/.config/android-devconsole" \
    ANDROID_DEVCONSOLE_STATE_ROOT="$TEST_HOME/.local/state/android-devconsole" \
    ANDROID_DEVCONSOLE_NONINTERACTIVE=1 ANDROID_DEVCONSOLE_CONFIRM="$confirm_value" \
    PATH="$FAKE_BIN:$PATH" bash "$ROOT/bin/android-devconsole" --web-action fileshare
}

run_setup 1 > "$TMP/first.log"
PROPERTIES="$TEST_HOME/.termux/termux.properties"
[[ "$(grep -Ec '^[[:space:]]*allow-external-apps[[:space:]]*=[[:space:]]*true([[:space:]]*(#.*)?)?$' "$PROPERTIES")" == 1 ]]
grep -q '^hide-soft-keyboard-on-startup = true$' "$PROPERTIES"
grep -q '^# allow-external-apps = true$' "$PROPERTIES"
[[ -f "$TEST_HOME/reload-sentinel" ]]
[[ "$(stat -c '%a' "$TEST_HOME/.termux")" == 700 ]]
[[ "$(stat -c '%a' "$PROPERTIES")" == 600 ]]

# Re-running is idempotent and keeps exactly one active property.
run_setup 1 > "$TMP/second.log"
[[ "$(grep -Ec '^[[:space:]]*allow-external-apps[[:space:]]*=[[:space:]]*true([[:space:]]*(#.*)?)?$' "$PROPERTIES")" == 1 ]]

# A declined opt-in must not change an existing false setting.
DECLINE_HOME="$TMP/decline-home"
mkdir -p "$DECLINE_HOME/.termux"
printf 'allow-external-apps = false\n' > "$DECLINE_HOME/.termux/termux.properties"
HOME="$DECLINE_HOME" PREFIX="$TEST_PREFIX" XDG_CONFIG_HOME="$DECLINE_HOME/.config" \
  ANDROID_DEVCONSOLE_CONFIG_ROOT="$DECLINE_HOME/.config/android-devconsole" \
  ANDROID_DEVCONSOLE_STATE_ROOT="$DECLINE_HOME/.local/state/android-devconsole" \
  ANDROID_DEVCONSOLE_NONINTERACTIVE=1 ANDROID_DEVCONSOLE_CONFIRM=0 \
  PATH="$FAKE_BIN:$PATH" bash "$ROOT/bin/android-devconsole" --web-action fileshare > "$TMP/declined.log"
grep -q '^allow-external-apps = false$' "$DECLINE_HOME/.termux/termux.properties"
! grep -q '^allow-external-apps = true$' "$DECLINE_HOME/.termux/termux.properties"

printf 'PASS: Termux APK file-sharing setup is opt-in, persistent, idempotent and preserves existing settings.\n'
