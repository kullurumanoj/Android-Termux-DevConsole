#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
command -v keytool >/dev/null 2>&1 || { echo "SKIP: keytool is not installed; local signing integration test needs a JDK."; exit 0; }
TMP="$(mktemp -d)"
trap 'status=$?; if ((status != 0)); then
  echo "SIGNING_TEST_DEBUG: failing command context"
  for output in "$TMP"/console-output "$TMP"/web-*-output "$TMP"/install-*-output; do
    [[ -f "$output" ]] || continue
    echo "--- $output"
    tail -n 60 "$output" || true
  done
  if [[ -f "$TMP/apksigner-verifications" ]]; then
    echo "--- apksigner verification calls"
    cat "$TMP/apksigner-verifications" || true
  fi
fi
rm -rf "$TMP"
exit "$status"' EXIT
mkdir -p "$TMP/bin" "$TMP/repo" "$TMP/worktree"

cat > "$TMP/bin/bundletool" <<'BUNDLETOOL'
#!/usr/bin/env python3
import sys
if len(sys.argv) > 1 and sys.argv[1] == "validate":
    raise SystemExit(0)
if len(sys.argv) > 1 and sys.argv[1] == "dump":
    print('<manifest package="com.example.signingtest" android:versionCode="1" android:versionName="1.0"/>')
    raise SystemExit(0)
raise SystemExit(2)
BUNDLETOOL
chmod 755 "$TMP/bin/bundletool"
BUNDLETOOL_SHA256="$(python3 -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$TMP/bin/bundletool")"

# Generate a throwaway test-only JKS; these credentials are disposable fixtures.
# JKS is explicit because keytool defaults to PKCS12 on modern JDKs. PKCS12
# ignores a distinct -keypass, while this test intentionally exercises separate
# store and private-key passwords through DevConsole and jarsigner.
keytool -genkeypair -noprompt -storetype JKS -alias devconsole-test -keyalg RSA -keysize 2048 \
  -keystore "$TMP/downloaded-test.jks" -storepass test-store-pass -keypass test-key-pass \
  -dname 'CN=DevConsole Test' -validity 2 >/dev/null 2>&1

# Unsigned mode must not receive the configured local signing secrets. The AAB
# validator nevertheless requires a JAR-signed bundle in every mode, so the fake
# project uses this separate disposable key as its own test-only bundle signing
# configuration. This does not exercise or persist DevConsole local credentials.
keytool -genkeypair -noprompt -storetype JKS -alias devconsole-unsigned-test -keyalg RSA -keysize 2048 \
  -keystore "$TMP/unsigned-aab-test.jks" -storepass unsigned-aab-pass -keypass unsigned-aab-pass \
  -dname 'CN=DevConsole Unsigned Fixture' -validity 3650 >/dev/null 2>&1

for repo_dir in "$TMP/repo" "$TMP/worktree"; do
  git -C "$repo_dir" init -q
  git -C "$repo_dir" -c user.name=DevConsole -c user.email=devconsole@example.invalid \
    commit --allow-empty -qm 'test fixture'
done

cat > "$TMP/worktree/gradlew" <<'GRADLE'
#!/usr/bin/env bash
set -Eeuo pipefail
if [[ -n "${LOCALVAULT_KEYSTORE_PATH:-}" ]]; then
  [[ -s "$LOCALVAULT_KEYSTORE_PATH" ]]
  [[ "$LOCALVAULT_KEYSTORE_PASSWORD" == 'test-store-pass' ]]
  [[ "$LOCALVAULT_KEY_ALIAS" == 'devconsole-test' ]]
  [[ "$LOCALVAULT_KEY_PASSWORD" == 'test-key-pass' ]]
  printf 'SIGNING_ENV_OK\n'
  printf 'DEBUG store=%s key=%s\n' "$LOCALVAULT_KEYSTORE_PASSWORD" "$LOCALVAULT_KEY_PASSWORD"
else
  [[ ! ${LOCALVAULT_KEYSTORE_PATH+x} && ! ${LOCALVAULT_KEYSTORE_PASSWORD+x} && ! ${LOCALVAULT_KEY_ALIAS+x} && ! ${LOCALVAULT_KEY_PASSWORD+x} ]]
  printf 'UNSIGNED_ENV_OK\n'
