# Protect the `main` branch

The `main` branch is the canonical release line. Configure the rule in GitHub under **Settings → Rules → Rulesets**. This is a repository-level setting; adding this guide does not enable protection automatically.

## Recommended ruleset

1. Choose **New branch ruleset**, name it **Protect main**, target the branch name pattern `main`, and set enforcement to **Active**.
2. Enable **Require a pull request before merging**. For a solo-maintained repository, keep required approvals at zero so the owner does not lock themselves out; require one approval when another maintainer is available.
3. After GitHub Actions quota is available again and the check has actually completed successfully, enable **Require status checks to pass before merging** and add the `shell-tests` check from the **DevConsole tests** workflow. Do not require a check while Actions is unavailable or before its name is visible in GitHub.
4. Enable **Block force pushes** and **Restrict deletions**.
5. Save the ruleset and verify its enforcement in GitHub's Rulesets view.

The workflow is configured to run on pushes to every branch, pull requests targeting `main`, and manual dispatch. GitHub Actions quota may prevent runs; during that period, CI is unavailable and no passing result should be inferred. Keep the required status-check name stable, or update this ruleset if the workflow job is renamed.

## Release discipline

Use a feature branch for source changes, wait for the required CI check, review the diff, then merge the pull request to `main`. Never commit keystores, signing passwords, local profile files or build outputs.

Physical Android acceptance (Termux installation, browser behavior, TalkBack, Downloads and APK installation) remains a separate release gate documented in [DEVICE-ACCEPTANCE.md](DEVICE-ACCEPTANCE.md). For the operational walkthrough that testers should follow, see [USAGE-GUIDE.md](USAGE-GUIDE.md) or open **Workspace tools → How to use Studio** in the app.
