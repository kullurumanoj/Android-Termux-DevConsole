# Termux backup and restore

DevConsole provides manual, encrypted, portable snapshots of the Termux workspace and Android development toolchain. A normal full backup is designed to survive uninstalling/reinstalling Termux without downloading a previously verified Android SDK or Gradle distribution again. Backups remain user-triggered; they are not automatic.

## What is backed up

The default full snapshot includes:

- Termux HOME: projects, Git repositories and history, scripts, shell configuration, virtual environments, profiles and user configuration.
- GitHub CLI configuration, SSH configuration and private keys, and DevConsole signing keystores/configuration stored in HOME. Remembered Release-signing passwords are deliberately excluded; they are not carried to a fresh Termux installation or another device.
- DevConsole Studio preferences: theme, selected project, saved branch choices, per-project Debug/Release preference, last workspace screen and preferred backup folder.
- Manual Termux package inventory and a recorded package/version inventory. Fresh Termux package-manager databases are never copied.
- Termux configuration under $PREFIX/etc, including repository configuration, while apt package lists, archives and dpkg state remain excluded.
- The complete installed Android SDK at $PREFIX/opt/android-sdk: all installed platforms and their android.jar files, every installed Build Tools version, Command-line Tools/SDK Manager, licenses, package metadata, native compatibility utilities, custom ARM64 tools and wrappers.
- Custom/selected ARM64 AAPT, AAPT2, AIDL and zipalign executables, plus preserved original Google x86-64 binaries when those files exist. Original binaries are retained as files; their executability is not assumed on ARM64.
- Gradle Wrapper distribution caches and DevConsole Gradle distribution ZIPs/extracted installations. ZIPs are checked for ZIP integrity and recorded with SHA-256, size and version metadata; extracted Gradle launchers are also checksummed.
- Java/JDK package inventory and the selected Java/Javac/JAVA_HOME paths in portable PREFIX-relative form.

The manifest records SDK component types, revisions, package paths, architecture, required files, native-tool checksums, Gradle distribution checksums and the selected Java configuration. It does not contain credentials, passphrases or keystore contents in plaintext beyond the encrypted archive itself.

The archive intentionally excludes disposable/generated data:

- Gradle dependency caches, module artifacts, daemon state, native transform caches, notifications and temporary/lock files.
- Android/Gradle build output directories named build, APK/AAB outputs and intermediate build artifacts.
- node_modules, npm/pip caches, Python bytecode caches and tool test caches.
- DevConsole operation logs, temporary download fragments and incomplete SDK/Gradle downloads.

Project source and .git directories are retained. A normal full backup includes reusable Gradle distributions, not the dependency cache; offline builds still require the project dependencies to have been cached or available separately.

## Encryption and storage

- GPG symmetric encryption with AES-256 is applied locally before a snapshot is written or uploaded.
- A SHA-256 checksum accompanies each encrypted archive.
- Use a strong passphrase of at least 12 characters (16–24 or more is recommended).
- The passphrase is never written to the profile, backup metadata, command-line arguments or DevConsole logs.
- DevConsole never uploads an unencrypted home directory. GitHub uploads are refused unless the target repository is confirmed private.
- GitHub snapshots are stored as Release assets in a dedicated private repository, not as Git commits. The release contains the encrypted archive and its checksum.
- GitHub backup also keeps the same encrypted archive in the selected Android shared-storage folder.

The passphrase is not recoverable. Losing it means the encrypted snapshots cannot be restored.

## Before the first backup

1. Open Termux itself and run termux-setup-storage.
2. Grant Android shared-storage access.
3. Refresh and fully upgrade the rolling Termux package set, then install GPG and GitHub CLI if needed:

    pkg update && pkg upgrade -y
    pkg install -y gnupg gh

4. For GitHub backup, authenticate:

    gh auth login
    gh auth status

5. In DevConsole open **Workspace tools → Backup & Restore**.

## Manual backup from the dashboard