fi
mkdir -p app/build/outputs/apk/release app/build/outputs/bundle/release
python3 - <<'PY'
from pathlib import Path
from zipfile import ZipFile, ZIP_STORED
apk = Path("app/build/outputs/apk/release/app-release.apk")
with ZipFile(apk, "w", ZIP_STORED) as package:
    package.writestr("AndroidManifest.xml", b"test manifest")
    package.writestr("classes.dex", b"dex test fixture")
import os
from zipfile import ZipFile
unsigned = Path("app/build/outputs/bundle/release/app-release-unsigned.aab")
with ZipFile(unsigned, "w") as package:
    package.writestr("BundleConfig.pb", b"test bundle config")
    package.writestr("base/manifest/AndroidManifest.xml", b'<manifest package="com.example.signingtest"/>')
import subprocess
import sys
if os.environ.get("LOCALVAULT_KEYSTORE_PATH"):
    # Local mode must use the exact keystore credentials provided by DevConsole.
    signing_keystore = os.environ["LOCALVAULT_KEYSTORE_PATH"]
    signing_store_password = os.environ["LOCALVAULT_KEYSTORE_PASSWORD"]
    signing_key_password = os.environ["LOCALVAULT_KEY_PASSWORD"]
    signing_alias = os.environ["LOCALVAULT_KEY_ALIAS"]
else:
    # Unsigned mode proves DevConsole did not inject local secrets. The fake
    # project still signs its AAB with its independent, disposable test key
    # because the production AAB validator requires a valid JAR signature.
    signing_keystore = str(Path.home() / "unsigned-aab-test.jks")
    signing_store_password = "unsigned-aab-pass"
    signing_key_password = "unsigned-aab-pass"
    signing_alias = "devconsole-unsigned-test"

result = subprocess.run([
    "jarsigner", "-keystore", signing_keystore,
    "-storepass", signing_store_password,
    "-keypass", signing_key_password,
    "-signedjar", "app/build/outputs/bundle/release/app-release.aab",
    str(unsigned), signing_alias,
], check=False, capture_output=True, text=True)
if result.returncode:
    if result.stdout:
        print(result.stdout, end="")
    if result.stderr:
        print(result.stderr, file=sys.stderr, end="")
    raise SystemExit(result.returncode)
unsigned.unlink(missing_ok=True)
PY
GRADLE
chmod +x "$TMP/worktree/gradlew"

# Release signing deliberately requires a verified official Gradle wrapper
# distribution. Keep this integration test hermetic by seeding a tiny test-only
# distribution ZIP whose SHA-256 is pinned in the fixture's wrapper properties.
# The archive contains the same fake launcher above, so the production
# distribution manager and JDK resolver are exercised without a network fetch.
GRADLE_VERSION="9.5.0"
GRADLE_VERSION_DIR="gradle-$GRADLE_VERSION"
GRADLE_DISTRIBUTION_NAME="$GRADLE_VERSION_DIR-bin.zip"
GRADLE_DISTRIBUTION_CACHE="$TMP/state/gradle-distributions/distributions"
GRADLE_WRAPPER_PROPERTIES="$TMP/worktree/gradle/wrapper/gradle-wrapper.properties"
mkdir -p "$TMP/worktree/gradle/wrapper" "$GRADLE_DISTRIBUTION_CACHE"
printf 'distributionUrl=https\\://services.gradle.org/distributions/%s\n' \
  "$GRADLE_DISTRIBUTION_NAME" > "$GRADLE_WRAPPER_PROPERTIES"

python3 - "$TMP/worktree/gradlew" "$GRADLE_DISTRIBUTION_CACHE/$GRADLE_DISTRIBUTION_NAME" "$GRADLE_VERSION_DIR" <<'PY'
import stat
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

launcher = Path(sys.argv[1]).read_bytes()
distribution = Path(sys.argv[2])
version_dir = sys.argv[3]
launcher_entry = ZipInfo(f"{version_dir}/bin/gradle")
launcher_entry.create_system = 3
launcher_entry.external_attr = (stat.S_IFREG | 0o755) << 16
with ZipFile(distribution, "w", compression=ZIP_DEFLATED) as archive:
    archive.writestr(launcher_entry, launcher)
PY

GRADLE_DISTRIBUTION_SHA256="$(python3 -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' \
  "$GRADLE_DISTRIBUTION_CACHE/$GRADLE_DISTRIBUTION_NAME")"
