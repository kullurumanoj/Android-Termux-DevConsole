# Android device acceptance checklist

Use this checklist before calling a DevConsole Studio release production-verified. Follow [the detailed usage guide](USAGE-GUIDE.md) or open **Workspace tools → How to use Studio** in the app while exercising the screens. GitHub Actions runs Chromium tests, but CI cannot prove Android OEM browser behavior, TalkBack output, the Downloads hand-off, or the package-installer flow.

## Record the test environment

- Date and tester:
- Android version and device:
- Browser name and version:
- Termux source/distribution and version:
- DevConsole commit:

## Install, launch, and offline recovery

- [ ] Authenticate GitHub CLI in Termux (`gh auth login`) with an account that can read the private DevConsole repository.
- [ ] Install/update DevConsole from the canonical `main` branch and run `bash install.sh`. Confirm a failed file replacement restores the previously installed runtime as covered by the installer rollback smoke test.
- [ ] Confirm installation succeeds without optional `openssh` and `termux-tools` when only the dashboard, builds and Downloads export are needed; the readiness card should label direct installer hand-off as optional.
- [ ] Confirm **Studio updates** can check the private repository and identify the current source commit.
- [ ] Open Studio from Termux and confirm the address remains `127.0.0.1`; do not expose the server on Wi-Fi.
- [ ] Open the dashboard once while online and confirm the service worker becomes active.
- [ ] Add the dashboard to the Android home screen if the browser offers that option; record the actual shortcut name/icon and launch behavior.
- [ ] Stop the dashboard server, reopen the saved shortcut, and confirm the cached recovery page opens the Termux reinstall guide by default and shows the immediate local restore path.
- [ ] Confirm the page explains: reinstall Termux from the same trusted source, grant shared-storage access, run the selected folder's `restore.sh`, choose the backup and enter its original passphrase, review the report, reopen Termux, then launch Studio.
- [ ] Confirm the pre-uninstall section explains how to create a full local backup in **Workspace tools → Backup & Restore**, select/default the shared-storage folder, and wait for successful completion.
- [ ] Confirm the verification command fails safely when the folder, archive, checksum or helper is missing; when present, every encrypted archive checksum reports `OK`, `bash -n restore.sh` succeeds, and the command prints `PASS`.
- [ ] Confirm the legacy command for older backups uses the saved `termux_backup.py` helper without requiring a DevConsole clone first.
- [ ] Confirm the portable restore bootstrap detects when `gpg --version` fails even though `command -v gpg` succeeds, runs `pkg update -y` and `pkg upgrade -y`, then verifies GnuPG can start before attempting decryption.
- [ ] Start Termux and run `android-devconsole --web`; confirm the dashboard becomes reachable again.
- [ ] Confirm the cached recovery page is visually unmistakable as an outage page: the red/orange **OFFLINE · DEVCONSOLE UNAVAILABLE** banner is visible and does not resemble the normal glass workflow dashboard.
- [ ] Confirm offline recovery does not display stale build logs, job status, profile data or API responses.
- [ ] Tap **Copy command** and verify the clipboard contains exactly `android-devconsole --web`; paste it into Termux and confirm it is usable.
- [ ] Tap **Copy all commands** and verify the source-recovery command reads the saved `UPDATE_BRANCH`, validates it before cloning, and does not switch to `main`.
- [ ] Confirm each copy action reports success. Where the browser blocks clipboard access, verify the fallback or clear manual-copy error leaves the command visible and selectable.

## Accessibility and responsive behavior

