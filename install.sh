#!/data/data/com.termux/files/usr/bin/bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
BIN_DIR="${PREFIX:-$HOME/.local}/bin"
CONFIG_ROOT="${XDG_CONFIG_HOME:-$HOME/.config}/android-devconsole"
PROFILE_DIR="$CONFIG_ROOT/profiles"
SHORTCUT_DIR="$HOME/.shortcuts"
SHARE_DIR="${PREFIX:-/data/data/com.termux/files/usr}/share/android-devconsole/web"
umask 077

# Do not let an older checkout replace a locally installed DevConsole Studio UI.
# The newer Studio source may not yet be present on the selected GitHub branch.
if [[ -f "$SHARE_DIR/index.html" ]] &&
   grep -Fq 'DevConsole Studio' "$SHARE_DIR/index.html" &&
   ! grep -Fq 'DevConsole Studio' "$ROOT/web/index.html"; then
  printf '%s\n' \
    'Refusing to downgrade the installed DevConsole Studio dashboard.' \
    'This source checkout does not contain the Studio UI. No installed files were changed.' \
    'Update this source checkout to a commit containing DevConsole Studio, then retry.' >&2
  exit 1
fi

mkdir -p "$BIN_DIR" "$CONFIG_ROOT" "$PROFILE_DIR" "$SHORTCUT_DIR" "$SHARE_DIR"
chmod 700 "$CONFIG_ROOT" "$PROFILE_DIR" "$SHORTCUT_DIR"

if command -v pkg >/dev/null 2>&1; then
  missing=()
  require_tool() {
    local package="$1" executable="$2" item
    command -v "$executable" >/dev/null 2>&1 && return 0
    for item in "${missing[@]}"; do [[ "$item" == "$package" ]] && return 0; done
    missing+=("$package")
  }
  # Probe the commands packages provide, not package names as executable names.
  require_tool git git
  require_tool coreutils dirname
  require_tool findutils find
  require_tool python python3
  if (("${#missing[@]}")); then
    printf 'Install required Termux packages: %s? [Y/n] ' "${missing[*]}"
    read -r answer || true
    if [[ ! "${answer:-}" =~ ^[Nn]$ ]]; then
      pkg install -y "${missing[@]}" || { printf 'Package installation failed. Fix the missing packages and rerun install.sh.\n' >&2; exit 1; }
    fi
  fi
  for executable in git dirname find python3; do
    command -v "$executable" >/dev/null 2>&1 || {
      printf 'Required command %s is still missing. Install its Termux package and rerun install.sh.\n' "$executable" >&2
      exit 1
    }
  done
  optional_missing=()
  command -v ssh-keygen >/dev/null 2>&1 || optional_missing+=("openssh · SSH authentication")
  command -v gpg >/dev/null 2>&1 || optional_missing+=("gnupg · encrypted backup and restore")
  command -v termux-open >/dev/null 2>&1 || optional_missing+=("termux-tools · direct APK hand-off")
  if (("${#optional_missing[@]}")); then
    printf 'Optional integrations not installed (dashboard, builds and APK export still work): %s\n' "${optional_missing[*]}"
  fi
fi

# Stage every runtime file, generated helper, shortcut and install-state file
# beside its destination. Renames are atomic per file; backups allow the script
# to restore the old set when a later replacement fails.
INSTALL_TARGETS=()
INSTALL_STAGES=()
INSTALL_BACKUPS=()
INSTALL_HAD_TARGET=()
INSTALL_APPLIED=()
INSTALL_TRANSACTION_ACTIVE=1