- **Create local backup** writes an encrypted .tar.gz.gpg archive and .sha256 file to ~/storage/shared/TermuxPortable/ by default.
- Use **Browse** to select an existing folder in Android shared storage, or enter a folder path to create a new one. Blank uses TermuxPortable. Your selected backup folder is remembered and is included in the portable Studio preferences inside the encrypted snapshot. Termux private app storage and paths outside shared storage are refused.
- **Back up to private GitHub** first creates that same local archive in the selected folder, then verifies or creates the private backup repository and uploads both files as a GitHub Release.
- Neither button runs automatically. There are no scheduled backups or automatic uploads.
- Once started, the operation runs in the Termux server's background job worker. Changing screens or minimizing the dashboard does not cancel it; tap the minimized progress bubble to reopen the operation dock.
- While any local/GitHub backup or restore is queued or running, the operation dock exposes **Cancel**. It asks for confirmation, then requests cancellation for that exact job. The dock shows **Stopping…** until the worker has stopped. The dashboard reconnects to the saved job after it becomes visible or is reopened, while the Termux server remains running.
- Cancelling a backup removes an incomplete local archive. If a GitHub Release upload has already been accepted, cancellation may not retract that remote Release; check the private repository before retrying.
- Cancelling a restore sends an interrupt and allows the restore helper to finish its journaled rollback if live-file application is underway. The server does not force-kill backup/restore workers during this cleanup. If the filesystem transaction has already committed, later package installation, DevConsole reinstall and doctor steps are post-commit and cannot be globally undone.
- The dashboard shows the current stage, measured progress percentage, elapsed time and a live ETA estimate for both backup and restore. Encryption, package-manager and GitHub upload stages may show an indeterminate/refreshing ETA because those tools do not expose byte-level progress.
- Use the same encryption passphrase for the local and GitHub snapshot created by that click.
- Check the operation output and confirm the archive exists locally. For GitHub, also confirm that the Release appears in the private backup repository before uninstalling Termux.

The default GitHub repository is <your-github-login>/termux-devconsole-backups. You may enter another private repository in owner/name form. Public repositories are always rejected.

## Manual backup from Termux

Create only a local snapshot:

    android-devconsole backup local

Create a local snapshot and upload the encrypted copy to the default private GitHub repository:

    android-devconsole backup github

Use a custom private repository:

    android-devconsole backup github --repo OWNER/REPOSITORY

Choose a different shared-storage folder (relative paths are resolved from Android shared storage):

    android-devconsole backup local --path "$HOME/storage/shared/Documents/TermuxBackups"
    android-devconsole backup github --repo OWNER/REPOSITORY --path "$HOME/storage/shared/Documents/TermuxBackups"

The CLI asks for the encryption passphrase twice when creating a backup. The backup helper, a self-bootstrapping restore.sh launcher and a recovery note containing the exact selected folder path are written beside each local snapshot. After installing an updated DevConsole, create a fresh backup before uninstalling Termux so the new shell bootstrap is present beside it. Keep all older verified snapshots until the new restore has been tested.

## Restore while Termux is still installed

Restore from the default folder:

    android-devconsole restore local

If the folder contains one snapshot, it is selected automatically. If it contains multiple snapshots and the command runs in an interactive Termux terminal, the CLI displays a numbered list with dates, sizes and checksum availability and asks which one to restore. It never silently chooses the newest when several snapshots exist. In non-interactive jobs, specify the exact archive path.

Restore one specific local snapshot:

    android-devconsole restore local "$HOME/storage/shared/TermuxPortable/termux-devconsole-YYYYMMDDTHHMMSSZ.tar.gz.gpg"

For a custom folder, pass its path. An interactive terminal asks you to choose when multiple snapshots are present:

    android-devconsole restore local "$HOME/storage/shared/Documents/TermuxBackups"

A full archive path always selects that exact file. The DevConsole dashboard also lists saved backups individually; use the corresponding Restore button so the exact file is selected.

Restore the newest published GitHub backup:

    android-devconsole restore github

Restore a specific GitHub Release tag or repository:

    android-devconsole restore github --repo OWNER/REPOSITORY --tag TAG

The restore operation:

