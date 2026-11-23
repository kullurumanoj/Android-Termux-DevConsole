# DevConsole Studio — in-app usage guide

This guide explains the mobile dashboard from first launch through build, signing, APK hand-off, history and recovery. The dashboard is a local control panel for existing Android/Gradle projects; it is not an Android IDE and it does not replace Git, Gradle or Android's package installer.

## 1. Understand the workspace model

DevConsole manages one or more project profiles. Each profile stores the source checkout path, target branch, separate build-worktree path, Gradle task names, artifact paths and optional GitHub/signing settings.

The original checkout is a source anchor. Studio prepares and builds in a separate Git worktree so it does not need to switch the branch in your normal checkout. It does not run `git reset --hard` or `git clean`. When the configured build worktree is dirty or cannot be fast-forwarded safely, Studio preserves it and prepares a separate branch-specific worktree instead.

The tracked `profiles/localvault.example.conf` is only an example profile for the separate LocalVault Android app. Its default target is now LocalVault's canonical `main` branch. Select a feature branch only when you deliberately want to test that branch; the example does not update an already-created local profile. DevConsole itself is generic; add other app profiles locally rather than baking application-specific paths or signing settings into the shared tool.

## 2. First launch and device readiness

1. Install Termux from a distribution source compatible with its add-ons. Open Termux and clone the DevConsole repository, then run `bash install.sh`. See the repository [README](../README.md) for the current installation commands.
2. Launch the dashboard with `android-devconsole` or `android-devconsole --web`. It opens in your Android browser and listens on `127.0.0.1:8765` only.
3. Tap the Workspace tools icon in the upper-right corner, then open **Pre-build checks**. Tap **Recheck** to inspect the local tools and Android permissions.
4. For local Gradle builds, install a project-compatible JDK. The dashboard's local signing flow also needs `keytool`. GitHub Actions and SSH are optional and need GitHub CLI (`gh`) or OpenSSH respectively.
5. For APK copies to Android Downloads, open the Termux app itself and run `termux-setup-storage` once. Grant the Android permission, return to Studio and tap **Recheck**. DevConsole does not request this permission silently.
6. Android's **Install unknown apps** permission is separate. When Android blocks an APK, use its Settings prompt to allow installs from the app that opens the downloaded file. Android still asks you to confirm each installation.

The readiness card reports missing tools; it does not install every optional integration automatically. OpenSSH is only needed for SSH remotes/key setup. `termux-tools` provides `termux-open` for direct APK hand-off to Android; it is optional and its absence does not block local/GitHub builds or APK export to Downloads. Fix the relevant item, then recheck.

## 3. The five-step build workflow

### Add and remove project profiles

Use **Import from GitHub** to clone and register a repository as a DevConsole project. To unload a project, select it in **Project**, open **Project actions**, then choose **Remove project**. DevConsole asks for confirmation and refuses removal while that project's operation is queued or running.

Removal unregisters the project and deletes its DevConsole per-project signing-settings record only. It deliberately preserves the original source checkout, build worktree, generated APK/AAB outputs, saved build history and actual keystore file. Removing the active project selects another remaining profile; removing the last profile leaves the dashboard ready for a new import. This is not a GitHub repository deletion and does not erase local project files.

### Step 1 — Project

Choose the configured project profile from the selector. The summary shows the repository, target branch and that builds use a separate working copy. Detailed paths remain available in technical details when troubleshooting requires them.

To build several applications at once, open the dashboard in separate browser tabs and select a different project in each. Each tab has independent project selection, navigation and run-ID state. Minimize/reopen the same tab to resume that screen: Build reconnects to its exact run ID, while Home returns to Home and keeps monitoring in the background. A new or duplicated tab opens independently instead of inheriting the source tab's screen or build. DevConsole defaults to five simultaneous project jobs and supports a configurable limit of 1–10 in **Workspace tools → Advanced settings**. Only one active operation is admitted per project to protect its build worktree and signing configuration. Lowering the limit does not cancel jobs already running.

