#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
command -v keytool >/dev/null 2>&1 || { echo "SKIP: keytool is not installed; local signing integration test needs a JDK."; exit 0; }
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TMP/bin" "$TMP/repo" "$TMP/worktree"

# Generate a throwaway test-only JKS; these credentials are disposable fixtures.
keytool -genkeypair -noprompt -alias devconsole-test -keyalg RSA -keysize 2048 \
  -keystore "$TMP/downloaded-test.jks" -storepass test-store-pass -keypass test-key-pass \
  -dname 'CN=DevConsole Test' -validity 2 >/dev/null 2>&1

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
: > app/build/outputs/apk/release/app-release.apk
: > app/build/outputs/bundle/release/app-release.aab
GRADLE
chmod +x "$TMP/worktree/gradlew"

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
mkdir -p "$TMP/gh-capture"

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
grep -q '\[REDACTED\]' "$TMP/state/logs"/*-release-gradle.log
grep -q 'UNSIGNED_ENV_OK' "$TMP/state/logs"/*-release-gradle.log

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
  ANDROID_DEVCONSOLE_NONINTERACTIVE=1 bash "$ROOT/bin/android-devconsole" --web-action release > "$TMP/web-release-output" 2>&1
grep -q 'Release build succeeded' "$TMP/web-release-output"
grep -q '\[REDACTED\]' "$TMP/state/logs"/*-release-gradle.log
! grep -R -E 'test-store-pass|test-key-pass' "$CONFIG/profiles" "$CONFIG/signing" "$TMP/state/logs" >/dev/null

printf 'PASS: local signing, GitHub secret upload, workflow dispatch, dashboard actions and secret non-persistence.\n'
