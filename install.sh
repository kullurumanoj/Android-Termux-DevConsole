#!/data/data/com.termux/files/usr/bin/bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
BIN_DIR="${PREFIX:-$HOME/.local}/bin"
CONFIG_ROOT="${XDG_CONFIG_HOME:-$HOME/.config}/android-devconsole"
PROFILE_DIR="$CONFIG_ROOT/profiles"
SHORTCUT_DIR="$HOME/.shortcuts"
SHARE_DIR="${PREFIX:-/data/data/com.termux/files/usr}/share/android-devconsole/web"
umask 077
mkdir -p "$BIN_DIR" "$CONFIG_ROOT" "$PROFILE_DIR" "$SHORTCUT_DIR" "$SHARE_DIR"
chmod 700 "$CONFIG_ROOT" "$PROFILE_DIR" "$SHORTCUT_DIR"

if command -v pkg >/dev/null 2>&1; then
  missing=()
  for p in git openssh dialog coreutils findutils python; do command -v "$p" >/dev/null 2>&1 || missing+=("$p"); done
  if ((${#missing[@]})); then
    printf 'Install missing Termux packages: %s? [Y/n] ' "${missing[*]}"
    read -r answer || true
    if [[ ! "${answer:-}" =~ ^[Nn]$ ]]; then pkg install -y "${missing[@]}"; fi
  fi
fi

install -m 755 "$ROOT/bin/android-devconsole" "$BIN_DIR/android-devconsole"
install -m 644 "$ROOT/web/server.py" "$SHARE_DIR/server.py"
install -m 644 "$ROOT/web/index.html" "$SHARE_DIR/index.html"
if [[ ! -f "$PROFILE_DIR/localvault.conf" ]]; then
  install -m 600 "$ROOT/profiles/localvault.example.conf" "$PROFILE_DIR/localvault.conf"
  echo "Installed example LocalVault profile at $PROFILE_DIR/localvault.conf"
else
  echo "Kept existing LocalVault profile unchanged."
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