Operations are scheduled by the resources they touch rather than through one product-wide busy flag. Builds, branch fetch/sync and project-specific settings/actions are serialized within the selected project, while other projects can use the remaining concurrency slots. GitHub imports and read-only device checks can run alongside project work. Operations that mutate shared Termux state—such as package/JDK installation, DevConsole self-update and encrypted backup/restore—take an exclusive global slot. When a request conflicts, Studio automatically places it in the queue and shows the operation it is waiting for; queued jobs can be cancelled from the operation/history view. Project removal remains blocked while the selected project or a global operation is active.

### Run DevConsole checks locally

For DevConsole source-code verification, run `bash tools/devconsole-local-checks.sh` from the repository checkout in Termux. The script executes the test suite locally without starting GitHub Actions or uploading build artifacts. It uses tools already installed on the device; it does not download Node.js, Playwright or Chromium. Missing optional JavaScript/browser tooling is reported as a skip.

To add a project, choose **Import from GitHub** on this screen. DevConsole lists repositories from the authenticated personal GitHub account, including private repositories. Search or refresh the list, then choose **Import** beside a repository. Confirm the import; Studio clones it into `~/AndroidProjects/`, detects the Gradle root, application module, application ID and standard APK paths, writes a separate profile, and selects the new profile automatically. It does not replace or modify existing checkouts or profiles. If the destination folder already exists, the import stops rather than overwriting it.

For the first upgrade from an older Studio installation, pull the updated source checkout and run `bash install.sh` once. This installs the new importer runtime module together with the server and dashboard. An already-running dashboard may still have the previous Python API loaded in memory. After any active jobs finish, run `android-devconsole --web-stop`, then `android-devconsole --web`, and reload the browser tab. The launcher now checks API capabilities and refuses to silently reuse an outdated server. After that bootstrap, the normal Studio updater also carries the module forward.

The first import requires GitHub CLI in Termux (`pkg install gh` and `gh auth login`). GitHub credentials remain in the CLI credential store; the dashboard does not receive or store a token. If repository discovery fails, check the GitHub CLI login and press **Refresh**.

For archive-backed Android repositories such as PodLink, the imported profile records the build helper and nested Gradle directory. The helper is executed in the isolated build worktree before Gradle, so source preparation and builds no longer require manual terminal steps.

When an older profile still references a missing archive preparation script but the synced worktree now contains a normal Android Gradle project, the build runner detects the real Gradle root and atomically migrates the profile before starting Gradle. It updates only generated project/output paths, clears the obsolete helper reference, preserves custom settings and leaves the original checkout untouched. Re-importing an existing repository also performs this targeted migration.

The legacy terminal menu remains available for advanced/manual profile creation. Switching profiles changes which project Studio operates on; each imported project has its own source checkout and separate build-worktree path.

### Step 2 — Branch

Search the cached branch list and select a branch. Studio sorts by latest commit, automatically selects the newest branch, and shows whether an entry is remote or local-only, its full last-commit date and time (including seconds) in your device's local timezone, and a short commit SHA. The timestamp's UTC value is available in the time label's details. A manual selection remains selected while that branch exists.

Use **Fetch branches** to refresh remote-tracking branches from Git. This requires internet access even when you intend to use **Local Offline** for Gradle. If a branch is not listed, fetch first and search again. Local-only branches do not require a matching remote branch. The selected branch is stored in the active profile; choose the project's canonical integration branch for normal builds and a feature branch only when intentionally testing it.

### Step 3 — Sync

Tap **Fetch & prepare build worktree**. Studio fetches the selected branch and prepares its isolated build worktree. The screen displays the original checkout and build-worktree commits.

A dirty worktree is not wiped. If it cannot be fast-forwarded safely, Studio leaves it alone and creates or selects another branch-specific worktree. Review the displayed commit before building. Continue only when the state shows the worktree is prepared.

