show_status() {
  ensure_profile || return 1
  local source_head source_branch source_dirty build_head build_dirty apk_info release_info
  source_head="$(git -C "$PROJECT_DIR" rev-parse --short HEAD 2>/dev/null || echo unavailable)"
  source_branch="$(git -C "$PROJECT_DIR" branch --show-current 2>/dev/null || echo unavailable)"
  source_dirty="$(git -C "$PROJECT_DIR" status --short 2>/dev/null | wc -l | tr -d ' ')"
  if [[ -d "$BUILD_WORKTREE_DIR" ]] && git -C "$BUILD_WORKTREE_DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    build_head="$(git -C "$BUILD_WORKTREE_DIR" rev-parse --short HEAD)"
    build_dirty="$(git -C "$BUILD_WORKTREE_DIR" status --short | wc -l | tr -d ' ')"
  else build_head="not created"; build_dirty="-"; fi
  local apk="$BUILD_WORKTREE_DIR/$APK_RELATIVE_PATH"
  if [[ -s "$apk" ]]; then apk_info="Found: $(du -h "$apk" | awk '{print $1}') | $(date -r "$apk" '+%Y-%m-%d %H:%M')"; else apk_info="Not built yet"; fi
  local release_apk="$BUILD_WORKTREE_DIR/$RELEASE_APK_RELATIVE_PATH"
  if [[ -s "$release_apk" ]]; then release_info="Found: $(du -h "$release_apk" | awk '{print $1}') | $(date -r "$release_apk" '+%Y-%m-%d %H:%M')"; else release_info="Not built locally / may be built by GitHub Actions"; fi
  local local_key_status="not configured"
  [[ -n "$LOCAL_KEYSTORE_PATH" && -f "$LOCAL_KEYSTORE_PATH" ]] && local_key_status="configured (path and alias only; passwords not saved)"
  local body
  body="Profile: $PROFILE_NAME\nSource checkout: $PROJECT_DIR\nSource branch: $source_branch\nSource HEAD: $source_head\nSource working-tree entries: $source_dirty\n\nTarget branch: $TARGET_BRANCH\nBuild worktree: $BUILD_WORKTREE_DIR\nBuild HEAD: $build_head\nBuild worktree entries: $build_dirty\n\nAPK: $apk\nAPK status: $apk_info\nRelease APK: $release_apk\nRelease APK status: $release_info\nSigning mode: $SIGNING_MODE\nLocal keystore: $local_key_status\nGitHub signing environment: $GITHUB_SIGNING_ENVIRONMENT\nPackage: ${ANDROID_PACKAGE:-not configured}"
  message "Project status" "$body"
}

is_termux_file_sharing_enabled() {
  python3 - "$HOME/.termux/termux.properties" <<'PY'
import sys
from pathlib import Path
path = Path(sys.argv[1])
enabled = False
try:
    lines = path.read_text(encoding="utf-8").splitlines()
except OSError:
    lines = []
for line in lines:
    stripped = line.lstrip()
    if not stripped or stripped.startswith("#"):
        continue
    key, separator, value = stripped.partition("=")
    if separator and key.strip() == "allow-external-apps":
        enabled = value.split("#", 1)[0].strip().lower() == "true"
raise SystemExit(0 if enabled else 1)
PY
}

