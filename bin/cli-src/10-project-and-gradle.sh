profile_signing_state_file() {
  local slug
  slug="$(basename "${PROFILE_FILE:-default.conf}" .conf)"
  printf '%s/%s.conf' "$SIGNING_DIR" "$slug"
}

save_signing_state() {
  [[ -n "$SIGNING_STATE_FILE" ]] || return 1
  local tmp="$SIGNING_STATE_FILE.tmp.$$"
  umask 077
  {
    printf 'SIGNING_MODE=%q\n' "$SIGNING_MODE"
    printf 'LOCAL_KEYSTORE_PATH=%q\n' "$LOCAL_KEYSTORE_PATH"
    printf 'LOCAL_KEY_ALIAS=%q\n' "$LOCAL_KEY_ALIAS"
  } > "$tmp"
  chmod 600 "$tmp"
  mv -f "$tmp" "$SIGNING_STATE_FILE"
}

load_profile() {
  local file="$1"
  [[ -f "$file" ]] || { message "Profile missing" "$file does not exist."; return 1; }
  # Reset profile-specific values before loading another profile so fields omitted
  # from one profile can never leak from the previously selected project.
  PROFILE_NAME=""
  PROJECT_DIR=""
  GITHUB_REPO=""
  REMOTE_NAME="origin"
  TARGET_BRANCH="main"
  BUILD_WORKTREE_DIR=""
  GRADLE_PROJECT_DIR=""
  GRADLE_PREPARE_SCRIPT=""
  GRADLE_PREPARE_ARGS=""
  GRADLE_BUILD_TASKS="assembleDebug"
  GRADLE_VALIDATE_TASKS=""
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
  LOCAL_KEYSTORE_PATH=""
  LOCAL_KEY_ALIAS=""
  JDK_SELECTION="auto"
  JDK_HOME=""
  # Profiles are user-owned shell configuration. They must never contain secrets.
  # shellcheck disable=SC1090
  source "$file"
  JDK_SELECTION="${JDK_SELECTION:-auto}"
  JDK_HOME="${JDK_HOME:-}"
  [[ "$JDK_SELECTION" == auto || "$JDK_SELECTION" == custom ]] || JDK_SELECTION="auto"
  PROFILE_FILE="$file"
  PROFILE_NAME="${PROFILE_NAME:-$(basename "$file" .conf)}"
  REMOTE_NAME="${REMOTE_NAME:-origin}"
  TARGET_BRANCH="${TARGET_BRANCH:-main}"
  GRADLE_BUILD_TASKS="${GRADLE_BUILD_TASKS:-assembleDebug}"
  GRADLE_VALIDATE_TASKS="${GRADLE_VALIDATE_TASKS:-}"
  GRADLE_PROJECT_DIR="${GRADLE_PROJECT_DIR:-}"
  GRADLE_PREPARE_SCRIPT="${GRADLE_PREPARE_SCRIPT:-}"
  GRADLE_PREPARE_ARGS="${GRADLE_PREPARE_ARGS:-}"
  GRADLE_ARGS="${GRADLE_ARGS:---no-daemon}"
  APK_RELATIVE_PATH="${APK_RELATIVE_PATH:-app/build/outputs/apk/debug/app-debug.apk}"
  ANDROID_PACKAGE="${ANDROID_PACKAGE:-}"
  ANDROID_VERSION_NAME="${ANDROID_VERSION_NAME:-}"
  ANDROID_VERSION_CODE="${ANDROID_VERSION_CODE:-}"
  ANDROID_FLAVOR="${ANDROID_FLAVOR:-}"
  ANDROID_BUILD_TYPE="${ANDROID_BUILD_TYPE:-}"
  GRADLE_RELEASE_TASKS="${GRADLE_RELEASE_TASKS:-assembleRelease}"
  RELEASE_APK_RELATIVE_PATH="${RELEASE_APK_RELATIVE_PATH:-app/build/outputs/apk/release/app-release.apk}"
  RELEASE_AAB_RELATIVE_PATH="${RELEASE_AAB_RELATIVE_PATH:-app/build/outputs/bundle/release/app-release.aab}"
  RELEASE_APK_REQUIRE_SIGNATURE="${RELEASE_APK_REQUIRE_SIGNATURE:-false}"
  RELEASE_APK_REQUIRE_METADATA="${RELEASE_APK_REQUIRE_METADATA:-false}"
  RELEASE_EXPECTED_SIGNER_SHA256="${RELEASE_EXPECTED_SIGNER_SHA256//:/}"
  RELEASE_EXPECTED_SIGNER_SHA256="${RELEASE_EXPECTED_SIGNER_SHA256,,}"
  if [[ -n "$RELEASE_EXPECTED_SIGNER_SHA256" && ! "$RELEASE_EXPECTED_SIGNER_SHA256" =~ ^[0-9a-f]{64}$ ]]; then
    message "Invalid Release signer fingerprint" "RELEASE_EXPECTED_SIGNER_SHA256 must be exactly 64 hexadecimal SHA-256 characters (colons are optional). The profile was not accepted."
    return 1
  fi
  BUNDLETOOL_SHA256="${BUNDLETOOL_SHA256//:/}"
  BUNDLETOOL_SHA256="${BUNDLETOOL_SHA256,,}"
  if [[ -n "$BUNDLETOOL_SHA256" && ! "$BUNDLETOOL_SHA256" =~ ^[0-9a-f]{64}$ ]]; then
    message "Invalid Bundletool fingerprint" "BUNDLETOOL_SHA256 must be exactly 64 hexadecimal SHA-256 characters (colons are optional)."
    return 1
  fi
  if [[ -n "$BUNDLETOOL_PATH" && ( "$BUNDLETOOL_PATH" != /* || ! -f "$BUNDLETOOL_PATH" || ! -x "$BUNDLETOOL_PATH" || -L "$BUNDLETOOL_PATH" ) ]]; then
    message "Invalid Bundletool path" "BUNDLETOOL_PATH must be an executable, non-symlink file using an absolute path."
    return 1
  fi
  LOCAL_SIGNING_KEYSTORE_PATH_ENV="${LOCAL_SIGNING_KEYSTORE_PATH_ENV:-LOCALVAULT_KEYSTORE_PATH}"
  LOCAL_SIGNING_STORE_PASSWORD_ENV="${LOCAL_SIGNING_STORE_PASSWORD_ENV:-LOCALVAULT_KEYSTORE_PASSWORD}"
  LOCAL_SIGNING_KEY_ALIAS_ENV="${LOCAL_SIGNING_KEY_ALIAS_ENV:-LOCALVAULT_KEY_ALIAS}"
  LOCAL_SIGNING_KEY_PASSWORD_ENV="${LOCAL_SIGNING_KEY_PASSWORD_ENV:-LOCALVAULT_KEY_PASSWORD}"
  GITHUB_SIGNING_ENVIRONMENT="${GITHUB_SIGNING_ENVIRONMENT:-production-release}"
  GITHUB_KEYSTORE_SECRET="${GITHUB_KEYSTORE_SECRET:-LOCALVAULT_KEYSTORE_BASE64}"
  GITHUB_STORE_PASSWORD_SECRET="${GITHUB_STORE_PASSWORD_SECRET:-LOCALVAULT_KEYSTORE_PASSWORD}"
  GITHUB_KEY_ALIAS_SECRET="${GITHUB_KEY_ALIAS_SECRET:-LOCALVAULT_KEY_ALIAS}"
  GITHUB_KEY_PASSWORD_SECRET="${GITHUB_KEY_PASSWORD_SECRET:-LOCALVAULT_KEY_PASSWORD}"
  GITHUB_RELEASE_WORKFLOW="${GITHUB_RELEASE_WORKFLOW:-release-signed.yml}"
  GITHUB_RELEASE_REF="${GITHUB_RELEASE_REF:-main}"
  [[ "$SIGNING_MODE" == local || "$SIGNING_MODE" == github || "$SIGNING_MODE" == unsigned ]] || SIGNING_MODE="unsigned"
  SIGNING_STATE_FILE="$(profile_signing_state_file)"
  if [[ -f "$SIGNING_STATE_FILE" ]]; then
    chmod 600 "$SIGNING_STATE_FILE" 2>/dev/null || true
    # This generated file contains only the keystore path, alias and mode; no passwords.
    # shellcheck disable=SC1090
    source "$SIGNING_STATE_FILE"
    [[ "$SIGNING_MODE" == local || "$SIGNING_MODE" == github || "$SIGNING_MODE" == unsigned ]] || SIGNING_MODE="unsigned"
  fi
  [[ -n "$PROJECT_DIR" && -n "$BUILD_WORKTREE_DIR" ]] || {
    message "Invalid profile" "PROJECT_DIR and BUILD_WORKTREE_DIR are required in $file."
    return 1
  }
  local artifact_path
  for artifact_path in "$APK_RELATIVE_PATH" "$RELEASE_APK_RELATIVE_PATH" "$RELEASE_AAB_RELATIVE_PATH"; do
    valid_relative_artifact_path "$artifact_path" || {
      message "Invalid profile" "APK/AAB paths must be relative to the build worktree and cannot contain .. segments. Check $file."
      return 1
    }
  done
  if [[ -n "$GRADLE_PROJECT_DIR" ]]; then
    valid_relative_artifact_path "$GRADLE_PROJECT_DIR" || {
      message "Invalid profile" "GRADLE_PROJECT_DIR must be a relative path inside the build worktree. Check $file."
      return 1
    }
  fi
  if [[ -n "$GRADLE_PREPARE_SCRIPT" ]]; then
    valid_relative_artifact_path "$GRADLE_PREPARE_SCRIPT" && [[ "$GRADLE_PREPARE_SCRIPT" == *.sh ]] || {
      message "Invalid profile" "GRADLE_PREPARE_SCRIPT must be a relative .sh path inside the build worktree. Check $file."
      return 1
    }
  fi
  valid_gradle_task_list "$GRADLE_BUILD_TASKS" || {
    message "Invalid profile" "GRADLE_BUILD_TASKS must contain valid Gradle task names. Check $file."
    return 1
  }
  if [[ -n "$GRADLE_VALIDATE_TASKS" ]]; then
    valid_gradle_task_list "$GRADLE_VALIDATE_TASKS" || {
      message "Invalid profile" "GRADLE_VALIDATE_TASKS must contain valid Gradle task names. Check $file."
      return 1
    }
  fi
  valid_gradle_task_list "$GRADLE_RELEASE_TASKS" || {
    message "Invalid profile" "GRADLE_RELEASE_TASKS must contain valid Gradle task names. Check $file."
    return 1
  }
  # Dashboard workers are pinned to a profile and must not change the global
  # terminal/default project selection while another tab is using it.
  if [[ -z "${ANDROID_DEVCONSOLE_PROFILE_SLUG:-}" ]]; then
    printf '%s\n' "$file" > "$ACTIVE_FILE"
  fi
}

choose_profile() {
  local -a files=() labels=() args=() result
  mapfile -t files < <(profile_files)
  if ((${#files[@]} == 0)); then
    message "No project profiles" "No profiles exist yet. Choose Add project profile from the main menu."
    return 1
  fi
  if ((${#files[@]} == 1)); then load_profile "${files[0]}"; return; fi
  local file
  for file in "${files[@]}"; do
    labels+=("$(basename "$file" .conf)" "$(grep -m1 '^# Description:' "$file" | sed 's/^# Description: *//' || true)")
  done
  if command -v dialog >/dev/null 2>&1; then
    result="$(dialog --stdout --title "Select Android project" --menu "Choose a configured project" 18 76 10 "${labels[@]}")" || return 1
  else
    printf '\nConfigured projects:\n'
    local i=0
    for ((i=0;i<${#files[@]};i++)); do printf ' %d) %s\n' "$((i+1))" "$(basename "${files[$i]}" .conf)"; done
    printf 'Select number: '; read -r result
    [[ "$result" =~ ^[0-9]+$ ]] && ((result>=1 && result<=${#files[@]})) || return 1
    result="$(basename "${files[$((result-1))]}" .conf)"
  fi
  for file in "${files[@]}"; do
    if [[ "$(basename "$file" .conf)" == "$result" ]]; then load_profile "$file"; return; fi
  done
  return 1
}

ensure_profile() {
  if [[ -n "$PROFILE_FILE" && -f "$PROFILE_FILE" ]]; then return 0; fi
  if [[ -f "$ACTIVE_FILE" ]]; then
    local saved
    saved="$(cat "$ACTIVE_FILE")"
    [[ "$saved" == "$PROFILE_DIR/"* && -f "$saved" ]] && load_profile "$saved" && return 0
  fi
  choose_profile
}

tracked_changes_exist() {
  ! git -C "$1" diff --quiet || ! git -C "$1" diff --cached --quiet
}

sync_worktree() {
  ensure_profile || return 1
  [[ -d "$PROJECT_DIR" ]] || { message "Source checkout not found" "Expected existing checkout: $PROJECT_DIR\n\nClone the project first, then update the profile."; return 1; }
  git -C "$PROJECT_DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1 || { message "Not a Git checkout" "$PROJECT_DIR is not a Git repository."; return 1; }
  git -C "$PROJECT_DIR" remote get-url "$REMOTE_NAME" >/dev/null 2>&1 || { message "Remote missing" "Git remote '$REMOTE_NAME' is not configured in $PROJECT_DIR."; return 1; }
  [[ "$BUILD_WORKTREE_DIR" != "$PROJECT_DIR" ]] || { message "Unsafe worktree path" "Build worktree must be separate from the source checkout."; return 1; }
  case "$BUILD_WORKTREE_DIR/" in "$PROJECT_DIR/"*) message "Unsafe worktree path" "The build worktree cannot be inside the source checkout."; return 1;; esac
  case "$PROJECT_DIR/" in "$BUILD_WORKTREE_DIR/"*) message "Unsafe worktree path" "The build worktree cannot be an ancestor of the source checkout."; return 1;; esac
  [[ "$BUILD_WORKTREE_DIR" != *"/../"* && "$BUILD_WORKTREE_DIR" != *"/./"* ]] || { message "Unsafe worktree path" "Use a normalized absolute worktree path without dot segments."; return 1; }

  run_command "Fetch $REMOTE_NAME/$TARGET_BRANCH" git -C "$PROJECT_DIR" fetch --no-tags "$REMOTE_NAME" "$TARGET_BRANCH" || return $?
  local fetched_sha
  fetched_sha="$(git -C "$PROJECT_DIR" rev-parse FETCH_HEAD)"
  say "Fetched commit: $fetched_sha"

  if [[ ! -e "$BUILD_WORKTREE_DIR" ]]; then
    mkdir -p "$(dirname "$BUILD_WORKTREE_DIR")"
    run_command "Create isolated build worktree" git -C "$PROJECT_DIR" worktree add --detach "$BUILD_WORKTREE_DIR" "$fetched_sha" || return $?
  else
    git -C "$BUILD_WORKTREE_DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1 || {
      message "Worktree path occupied" "$BUILD_WORKTREE_DIR exists but is not a Git worktree. Nothing was changed. Choose another path in the profile."; return 1;
    }
    local source_common build_common
    source_common="$(git -C "$PROJECT_DIR" rev-parse --path-format=absolute --git-common-dir)"
    build_common="$(git -C "$BUILD_WORKTREE_DIR" rev-parse --path-format=absolute --git-common-dir)"
    [[ "$source_common" == "$build_common" ]] || { message "Different repository" "The configured build directory belongs to another Git repository. Nothing was changed."; return 1; }
    if tracked_changes_exist "$BUILD_WORKTREE_DIR"; then
      message "Build worktree has tracked edits" "Tracked edits exist in $BUILD_WORKTREE_DIR. Review or commit them manually before syncing. No edits were discarded. Untracked generated assets are preserved."; return 1
    fi
    if [[ "$(git -C "$BUILD_WORKTREE_DIR" rev-parse HEAD)" != "$fetched_sha" ]]; then
      run_command "Fast-forward isolated worktree" git -C "$BUILD_WORKTREE_DIR" merge --ff-only "$fetched_sha" || {
        message "Cannot fast-forward" "The build worktree is not a simple ancestor of the fetched branch. No reset or force operation was attempted."; return 1;
      }
    else
      say "Build worktree is already at the fetched commit."
    fi
  fi
  local head
  head="$(git -C "$BUILD_WORKTREE_DIR" rev-parse --short HEAD)"
  message "Project synced" "$PROFILE_NAME is ready in its isolated build directory.\n\nBranch target: $TARGET_BRANCH\nBuild worktree commit: $head\n\nYour original checkout and untracked files were not switched, reset or cleaned."
}

read_gradle_words() {
  local raw="$1"; local -n destination="$2"
  destination=()
  # Intentional whitespace-delimited Gradle task/argument lists from the local profile.
  read -r -a destination <<< "$raw"
}

resolve_gradle_distribution_helper() {
  local script_dir candidate
  script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)" || return 1
  # Installed DevConsole places shared helpers beside the dashboard runtime.
  candidate="$script_dir/../share/android-devconsole/web/tools/gradle_distribution.py"
  if [[ -f "$candidate" && ! -L "$candidate" ]]; then
    printf '%s\n' "$candidate"
    return 0
  fi
  # Source-checkout execution (including the local test suite).
  candidate="$script_dir/../tools/gradle_distribution.py"
  if [[ -f "$candidate" && ! -L "$candidate" ]]; then
    printf '%s\n' "$candidate"
    return 0
  fi
  return 1
}

resolve_jdk_manager_helper() {
  local script_dir candidate
  script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)" || return 1
  candidate="$script_dir/../share/android-devconsole/web/tools/jdk_manager.py"
  if [[ -f "$candidate" && ! -L "$candidate" ]]; then printf '%s\n' "$candidate"; return 0; fi
  candidate="$script_dir/../tools/jdk_manager.py"
  if [[ -f "$candidate" && ! -L "$candidate" ]]; then printf '%s\n' "$candidate"; return 0; fi
  return 1
}

resolve_project_security_helper() {
  local script_dir candidate
  script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)" || return 1
  candidate="$script_dir/../share/android-devconsole/web/project_security.py"
  if [[ -f "$candidate" && ! -L "$candidate" ]]; then printf '%s\n' "$candidate"; return 0; fi
  candidate="$script_dir/../web/project_security.py"
  if [[ -f "$candidate" && ! -L "$candidate" ]]; then printf '%s\n' "$candidate"; return 0; fi
  return 1
}

resolve_artifact_validation_helper() {
  local script_dir candidate
  script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)" || return 1
  candidate="$script_dir/../share/android-devconsole/web/tools/artifact_validation.py"
  if [[ -f "$candidate" && ! -L "$candidate" ]]; then printf '%s\n' "$candidate"; return 0; fi
  candidate="$script_dir/../tools/artifact_validation.py"
  if [[ -f "$candidate" && ! -L "$candidate" ]]; then printf '%s\n' "$candidate"; return 0; fi
  return 1
}

require_project_trust() {
  ensure_profile || return 1
  local helper slug commit repository status_json identity
  helper="$(resolve_project_security_helper)" || {
    message "Project trust component missing" "Update DevConsole and run bash install.sh. Project build code was not executed."
    return 1
  }
  slug="$(basename "$PROFILE_FILE" .conf)"
  commit="$(git -C "$BUILD_WORKTREE_DIR" rev-parse --verify HEAD 2>/dev/null || true)"
  repository="${GITHUB_REPO:-$PROJECT_DIR}"
  [[ "$commit" =~ ^[0-9a-f]{40}$ ]] || {
    message "Project is not prepared" "Prepare the selected branch before running Gradle."
    return 1
  }
  local -a trust_args=(--config-root "$CONFIG_ROOT" --profile "$slug" --repo "$repository"
    --branch "$TARGET_BRANCH" --commit "$commit" --project-dir "$BUILD_WORKTREE_DIR")
  if python3 "$helper" status "${trust_args[@]}" >/dev/null 2>&1; then return 0; fi
  status_json="$(python3 "$helper" status "${trust_args[@]}" --json 2>/dev/null || true)"
  identity="$(printf '%s' "$status_json" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("identity",""))' 2>/dev/null || true)"
  [[ "$identity" =~ ^[0-9a-f]{64}$ ]] || {
    message "Project trust unavailable" "DevConsole could not compute a stable repository, branch, commit and working-tree identity. No imported code was executed."
    return 1
  }
  confirm "Repository: $repository\nBranch: $TARGET_BRANCH\nCommit: $commit\n\nGradle build scripts, plugins, wrapper code and preparation scripts execute with the Termux app user's permissions. This is NOT a sandbox: imported code can read and change files available to Termux. DevConsole filters unrelated credentials from Gradle's environment, but same-user file access cannot be reliably blocked. Trust is reset when repository, branch, commit or tracked working-tree changes.\n\nTrust this exact project state and continue?" || {
    message "Build not started" "Project execution trust was not granted. No Gradle code was executed."
    return 1
  }
  python3 "$helper" accept "${trust_args[@]}" --identity "$identity" >/dev/null || {
    message "Trust could not be saved" "The project changed during confirmation. Review its current branch and commit and retry."
    return 1
  }
}

run_gradle_with_project_jdk() {
  local project_dir="$1"; shift
  local helper
  helper="$(resolve_jdk_manager_helper)" || { printf 'Project JDK manager is missing. Update DevConsole and run bash install.sh again.\n' >&2; return 1; }
  command -v python3 >/dev/null 2>&1 || { printf 'Python 3 is required for project-aware JDK selection. Install it with: pkg install python\n' >&2; return 1; }
  python3 "$helper" exec --project "$project_dir" --selection "$JDK_SELECTION" --jdk-home "$JDK_HOME" -- "$@"
}
apply_gradle_network_mode() {
  local -n gradle_args_ref="$1"
  local mode="${ANDROID_DEVCONSOLE_GRADLE_MODE:-online}" arg found=0
  local -a filtered=()
  [[ -n "$mode" ]] || mode=online
  case "$mode" in
    offline)
      for arg in "${gradle_args_ref[@]}"; do
        if [[ "$arg" == "--offline" ]]; then found=1; fi
      done
      if ((found == 0)); then gradle_args_ref+=(--offline); fi
      ;;
    online)
      for arg in "${gradle_args_ref[@]}"; do
        [[ "$arg" == "--offline" ]] || filtered+=("$arg")
      done
      gradle_args_ref=("${filtered[@]}")
      ;;
  esac
}

