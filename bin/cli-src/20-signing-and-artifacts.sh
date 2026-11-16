valid_env_name() {
  [[ "${1:-}" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]]
}

read_secret() {
  local title="$1" prompt="$2" value
  if command -v dialog >/dev/null 2>&1 && [[ -t 2 ]]; then
    value="$(dialog --stdout --title "$title" --passwordbox "$prompt" 10 72)" || return 1
  else
    printf '%s: ' "$prompt" >&2
    IFS= read -r -s value || { printf '\n' >&2; return 1; }
    printf '\n' >&2
  fi
  printf '%s' "$value"
}

configure_local_keystore() {
  ensure_profile || return 1
  command -v keytool >/dev/null 2>&1 || { message "Java keytool missing" "Install a JDK in Termux or make keytool available on PATH."; return 1; }
  local source_path source_dir source_abs alias store_password output status
  source_path="$(prompt_value "Local release signing" "Path to your downloaded .jks/.keystore file" "${LOCAL_KEYSTORE_PATH:-}")" || return 1
  case "$source_path" in
    "~") source_path="$HOME" ;;
    "~/"*) source_path="$HOME/${source_path#\~/}" ;;
  esac
  [[ -f "$source_path" && -r "$source_path" ]] || { message "Keystore not readable" "The selected file does not exist or cannot be read. Nothing was changed."; return 1; }
  source_dir="$(cd "$(dirname "$source_path")" && pwd)" || return 1
  source_abs="$source_dir/$(basename "$source_path")"
  alias="$(prompt_value "Local release signing" "Key alias inside the keystore" "$LOCAL_KEY_ALIAS")" || return 1
  [[ -n "$alias" ]] || { message "Alias required" "Enter the key alias from your keystore."; return 1; }
  store_password="$(read_secret "Local release signing" "Keystore password (not saved)")" || return 1
  [[ -n "$store_password" ]] || { message "Password required" "The keystore password cannot be empty."; return 1; }
  export DEVCONSOLE_VERIFY_STORE_PASSWORD="$store_password"
  unset store_password
  set +e
  output="$(keytool -list -keystore "$source_abs" -storepass:env DEVCONSOLE_VERIFY_STORE_PASSWORD -alias "$alias" 2>&1)"
  status=$?
  set -e
  unset DEVCONSOLE_VERIFY_STORE_PASSWORD
  if ((status != 0)); then
    message "Keystore validation failed" "keytool could not open the specified alias. Check the file, password and alias.\n\n$output"
    return 1
  fi

  # Keep a private copy in Termux app storage; do not move or modify the download.
  local slug secure_dir destination
  slug="$(basename "$PROFILE_FILE" .conf)"
  secure_dir="$SIGNING_DIR/keystores/$slug"
  mkdir -p "$secure_dir"
  chmod 700 "$SIGNING_DIR" "$SIGNING_DIR/keystores" "$secure_dir"
  destination="$secure_dir/$(basename "$source_abs")"
  if [[ -e "$destination" ]] && ! cmp -s "$source_abs" "$destination"; then
    confirm "A different keystore already exists at the private destination. Replace that private copy?\n\n$destination\n\nThe original downloaded file will not be changed." || return 0
  fi
  if [[ ! -e "$destination" ]] || ! cmp -s "$source_abs" "$destination"; then
    cp -- "$source_abs" "$destination" || { message "Keystore copy failed" "Could not copy the validated keystore into $secure_dir. The source file was not changed."; return 1; }
  fi
  chmod 600 "$destination"
  LOCAL_KEYSTORE_PATH="$destination"
  LOCAL_KEY_ALIAS="$alias"
  save_signing_state || { message "Could not save signing settings" "Check permissions under $SIGNING_DIR."; return 1; }
  message "Local keystore configured" "Validated the keystore and saved a private copy under Termux app storage. The original downloaded file was left unchanged.\n\nPrivate copy: $LOCAL_KEYSTORE_PATH\nAlias: $LOCAL_KEY_ALIAS\n\nOnly this path and alias are saved locally (permission 600). Passwords are never saved. Choose Local Termux in Release signing mode to use it."
}
set_release_signing_mode() {
  ensure_profile || return 1
  local selected
  if command -v dialog >/dev/null 2>&1 && [[ -t 1 ]]; then
    selected="$(dialog --stdout --title "Release signing mode" --menu "Choose how this project's Release build is signed" 14 76 4 \
      local "Local Termux keystore (passwords prompted each build)" \
      github "GitHub Actions (repository environment secrets)" \
      unsigned "Unsigned Release build (no signing secrets)" )" || return 0
  else
    printf '\nRelease signing mode:\n  1) Local Termux keystore\n  2) GitHub Actions\n  3) Unsigned Release build\nSelect [1-3]: '
    read -r selected || return 1
    case "$selected" in
      1|local) selected=local;;
      2|github) selected=github;;
      3|unsigned) selected=unsigned;;
      *) return 1;;
    esac
  fi
  SIGNING_MODE="$selected"
  save_signing_state || return 1
  local description
  case "$SIGNING_MODE" in
    local) description="Release APK/AAB will be built in Termux and signed using the locally stored keystore path. Passwords are prompted each time." ;;
    github) description="Release build will be dispatched to the configured GitHub Actions workflow. Signing secrets remain in the GitHub environment." ;;
    unsigned) description="Release build runs in Termux without the configured signing environment variables." ;;
  esac
  message "Signing mode saved" "$description"
}

