# Android Termux DevConsole

A reusable, local-first Termux dashboard for Android/Gradle projects. It manages multiple repositories through local profiles and supports isolated Git worktrees, Debug/Release builds, signing-mode selection, APK installer hand-off, and optional GitHub SSH setup. The primary interface is a touch-friendly mobile browser dashboard, with layout and runtime split into web/index.html, web/studio.css and web/studio.js; a legacy terminal menu remains available for advanced setup.

## Source repository

Canonical repository: <https://github.com/kullurumanoj/Android-Termux-DevConsole> (default branch: `main`). This repository is private.

Authenticate once in Termux, then clone and install:

```bash
pkg install git gh
gh auth login --hostname github.com --git-protocol https --web
gh auth setup-git
gh repo clone kullurumanoj/Android-Termux-DevConsole
cd Android-Termux-DevConsole
bash install.sh
# Later source-checkout updates
git pull --ff-only origin main
```

The `profiles/localvault.example.conf` file is an example **consumer profile** for `kullurumanoj/LocalVault`; its `GITHUB_REPO` must remain `kullurumanoj/LocalVault` because it controls LocalVault's release workflow, not this DevConsole repository. Add other application profiles locally rather than committing machine-specific paths or signing details.

## Why this is a separate project

The console is generic tooling; individual Android apps are profiles. One install can manage LocalVault and other Android repositories without copying scripts into each app repository.

### Project profile management

Use **Import from GitHub** to add a repository as a DevConsole project profile. Open **Project actions → Remove project** to unregister a selected profile when you no longer want it in the console. Action menus close after an action, an outside tap or Escape; expandable help and technical disclosures remain open until you close them. Action menus close after an action, an outside tap or Escape; expandable help and technical disclosures remain open until you close them. Removal is confirmed and blocked while that project has a queued or running operation or while shared Termux maintenance is active. It deletes only the DevConsole project profile and its per-project signing-settings record; it does not delete the source checkout, build worktree, APK/AAB outputs, build history or actual keystore file. The remaining profiles stay available, and the active profile pointer moves to another project when necessary. The launcher checks the running server's API capabilities before reusing it; after upgrading an already-running installation, wait for active jobs to finish, then run `android-devconsole --web-stop` followed by `android-devconsole --web` to load the new server safely.

### Project-aware JDK selection

Local builds use **Auto** JDK selection for every project by default. Before Gradle starts, DevConsole reads that project's Gradle Wrapper version, detects its Android Gradle Plugin version and checks the JDK runtime range supported by the wrapper. It selects the newest compatible JDK that passes executable `java`, `javac`, compile/run and (when present) `jlink` checks. A broken JDK is skipped, even when `java -version` alone appears to work.

The JDK selection is stored per project profile, not globally. Use **Step 4 → Java version → Choose a version manually** only when a project needs a specific installed JDK; DevConsole only allows a healthy JDK that is compatible with that project. Existing profiles default to Auto. The original Termux `JAVA_HOME` is not blindly reused, and the dashboard resolves JDK afresh for every local Debug, Validate and Release build.

Gradle runtime JDK, Java compilation toolchains and Kotlin bytecode targets are treated separately. A declared Java toolchain is reported independently; a Kotlin `jvmTarget` is a bytecode setting and does not force the JVM that starts Gradle. GitHub Actions builds continue to use the JDK configured by the selected workflow.

When the installed JDK helper is missing or has an older API than the dashboard requires, DevConsole restores it atomically from the source checkout recorded by the installer. The helper carries an explicit API version, so an older copy cannot be mistaken for a usable one. The self-updater also includes this helper in every update, preventing the dashboard and its runtime tools from drifting out of sync.

If no compatible JDK or declared Java toolchain is installed, Step 4 offers **Install compatible JDK**. After explicit confirmation, DevConsole refreshes Termux package indexes, discovers the OpenJDK packages available in the configured repositories, and installs only versions compatible with the project's Gradle runtime and declared Java toolchains. A pinned Gradle daemon JVM is respected. This does not run `pkg upgrade`, change project Gradle/AGP versions, or modify project source files. Package installation requires network access and is serialized against other DevConsole operations because Termux packages are shared across all projects.
If Termux only exposes the TUR `tur-on-device` repository component, it will not see packages in TUR's main `tur` component (including the current `openjdk-26` package). When the installer reports that the only installed OpenJDK failed its compiler health check, inspect `$PREFIX/etc/apt/sources.list.d/tur.list`. The standard TUR source is:

```bash
deb https://tur.kcubeterm.com tur-packages tur tur-on-device tur-continuous
```

To restore the standard repository configuration, run `pkg install tur-repo`, then `pkg reinstall tur-repo`, followed by `pkg update` and `pkg search openjdk`. Back up a customised `tur.list` before reinstalling the repository package. DevConsole detects this missing component and reports the recovery commands instead of repeatedly requesting an already-installed, unhealthy JDK package.

### Run multiple projects at once

Open the DevConsole dashboard in separate browser tabs. Choose a different project profile in each tab; each tab remembers its own project selection, navigation screen and build run. Minimize and reopen the same tab to return to the screen you left: a Build tab reconnects to its exact run ID, while a Home tab stays on Home and monitors its build without being redirected. A newly opened or duplicated tab starts independently and does not inherit another tab's screen or run. DevConsole starts with **five simultaneous project jobs** enabled by default. Configure the limit from 1 to 10 in **Workspace tools → Advanced settings**; one active operation per project is always enforced. DevConsole serializes operations for the same project so that two builds cannot race over one build worktree. The CLI workers are pinned to the selected profile and do not change the terminal's global active project.