- [ ] Complete all five steps using TalkBack only. Confirm every control has a meaningful label and the active step is understandable.
- [ ] Confirm status changes are announced once. Build log streaming must not cause repeated screen-reader announcements.
- [ ] Start a build that fails, then immediately start a new attempt. Confirm the prior failure banner, exit code and log disappear and the new attempt shows its own queued/running task and output.
- [ ] Open a second dashboard tab while a build is running. Confirm the active server-side build takes precedence over a stale failed result remembered in the other tab.
- [ ] In Step 2, start Fetch branches. Confirm Continue is disabled until the remote fetch and refreshed branch list both succeed; after a failed fetch, Continue must remain disabled until a successful retry.
- [ ] In Step 3, start source synchronization. Confirm Continue remains disabled during queued/running states and after a failed or unconfirmed sync; it becomes available only after the selected branch's build worktree is confirmed ready.
- [ ] On a phone, tap Appearance and confirm the in-app glass menu opens over the dashboard (not the native Android selection sheet). Confirm System, Light and Dark are visible, the menu stays anchored to the trigger, and selecting an option closes it and applies the matching theme.
- [ ] With a Bluetooth keyboard, focus Appearance and choose System, Light and Dark using the arrow keys and Enter. Confirm the menu opens, selection closes it, and the value and page palette update together. Confirm System follows Android changes, while explicit Light and Dark choices remain fixed.
- [ ] Confirm the offline recovery page's Copy command and Copy all commands buttons are at least 44px high and do not animate under reduced-motion preference.
- [ ] Open and dismiss both confirmation and release-password dialogs. Confirm focus enters the dialog, stays usable, and returns to the invoking control.
- [ ] Test a Bluetooth keyboard: skip link, logical Tab order, visible focus, Enter/Space activation, and Escape dismissal of the glass Appearance menu.
- [ ] Open the Appearance and source-branch menus, then use Tab to move focus outside each menu. Confirm each closes, its trigger reports `aria-expanded=false`, and keyboard focus remains on the next logical control.
- [ ] Set Android display/font scaling to 200% and confirm labels, dialogs, buttons, and build results remain usable without horizontal scrolling.
- [ ] Test portrait and landscape on a narrow phone and a tablet/foldable width.
- [ ] Review text, controls, status chips, and focus indicators for contrast in System, Light, and Dark themes.
- [ ] Verify glass surfaces (workflow panel, cards, update bar, menus, settings and dialogs) remain translucent but readable in both Light and Dark themes, with visible inner rim borders. Confirm portalled fixed-position menus stay within the visible viewport while scrolling, rotating, and showing the keyboard.
- [ ] Confirm glass styling degrades to sufficiently opaque surfaces when backdrop-filter is unavailable and remains comfortable with Android's reduced-motion setting.
- [ ] Exercise several workflow and workspace-tool transitions in both themes. Confirm motion is smooth without flashes, large layout jumps or sustained GPU load; verify all non-essential motion is suppressed when Android's Reduce animations/Remove animations setting or browser reduced-motion emulation is enabled.
- [ ] Watch the build activity rail while a real Gradle build runs, then verify it settles into the correct success/failure/cancelled state. Confirm no numeric percentage is shown unless the build tool provides a trustworthy value.

## Keystore lifecycle and local verification

- [ ] With a disposable test project, create a new JKS key from the Release signing panel. Confirm the generated key is registered, password fields clear, and no password is written to profile/state/log files.
- [ ] Confirm the new-key warning explains that a different certificate normally cannot update an already-installed app.
- [ ] Export the test key to Android shared storage. Confirm the exported file matches the private Termux copy and a second export refuses to overwrite it.
- [ ] Confirm encrypted Backup & Restore includes the private signing keystore.
- [ ] Select **Run project validation before this build** for a test project. Verify configured Gradle validation tasks run first, a validation failure prevents the build, and the checkbox is hidden for GitHub Actions and standalone Validation.
- [ ] From Workspace tools, run **DevConsole verification**. Confirm the local verification job shows output and does not dispatch a GitHub Actions workflow.

## Signing, artifacts, and installer hand-off