1. Downloads the encrypted GitHub Release asset when applicable.
2. Checks the SHA-256 checksum before decryption.
3. Verifies GPG authentication and AES-256 decryption.
4. Preflights the complete tar archive before writing: canonical paths, duplicate names, supported entry types, symbolic-link containment, file-as-parent collisions, member count, metadata size, per-file size, total uncompressed size, and payload read/CRC integrity. Restore refuses archives above 350,000 entries, 8 GiB per file, 16 GiB total uncompressed data, or 8 MiB metadata.
5. Checks free space for staged archive content, pre-restore file copies and a 32 MiB reserve. HOME and PREFIX must be on the same filesystem so the rollback journal can protect the whole selected tree.
6. Stages HOME, $PREFIX/etc and $PREFIX/opt content privately before changing live paths. The write-ahead journal and per-target snapshots also cover generated shell/Gradle configuration ($HOME/.bashrc, $HOME/.config/android-devconsole/android-sdk-env.sh and $HOME/.gradle/gradle.properties). These settings are applied before the file transaction commits; a failure rolls back both archive files and generated configuration. If interrupted during apply, the next restore attempts journal recovery before starting another restore.
7. Validates a staged Android SDK against the manifest's required paths and recorded native-tool SHA-256 values before it is applied as part of the same filesystem transaction. Existing files are preserved until the transaction applies successfully.
8. Verifies the saved Java and Javac executables can both run before changing Java selection. Incomplete JDK directories are not selected automatically.
9. Rebuilds portable ANDROID_HOME/ANDROID_SDK_ROOT/JAVA_HOME and SDK PATH configuration for the current PREFIX, and rebases the Gradle AAPT2 override when its saved target exists.
10. Reinstalls missing Termux-native AAPT, AAPT2, AIDL and zipalign packages when needed. On ARM64, verified Termux executables replace incompatible x86-64 Build Tools copies and recreate missing SDK-local links for every installed Build Tools version. Absolute links into the old Termux PREFIX are not portable and are intentionally reconstructed after extraction; original Google binaries are preserved as `.google-x86_64` files. Unknown binaries are left untouched.
11. Reinstalls DevConsole from a valid restored source checkout, or automatically clones the private `kullurumanoj/Android-Termux-DevConsole` repository using the branch recorded in the restored installer state. The saved GitHub CLI login is reused; no token is printed.
12. Runs the post-restore Android toolchain doctor. File extraction alone is not reported as a successful toolchain restore.

Restore first previews the archive components and target roots. It replaces archive entries at matching paths and leaves unrelated files alone. Filesystem changes across HOME, $PREFIX/etc and $PREFIX/opt, together with generated shell/Gradle configuration ($HOME/.bashrc, $HOME/.config/android-devconsole/android-sdk-env.sh and $HOME/.gradle/gradle.properties), share one staging and rollback boundary. Generated configuration is applied before that transaction commits. A failed apply or generated-configuration step is rolled back; an interrupted apply is recovered at the next restore. Package-manager installs, native SDK tool normalization, GitHub clone/authentication, the DevConsole installer and the final toolchain doctor are post-commit operations and are not globally reversible. If one of those later steps fails, restored files remain committed and the report gives a recovery command; a package installation or repository/index change may remain. The archive never restores package-manager database state and does not perform git reset, git clean, force-push or project branch changes.

Termux package versions are reinstalled from current repositories where available; exact historical package versions cannot be guaranteed. The report lists missing packages and unavailable Gradle archives instead of silently treating them as restored. Gradle dependency caches/build outputs remain excluded and may need to be recreated or downloaded.

## Full recovery after uninstalling Termux

Android deletes Termux's private app data on uninstall. Keep the local archive in Android shared storage and/or the GitHub Release; never keep the only copy under Termux's private home.

Before uninstalling Termux, update DevConsole to the latest commit on the intended branch, run `bash install.sh`, open the dashboard online once so the latest offline recovery page is cached, run `termux-setup-storage` if needed, and create a fresh regular full local backup (not `--lightweight`). Verify every archive checksum and confirm `restore.sh` is beside the new backup. Keep the passphrase separately and preferably store a second encrypted copy off-device.

After reinstalling Termux from the **same distribution source/signing identity** used previously:

1. Open Termux and complete its first launch.
2. Restore shared-storage access:

    termux-setup-storage

3. Run the shell bootstrap copied beside the backup. It checks that GnuPG can actually start, not merely that the executable exists. If Python/GnuPG is missing or GnuPG fails to load a required shared library (for example, libgcrypt is too old), it refreshes package indexes and runs a full pkg upgrade to keep Termux's rolling packages compatible. If the configured mirror fails, it offers termux-change-repo and retries:

    bash "$HOME/storage/shared/TermuxPortable/restore.sh"