redact_stream() {
  local store_password="${1:-}" key_password="${2:-}" line
  while IFS= read -r line || [[ -n "$line" ]]; do
    [[ -z "$store_password" ]] || line="${line//"$store_password"/[REDACTED]}"
    [[ -z "$key_password" ]] || line="${line//"$key_password"/[REDACTED]}"
    printf '%s\n' "$line"
  done
}

validate_signing_env_names() {
  local name
  for name in "$LOCAL_SIGNING_KEYSTORE_PATH_ENV" "$LOCAL_SIGNING_STORE_PASSWORD_ENV" "$LOCAL_SIGNING_KEY_ALIAS_ENV" "$LOCAL_SIGNING_KEY_PASSWORD_ENV"; do
    valid_env_name "$name" || { message "Invalid signing variable" "'$name' is not a valid environment variable name. Edit the project profile."; return 1; }
  done
  [[ "$LOCAL_SIGNING_KEYSTORE_PATH_ENV" != "$LOCAL_SIGNING_STORE_PASSWORD_ENV" &&
     "$LOCAL_SIGNING_KEYSTORE_PATH_ENV" != "$LOCAL_SIGNING_KEY_ALIAS_ENV" &&
     "$LOCAL_SIGNING_KEYSTORE_PATH_ENV" != "$LOCAL_SIGNING_KEY_PASSWORD_ENV" &&
     "$LOCAL_SIGNING_STORE_PASSWORD_ENV" != "$LOCAL_SIGNING_KEY_ALIAS_ENV" &&
     "$LOCAL_SIGNING_STORE_PASSWORD_ENV" != "$LOCAL_SIGNING_KEY_PASSWORD_ENV" &&
     "$LOCAL_SIGNING_KEY_ALIAS_ENV" != "$LOCAL_SIGNING_KEY_PASSWORD_ENV" ]] || {
    message "Duplicate signing variable names" "Each local signing environment variable must have a distinct name."; return 1;
  }
}

android_build_tool() {
  local name="$1" sdk candidate
  command -v "$name" >/dev/null 2>&1 && { command -v "$name"; return 0; }
  local roots=()
  [[ -n "${ANDROID_HOME:-}" ]] && roots+=("$ANDROID_HOME")
  [[ -n "${ANDROID_SDK_ROOT:-}" ]] && roots+=("$ANDROID_SDK_ROOT")
  [[ -n "${PREFIX:-}" ]] && roots+=("$PREFIX/opt/android-sdk")
  roots+=("$HOME/Android/Sdk")
  for sdk in "${roots[@]}"; do
    [[ -d "$sdk/build-tools" ]] || continue
    candidate="$(find "$sdk/build-tools" -type f -name "$name" 2>/dev/null | sort -V | tail -n 1)"
    [[ -n "$candidate" && -x "$candidate" ]] && { printf '%s\n' "$candidate"; return 0; }
  done
  return 1
}

