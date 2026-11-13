#!/data/data/com.termux/files/usr/bin/bash
set -Eeuo pipefail
umask 077

action="${1:-}"
signing_dir="${2:-}"
profile_file="${3:-}"
keystore_path="${4:-}"
alias_value="${5:-}"

[[ -n "$signing_dir" && -n "$profile_file" && -f "$profile_file" && ! -L "$profile_file" ]] || {
  echo "A valid project profile is required." >&2
  exit 1
}
slug="$(basename "$profile_file" .conf)"
[[ ! -L "$signing_dir" ]] || { echo "The signing directory must not be a symbolic link." >&2; exit 1; }
mkdir -p "$signing_dir"
[[ ! -L "$signing_dir/keystores" ]] || { echo "The keystores directory must not be a symbolic link." >&2; exit 1; }
mkdir -p "$signing_dir/keystores"
secure_dir="$signing_dir/keystores/$slug"
[[ ! -L "$secure_dir" ]] || { echo "The project keystore directory must not be a symbolic link." >&2; exit 1; }
mkdir -p "$secure_dir"
chmod 700 "$signing_dir" "$signing_dir/keystores" "$secure_dir"

save_state() {
  local mode="${1:-local}" path="$2" alias="$3" tmp="$signing_dir/$slug.conf.tmp.$$"
  umask 077
  {
    printf 'SIGNING_MODE=%q\n' "$mode"
    printf 'LOCAL_KEYSTORE_PATH=%q\n' "$path"
    printf 'LOCAL_KEY_ALIAS=%q\n' "$alias"
  } > "$tmp"
  chmod 600 "$tmp"
  mv -f -- "$tmp" "$signing_dir/$slug.conf"
}