- [ ] Use a non-production test keystore for the test pass. Confirm the keystore remains in private Termux app storage and passwords are never shown in logs.
- [ ] Build a Debug APK and verify the file appears in Android Downloads with the expected versioned name.
- [ ] Open the APK from Downloads and verify Android presents the expected package-installer confirmation. Do not grant unknown-app installation permission automatically.
- [ ] With `termux-tools` installed and Termux file sharing enabled, test **Try Open Installer**. Without `termux-tools`, confirm the app gives a clear optional-dependency message and the APK remains available in Downloads.
- [ ] Confirm a failed export does not turn a successful Gradle build into a failed build; use the Result screen's retry action.
- [ ] Confirm local artifact downloads remain inside the recorded build worktree and reject missing or path-escaping files.
- [ ] Dispatch a test GitHub workflow. Confirm Recent Builds links to the newly-created matching run, not a prior run on the same branch; download remote artifacts from that GitHub run.
- [ ] Confirm a Release dispatch from a branch other than the profile's configured `GITHUB_RELEASE_REF` is blocked with the configured ref named in the message.

## Sign-off

- Result: Pass / Fail / Blocked
- Issues and screenshots:
- Follow-up owner:


## Security-hardening acceptance (manual; not yet executed)

- [ ] Import a disposable repository and inspect it before granting execution trust. Confirm the consent names the exact repository, branch and commit, explains that imported Gradle code runs with Termux-user permissions, and does not call it a sandbox.
- [ ] Confirm an untrusted import cannot run a Gradle task, preparation helper that executes project code, or local Release signing operation before affirmative trust.
- [ ] Grant trust, then change the contents of an untracked `build.gradle` or init script without renaming it. Confirm the trust state is revoked and the next build requires renewed consent.
- [ ] Change an untracked symlink target and confirm trust is revoked. Test tracked edits, branch/commit changes and re-import reset behavior.
- [ ] Use a disposable test Gradle task to inspect only the names/presence of selected child environment variables. Confirm DevConsole/GitHub/cloud/SSH credential variables and signing values are absent from ordinary builds; never print actual environment values.
- [ ] Attempt a local Release without signing consent and confirm it is blocked. Accept the explicit signing-risk consent only for a disposable trusted project and verify secrets never appear in Gradle command text, log files, diagnostics or project files.
- [ ] Configure an expected Release certificate fingerprint. Confirm a matching Release signer is accepted, a mismatching signer fails closed, malformed fingerprints are rejected, and Debug output is not compared to the production Release pin.
- [ ] Build a valid APK with real installed Android SDK Build Tools. Confirm ZIP integrity, `zipalign -c -v 4`, `apksigner verify --verbose --print-certs`, metadata and SHA-256 appear in the job manifest. Confirm missing tools produce incomplete validation rather than success.
- [ ] Build a valid AAB and run the supported bundletool/JAR signature checks. Confirm malformed, unsigned or wrong-signer bundles are rejected. Record exact tool versions and certificate fingerprints.
- [ ] Leave an old Release APK/AAB in the output directory, then run Debug, failed Release and no-op builds. Confirm only files changed by the current job appear in its artifact list and download links.
- [ ] Inject restore failures in a disposable Termux environment at each filesystem stage and during package/JDK restoration. Confirm the journal and recovery report distinguish restored filesystem roots from external package-manager operations.
- [ ] Test an archive exceeding the compressed-size limit, member/path/depth quotas, duplicate paths, expansion-ratio limit and actual expanded-byte cap. Confirm rejection occurs before live files are replaced.
- [ ] Fill the job queue to the configured limit and submit a duplicate/overflow job. Confirm the UI/API reports the rejection without creating extra waiting threads.
- [ ] Generate more than 4 MiB of CLI output and server build output. Confirm the saved log remains bounded during execution, contains the truncation marker and retains recent output.
- [ ] Preview diagnostics and independently exclude logs, history and repository metadata. Confirm fake tokens, URL credentials, paths and PEM material remain redacted.
- [ ] Import projects with Groovy/Kotlin DSL, version catalogs, variables, flavors, placeholders and multiple modules. Confirm static estimates show source/confidence and ambiguous/new AGP versions remain unknown until verified.
- [ ] Verify mobile layout, keyboard focus, screen-reader labels/status announcements, Light/Dark themes, backdrop-filter fallback and reduced-motion behavior after the UI changes.