printf 'distributionSha256Sum=%s\n' "$GRADLE_DISTRIBUTION_SHA256" >> "$GRADLE_WRAPPER_PROPERTIES"
printf '%s\n' "$GRADLE_DISTRIBUTION_SHA256" > "$GRADLE_DISTRIBUTION_CACHE/$GRADLE_DISTRIBUTION_NAME.sha256"
chmod 600 "$GRADLE_WRAPPER_PROPERTIES" \
  "$GRADLE_DISTRIBUTION_CACHE/$GRADLE_DISTRIBUTION_NAME" \
  "$GRADLE_DISTRIBUTION_CACHE/$GRADLE_DISTRIBUTION_NAME.sha256"

cat > "$TMP/bin/gh" <<'GH'
#!/usr/bin/env bash
set -Eeuo pipefail
case "${1:-} ${2:-}" in
  'auth status') exit 0 ;;
  'secret set')
    name="${3:?secret name missing}"
    case "$name" in
      LOCALVAULT_KEYSTORE_BASE64|LOCALVAULT_KEYSTORE_PASSWORD|LOCALVAULT_KEY_ALIAS|LOCALVAULT_KEY_PASSWORD) ;;
      *) echo "unexpected secret name: $name" >&2; exit 2 ;;
    esac
    cat > "$DEVCONSOLE_GH_CAPTURE/$name"
    printf 'saved %s\n' "$name"
    ;;
  'workflow run')
    printf '%s\n' "$*" > "$DEVCONSOLE_GH_CAPTURE/workflow-dispatch"
    printf 'queued\n'
    ;;
  *) echo "unexpected gh invocation: $*" >&2; exit 2 ;;
esac
GH
chmod +x "$TMP/bin/gh"
cat > "$TMP/bin/zipalign" <<'ZIPALIGN'
#!/usr/bin/env bash
set -Eeuo pipefail
[[ "${1:-}" == -c && "${2:-}" == -v && "${3:-}" == 4 ]]
apk="${@: -1}"
[[ -s "$apk" ]]
ZIPALIGN
chmod +x "$TMP/bin/zipalign"
cat > "$TMP/bin/aapt" <<'AAPT'
#!/usr/bin/env bash
set -Eeuo pipefail
[[ "${1:-}" == dump && "${2:-}" == badging ]]
printf "package: name='com.example.signingtest' versionCode='1' versionName='1.0'\\n"
AAPT
chmod +x "$TMP/bin/aapt"
cat > "$TMP/bin/apksigner" <<'APKSIGNER'
#!/usr/bin/env bash
set -Eeuo pipefail
apk="${@: -1}"
[[ -n "$apk" && -s "$apk" ]]
printf 'verify %s\\n' "$apk" >> "$DEVCONSOLE_APKSIGNER_LOG"
case " $* " in
  *" --print-certs "*) printf 'Signer #1 certificate SHA-256 digest: %064d\\n' 0 ;;
esac
exit 0
APKSIGNER
chmod +x "$TMP/bin/apksigner"
mkdir -p "$TMP/gh-capture"
: > "$TMP/apksigner-verifications"
export DEVCONSOLE_APKSIGNER_LOG="$TMP/apksigner-verifications"

# Simulate a stale/corrupt APK left in Gradle's outputs. DevConsole must invalidate
# this artifact before Gradle runs, so packageRelease cannot stay falsely UP-TO-DATE.
mkdir -p "$TMP/worktree/app/build/outputs/apk/release"
printf 'stale non-APK output' > "$TMP/worktree/app/build/outputs/apk/release/app-release.apk"

cat > "$TMP/profile.conf" <<PROFILE
PROFILE_NAME="Signing Test"
GITHUB_REPO="example/SigningTest"
PROJECT_DIR="$TMP/repo"
REMOTE_NAME="origin"
TARGET_BRANCH="main"
BUILD_WORKTREE_DIR="$TMP/worktree"
GRADLE_BUILD_TASKS=":app:assembleDebug"
GRADLE_RELEASE_TASKS=":app:assembleRelease :app:bundleRelease"
GRADLE_ARGS="--no-daemon"
APK_RELATIVE_PATH="app/build/outputs/apk/debug/app-debug.apk"
RELEASE_APK_RELATIVE_PATH="app/build/outputs/apk/release/app-release.apk"
RELEASE_AAB_RELATIVE_PATH="app/build/outputs/bundle/release/app-release.aab"
BUNDLETOOL_PATH="$TMP/bin/bundletool"
BUNDLETOOL_SHA256="$BUNDLETOOL_SHA256"
ANDROID_PACKAGE="com.example.signingtest"
GITHUB_SIGNING_ENVIRONMENT="production-release"
GITHUB_RELEASE_WORKFLOW="release-signed.yml"
GITHUB_RELEASE_REF="main"
PROFILE

