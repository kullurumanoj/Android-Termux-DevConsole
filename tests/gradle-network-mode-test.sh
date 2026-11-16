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
  local mode="$1" status=0
  : > "$TMP/args.txt"
  ANDROID_DEVCONSOLE_CONFIG_ROOT="$CONFIG" \
  ANDROID_DEVCONSOLE_STATE_ROOT="$TMP/state" \
  ANDROID_DEVCONSOLE_NONINTERACTIVE=1 \
  ANDROID_DEVCONSOLE_CONFIRM=1 \
  ANDROID_DEVCONSOLE_GRADLE_MODE="$mode" \
  ARGS_FILE="$TMP/args.txt" \
    bash "$ROOT/bin/android-devconsole" --web-action build > "$TMP/$mode.log" 2>&1 || status=$?
  if ((status != 0)); then
    printf 'FAIL: %s Gradle network-mode build exited with status %s. Captured output follows:\\n' "$mode" "$status" >&2
    cat "$TMP/$mode.log" >&2
    return "$status"
  fi
  if ! grep -q '^assembleDebug$' "$TMP/args.txt"; then
    printf 'FAIL: %s Gradle invocation did not receive assembleDebug. Captured arguments and output follow:\\n' "$mode" >&2
    cat "$TMP/args.txt" "$TMP/$mode.log" >&2
    return 1
  fi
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


# Archive-backed imports may keep Gradle in a nested directory and run a
# preparation helper only inside the isolated build worktree.
cat > "$WORKTREE/prepare.sh" <<'PREPARE'
#!/usr/bin/env sh
set -eu
[ "$#" -gt 0 ] && [ "$1" = "--extract-only" ]
mkdir -p "$WORKTREE/.build-source/PodLink"
cat > "$WORKTREE/.build-source/PodLink/gradlew" <<'GRADLE'
#!/usr/bin/env bash
set -Eeuo pipefail
printf '%s\n' "$@" > "$ARGS_FILE"
printf '%s\n' "$PWD" > "$GRADLE_CWD_FILE"
echo "NESTED_GRADLE_RECEIVED"
GRADLE
chmod +x "$WORKTREE/.build-source/PodLink/gradlew"
PREPARE
chmod +x "$WORKTREE/prepare.sh"
cat > "$CONFIG/profiles/test.conf" <<PROFILE
PROFILE_NAME="Nested Gradle Root Test"
PROJECT_DIR="$PROJECT"
REMOTE_NAME="origin"
TARGET_BRANCH="main"
BUILD_WORKTREE_DIR="$WORKTREE"
GRADLE_BUILD_TASKS=":app:assembleDebug"
GRADLE_VALIDATE_TASKS=":app:testDebugUnitTest :app:assembleDebug"
GRADLE_RELEASE_TASKS=":app:assembleRelease"
GRADLE_ARGS="--no-daemon"
GRADLE_PROJECT_DIR=".build-source/PodLink"
GRADLE_PREPARE_SCRIPT="prepare.sh"
GRADLE_PREPARE_ARGS="--extract-only"
APK_RELATIVE_PATH=".build-source/PodLink/app/build/outputs/apk/debug/app-debug.apk"
RELEASE_APK_RELATIVE_PATH=".build-source/PodLink/app/build/outputs/apk/release/app-release.apk"
SIGNING_MODE="unsigned"
PROFILE
printf '%s\n' "$CONFIG/profiles/test.conf" > "$CONFIG/active-profile"
: > "$TMP/args.txt"
ANDROID_DEVCONSOLE_CONFIG_ROOT="$CONFIG" \
ANDROID_DEVCONSOLE_STATE_ROOT="$TMP/state" \
ANDROID_DEVCONSOLE_NONINTERACTIVE=1 \
ANDROID_DEVCONSOLE_CONFIRM=1 \
ANDROID_DEVCONSOLE_GRADLE_MODE="online" \
ARGS_FILE="$TMP/args.txt" \
WORKTREE="$WORKTREE" \
GRADLE_CWD_FILE="$TMP/gradle-cwd.txt" \
  bash "$ROOT/bin/android-devconsole" --web-action build > "$TMP/nested.log" 2>&1 || {
    printf 'FAIL: nested Gradle build did not complete. Captured output follows:\\n' >&2
    cat "$TMP/nested.log" >&2
    exit 1
  }
if ! grep -q 'Preparing project source: prepare.sh --extract-only' "$TMP/nested.log"; then
  printf 'FAIL: nested project preparation did not run as configured. Captured output follows:\\n' >&2
  cat "$TMP/nested.log" >&2
  exit 1
fi
if ! grep -q 'NESTED_GRADLE_RECEIVED' "$TMP/nested.log"; then
  printf 'FAIL: the nested Gradle wrapper was not executed. Captured output follows:\\n' >&2
  cat "$TMP/nested.log" >&2
  exit 1
fi
if ! grep -q '^:app:assembleDebug "$TMP/args.txt"; then
  printf 'FAIL: the nested Gradle wrapper did not receive :app:assembleDebug. Captured arguments follow:\\n' >&2
  cat "$TMP/args.txt" >&2
  exit 1
fi
actual_gradle_cwd="$(cat "$TMP/gradle-cwd.txt" 2>/dev/null || true)"
if [[ "$actual_gradle_cwd" != "$WORKTREE/.build-source/PodLink" ]]; then
  printf 'FAIL: nested Gradle ran from the wrong directory. Expected: %s Actual: %s\\n' "$WORKTREE/.build-source/PodLink" "$actual_gradle_cwd" >&2
  cat "$TMP/nested.log" >&2
  exit 1
fi
printf 'PASS: nested Gradle roots are prepared and built from the isolated worktree.\n'
