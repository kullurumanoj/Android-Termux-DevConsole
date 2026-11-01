#!/usr/bin/env bash
# Install/restore the AGP 9.x AAPT2 CLI-argument compatibility wrapper.
# The user's existing native AAPT2 binary is never replaced or modified.
set -Eeuo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
SOURCE_WRAPPER="$ROOT/aapt2-compat"
GRADLE_HOME="${GRADLE_USER_HOME:-$HOME/.gradle}"
PROPERTIES="$GRADLE_HOME/gradle.properties"
CONFIG_ROOT="${ANDROID_DEVCONSOLE_CONFIG_ROOT:-${XDG_CONFIG_HOME:-$HOME/.config}/android-devconsole}"
STATE_FILE="$CONFIG_ROOT/aapt2-compat-state.json"
SDK="${ANDROID_SDK_ROOT:-${ANDROID_HOME:-$HOME/android-sdk}}"
MODE="${1:-install}"

die() { printf 'AAPT2 compatibility setup: %s\n' "$*" >&2; exit 1; }

case "$MODE" in
  install) ;;
  --restore)
    python3 - "$PROPERTIES" "$STATE_FILE" <<'PY'
import json
import os
import stat
import sys
from pathlib import Path

state_path = Path(sys.argv[2])
if not state_path.is_file():
    print("No DevConsole AAPT2 compatibility setup is recorded; nothing to restore.")
    raise SystemExit(0)
if state_path.is_symlink():
    raise SystemExit(f"Refusing to follow symbolic-link state file: {state_path}")

state = json.loads(state_path.read_text(encoding="utf-8"))
properties_path = Path(state["properties_path"])
wrapper = state["wrapper_path"]
if properties_path.is_symlink():
    raise SystemExit(f"Refusing to modify symbolic-link Gradle properties: {properties_path}")
try:
    original_text = properties_path.read_text(encoding="utf-8")
except FileNotFoundError:
    original_text = ""
lines = original_text.splitlines(keepends=True)
active = []
for index, line in enumerate(lines):
    stripped = line.strip()
    if not stripped or stripped.startswith("#") or "=" not in stripped:
        continue
    key, value = stripped.split("=", 1)
    if key.strip() == "android.aapt2FromMavenOverride":
        active.append((index, line, value.strip()))

if len(active) != 1 or active[0][2] != wrapper:
    raise SystemExit(
        "Gradle's AAPT2 override no longer matches the DevConsole wrapper. "
        "No settings were changed; inspect gradle.properties before restoring."
    )

index, _, _ = active[0]
old_line = state.get("original_line")
if old_line is None:
    lines.pop(index)
else:
    ending = "\r\n" if lines[index].endswith("\r\n") else "\n" if lines[index].endswith("\n") else ""
    lines[index] = old_line + ending

if lines:
    updated = "".join(lines)
else:
    updated = ""

properties_path.parent.mkdir(parents=True, exist_ok=True)
mode = stat.S_IMODE(properties_path.stat().st_mode) if properties_path.exists() else 0o600
temporary = properties_path.with_name(properties_path.name + f".tmp-{os.getpid()}")
temporary.write_text(updated, encoding="utf-8")
os.chmod(temporary, mode)
os.replace(temporary, properties_path)

wrapper_path = Path(wrapper)
try:
    content = wrapper_path.read_text(encoding="utf-8")
except OSError:
    content = ""
if "DEVCONSOLE_AAPT2_COMPAT_WRAPPER" in content:
    wrapper_path.unlink()
    try:
        wrapper_path.parent.rmdir()
    except OSError:
        pass

state_path.unlink()
print("Restored the previous android.aapt2FromMavenOverride setting.")
print("The original native AAPT2 binary was not changed.")
PY
    rm -f "$CONFIG_ROOT/aapt2-compat-clean-required"
    exit 0
    ;;
  *)
    die "usage: $0 [--restore]"
    ;;
esac

[[ -f "$SOURCE_WRAPPER" ]] || die "missing wrapper source: $SOURCE_WRAPPER"
command -v python3 >/dev/null 2>&1 || die "Python 3 is required."
mkdir -p "$CONFIG_ROOT"
chmod 700 "$CONFIG_ROOT"
[[ ! -L "$PROPERTIES" ]] || die "refusing to modify a symbolic-link Gradle properties file."

if [[ -f "$STATE_FILE" ]]; then
  python3 - "$PROPERTIES" "$STATE_FILE" <<'PY'
import json
import sys
from pathlib import Path

state = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
props = Path(state["properties_path"])
wrapper = state["wrapper_path"]
values = []
if props.is_file():
    for line in props.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key, value = stripped.split("=", 1)
            if key.strip() == "android.aapt2FromMavenOverride":
                values.append(value.strip())
if values == [wrapper]:
    print(f"AAPT2 compatibility is already configured: {wrapper}")
    raise SystemExit(0)
raise SystemExit("AAPT2 compatibility state exists but Gradle properties changed. Run --restore or inspect the file.")
PY
  exit $?
fi

AAPT2_PATH="$(python3 - "$PROPERTIES" <<'PY'
import sys
from pathlib import Path

path = Path(sys.argv[1])
if not path.is_file():
    raise SystemExit(0)
values = []
for line in path.read_text(encoding="utf-8").splitlines():
    stripped = line.strip()
    if not stripped or stripped.startswith("#") or "=" not in stripped:
        continue
    key, value = stripped.split("=", 1)
    if key.strip() == "android.aapt2FromMavenOverride":
        values.append(value.strip())
