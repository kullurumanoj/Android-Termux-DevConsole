#!/data/data/com.termux/files/usr/bin/bash
# Android Termux DevConsole — reusable, non-destructive Android/Gradle project manager.
set -Eeuo pipefail

APP_NAME="Android Termux DevConsole"
BIN_DIR="${PREFIX:-$HOME/.local}/bin"
WEB_SHARE_DIR="${PREFIX:-/data/data/com.termux/files/usr}/share/android-devconsole/web"
CONFIG_ROOT="${ANDROID_DEVCONSOLE_CONFIG_ROOT:-${XDG_CONFIG_HOME:-$HOME/.config}/android-devconsole}"
PROFILE_DIR="$CONFIG_ROOT/profiles"
SIGNING_DIR="$CONFIG_ROOT/signing"
STATE_ROOT="${ANDROID_DEVCONSOLE_STATE_ROOT:-${XDG_STATE_HOME:-$HOME/.local/state}/android-devconsole}"
LOG_DIR="$STATE_ROOT/logs"
ACTIVE_FILE="$CONFIG_ROOT/active-profile"
SSH_KEY="$HOME/.ssh/id_ed25519_devconsole"
SSH_HOST_ALIAS="github.com-devconsole"

mkdir -p "$PROFILE_DIR" "$SIGNING_DIR" "$LOG_DIR"
chmod 700 "$CONFIG_ROOT" "$SIGNING_DIR" "$STATE_ROOT" "$LOG_DIR" 2>/dev/null || true

say() { printf '\n[%s] %s\n' "$APP_NAME" "$*"; }
pause() { printf '\nPress Enter to return to the menu...'; read -r _ || true; }

message() {
  local title="$1" body="$2"
  body="${body//\\n/$'\n'}"
  if [[ "${ANDROID_DEVCONSOLE_NONINTERACTIVE:-0}" == "1" ]]; then
    printf '\n=== %s ===\n%s\n' "$title" "$body"
  elif command -v dialog >/dev/null 2>&1 && [[ -t 1 ]]; then
    dialog --title "$title" --msgbox "$body" 12 72 || true
  else
    printf '\n=== %s ===\n%s\n' "$title" "$body"
    pause
  fi
}

confirm() {
  local prompt="$1" answer
  prompt="${prompt//\\n/$'\n'}"
  if [[ "${ANDROID_DEVCONSOLE_NONINTERACTIVE:-0}" == "1" ]]; then
    [[ "${ANDROID_DEVCONSOLE_CONFIRM:-0}" == "1" ]]
  elif command -v dialog >/dev/null 2>&1 && [[ -t 1 ]]; then
    dialog --title "$APP_NAME" --yesno "$prompt" 10 72
  else
    printf '\n%s [y/N] ' "$prompt"
    read -r answer
    [[ "$answer" == "y" || "$answer" == "Y" || "$answer" == "yes" || "$answer" == "YES" ]]
  fi
}

prompt_value() {
  local title="$1" prompt="$2" default="${3:-}" result
  if command -v dialog >/dev/null 2>&1 && [[ -t 2 ]]; then
    result="$(dialog --stdout --title "$title" --inputbox "$prompt" 10 72 "$default")" || return 1
  else
    printf '%s [%s]: ' "$prompt" "$default" >&2
    read -r result || return 1
    result="${result:-$default}"
  fi
  printf '%s' "$result"
}