For a custom backup folder, run restore.sh from that folder. The generated RESTORE-AFTER-TERMUX-REINSTALL.txt note contains its exact path. When several snapshots exist, choose the intended one from the numbered list before entering the passphrase. The offline-page compatibility command also supports older backup folders that do not yet contain restore.sh by selecting an exact archive path and passing it to the saved Python helper. After DevConsole has been updated, new backups include the dedicated shell bootstrap. Do not run doctor --toolchain before restore; Java, Javac and SDK checks are expected to fail on a fresh Termux installation.

The encrypted data restore itself uses the local snapshot and does not need a DevConsole clone or GitHub request. After restoring packages and files, the helper attempts to recover the DevConsole source checkout from the saved `UPDATE_BRANCH` and reinstall its launcher/dashboard. It reuses the restored GitHub CLI login. If the private repository cannot be cloned (for example, because the saved login is missing or expired), the helper prints the exact authentication and clone recovery steps. A GitHub backup also keeps a local encrypted copy, so the same local restore command is available as long as the phone's shared storage remains intact.

4. Review the restore summary. It reports whether the native ARM64 tools were repaired, whether DevConsole was installed, and the automatic toolchain-doctor result. If GitHub authentication was unavailable, resolve the printed login/clone instructions before continuing.

If the private DevConsole checkout still needs to be installed, run this fallback in Termux. It reads the saved branch instead of forcing `main`:

```bash
set -e
pkg install -y git gh
gh auth status --hostname github.com || gh auth login --hostname github.com --git-protocol https --web
gh auth setup-git
STATE_FILE="${XDG_CONFIG_HOME:-$HOME/.config}/android-devconsole/install-state"
BRANCH="$(sed -n 's/^UPDATE_BRANCH=//p' "$STATE_FILE" | head -n 1)"
if [[ ! "$BRANCH" =~ ^[A-Za-z0-9._/-]{1,120}$ || "$BRANCH" == *..* || "$BRANCH" == */ ]] || ! git check-ref-format --branch "$BRANCH" >/dev/null 2>&1; then BRANCH=main; fi
DEST="$HOME/Android-Termux-DevConsole"
if [[ -e "$DEST" ]]; then DEST="$HOME/Android-Termux-DevConsole-recovered-$(date +%Y%m%d%H%M%S)"; fi
git clone --branch "$BRANCH" https://github.com/kullurumanoj/Android-Termux-DevConsole.git "$DEST"
cd "$DEST"
bash install.sh
hash -r
```

5. Close and reopen Termux so the reconstructed shell environment is loaded, then verify the launcher/toolchain if needed and launch the dashboard:

    command -v android-devconsole && android-devconsole doctor --toolchain
    android-devconsole --web

For a later read-only toolchain recheck:

    android-devconsole doctor --toolchain

For an SDK restored by an older DevConsole version, repair missing ARM64 Build Tools links in place and then run the same verification without replaying the full backup:

    android-devconsole doctor --toolchain --repair-native-tools

This explicit repair option first ensures the Termux-native AAPT, AAPT2, AIDL and zipalign packages are available, recreates missing SDK-local links for each installed Build Tools version, preserves existing Google x86-64 originals, and then runs the toolchain doctor. Plain doctor --toolchain remains read-only.

For a custom backup location, use the helper path written in that folder's recovery note for the restore and doctor commands.

For a project-specific offline check:

    android-devconsole doctor --toolchain --project "$HOME/path/to/PodLink"