## Requirements

- Termux with Bash, Git, Python 3, `coreutils` and `findutils`; the installer offers to install missing required packages
- Optional integrations: OpenSSH for SSH-based remotes/key setup, and `termux-tools` for direct APK hand-off to Android. Neither is required for the dashboard, local/GitHub builds, or APK export to Downloads.
- A project-compatible OpenJDK/JDK for local Gradle builds; `keytool` is used for local Release signing
- `dialog` is optional and retained for the legacy terminal menu
- An existing local Git checkout and Android Gradle wrapper for each project
- For local signing: a JDK with `keytool`
- GitHub CLI (`gh`), authenticated with read access to this private DevConsole repository; the Studio self-updater uses the existing CLI login
- Optional GnuPG (`gnupg`) for encrypted Termux backup and restore (`pkg install gnupg`); GitHub backup also requires authenticated `gh`
- For GitHub Actions signing/dispatch: the same CLI account additionally needs permission to manage environment secrets and run workflows
- Optional Termux:Widget add-on for a home-screen shortcut; optional Termux:API for clipboard integration

Install Termux add-ons from the same distribution source/signature as the main Termux app. Install the updater/Actions CLI with `pkg install gh`; install a Termux OpenJDK package that provides `keytool` for local signing. Install `openssh` only when using SSH remotes or the dedicated SSH-key setup, and `termux-tools` only when you want DevConsole to open an APK directly in Android's Package Installer. APK builds and Downloads export do not depend on either optional package.

## Install and launch the mobile dashboard

```bash
cd Android-Termux-DevConsole
bash install.sh
```

For an end-to-end walkthrough of every screen, local and GitHub build modes, Release signing, APK hand-off, history and troubleshooting, open **Workspace tools → How to use Studio** in the dashboard or read the [detailed Studio usage guide](docs/USAGE-GUIDE.md). Maintainers can use the [documentation index](docs/DOCUMENTATION-INDEX.md) to find every maintained guide, in-dashboard help surface, offline recovery page and test reference.

Run `android-devconsole` or `android-devconsole --web`. DevConsole opens a touch-friendly mobile dashboard in your Android browser. The dashboard is served by Python's standard library on `127.0.0.1:8765` only; it is not reachable from other devices on your Wi-Fi or from the internet.

### Encrypted Termux backup and restore

Open **Workspace tools → Backup & Restore** to manually create an encrypted local snapshot or upload the encrypted archive as a Release asset in a dedicated private GitHub repository. The Create Snapshot section lets you browse Android shared-storage folders or enter a custom folder path. Blank keeps the default `~/storage/shared/TermuxPortable`; custom locations must remain inside Android shared storage, never Termux private app data. GitHub backup stores its local encrypted copy in the same selected folder. Full backup is the default: projects/configuration/credentials, the complete installed Android SDK under `$PREFIX/opt/android-sdk` (including custom ARM64 tools and preserved original binaries), verified Gradle distribution ZIPs and extracted installations, package inventory and the selected JDK configuration are included. Disposable Gradle dependency caches, daemon state, build outputs and temporary files remain excluded. DevConsole estimates the backup size and checks free space before starting. Restore stages and validates the SDK before replacing an existing copy, rebases Termux PREFIX paths, installs Termux-native ARM64 replacements for incompatible SDK AAPT2/AIDL/zipalign executables, recovers the DevConsole source checkout from its saved branch when needed, reinstalls the launcher/dashboard, and runs the toolchain doctor. A valid saved GitHub CLI login is reused to clone the private DevConsole repository; when authentication is unavailable, the restore output gives the exact recovery steps. The Termux app/add-on APKs, Android Studio and other Android applications are outside the archive.

Snapshots use GPG AES-256 and a SHA-256 checksum. GitHub uploads are refused unless the destination repository is confirmed private. Keep the encryption passphrase safe and separate: it is not stored or recoverable.

For the complete archive contents, limitations, portable restore sequence and verification procedure, see [Encrypted Termux backup and restore](docs/TERMUX-BACKUP-RESTORE.md). Each new full backup copies a standalone Python restore utility, a self-bootstrapping `restore.sh`, and a `RESTORE-AFTER-TERMUX-REINSTALL.txt` note beside the encrypted archive in Android shared storage.

After reinstalling Termux from the same trusted distribution source/signing identity, open it once, then run:

```bash
termux-setup-storage
bash "$HOME/storage/shared/TermuxPortable/restore.sh"
```

Replace `TermuxPortable` with the folder you selected when creating the backup. The bootstrap installs Python and GnuPG only when missing; it does not run a full `pkg upgrade`. It then opens the local snapshot chooser and asks for the original backup passphrase. You do not need to clone DevConsole or authenticate GitHub before starting this local restore. After files and packages are restored, the helper repairs Android SDK ARM64 tools, attempts to reinstall DevConsole from the saved source branch, and runs the toolchain doctor.

For an older backup without `restore.sh`, use the saved Python helper after installing its prerequisites:

```bash
pkg update -y
pkg upgrade -y
pkg install -y python gnupg
python "$HOME/storage/shared/TermuxPortable/termux_backup.py" restore local "$HOME/storage/shared/TermuxPortable"
```

The cached recovery page shows the immediate restore command first, a pre-uninstall full-backup checklist, checksum/helper verification and troubleshooting. GitHub-only recovery after the shared-storage copy is lost still requires `gh auth login` before running `android-devconsole restore github`.