resolve_bounded_log_helper() {
  local candidate script_dir install_state line source_root=""
  local -a candidates=()
  [[ -n "${WEB_SHARE_DIR:-}" ]] && candidates+=("$WEB_SHARE_DIR/tools/bounded_log.py")
  [[ -n "${PREFIX:-}" ]] && candidates+=("$PREFIX/share/android-devconsole/web/tools/bounded_log.py")
  [[ -n "${HOME:-}" ]] && candidates+=("$HOME/.local/share/android-devconsole/web/tools/bounded_log.py")

  # Recover safely from a partially upgraded installation: install.sh records
  # the source checkout, which contains the same bounded writer as this CLI.
  # Parse the plain state file without sourcing or evaluating its contents.
  install_state="$CONFIG_ROOT/install-state"
  if [[ -f "$install_state" && ! -L "$install_state" ]]; then
    while IFS= read -r line; do
      case "$line" in
        SOURCE_ROOT=*)
          source_root="${line#SOURCE_ROOT=}"
          break
          ;;
      esac
    done < "$install_state"
    if [[ "$source_root" == /* && -d "$source_root" ]]; then
      candidates+=("$source_root/tools/bounded_log.py")
    fi
  fi

  script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
  candidates+=("$script_dir/../share/android-devconsole/web/tools/bounded_log.py")
  candidates+=("$script_dir/../tools/bounded_log.py")
  for candidate in "${candidates[@]}"; do
    [[ -f "$candidate" && ! -L "$candidate" ]] || continue
    printf '%s\n' "$candidate"
    return 0
  done
  return 1
}
bounded_log_stream() {
  local destination="$1" helper
  helper="$(resolve_bounded_log_helper)" || {
    printf 'DevConsole bounded log writer is missing; refusing an unbounded log fallback. Run install.sh again.\n' >&2
    return 1
  }
  python3 "$helper" "$destination"
}

run_command() {
  local title="$1"; shift
  local log_file="$LOG_DIR/$(date +%Y%m%d-%H%M%S)-$-$RANDOM-$(printf '%s' "$title" | tr '[:upper:] ' '[:lower:]-' | tr -cd 'a-z0-9-').log"
  say "$title"
  printf 'Log: %s\n\n' "$log_file"
  set +e
  "$@" 2>&1 | bounded_log_stream "$log_file"
  local status=${PIPESTATUS[0]}
  set -e
  printf '\nExit code: %s\n' "$status"
  return "$status"
}

profile_files() {
  find "$PROFILE_DIR" -maxdepth 1 -type f -name '*.conf' -print 2>/dev/null | sort
}

valid_relative_artifact_path() {
  local path="$1"
  [[ -n "$path" && "$path" != /* && "$path" != *\\* ]] || return 1
  case "/$path/" in *"/../"*|*"/./"*) return 1 ;; esac
}

valid_gradle_task_list() {
  local raw="$1"
  [[ "$raw" =~ ^[[:space:]]*:?[A-Za-z0-9_.:-]+([[:space:]]+:?[A-Za-z0-9_.:-]+)*[[:space:]]*$ ]]
}

PROFILE_FILE=""
PROFILE_NAME=""
PROJECT_DIR=""
GITHUB_REPO=""
REMOTE_NAME="origin"
TARGET_BRANCH="main"
BUILD_WORKTREE_DIR=""
GRADLE_PROJECT_DIR=""
GRADLE_PREPARE_SCRIPT=""
GRADLE_PREPARE_ARGS=""
GRADLE_BUILD_TASKS=":app:assembleDebug"
GRADLE_VALIDATE_TASKS=":app:testDebugUnitTest :app:lintDebug :app:assembleDebug :app:assembleRelease"
GRADLE_ARGS="--no-daemon"
APK_RELATIVE_PATH="app/build/outputs/apk/debug/app-debug.apk"
ANDROID_PACKAGE=""
GRADLE_RELEASE_TASKS="assembleRelease"
RELEASE_APK_RELATIVE_PATH="app/build/outputs/apk/release/app-release.apk"
RELEASE_AAB_RELATIVE_PATH="app/build/outputs/bundle/release/app-release.aab"
RELEASE_APK_MIN_BYTES=""
RELEASE_APK_REQUIRE_SIGNATURE=""
RELEASE_APK_REQUIRE_METADATA=""
RELEASE_EXPECTED_SIGNER_SHA256=""
ANDROID_VERSION_NAME=""
ANDROID_VERSION_CODE=""
ANDROID_FLAVOR=""
ANDROID_BUILD_TYPE=""
BUNDLETOOL_PATH=""
BUNDLETOOL_SHA256=""
SIGNING_MODE="unsigned"
LOCAL_SIGNING_KEYSTORE_PATH_ENV="LOCALVAULT_KEYSTORE_PATH"
LOCAL_SIGNING_STORE_PASSWORD_ENV="LOCALVAULT_KEYSTORE_PASSWORD"
LOCAL_SIGNING_KEY_ALIAS_ENV="LOCALVAULT_KEY_ALIAS"
LOCAL_SIGNING_KEY_PASSWORD_ENV="LOCALVAULT_KEY_PASSWORD"
GITHUB_SIGNING_ENVIRONMENT="production-release"
GITHUB_KEYSTORE_SECRET="LOCALVAULT_KEYSTORE_BASE64"
GITHUB_STORE_PASSWORD_SECRET="LOCALVAULT_KEYSTORE_PASSWORD"
GITHUB_KEY_ALIAS_SECRET="LOCALVAULT_KEY_ALIAS"
GITHUB_KEY_PASSWORD_SECRET="LOCALVAULT_KEY_PASSWORD"
GITHUB_RELEASE_WORKFLOW="release-signed.yml"
GITHUB_RELEASE_REF="main"
SIGNING_STATE_FILE=""
LOCAL_KEYSTORE_PATH=""
LOCAL_KEY_ALIAS=""
JDK_SELECTION="auto"
JDK_HOME=""