artifact_is_within_build_worktree() {
  local relative="$1" root candidate resolved
  root="$(cd "$BUILD_WORKTREE_DIR" 2>/dev/null && pwd -P)" || return 1
  candidate="$root/$relative"

  # Gradle/tooling may expose an APK through a symlink. Resolve the complete
  # path (including symlinked parents) and allow it only when the final target
  # is still inside this isolated worktree. This preserves the worktree
  # boundary without rejecting harmless in-tree aliases.
  resolved="$(realpath -e -- "$candidate" 2>/dev/null)" || return 1
  [[ -f "$resolved" ]] || return 1
  case "$resolved/" in
    "$root/"*) return 0 ;;
    *) return 1 ;;
  esac
}

read_project_version_name() {
  python3 - "$BUILD_WORKTREE_DIR" "$GRADLE_PROJECT_DIR" <<'PY'
import re
import sys
from pathlib import Path

worktree = Path(sys.argv[1]).resolve()
project_relative = sys.argv[2].strip()
roots = []

# A Gradle project may be nested inside the isolated build worktree. Prefer
# the configured Gradle root, but reject paths that escape the worktree.
if project_relative:
    candidate = (worktree / project_relative).resolve()
    try:
        candidate.relative_to(worktree)
    except ValueError:
        candidate = None
    if candidate is not None and candidate.is_dir():
        roots.append(candidate)

roots.append(worktree)
unique_roots = []
for root in roots:
    if root not in unique_roots:
        unique_roots.append(root)
roots = unique_roots

version = ""
for root in roots:
    for relative in ("version.properties", "gradle.properties"):
        try:
            lines = (root / relative).read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            if line.lstrip().startswith("#"):
                continue
            match = re.match(r"^\s*VERSION_NAME\s*=\s*(.*?)\s*$", line)
            if match:
                version = match.group(1).strip().strip("\"'")
                if version:
                    break
        if version:
            break
    if version:
        break

if not version:
    for root in roots:
        for relative in ("app/build.gradle.kts", "app/build.gradle", "build.gradle.kts", "build.gradle"):
            try:
                source = (root / relative).read_text(encoding="utf-8")
            except OSError:
                continue
            match = re.search(r"\bversionName\s*(?:=\s*)?[\"']([^\"']+)[\"']", source)
            if match:
                version = match.group(1).strip()
                break
        if version:
            break

version = re.sub(r"[^A-Za-z0-9._+-]+", "-", version).strip(".-+")
if version:
    print(version)
PY
}

apk_zip_is_installable() {
  python3 - "$1" <<'PY'
import sys
import zipfile

path = sys.argv[1]
try:
    with zipfile.ZipFile(path) as archive:
        bad_member = archive.testzip()
        if bad_member is not None:
            raise SystemExit(f"APK ZIP member is corrupt: {bad_member}")
        names = set(archive.namelist())
        if "AndroidManifest.xml" not in names:
            raise SystemExit("APK has no AndroidManifest.xml")
        if not any(name == "classes.dex" or (name.startswith("classes") and name.endswith(".dex")) for name in names):
            raise SystemExit("APK has no DEX bytecode")
except (OSError, zipfile.BadZipFile) as error:
    raise SystemExit(f"APK is not a readable Android ZIP package: {error}")
PY
}