### Resilient Gradle distribution downloads

For projects whose `gradle-wrapper.properties` points to the official Gradle distribution hosts (`services.gradle.org` or `downloads.gradle.org`), DevConsole prepares and verifies the exact distribution before starting the build. This avoids making every project depend on a fresh Gradle Wrapper download.

- **One shared cache:** verified ZIPs and extracted Gradle installations are reused by every configured project. By default the cache is `~/.local/state/android-devconsole/gradle-distributions`; set `ANDROID_DEVCONSOLE_STATE_ROOT` to move it. Cached versions are retained and are never automatically pruned.
- **Resume and fail over:** incomplete downloads are kept as `.part` files and resumed with HTTP Range requests when supported. The manager retries transient failures and switches between the two official Gradle endpoints.
- **SHA-256 required:** a project's `distributionSha256Sum` is authoritative when present. Otherwise DevConsole obtains the matching official `.sha256` checksum. It verifies the complete ZIP before caching or extracting it; an unverified archive is never executed.
- **Offline builds:** DevConsole reuses an installed Gradle Wrapper distribution from `GRADLE_USER_HOME` or a previously verified DevConsole cache. Offline mode makes no distribution network request. When neither cache contains the exact required version, it stops before running build tasks and explains that an online build is needed once.
- **Version and project files stay unchanged:** the exact version and edition in `distributionUrl` are used. DevConsole does not rewrite `gradle-wrapper.properties`, `gradlew`, the wrapper JAR or Android project files. Non-official/custom distribution URLs continue through the project's own wrapper.
- **Clear failure stage:** distribution download/checksum/extraction errors are reported separately from Gradle build or compiler failures. Both retain the full build log.

The cache is shared across projects, so the first online build for a Gradle version populates it and later projects can reuse it without downloading the same distribution again.

**Upgrading an existing DevConsole installation to this change:** older Studio self-updaters do not yet know about the Gradle distribution helper. From the existing DevConsole source checkout, update the canonical `main` branch and run the installer once:

