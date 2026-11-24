dashboard_api_compatible() {
  local url="$1"
  # Check the complete dashboard API and UI assets before reusing a running server.
  python3 - "$url" <<'PY' >/dev/null 2>&1
import json
import sys
import urllib.request

base = sys.argv[1]
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
try:
    with opener.open(base + "/api/health", timeout=2) as response:
        health = json.loads(response.read().decode("utf-8"))
    required = {"project_profile_removal", "configurable_project_concurrency", "encrypted_termux_backup_restore", "project_aware_jdk", "shared_storage_backup_locations", "portable_studio_preferences", "measurable_backup_restore_progress", "remembered_local_signing_credentials", "server_supervision_diagnostics"}
    if not required.issubset(set(health.get("capabilities", []))):
        raise SystemExit(1)
    for path, expected_type in (
        ("/", "text/html"),
        ("/studio.css", "text/css"),
        ("/studio.js", "application/javascript"),
    ):
        with opener.open(base + path, timeout=3) as response:
            if response.status != 200 or response.headers.get_content_type() != expected_type:
                raise SystemExit(1)
            if not response.read().strip():
                raise SystemExit(1)
except Exception:
    raise SystemExit(1)
PY
}

dashboard_api_healthy() {
  local url="$1"
  python3 - "$url" <<'PY' >/dev/null 2>&1
import json
import sys
import urllib.request

opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
try:
    with opener.open(sys.argv[1] + "/api/health", timeout=2) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if not isinstance(payload, dict) or payload.get("ok") is not True:
        raise SystemExit(1)
except Exception:
    raise SystemExit(1)
PY
}

open_web_dashboard_url() {
  local url="http://127.0.0.1:8765"
  printf 'Opening DevConsole dashboard: %s\n' "$url"
  if command -v termux-open-url >/dev/null 2>&1; then
    termux-open-url "$url" >/dev/null 2>&1 || true
  elif command -v am >/dev/null 2>&1; then
    am start -a android.intent.action.VIEW -d "$url" >/dev/null 2>&1 || true
  else
    printf 'Open this address in your Android browser: %s\n' "$url"
  fi
}