### Step 4 — Build & execution

Choose how the selected task will run:

| Mode | Where it runs | Network behavior |
|---|---|---|
| **Local Offline** | On the Android phone, in Termux | Gradle uses `--offline` and cached dependencies only |
| **Local Online** | On the Android phone, in Termux | Gradle may download missing dependencies |
| **GitHub Actions** | On a GitHub-hosted runner | Requires GitHub CLI authentication, repository access and a workflow in that repository |

Git branch fetching/synchronization is a separate Git operation. **Local Offline** only changes Gradle's dependency-network behavior; it does not make Git fetch work offline.

When **GitHub Actions** is selected, choose the workflow that builds the project. Use **Refresh workflows** if the list is stale. The workflow must exist in the selected repository and be dispatchable by the authenticated GitHub CLI account.

#### Choose the build operation

Choose the configured operation:

- **Debug APK** builds the profile's Debug APK.
- **Validation** runs the profile's configured test, lint and package task list.
- For Debug or Release builds, the optional **Run project validation before this build** checkbox runs that same configured validation task list first and stops the build if it fails.
- **Release APK** runs the profile's Release task list.

Task names and APK/AAB output paths are profile settings. Studio does not guess the Gradle tasks for every Android app. The pre-build checkbox is disabled when `GRADLE_VALIDATE_TASKS` is empty; configure the task list in the selected project profile before using it.

Project import also reads literal `defaultConfig.versionName` and numeric `versionCode` assignments when unambiguous, and lists declared flavor/build-type candidates without assuming which variant is intended.

Project details also provides **Project metadata · manual overrides**. Use this to save the application ID, version name/code, product flavor and build type only after checking the values in the project or a trusted release artifact. The values are stored in that project's profile, tagged as user-verified manual overrides, and validated before saving. Leave a field blank when it is not known; DevConsole does not infer dynamic Gradle values from arbitrary build scripts.

**Release signing in the dashboard**

For a local Release build, the dashboard requires a configured local keystore and **Local Termux** signing:

1. Select **Release APK**. The Release signing panel appears on the Build screen.
2. To use an existing production key, choose the file, enter its alias and keystore password, then tap **Validate & save existing release key**. DevConsole copies it into private Termux storage and validates it; the original is unchanged.
3. To create a key for a new app, open **Create a new signing key**, enter the keystore file path, alias, validity in years, keystore and key passwords, and certificate details (first/last name, organizational unit, organization, city, state and country code), then tap **Generate & save new key**. The JKS is created at that selected location inside Termux private storage, validated and registered as the selected local key. Existing files are never overwritten.
4. Tap **Use this key for Release builds** when a configured key is saved but local signing is not enabled.
5. To keep a separate device copy, tap **Save a copy to Android storage**. The export is written under `~/storage/shared/TermuxPortable/SigningKeys/<project>/` and refuses to overwrite an existing file. This is a direct keystore file copy, not an additionally encrypted archive. The private-key entry remains protected by the keystore password, but shared storage may be accessible to other apps; use encrypted **Backup & Restore** for safer long-term protection.
6. Tap **Start build**. A masked dialog asks for the keystore and private-key passwords for this build only.

A newly generated key has a new signing identity and normally cannot update an app installed with a different certificate. Use the same signing certificate for in-place updates, unless your Play App Signing/key-rotation setup explicitly supports the change. Existing key files are never deleted by key creation or export. Passwords are not retained in profiles, state files, command-line arguments or logs; only the private key path and alias are saved.

For Release AAB validation, set `BUNDLETOOL_SHA256` to the SHA-256 of a trusted, locally installed bundletool executable; optionally set `BUNDLETOOL_PATH` to its absolute executable path when it is not on PATH. DevConsole refuses to accept an AAB as validated when the binary is missing, its digest pin is absent or its digest does not match. Keep the binary and pin under your own update control.