validate_apk_artifact() {
  local apk="$1" kind="${2:-release}" require_signature="${3:-false}"
  local relative="${apk#"$BUILD_WORKTREE_DIR"/}"
  artifact_is_within_build_worktree "$relative" || {
    printf 'APK validation failed: configured artifact is a symlink, missing, or resolves outside the build worktree: %s\n' "$apk" >&2
    return 1
  }
  [[ -f "$apk" && -s "$apk" ]] || { printf 'APK validation failed: file is missing or empty: %s\n' "$apk" >&2; return 1; }
  local bytes
  bytes="$(wc -c < "$apk" | tr -d '[:space:]')"
  if ! apk_zip_is_installable "$apk"; then
    printf 'APK validation failed: %s is not a structurally valid Android APK.\n' "$apk" >&2
    return 1
  fi

  # File-size policy is an explicit per-profile opt-in. It is never inferred from an app ID
  # or from a previously published APK size; archive structure and signing are the real gates.
  if [[ "$kind" == release && "$RELEASE_APK_MIN_BYTES" =~ ^[0-9]+$ ]] && ((RELEASE_APK_MIN_BYTES > 0 && bytes < RELEASE_APK_MIN_BYTES)); then
    printf 'Release APK rejected: %s is %s bytes; the explicitly configured profile minimum is %s bytes.\n' "$apk" "$bytes" "$RELEASE_APK_MIN_BYTES" >&2
    return 1
  fi

  if [[ -n "$ANDROID_PACKAGE" && "$kind" == release && "$RELEASE_APK_REQUIRE_METADATA" == true ]]; then
    local metadata_file expected_version
    metadata_file="${apk%/*}/output-metadata.json"
    expected_version="$(read_project_version_name)"
    if ! python3 - "$metadata_file" "$apk" "$ANDROID_PACKAGE" "$expected_version" <<'PY'
import json
import sys
from pathlib import Path

metadata_path, apk_path, expected_package, expected_version = sys.argv[1:]
try:
    metadata = json.loads(Path(metadata_path).read_text(encoding="utf-8"))
except (OSError, ValueError) as error:
    raise SystemExit(f"Gradle APK output metadata is missing or invalid: {error}")

actual_package = metadata.get("applicationId")
if actual_package != expected_package:
    raise SystemExit(f"Gradle output metadata package ID is {actual_package!r}; expected {expected_package!r}")

variant = metadata.get("variantName")
if variant and variant.lower() != "release":
    raise SystemExit(f"Gradle output metadata describes variant {variant!r}, not Release")

apk_name = Path(apk_path).name
elements = metadata.get("elements")
if not isinstance(elements, list):
    raise SystemExit("Gradle APK output metadata has no elements list")
matching = [entry for entry in elements if isinstance(entry, dict) and entry.get("outputFile") == apk_name]
if not matching:
    raise SystemExit(f"Gradle APK output metadata does not list {apk_name!r}")

if expected_version:
    versions = {str(entry.get("versionName", "")) for entry in matching}
    if expected_version not in versions:
        raise SystemExit(f"Gradle APK output version is {sorted(versions)!r}; expected {expected_version!r}")
PY
    then
      printf 'APK validation failed: Gradle output metadata does not match the configured package/version.\n' >&2
      return 1
    fi
  fi

  local validation_helper
  validation_helper="$(resolve_artifact_validation_helper)" || {
    printf 'APK validation failed: the shared DevConsole artifact validator is missing. Update DevConsole and run install.sh.\n' >&2
    return 1
  }
  local -a validation_command=(python3 "$validation_helper" --kind apk --path "$apk" --allowed-root "$BUILD_WORKTREE_DIR")
  if [[ "$kind" == release ]]; then
    validation_command+=(--require-signature --require-metadata --require-release-tools)
    if [[ -n "$RELEASE_EXPECTED_SIGNER_SHA256" ]]; then
      validation_command+=(--expected-signer "$RELEASE_EXPECTED_SIGNER_SHA256")
    fi
  elif [[ "$require_signature" == true ]]; then
    validation_command+=(--require-signature)
  fi
  if [[ -n "$ANDROID_PACKAGE" ]]; then
    validation_command+=(--expected-package "$ANDROID_PACKAGE")
    if [[ -n "$ANDROID_VERSION_NAME" ]]; then validation_command+=(--expected-version-name "$ANDROID_VERSION_NAME"); fi
    if [[ -n "$ANDROID_VERSION_CODE" ]]; then validation_command+=(--expected-version-code "$ANDROID_VERSION_CODE"); fi
  fi
  if [[ -n "$BUNDLETOOL_PATH" ]]; then validation_command+=(--bundletool-path "$BUNDLETOOL_PATH"); fi
  if [[ -n "$BUNDLETOOL_SHA256" ]]; then validation_command+=(--bundletool-sha256 "$BUNDLETOOL_SHA256"); fi
  local validation_output
  if ! validation_output="$("${validation_command[@]}" 2>&1)"; then
    printf 'APK validation failed: %s\n' "$validation_output" >&2
    return 1
  fi
  printf 'APK validation passed: %s (%s bytes); %s\n' "$apk" "$bytes" "$validation_output"
}

