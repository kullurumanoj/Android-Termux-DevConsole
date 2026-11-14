valid_github_repo() {
  [[ "${GITHUB_REPO:-}" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ && "$GITHUB_REPO" != *..* ]]
}

validate_github_secret_names() {
  local name
  for name in "$GITHUB_KEYSTORE_SECRET" "$GITHUB_STORE_PASSWORD_SECRET" "$GITHUB_KEY_ALIAS_SECRET" "$GITHUB_KEY_PASSWORD_SECRET"; do
    [[ "$name" =~ ^[A-Z_][A-Z0-9_]*$ && "$name" != GITHUB_* ]] || { message "Invalid GitHub secret name" "'$name' is not a valid GitHub Actions secret name. Edit the profile."; return 1; }
  done
  [[ "$GITHUB_KEYSTORE_SECRET" != "$GITHUB_STORE_PASSWORD_SECRET" &&
     "$GITHUB_KEYSTORE_SECRET" != "$GITHUB_KEY_ALIAS_SECRET" &&
     "$GITHUB_KEYSTORE_SECRET" != "$GITHUB_KEY_PASSWORD_SECRET" &&
     "$GITHUB_STORE_PASSWORD_SECRET" != "$GITHUB_KEY_ALIAS_SECRET" &&
     "$GITHUB_STORE_PASSWORD_SECRET" != "$GITHUB_KEY_PASSWORD_SECRET" &&
     "$GITHUB_KEY_ALIAS_SECRET" != "$GITHUB_KEY_PASSWORD_SECRET" ]] || {
    message "Duplicate GitHub secret names" "Each GitHub signing secret must have a distinct name."; return 1;
  }
  [[ -n "$GITHUB_SIGNING_ENVIRONMENT" ]] || { message "Environment missing" "Set GITHUB_SIGNING_ENVIRONMENT in the profile."; return 1; }
}

configure_github_signing_secrets() {
  ensure_profile || return 1
  command -v gh >/dev/null 2>&1 || { message "GitHub CLI missing" "Install GitHub CLI (gh) in Termux and run gh auth login."; return 1; }
  valid_github_repo || { message "GitHub repository missing or invalid" "Set GITHUB_REPO as owner/repository (for example, owner/AndroidApp) in this project's profile."; return 1; }
  [[ -f "$LOCAL_KEYSTORE_PATH" && -r "$LOCAL_KEYSTORE_PATH" ]] || { message "Local keystore not configured" "Configure and validate the local keystore first. DevConsole uploads the same file to the GitHub environment over the authenticated GitHub CLI connection."; return 1; }
  validate_github_secret_names || return 1
  gh auth status >/dev/null 2>&1 || { message "GitHub CLI not authenticated" "Run gh auth login and ensure you have permission to manage secrets in $GITHUB_REPO."; return 1; }
  local encoded_size
  encoded_size="$(base64 < "$LOCAL_KEYSTORE_PATH" | tr -d '\r\n' | wc -c | tr -d ' ')"
  if ((encoded_size > 48000)); then
    message "Keystore exceeds GitHub secret limit" "The Base64-encoded keystore is $encoded_size bytes. GitHub Actions secrets are limited to 48 KB. This DevConsole flow intentionally stops rather than placing a large keystore in the repository. Use a dedicated secrets manager or the encrypted-file method documented by GitHub."
    return 1
  fi
  confirm "Upload the locally validated keystore and enter the three passwords/alias as GitHub environment secrets?\n\nRepository: $GITHUB_REPO\nEnvironment: $GITHUB_SIGNING_ENVIRONMENT\nKeystore secret: $GITHUB_KEYSTORE_SECRET\n\nSecret values are streamed to gh via stdin and are not written to profile files or logs. The target workflow must reference this same environment and secret names." || return 0
  local output status secret_value
  set +e
  output="$(base64 < "$LOCAL_KEYSTORE_PATH" | tr -d '\r\n' | gh secret set "$GITHUB_KEYSTORE_SECRET" --env "$GITHUB_SIGNING_ENVIRONMENT" --repo "$GITHUB_REPO" 2>&1)"
  status=$?
  set -e
  if ((status != 0)); then message "Keystore secret upload failed" "$output"; return "$status"; fi
  message "Keystore secret saved" "$GITHUB_KEYSTORE_SECRET was uploaded to $GITHUB_REPO / $GITHUB_SIGNING_ENVIRONMENT."
  local pair
  for pair in "$GITHUB_STORE_PASSWORD_SECRET|Keystore password" "$GITHUB_KEY_ALIAS_SECRET|Key alias" "$GITHUB_KEY_PASSWORD_SECRET|Private-key password"; do
    local secret_name="${pair%%|*}" label="${pair#*|}"
    secret_value="$(read_secret "GitHub signing secrets" "$label for $secret_name")" || { message "Secret setup incomplete" "The keystore secret was saved, but later secrets were not completed. Run this action again to finish."; return 1; }
    [[ -n "$secret_value" ]] || { unset secret_value; message "Secret setup incomplete" "$label cannot be empty. Run this action again to finish."; return 1; }
    set +e
    output="$(printf '%s' "$secret_value" | gh secret set "$secret_name" --env "$GITHUB_SIGNING_ENVIRONMENT" --repo "$GITHUB_REPO" 2>&1)"
    status=$?
    set -e
    unset secret_value
    if ((status != 0)); then message "GitHub secret upload failed" "Could not upload $secret_name. Other secrets may already have been saved.\n\n$output\n\nRun this action again to retry."; return "$status"; fi
  done
  message "GitHub signing secrets configured" "All four signing secrets were sent to $GITHUB_REPO / $GITHUB_SIGNING_ENVIRONMENT. Values were not stored locally or displayed.\n\nConfirm that the release workflow uses this same environment and secret names before dispatching it."
}