For production publisher identity pinning, a project profile may set `RELEASE_EXPECTED_SIGNER_SHA256` to the expected signing certificate's SHA-256 fingerprint (64 hexadecimal characters; colons are optional). Obtain this fingerprint independently from the trusted production certificate or keystore before configuring it. DevConsole compares the APK's verified signer against this value and rejects mismatches. Debug APKs are not checked against the production Release pin. Never accept a new fingerprint merely because a build reports it: treat it as a key rotation, independently verify the new certificate, obtain explicit owner approval, update the profile and release pipeline together, and record the old/new fingerprints and effective commit in your release change record. The fingerprint is public identity metadata, not a secret.


For a GitHub Actions Release, select the workflow and the branch configured as `GITHUB_RELEASE_REF` in the profile. Studio and the server both reject a Release dispatch from another branch. The target workflow must use the matching GitHub environment and secret names. A successful dispatch only means GitHub accepted the request; check the workflow run's final status and artifacts.

**During a build**

The progress panel shows the job status, current task (when Gradle emits it), elapsed time, last-output time, exit code and log output. Gradle does not provide a reliable overall percentage, so Studio does not display a made-up progress bar. A quiet-output message is a warning, not proof that Gradle is stuck.

Use **Cancel safely** to request cancellation. Local jobs are stopped through their process group. GitHub jobs are correlated with the newly-dispatched run before cancellation is sent; if GitHub never exposes that run, the log may advise cancelling it in GitHub manually.

Refreshing the page or returning to a minimized tab reconnects to the exact unique build/run ID saved by that tab; it does not start a second build or cancel the first one. Whenever this tab has a remembered build ID, Studio returns it to the Build screen and restores that run's status/logs, even if its previous navigation state pointed to Home or Workspace tools. A new tab has no inherited run ID and opens at Project/Home. A duplicated tab that copied session storage receives a new tab identity and clears the copied navigation/run pointer. This prevents an unrelated tab from being redirected to Build or adopting another tab's run. The server job record is the source of truth: queued/running statuses reconnect, terminal statuses are shown as terminal, missing records are cleared, and unfinished records are marked interrupted if the server itself restarts. A long polling outage is shown as Unknown—not falsely labelled Running—and the saved run ID remains available for another status check. Starting another attempt clears only this tab's current-result pointer; the previous run remains in Build history. Up to five different project jobs can run concurrently by default, with a user-configurable limit of 1–10 in Advanced settings. Each project's operations remain serialized. A project-specific run that stalls does not hold a global build lock or stop builds for other projects.

### Step 5 — Result

After the job reaches a terminal state, tap **View result**. Review its status, elapsed time, branch, short commit and artifacts produced by this build. Full logs and absolute build paths stay collapsed until you open their technical details.

For local builds, successful APK output is copied to Android Downloads when shared-storage access is ready. The exported filename includes the app version. The original build output stays in the worktree. The Result screen lists only artifacts recorded for the latest successful build: Debug APK, Release APK and Release AAB. A Release AAB has a download action for Play Console and is not installable directly on the phone. Failed or cancelled builds do not show older files left in the worktree as if they came from the current run. Missing variants are omitted. Absolute build paths are tucked under collapsed **Technical details** disclosures with separate Copy path controls. If an APK exists but Downloads access is not ready, Studio shows the Termux storage setup steps beside the action. Successful copies are confirmed with a green status message; failures and setup warnings use clear warning/error feedback.

- **Copy Debug to Downloads** or **Copy Release to Downloads** retries an export for a variant that is available.
- **Try Open Installer** asks Termux to hand an available APK to Android. This optional action needs `termux-tools` (`termux-open`). Without it, open the versioned APK from Android Downloads instead. A successful hand-off is not proof that the app was installed.
- If the installer does not appear, open Android Downloads and tap the versioned APK.
- Android still requires user confirmation. A different signing key may cause Android to reject an update; DevConsole does not uninstall the existing app or bypass the installer.