cleanup_install_transaction() {
  local status="${1:-0}" i
  if [[ "$status" -ne 0 && "$INSTALL_TRANSACTION_ACTIVE" == 1 ]]; then
    printf 'Install failed; restoring the previous DevConsole runtime.\n' >&2
    for ((i=${#INSTALL_TARGETS[@]}-1; i>=0; i--)); do
      [[ "${INSTALL_APPLIED[$i]:-0}" == 1 ]] || continue
      if [[ "${INSTALL_HAD_TARGET[$i]:-0}" == 1 ]]; then
        if mv -f -- "${INSTALL_BACKUPS[$i]}" "${INSTALL_TARGETS[$i]}"; then
          INSTALL_BACKUPS[$i]=""
        else
          printf 'ERROR: Could not restore %s from its installer backup.\n' "${INSTALL_TARGETS[$i]}" >&2
        fi
      else
        rm -f -- "${INSTALL_TARGETS[$i]}" || printf 'ERROR: Could not remove partially installed %s.\n' "${INSTALL_TARGETS[$i]}" >&2
      fi
    done
  fi
  for ((i=0; i<${#INSTALL_TARGETS[@]}; i++)); do
    [[ -z "${INSTALL_STAGES[$i]:-}" ]] || rm -f -- "${INSTALL_STAGES[$i]}"
    [[ -z "${INSTALL_BACKUPS[$i]:-}" ]] || rm -f -- "${INSTALL_BACKUPS[$i]}"
  done
  return "$status"
}
trap 'exit 130' INT TERM HUP
trap 'cleanup_install_transaction "$?"' EXIT

stage_install_copy() {
  local source="$1" target="$2" mode="$3" stage backup="" had_target=0
  [[ -f "$source" ]] || { printf 'Installer source is missing: %s\n' "$source" >&2; return 1; }
  mkdir -p -- "$(dirname "$target")"
  if [[ -L "$target" || ( -e "$target" && ! -f "$target" ) ]]; then
    printf 'Refusing to replace a non-regular install target: %s\n' "$target" >&2
    return 1
  fi
  stage="$(mktemp "${target}.stage.XXXXXX")"
  if ! cp -- "$source" "$stage"; then rm -f -- "$stage"; return 1; fi
  if ! chmod "$mode" "$stage"; then rm -f -- "$stage"; return 1; fi
  if [[ -e "$target" ]]; then
    backup="$(mktemp "${target}.backup.XXXXXX")"
    if ! cp -p -- "$target" "$backup"; then rm -f -- "$stage" "$backup"; return 1; fi
    had_target=1
  fi
  INSTALL_TARGETS+=("$target"); INSTALL_STAGES+=("$stage"); INSTALL_BACKUPS+=("$backup")
  INSTALL_HAD_TARGET+=("$had_target"); INSTALL_APPLIED+=(0)
}

stage_install_text() {
  local target="$1" mode="$2" content="$3" stage backup="" had_target=0
  mkdir -p -- "$(dirname "$target")"
  if [[ -L "$target" || ( -e "$target" && ! -f "$target" ) ]]; then
    printf 'Refusing to replace a non-regular install target: %s\n' "$target" >&2
    return 1
  fi
  stage="$(mktemp "${target}.stage.XXXXXX")"
  if ! printf '%s' "$content" > "$stage"; then rm -f -- "$stage"; return 1; fi
  if ! chmod "$mode" "$stage"; then rm -f -- "$stage"; return 1; fi
  if [[ -e "$target" ]]; then
    backup="$(mktemp "${target}.backup.XXXXXX")"
    if ! cp -p -- "$target" "$backup"; then rm -f -- "$stage" "$backup"; return 1; fi
    had_target=1
  fi
  INSTALL_TARGETS+=("$target"); INSTALL_STAGES+=("$stage"); INSTALL_BACKUPS+=("$backup")
  INSTALL_HAD_TARGET+=("$had_target"); INSTALL_APPLIED+=(0)
}

# Record the source branch and commit this install came from. No project profile,
# signing metadata or credentials are included in this updater state file.
UPDATE_BRANCH="main"
INSTALLED_SHA=""
if git -C "$ROOT" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  candidate_branch="$(git -C "$ROOT" symbolic-ref --quiet --short HEAD 2>/dev/null || true)"
  candidate_sha="$(git -C "$ROOT" rev-parse HEAD 2>/dev/null || true)"
  if [[ "$candidate_branch" =~ ^[A-Za-z0-9._/-]{1,120}$ && "$candidate_branch" != *..* ]]; then UPDATE_BRANCH="$candidate_branch"; fi
  if [[ "$candidate_sha" =~ ^[0-9a-f]{40}$ ]]; then INSTALLED_SHA="$candidate_sha"; fi
fi
compat_wrapper="$(printf '#!/usr/bin/env bash\nexec %q "$@"\n' "$SHARE_DIR/tools/setup-aapt2-compat.sh")"
shortcut_content="$(printf '#!/data/data/com.termux/files/usr/bin/bash\nexec %q --web\n' "$BIN_DIR/android-devconsole")"
if [[ "$ROOT" == *

stage_install_copy "$ROOT/bin/android-devconsole" "$BIN_DIR/android-devconsole" 755
stage_install_copy "$ROOT/web/server.py" "$SHARE_DIR/server.py" 644
stage_install_copy "$ROOT/web/index.html" "$SHARE_DIR/index.html" 644
stage_install_copy "$ROOT/web/studio.css" "$SHARE_DIR/studio.css" 644
stage_install_copy "$ROOT/web/studio.js" "$SHARE_DIR/studio.js" 644
stage_install_copy "$ROOT/web/offline.html" "$SHARE_DIR/offline.html" 644
stage_install_copy "$ROOT/web/sw.js" "$SHARE_DIR/sw.js" 644
stage_install_copy "$ROOT/web/manifest.webmanifest" "$SHARE_DIR/manifest.webmanifest" 644
stage_install_copy "$ROOT/web/app-icon.svg" "$SHARE_DIR/app-icon.svg" 644
stage_install_copy "$ROOT/web/update_support.py" "$SHARE_DIR/update_support.py" 644
stage_install_copy "$ROOT/web/project_import.py" "$SHARE_DIR/project_import.py" 644
stage_install_copy "$ROOT/tools/aapt2-compat" "$SHARE_DIR/tools/aapt2-compat" 755
stage_install_copy "$ROOT/tools/setup-aapt2-compat.sh" "$SHARE_DIR/tools/setup-aapt2-compat.sh" 755
stage_install_copy "$ROOT/tools/gradle_distribution.py" "$SHARE_DIR/tools/gradle_distribution.py" 644
stage_install_copy "$ROOT/tools/jdk_manager.py" "$SHARE_DIR/tools/jdk_manager.py" 644
stage_install_copy "$ROOT/tools/termux_backup.py" "$SHARE_DIR/tools/termux_backup.py" 644
stage_install_text "$BIN_DIR/android-devconsole-aapt2-compat" 755 "$compat_wrapper"
stage_install_text "$SHORTCUT_DIR/Android Dev Console" 700 "$shortcut_content"
stage_install_text "$CONFIG_ROOT/install-state" 600 "$state_content"

for ((i=0; i<${#INSTALL_TARGETS[@]}; i++)); do
  INSTALL_APPLIED[$i]=1
  mv -f -- "${INSTALL_STAGES[$i]}" "${INSTALL_TARGETS[$i]}"
  INSTALL_STAGES[$i]=""
done
INSTALL_TRANSACTION_ACTIVE=0

if [[ ! -f "$PROFILE_DIR/localvault.conf" ]]; then
  install -m 600 "$ROOT/profiles/localvault.example.conf" "$PROFILE_DIR/localvault.conf"
  echo "Installed example LocalVault profile at $PROFILE_DIR/localvault.conf"
else
  # Remove only the exact old heuristic default, and only when its matching generated comment remains.
  python3 - "$PROFILE_DIR/localvault.conf" <<'PY'
from pathlib import Path
import sys

path = Path(sys.argv[1])
lines = path.read_text(encoding="utf-8").splitlines()
legacy_comment = "# Reject partial/wrong Release outputs; the published LocalVault APK is roughly 50–60 MB."
legacy_setting = "RELEASE_APK_MIN_BYTES=20000000"
if legacy_comment in lines and legacy_setting in lines:
    lines = [line for line in lines if line not in (legacy_comment, legacy_setting)]
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
    temporary.chmod(0o600)
    temporary.replace(path)
    print("Removed the old inferred APK size floor; all other LocalVault profile settings were preserved.")
PY
  echo "Kept existing LocalVault profile settings."
fi

cat <<DONE

Android Termux DevConsole installed.
Command:  $BIN_DIR/android-devconsole
Dashboard: $BIN_DIR/android-devconsole --web
Terminal menu (legacy): $BIN_DIR/android-devconsole --terminal
Stop dashboard: $BIN_DIR/android-devconsole --web-stop
Widget:   $SHORTCUT_DIR/Android Dev Console
Profiles: $PROFILE_DIR

The main command and Widget now open the mobile dashboard in your browser.
The dashboard binds to 127.0.0.1 only and is not exposed to Wi-Fi/internet.
Install Termux:Widget from the same distribution source as Termux to add
its Android Dev Console shortcut to your home screen.
Review the LocalVault profile before first use. GitHub SSH setup is optional
and the tool only shares the public key (.pub), never the private key.

The installer does not switch branches, delete files, modify signing keys,
or uninstall apps.
If this is an upgrade and the dashboard was already running, finish active jobs,
then run android-devconsole --web-stop followed by android-devconsole --web
so the new Python API is loaded by a fresh server process.
DONE
\n'* ]] || { printf 'DevConsole source path contains a newline; cannot record the repair location safely.\n' >&2; exit 1; }
state_content="$(printf 'UPDATE_BRANCH=%s\nINSTALLED_SHA=%s\nSOURCE_ROOT=%s\n' "$UPDATE_BRANCH" "$INSTALLED_SHA" "$ROOT")"

stage_install_copy "$ROOT/bin/android-devconsole" "$BIN_DIR/android-devconsole" 755
stage_install_copy "$ROOT/web/server.py" "$SHARE_DIR/server.py" 644
stage_install_copy "$ROOT/web/index.html" "$SHARE_DIR/index.html" 644
stage_install_copy "$ROOT/web/offline.html" "$SHARE_DIR/offline.html" 644
stage_install_copy "$ROOT/web/sw.js" "$SHARE_DIR/sw.js" 644
stage_install_copy "$ROOT/web/manifest.webmanifest" "$SHARE_DIR/manifest.webmanifest" 644
stage_install_copy "$ROOT/web/app-icon.svg" "$SHARE_DIR/app-icon.svg" 644
stage_install_copy "$ROOT/web/update_support.py" "$SHARE_DIR/update_support.py" 644
stage_install_copy "$ROOT/web/project_import.py" "$SHARE_DIR/project_import.py" 644
stage_install_copy "$ROOT/tools/aapt2-compat" "$SHARE_DIR/tools/aapt2-compat" 755
stage_install_copy "$ROOT/tools/setup-aapt2-compat.sh" "$SHARE_DIR/tools/setup-aapt2-compat.sh" 755
stage_install_copy "$ROOT/tools/gradle_distribution.py" "$SHARE_DIR/tools/gradle_distribution.py" 644
stage_install_copy "$ROOT/tools/jdk_manager.py" "$SHARE_DIR/tools/jdk_manager.py" 644
stage_install_copy "$ROOT/tools/termux_backup.py" "$SHARE_DIR/tools/termux_backup.py" 644
stage_install_text "$BIN_DIR/android-devconsole-aapt2-compat" 755 "$compat_wrapper"
stage_install_text "$SHORTCUT_DIR/Android Dev Console" 700 "$shortcut_content"
stage_install_text "$CONFIG_ROOT/install-state" 600 "$state_content"

for ((i=0; i<${#INSTALL_TARGETS[@]}; i++)); do
  INSTALL_APPLIED[$i]=1
  mv -f -- "${INSTALL_STAGES[$i]}" "${INSTALL_TARGETS[$i]}"
  INSTALL_STAGES[$i]=""
done
INSTALL_TRANSACTION_ACTIVE=0

if [[ ! -f "$PROFILE_DIR/localvault.conf" ]]; then
  install -m 600 "$ROOT/profiles/localvault.example.conf" "$PROFILE_DIR/localvault.conf"
  echo "Installed example LocalVault profile at $PROFILE_DIR/localvault.conf"
else
  # Remove only the exact old heuristic default, and only when its matching generated comment remains.
  python3 - "$PROFILE_DIR/localvault.conf" <<'PY'
from pathlib import Path
import sys

path = Path(sys.argv[1])
lines = path.read_text(encoding="utf-8").splitlines()
legacy_comment = "# Reject partial/wrong Release outputs; the published LocalVault APK is roughly 50–60 MB."
legacy_setting = "RELEASE_APK_MIN_BYTES=20000000"
if legacy_comment in lines and legacy_setting in lines:
    lines = [line for line in lines if line not in (legacy_comment, legacy_setting)]
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
    temporary.chmod(0o600)
    temporary.replace(path)
    print("Removed the old inferred APK size floor; all other LocalVault profile settings were preserved.")
PY
  echo "Kept existing LocalVault profile settings."
fi

cat <<DONE

Android Termux DevConsole installed.
Command:  $BIN_DIR/android-devconsole
Dashboard: $BIN_DIR/android-devconsole --web
Terminal menu (legacy): $BIN_DIR/android-devconsole --terminal
Stop dashboard: $BIN_DIR/android-devconsole --web-stop
Widget:   $SHORTCUT_DIR/Android Dev Console
Profiles: $PROFILE_DIR

The main command and Widget now open the mobile dashboard in your browser.
The dashboard binds to 127.0.0.1 only and is not exposed to Wi-Fi/internet.
Install Termux:Widget from the same distribution source as Termux to add
its Android Dev Console shortcut to your home screen.
Review the LocalVault profile before first use. GitHub SSH setup is optional
and the tool only shares the public key (.pub), never the private key.

The installer does not switch branches, delete files, modify signing keys,
or uninstall apps.
If this is an upgrade and the dashboard was already running, finish active jobs,
then run android-devconsole --web-stop followed by android-devconsole --web
so the new Python API is loaded by a fresh server process.
DONE
\n'* ]]; then
  printf 'DevConsole source path contains a newline; cannot record the repair location safely.\n' >&2
  exit 1
fi
state_content="$(printf 'UPDATE_BRANCH=%s\nINSTALLED_SHA=%s\nSOURCE_ROOT=%s\n' "$UPDATE_BRANCH" "$INSTALLED_SHA" "$ROOT")"

stage_install_copy "$ROOT/bin/android-devconsole" "$BIN_DIR/android-devconsole" 755
stage_install_copy "$ROOT/web/server.py" "$SHARE_DIR/server.py" 644
stage_install_copy "$ROOT/web/index.html" "$SHARE_DIR/index.html" 644
stage_install_copy "$ROOT/web/studio.css" "$SHARE_DIR/studio.css" 644
stage_install_copy "$ROOT/web/studio.js" "$SHARE_DIR/studio.js" 644
stage_install_copy "$ROOT/web/offline.html" "$SHARE_DIR/offline.html" 644
stage_install_copy "$ROOT/web/sw.js" "$SHARE_DIR/sw.js" 644
stage_install_copy "$ROOT/web/manifest.webmanifest" "$SHARE_DIR/manifest.webmanifest" 644
stage_install_copy "$ROOT/web/app-icon.svg" "$SHARE_DIR/app-icon.svg" 644
stage_install_copy "$ROOT/web/update_support.py" "$SHARE_DIR/update_support.py" 644
stage_install_copy "$ROOT/web/project_import.py" "$SHARE_DIR/project_import.py" 644
stage_install_copy "$ROOT/tools/aapt2-compat" "$SHARE_DIR/tools/aapt2-compat" 755
stage_install_copy "$ROOT/tools/setup-aapt2-compat.sh" "$SHARE_DIR/tools/setup-aapt2-compat.sh" 755
stage_install_copy "$ROOT/tools/gradle_distribution.py" "$SHARE_DIR/tools/gradle_distribution.py" 644
stage_install_copy "$ROOT/tools/jdk_manager.py" "$SHARE_DIR/tools/jdk_manager.py" 644
stage_install_copy "$ROOT/tools/termux_backup.py" "$SHARE_DIR/tools/termux_backup.py" 644
stage_install_text "$BIN_DIR/android-devconsole-aapt2-compat" 755 "$compat_wrapper"
stage_install_text "$SHORTCUT_DIR/Android Dev Console" 700 "$shortcut_content"
stage_install_text "$CONFIG_ROOT/install-state" 600 "$state_content"

for ((i=0; i<${#INSTALL_TARGETS[@]}; i++)); do
  INSTALL_APPLIED[$i]=1
  mv -f -- "${INSTALL_STAGES[$i]}" "${INSTALL_TARGETS[$i]}"
  INSTALL_STAGES[$i]=""
done
INSTALL_TRANSACTION_ACTIVE=0

if [[ ! -f "$PROFILE_DIR/localvault.conf" ]]; then
  install -m 600 "$ROOT/profiles/localvault.example.conf" "$PROFILE_DIR/localvault.conf"
  echo "Installed example LocalVault profile at $PROFILE_DIR/localvault.conf"
else
  # Remove only the exact old heuristic default, and only when its matching generated comment remains.
  python3 - "$PROFILE_DIR/localvault.conf" <<'PY'
from pathlib import Path
import sys

path = Path(sys.argv[1])
lines = path.read_text(encoding="utf-8").splitlines()
legacy_comment = "# Reject partial/wrong Release outputs; the published LocalVault APK is roughly 50–60 MB."
legacy_setting = "RELEASE_APK_MIN_BYTES=20000000"
if legacy_comment in lines and legacy_setting in lines:
    lines = [line for line in lines if line not in (legacy_comment, legacy_setting)]
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
    temporary.chmod(0o600)
    temporary.replace(path)
    print("Removed the old inferred APK size floor; all other LocalVault profile settings were preserved.")
PY
  echo "Kept existing LocalVault profile settings."
fi

cat <<DONE

Android Termux DevConsole installed.
Command:  $BIN_DIR/android-devconsole
Dashboard: $BIN_DIR/android-devconsole --web
Terminal menu (legacy): $BIN_DIR/android-devconsole --terminal
Stop dashboard: $BIN_DIR/android-devconsole --web-stop
Widget:   $SHORTCUT_DIR/Android Dev Console
Profiles: $PROFILE_DIR

The main command and Widget now open the mobile dashboard in your browser.
The dashboard binds to 127.0.0.1 only and is not exposed to Wi-Fi/internet.
Install Termux:Widget from the same distribution source as Termux to add
its Android Dev Console shortcut to your home screen.
Review the LocalVault profile before first use. GitHub SSH setup is optional
and the tool only shares the public key (.pub), never the private key.

The installer does not switch branches, delete files, modify signing keys,
or uninstall apps.
If this is an upgrade and the dashboard was already running, finish active jobs,
then run android-devconsole --web-stop followed by android-devconsole --web
so the new Python API is loaded by a fresh server process.
DONE