start_web_dashboard() {
  local prefix="${PREFIX:-/data/data/com.termux/files/usr}"
  local web_dir="$prefix/share/android-devconsole/web"
  local server="$web_dir/server.py"
  local supervisor="$web_dir/dashboard_supervisor.py"
  local pid_file="$STATE_ROOT/dashboard.pid"
  local supervisor_pid_file="$STATE_ROOT/dashboard-supervisor.pid"
  local supervisor_log="$LOG_DIR/dashboard-supervisor.log"
  local url="http://127.0.0.1:8765"
  local pid="" supervisor_pid="" cmd="" attempt
  command -v python3 >/dev/null 2>&1 || { printf 'Python 3 is required. Install it with: pkg install python\n'; return 1; }
  [[ -f "$server" ]] || { printf 'Dashboard files not found at %s. Run the updated install.sh first.\n' "$web_dir"; return 1; }
  [[ -s "$supervisor" ]] || {
    printf 'Dashboard supervisor is missing: %s\nRun the updated install.sh, then restart DevConsole.\n' "$supervisor" >&2
    return 1
  }
  for asset in index.html studio.css studio.js; do
    if [[ ! -s "$web_dir/$asset" ]]; then
      printf 'Required dashboard asset is missing or empty: %s/%s\n' "$web_dir" "$asset" >&2
      printf 'From your DevConsole source checkout, run bash install.sh, then restart with android-devconsole --web-stop and android-devconsole --web.\n' >&2
      return 1
    fi
  done

  if [[ -f "$supervisor_pid_file" ]]; then
    supervisor_pid="$(cat "$supervisor_pid_file" 2>/dev/null || true)"
    if [[ "$supervisor_pid" =~ ^[0-9]+$ ]] && kill -0 "$supervisor_pid" 2>/dev/null; then
      cmd="$(ps -p "$supervisor_pid" -o args= 2>/dev/null || true)"
      if [[ "$cmd" == *"dashboard_supervisor.py"* ]]; then
        if dashboard_api_compatible "$url"; then
          pid="$(cat "$pid_file" 2>/dev/null || true)"
          [[ -n "$pid" ]] || pid="unknown"
          printf 'DevConsole dashboard is already monitored (supervisor PID %s, server PID %s).\n' "$supervisor_pid" "$pid"
          open_web_dashboard_url
          return 0
        fi
        printf 'The dashboard supervisor is alive, but the HTTP health check is failing.\n'
        printf 'It is collecting process and thread diagnostics. Do not start a second server.\n'
        printf 'Lifecycle log: %s/dashboard-lifecycle.log\nSupervisor log: %s\n' "$LOG_DIR" "$supervisor_log"
        return 1
      fi
    fi
  fi

  if [[ -f "$pid_file" ]]; then
    pid="$(cat "$pid_file" 2>/dev/null || true)"
    if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
      cmd="$(ps -p "$pid" -o args= 2>/dev/null || true)"
      if [[ "$cmd" == *"$server"* ]]; then
        if dashboard_api_compatible "$url"; then
          printf 'DevConsole is online, but this server was started without the lifecycle supervisor.\n'
          printf 'After active builds finish, run android-devconsole --web-stop and then android-devconsole --web to enable monitoring.\n'
          open_web_dashboard_url
          return 0
        elif dashboard_api_healthy "$url"; then
          printf 'DevConsole is online, but this is an older or incomplete dashboard runtime.\n'
          printf 'After active builds finish, run android-devconsole --web-stop and then android-devconsole --web to load the supervised runtime.\n'
          open_web_dashboard_url
          return 0
        fi
        printf 'The DevConsole server process is alive but its HTTP health check is failing.\n'
        printf 'For safety, it was not stopped automatically because a build may be active.\n'
        printf 'Inspect %s/dashboard-runtime.log and %s/dashboard-lifecycle.log before restarting.\n' "$LOG_DIR" "$LOG_DIR"
        return 1
      fi
    fi
  fi

  nohup python3 -u "$supervisor" \
    --server "$server" \
    --cli "$BIN_DIR/android-devconsole" \
    --config-root "$CONFIG_ROOT" \
    --state-root "$STATE_ROOT" \
    --server-pid-file "$pid_file" \
    --supervisor-pid-file "$supervisor_pid_file" \
    --host 127.0.0.1 --port 8765 >> "$supervisor_log" 2>&1 &
  supervisor_pid=$!
  chmod 600 "$supervisor_log" 2>/dev/null || true

  for attempt in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40; do
    if dashboard_api_compatible "$url"; then break; fi
    kill -0 "$supervisor_pid" 2>/dev/null || break
    sleep 0.25
  done
  if ! dashboard_api_compatible "$url"; then
    if kill -0 "$supervisor_pid" 2>/dev/null; then
      printf 'The dashboard supervisor is running, but the server did not become healthy.\n'
    else
      printf 'The dashboard supervisor exited before the server became healthy.\n'
    fi
    printf 'Inspect these files:\n  %s\n  %s/dashboard-lifecycle.log\n  %s/dashboard-server.log\n' "$supervisor_log" "$LOG_DIR" "$LOG_DIR"
    return 1
  fi
  pid="$(cat "$pid_file" 2>/dev/null || true)"
  [[ -n "$pid" ]] || pid="unknown"
  printf 'Dashboard monitoring active (supervisor PID %s, server PID %s).\n' "$supervisor_pid" "$pid"
  open_web_dashboard_url
}

wait_dashboard_process_exit() {
  local pid="$1" attempt status
  for attempt in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40 41 42 43 44 45 46 47 48 49 50 51 52 53 54 55 56 57 58 59 60 61 62 63 64 65 66 67 68 69 70; do
    kill -0 "$pid" 2>/dev/null || return 0
    status="$(ps -p "$pid" -o stat= 2>/dev/null | tr -d '[:space:]' || true)"
    [[ "$status" == Z* || -z "$status" ]] && return 0
    sleep 0.2
  done
  kill -0 "$pid" 2>/dev/null || return 0
  status="$(ps -p "$pid" -o stat= 2>/dev/null | tr -d '[:space:]' || true)"
  [[ "$status" == Z* || -z "$status" ]]
}