Use **Copy logs** or **Share / download logs** to retain diagnostic output. Saved logs remain inside the collapsed diagnostics disclosure until opened. The original local build artifact remains in the build worktree.

## 4. Workspace tools

Open Workspace tools from the upper-right toolbar.

### How to use Studio

The built-in guide is available here for quick reference without leaving the dashboard. Use it to revisit the workflow, signing and troubleshooting steps.

### DevConsole verification

The Workspace tools home page has a separate **DevConsole verification** action. It runs the installed source checkout's `tools/devconsole-local-checks.sh` on the phone and keeps the full job output available in the dashboard. This suite checks DevConsole shell/Python/JavaScript syntax, signing integration, dashboard API, updater, backup, JDK and other internal components. It is distinct from the Android project's Gradle **Validation** tasks. It runs locally and does not dispatch GitHub Actions. The Chromium browser suite is included only when Playwright and Chromium are already available. If you used the in-dashboard source updater and the source checkout is now on a different commit, update that checkout and run `bash install.sh` before launching the suite; Studio checks the installed and source revisions so it does not report stale tests as current.

### Pre-build checks

Shows availability of the APK-sharing command, Termux file-sharing preference, Java, keytool, GitHub CLI, SSH and Android Downloads. **Enable APK hand-off** is a separate opt-in Termux setting; it changes `allow-external-apps` in `~/.termux/termux.properties` and requires confirmation. Consider its security implications before enabling it.

The JDK resolver reports the detected Gradle/AGP version, detection source and confidence, and explains why a candidate JDK is accepted or rejected. If AGP is newer than or ambiguous against the supported compatibility table, automatic JDK selection and installation are paused. Verify the official Android Gradle Plugin, Gradle wrapper and JDK compatibility requirements, then choose a JDK manually; Studio labels that choice as an override with AGP compatibility still unverified. Static pre-build module/application-ID values are estimates, not substitutes for the metadata in a produced APK/AAB.


### Build history

Studio keeps the latest 60 local and GitHub build records across server restarts. Each record includes project, branch, commit, mode, status, duration and available log/artifact metadata.

For local builds, use **Download** beside a listed APK/AAB to retrieve the artifact from its recorded worktree. The server revalidates the canonical path before serving it. An APK symlink is accepted only when its resolved target remains inside the selected build worktree; links escaping the worktree are rejected. For GitHub builds, use **Open GitHub Actions run** to visit the exact run matched to that dispatch; remote artifacts remain on GitHub.

Use the header **Refresh workspace** control to reload the selected project state, active build status and recent build history. It does not fetch remote branches or check DevConsole source updates. Use **Fetch branches** for remote Git changes and **Check** in the DevConsole update panel for source updates. Use **Refresh** on the Recent builds page to reload records. **Download diagnostics** exports a ZIP containing the dashboard lifecycle journal and supervisor state, server/runtime/fault logs, browser connection and JavaScript diagnostics, recent build-job logs, CLI Gradle logs and bounded job metadata. The browser keeps a small per-tab event queue while the dashboard is unreachable and uploads it after reconnection. **Clear history** removes saved build records and their matching DevConsole job logs; it does not delete APK/AAB outputs in worktrees or Downloads. Logs for non-build DevConsole operations are preserved. History keeps the 60 most recent builds independently of other operation records.

The default private log directory is `~/.local/state/android-devconsole/logs/` (or the configured XDG/DevConsole state directory). It includes `dashboard-lifecycle.log`, `dashboard-supervisor.log`, `dashboard-server.log`, `dashboard-runtime.log`, `dashboard-faults.log`, `dashboard-client.log`, per-job `dashboard-<id>.log` files and timestamped CLI Gradle logs. The supervisor state is stored one level above in `dashboard-supervisor-state.json`. Logs and state are kept in Termux-private storage. The diagnostics ZIP does not intentionally include keystore bytes or signing passwords, but Gradle logs can contain local paths, project names and command output; review the archive before sharing it.

### Dashboard lifecycle monitoring