CONFIG="$TMP/config"
mkdir -p "$CONFIG/profiles"
cp "$TMP/profile.conf" "$CONFIG/profiles/signing-test.conf"
chmod 600 "$CONFIG/profiles/signing-test.conf"
printf '%s\n' "$CONFIG/profiles/signing-test.conf" > "$CONFIG/active-profile"

# Grant the test project explicit consent before exercising local Release signing.
# This uses DevConsole's real trust helper and exact repository/branch/commit/tree
# identity; it does not bypass the production trust gate.
TRUST_HELPER="$ROOT/web/project_security.py"
TRUST_COMMIT="$(git -C "$TMP/worktree" rev-parse HEAD)"
TRUST_ARGS=(
  --config-root "$CONFIG"
  --profile signing-test
  --repo example/SigningTest
  --branch main
  --commit "$TRUST_COMMIT"
  --project-dir "$TMP/worktree"
)
set +e
TRUST_STATUS="$(python3 "$TRUST_HELPER" status "${TRUST_ARGS[@]}" --json)"
trust_status_exit=$?
set -e
# Status 3 means the fixture is not trusted yet, which is expected before acceptance.
[[ "$trust_status_exit" -eq 3 ]]
TRUST_IDENTITY="$(printf '%s' "$TRUST_STATUS" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("identity", ""))')"
[[ "$TRUST_IDENTITY" =~ ^[0-9a-f]{64}$ ]]
python3 "$TRUST_HELPER" accept "${TRUST_ARGS[@]}" --identity "$TRUST_IDENTITY" >/dev/null
python3 "$TRUST_HELPER" status "${TRUST_ARGS[@]}" --json | \
  python3 -c 'import json,sys; assert json.load(sys.stdin).get("trusted") is True'


# Drive the real menu: configure local keystore, select Local mode, run Release,
# write four GitHub environment secrets, choose GitHub mode, then dispatch.
# Fallback messages and main-menu pauses consume the blank "continue" lines.
cat > "$TMP/menu-input" <<INPUT
6
~/downloaded-test.jks
devconsole-test
test-store-pass


5
1


4
y
test-store-pass
test-key-pass


5
3


4


7
y

test-store-pass
devconsole-test
test-key-pass


5
2


4
y


18
INPUT

HOME="$TMP" \
DEVCONSOLE_GH_CAPTURE="$TMP/gh-capture" \
DEVCONSOLE_APKSIGNER_LOG="$TMP/apksigner-verifications" \
ANDROID_DEVCONSOLE_CONFIG_ROOT="$CONFIG" \
ANDROID_DEVCONSOLE_STATE_ROOT="$TMP/state" \
PATH="$TMP/bin:$PATH" \
  bash "$ROOT/bin/android-devconsole" --terminal < "$TMP/menu-input" > "$TMP/console-output" 2>&1