validate_release_aab_artifact() {
  local aab="$1" relative="${1#"$BUILD_WORKTREE_DIR"/}" helper
  artifact_is_within_build_worktree "$relative" || {
    printf 'Release AAB rejected: configured artifact is missing, a symlink, or resolves outside the build worktree: %s\\n' "$aab" >&2
    return 1
  }
  [[ -f "$aab" && -s "$aab" ]] || {
    printf 'Release AAB rejected: file is missing or empty: %s\\n' "$aab" >&2
    return 1
  }
  helper="$(resolve_artifact_validation_helper)" || {
    printf 'Release AAB rejected: shared artifact validator is missing. Update DevConsole and run install.sh.\\n' >&2
    return 1
  }
  local -a validation_command=(python3 "$helper" --kind aab --path "$aab"
    --allowed-root "$BUILD_WORKTREE_DIR"
    --require-signature --require-metadata --require-release-tools)
  [[ -n "$RELEASE_EXPECTED_SIGNER_SHA256" ]] && validation_command+=(--expected-signer "$RELEASE_EXPECTED_SIGNER_SHA256")
  [[ -n "$ANDROID_PACKAGE" ]] && validation_command+=(--expected-package "$ANDROID_PACKAGE")
  [[ -n "$ANDROID_VERSION_NAME" ]] && validation_command+=(--expected-version-name "$ANDROID_VERSION_NAME")
  [[ -n "$ANDROID_VERSION_CODE" ]] && validation_command+=(--expected-version-code "$ANDROID_VERSION_CODE")
  [[ -n "$BUNDLETOOL_PATH" ]] && validation_command+=(--bundletool-path "$BUNDLETOOL_PATH")
  [[ -n "$BUNDLETOOL_SHA256" ]] && validation_command+=(--bundletool-sha256 "$BUNDLETOOL_SHA256")
  local output
  if ! output="$("${validation_command[@]}" 2>&1)"; then
    printf 'Release AAB validation failed: %s\\n' "$output" >&2
    return 1
  fi
  printf 'Release AAB validation passed: %s\\n' "$output"
}