After the first upgrade that adds the supervisor, finish active builds. If the launcher says `dashboard_supervisor.py` is missing, update the DevConsole source checkout and run `bash install.sh` once; an older updater may not install this new helper file. Then run `android-devconsole --web-stop` and `android-devconsole --web` once to switch the existing server to supervised startup. Future self-updates keep the process under the supervisor. The dashboard then runs under a lightweight local supervisor. It writes a heartbeat and process snapshot every five seconds, checks the loopback health endpoint, records server exit codes and terminating signals, and requests an all-thread Python stack snapshot if the server remains alive but stops answering health checks and confirms that its snapshot signal handler is ready. The lifecycle journal is append-only JSON Lines and records startup, health degradation/recovery, requested shutdown, server exit and recovery of an unfinished previous session. It does not automatically restart a failed server, because a restart must not silently interrupt an active Gradle build.

Use **Workspace tools → Recent builds → Download diagnostics** after reopening the dashboard to export this evidence. The key files are `logs/dashboard-lifecycle.log`, `logs/dashboard-supervisor.log`, `logs/dashboard-server.log`, `logs/dashboard-runtime.log`, `logs/dashboard-faults.log` and `dashboard-supervisor-state.json`. If Android kills the entire Termux process group, no process inside that group can write a final event; the next launch records the stale heartbeat and the fact that the previous processes disappeared without a shutdown record. Android may not expose enough information to distinguish a memory kill from a force-stop, so inspect Android system diagnostics as well when available.

### Backup & Restore

Use **Workspace tools → Backup & Restore** to manually create an encrypted snapshot before uninstalling Termux.

- **Create local backup** writes a GPG AES-256 encrypted archive and SHA-256 checksum under `~/storage/shared/TermuxPortable/` by default. In the dashboard you can use **Browse** to choose another folder in Android shared storage, or enter a new path. GitHub backup saves its local encrypted copy in the same selected folder. Paths outside shared storage, including Termux private app data, are rejected. Run `termux-setup-storage` once and grant permission before the first backup.
- **Back up to private GitHub** creates the same local encrypted snapshot, verifies or creates a private repository (default `<your-login>/termux-devconsole-backups`) and uploads the encrypted archive and checksum as a Release. It refuses to upload to a public repository.
- Both buttons are manual only. There are no scheduled or automatic backups. The same archive remains on the phone after a GitHub upload.
- During a queued/running backup or restore, the operation dock provides **Cancel** for that exact job. Confirm the request; the dock reports **Stopping…** until the process exits. If the dock is minimized, tap its progress bubble to expand it and reveal Cancel.
- Backup cancellation removes incomplete local archive output; a GitHub Release already accepted remotely may remain. Restore cancellation lets the transactional file-restore journal roll back if live-file application is underway. After the file transaction commits, later package/installer/doctor side effects are post-commit and cannot be globally undone.
- Snapshots include projects and Git history, Termux home/configuration, manual package inventory, GitHub CLI credentials, SSH keys and local signing keystores. Generated build outputs, Gradle caches, node_modules and other caches are excluded.
- The passphrase must be at least 12 characters and is never stored. Losing it makes the backup unrecoverable.

To restore the newest snapshot from the default folder, run `android-devconsole restore local`. To restore the newest snapshot from a custom folder, pass that folder to the same command, for example `android-devconsole restore local "$HOME/storage/shared/Documents/TermuxBackups"`. The dashboard accepts either a folder or a full archive path in **Local snapshot file or folder** and can browse shared-storage folders. To restore the newest private GitHub Release, run `android-devconsole restore github`. Both restore routes validate the SHA-256 checksum and GPG authentication before writing data. Files at matching paths are replaced; unrelated files remain. Packages are reinstalled from currently available repositories, so exact historical package versions are not pinned.

