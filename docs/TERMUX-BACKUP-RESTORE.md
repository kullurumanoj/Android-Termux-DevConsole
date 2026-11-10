# Termux backup and restore

DevConsole provides manual, encrypted snapshots for users who temporarily uninstall Termux (for example, to use a payment app that blocks terminal environments).

## What is backed up

The snapshot is made from the current Termux installation and includes:

- The Termux home directory: projects, Git repositories and history, scripts, shell configuration, virtual environments, and user configuration.
- GitHub CLI configuration and credentials under the Termux home directory.
- SSH configuration and private keys stored in Termux home.
- DevConsole project profiles, local signing configuration and keystore files stored in Termux home.
- A list of manually installed Termux packages.
- Termux configuration under $PREFIX/etc, including additional package repository configuration.
- The selected Java executable path and Java version as restore metadata.

The archive intentionally excludes generated data that can be recreated:

- Gradle caches and downloaded Gradle distributions.
- Android/Gradle build output directories.
- node_modules, npm and pip caches, Python bytecode caches and tool test caches.
- DevConsole operation logs.

Project source and .git directories are retained. APK/AAB outputs and Gradle caches are not restored; the next build may download dependencies and rebuild outputs.

## Encryption and storage

- GPG symmetric encryption with AES-256 is applied locally before a snapshot is written or uploaded.
- A SHA-256 checksum accompanies each encrypted archive.
- Use a strong passphrase of at least 12 characters (16–24 or more is recommended).
- The passphrase is never written to the profile, backup metadata, command-line arguments or DevConsole logs.
- DevConsole never uploads an unencrypted home directory. GitHub uploads are refused unless the target repository is confirmed private.
- GitHub snapshots are stored as Release assets in a dedicated private repository, not as Git commits. The release contains the encrypted archive and its checksum.
- GitHub backup also keeps the same encrypted archive in Android shared storage.

The passphrase is not recoverable. Losing it means the encrypted snapshots cannot be restored.

## Before the first backup

1. Open Termux itself and run termux-setup-storage.
2. Grant Android shared-storage access.
3. Install GPG and GitHub CLI if needed:

    pkg install -y gnupg gh

4. For GitHub backup, authenticate:

    gh auth login
    gh auth status

5. In DevConsole open **Workspace tools → Backup & Restore**.

## Manual backup from the dashboard

- **Create local backup** writes an encrypted .tar.gz.gpg archive and .sha256 file to ~/storage/shared/TermuxPortable/.
- **Back up to private GitHub** first creates that same local archive, then verifies or creates the private backup repository and uploads both files as a GitHub Release.
- Neither button runs automatically. There are no scheduled backups and no background uploads.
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

The CLI asks for the encryption passphrase twice when creating a backup.

## Restore while Termux is still installed

Restore the newest local snapshot:

    android-devconsole restore local

Restore a specific local snapshot:

    android-devconsole restore local "$HOME/storage/shared/TermuxPortable/termux-devconsole-YYYYMMDDTHHMMSSZ.tar.gz.gpg"

Restore the newest published GitHub backup:

    android-devconsole restore github

Restore a specific GitHub Release tag or repository:

    android-devconsole restore github --repo OWNER/REPOSITORY --tag TAG

The restore operation:

1. Downloads the encrypted GitHub Release asset when applicable.
2. Checks the SHA-256 checksum.
3. Requests the encryption passphrase and verifies GPG authentication.
4. Validates archive paths and file types before writing.
5. Restores Termux repository configuration, then reinstalls saved packages from currently available repositories.
6. Restores Termux home and configuration, reselects the saved Java executable when it exists, and reruns the restored DevConsole installer.

Restore is a merge into the current Termux installation: files at matching paths are replaced, while files that are not in the snapshot are left untouched. It does not delete unrelated files or perform git reset, git clean, force-push or project branch changes.

Package versions are resolved from the repositories available at restore time. This restores the tools and environment, but does not pin every historical package build. Gradle/Android build outputs and caches are recreated on demand.

## Full recovery after uninstalling Termux

Android deletes Termux's private app data on uninstall. Keep the local archive in Android shared storage and/or the GitHub Release; never keep the only copy under Termux's private home.

After reinstalling Termux from the **same distribution source/signing identity** used previously:

1. Open Termux and complete its first launch.
2. Restore shared-storage access:

    termux-setup-storage

3. Install the minimum local-restore tools:

    pkg update && pkg install -y python gnupg

4. Run the standalone restore utility copied into Android shared storage by the backup operation:

    python "$HOME/storage/shared/TermuxPortable/termux_backup.py" restore local

This works without the cached dashboard, without cloning DevConsole first, and without signing in to GitHub. It uses the local encrypted snapshot. A GitHub backup also keeps a local encrypted copy, so the same local command is available as long as the phone's shared storage remains intact.

5. When restore completes, restart Termux and launch the restored dashboard:

    android-devconsole --web

If the phone or shared-storage backup is lost and only the GitHub Release remains, install `python`, `gnupg`, and `gh`, sign in with `gh auth login`, clone/install the private DevConsole repository, then run `android-devconsole restore github`. The standalone helper is deliberately copied beside local snapshots to avoid this extra dependency during normal phone-level recovery.
DevConsole will reinstall the saved manually installed packages (including Java/TUR packages where the saved repository is available), restore your projects, GitHub/SSH configuration, signing keys and profiles, and rerun the restored DevConsole installer. Check the restore output for any package names unavailable from current repositories.

If the backup repository is not the default name, pass it explicitly:

    android-devconsole restore github --repo OWNER/REPOSITORY

If you need a particular Release instead of the newest one:

    android-devconsole restore github --repo OWNER/REPOSITORY --tag TAG

## Operational notes

- Keep at least one encrypted copy outside the phone as well (for example, another secure drive).
- Keep the encryption passphrase separate from the GitHub account password/token and from the backup archive.
- Because the archive includes GitHub CLI credentials, SSH private keys and Android release keystores, do not upload it to a public repository or share it with anyone.
- A completed upload is not a substitute for checking that the encrypted release assets are visible in the intended private repository.
- This feature does not alter HP Pay or bypass an app's security checks. If HP Pay blocks Termux, uninstall Termux only after the backup and GitHub Release are verified.
