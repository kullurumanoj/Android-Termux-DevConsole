#!/usr/bin/env bash
set -Eeuo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

SDK="$TMP/android-sdk"
BT="$SDK/build-tools/36.0.0"
HOME_TEST="$TMP/home"
GRADLE_HOME="$TMP/gradle-home"
CONFIG_HOME="$TMP/config"
mkdir -p "$BT" "$HOME_TEST" "$GRADLE_HOME" "$CONFIG_HOME"

REAL="$BT/aapt2"
cat > "$REAL" <<'MOCK'
#!/usr/bin/env bash
set -Eeuo pipefail
if [[ "${1:-}" == "version" ]]; then
  echo "Mock AAPT2 1.0"
  exit 0
fi
printf '%s\n' "$@" > "$AAPT2_COMPAT_RECORD"
if [[ "${1:-}" == "m" || "${1:-}" == "daemon" ]]; then
  printf 'daemon-passthrough\n' >> "$AAPT2_COMPAT_RECORD"
fi
MOCK
chmod 755 "$REAL"
"$REAL" version >/dev/null

# The setup script must preserve the old global property value and all unrelated lines.
cat > "$GRADLE_HOME/gradle.properties" <<EOF
org.gradle.jvmargs=-Xmx1024m
android.aapt2FromMavenOverride=$REAL
android.useAndroidX=true
EOF
cp "$GRADLE_HOME/gradle.properties" "$TMP/gradle.properties.original"

HOME="$HOME_TEST" \
ANDROID_HOME="$SDK" \
GRADLE_USER_HOME="$GRADLE_HOME" \
XDG_CONFIG_HOME="$CONFIG_HOME" \
  bash "$ROOT/tools/setup-aapt2-compat.sh"

WRAPPER="$BT/aapt2-compat/aapt2"
[[ -x "$WRAPPER" ]]
grep -Fqx "android.aapt2FromMavenOverride=$WRAPPER" "$GRADLE_HOME/gradle.properties"
grep -Fqx "org.gradle.jvmargs=-Xmx1024m" "$GRADLE_HOME/gradle.properties"
grep -Fqx "android.useAndroidX=true" "$GRADLE_HOME/gradle.properties"
[[ -f "$CONFIG_HOME/android-devconsole/aapt2-compat-clean-required" ]]

record="$TMP/argv.txt"
AAPT2_COMPAT_RECORD="$record" "$WRAPPER" optimize \
  --resource-path-shortening-map=/tmp/resource-map.pb \
  --some-other-option=unchanged
python3 - "$record" <<'PY'
import sys
from pathlib import Path
expected = [
    "optimize",
    "--resource-path-shortening-map",
    "/tmp/resource-map.pb",
    "--some-other-option=unchanged",
]
actual = Path(sys.argv[1]).read_text(encoding="utf-8").splitlines()
if actual != expected:
    raise SystemExit(f"CLI argument translation mismatch: {actual!r}")
PY

AAPT2_COMPAT_RECORD="$record" "$WRAPPER" m
grep -Fqx "m" "$record"
grep -Fqx "daemon-passthrough" "$record"

# Re-running setup is idempotent and must not add duplicate properties.
HOME="$HOME_TEST" \
ANDROID_HOME="$SDK" \
GRADLE_USER_HOME="$GRADLE_HOME" \
XDG_CONFIG_HOME="$CONFIG_HOME" \
  bash "$ROOT/tools/setup-aapt2-compat.sh"
[[ "$(grep -c '^android.aapt2FromMavenOverride=' "$GRADLE_HOME/gradle.properties")" -eq 1 ]]

# Restore returns the original property line and leaves unrelated Gradle settings intact.
HOME="$HOME_TEST" \
ANDROID_HOME="$SDK" \
GRADLE_USER_HOME="$GRADLE_HOME" \
XDG_CONFIG_HOME="$CONFIG_HOME" \
  bash "$ROOT/tools/setup-aapt2-compat.sh" --restore
cmp -s "$TMP/gradle.properties.original" "$GRADLE_HOME/gradle.properties"
[[ -x "$REAL" ]]
[[ ! -e "$WRAPPER" ]]
[[ ! -e "$CONFIG_HOME/android-devconsole/aapt2-compat-clean-required" ]]

printf 'PASS: AGP 9.x AAPT2 argument adaptation, daemon passthrough, idempotent install and safe restore.\n'