For a normal fresh reinstall, the chosen backup folder also contains a standalone copy of the restore utility and a recovery note with its exact path. Reinstall Termux, run `termux-setup-storage`, install `python` and `gnupg`, then run the restore command shown in that note. With the default folder, the command is `python "$HOME/storage/shared/TermuxPortable/termux_backup.py" restore local`. You do not need the cached page, a DevConsole clone, or GitHub login to restore the local snapshot. After recovery, the script reruns the installer from your restored DevConsole checkout. If the local phone copy is lost and only GitHub remains, install `gh`, authenticate again, then clone/install DevConsole and run `android-devconsole restore github`. See [the full recovery guide](TERMUX-BACKUP-RESTORE.md) for details.

### Advanced settings

Most builds do not require this page. It contains the global project-job concurrency control plus optional GitHub signing-secret and SSH/remote-connectivity actions.

- **Parallel project jobs** sets the maximum number of distinct project jobs DevConsole may run at once. The default is 5; choose any whole number from 1 to 10. The preference is saved locally in the private DevConsole state directory and applies across browser tabs. Each project remains limited to one active operation. Reducing the limit never cancels existing jobs; it only blocks new jobs until the active count drops below the new limit.

- **Upload signing secrets** requires a locally validated keystore and authenticated GitHub CLI. Secret values are sent to GitHub through standard input; they are not written to the profile or log.
- **Test GitHub SSH** checks the dedicated DevConsole SSH key.
- **Change source remote to SSH** changes the selected project's remote URL only after confirmation. It does not move or rewrite commits.
- **Check release workflow** asks GitHub CLI for recent release workflow status.

Generating the dedicated SSH key itself is available from `android-devconsole --terminal`; only add the public key (`.pub`) to GitHub.

## 5. Appearance and Studio updates

The Appearance selector in the top bar supports **System**, **Light** and **Dark**. The selected preference is saved in the browser on that device. System follows the Android/browser appearance preference. The glass surfaces use layered fills, inner rim highlights and restrained elevation; smaller screens use less blur to avoid unnecessary GPU work. Workflow and workspace-tool views animate into place, while cards, selectors and dialogs use short, consistent motion and controls give pressed, hover and keyboard-focus feedback. The build activity rail moves indeterminately while a build is queued/running and settles into a terminal state when the job completes; it does not imply a numeric percentage. The interface honours Android/browser reduced-motion preferences.

The **Studio updates** strip at the top of the dashboard has its own DevConsole source-branch selector. It defaults to the installed source branch. Choose another branch, tap **Check**, review the target commit, then tap **Switch &amp; update** and confirm. This is separate from Step 2, which chooses a branch of the Android project being built. Switching updates only the DevConsole CLI/dashboard runtime—not your Android project checkout, project branches, build worktrees, profiles, signing material or build outputs. The updater rechecks the selected commit before download and rolls back installed files if replacement fails.

Because the DevConsole source repository is private, branch discovery and updates require GitHub CLI (`gh`) to be installed and authenticated in Termux. Authenticate once with `gh auth login`; the active account must have read access to `kullurumanoj/Android-Termux-DevConsole`. After authentication, you can switch source branches entirely in the dashboard without using Termux commands. The updater reads the credential from `gh` server-side, keeps it in process memory, and never exposes it to the browser. If branch discovery reports 401/403/404, refresh authentication with `gh auth status` and `gh auth login` in Termux.

## 6. Offline recovery

The service worker caches a small offline recovery page, the web-app manifest and the app icon. It does not cache API responses, job status, logs, profile data or the full dashboard for offline operation.

The cached recovery page is deliberately different from the live dashboard: it shows a prominent red/orange **OFFLINE · DEVCONSOLE UNAVAILABLE** banner and opens the **Termux reinstall recovery** guide by default. When Termux has already been reinstalled, the first section gives the exact shared-storage permission and `restore.sh` command, using the backup folder saved by Studio when browser storage is available. It explains how to choose a dated snapshot, enter the original encryption passphrase, review the restore report, reopen Termux and troubleshoot older backups or package-mirror failures. A separate pre-uninstall section explains how to create a full backup from **Workspace tools → Backup & Restore** and verify every checksum plus the three portable recovery files. The page also retains a **Start DevConsole** command and branch-aware source-recovery steps. Its copy buttons copy individual commands; when the browser clipboard is unavailable, the command remains visible for manual selection. The page cannot inspect Android storage, run Termux commands or start Termux itself, and it does not show cached build logs, profile data or job status.

