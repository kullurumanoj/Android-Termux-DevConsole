#!/usr/bin/env bash
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MANAGER="$ROOT/tools/keystore-manager.sh"
command -v keytool >/dev/null 2>&1 || {
  printf 'SKIP: keystore manager integration needs Java keytool.\n'
  exit 0
}
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
export HOME="$TMP/home"
mkdir -p "$HOME/storage/shared" "$TMP/config/signing" "$TMP/config/profiles"
chmod 700 "$TMP/config" "$TMP/config/signing" "$TMP/config/profiles" "$HOME"
PROFILE="$TMP/config/profiles/manager-test.conf"
printf 'PROFILE_NAME="Keystore Manager Test"\nPROJECT_DIR="%s"\nBUILD_WORKTREE_DIR="%s"\n' "$TMP" "$TMP" > "$PROFILE"
chmod 600 "$PROFILE"
SIGNING="$TMP/config/signing"
STATE="$SIGNING/manager-test.conf"

create_key() {
  local alias="$1" password="$2" replace="${3:-}" path="$HOME/keys/$1.jks"
  printf '%s\n' "$path" "$alias" 3650 'DevConsole' 'Test' 'QA' 'Disposable Fixture' 'Hyderabad' 'Telangana' 'IN' "$password" "$password" "$replace" |
    bash "$MANAGER" create "$SIGNING" "$PROFILE"
}

create_key first-test-key 'throwaway-pass-1' > "$TMP/create-first.log"
[[ -s "$STATE" ]]
# shellcheck disable=SC1090
source "$STATE"
FIRST_PATH="$LOCAL_KEYSTORE_PATH"
[[ "$SIGNING_MODE" == local && "$LOCAL_KEY_ALIAS" == first-test-key ]]
[[ -s "$FIRST_PATH" && "$(stat -c '%a' "$FIRST_PATH")" == 600 ]]
[[ "$(stat -c '%a' "$SIGNING")" == 700 ]]
[[ "$(stat -c '%a' "$SIGNING/keystores/manager-test")" == 700 ]]
keytool -list -keystore "$FIRST_PATH" -storepass 'throwaway-pass-1' -alias first-test-key >/dev/null 2>&1
keytool -list -v -keystore "$FIRST_PATH" -storepass 'throwaway-pass-1' -alias first-test-key 2>/dev/null |
  grep -q 'Owner: CN=DevConsole Test, OU=QA, O=Disposable Fixture, L=Hyderabad, ST=Telangana, C=IN'
FIRST_HASH="$(sha256sum "$FIRST_PATH" | awk '{print $1}')"
# A user-selected path outside private Termux home must be rejected before creating its folder.
set +e
printf '%s\n' "$TMP/outside-folder/outside.jks" 'outside-key' 3650 'DevConsole' 'Test' '' '' '' '' 'IN' 'outside-pass' 'outside-pass' |
  bash "$MANAGER" create "$SIGNING" "$PROFILE" > "$TMP/outside-path.log" 2>&1
outside_status=$?
set -e
[[ "$outside_status" != 0 && ! -e "$TMP/outside-folder" ]]
# An existing destination must never be overwritten.
set +e
create_key first-test-key 'throwaway-pass-1' > "$TMP/existing-path.log" 2>&1
existing_status=$?
set -e
[[ "$existing_status" != 0 && "$(sha256sum "$FIRST_PATH" | awk '{print $1}')" == "$FIRST_HASH" ]]
! grep -R -E 'throwaway-pass-1|throwaway-pass-2' "$STATE" "$HOME/keys" >/dev/null

# A second create must not replace the configured identity without an explicit UI confirmation.
set +e
create_key accidental-replacement 'throwaway-pass-2' > "$TMP/refused-replacement.log" 2>&1
replacement_status=$?
set -e
[[ "$replacement_status" == 3 ]]
# shellcheck disable=SC1090
source "$STATE"
[[ "$LOCAL_KEYSTORE_PATH" == "$FIRST_PATH" && -s "$FIRST_PATH" ]]

# Explicit replacement switches the active reference but retains the previous key file.
create_key second-test-key 'throwaway-pass-2' replace > "$TMP/create-second.log"
# shellcheck disable=SC1090
source "$STATE"
SECOND_PATH="$LOCAL_KEYSTORE_PATH"
[[ "$SECOND_PATH" != "$FIRST_PATH" && -s "$SECOND_PATH" && -s "$FIRST_PATH" ]]
[[ "$LOCAL_KEY_ALIAS" == second-test-key ]]
keytool -list -keystore "$SECOND_PATH" -storepass 'throwaway-pass-2' -alias second-test-key >/dev/null 2>&1
! grep -R -E 'throwaway-pass-1|throwaway-pass-2' "$STATE" "$HOME/keys" >/dev/null

# Device export is byte-verified and refuses to overwrite an existing copy.
bash "$MANAGER" export "$SIGNING" "$PROFILE" "$SECOND_PATH" second-test-key > "$TMP/export.log"
EXPORTED="$HOME/storage/shared/TermuxPortable/SigningKeys/manager-test/$(basename "$SECOND_PATH")"
[[ -s "$EXPORTED" ]]
cmp -s "$SECOND_PATH" "$EXPORTED"
set +e
bash "$MANAGER" export "$SIGNING" "$PROFILE" "$SECOND_PATH" second-test-key > "$TMP/export-refused.log" 2>&1
export_status=$?
set -e
[[ "$export_status" != 0 ]]
cmp -s "$SECOND_PATH" "$EXPORTED"

# A symlinked Android backup parent must be rejected rather than followed.
rm -rf "$HOME/storage/shared/TermuxPortable"
mkdir -p "$TMP/external"
ln -s "$TMP/external" "$HOME/storage/shared/TermuxPortable"
set +e
bash "$MANAGER" export "$SIGNING" "$PROFILE" "$SECOND_PATH" second-test-key > "$TMP/export-symlink.log" 2>&1
symlink_status=$?
set -e
[[ "$symlink_status" != 0 ]]
[[ -z "$(find "$TMP/external" -mindepth 1 -print -quit)" ]]

printf 'PASS: new keystore creation, explicit replacement, password non-persistence, private permissions and safe device export.\n'