PRIVATE_COPY="$CONFIG/signing/keystores/signing-test/downloaded-test.jks"
[[ -s "$PRIVATE_COPY" ]]
cmp -s "$TMP/downloaded-test.jks" "$PRIVATE_COPY"
[[ "$(stat -c '%a' "$PRIVATE_COPY")" == 600 ]]
[[ "$(stat -c '%a' "$CONFIG/signing/signing-test.conf")" == 600 ]]
grep -q 'SIGNING_ENV_OK' "$TMP/state/logs"/*-release-gradle.log
grep -q 'Project wrapper requests gradle-9.5.0 (bin)' "$TMP/state/logs"/*-release-gradle.log
grep -q 'Reusing SHA-256-verified persistent cache' "$TMP/state/logs"/*-release-gradle.log
grep -q '\[REDACTED\]' "$TMP/state/logs"/*-release-gradle.log
grep -q 'UNSIGNED_ENV_OK' "$TMP/state/logs"/*-release-gradle.log
[[ -s "$TMP/apksigner-verifications" ]] || {
  echo "Local Release signing mode did not verify the generated APK signature." >&2
  exit 1
}
grep -q 'Existing Release APK failed integrity validation; removing only that APK' "$TMP/console-output"

# Ensure secrets are transmitted unchanged to the mocked GitHub CLI and are not
# persisted into the local profile or signing-state file.
base64 < "$TMP/downloaded-test.jks" | tr -d '\r\n' > "$TMP/expected-keystore-base64"
cmp -s "$TMP/expected-keystore-base64" "$TMP/gh-capture/LOCALVAULT_KEYSTORE_BASE64"
[[ "$(cat "$TMP/gh-capture/LOCALVAULT_KEYSTORE_PASSWORD")" == 'test-store-pass' ]]
[[ "$(cat "$TMP/gh-capture/LOCALVAULT_KEY_ALIAS")" == 'devconsole-test' ]]
[[ "$(cat "$TMP/gh-capture/LOCALVAULT_KEY_PASSWORD")" == 'test-key-pass' ]]
grep -q 'workflow run release-signed.yml --repo example/SigningTest --ref main' "$TMP/gh-capture/workflow-dispatch"
! grep -R -E 'test-store-pass|test-key-pass' "$CONFIG/profiles" "$CONFIG/signing" "$TMP/state/logs" >/dev/null

# Exercise the new non-interactive actions used by the mobile dashboard.
printf '%s\n' "$TMP/downloaded-test.jks" 'devconsole-test' 'test-store-pass' | \
  HOME="$TMP" ANDROID_DEVCONSOLE_CONFIG_ROOT="$CONFIG" ANDROID_DEVCONSOLE_STATE_ROOT="$TMP/state" \
  ANDROID_DEVCONSOLE_NONINTERACTIVE=1 bash "$ROOT/bin/android-devconsole" --web-action localkey > "$TMP/web-localkey-output" 2>&1
grep -q 'Local keystore configured' "$TMP/web-localkey-output"
printf 'local\n' | \
  HOME="$TMP" ANDROID_DEVCONSOLE_CONFIG_ROOT="$CONFIG" ANDROID_DEVCONSOLE_STATE_ROOT="$TMP/state" \
  ANDROID_DEVCONSOLE_NONINTERACTIVE=1 bash "$ROOT/bin/android-devconsole" --web-action signmode > "$TMP/web-signmode-output" 2>&1
grep -q 'Signing mode saved' "$TMP/web-signmode-output"
printf '%s\n' 'test-store-pass' 'test-key-pass' | \
  HOME="$TMP" ANDROID_DEVCONSOLE_CONFIG_ROOT="$CONFIG" ANDROID_DEVCONSOLE_STATE_ROOT="$TMP/state" \
  DEVCONSOLE_APKSIGNER_LOG="$TMP/apksigner-verifications" \
  PATH="$TMP/bin:$PATH" \
  ANDROID_DEVCONSOLE_NONINTERACTIVE=1 ANDROID_DEVCONSOLE_CONFIRM=1 \
  bash "$ROOT/bin/android-devconsole" --web-action release > "$TMP/web-release-output" 2>&1
grep -q 'Release build succeeded' "$TMP/web-release-output"
grep -q '\[REDACTED\]' "$TMP/state/logs"/*-release-gradle.log

# A symlinked parent directory must not let invalid-APK cleanup delete outside the worktree.
release_dir="$TMP/worktree/app/build/outputs/apk/release"
mv "$release_dir" "${release_dir}-real"
mkdir -p "$TMP/external-release"
printf 'external protected file' > "$TMP/external-release/app-release.apk"
ln -s "$TMP/external-release" "$release_dir"
if printf '%s\n' 'test-store-pass' 'test-key-pass' | \
  HOME="$TMP" ANDROID_DEVCONSOLE_CONFIG_ROOT="$CONFIG" ANDROID_DEVCONSOLE_STATE_ROOT="$TMP/state" \
  DEVCONSOLE_APKSIGNER_LOG="$TMP/apksigner-verifications" PATH="$TMP/bin:$PATH" \
  ANDROID_DEVCONSOLE_NONINTERACTIVE=1 ANDROID_DEVCONSOLE_CONFIRM=1 \
  bash "$ROOT/bin/android-devconsole" --web-action release > "$TMP/web-release-symlink-output" 2>&1; then
  echo "Expected Release build to refuse an APK path through a symlinked parent." >&2
  exit 1
fi
grep -q 'Unsafe Release APK path' "$TMP/web-release-symlink-output"
[[ "$(cat "$TMP/external-release/app-release.apk")" == 'external protected file' ]]
rm "$release_dir"
mv "${release_dir}-real" "$release_dir"

! grep -R -E 'test-store-pass|test-key-pass' "$CONFIG/profiles" "$CONFIG/signing" "$TMP/state/logs" >/dev/null

printf 'PASS: local signing, GitHub secret upload, workflow dispatch, dashboard actions and secret non-persistence.\n'


# Exercise the Android Package Installer hand-off used by the Result screen.
mkdir -p "$TMP/worktree/app/build/outputs/apk/release" "$TMP/home/.termux" "$TMP/install-capture"
python3 - "$TMP/worktree/app/build/outputs/apk/release/app-release.apk" <<'PY'
import sys
from zipfile import ZipFile, ZIP_STORED
with ZipFile(sys.argv[1], "w", ZIP_STORED) as package:
    package.writestr("AndroidManifest.xml", b"test manifest")
    package.writestr("classes.dex", b"dex test fixture")
PY
printf 'allow-external-apps=true\n' > "$TMP/home/.termux/termux.properties"
cat > "$TMP/bin/termux-open" <<'TERMUX_OPEN'
#!/usr/bin/env bash
set -Eeuo pipefail
printf '%s\n' "$@" > "$DEVCONSOLE_INSTALL_CAPTURE/args"
[[ -s "${@: -1}" ]]
[[ "${DEVCONSOLE_TERMUX_OPEN_EXIT:-0}" == 0 ]] || exit "$DEVCONSOLE_TERMUX_OPEN_EXIT"
TERMUX_OPEN
chmod +x "$TMP/bin/termux-open"

if ! HOME="$TMP/home" \
DEVCONSOLE_APKSIGNER_LOG="$TMP/apksigner-verifications" \
DEVCONSOLE_INSTALL_CAPTURE="$TMP/install-capture" \
ANDROID_DEVCONSOLE_CONFIG_ROOT="$CONFIG" \
ANDROID_DEVCONSOLE_STATE_ROOT="$TMP/state" \
ANDROID_DEVCONSOLE_NONINTERACTIVE=1 \
ANDROID_DEVCONSOLE_CONFIRM=1 \
PATH="$TMP/bin:$PATH" \
  bash "$ROOT/bin/android-devconsole" --web-action installrelease > "$TMP/install-release-output" 2>&1; then
  cat "$TMP/install-release-output"
  exit 1
fi

grep -q -- '--view' "$TMP/install-capture/args"
grep -q -- '--content-type' "$TMP/install-capture/args"
grep -q 'application/vnd.android.package-archive' "$TMP/install-capture/args"
grep -q 'app-release.apk' "$TMP/install-capture/args"
grep -q 'Installer hand-off request sent to Android' "$TMP/install-release-output"

# A symlink whose resolved APK remains inside the build worktree is safe and
# must be accepted by the same installer validation path.
internal_link="$TMP/worktree/app/build/outputs/apk/release/app-release-internal.apk"
ln -s 'app-release.apk' "$internal_link"
sed -i 's#^RELEASE_APK_RELATIVE_PATH=.*#RELEASE_APK_RELATIVE_PATH="app/build/outputs/apk/release/app-release-internal.apk"#' "$CONFIG/profiles/signing-test.conf"
if ! HOME="$TMP/home" \
  DEVCONSOLE_APKSIGNER_LOG="$TMP/apksigner-verifications" \
  DEVCONSOLE_INSTALL_CAPTURE="$TMP/install-capture" \
  ANDROID_DEVCONSOLE_CONFIG_ROOT="$CONFIG" \
  ANDROID_DEVCONSOLE_STATE_ROOT="$TMP/state" \
  ANDROID_DEVCONSOLE_NONINTERACTIVE=1 \
  ANDROID_DEVCONSOLE_CONFIRM=1 \
  PATH="$TMP/bin:$PATH" \
  bash "$ROOT/bin/android-devconsole" --web-action installrelease > "$TMP/install-release-internal-symlink-output" 2>&1; then
  cat "$TMP/install-release-internal-symlink-output"
  exit 1
fi
grep -q 'Installer hand-off request sent to Android' "$TMP/install-release-internal-symlink-output"
grep -q 'app-release-internal.apk' "$TMP/install-capture/args"
sed -i 's#^RELEASE_APK_RELATIVE_PATH=.*#RELEASE_APK_RELATIVE_PATH="app/build/outputs/apk/release/app-release.apk"#' "$CONFIG/profiles/signing-test.conf"

# A tiny Release file must be rejected before Android receives it.
printf '\nRELEASE_APK_MIN_BYTES=20000000\n' >> "$CONFIG/profiles/signing-test.conf"
if HOME="$TMP/home" \
  DEVCONSOLE_INSTALL_CAPTURE="$TMP/install-capture" \
  ANDROID_DEVCONSOLE_CONFIG_ROOT="$CONFIG" \
  ANDROID_DEVCONSOLE_STATE_ROOT="$TMP/state" \
  ANDROID_DEVCONSOLE_NONINTERACTIVE=1 \
  ANDROID_DEVCONSOLE_CONFIRM=1 \
  PATH="$TMP/bin:$PATH" \
  bash "$ROOT/bin/android-devconsole" --web-action installrelease > "$TMP/install-release-small-output" 2>&1; then
  echo "Expected undersized Release APK to be rejected." >&2
  exit 1
fi
if ! grep -q 'explicitly configured profile minimum is 20000000 bytes' "$TMP/install-release-small-output"; then
  cat "$TMP/install-release-small-output"
  exit 1
fi
# Restore the normal fixture profile before testing termux-open failures.
sed -i '/^RELEASE_APK_MIN_BYTES=20000000$/d' "$CONFIG/profiles/signing-test.conf"

if HOME="$TMP/home" \
  DEVCONSOLE_INSTALL_CAPTURE="$TMP/install-capture" \
  ANDROID_DEVCONSOLE_CONFIG_ROOT="$CONFIG" \
  ANDROID_DEVCONSOLE_STATE_ROOT="$TMP/state" \
  ANDROID_DEVCONSOLE_NONINTERACTIVE=1 \
  ANDROID_DEVCONSOLE_CONFIRM=1 \
  DEVCONSOLE_TERMUX_OPEN_EXIT=23 \
  PATH="$TMP/bin:$PATH" \
  bash "$ROOT/bin/android-devconsole" --web-action installrelease > "$TMP/install-release-failed-output" 2>&1; then
  echo "Expected termux-open failure to be propagated." >&2
  exit 1
fi
grep -q 'termux-open returned exit code 23' "$TMP/install-release-failed-output"

mv "$TMP/home/.termux/termux.properties" "$TMP/home/.termux/termux.properties.disabled"
if HOME="$TMP/home" \
  DEVCONSOLE_INSTALL_CAPTURE="$TMP/install-capture" \
  ANDROID_DEVCONSOLE_CONFIG_ROOT="$CONFIG" \
  ANDROID_DEVCONSOLE_STATE_ROOT="$TMP/state" \
  ANDROID_DEVCONSOLE_NONINTERACTIVE=1 \
  ANDROID_DEVCONSOLE_CONFIRM=1 \
  PATH="$TMP/bin:$PATH" \
  bash "$ROOT/bin/android-devconsole" --web-action installrelease > "$TMP/install-release-blocked-output" 2>&1; then
  echo "Expected disabled Termux file sharing to be rejected." >&2
  exit 1
fi
grep -q 'Device readiness' "$TMP/install-release-blocked-output"

# Artifact paths must stay inside the build worktree; a symlink to an external APK is rejected.
python3 - "$TMP/external.apk" <<'PY'
import sys
from zipfile import ZipFile, ZIP_STORED
with ZipFile(sys.argv[1], "w", ZIP_STORED) as package:
    package.writestr("AndroidManifest.xml", b"test manifest")
    package.writestr("classes.dex", b"dex test fixture")
PY
external_link="$TMP/worktree/app/build/outputs/apk/release/app-release-external.apk"
ln -s "$TMP/external.apk" "$external_link"
sed -i '/^RELEASE_APK_RELATIVE_PATH=/d' "$CONFIG/profiles/signing-test.conf"
printf '%s\n' 'RELEASE_APK_RELATIVE_PATH="app/build/outputs/apk/release/app-release-external.apk"' >> "$CONFIG/profiles/signing-test.conf"
if HOME="$TMP/home" \
  DEVCONSOLE_INSTALL_CAPTURE="$TMP/install-capture" \
  ANDROID_DEVCONSOLE_CONFIG_ROOT="$CONFIG" \
  ANDROID_DEVCONSOLE_STATE_ROOT="$TMP/state" \
  ANDROID_DEVCONSOLE_NONINTERACTIVE=1 \
  ANDROID_DEVCONSOLE_CONFIRM=1 \
  PATH="$TMP/bin:$PATH" \
  bash "$ROOT/bin/android-devconsole" --web-action installrelease > "$TMP/install-release-symlink-output" 2>&1; then
  echo "Expected an APK symlink outside the build worktree to be rejected." >&2
  exit 1
fi
grep -q 'configured artifact is a symlink, missing, or resolves outside the build worktree' "$TMP/install-release-symlink-output"

# New-key creation stores a validated private key without persisting passwords.
mkdir -p "$TMP/prefix/share/android-devconsole/web/tools" "$TMP/home/storage/shared"
cp "$ROOT/tools/keystore-manager.sh" "$TMP/prefix/share/android-devconsole/web/tools/keystore-manager.sh"
if printf '%s\n' '~/keys/generated-release.jks' 'test-generated-alias' '9125' 'Generated' 'Test' 'Engineering' 'DevConsole' 'Hyderabad' 'Telangana' 'IN' 'generated-store-pass' 'generated-key-pass' |
  HOME="$TMP/home" PREFIX="$TMP/prefix" ANDROID_DEVCONSOLE_CONFIG_ROOT="$CONFIG" \
  ANDROID_DEVCONSOLE_STATE_ROOT="$TMP/state" ANDROID_DEVCONSOLE_PROFILE_SLUG="signing-test" \
  bash "$ROOT/bin/android-devconsole" --web-action createkey > "$TMP/create-key-refused-output" 2>&1; then
  echo "Expected creation to refuse replacing an existing configured signing key without explicit confirmation." >&2
  exit 1
fi
grep -q 'Choose Replace keystore' "$TMP/create-key-refused-output"
[[ -s "$PRIVATE_COPY" ]]
printf '%s\n' '~/keys/generated-release.jks' 'test-generated-alias' '9125' 'Generated' 'Test' 'Engineering' 'DevConsole' 'Hyderabad' 'Telangana' 'IN' 'generated-store-pass' 'generated-key-pass' 'replace' |
  HOME="$TMP/home" PREFIX="$TMP/prefix" ANDROID_DEVCONSOLE_CONFIG_ROOT="$CONFIG" \
  ANDROID_DEVCONSOLE_STATE_ROOT="$TMP/state" ANDROID_DEVCONSOLE_PROFILE_SLUG="signing-test" \
  bash "$ROOT/bin/android-devconsole" --web-action createkey > "$TMP/create-key-output" 2>&1
generated_state="$CONFIG/signing/signing-test.conf"
generated_path="$(sed -n 's/^LOCAL_KEYSTORE_PATH=//p' "$generated_state" | sed 's/^"//;s/"$//')"
[[ -s "$generated_path" && "$(stat -c '%a' "$generated_path")" == "600" ]]
# Replacing the active signing identity must never delete the previously configured key.
[[ -s "$PRIVATE_COPY" ]]
grep -q "LOCAL_KEY_ALIAS=test-generated-alias" "$generated_state"
! grep -q 'generated-store-pass\|generated-key-pass' "$generated_state"
keytool -list -keystore "$generated_path" -storepass generated-store-pass -alias test-generated-alias >/dev/null 2>&1

# Explicit device export creates a separate keystore-file copy and refuses overwrite.
HOME="$TMP/home" PREFIX="$TMP/prefix" ANDROID_DEVCONSOLE_CONFIG_ROOT="$CONFIG" \
ANDROID_DEVCONSOLE_STATE_ROOT="$TMP/state" ANDROID_DEVCONSOLE_PROFILE_SLUG="signing-test" \
  bash "$ROOT/bin/android-devconsole" --web-action exportkey > "$TMP/export-key-output" 2>&1
exported_path="$TMP/home/storage/shared/TermuxPortable/SigningKeys/signing-test/$(basename "$generated_path")"
[[ -s "$exported_path" ]]
cmp -s "$generated_path" "$exported_path"
if HOME="$TMP/home" PREFIX="$TMP/prefix" ANDROID_DEVCONSOLE_CONFIG_ROOT="$CONFIG" \
  ANDROID_DEVCONSOLE_STATE_ROOT="$TMP/state" ANDROID_DEVCONSOLE_PROFILE_SLUG="signing-test" \
  bash "$ROOT/bin/android-devconsole" --web-action exportkey > "$TMP/export-key-repeat-output" 2>&1; then
  echo "Expected key export to refuse overwriting an existing device copy." >&2
  exit 1
fi
grep -q 'Refusing to overwrite existing backup' "$TMP/export-key-repeat-output"

printf 'PASS: APK path containment and signature enforcement for local/GitHub Release modes.\\n'