```bash
git switch main
git pull --ff-only origin main
bash install.sh
android-devconsole --web-stop
android-devconsole --web
``

The installer deploys the helper alongside the CLI and web runtime. Future Studio self-updates validate and deploy the helper automatically.

## Local verification (GitHub Actions disabled)

Run all repository checks directly in Termux:

```bash
cd ~/Android-Termux-DevConsole
bash tools/devconsole-local-checks.sh
```

The script runs shell/Python and JavaScript syntax checks, installer and signing safety (including new-key creation, explicit replacement and Android shared-storage export), Gradle distribution/network handling, Termux device setup, dashboard API/concurrency and key-operation confirmation, supervised dashboard lifecycle/exit recovery, project import, updater, GitHub run correlation, job history and the mobile/desktop Chromium browser suite when Playwright and Chromium are installed. Missing optional tools are reported as skips rather than downloaded automatically.

GitHub Actions usage is paused because the repository owner's Actions quota is exhausted. The former test workflow is archived at `.github/workflows/tests.yml.disabled` and is not an active workflow. Do not dispatch, rerun, monitor or otherwise use GitHub Actions for this repository or for agent-operated build, test, signing or release work. Do not restore or create Actions triggers unless the repository owner explicitly changes this policy. Run the local verification script above and review its output instead.

### Dashboard lifecycle monitoring

The dashboard starts under a local process supervisor. The supervisor records a five-second heartbeat, process/memory snapshots, HTTP health failures and recovery, server exit codes and terminating signals. If the server process stays alive but stops responding, the supervisor requests a Python all-thread stack snapshot only when the server confirms that its signal handler registered successfully. It does not restart a failed worker automatically, to avoid interrupting a running Gradle build.
For the first upgrade that introduces supervision, finish active builds. If the launcher reports that `dashboard_supervisor.py` is missing (an older updater may not know about this new file), update the local DevConsole source checkout and run `bash install.sh` once. Then run `android-devconsole --web-stop` followed by `android-devconsole --web` to replace the unsupervised server with a supervised one; future self-updates keep running under the supervisor.

Lifecycle evidence is stored privately under `~/.local/state/android-devconsole/` (or the configured state directory): `dashboard-supervisor-state.json` plus `logs/dashboard-lifecycle.log`, `logs/dashboard-supervisor.log`, `logs/dashboard-server.log`, `logs/dashboard-runtime.log` and `logs/dashboard-faults.log`. The **Download diagnostics** ZIP includes this evidence. If Android force-stops the entire Termux process group, no in-process tool can record a final event; the next launch records the last heartbeat and unclean disappearance. Android may not expose enough evidence to say whether that was a memory kill or a user force-stop.

To stop its background server:

```bash
android-devconsole --web-stop
```

## Update DevConsole itself

The **Studio updates** bar appears on the first Project page of the five-step workflow. It lets you select the DevConsole source branch, check its latest commit, and switch branches with **Switch & update**; it stays out of the way on the other workflow steps and Workspace tools. It defaults to the branch already installed. This is separate from Step 2, which selects a branch of the Android project being built. Because the DevConsole source repository is private, branch discovery and updates need an authenticated GitHub CLI (`gh`) session. Sign in once in Termux with `gh auth login`; after that, source branch switching happens in the dashboard without Git commands. The server reads the existing CLI credential for each request, keeps it in process memory, never sends it to browser code, and strips it from cross-host archive redirects.

The updater downloads the selected source commit, validates the CLI and Python files, then replaces only the DevConsole CLI and dashboard runtime files. It restarts the local dashboard to load the new server code. Project repositories, Git branches, profiles, signing settings, keystores and build outputs are not changed. If a private-repository check reports 401/403/404, run `gh auth status` in Termux and then `gh auth login` if needed; confirm the active account can read `kullurumanoj/Android-Termux-DevConsole`. If GitHub cannot be reached, the installed dashboard remains usable.

When an installation identifies itself as **DevConsole Studio** but the selected source commit does not contain the Studio UI, both the browser updater and installer refuse the downgrade before replacing installed runtime files. This protects a newer local Studio build while its source is reconciled to the GitHub development branch.

For an existing Studio installation, open the dashboard and tap **Check**, then **Update** to install the selected source commit. To switch the DevConsole source branch, choose it in the Studio updates bar and tap **Switch & update**. An installation that predates the Studio updater itself still needs the one-time installer bootstrap described above.

The former `dialog` terminal menu remains available with `android-devconsole --terminal`. The Termux:Widget shortcut now opens the browser dashboard.

## LocalVault profile

The installer creates `~/.config/android-devconsole/profiles/localvault.conf` from the example only when one does not already exist. Existing profiles are preserved. It also installs the offline recovery page and service worker. After one successful dashboard visit, if the server is stopped, open Termux and run:

```bash
android-devconsole --web
```

If the command is missing, update and reinstall from the existing checkout:

```bash
cd ~/Android-Termux-DevConsole
git switch main
git pull --ff-only origin main
bash install.sh
android-devconsole --web
```

Review these settings:

- `PROJECT_DIR`: existing LocalVault checkout (default `~/LocalVault`)
- `TARGET_BRANCH`: `main` (LocalVault's canonical integration/release branch; choose a feature branch only for intentional branch testing)
- `BUILD_WORKTREE_DIR`: separate worktree (default `~/LocalVault-termux-devconsole`)
- Debug and Release Gradle tasks, APK/AAB paths and Android package ID
- `GITHUB_REPO`, signing environment, workflow filename and release ref

Older profiles continue to work with safe defaults. The profile fetches the selected remote branch and creates or fast-forwards a separate worktree. It never switches, resets, cleans or overwrites the original checkout. The branch picker sorts branches by the most recent commit date (newest first), and shows that date beside each branch name.

The Step 1 **Device readiness** card checks the local Termux tools, Termux file-sharing preference and shared Android Downloads access. To enable APK exports, open the Termux app itself (not Chrome), run `termux-setup-storage` once and grant Android's shared-storage permission. Return to Studio and tap **Recheck**. DevConsole never requests this permission silently.

After a successful local Debug or Release build, Studio automatically copies the APK to `~/storage/downloads` when that folder is writable. The copy is named with the Gradle project's version name appended before `.apk`, for example `app-release-<version>.apk`. The source build artifact is left unchanged; rebuilding the same app version replaces the existing versioned copy. The Result screen also offers **Copy Debug to Downloads** and **Copy Release to Downloads** to retry or export an existing artifact. If storage access is not ready, the build still succeeds and the Result log explains how to enable it.

The **Enable APK hand-off** control is a separate optional integration. It updates `~/.termux/termux.properties` only after your confirmation and applies it using `termux-reload-settings` when available. This preference persists, but has security implications: Termux warns that external apps also granted its separate `RUN_COMMAND` permission can execute commands inside the Termux environment.

Android's separate **Install unknown apps** approval cannot be granted by a shell script or browser dashboard. When Android blocks an APK installation, use the Settings button in the system prompt to allow installs from the app that opens the downloaded APK. Android still requires you to confirm each installation.

## Release signing: choose one of three modes

Use the **Release signing** section in the mobile dashboard. The selection is stored per project profile under `~/.config/android-devconsole/signing/`, not in the app repository.

### 1. Local Termux keystore

1. If the file is in Android Downloads, run `termux-setup-storage` once and grant access. Select it from `~/storage/downloads/your-key.jks`; DevConsole validates it, then copies it into its private Termux app-storage folder. Do not keep the production keystore in the Git checkout or shared Downloads folder long-term.
2. Expand **Configure local keystore** in the dashboard. Enter its path, alias and keystore password. `keytool` validates the file/password/alias.
3. Choose **Local Termux keystore** in the signing-mode selector and save it.
4. Tap **Build Release**. A masked dialog prompts for the keystore password and private-key password each time, then passes them to Gradle as environment variables for that build only.

Only the keystore path and alias are saved locally. Passwords are never saved in a profile, state file, shell command line, or DevConsole log. The signing state directory is private (`700`) and its generated state files are (`600`). The target project's Gradle signing configuration must use the matching environment variable names from its profile.

For LocalVault, the default mapping matches its existing build configuration:

| Purpose | Environment variable |
|---|---|
| Keystore path | `LOCALVAULT_KEYSTORE_PATH` |
| Keystore password | `LOCALVAULT_KEYSTORE_PASSWORD` |
| Key alias | `LOCALVAULT_KEY_ALIAS` |
| Private-key password | `LOCALVAULT_KEY_PASSWORD` |

### 2. GitHub Actions signing

This mode uploads the same locally validated keystore and its associated values directly to GitHub **environment secrets**, then dispatches the configured workflow. No secret value is written into the local profile or log.

1. Ensure `gh` is installed and authenticated (`gh auth login`).
2. In the repository profile, set `GITHUB_REPO` (owner/repository), `GITHUB_SIGNING_ENVIRONMENT`, `GITHUB_RELEASE_WORKFLOW` and `GITHUB_RELEASE_REF`.
3. Create the named GitHub environment under **Settings → Environments** if it does not already exist. The target workflow must declare `workflow_dispatch`, reference that same GitHub environment, and use the configured secret names. For LocalVault the defaults are:
   - Environment: `production-release`
   - Workflow: `release-signed.yml`
   - Ref: `main`
   - Secrets: `LOCALVAULT_KEYSTORE_BASE64`, `LOCALVAULT_KEYSTORE_PASSWORD`, `LOCALVAULT_KEY_ALIAS`, `LOCALVAULT_KEY_PASSWORD`
4. First configure and validate the local keystore (step 1–2 above).
5. Expand **Upload signing secrets to GitHub** in the dashboard. Confirm the repository/environment, then enter the keystore password, alias and private-key password in password fields.
6. Choose **GitHub Actions** as the signing mode and tap **Build Release**. DevConsole dispatches the workflow and displays its Actions URL in the activity panel. The dispatch confirmation means GitHub accepted the request; it does not mean the build or signing succeeded. Check the workflow run's final result and release artifacts in GitHub.

The keystore is Base64-encoded only for transport; Base64 is not encryption. GitHub CLI sends it as a secret over the authenticated connection. DevConsole refuses this convenience flow when the encoded keystore exceeds GitHub's 48 KB secret limit. For larger keystores, use a dedicated secrets manager or GitHub's documented encrypted-file pattern. Never commit a plaintext keystore or password.

GitHub mode runs the workflow on the configured remote ref; it does not build from the local uncommitted worktree. The workflow itself must enforce the production branch/release policy. For the LocalVault release workflow, keep `GITHUB_RELEASE_REF="main"` when production signing is restricted to `main`.

### 3. Unsigned Release

Unsigned is the default. It runs the configured Release Gradle tasks locally after removing the mapped signing variables from the Gradle process environment. Use it for testing packaging without production signing credentials. It cannot override a project's own hard-coded signing setup or differently named environment variables.

### Switching modes

The mode is per profile, so LocalVault can use GitHub Actions while another app uses local signing or unsigned builds. Changing a mode does not copy, rotate, delete or replace the keystore. Use the same production keystore/certificate for every release channel that must support in-place Android updates.

## Import Android projects from GitHub

On the dashboard's **Project** screen, choose **Import from GitHub**. DevConsole uses the authenticated GitHub CLI session (`gh`) to list your personal repositories, including private repositories. Choose a repository to clone it into `~/AndroidProjects/`, detect its Android Gradle project, create a separate profile and select that profile automatically. Search and refresh are available in the dashboard; there is no need to open the legacy terminal menu or manually enter Gradle tasks, APK paths, package IDs or GitHub repository names.

For the first upgrade from an older Studio installation, update the source checkout and run the full installer once so the new importer module is installed alongside the server and dashboard. From the existing source checkout (normally `~/Android-Termux-DevConsole`):

```bash
git pull --ff-only origin main
bash install.sh
```

After this bootstrap, normal DevConsole updates include the importer module.

For first-time GitHub access, install and authenticate GitHub CLI in Termux:

```bash
pkg install gh
gh auth login
```

The importer never overwrites an existing local destination or profile. If `~/AndroidProjects/<repository-name>` already exists, it stops and tells you which path conflicts. Each imported project receives its own source checkout, build-worktree path and profile under `~/.config/android-devconsole/profiles/`. Existing LocalVault and other profiles/checkouts are preserved.

The importer detects standard Gradle wrapper projects and Android application modules. It also supports archive-backed repositories with a root `build.sh` that declares its nested Gradle source directory; the preparation helper runs only in the isolated build worktree, and Gradle builds run from that nested directory. The PodLink source archive is checksum-verified by its own `build.sh` before extraction.

The legacy terminal menu remains available for advanced/manual profile creation and SSH key setup. Profiles are shell assignment files sourced by Bash, so only use profile files you created or trust.

Example:

```bash
PROFILE_NAME="Example App"
PROJECT_DIR="$HOME/ExampleApp"
GITHUB_REPO="owner/ExampleApp"
REMOTE_NAME="origin"
TARGET_BRANCH="main"
BUILD_WORKTREE_DIR="$HOME/ExampleApp-devconsole"
GRADLE_BUILD_TASKS="assembleDebug"
GRADLE_RELEASE_TASKS="assembleRelease bundleRelease"
GRADLE_VALIDATE_TASKS="testDebugUnitTest lintDebug assembleDebug"
GRADLE_ARGS="--no-daemon"
APK_RELATIVE_PATH="app/build/outputs/apk/debug/app-debug.apk"
RELEASE_APK_RELATIVE_PATH="app/build/outputs/apk/release/app-release.apk"
RELEASE_AAB_RELATIVE_PATH="app/build/outputs/bundle/release/app-release.aab"
ANDROID_PACKAGE="com.example.app"
SIGNING_MODE="unsigned"
```

Customize the signing environment variable and GitHub secret mappings in the profile when the Gradle project uses different names.

## GitHub SSH setup

The menu creates a dedicated key at `~/.ssh/id_ed25519_devconsole` without overwriting an existing key and adds a separate `github.com-devconsole` host alias. Add only the displayed public key (`.pub`) at <https://github.com/settings/keys> and test it. The private key is never printed or uploaded.

Changing a checkout's `origin` to this alias is a separate confirmation-protected action. No PAT or password is stored.

## DevConsole Studio workflow

The in-app **Workspace tools → How to use Studio** page explains the complete workflow and the behavior of each optional integration. The same reference is maintained in [docs/USAGE-GUIDE.md](docs/USAGE-GUIDE.md).

The mobile dashboard is a five-step workspace. Each screen shows only the controls needed for that step. Release signing is deliberately shown inline in Step 4 whenever **Release APK** is selected; users do not need to remember a separate Settings drawer for this critical setup. The UI uses a responsive, theme-aware glass treatment over evergreen and warm-neutral Light/Dark surfaces, with layered translucent panels, inner rims, more pronounced elevation, inline SVG icons and touch-sized controls. Workflow and utility-view entrances, cards, menus and dialogs use a shared restrained motion curve; hover, pressed and keyboard-focus feedback share the same interaction timing. The build screen uses an indeterminate activity rail while Gradle runs and a settled terminal state afterward, because Gradle does not expose a reliable overall percentage. Reduced-motion preferences remove non-essential transitions and animated activity; mobile blur is reduced and landscape spacing is tightened to limit unnecessary rendering work. A local web-app manifest and bundled icon support Add to Home screen where the Android browser allows it. A small service worker caches the offline recovery page, web-app manifest and app icon; it does not cache the dashboard API, job status or project data. When the server is unavailable, the recovery page uses a prominent red/orange **OFFLINE · DEVCONSOLE UNAVAILABLE** banner so it cannot be mistaken for the live dashboard. Its **Copy command** button copies `android-devconsole --web`; **Copy all commands** copies the update/reinstall sequence for an existing checkout. Both controls report copy success or failure, with a manual-selection fallback when browser clipboard access is blocked. The offline page cannot start Termux or the server automatically. Advanced settings contains GitHub signing secrets, SSH and optional remote-connectivity controls.

1. **Project** — select a configured Android project profile.
2. **Branch** — search local cached and remote-tracking branches. Each entry shows whether it is remote or local-only and the full last-commit date/time (including seconds) in the device's local timezone. **Fetch branches** updates the remote-tracking refs over Git; this always needs network access, regardless of the Gradle mode.
3. **Sync** — fetch the chosen branch and prepare a detached build worktree. Studio never switches the source checkout. When the configured worktree is dirty or cannot be fast-forwarded, its changes are left in place and Studio uses a separate branch-specific worktree. It does not run \`git reset --hard\` or \`git clean\`.
4. **Build & execution** — choose **Local Offline**, **Local Online**, or **GitHub Actions**, then choose Debug APK, Validation, or Release APK. Offline runs Gradle on the phone with `--offline`; Online allows Gradle to download missing dependencies; GitHub Actions dispatches the selected repository workflow to a remote runner. Git fetching is a separate network operation. Selecting Release automatically reveals the keystore/signing panel on this screen. Configure an existing production keystore or explicitly create a new signing identity, validate it, and enable Local Termux signing here. New keys are generated in private Termux storage; a warning explains that a different key normally cannot update an already-installed app. You can export a verified copy to Android shared storage without overwriting an earlier copy; this is a direct keystore file copy rather than an additionally encrypted archive. The private-key entry remains protected by its keystore password, but shared storage may be accessible to other apps; encrypted Backup & Restore is the safer long-term option. Passwords are requested only when needed and are never saved. The optional Run project validation before this build control runs the profile's configured GRADLE_VALIDATE_TASKS first and stops the build if validation fails. Workspace tools also has a separate DevConsole verification action that runs tools/devconsole-local-checks.sh locally; it does not dispatch CI or GitHub Actions. Locally signed Release builds are blocked until a real keystore file is present and Local Termux signing is selected. Unsigned Release builds remain available for packaging tests when the app's Gradle configuration permits them. Live logs include Gradle task lines when Gradle emits them, current task, elapsed time, last-output time and exit code. The interface never invents percentage progress. A quiet-output hint is only a warning, not a claim that the job is stuck. Local jobs can be cancelled by interrupting their process group. Refreshing or reloading the dashboard reconnects to the existing server-side job; it does not start over or cancel Gradle. **View result** stays disabled until the current build reaches a terminal state, including when starting a second build after a previous result.
5. **Result** — review the latest build status, short commit and artifacts produced by that successful build. Debug/Release APKs can be copied to Android Downloads or handed to Android's installer; a Release AAB can be downloaded for Play Console and cannot be installed directly. Technical output paths are collapsed under **Technical details**, and full build logs remain collapsed under diagnostics. Failed or cancelled builds never present an older worktree APK as the current result. For GitHub Actions builds, open the exact matched workflow run to inspect its artifacts. The Project screen also shows **Recent builds**: the last 60 local/GitHub build records with branch, commit, mode, outcome, duration, saved logs and detected local APK/AAB files. Available local artifacts can be downloaded from their history entry; the server checks that each download remains inside the selected build worktree.

The branch selector stores the chosen target in the active project profile. It stores a separate worktree root so changing branches does not make the source checkout move. Worktree edits are not removed automatically; a dirty worktree is preserved and a new branch-specific worktree is prepared instead.

For a feature-branch Release build, use **Local Online** or **Local Offline** with the existing production keystore. GitHub Release dispatch is restricted to the project's configured `GITHUB_RELEASE_REF` (default `main`); Studio refuses a Release dispatch from another branch. Generic GitHub Actions workflows can still build other synchronized branches. The existing-keystore picker in Step 4 opens Android's native document picker; after upload, the file is stored with private Termux permissions and keytool validates its alias/password. The **Create a new signing key** wizard mirrors Android Studio's keystore form: choose a .jks/.keystore file path inside Termux private home, set the alias, validity in years, keystore and key passwords, and certificate identity fields (first/last name, unit, organization, city, state and country code). It creates and validates the JKS at that path without overwriting an existing file. **Save a copy to Android storage** exports a second keystore file under `TermuxPortable/SigningKeys/<project>` and refuses to overwrite an existing export. The private-key entry remains protected by its keystore password, but this is not an additionally encrypted archive and shared storage may be accessible to other apps; use encrypted Backup & Restore for safer long-term backup. Passwords are sent through standard input to local DevConsole actions and are not saved in the profile or logs.

## Dashboard actions

The mobile dashboard has large touch targets and responsive cards for:

- Show source checkout, branch, commit, dirty entries, Debug/Release APK status and signing mode.
- Fetch a configured branch and create or fast-forward an isolated worktree.
- Build Debug APK and run combined tests/lint/package tasks in one Gradle invocation.
- Choose local, GitHub Actions or unsigned Release signing; import an existing keystore or generate a new JKS, validate and store it in private Termux storage, explicitly export a separate device copy, optionally provision GitHub environment secrets, and build/dispatch Release.
- Optionally run the project's configured Gradle validation tasks before a local Debug or Release build; a failed validation stops the build. The separate **Validation** operation runs the configured tests, lint and package tasks by itself.
- Run **DevConsole verification** from Workspace tools to execute `tools/devconsole-local-checks.sh` locally. This is separate from Android project tests and does not start GitHub Actions.
- Export each successful local Debug/Release APK to Android Downloads with its version name appended to the filename. A manual **Copy to Downloads** action is also available on the Result screen. This requires the one-time `termux-setup-storage` permission setup; builds remain successful if export is unavailable. You can then tap the downloaded APK to launch Android's installer. The optional Termux `termux-open` hand-off is shown separately and does not claim installation succeeded. Android still requires user approval for unknown-source installs and confirmation for each APK. The manager never uninstalls an app. If signing keys differ, Android may reject an update; preserve the installed app and its data.
- Save build logs under `~/.local/state/android-devconsole/logs/` and display APK paths/status.
- Test the dedicated GitHub SSH key and optionally update the selected checkout's remote after browser confirmation. Generate/configure the SSH key from the legacy terminal menu (`android-devconsole --terminal`) when needed.
- Switch profiles or add another Android Gradle profile.

## Safety

- No `git reset --hard`, `git clean`, force push, rebase, automatic branch switch or merge-to-main.
- Existing tracked edits in the build worktree block sync. Untracked generated files are preserved; a fast-forward that conflicts with them is refused by Git.
- Passwords are prompted at use time and are not written to profile/state/log files. The active keystore is stored in private Termux app storage with restrictive file permissions. An explicit Android shared-storage export is a direct keystore file copy, not an additionally encrypted archive. The private-key entry remains protected by its keystore password, but shared storage may be accessible to other apps; prefer encrypted Backup & Restore for long-term protection. Export refuses to overwrite an existing copy.
- GitHub secrets are sent through `gh secret set` via stdin. The keystore is never placed in a command argument, profile or log.
- APK installation is only handed to Android's installer; no uninstall/downgrade bypass is attempted.
- Logs and per-project signing metadata stay in Termux's app-private home directory.

## Dashboard safety and secrets

The dashboard binds only to the loopback address `127.0.0.1`; it refuses non-loopback binding. It uses a per-server random request token and validates local browser requests. Password fields are sent to the local server over standard input to the fixed DevConsole action allowlist. They are not placed in process arguments, profile files, signing-state files, or dashboard logs. The server does not accept arbitrary shell commands.

Local release passwords are entered in a masked browser dialog for each build. GitHub environment secret uploads require the local keystore to be configured and GitHub CLI (`gh`) to be authenticated. For the most sensitive SSH key creation or any operation not yet represented in the dashboard, use `android-devconsole --terminal`.

## Termux AAPT2 compatibility for AGP 9.x

Some native public-AOSP AAPT2 builds used on Termux do not accept AGP 9.x's equals-form `--resource-path-shortening-map=<path>` option during Release resource optimization. That mismatch can leave an APK without `AndroidManifest.xml` or `resources.arsc` even when Gradle reports success. DevConsole includes a narrow compatibility wrapper for this one CLI argument. It passes AAPT2 daemon mode through unchanged and executes the existing native AAPT2 binary directly; it does not replace or download the binary and does not disable R8 or resource shrinking.

After updating and reinstalling DevConsole, enable the wrapper against the currently configured native AAPT2:

```bash
android-devconsole-aapt2-compat
```

The command updates only the `android.aapt2FromMavenOverride` entry in the Gradle user properties file, stores a private restore record, and queues a one-time clean Release rebuild in DevConsole. The next Release action automatically prepends Gradle's `clean` task so old optimized resource outputs are not reused. It does not touch the application source, keystore, APK downloads or native AAPT2 binary.

Restore the previous Gradle override at any time with:

```bash
android-devconsole-aapt2-compat --restore
```

The wrapper's argument translation and install/restore behavior are covered by an automated test. Physical-device verification is still required for the LocalVault Release build.

## Release APK integrity checks

Release APK build, copy and install actions validate the ZIP directory, CRC of every archive member, Android manifest, DEX bytecode, optional Gradle `output-metadata.json` package/version details, and production APK signature. No minimum APK size is inferred from the application ID or from a previously published artifact; `RELEASE_APK_MIN_BYTES` is an optional profile policy only when a project has a documented minimum. Before a local Release build, DevConsole validates any existing APK output and removes that file only when it is invalid, forcing Gradle to recreate the package output instead of reusing a corrupt file as `UP-TO-DATE`. Package/version metadata is read from Gradle's JSON output rather than invoking host Android SDK binaries that may not execute on Termux. The Downloads copy is byte-compared with the original build output before it is finalized. Profiles can enable metadata and signature checks with `RELEASE_APK_REQUIRE_METADATA` and `RELEASE_APK_REQUIRE_SIGNATURE`. Artifact paths are canonicalized before use: symlinks are accepted only when their final target remains inside the selected build worktree; missing files and paths escaping that boundary are rejected.

## Build history, downloads and mobile UI

Studio now keeps the latest **60 build records** in a private, atomically written history index under the configured Termux state directory. Completed, failed and cancelled records remain available after a dashboard/server restart. Any operation that was still queued or running at restart is shown as **interrupted**, because its final outcome cannot safely be inferred. The index is capped at 60 records. When a record is evicted or history is cleared, its matching DevConsole log file is removed too; APK/AAB build outputs are never deleted by history cleanup.

For local builds, Studio records the configured APK/AAB outputs that exist under the build worktree and offers validated downloads from the Recent Builds panel. The server rechecks each artifact path against the worktree before serving it. GitHub Actions build records are retained too, and Studio links to the exact matching run only after it identifies a new `workflow_dispatch` run created after that dispatch. Remote artifacts remain on GitHub and must be downloaded from that run. Passwords, keystore contents, and process handles are never written to the history index. The index is bounded and stored with private file permissions.

Before a production release, complete the [Android device acceptance checklist](docs/DEVICE-ACCEPTANCE.md). Local automated checks can exercise Chromium accessibility and offline recovery, but they cannot replace TalkBack, Android Downloads, or package-installer testing on a physical device.

Studio uses a theme-aware evergreen-and-warm-neutral glass palette, layered surfaces and visible inner highlights, inline SVG icons, responsive touch-sized controls, in-app notifications and explicit confirmation dialogs. Workflow navigation and utility views use restrained entrance transitions, cards and popovers use short arrival motion, and primary controls provide tactile pressed/focus feedback. Build activity remains indeterminate while Gradle runs, then settles into explicit success, failure or cancellation states. Reduced-motion settings suppress non-essential motion; Android acceptance must still check actual GPU rendering and sustained scroll/build performance. The separate offline recovery page switches to a high-contrast red/orange outage banner and provides one-tap copying for its launch and update commands. The header Appearance selector offers **System**, **Light** and **Dark** modes; the preference is saved on the device, and System follows Android/browser appearance changes. The adjacent **Refresh workspace** control reloads project state, build status and recent build history. When the Prepare step is open, it also fetches remote Git branches and checks whether the prepared worktree is still at the latest fetched branch commit; it does not check DevConsole source updates. A local web-app manifest and icon are provided for browsers that support adding the dashboard to the home screen. This is a launch shortcut only: Android/browser security does not allow the offline page or installed shortcut to wake the Termux server automatically.

The server admits the configured number of queued/running project jobs (default 5, configurable from 1 to 10), one per distinct project; operations for the same project are serialized. Jobs already running are not cancelled when the limit is lowered. Imports and independent device checks can run alongside unrelated project builds. Shared Termux maintenance such as JDK/package installation, DevConsole updates and encrypted backup/restore takes an exclusive global slot. When an operation conflicts, Studio queues it automatically and shows what it is waiting for; queued work can be cancelled. The setting is saved privately in the DevConsole state directory. Every build receives a unique server-side job/run ID. Its ID and navigation state are kept in that browser tab's session storage, never in a product-wide active-build pointer. Reopening or refreshing a tab reattaches by that run ID and trusts the server's current job status; an unavailable connection is shown as unknown rather than assumed to be running, and a server restart marks unfinished saved jobs interrupted. A duplicated tab that inherited a copy of session storage is assigned a fresh tab identity so it starts at Project/Home without adopting the source tab's run.

## Verify

Run the shell, Python, updater, API, retention and AAPT2 checks locally:

```bash
bash -n bin/android-devconsole install.sh tools/setup-aapt2-compat.sh tools/keystore-manager.sh tests/smoke-test.sh tests/termux-device-setup-test.sh tests/signing-integration-test.sh tests/gradle-network-mode-test.sh tests/aapt2-compat-test.sh
python3 -m py_compile web/server.py web/update_support.py tests/dashboard-test.py tests/dashboard-browser-test.py tests/update-test.py tests/github-run-correlation-test.py tests/job-history-test.py
bash tests/aapt2-compat-test.sh
bash tests/smoke-test.sh
bash tests/signing-integration-test.sh
bash tests/gradle-network-mode-test.sh
bash tests/termux-device-setup-test.sh
python3 tests/dashboard-test.py
python3 tests/update-test.py
python3 tests/github-run-correlation-test.py
python3 tests/job-history-test.py
```

The Chromium browser suite can also be run locally where Playwright and Chromium are supported:

```bash
python3 -m pip install playwright
python3 -m playwright install chromium
python3 tests/dashboard-browser-test.py
```

The integration tests use disposable fixtures and mocked GitHub CLI/Gradle commands; they do not upload real credentials. Signing tests skip when `keytool` is unavailable.

Local automated checks do not replace physical Android verification. Complete [the device acceptance checklist](docs/DEVICE-ACCEPTANCE.md), including Termux installation, Widget behavior, TalkBack, Downloads, and APK installer hand-off, before describing a release as device-verified.