For an actual debug build (only after the project's dependencies are available locally):

    android-devconsole doctor --toolchain --project "$HOME/path/to/PodLink" --build-test

If the phone or shared-storage backup is lost and only the GitHub Release remains, fully update Termux packages with `pkg update && pkg upgrade -y`, install `python`, `gnupg`, `git` and `gh`, then authenticate with `gh auth login` before running `android-devconsole restore github`. The standalone helper is deliberately copied beside local snapshots so a local restore does not depend on first cloning DevConsole.

The report distinguishes restored files from a verified working toolchain. It reports unavailable packages/distributions and does not assume every saved executable is compatible with the new Android device.

If the backup repository is not the default name, pass it explicitly:

    android-devconsole restore github --repo OWNER/REPOSITORY

If you need a particular Release instead of the newest one:

    android-devconsole restore github --repo OWNER/REPOSITORY --tag TAG

## Android toolchain verification and limitations

Run the portable doctor without cloning DevConsole:

    python "$HOME/storage/shared/TermuxPortable/termux_backup.py" doctor --toolchain

The doctor checks ARM64 Termux architecture, Java and Javac execution, SDK root/PREFIX consistency, Android 36 android.jar, installed SDK platform/build-tools inventory, SDK Manager, SDK licenses and package metadata, AAPT execution, AAPT2 execution and actual resource compilation, AIDL compilation to generated Java, zipalign alignment/verification on a temporary ZIP, apksigner, D8, the configured Gradle AAPT2 override and cached Gradle distributions. For SDK Manager it derives `JAVA_HOME` from the Java executable that passed the runtime check and prepends that JDK's `bin` directory, so the SDK Manager launcher does not depend on a separate `which` utility or on the interactive shell exporting `JAVA_HOME`. Missing root `packages.xml` is reported as a metadata warning rather than treated as a broken SDK when the component tools still execute. It also checks Gradle Wrapper execution without allowing an automatic network download. Pass `--project PATH` to check a selected Gradle project; add `--build-test` to run its offline `assembleDebug`.

The checks are intentionally explicit. A missing SDK Manager or Android 36 component is reported; a saved ARM64 binary is not inferred to be executable merely because the file exists. AIDL is tested by compiling a small interface, not by passing an invalid `--version` argument. The doctor does not use unsupported `-h` or `--version` probes for Termux zipalign/AIDL. Current package repositories may no longer offer the exact old package version, and an incompatible JDK/package is reported rather than forced.

The archive does **not** include:

- The Termux Android application APK, its add-on APKs (Termux:API/Widget), or Android system application packages. Install the app/add-ons separately from the same trusted distribution source/signing identity.
- Android Studio, Android Studio emulator/system images, host desktop tools or Android platform applications.
- Disposable Gradle dependency caches, daemon state, build outputs, APK/AAB artifacts, npm/pip caches, incomplete downloads or package-manager databases.
- Termux package binaries outside the Android SDK copied as raw files. Termux-managed JDK/native packages are reinstalled using the saved package inventory and current repositories; exact versions depend on availability.

The complete SDK and Gradle distributions can be large. Before backup, DevConsole reports uncompressed HOME/Gradle and SDK sizes and checks temporary/output storage. Before restore, it separately checks free space for staging, rollback copies and a safety reserve, and refuses to start if space is inadequate. Actual compressed archive size is shown when backup completes. If storage is constrained, `android-devconsole backup local --lightweight` explicitly omits the Android SDK and Gradle distributions; do not use that option when preparing for a Termux uninstall that must restore the full toolchain.

## Operational notes

- Keep at least one encrypted copy outside the phone as well (for example, another secure drive).
- Keep the encryption passphrase separate from the GitHub account password/token and from the backup archive.
- Because the archive includes GitHub CLI credentials, SSH private keys and Android release keystores, do not upload it to a public repository or share it with anyone.
- A completed upload is not a substitute for checking that the encrypted release assets are visible in the intended private repository.
- This feature does not alter HP Pay or bypass an app's security checks. If HP Pay blocks Termux, uninstall Termux only after the backup and GitHub Release are verified.


## Restore preflight resource limits and transaction boundary

Local restore preflight rejects compressed archive files larger than 17 GiB, more than 350,000 members, an individual file larger than 8 GiB, aggregate declared/actual expanded data larger than 16 GiB, paths longer than 1,024 UTF-8 bytes or deeper than 32 components, and declared expansion ratios above 500:1. The 1,900,000,000-byte limit applies only to DevConsole's GitHub Release uploads, not local restore. Restore also rejects duplicate/conflicting paths, unsupported special files, hard links, and absolute or escaping symbolic links. Declared limits are checked before application; payload bytes are counted while reading as an additional check.

The staged/journalled file transaction now also protects the generated shell/Gradle configuration files it writes. Package-manager operations, reinstalling Termux packages from current repositories, changing Java alternatives, running the DevConsole installer and the final doctor remain post-commit operations; they are not one atomic transaction. If one of those later operations fails, restored files remain committed and the report identifies the failed post-restore stage. Package binaries and package database changes cannot be rolled back reliably by copying the archived filesystem because Termux's dpkg state is deliberately excluded. Do not assume the entire Termux environment has been rolled back merely because the file transaction succeeded or rolled back.
