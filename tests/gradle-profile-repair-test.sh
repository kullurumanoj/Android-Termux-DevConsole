#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
export HOME="$TMP/home"
export XDG_CONFIG_HOME="$HOME/.config"
export XDG_STATE_HOME="$HOME/.local/state"
mkdir -p "$HOME"
export ANDROID_DEVCONSOLE_SOURCE_ONLY=1
# shellcheck disable=SC1091
source "$ROOT/bin/android-devconsole"
unset ANDROID_DEVCONSOLE_SOURCE_ONLY
fail() { printf 'FAIL: %s\n' "$*" >&2; exit 1; }
PROFILE_FILE="$CONFIG_ROOT/profiles/podlink.conf"
BUILD_WORKTREE_DIR="$HOME/build-worktree"
mkdir -p "$PROFILE_DIR" "$BUILD_WORKTREE_DIR/PodLink/app" "$BUILD_WORKTREE_DIR/.build-source/PodLink/app"
touch "$BUILD_WORKTREE_DIR/PodLink/gradlew" "$BUILD_WORKTREE_DIR/PodLink/settings.gradle.kts" "$BUILD_WORKTREE_DIR/PodLink/app/build.gradle.kts"
touch "$BUILD_WORKTREE_DIR/.build-source/PodLink/gradlew" "$BUILD_WORKTREE_DIR/.build-source/PodLink/settings.gradle.kts" "$BUILD_WORKTREE_DIR/.build-source/PodLink/app/build.gradle.kts"
cat > "$PROFILE_FILE" <<EOF
PROFILE_NAME=PodLink
BUILD_WORKTREE_DIR='$BUILD_WORKTREE_DIR'
GRADLE_PROJECT_DIR=.build-source/PodLink
GRADLE_PREPARE_SCRIPT=build.sh
GRADLE_PREPARE_ARGS=--extract-only
APK_RELATIVE_PATH=.build-source/PodLink/app/build/outputs/apk/debug/app-debug.apk
RELEASE_APK_RELATIVE_PATH=.build-source/PodLink/app/build/outputs/apk/release/app-release.apk
RELEASE_AAB_RELATIVE_PATH=.build-source/PodLink/app/build/outputs/bundle/release/app-release.aab
CUSTOM_SETTING='preserve me'
EOF
chmod 600 "$PROFILE_FILE"
GRADLE_PROJECT_DIR=".build-source/PodLink"
GRADLE_PREPARE_SCRIPT="build.sh"
GRADLE_PREPARE_ARGS="--extract-only"
APK_RELATIVE_PATH=".build-source/PodLink/app/build/outputs/apk/debug/app-debug.apk"
RELEASE_APK_RELATIVE_PATH=".build-source/PodLink/app/build/outputs/apk/release/app-release.apk"
RELEASE_AAB_RELATIVE_PATH=".build-source/PodLink/app/build/outputs/bundle/release/app-release.aab"
repair_stale_gradle_profile || fail "profile recovery returned failure"
[[ "$GRADLE_PROJECT_DIR" == "PodLink" ]] || fail "did not choose the current nested Gradle root"
[[ -z "$GRADLE_PREPARE_SCRIPT" && -z "$GRADLE_PREPARE_ARGS" ]] || fail "legacy preparation helper was not cleared"
[[ "$APK_RELATIVE_PATH" == "PodLink/app/build/outputs/apk/debug/app-debug.apk" ]] || fail "debug artifact path was not migrated"
[[ "$RELEASE_APK_RELATIVE_PATH" == "PodLink/app/build/outputs/apk/release/app-release.apk" ]] || fail "release APK path was not migrated"
[[ "$RELEASE_AAB_RELATIVE_PATH" == "PodLink/app/build/outputs/bundle/release/app-release.aab" ]] || fail "release AAB path was not migrated"
grep -q "^CUSTOM_SETTING='preserve me'$" "$PROFILE_FILE" || fail "custom profile setting was lost"
[[ "$(grep -c '^GRADLE_PREPARE_SCRIPT=' "$PROFILE_FILE")" -eq 1 ]] || fail "profile contains duplicate helper assignments"
mode="$(stat -c '%a' "$PROFILE_FILE" 2>/dev/null || stat -f '%Lp' "$PROFILE_FILE")"
[[ "$mode" == "600" ]] || fail "profile permissions changed"
mkdir -p "$BUILD_WORKTREE_DIR/Legacy"
touch "$BUILD_WORKTREE_DIR/Legacy/build.sh"
GRADLE_PROJECT_DIR="Legacy"
GRADLE_PREPARE_SCRIPT="Legacy/build.sh"
repair_stale_gradle_profile || fail "valid helper check returned failure"
[[ "$GRADLE_PREPARE_SCRIPT" == "Legacy/build.sh" ]] || fail "valid helper was unnecessarily migrated"
printf 'PASS: stale archive profile self-heals to the current Gradle project.\n'