persist_profile_updates() {
  [[ -f "$PROFILE_FILE" && ! -L "$PROFILE_FILE" ]] || { printf 'Cannot migrate a missing or unsafe project profile: %s\n' "$PROFILE_FILE" >&2; return 1; }
  command -v python3 >/dev/null 2>&1 || { printf 'Python 3 is required to safely migrate the project profile.\n' >&2; return 1; }
  python3 - "$PROFILE_FILE" "$@" <<'PY'
import os, shlex, stat, sys, tempfile
from pathlib import Path
profile = Path(sys.argv[1]); args = sys.argv[2:]
if len(args) % 2: raise SystemExit("Profile migration requires key/value pairs.")
if profile.is_symlink() or not profile.is_file(): raise SystemExit("Refusing to update a missing or symlinked profile.")
updates = dict(zip(args[0::2], args[1::2])); lines = profile.read_text(encoding="utf-8").splitlines()
for key, value in updates.items():
    replacement = key + "=" + shlex.quote(value)
    matches = [i for i, line in enumerate(lines) if line.startswith(key + "=")]
    if matches: lines[matches[-1]] = replacement
    else: lines.append(replacement)
mode = stat.S_IMODE(profile.stat().st_mode)
fd, temporary = tempfile.mkstemp(prefix=profile.name + ".tmp.", dir=str(profile.parent))
try:
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
        stream.write("\n".join(lines) + "\n"); stream.flush(); os.fsync(stream.fileno())
    os.chmod(temporary, mode); os.replace(temporary, profile)
except Exception:
    try: os.unlink(temporary)
    except OSError: pass
    raise
PY
}