stop_web_dashboard() {
  local supervisor_pid_file="$STATE_ROOT/dashboard-supervisor.pid"
  local pid_file="$STATE_ROOT/dashboard.pid"
  local pid cmd
  if [[ -f "$supervisor_pid_file" ]]; then
    pid="$(cat "$supervisor_pid_file" 2>/dev/null || true)"
    if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
      cmd="$(ps -p "$pid" -o args= 2>/dev/null || true)"
      if [[ "$cmd" == *"dashboard_supervisor.py"* ]]; then
        kill -TERM "$pid" 2>/dev/null || true
        if ! wait_dashboard_process_exit "$pid"; then
          printf 'Dashboard supervisor did not stop cleanly. Check %s/dashboard-lifecycle.log\n' "$LOG_DIR" >&2
          return 1
        fi
        rm -f "$supervisor_pid_file" "$pid_file"
        printf 'Stopped monitored DevConsole dashboard (supervisor PID %s).\n' "$pid"
        return 0
      fi
    fi
  fi

  # Compatibility with older installs and orphaned workers whose supervisor
  # was killed together with the Termux process tree.
  [[ -f "$pid_file" ]] || {
    rm -f "$supervisor_pid_file"
    printf 'Dashboard is not running.\n'
    return 0
  }
  pid="$(cat "$pid_file" 2>/dev/null || true)"
  if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
    cmd="$(ps -p "$pid" -o args= 2>/dev/null || true)"
    if [[ "$cmd" == *"android-devconsole/web/server.py"* || "$cmd" == *"share/android-devconsole/web/server.py"* || "$cmd" == *"/server.py"* ]]; then
      kill -TERM "$pid" 2>/dev/null || true
      if ! wait_dashboard_process_exit "$pid"; then
        printf 'Dashboard worker did not stop cleanly. Check %s/dashboard-runtime.log\n' "$LOG_DIR" >&2
        return 1
      fi
      printf 'Stopped local dashboard worker (PID %s). No active supervisor was available.\n' "$pid"
    else
      printf 'PID file did not match a DevConsole dashboard process; left it untouched.\n'
      return 1
    fi
  else
    printf 'Dashboard process is not running.\n'
  fi
  rm -f "$pid_file" "$supervisor_pid_file"
}

run_web_action() {
  local action="${1:-}"
  export ANDROID_DEVCONSOLE_NONINTERACTIVE=1
  case "$action" in
    status) show_status ;;
    sync) sync_worktree ;;
    build) ensure_profile && run_gradle_tasks "Build Debug APK" "$GRADLE_BUILD_TASKS" ;;
    validate) ensure_profile && run_gradle_tasks "Combined validation" "$GRADLE_VALIDATE_TASKS" ;;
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
    createkey) ensure_profile && bash "$WEB_SHARE_DIR/tools/keystore-manager.sh" create "$SIGNING_DIR" "$PROFILE_FILE" ;;
    exportkey) ensure_profile && bash "$WEB_SHARE_DIR/tools/keystore-manager.sh" export "$SIGNING_DIR" "$PROFILE_FILE" "$LOCAL_KEYSTORE_PATH" "$LOCAL_KEY_ALIAS" ;;
    selftest)
      local source_root installed_sha source_sha
      source_root="$(sed -n 's/^SOURCE_ROOT=//p' "$CONFIG_ROOT/install-state" 2>/dev/null | head -n 1)"
      installed_sha="$(sed -n 's/^INSTALLED_SHA=//p' "$CONFIG_ROOT/install-state" 2>/dev/null | head -n 1)"
      [[ -n "$source_root" && -f "$source_root/tools/devconsole-local-checks.sh" ]] || {
        message "Verification suite unavailable" "The installed source checkout could not be located. Clone/update the DevConsole source repository, then run bash install.sh."
        return 1
      }
      if [[ "$installed_sha" =~ ^[0-9a-f]{40}$ ]]; then
        source_sha="$(git -C "$source_root" rev-parse HEAD 2>/dev/null || true)"
        if [[ "$source_sha" != "$installed_sha" ]]; then
          message "Source checkout is out of date" "The installed dashboard and local test source are from different commits. Update the source checkout to the installed commit, then run bash install.sh before running the full verification suite.\n\nInstalled: $installed_sha\nSource: ${source_sha:-unavailable}"
          return 1
        fi
      fi
      run_command "Complete DevConsole verification suite" bash "$source_root/tools/devconsole-local-checks.sh"
      ;;
    ghsecrets) configure_github_signing_secrets ;;
    ghstatus) check_github_release_status ;;
    install) install_apk debug ;;
    installrelease) install_apk release ;;
    fileshare) enable_termux_file_sharing ;;
    copydebug) copy_apk_to_downloads debug ;;
    copyrelease) copy_apk_to_downloads release ;;
    backup-local)
      local passphrase destination studio_preferences status
      local -a backup_args
      IFS= read -r passphrase || return 1
      IFS= read -r destination || destination=""
      IFS= read -r studio_preferences || return 1
      backup_args=(backup local --passphrase-stdin --studio-preferences-stdin)
      [[ -n "$destination" ]] && backup_args+=(--path "$destination")
      set +e
      printf '%s\n%s\n' "$passphrase" "$studio_preferences" | python3 "$WEB_SHARE_DIR/tools/termux_backup.py" "${backup_args[@]}"
      status=${PIPESTATUS[1]}
      set -e
      unset passphrase destination studio_preferences backup_args
      return "$status"
      ;;
    backup-github)
      local repo passphrase destination studio_preferences status
      local -a backup_args
      IFS= read -r repo || return 1
      IFS= read -r passphrase || return 1
      IFS= read -r destination || destination=""
      IFS= read -r studio_preferences || return 1
      backup_args=(backup github --repo "$repo" --passphrase-stdin --studio-preferences-stdin)
      [[ -n "$destination" ]] && backup_args+=(--path "$destination")
      set +e
      printf '%s\n%s\n' "$passphrase" "$studio_preferences" | python3 "$WEB_SHARE_DIR/tools/termux_backup.py" "${backup_args[@]}"
      status=${PIPESTATUS[1]}
      set -e
      unset passphrase destination studio_preferences backup_args
      return "$status"
      ;;
    restore-local)
      local path passphrase status
      IFS= read -r path || return 1
      IFS= read -r passphrase || return 1
      set +e
      if [[ -n "$path" ]]; then
        printf '%s\n' "$passphrase" | python3 "$WEB_SHARE_DIR/tools/termux_backup.py" restore local "$path" --passphrase-stdin
      else
        printf '%s\n' "$passphrase" | python3 "$WEB_SHARE_DIR/tools/termux_backup.py" restore local --passphrase-stdin
      fi
      status=${PIPESTATUS[1]}
      set -e
      unset passphrase
      return "$status"
      ;;
    restore-github)
      local repo tag passphrase status
      IFS= read -r repo || return 1
      IFS= read -r tag || return 1
      IFS= read -r passphrase || return 1
      set +e
      printf '%s\n' "$passphrase" | python3 "$WEB_SHARE_DIR/tools/termux_backup.py" restore github --repo "$repo" --tag "$tag" --passphrase-stdin
      status=${PIPESTATUS[1]}
      set -e
      unset passphrase
      return "$status"
      ;;
    sshtest) test_ssh ;;
    remotessh) configure_remote_ssh ;;
    *) printf 'Unsupported dashboard action: %s\n' "$action" >&2; return 2 ;;
  esac
}