During a dashboard outage, the supervisor retains server health, process-exit and last-heartbeat evidence independently of the browser. Studio also records browser disconnect/reconnect events locally and uploads them when the server returns. Build output is written to the job's private log file independently of the browser progress reader, so closing the tab or losing the dashboard connection does not close Gradle's output pipe. If the server process itself is restarted, active jobs are marked **Interrupted** rather than assumed to still be running; their saved output remains available in Build history and the diagnostics ZIP.

If the dashboard server is stopped, open Termux and run:

```bash
android-devconsole --web
```

The offline page cannot start Termux or wake the local server automatically. To stop a running dashboard intentionally, run:

```bash
android-devconsole --web-stop
```

## 7. Legacy terminal commands

The mobile dashboard is the primary interface. The legacy menu remains available for profile creation and SSH key setup:

| Command | Purpose |
|---|---|
| `android-devconsole` | Open the mobile dashboard |
| `android-devconsole --web` | Start/open the mobile dashboard explicitly |
| `android-devconsole --web-stop` | Stop the dashboard server |
| `android-devconsole --terminal` | Open the legacy terminal menu |
| `android-devconsole --help` | Show command usage |
| `android-devconsole --self-check` | Check basic Bash and Git availability |

## 8. Troubleshooting

- **A GitHub repository is missing from import:** confirm `gh auth status` in Termux, then use **Refresh**. The dashboard lists personal repositories visible to that authenticated GitHub account.
- **Import says the destination already exists:** DevConsole leaves the folder untouched. Inspect `~/AndroidProjects/<repository-name>` and move or rename it yourself before retrying.
- **A repository is not detected as an Android project:** it must contain a standard Gradle wrapper and Android application module, or a supported archive-backed `build.sh` layout.
- **The branch is missing:** tap **Fetch branches** while online; the list is based on cached local/remote-tracking refs.
- **Sync does not advance:** inspect the worktree status and commit shown on Step 3. Studio intentionally preserves dirty worktrees rather than resetting them.
- **Local Offline build fails resolving dependencies:** switch to Local Online once to download required dependencies, then retry offline.
- **Local build cannot start:** check Java and the Gradle wrapper in Pre-build checks and confirm the project has a working `gradlew`.
- **Release build is disabled:** configure and validate the existing production keystore, then enable Local Termux signing. For remote release signing, choose GitHub Actions and the configured release ref/workflow.
- **APK does not appear in Downloads:** run `termux-setup-storage` in Termux, grant the permission and tap Recheck. Use the Result screen's Copy action to retry.
- **Android does not open the installer:** open Downloads and tap the APK directly. Review Android's Install unknown apps permission for the app opening it.
- **An operation is already running:** wait for it to reach a terminal state or inspect the existing job. The server deliberately rejects overlapping operations.
- **The dashboard is offline/stopped:** reopen Termux and run `android-devconsole --web`. Then open **Recent builds → Download diagnostics** and inspect the lifecycle journal and supervisor state; the offline page cannot wake Termux itself.

## 9. Safety boundaries

DevConsole binds to loopback only and exposes a fixed action allowlist rather than arbitrary shell execution. Passwords are requested only when needed and are not saved. The manager does not force-push, reset or clean managed checkouts, merge application branches, uninstall apps or bypass Android's package installer.

Before describing a release as device-verified, complete the [Android device acceptance checklist](DEVICE-ACCEPTANCE.md), including TalkBack, device scaling/orientation, Termux, Downloads and APK installer hand-off.