if len(values) > 1:
    raise SystemExit("Multiple active android.aapt2FromMavenOverride entries found; resolve duplicates first.")
if values:
    print(values[0])
PY
)" || die "could not read the configured AAPT2 override."

if [[ -z "$AAPT2_PATH" ]]; then
  [[ -d "$SDK/build-tools" ]] || die "no AAPT2 override is configured and Android SDK build-tools were not found under $SDK."
  AAPT2_PATH=""
  while IFS= read -r candidate; do
    if [[ -f "$candidate" && -x "$candidate" ]]; then AAPT2_PATH="$candidate"; fi
  done < <(find "$SDK/build-tools" -mindepth 2 -maxdepth 2 -type f -name aapt2 -print 2>/dev/null | sort -V)
  [[ -n "$AAPT2_PATH" ]] || die "no executable native aapt2 binary found under $SDK/build-tools."
fi

case "$AAPT2_PATH" in
  /*) ;;
  *) die "the configured AAPT2 path must be absolute: $AAPT2_PATH" ;;
esac
case "$AAPT2_PATH" in
  */aapt2-compat/aapt2)
    die "Gradle already points to a compatibility wrapper, but no DevConsole restore record exists. Inspect gradle.properties before changing it."
    ;;
esac
[[ -f "$AAPT2_PATH" && -x "$AAPT2_PATH" ]] || die "configured AAPT2 is missing or not executable: $AAPT2_PATH"
"$AAPT2_PATH" version >/dev/null 2>&1 || die "configured AAPT2 could not execute its version command: $AAPT2_PATH"

AAPT2_DIR="$(cd "$(dirname "$AAPT2_PATH")" && pwd)"
AAPT2_PATH="$AAPT2_DIR/$(basename "$AAPT2_PATH")"
WRAPPER_DIR="$AAPT2_DIR/aapt2-compat"
WRAPPER_PATH="$WRAPPER_DIR/aapt2"
if [[ -e "$WRAPPER_PATH" ]] && ! grep -q 'DEVCONSOLE_AAPT2_COMPAT_WRAPPER' "$WRAPPER_PATH" 2>/dev/null; then
  die "refusing to overwrite an existing, unrecognized wrapper: $WRAPPER_PATH"
fi

mkdir -p "$WRAPPER_DIR"
install -m 755 "$SOURCE_WRAPPER" "$WRAPPER_PATH"

python3 - "$PROPERTIES" "$STATE_FILE" "$WRAPPER_PATH" <<'PY'
import json
import os
import stat
import sys
from pathlib import Path

properties_path = Path(sys.argv[1])
state_path = Path(sys.argv[2])
wrapper = sys.argv[3]
if properties_path.is_symlink():
    raise SystemExit(f"Refusing to modify symbolic-link Gradle properties: {properties_path}")
try:
    original_text = properties_path.read_text(encoding="utf-8")
except FileNotFoundError:
    original_text = ""
lines = original_text.splitlines(keepends=True)
active = []
for index, line in enumerate(lines):
    stripped = line.strip()
    if not stripped or stripped.startswith("#") or "=" not in stripped:
        continue
    key, value = stripped.split("=", 1)
    if key.strip() == "android.aapt2FromMavenOverride":
        active.append((index, line, value.strip()))

if len(active) > 1:
    raise SystemExit("Multiple active android.aapt2FromMavenOverride entries found; no Gradle settings were changed.")
if active and active[0][2] == wrapper:
    print("Gradle already points to this compatibility wrapper.")
    raise SystemExit(0)

original_line = active[0][1].rstrip("\r\n") if active else None
if active:
    index, line, _ = active[0]
    ending = "\r\n" if line.endswith("\r\n") else "\n" if line.endswith("\n") else ""
    lines[index] = f"android.aapt2FromMavenOverride={wrapper}{ending}"
else:
    if lines and not lines[-1].endswith(("\n", "\r")):
        lines[-1] += "\n"
    lines.append(f"android.aapt2FromMavenOverride={wrapper}\n")

properties_path.parent.mkdir(parents=True, exist_ok=True)
mode = stat.S_IMODE(properties_path.stat().st_mode) if properties_path.exists() else 0o600
temporary = properties_path.with_name(properties_path.name + f".tmp-{os.getpid()}")
temporary.write_text("".join(lines), encoding="utf-8")
os.chmod(temporary, mode)
os.replace(temporary, properties_path)

state = {
    "properties_path": str(properties_path),
    "wrapper_path": wrapper,
    "original_line": original_line,
}
state_path.parent.mkdir(parents=True, exist_ok=True)
state_tmp = state_path.with_name(state_path.name + f".tmp-{os.getpid()}")
state_tmp.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
os.chmod(state_tmp, 0o600)
os.replace(state_tmp, state_path)
PY

CLEAN_MARKER="$CONFIG_ROOT/aapt2-compat-clean-required"
: > "$CLEAN_MARKER"
chmod 600 "$CLEAN_MARKER"

printf '\nAAPT2 compatibility wrapper installed.\n'
printf 'Native AAPT2: %s\n' "$AAPT2_PATH"
printf 'Gradle wrapper: %s\n' "$WRAPPER_PATH"
printf 'Gradle properties updated: %s\n' "$PROPERTIES"
printf 'A one-time clean Release rebuild is queued in DevConsole.\n'
printf 'Original AAPT2 binary and existing build-tools files were left intact.\n'
printf 'To restore the previous setting: %s --restore\n' "$0"