case "$action" in
  create)
    command -v keytool >/dev/null 2>&1 || { echo "Java keytool is not available." >&2; exit 1; }
    IFS= read -r alias_value
    IFS= read -r dname
    IFS= read -r validity
    IFS= read -r store_password
    IFS= read -r key_password
    IFS= read -r replace_existing || replace_existing=""
    [[ "$alias_value" =~ ^[A-Za-z0-9_.-]{1,128}$ ]] || { echo "Invalid key alias." >&2; exit 1; }
    [[ -n "$dname" && ${#dname} -le 512 ]] || { echo "Invalid certificate owner." >&2; exit 1; }
    [[ "$validity" =~ ^[0-9]{1,6}$ ]] && ((validity >= 365)) || { echo "Certificate validity must be at least 365 days." >&2; exit 1; }
    [[ ${#store_password} -ge 6 && ${#key_password} -ge 6 ]] || { echo "Passwords must contain at least 6 characters." >&2; exit 1; }
    state_file="$signing_dir/$slug.conf"
    if [[ -L "$state_file" || ( -e "$state_file" && ! -f "$state_file" ) ]]; then
      echo "The signing state file is not a safe regular file; refusing to modify it." >&2
      exit 1
    fi
    if [[ -f "$state_file" ]]; then
      current_key_path=""
      # shellcheck disable=SC1090
      source "$state_file"
      current_key_path="${LOCAL_KEYSTORE_PATH:-}"
      if [[ -n "$current_key_path" && -f "$current_key_path" && "$replace_existing" != "replace" ]]; then
        echo "A signing key is already configured for this project. Choose Replace keystore in Studio and confirm replacement before creating another key. The existing key has not been changed." >&2
        exit 3
      fi
    fi
    destination="$secure_dir/release-$(date +%Y%m%d-%H%M%S)-$RANDOM.jks"
    [[ ! -e "$destination" && ! -L "$destination" ]] || { echo "A keystore already exists at the generated destination; retry." >&2; exit 1; }
    temporary="$destination.tmp.${BASHPID}.${RANDOM}"
    [[ ! -e "$temporary" && ! -L "$temporary" ]] || { echo "A temporary keystore path already exists; retry." >&2; exit 1; }
    export DEVCONSOLE_NEW_STORE_PASSWORD="$store_password" DEVCONSOLE_NEW_KEY_PASSWORD="$key_password"
    unset store_password key_password
    set +e
    keytool -genkeypair -noprompt -alias "$alias_value" -keyalg RSA -keysize 3072 -sigalg SHA256withRSA \
      -keystore "$temporary" -storetype JKS -storepass:env DEVCONSOLE_NEW_STORE_PASSWORD \
      -keypass:env DEVCONSOLE_NEW_KEY_PASSWORD -dname "$dname" -validity "$validity"
    status=$?
    if ((status == 0)); then
      keytool -list -keystore "$temporary" -storepass:env DEVCONSOLE_NEW_STORE_PASSWORD -alias "$alias_value"
      status=$?
    fi
    set -e
    unset DEVCONSOLE_NEW_STORE_PASSWORD DEVCONSOLE_NEW_KEY_PASSWORD
    if ((status != 0)) || [[ ! -s "$temporary" ]]; then
      ((status != 0)) || status=1
      rm -f -- "$temporary"
      echo "Keystore generation or validation failed; the existing configured key was not changed." >&2
      exit "$status"
    fi
    chmod 600 "$temporary"
    mv -- "$temporary" "$destination"
    if ! save_state local "$destination" "$alias_value"; then
      echo "The new key was created but could not be registered. It remains safely stored at: $destination" >&2
      exit 1
    fi
    printf 'Created and validated a new private keystore.\nAlias: %s\nPrivate path: %s\n' "$alias_value" "$destination"
    ;;
  export)
    [[ -n "$keystore_path" && -f "$keystore_path" && ! -L "$keystore_path" ]] || { echo "No configured private keystore was found." >&2; exit 1; }
    shared="$HOME/storage/shared"
    [[ -d "$shared" ]] || { echo "Shared storage is unavailable. Run termux-setup-storage and grant permission." >&2; exit 1; }
    for directory in "$shared/TermuxPortable" "$shared/TermuxPortable/SigningKeys" "$shared/TermuxPortable/SigningKeys/$slug"; do
      [[ ! -L "$directory" ]] || { echo "Refusing to follow a symbolic link in the Android backup path: $directory" >&2; exit 1; }
    done
    destination="$shared/TermuxPortable/SigningKeys/$slug"
    mkdir -p "$destination"
    [[ ! -L "$destination" && -d "$destination" ]] || { echo "The Android backup folder is unsafe." >&2; exit 1; }
    output="$destination/$(basename "$keystore_path")"
    [[ ! -e "$output" && ! -L "$output" ]] || { echo "Refusing to overwrite existing backup: $output" >&2; exit 1; }
    temporary="$output.tmp.${BASHPID}.${RANDOM}"
    [[ ! -e "$temporary" && ! -L "$temporary" ]] || { echo "A temporary export file already exists; refusing to overwrite it." >&2; exit 1; }
    if ! cp -- "$keystore_path" "$temporary"; then
      rm -f -- "$temporary"
      echo "Could not copy the keystore to Android shared storage; the private original is unchanged." >&2
      exit 1
    fi
    if ! cmp -s -- "$keystore_path" "$temporary"; then
      rm -f -- "$temporary"
      echo "The exported copy did not match the private keystore; the incomplete copy was removed." >&2
      exit 1
    fi
    # Recheck immediately before a no-clobber rename; never replace an earlier device backup.
    if [[ -e "$output" || -L "$output" ]]; then
      rm -f -- "$temporary"
      echo "Refusing to overwrite existing backup: $output" >&2
      exit 1
    fi
    mv -n -- "$temporary" "$output"
    if [[ -e "$temporary" ]]; then
      rm -f -- "$temporary"
      echo "Could not safely publish the device backup; the private original is unchanged." >&2
      exit 1
    fi
    printf 'Copied and verified the keystore file to Android shared storage. This is not an encrypted backup archive; the private-key entry remains protected by the keystore password. Shared storage may be accessible to other apps.\nPath: %s\nAlias: %s\n' "$output" "$alias_value"
    ;;
  *)
    echo "Usage: keystore-manager.sh {create|export} SIGNING_DIR PROFILE_FILE [KEYSTORE_PATH ALIAS]" >&2
    exit 2
    ;;
esac