enable_termux_file_sharing() {
  command -v termux-open >/dev/null 2>&1 || {
    message "APK hand-off tool missing" "Install termux-tools first: pkg install termux-tools"
    return 127
  }
  local properties="$HOME/.termux/termux.properties"
  if ! is_termux_file_sharing_enabled; then
    confirm "Enable Termux APK file sharing?\\n\\nDevConsole needs allow-external-apps=true so termux-open can share an APK with Android's Package Installer. Security note: apps separately granted Termux's RUN_COMMAND permission may then execute commands inside Termux. Only enable this if you trust those apps. This setting remains enabled until you turn it off." || {
      message "No changes made" "Termux file sharing remains disabled. You can enable it later from Step 1 > Device readiness."
      return 0
    }
    mkdir -p "$HOME/.termux"
    chmod 700 "$HOME/.termux"
    python3 - "$properties" <<'PY' || return 1
import os
import re
import sys
from pathlib import Path
path = Path(sys.argv[1])
if path.is_symlink():
    raise SystemExit("Refusing to overwrite a symbolic-link termux.properties file.")
try:
    lines = path.read_text(encoding="utf-8").splitlines()
except FileNotFoundError:
    lines = []
except OSError as exc:
    raise SystemExit(f"Could not read {path}: {exc}")
lines = [line for line in lines if not re.match(r"^\s*allow-external-apps\s*=", line)]
lines.append("allow-external-apps = true")
temporary = path.with_name(path.name + f".tmp-{os.getpid()}")
try:
    temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.chmod(temporary, 0o600)
    os.replace(temporary, path)
finally:
    try:
        temporary.unlink()
    except FileNotFoundError:
        pass
PY
    chmod 600 "$properties"
  fi
  if command -v termux-reload-settings >/dev/null 2>&1; then
    if termux-reload-settings >/dev/null 2>&1; then
      message "APK hand-off is ready" "Termux file sharing is enabled and saved. You should not need to repeat this setting. Android may still require its separate Install unknown apps approval and confirmation for each APK."
      return 0
    fi
    message "Setting saved; restart Termux" "allow-external-apps=true was saved, but Termux could not reload preferences. Fully close and reopen Termux before retrying."
    return 0
  fi
  message "Setting saved; restart Termux" "allow-external-apps=true was saved. Fully close and reopen Termux before retrying."
}
install_apk() {
  ensure_profile || return 1
  local apk_kind="${1:-debug}" apk_relative="$APK_RELATIVE_PATH"
  [[ "$apk_kind" == release ]] && apk_relative="$RELEASE_APK_RELATIVE_PATH"
  local apk="$BUILD_WORKTREE_DIR/$apk_relative"
  [[ -s "$apk" ]] || { message "APK not found" "Build the APK first. Expected:\n$apk"; return 1; }
  local require_signature=false
  if [[ "$apk_kind" == release && ( "$RELEASE_APK_REQUIRE_SIGNATURE" == true || "$SIGNING_MODE" == local || "$SIGNING_MODE" == github ) ]]; then
    require_signature=true
  fi
  validate_apk_artifact "$apk" "$apk_kind" "$require_signature" || {
    message "APK validation failed" "DevConsole refused to open an invalid, incomplete, incorrectly versioned or unsigned Release APK. Correct the reported validation issue and rebuild.\n\nAPK: $apk"
    return 1
  }
  local installed="not installed"
  if [[ -n "$ANDROID_PACKAGE" ]] && command -v pm >/dev/null 2>&1 && pm path "$ANDROID_PACKAGE" >/dev/null 2>&1; then installed="already installed"; fi
  local warning="Android will handle signing compatibility. If this APK uses a different signing key from the installed app, Android will reject the update. Do not uninstall the existing app.\n\nInstalled package status: $installed\n\nAPK: $apk"
  confirm "$warning\n\nSend this APK to Android Package Installer?" || { printf 'Installer hand-off cancelled by user.\n'; return 0; }
  command -v termux-open >/dev/null 2>&1 || {
    message "Termux file hand-off unavailable" "The termux-open command is missing. Install it with: pkg install termux-tools\n\nNo file:// fallback is used because Android cannot reliably read an APK directly from Termux private storage using that URI."
    return 127
  }
  local properties="$HOME/.termux/termux.properties"
  if ! is_termux_file_sharing_enabled; then
    message "Termux file sharing is disabled" "Open Step 1 > Device readiness > Enable APK hand-off, review the security note and approve the one-time setup. Then retry this install."
    return 1
  fi
  say "Requesting Android Package Installer"
  printf 'APK: %s\n' "$apk"
  local open_status=0
  termux-open --view --content-type application/vnd.android.package-archive "$apk" || open_status=$?
  if ((open_status != 0)); then
    message "Package Installer hand-off failed" "termux-open returned exit code $open_status. Check Termux external-app access and retry.\n\nAPK: $apk"
    return "$open_status"
  fi
  printf 'Installer hand-off request sent to Android. Complete the confirmation in the Package Installer; this command does not confirm installation.\n'
}