run_github_release_workflow() {
  ensure_profile || return 1
  command -v gh >/dev/null 2>&1 || { message "GitHub CLI missing" "Install GitHub CLI (gh) and run gh auth login."; return 1; }
  valid_github_repo || { message "GitHub repository missing or invalid" "Set GITHUB_REPO as owner/repository (for example, owner/AndroidApp) in the project profile."; return 1; }
  [[ -n "$GITHUB_RELEASE_WORKFLOW" && "$GITHUB_RELEASE_WORKFLOW" != */* && -n "$GITHUB_RELEASE_REF" ]] || { message "Invalid GitHub workflow settings" "Set a workflow filename (for example release-signed.yml) and a ref in the profile."; return 1; }
  gh auth status >/dev/null 2>&1 || { message "GitHub CLI not authenticated" "Run gh auth login first."; return 1; }
  confirm "Dispatch the configured Release workflow?\n\nRepository: $GITHUB_REPO\nWorkflow: $GITHUB_RELEASE_WORKFLOW\nGit ref: $GITHUB_RELEASE_REF\nEnvironment: $GITHUB_SIGNING_ENVIRONMENT\n\nThe workflow controls whether this ref is eligible for production signing. No local Gradle build will run in GitHub mode." || return 0
  local output status url
  set +e
  output="$(gh workflow run "$GITHUB_RELEASE_WORKFLOW" --repo "$GITHUB_REPO" --ref "$GITHUB_RELEASE_REF" 2>&1)"
  status=$?
  set -e
  if ((status != 0)); then message "Workflow dispatch failed" "$output"; return "$status"; fi
  url="https://github.com/$GITHUB_REPO/actions/workflows/$GITHUB_RELEASE_WORKFLOW"
  message "Release workflow dispatched" "GitHub accepted the workflow dispatch request. This confirms the request was queued, not that the build or signing succeeded.\n\nWorkflow: $url\nRef: $GITHUB_RELEASE_REF\n\nCheck the run's final status and release artifacts in GitHub Actions."
}

check_github_release_status() {
  ensure_profile || return 1
  command -v gh >/dev/null 2>&1 || { message "GitHub CLI missing" "Install GitHub CLI (gh) and run gh auth login."; return 1; }
  valid_github_repo || { message "GitHub repository missing or invalid" "Set GITHUB_REPO as owner/repository (for example, owner/AndroidApp) in the project profile."; return 1; }
  gh auth status >/dev/null 2>&1 || { message "GitHub CLI not authenticated" "Run gh auth login first."; return 1; }
  local output status
  set +e
  output="$(gh run list --repo "$GITHUB_REPO" --workflow "$GITHUB_RELEASE_WORKFLOW" --branch "$GITHUB_RELEASE_REF" --limit 5 2>&1)"
  status=$?
  set -e
  if ((status != 0)); then message "Could not query GitHub runs" "$output"; return "$status"; fi
  message "Recent GitHub Release runs" "Repository: $GITHUB_REPO\nWorkflow: $GITHUB_RELEASE_WORKFLOW\nRef: $GITHUB_RELEASE_REF\n\n$output\n\nOpen the workflow page for full logs and artifacts: https://github.com/$GITHUB_REPO/actions/workflows/$GITHUB_RELEASE_WORKFLOW"
}

build_release() {
  ensure_profile || return 1
  case "$SIGNING_MODE" in
    local) run_release_gradle local ;;
    unsigned) run_release_gradle unsigned ;;
    github) run_github_release_workflow ;;
    *) message "Unknown signing mode" "Choose a signing mode in Signing settings."; return 1 ;;
  esac
}

