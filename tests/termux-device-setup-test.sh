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

# The APKs below are ZIP-level fixtures for copy/version naming tests, not real
# Android packages. Stub SDK tools so host/Termux-installed validators cannot
# turn these fixture files into environment-dependent failures. Full APK
# structure, signature and metadata validation is covered by artifact-validation-test.py.
cat > "$FAKE_BIN/zipalign" <<'STUB'
#!/usr/bin/env bash
exit 0
STUB
cat > "$FAKE_BIN/apksigner" <<'STUB'
#!/usr/bin/env bash
printf '%s\\n' 'Verifies' 'Signer #1 certificate SHA-256 digest: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
STUB
cat > "$FAKE_BIN/aapt" <<'STUB'
#!/usr/bin/env bash
printf '%s\\n' "package: name='com.example.copytest' versionCode='1' versionName='1.0'"
STUB
chmod 755 "$FAKE_BIN/zipalign" "$FAKE_BIN/apksigner" "$FAKE_BIN/aapt"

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


# Verify version-suffixed APK copies go to the shared Downloads directory.
COPY_HOME="$TMP/copy-home"
COPY_CONFIG="$COPY_HOME/.config/android-devconsole"
COPY_PROJECT="$TMP/copy-project"
COPY_BUILD="$TMP/copy-build"
mkdir -p "$COPY_HOME/storage/downloads" "$COPY_CONFIG/profiles" "$COPY_PROJECT" \
  "$COPY_BUILD/outputs"
printf 'VERSION_NAME=3.5.105\nVERSION_CODE=270\n' > "$COPY_BUILD/version.properties"
write_test_apk() {
  python3 - "$1" "$2" <<'PY'
import sys
from zipfile import ZipFile, ZIP_STORED
with ZipFile(sys.argv[1], "w", ZIP_STORED) as package:
    package.writestr("AndroidManifest.xml", b"Termux export test manifest")
    package.writestr("classes.dex", b"dex test fixture")
    package.writestr("assets/test-payload.txt", sys.argv[2].encode())
PY
}
write_test_apk "$COPY_BUILD/outputs/app-debug.apk" "debug-apk-v1"
write_test_apk "$COPY_BUILD/outputs/app-release.apk" "release-apk-v1"
COPY_PROFILE="$COPY_CONFIG/profiles/copytest.conf"
cat > "$COPY_PROFILE" <<PROFILE
PROFILE_NAME="APK Copy Test"
PROJECT_DIR="$COPY_PROJECT"
BUILD_WORKTREE_DIR="$COPY_BUILD"
APK_RELATIVE_PATH="outputs/app-debug.apk"
RELEASE_APK_RELATIVE_PATH="outputs/app-release.apk"
PROFILE
printf '%s\n' "$COPY_PROFILE" > "$COPY_CONFIG/active-profile"

run_copy() {
  HOME="$COPY_HOME" PREFIX="$TEST_PREFIX" XDG_CONFIG_HOME="$COPY_HOME/.config" \
    ANDROID_DEVCONSOLE_CONFIG_ROOT="$COPY_CONFIG" \
    ANDROID_DEVCONSOLE_STATE_ROOT="$COPY_HOME/.local/state/android-devconsole" \
    ANDROID_DEVCONSOLE_NONINTERACTIVE=1 ANDROID_DEVCONSOLE_CONFIRM=1 \
    PATH="$FAKE_BIN:$PATH" bash "$ROOT/bin/android-devconsole" --web-action "$1"
}
run_copy copydebug > "$TMP/debug-copy.log"
run_copy copyrelease > "$TMP/release-copy.log"
cmp -s "$COPY_BUILD/outputs/app-debug.apk" "$COPY_HOME/storage/downloads/app-debug-3.5.105.apk"
cmp -s "$COPY_BUILD/outputs/app-release.apk" "$COPY_HOME/storage/downloads/app-release-3.5.105.apk"
grep -q 'APK_COPY_PATH=' "$TMP/debug-copy.log"
grep -q 'APK_COPY_PATH=' "$TMP/release-copy.log"

# Re-copying the same version replaces only the exported copy, not the build artifact.
write_test_apk "$COPY_BUILD/outputs/app-debug.apk" "debug-apk-v2"
run_copy copydebug > "$TMP/debug-recopy.log"
cmp -s "$COPY_BUILD/outputs/app-debug.apk" "$COPY_HOME/storage/downloads/app-debug-3.5.105.apk"

# A nested Gradle project must resolve its version from GRADLE_PROJECT_DIR,
# not only from the isolated worktree root.
NESTED_COPY_BUILD="$TMP/nested-copy-build"
NESTED_COPY_PROJECT="$TMP/nested-copy-project"
NESTED_COPY_APK="PodLink/app/build/outputs/apk/debug/app-debug.apk"
mkdir -p "$NESTED_COPY_PROJECT" "$NESTED_COPY_BUILD/PodLink/app/build/outputs/apk/debug"
printf 'VERSION_NAME=0.2.1\n' > "$NESTED_COPY_BUILD/PodLink/version.properties"
write_test_apk "$NESTED_COPY_BUILD/$NESTED_COPY_APK" "nested-debug-apk"
NESTED_COPY_PROFILE="$COPY_CONFIG/profiles/nestedcopy.conf"
cat > "$NESTED_COPY_PROFILE" <<PROFILE
PROFILE_NAME="Nested APK Copy Test"
PROJECT_DIR="$NESTED_COPY_PROJECT"
BUILD_WORKTREE_DIR="$NESTED_COPY_BUILD"
GRADLE_PROJECT_DIR="PodLink"
APK_RELATIVE_PATH="$NESTED_COPY_APK"
RELEASE_APK_RELATIVE_PATH="PodLink/app/build/outputs/apk/release/app-release.apk"
PROFILE
printf '%s\n' "$NESTED_COPY_PROFILE" > "$COPY_CONFIG/active-profile"
run_copy copydebug > "$TMP/nested-debug-copy.log"
cmp -s "$NESTED_COPY_BUILD/$NESTED_COPY_APK" "$COPY_HOME/storage/downloads/app-debug-0.2.1.apk"
grep -q 'APK_COPY_PATH=' "$TMP/nested-debug-copy.log"
printf '%s\n' "$COPY_PROFILE" > "$COPY_CONFIG/active-profile"

# Missing shared-storage setup is reported clearly without failing the build workflow itself.
mv "$COPY_HOME/storage" "$COPY_HOME/storage-disabled"
set +e
run_copy copyrelease > "$TMP/no-storage.log" 2>&1
copy_status=$?
set -e
[[ "$copy_status" -ne 0 ]]
grep -q 'termux-setup-storage' "$TMP/no-storage.log"

printf 'PASS: Termux APK APK export is versioned, safe to repeat and requires shared-storage permission; Termux file-sharing setup remains opt-in and persistent.\n'