run_release_gradle() {
  local mode="$1"
  ensure_profile || return 1
  require_project_trust || return 1
  if [[ "$mode" == local ]]; then
    confirm "The trusted Gradle project will have access to the local Release keystore and signing passwords for this operation. Build scripts and plugins can read this material. Continue only if you trust this exact repository, branch and commit." || return 1
  fi
  if [[ ! -d "$BUILD_WORKTREE_DIR" ]] || ! git -C "$BUILD_WORKTREE_DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    message "Build checkout not ready" "Run Sync latest code first."; return 1
  fi
  local gradle_dir="$BUILD_WORKTREE_DIR"
  [[ -n "$GRADLE_PROJECT_DIR" ]] && gradle_dir="$BUILD_WORKTREE_DIR/$GRADLE_PROJECT_DIR"
  [[ -f "$gradle_dir/gradlew" && ! -L "$gradle_dir/gradlew" ]] || { message "Gradle wrapper missing" "$gradle_dir/gradlew was not found."; return 1; }
  local -a tasks=() args=()
  read_gradle_words "$GRADLE_RELEASE_TASKS" tasks
  read_gradle_words "$GRADLE_ARGS" args
  apply_gradle_network_mode args
  ((${#tasks[@]} > 0)) || { message "No Release Gradle tasks" "Configure GRADLE_RELEASE_TASKS in the project profile."; return 1; }
  local aapt2_clean_marker="$CONFIG_ROOT/aapt2-compat-clean-required"
  local clean_after_aapt2_setup=false
  if [[ -f "$aapt2_clean_marker" ]]; then
    if [[ "${tasks[0]:-}" != clean ]]; then tasks=("clean" "${tasks[@]}"); fi
    clean_after_aapt2_setup=true
    say "AAPT2 compatibility changed; running one clean Release rebuild to discard old optimized resource outputs."
  fi
  local log_file="$LOG_DIR/$(date +%Y%m%d-%H%M%S)-$$-$RANDOM-release-gradle.log"
  say "Build Release ($mode signing)"
  say "Project: $PROFILE_NAME | Commit: $(git -C "$BUILD_WORKTREE_DIR" rev-parse --short HEAD)"
  say "Gradle project: $gradle_dir | JDK selection: $JDK_SELECTION"
  say "Tasks: ${tasks[*]}"
  say "Log: $log_file"
  local status
  validate_signing_env_names || return 1
  local existing_release_apk="$BUILD_WORKTREE_DIR/$RELEASE_APK_RELATIVE_PATH"
  local verify_existing_signature=false
  [[ "$mode" == local || "$RELEASE_APK_REQUIRE_SIGNATURE" == true ]] && verify_existing_signature=true
  if [[ -L "$existing_release_apk" ]]; then
    message "Unsafe Release APK path" "The configured Release APK path is a symbolic link. Nothing was removed or built."
    return 1
  fi
  if [[ -e "$existing_release_apk" && ! -f "$existing_release_apk" ]]; then
    message "Invalid Release APK path" "The configured Release APK path exists but is not a regular file. Nothing was removed or built."
    return 1
  fi
  if [[ -f "$existing_release_apk" ]] && ! validate_apk_artifact "$existing_release_apk" release "$verify_existing_signature" >/dev/null 2>&1; then
    artifact_is_within_build_worktree "$RELEASE_APK_RELATIVE_PATH" || {
      message "Unsafe Release APK path" "The existing Release APK resolves outside the build worktree or through a symbolic-link parent. Nothing was removed or built."
      return 1
    }
    say "Existing Release APK failed integrity validation; removing only that APK so Gradle must recreate its package output."
    rm -f -- "$existing_release_apk" || {
      message "Cannot remove invalid APK" "Gradle cannot safely reuse the existing invalid Release artifact, and it could not be removed. Check file permissions."
      return 1
    }
  fi
  local distribution_helper gradle_user_home
  distribution_helper="$(resolve_gradle_distribution_helper)" || {
    message "Gradle distribution manager missing" "The verified Gradle distribution manager is required for Release. Update DevConsole and run bash install.sh."
    return 1
  }
  command -v python3 >/dev/null 2>&1 || { message "Python 3 missing" "The verified Gradle distribution manager requires Python 3."; return 1; }
  gradle_user_home="${GRADLE_USER_HOME:-$HOME/.gradle}"
  [[ "$gradle_user_home" == /* ]] || gradle_user_home="$gradle_dir/$gradle_user_home"
  local -a distribution_command=(python3 "$distribution_helper" run
    --gradle-dir "$gradle_dir" --wrapper "$gradle_dir/gradlew"
    --cache-root "$STATE_ROOT/gradle-distributions"
    --gradle-user-home "$gradle_user_home" --require-official)
  local arg
  for arg in "${args[@]}"; do
    if [[ "$arg" == "--offline" ]]; then distribution_command+=(--offline); break; fi
  done
  set +e
  if [[ "$mode" == local ]]; then
    [[ -f "$LOCAL_KEYSTORE_PATH" && -r "$LOCAL_KEYSTORE_PATH" && -n "$LOCAL_KEY_ALIAS" ]] || {
      set -e
      message "Local keystore not configured" "Choose Configure local keystore first. The selected path and alias are stored outside your repository."; return 1;
    }
    local store_password key_password
    store_password="$(read_secret "Release signing" "Keystore password (not saved)")" || { set -e; return 1; }
    key_password="$(read_secret "Release signing" "Private-key password (not saved)")" || { unset store_password; set -e; return 1; }
    [[ -n "$store_password" && -n "$key_password" ]] || { unset store_password key_password; set -e; message "Password required" "Both passwords must be non-empty."; return 1; }
    (
      cd "$gradle_dir"
      unset "${LOCAL_SIGNING_KEYSTORE_PATH_ENV}" "${LOCAL_SIGNING_STORE_PASSWORD_ENV}" "${LOCAL_SIGNING_KEY_ALIAS_ENV}" "${LOCAL_SIGNING_KEY_PASSWORD_ENV}"
      export "$LOCAL_SIGNING_KEYSTORE_PATH_ENV=$LOCAL_KEYSTORE_PATH"
      export "$LOCAL_SIGNING_STORE_PASSWORD_ENV=$store_password"
      export "$LOCAL_SIGNING_KEY_ALIAS_ENV=$LOCAL_KEY_ALIAS"
      export "$LOCAL_SIGNING_KEY_PASSWORD_ENV=$key_password"
      distribution_command+=(--signing-env-name "$LOCAL_SIGNING_KEYSTORE_PATH_ENV"
        --signing-env-name "$LOCAL_SIGNING_STORE_PASSWORD_ENV"
        --signing-env-name "$LOCAL_SIGNING_KEY_ALIAS_ENV"
        --signing-env-name "$LOCAL_SIGNING_KEY_PASSWORD_ENV"
        -- "${tasks[@]}" "${args[@]}")
      run_gradle_with_project_jdk "$gradle_dir" "${distribution_command[@]}"
    ) 2>&1 | redact_stream "$store_password" "$key_password" | bounded_log_stream "$log_file"
    status=${PIPESTATUS[0]}
    unset store_password key_password
  else
    (
      cd "$gradle_dir"
      unset "${LOCAL_SIGNING_KEYSTORE_PATH_ENV}" "${LOCAL_SIGNING_STORE_PASSWORD_ENV}" "${LOCAL_SIGNING_KEY_ALIAS_ENV}" "${LOCAL_SIGNING_KEY_PASSWORD_ENV}"
      distribution_command+=(-- "${tasks[@]}" "${args[@]}")
      run_gradle_with_project_jdk "$gradle_dir" "${distribution_command[@]}"
    ) 2>&1 | bounded_log_stream "$log_file"
    status=${PIPESTATUS[0]}
  fi
  set -e
  printf '\nGradle exit code: %s\n' "$status"
  if ((status == 0)) && [[ ! -f "$BUILD_WORKTREE_DIR/$RELEASE_APK_RELATIVE_PATH" ]]; then
    local unsigned_candidate=""
    unsigned_candidate="$(find "$gradle_dir" -type f -path "*/build/outputs/apk/release/*-unsigned.apk" -print -quit 2>/dev/null || true)"
    if [[ -n "$unsigned_candidate" ]]; then
      printf 'Release artifact diagnosis: Gradle produced an unsigned APK at %s, but the configured Release artifact is %s.\n' "$unsigned_candidate" "$BUILD_WORKTREE_DIR/$RELEASE_APK_RELATIVE_PATH" >&2
      if [[ "$mode" == local ]]; then
        printf 'Local signing was requested, but Gradle did not produce a signed APK. Check that the app module consumes the DevConsole signing environment variables and assigns the release signingConfig. The unsigned APK will not be renamed or accepted.\n' >&2
      else
        printf 'The project may use a different Release output filename. Update RELEASE_APK_RELATIVE_PATH only after confirming the intended artifact and signing policy.\n' >&2
      fi
      status=1
    fi
  fi
  if ((status == 0)); then
    local verify_signing=false
    # A locally signed Release must never pass validation without a verified signature.
    [[ "$mode" == local || "$RELEASE_APK_REQUIRE_SIGNATURE" == true ]] && verify_signing=true
    if ! validate_apk_artifact "$BUILD_WORKTREE_DIR/$RELEASE_APK_RELATIVE_PATH" release "$verify_signing"; then status=1; fi
  fi
  if ((status == 0)); then
    local aab_path="$BUILD_WORKTREE_DIR/$RELEASE_AAB_RELATIVE_PATH" bundle_requested=false gradle_task
    for gradle_task in "${tasks[@]}"; do
      [[ "${gradle_task##*:}" == bundleRelease ]] && bundle_requested=true
    done
    if [[ -e "$aab_path" || -L "$aab_path" || "$bundle_requested" == true ]]; then
      if ! validate_release_aab_artifact "$aab_path"; then status=1; fi
    fi
  fi
  if ((status == 0)) && [[ "$clean_after_aapt2_setup" == true ]]; then
    rm -f -- "$aapt2_clean_marker"
    say "One-time clean Release rebuild completed; pending marker cleared."
  fi
  if ((status == 0)); then
    message "Release build succeeded" "Release Gradle tasks completed.\n\nAPK: $BUILD_WORKTREE_DIR/$RELEASE_APK_RELATIVE_PATH\nAAB: $BUILD_WORKTREE_DIR/$RELEASE_AAB_RELATIVE_PATH\n\nLog: $log_file"
  else
    message "Release build failed" "Exit code: $status\n\nReview the log: $log_file"
  fi
  return "$status"
}

