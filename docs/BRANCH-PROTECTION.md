# Protect the `main` branch

The repository's `main` branch is the canonical release line. The connected GitHub integration used for source changes can create branches, commits and pull requests, but it does not expose repository-administration writes. A repository owner must enable this rule in GitHub.

## Recommended ruleset

1. Open **Settings → Rules → Rulesets** and choose **New branch ruleset**.
2. Name it **Protect main**, target the branch name pattern `main`, and set enforcement to **Active**.
3. Enable **Require a pull request before merging**. For a solo-maintained repository, keep required approvals at zero so the owner does not lock themselves out; require one approval when another maintainer is available.
4. Enable **Require status checks to pass before merging** and add the `shell-tests` check from the **DevConsole tests** workflow.
5. Enable **Block force pushes** and **Restrict deletions**.
6. Save the ruleset and confirm that direct pushes to `main` are rejected.

The workflow runs on every branch push and pull requests targeting `main`. Keep the required status-check name stable or update this ruleset if the workflow job is renamed.

## Release discipline

Use a feature branch for source changes, wait for the required CI check, review the diff, then merge the pull request to `main`. Never commit keystores, signing passwords, local profile files or build outputs. Physical Android acceptance (Termux installation, browser behavior, Downloads and APK installation) remains a separate release gate documented in [DEVICE-ACCEPTANCE.md](DEVICE-ACCEPTANCE.md).