copy_apk_to_downloads() {
  ensure_profile || return 1
  local apk_kind="${1:-debug}" apk_relative="$APK_RELATIVE_PATH" label="Debug"
  if [[ "$apk_kind" == release ]]; then apk_relative="$RELEASE_APK_RELATIVE_PATH"; label="Release"; fi
  local apk="$BUILD_WORKTREE_DIR/$apk_relative"
  [[ -s "$apk" ]] || {
    printf '%s APK not found. Build it first. Expected: %s\n' "$label" "$apk" >&2
    return 1
  }
  local require_signature=false
  if [[ "$apk_kind" == release && ( "$RELEASE_APK_REQUIRE_SIGNATURE" == true || "$SIGNING_MODE" == local || "$SIGNING_MODE" == github ) ]]; then
    require_signature=true
  fi
  validate_apk_artifact "$apk" "$apk_kind" "$require_signature" || {
    printf 'APK was not copied because validation failed. Fix the reported issue and rebuild.\n' >&2
    return 1
  }
  local downloads="$HOME/storage/downloads"
  [[ -d "$downloads" && -w "$downloads" ]] || {
    printf 'APK was not copied. Shared Downloads access is not ready.\n\n'
    printf 'Open the Termux app itself (not Chrome) and run:\n  termux-setup-storage\n\n'
    printf 'Grant the requested storage permission, then return to DevConsole and retry. The build APK remains unchanged at:\n%s\n' "$apk"
    return 1
  }
  local version
  version="$(read_project_version_name)" || return 1
  [[ -n "$version" ]] || {
    printf 'Could not determine VERSION_NAME for this APK. Add VERSION_NAME to version.properties or a literal versionName to the app Gradle file.\n' >&2
    return 1
  }
  local filename stem destination temporary
  stem="${apk##*/}"
  stem="${stem%.apk}"
  filename="$stem-$version.apk"
  destination="$downloads/$filename"
  temporary="$downloads/.${filename}.tmp-${BASHPID}"
  if ! cp -- "$apk" "$temporary"; then
    rm -f -- "$temporary"
    printf 'Could not copy APK into Android Downloads. Check Termux shared-storage permission and available space.\n' >&2
    return 1
  fi
  chmod 644 "$temporary" || { rm -f -- "$temporary"; return 1; }
  if ! cmp -s -- "$apk" "$temporary"; then
    rm -f -- "$temporary"
    printf 'APK copy verification failed: destination bytes do not match the build output.\n' >&2
    return 1
  fi
  if ! mv -f -- "$temporary" "$destination"; then
    rm -f -- "$temporary"
    printf 'Could not finalize APK in Downloads: %s\n' "$destination" >&2
    return 1
  fi
  printf 'APK_COPY_FILENAME=%s\n' "$filename"
  printf 'APK_COPY_PATH=%s\n' "$destination"
  printf '%s APK copied to Android Downloads: %s\n' "$label" "$filename"
}
setup_ssh() {
  command -v ssh-keygen >/dev/null 2>&1 || { message "OpenSSH missing" "Install it with: pkg install openssh"; return 1; }
  mkdir -p "$HOME/.ssh"; chmod 700 "$HOME/.ssh"
  if [[ ! -f "$SSH_KEY" ]]; then
    say "Creating a dedicated GitHub SSH key. This will not overwrite an existing key."
    ssh-keygen -t ed25519 -C "Android Termux DevConsole" -f "$SSH_KEY" || return $?
  fi
  if [[ ! -s "$SSH_KEY.pub" ]]; then
    ssh-keygen -y -f "$SSH_KEY" > "$SSH_KEY.pub" || return $?
  fi
  chmod 600 "$SSH_KEY"; chmod 644 "$SSH_KEY.pub"
  local config="$HOME/.ssh/config"
  touch "$config"; chmod 600 "$config"
  if ! grep -q "^Host $SSH_HOST_ALIAS$" "$config"; then
    cat >> "$config" <<EOF

# BEGIN Android Termux DevConsole GitHub host
Host $SSH_HOST_ALIAS
    HostName github.com
    User git
    IdentityFile $SSH_KEY
    IdentitiesOnly yes
    ServerAliveInterval 30
# END Android Termux DevConsole GitHub host
EOF
  fi
  local pub; pub="$(cat "$SSH_KEY.pub")"
  if command -v termux-clipboard-set >/dev/null 2>&1; then printf '%s' "$pub" | termux-clipboard-set || true; fi
  message "SSH key ready" "Public key (safe to add to GitHub):\n\n$pub\n\nAdd it at https://github.com/settings/keys\n\nPrivate key stays at $SSH_KEY and is never displayed or uploaded.\n\nAfter adding it, choose Test GitHub SSH."
}

