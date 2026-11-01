#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

CONFIG="$TMP/config"
PROJECT="$TMP/source"
WORKTREE="$TMP/build-worktree"
mkdir -p "$CONFIG/profiles" "$PROJECT" "$WORKTREE"
git -C "$PROJECT" init -q
git -C "$PROJECT" config user.name "DevConsole Test"
git -C "$PROJECT" config user.email "devconsole-test@example.invalid"
printf 'test\n' > "$PROJECT/README.md"
git -C "$PROJECT" add README.md
git -C "$PROJECT" commit -qm "Test source"
git -C "$WORKTREE" init -q
git -C "$WORKTREE" config user.name "DevConsole Test"
git -C "$WORKTREE" config user.email "devconsole-test@example.invalid"
printf 'test\n' > "$WORKTREE/README.md"
git -C "$WORKTREE" add README.md
git -C "$WORKTREE" commit -qm "Test build worktree"
cat > "$WORKTREE/gradlew" <<'GRADLE'
#!/usr/bin/env bash
set -Eeuo pipefail
printf '%s\n' "$@" > "$ARGS_FILE"
echo "BUILD_TASKS_RECEIVED"
GRADLE
chmod +x "$WORKTREE/gradlew"

cat > "$CONFIG/profiles/test.conf" <<PROFILE
PROFILE_NAME="Network Mode Test"
PROJECT_DIR="$PROJECT"
REMOTE_NAME="origin"
TARGET_BRANCH="main"
BUILD_WORKTREE_DIR="$WORKTREE"
GRADLE_BUILD_TASKS="assembleDebug"
GRADLE_VALIDATE_TASKS="testDebugUnitTest lintDebug"
GRADLE_RELEASE_TASKS="assembleRelease"
GRADLE_ARGS="--no-daemon --offline"
APK_RELATIVE_PATH="app/build/outputs/apk/debug/app-debug.apk"
SIGNING_MODE="unsigned"
PROFILE
printf '%s\n' "$CONFIG/profiles/test.conf" > "$CONFIG/active-profile"

run_build() {
  local mode="$1"
  : > "$TMP/args.txt"
  ANDROID_DEVCONSOLE_CONFIG_ROOT="$CONFIG" \
  ANDROID_DEVCONSOLE_STATE_ROOT="$TMP/state" \
  ANDROID_DEVCONSOLE_NONINTERACTIVE=1 \
  ANDROID_DEVCONSOLE_GRADLE_MODE="$mode" \
  ARGS_FILE="$TMP/args.txt" \
    bash "$ROOT/bin/android-devconsole" --web-action build > "$TMP/$mode.log" 2>&1
  grep -q '^assembleDebug$' "$TMP/args.txt"
}

run_build offline
offline_count="$(grep -xc -- '--offline' "$TMP/args.txt" || true)"
[[ "$offline_count" == "1" ]] || {
  echo "FAIL: Offline mode should pass exactly one --offline flag (found $offline_count)." >&2
  cat "$TMP/args.txt" >&2
  exit 1
}

run_build online
if grep -qx -- '--offline' "$TMP/args.txt"; then
  echo 'FAIL: Online mode retained --offline from the project profile.' >&2
  cat "$TMP/args.txt" >&2
  exit 1
fi

printf 'PASS: Local Offline adds one --offline flag; Local Online removes a profile-provided --offline flag.\\n'