discover_android_gradle_root() {
  local search_root="$1" wrapper candidate relative rank best_rank=99999 best_path="" rest
  [[ -d "$search_root" && ! -L "$search_root" ]] || return 1
  while IFS= read -r -d '' wrapper; do
    candidate="${wrapper%/gradlew}"
    [[ -f "$candidate/gradlew" && ! -L "$candidate/gradlew" ]] || continue
    [[ ( -f "$candidate/settings.gradle" && ! -L "$candidate/settings.gradle" ) || ( -f "$candidate/settings.gradle.kts" && ! -L "$candidate/settings.gradle.kts" ) ]] || continue
    [[ ( -f "$candidate/app/build.gradle" && ! -L "$candidate/app/build.gradle" ) || ( -f "$candidate/app/build.gradle.kts" && ! -L "$candidate/app/build.gradle.kts" ) ]] || continue
    if [[ "$candidate" == "$search_root" ]]; then relative="."; rank=0
    else
      relative="${candidate#"$search_root"/}"; rest="$relative"; rank=0
      while [[ "$rest" == */* ]]; do rank=$((rank + 1)); rest="${rest#*/}"; done
      rank=$((rank + 1))
    fi
    case "$relative" in .build-source/*) rank=$((rank + 100));; esac
    if ((rank < best_rank)); then best_rank="$rank"; best_path="$candidate"; fi
  done < <(find "$search_root" -mindepth 1 -maxdepth 7 \
    \( -type d \( -name .git -o -name .gradle -o -name build -o -name node_modules \) -prune \) -o \
    \( -type f -name gradlew -print0 \) 2>/dev/null)
  [[ -n "$best_path" ]] || return 1
  printf '%s\n' "$best_path"
}

repair_stale_gradle_profile() {
  [[ -n "$GRADLE_PREPARE_SCRIPT" ]] || return 0
  local prepare_path="$BUILD_WORKTREE_DIR/$GRADLE_PREPARE_SCRIPT"
  [[ -f "$prepare_path" && ! -L "$prepare_path" ]] && return 0
  local gradle_root
  if ! gradle_root="$(discover_android_gradle_root "$BUILD_WORKTREE_DIR")"; then return 0; fi
  local worktree_real root_real new_gradle_dir old_gradle_dir
  worktree_real="$(cd "$BUILD_WORKTREE_DIR" && pwd -P)" || return 0
  root_real="$(cd "$gradle_root" && pwd -P)" || return 0
  if [[ "$root_real" == "$worktree_real" ]]; then new_gradle_dir=""
  elif [[ "$root_real" == "$worktree_real/"* ]]; then new_gradle_dir="${root_real#"$worktree_real"/}"
  else return 0; fi
  old_gradle_dir="$GRADLE_PROJECT_DIR"
  local debug_path="$APK_RELATIVE_PATH" release_path="$RELEASE_APK_RELATIVE_PATH" bundle_path="$RELEASE_AAB_RELATIVE_PATH" suffix new_prefix
  new_prefix="${new_gradle_dir:+$new_gradle_dir/}"
  if [[ -n "$old_gradle_dir" ]]; then
    suffix="app/build/outputs/apk/debug/app-debug.apk"; [[ "$debug_path" == "$old_gradle_dir/$suffix" ]] && debug_path="$new_prefix$suffix"
    suffix="app/build/outputs/apk/release/app-release.apk"; [[ "$release_path" == "$old_gradle_dir/$suffix" ]] && release_path="$new_prefix$suffix"
    suffix="app/build/outputs/bundle/release/app-release.aab"; [[ "$bundle_path" == "$old_gradle_dir/$suffix" ]] && bundle_path="$new_prefix$suffix"
  fi
  local -a updates=(GRADLE_PROJECT_DIR "$new_gradle_dir" GRADLE_PREPARE_SCRIPT "" GRADLE_PREPARE_ARGS "")
  [[ "$debug_path" == "$APK_RELATIVE_PATH" ]] || updates+=(APK_RELATIVE_PATH "$debug_path")
  [[ "$release_path" == "$RELEASE_APK_RELATIVE_PATH" ]] || updates+=(RELEASE_APK_RELATIVE_PATH "$release_path")
  [[ "$bundle_path" == "$RELEASE_AAB_RELATIVE_PATH" ]] || updates+=(RELEASE_AAB_RELATIVE_PATH "$bundle_path")
  if ! persist_profile_updates "${updates[@]}"; then
    message "Project profile migration failed" "DevConsole found the Android Gradle project at ${new_gradle_dir:-.}, but could not safely save the corrected profile. No build was started."; return 1
  fi
  GRADLE_PROJECT_DIR="$new_gradle_dir"; GRADLE_PREPARE_SCRIPT=""; GRADLE_PREPARE_ARGS=""
  APK_RELATIVE_PATH="$debug_path"; RELEASE_APK_RELATIVE_PATH="$release_path"; RELEASE_AAB_RELATIVE_PATH="$bundle_path"
  say "Recovered the legacy project profile."
  say "Detected Android Gradle root: ${GRADLE_PROJECT_DIR:-.}"
  say "Removed the obsolete preparation-script dependency and saved the corrected profile."
}
run_gradle_tasks() {
  local label="$1" raw_tasks="$2"; shift 2
  ensure_profile || return 1
  require_project_trust || return 1
  if [[ ! -d "$BUILD_WORKTREE_DIR" ]] || ! git -C "$BUILD_WORKTREE_DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    message "Build checkout not ready" "Run Sync latest code first."; return 1
  fi
  repair_stale_gradle_profile || return $?
  local -a tasks=() args=() prepare_args=()
  read_gradle_words "$raw_tasks" tasks
  read_gradle_words "$GRADLE_ARGS" args
  if [[ -n "$GRADLE_PREPARE_ARGS" ]]; then read_gradle_words "$GRADLE_PREPARE_ARGS" prepare_args; fi
  apply_gradle_network_mode args
  (("${#tasks[@]}" > 0)) || { message "No Gradle tasks configured" "Edit this profile and configure GRADLE_BUILD_TASKS / GRADLE_VALIDATE_TASKS."; return 1; }
  local gradle_dir="$BUILD_WORKTREE_DIR"
  [[ -n "$GRADLE_PROJECT_DIR" ]] && gradle_dir="$BUILD_WORKTREE_DIR/$GRADLE_PROJECT_DIR"
  local log_file="$LOG_DIR/$(date +%Y%m%d-%H%M%S)-$$-$RANDOM-gradle.log"
  say "$label"
  say "Project: $PROFILE_NAME | Commit: $(git -C "$BUILD_WORKTREE_DIR" rev-parse --short HEAD)"
  say "Tasks: ${tasks[*]}"
  say "Log: $log_file"

  if [[ -n "$GRADLE_PREPARE_SCRIPT" ]]; then
    local prepare_path="$BUILD_WORKTREE_DIR/$GRADLE_PREPARE_SCRIPT"
    [[ -f "$prepare_path" && ! -L "$prepare_path" ]] || {
      message "Project preparation helper missing" "$prepare_path was not found as a regular, non-symlink file in the isolated build worktree."
      return 1
    }
    say "Preparing project source: $GRADLE_PREPARE_SCRIPT ${prepare_args[*]}"
    set +e
    (cd "$BUILD_WORKTREE_DIR" && env -i HOME="$HOME" PATH="$PATH" PREFIX="${PREFIX:-}" TMPDIR="${TMPDIR:-$HOME/.tmp}" TMP="${TMP:-$HOME/.tmp}" LANG="${LANG:-C.UTF-8}" LD_LIBRARY_PATH="${LD_LIBRARY_PATH:-}" ANDROID_HOME="${ANDROID_HOME:-}" ANDROID_SDK_ROOT="${ANDROID_SDK_ROOT:-}" JAVA_HOME="${JAVA_HOME:-}" GRADLE_USER_HOME="${GRADLE_USER_HOME:-$HOME/.gradle}" sh "./$GRADLE_PREPARE_SCRIPT" "${prepare_args[@]}") 2>&1 | bounded_log_stream "$log_file"
    local prepare_status=${PIPESTATUS[0]}
    set -e
    if ((prepare_status != 0)); then
      message "Project preparation failed" "Exit code: $prepare_status\n\nReview the log:\n$log_file"
      return "$prepare_status"
    fi
  fi

  [[ -f "$gradle_dir/gradlew" && ! -L "$gradle_dir/gradlew" ]] || {
    message "Gradle wrapper missing" "$gradle_dir/gradlew was not found after project preparation."
    return 1
  }
  local worktree_real gradle_real
  worktree_real="$(cd "$BUILD_WORKTREE_DIR" && pwd -P)"
  gradle_real="$(cd "$gradle_dir" && pwd -P)"
  case "$gradle_real/" in "$worktree_real/"*) ;; *)
    message "Unsafe Gradle project path" "The configured Gradle project resolves outside the isolated build worktree. Nothing was executed."
    return 1 ;;
  esac

  say "Gradle project: $gradle_real"
  local distribution_helper gradle_user_home jdk_manager_helper
  distribution_helper="$(resolve_gradle_distribution_helper)" || {
    message "Gradle distribution manager missing" "The installed DevConsole is missing tools/gradle_distribution.py. Update the DevConsole source checkout and run bash install.sh again. The project wrapper and build files were not changed."
    return 1
  }
  command -v python3 >/dev/null 2>&1 || {
    message "Python 3 missing" "The verified Gradle distribution manager requires Python 3. Install it with: pkg install python"
    return 1
  }
  jdk_manager_helper="$(resolve_jdk_manager_helper)" || { message "Project JDK manager missing" "The installed DevConsole is missing tools/jdk_manager.py. Update DevConsole and run bash install.sh again."; return 1; }
  gradle_user_home="${GRADLE_USER_HOME:-$HOME/.gradle}"
  [[ "$gradle_user_home" == /* ]] || gradle_user_home="$gradle_dir/$gradle_user_home"
  local -a distribution_command=(python3 "$distribution_helper" run
    --gradle-dir "$gradle_dir"
    --wrapper "$gradle_dir/gradlew"
    --cache-root "$STATE_ROOT/gradle-distributions"
    --gradle-user-home "$gradle_user_home")
  local arg
  for arg in "${args[@]}"; do
    if [[ "$arg" == "--offline" ]]; then distribution_command+=(--offline); break; fi
  done
  distribution_command+=(-- "${tasks[@]}" "${args[@]}")
  local -a jdk_command=(python3 "$jdk_manager_helper" exec --project "$gradle_dir" --selection "$JDK_SELECTION" --jdk-home "$JDK_HOME" -- "${distribution_command[@]}")
  set +e
  "${jdk_command[@]}" 2>&1 | bounded_log_stream "$log_file"
  local status=${PIPESTATUS[0]}
  set -e
  printf '\nGradle exit code: %s\n' "$status"
  if ((status == 0)); then
    message "Gradle succeeded" "$label completed successfully.\n\nLog: $log_file"
  elif grep -q '^DEVCONSOLE_DISTRIBUTION_ERROR:' "$log_file"; then
    message "Gradle distribution setup failed" "DevConsole could not prepare the exact Gradle distribution required by this project's wrapper. The Gradle build tasks were not started, and no project Gradle version was changed.\n\nReview the log:\n$log_file"
  else
    message "Gradle build failed" "The Gradle distribution was prepared or an existing local installation was reused, but Gradle exited with code $status. Review the build/compiler output in:\n$log_file"
  fi
  return "$status"
}