# Tests may source this file to exercise profile/build helpers without launching
# the dashboard or interactive terminal menu.
if [[ "${ANDROID_DEVCONSOLE_SOURCE_ONLY:-0}" == "1" ]]; then
  return 0 2>/dev/null || exit 0
fi

if [[ -n "${ANDROID_DEVCONSOLE_PROFILE_SLUG:-}" ]]; then
  if [[ "$ANDROID_DEVCONSOLE_PROFILE_SLUG" =~ ^[A-Za-z0-9_-]{1,64}$ ]] &&
     [[ -f "$PROFILE_DIR/$ANDROID_DEVCONSOLE_PROFILE_SLUG.conf" ]]; then
    load_profile "$PROFILE_DIR/$ANDROID_DEVCONSOLE_PROFILE_SLUG.conf" || exit 2
  else
    printf 'Invalid or missing DevConsole project profile: %s\n' "$ANDROID_DEVCONSOLE_PROFILE_SLUG" >&2
    exit 2
  fi
elif [[ -f "$ACTIVE_FILE" ]]; then
  saved="$(cat "$ACTIVE_FILE")"
  if [[ "$saved" == "$PROFILE_DIR/"* && -f "$saved" ]]; then load_profile "$saved" || true; fi
fi
if [[ "${1:-}" == "--web-action" ]]; then
  run_web_action "${2:-}"
  exit $?
elif [[ "${1:-}" == "--web" || $# -eq 0 ]]; then
  start_web_dashboard
  exit $?
elif [[ "${1:-}" == "--web-stop" ]]; then
  stop_web_dashboard
  exit $?
elif [[ "${1:-}" != "--terminal" ]]; then
  printf 'Unknown option: %s\nUse --web, --terminal, --web-stop or --help.\n' "${1:-}"
  exit 2
fi
while true; do
  set +e
  select_action
  result=$?
  set -e
  [[ $result -eq 2 ]] && break
  if [[ $result -ne 0 ]]; then printf '\nAction failed (exit %s). See message/log above.\n' "$result"; fi
  if ! command -v dialog >/dev/null 2>&1; then pause; fi
done