test_ssh() {
  local output status
  set +e
  output="$(ssh -T "git@$SSH_HOST_ALIAS" 2>&1)"; status=$?
  set -e
  printf '%s\n' "$output"
  if [[ "$output" == *"successfully authenticated"* ]]; then
    message "GitHub SSH connected" "GitHub accepted your SSH key. SSH test exit code: $status (GitHub commonly returns 1 because it does not provide shell access)."
    return 0
  fi
  message "GitHub SSH not verified" "GitHub did not confirm this key. Check that the public key was added to the correct GitHub account.\n\n$output"
  return 1
}

configure_remote_ssh() {
  ensure_profile || return 1
  local current converted slug
  current="$(git -C "$PROJECT_DIR" remote get-url "$REMOTE_NAME" 2>/dev/null)" || { message "Remote missing" "Could not read '$REMOTE_NAME' from $PROJECT_DIR."; return 1; }
  case "$current" in
    https://github.com/*|http://github.com/*) slug="${current#*github.com/}" ;;
    git@github.com:*) slug="${current#git@github.com:}" ;;
    ssh://git@github.com/*) slug="${current#ssh://git@github.com/}" ;;
    git@github.com-devconsole:*) message "Already configured" "The remote already uses the DevConsole SSH host alias."; return 0 ;;
    *) message "Unsupported GitHub remote" "Remote: $current\n\nThis helper only handles standard github.com HTTPS/SSH remotes. No changes were made."; return 1 ;;
  esac
  slug="${slug%.git}"
  [[ "$slug" == */* && "$slug" != *..* ]] || { message "Invalid remote" "Could not safely parse GitHub repository path: $slug"; return 1; }
  converted="git@$SSH_HOST_ALIAS:$slug.git"
  confirm "Change only the '$REMOTE_NAME' URL in this checkout?\n\nBefore: $current\nAfter:  $converted\n\nNo commits, files or branches will be changed." || return 0
  git -C "$PROJECT_DIR" remote set-url "$REMOTE_NAME" "$converted"
  message "Remote updated" "The '$REMOTE_NAME' URL now uses the dedicated DevConsole SSH key."
}

add_profile() {
  local name slug project branch worktree build_tasks release_tasks apk release_apk package desc file
  name="$(prompt_value "New project" "Project profile name" "My Android App")" || return 1
  slug="$(printf '%s' "$name" | tr '[:upper:]' '[:lower:]' | tr -cs 'a-z0-9-' '-')"
  slug="${slug#-}"; slug="${slug%-}"
  [[ -n "$slug" ]] || { message "Invalid name" "Please choose a name containing letters or numbers."; return 1; }
  file="$PROFILE_DIR/$slug.conf"
  [[ ! -e "$file" ]] || { message "Profile exists" "$file already exists."; return 1; }
  project="$(prompt_value "New project" "Existing Git checkout path" "$HOME/$slug")" || return 1
  branch="$(prompt_value "New project" "Remote branch to build" "main")" || return 1
  worktree="$(prompt_value "New project" "Separate build worktree path" "$HOME/$slug-devconsole")" || return 1
  build_tasks="$(prompt_value "New project" "Gradle Debug build task(s)" "assembleDebug")" || return 1
  release_tasks="$(prompt_value "New project" "Gradle Release task(s)" "assembleRelease")" || return 1
  local validate_tasks
  validate_tasks="$(prompt_value "New project" "Combined validation tasks (optional)" "testDebugUnitTest lintDebug assembleDebug")" || return 1
  apk="$(prompt_value "New project" "Debug APK path relative to project root" "app/build/outputs/apk/debug/app-debug.apk")" || return 1
  release_apk="$(prompt_value "New project" "Release APK path relative to project root" "app/build/outputs/apk/release/app-release.apk")" || return 1
  package="$(prompt_value "New project" "Android application ID (optional)" "")" || return 1
  local github_repo github_environment
  github_repo="$(prompt_value "New project" "GitHub repository owner/name (optional)" "")" || return 1
  github_environment="$(prompt_value "New project" "GitHub signing environment name" "production-release")" || return 1
  desc="Reusable Android Gradle project profile."
  {
    printf '# Description: %s\n' "$desc"
    printf 'PROFILE_NAME=%q\n' "$name"
    printf 'PROJECT_DIR=%q\n' "$project"
    printf 'TARGET_BRANCH=%q\n' "$branch"
    printf 'BUILD_WORKTREE_DIR=%q\n' "$worktree"
    printf 'GRADLE_BUILD_TASKS=%q\n' "$build_tasks"
    printf 'GRADLE_RELEASE_TASKS=%q\n' "$release_tasks"
    printf 'GRADLE_VALIDATE_TASKS=%q\n' "$validate_tasks"
    printf 'GRADLE_ARGS=%q\n' '--no-daemon'
    printf 'APK_RELATIVE_PATH=%q\n' "$apk"
    printf 'RELEASE_APK_RELATIVE_PATH=%q\n' "$release_apk"
    printf 'SIGNING_MODE=%q\n' 'unsigned'
    printf 'GITHUB_REPO=%q\n' "$github_repo"
    printf 'GITHUB_SIGNING_ENVIRONMENT=%q\n' "$github_environment"
    printf 'GITHUB_RELEASE_WORKFLOW=%q\n' 'release-signed.yml'
    printf 'GITHUB_RELEASE_REF=%q\n' 'main'
    printf 'ANDROID_PACKAGE=%q\n' "$package"
  } > "$file"
  chmod 600 "$file"
  load_profile "$file"
  message "Profile created" "Saved $file. The manager will use your existing checkout as a worktree anchor; it will not switch or reset that checkout."
}

show_logs() {
  local -a labels=() files=()
  mapfile -t files < <(find "$LOG_DIR" -maxdepth 1 -type f -name '*.log' -print | xargs -r ls -1t 2>/dev/null | head -n 20)
  ((${#files[@]} > 0)) || { message "No logs" "No DevConsole logs have been created yet."; return; }
  local f choice=""
  for f in "${files[@]}"; do labels+=("$(basename "$f")" "$(du -h "$f" | awk '{print $1}')"); done
  if command -v dialog >/dev/null 2>&1; then choice="$(dialog --stdout --title "Recent logs" --menu "Choose a log to display" 20 76 12 "${labels[@]}")" || return 0
  else printf 'Recent logs:\n'; printf '%s\n' "${files[@]}"; return; fi
  for f in "${files[@]}"; do if [[ "$(basename "$f")" == "$choice" ]]; then less "$f" 2>/dev/null || cat "$f"; pause; return; fi; done
}

select_action() {
  local choice=""
  local -a options=(
    status "Show source checkout, worktree and APK status"
    sync "Fetch configured branch and fast-forward isolated worktree"
    build "Build Debug APK (Gradle)"
    release "Build Release using selected signing mode"
    signmode "Set Release signing mode"
    localkey "Configure and validate local keystore"
    ghsecrets "Upload local keystore/secrets to GitHub environment"
    ghstatus "Check recent GitHub Release workflow runs"
    validate "Run configured tests, lint and package tasks in one Gradle invocation"
    install "Install Debug APK (never uninstall)"
    installrelease "Install Release APK (never uninstall)"
    sshsetup "Generate a dedicated GitHub SSH key / configure host alias"
    sshtest "Test GitHub SSH authentication"
    remotessh "Opt-in: change this checkout's origin to DevConsole SSH alias"
    profile "Switch project profile"
    add "Add reusable Android project profile"
    logs "View recent command/build logs"
    exit "Close DevConsole"
  )
  if command -v dialog >/dev/null 2>&1 && [[ -t 1 ]]; then
    choice="$(dialog --stdout --clear --title "$APP_NAME" --menu "$( [[ -n "$PROFILE_NAME" ]] && printf 'Active project: %s' "$PROFILE_NAME" || printf 'Select or add a project profile' )" 22 86 14 "${options[@]}")" || return 0
  else
    printf '\n=== %s ===\nActive profile: %s\n' "$APP_NAME" "${PROFILE_NAME:-none}"
    local i=0
    for ((i=0;i<${#options[@]};i+=2)); do printf '%2d) %-12s %s\n' "$((i/2+1))" "${options[$i]}" "${options[$i+1]}"; done
    printf 'Select: '; read -r choice || return 0
    [[ "$choice" =~ ^[0-9]+$ ]] && ((choice>=1 && choice<=${#options[@]}/2)) || return 0
    choice="${options[$(((choice-1)*2))]}"
  fi
  case "$choice" in
    status) show_status ;;
    sync) sync_worktree ;;
    build) ensure_profile && run_gradle_tasks "Build Debug APK" "$GRADLE_BUILD_TASKS" ;;
    release) build_release ;;
    signmode) set_release_signing_mode ;;
    profile)
      local slug=""
      IFS= read -r slug || return 1
      [[ "$slug" =~ ^[A-Za-z0-9_-]{1,64}$ ]] || { message "Invalid profile" "The selected profile name is invalid."; return 1; }
      local selected_profile="$PROFILE_DIR/$slug.conf"
      [[ -f "$selected_profile" ]] || { message "Profile not found" "$selected_profile does not exist."; return 1; }
      printf '%s\n' "$selected_profile" > "$ACTIVE_FILE"
      load_profile "$selected_profile" || return 1
      message "Project switched" "Active profile: $PROFILE_NAME\n\nProject directory: $PROJECT_DIR"
      ;;
    localkey) configure_local_keystore ;;
    ghsecrets) configure_github_signing_secrets ;;
    ghstatus) check_github_release_status ;;
    validate) ensure_profile && run_gradle_tasks "Combined validation" "$GRADLE_VALIDATE_TASKS" ;;
    install) install_apk debug ;;
    installrelease) install_apk release ;;
    sshsetup) setup_ssh ;;
    doctor-toolchain) python3 "$WEB_SHARE_DIR/tools/termux_backup.py" doctor --toolchain ;;
    sshtest) test_ssh ;;
    remotessh) configure_remote_ssh ;;
    profile) choose_profile ;;
    add) add_profile ;;
    logs) show_logs ;;
    exit) return 2 ;;
    *) return 0 ;;
  esac
}

case "${1:-}" in
  backup|restore|doctor)
    [[ -f "$WEB_SHARE_DIR/tools/termux_backup.py" ]] || {
      printf 'Backup/restore tools are not installed. Update DevConsole and run bash install.sh.\n' >&2
      exit 1
    }
    exec python3 "$WEB_SHARE_DIR/tools/termux_backup.py" "$@"
    ;;
  --help|-h)
    cat <<HELP
$APP_NAME

Usage: android-devconsole [--web|--terminal|--web-stop|--help|--self-check]
       android-devconsole backup local|github
       android-devconsole restore local [snapshot-path]
       android-devconsole restore github [--repo owner/name] [--tag tag]
       android-devconsole doctor --toolchain [--project PATH] [--build-test] [--repair-native-tools]

Starts the mobile browser dashboard by default. Use --terminal for the legacy dialog menu.
Profiles: $PROFILE_DIR/*.conf
Logs:     $LOG_DIR

Safety: no reset --hard, clean, force-push, automatic branch switch,
unapproved merge or uninstall operation is performed. Release signing only uses the mode explicitly selected for the active profile.
HELP
    exit 0
    ;;
  --self-check)
    command -v git >/dev/null || { echo 'FAIL: git not found'; exit 1; }
    command -v bash >/dev/null || { echo 'FAIL: bash not found'; exit 1; }
    echo 'PASS: Bash and Git are available.'
    echo "Profiles: $PROFILE_DIR"
    echo "Logs: $LOG_DIR"
    exit 0
    ;;
esac

