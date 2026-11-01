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
  require_tool openssh ssh-keygen
  require_tool coreutils dirname
  require_tool findutils find
  require_tool python python3
  require_tool termux-tools termux-open
  if ((${#missing[@]})); then
    printf 'Install required Termux packages: %s? [Y/n] ' "${missing[*]}"
    read -r answer || true
    if [[ ! "${answer:-}" =~ ^[Nn]$ ]]; then
      pkg install -y "${missing[@]}" || { printf 'Package installation failed. Fix the missing packages and rerun install.sh.\n' >&2; exit 1; }
    fi
  fi
  for executable in git ssh-keygen dirname find python3 termux-open; do
    command -v "$executable" >/dev/null 2>&1 || {
      printf 'Required command %s is still missing. Install its Termux package and rerun install.sh.\n' "$executable" >&2
      exit 1
    }
  done
fi

install -m 755 "$ROOT/bin/android-devconsole" "$BIN_DIR/android-devconsole"
install -m 644 "$ROOT/web/server.py" "$SHARE_DIR/server.py"
install -m 644 "$ROOT/web/index.html" "$SHARE_DIR/index.html"
install -m 644 "$ROOT/web/offline.html" "$SHARE_DIR/offline.html"
install -m 644 "$ROOT/web/sw.js" "$SHARE_DIR/sw.js"
install -m 644 "$ROOT/web/manifest.webmanifest" "$SHARE_DIR/manifest.webmanifest"
install -m 644 "$ROOT/web/app-icon.svg" "$SHARE_DIR/app-icon.svg"
install -m 644 "$ROOT/web/update_support.py" "$SHARE_DIR/update_support.py"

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
state_tmp="$CONFIG_ROOT/install-state.tmp-${BASHPID}"
printf 'UPDATE_BRANCH=%s\nINSTALLED_SHA=%s\n' "$UPDATE_BRANCH" "$INSTALLED_SHA" > "$state_tmp"
chmod 600 "$state_tmp"
mv -f "$state_tmp" "$CONFIG_ROOT/install-state"
if [[ ! -f "$PROFILE_DIR/localvault.conf" ]]; then
  install -m 600 "$ROOT/profiles/localvault.example.conf" "$PROFILE_DIR/localvault.conf"
  echo "Installed example LocalVault profile at $PROFILE_DIR/localvault.conf"
else
  # Remove only the old generated heuristic size floor. Preserve every other user profile setting.
  if grep -q '^# Reject partial/wrong Release outputs; the published LocalVault APK is roughly 50–60 MB\.

printf '#!/data/data/com.termux/files/usr/bin/bash\nexec %q --web\n' "$BIN_DIR/android-devconsole" > "$SHORTCUT_DIR/Android Dev Console"
chmod 700 "$SHORTCUT_DIR/Android Dev Console"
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
DONE
 "$PROFILE_DIR/localvault.conf" &&
     grep -q '^RELEASE_APK_MIN_BYTES=20000000

printf '#!/data/data/com.termux/files/usr/bin/bash\nexec %q --web\n' "$BIN_DIR/android-devconsole" > "$SHORTCUT_DIR/Android Dev Console"
chmod 700 "$SHORTCUT_DIR/Android Dev Console"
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
DONE
 "$PROFILE_DIR/localvault.conf"; then
    profile_tmp="$PROFILE_DIR/localvault.conf.tmp-$BASHPID"
    sed '/^# Reject partial\/wrong Release outputs; the published LocalVault APK is roughly 50–60 MB\.$/d; /^RELEASE_APK_MIN_BYTES=20000000$/d' \
      "$PROFILE_DIR/localvault.conf" > "$profile_tmp"
    chmod 600 "$profile_tmp"
    mv -f "$profile_tmp" "$PROFILE_DIR/localvault.conf"
    echo "Removed the old inferred LocalVault APK size floor; kept the rest of the profile unchanged."
  fi
  echo "Kept existing LocalVault profile settings."
fi

printf '#!/data/data/com.termux/files/usr/bin/bash\nexec %q --web\n' "$BIN_DIR/android-devconsole" > "$SHORTCUT_DIR/Android Dev Console"
chmod 700 "$SHORTCUT_DIR/Android Dev Console"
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
DONE
