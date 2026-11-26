# Changelog

## Unreleased — AGP 9.5 compatibility and Termux JDK discovery

- Recognize Android Gradle Plugin 9.5.x as requiring Gradle 9.6.0 and JDK 17, matching Android Developers compatibility documentation.
- Bump the JDK helper API to version 4 so an installed version-3 helper is atomically refreshed from the recorded source checkout by the existing self-repair mechanism.
- Add regression tests for AGP 9.5.2 / Gradle 9.6.0 / Java 17, rejection of Gradle 9.5.0 with AGP 9.5.2, Termux \`$PREFIX/lib/jvm/java-17-openjdk\` discovery, version-3 helper repair, and stale saved project paths.
- Improve stale-path diagnostics without silently rewriting project profiles or moving project data.

## Unreleased — Larger encrypted Termux snapshots

- Raise the local restore archive-entry ceiling to 200,000 while retaining a finite resource guard; do not disable archive-entry protection.
- Add regression coverage proving both full archive preflight and metadata-only inspection enforce the same ceiling. The portable recovery helper inherits the updated source.


## Unreleased — Tab-isolated navigation and build-run recovery

- Persist workflow/tool navigation and the selected project in browser-tab session state. Fresh dashboard launches start at Project/Home instead of reopening a previous Settings/tools screen; same-tab reloads preserve their screen, and active builds still reattach by run ID.
- Keep a unique server-generated job/run ID per build and restore only the ID belonging to the current tab and selected project. Treat the server's job record as the source of truth; preserve an ID through transient connection loss and show an unknown state instead of claiming a stale run is still active.
- Detect duplicated tabs that copied session storage and assign the new tab a fresh identity, navigation state and build pointer so it cannot inherit or redirect to the original tab's workflow.
- Keep polling and UI recovery tab-local, and add regression coverage for Home/Build restoration, duplicate-tab isolation, independent run IDs and a long-running build not blocking another project's build.
- Stream short build-log writes immediately instead of buffering until a 64 KiB read fills; add a live-output regression test.
- Run dashboard CLI operations under detached, file-backed job runners that survive HTTP-server restarts. Persist runner/CLI/Gradle process-group PIDs, heartbeat, last output and exit status without writing signing credentials to the launch spec.
- Reattach dashboard job history and live log tails to surviving runners after a server restart; allow cancellation of detached jobs after reconnection.
- Automatically restart an exited or unresponsive HTTP worker with bounded backoff only when every active job is detached or finished. Block recovery for legacy in-process jobs rather than risking their Gradle processes.
- Capture Android process/cgroup memory pressure and OOM counters, and include detached runner state in redacted diagnostics exports.


## Unreleased — Offline build recovery and diagnostics capture

- Record browser online/offline transitions, page lifecycle changes, JavaScript errors, API disconnects and build recovery events in a bounded per-tab queue; upload those events when the local dashboard reconnects.
- Add **Download diagnostics** to Build history. The ZIP contains server runtime/crash logs, browser diagnostics, recent dashboard job logs, CLI Gradle logs and bounded job metadata; it does not intentionally collect keystore bytes or signing passwords.
- Write local build-worker output directly to its private durable log file while Studio tails that file for live progress. A lost browser connection or stopped dashboard reader no longer closes the Gradle output pipe.
- Always return a tab with a remembered build ID to its Build screen on reload or foreground resume, even if its saved navigation was Home or Workspace tools; new and duplicated tabs remain isolated.
- Add server signal/exception logging and regression coverage for diagnostics ingestion, bundle export and Build-screen restoration after reconnection.
- Run the dashboard under a separate local supervisor that records heartbeats, process/memory snapshots, HTTP health degradation/recovery, exact child exit codes/signals and stale-session recovery.
- Capture on-demand all-thread Python stack snapshots when the server process remains alive but its health endpoint stops responding; include lifecycle journal and supervisor state in the redacted diagnostics ZIP.
- Install and preserve the supervisor through both the normal installer and the self-updater, with local regression coverage for clean shutdown, non-zero exits, SIGKILL, and interrupted previous sessions.

## Unreleased — Resource-scoped operation scheduling and GitHub import concurrency

- Replace the blanket job exclusion with project-scoped, independent and global operation locks. Different projects can continue building in parallel; same-project work is serialized; shared Termux maintenance remains exclusive.
- Queue conflicting requests automatically, expose the blocker and queue state in job history, and allow queued operations to be cancelled without launching their worker.
- Allow GitHub repository imports and read-only device checks while unrelated project builds are running; guard profile import/removal and project-job admission with a shared registry lock.
- Add integration coverage for same-project queuing, independent operation concurrency and global maintenance ordering.

## Unreleased — JDK-gated local builds and contextual JDK progress

- Keep Start build disabled until the selected project's JDK detection and verification are complete; continue blocking for missing toolchains, unsaved JDK preferences, active installation/repair, Release signing prerequisites and unavailable GitHub workflows.
- Centralize Start build readiness so build refresh, failure, recovery and Release UI updates cannot accidentally re-enable local builds before Java is ready.
- Mount Termux JDK installation and its streamed output inside the Java version panel instead of the generic bottom-of-Step-4 operation location.


## Unreleased — Compact source update controls and pinned JDK diagnostics

- Move Check and Update into the always-visible Studio update row; keep branch selection, last-updated metadata and technical details inside a compact Manage popover.
- Keep Check available when branch discovery fails so users can retry without opening Manage.
- Infer a JDK major from conventional installation-directory names when executables fail before reporting a version, allowing the resolver to identify the actual pinned-JDK failure and avoid a repeated no-op package install.


## Unreleased — TUR-aware JDK recovery and diagnostics

- Detect enabled TUR APT components, identify when the main `tur` component is missing, and show the standard repository recovery steps when the project-compatible OpenJDK package cannot be discovered.
- Refuse to repeat a no-op installation of an already-installed OpenJDK version whose compiler health check failed; choose another published compatible JDK when available.
- Preserve actionable `java`, `javac`, `jlink`, compile and runtime probe output, and show rejected JDK candidate reasons in the Step 4 dashboard.
- Bumped the JDK helper API so existing Termux installations atomically refresh the updated resolver; added regression coverage for TUR component parsing and failed-JDK package selection.


## Unreleased — Product-wide Studio UX and runtime refactor

- Reworked the five-stage mobile build workflow, compacted Studio source-update controls, moved project removal into a secondary action disclosure, and made the active workflow step easier to scan.
- Simplified build-mode wording and made Java compatibility controls conditional on local execution; GitHub Actions builds no longer present local Java configuration as an actionable task.
- Rebuilt Backup & Restore around separate expandable create/restore flows, with concise encryption safety guidance and technical inventory, verification and recovery details available on demand.
- Established a consistent light/dark visual layer for project, branch, prepare, build, result, workspace tools, history, device readiness and backup surfaces.
- Extracted the dashboard CSS and JavaScript into versioned runtime assets. The server, transactional installer and self-updater now serve, install, validate and roll back these assets together.
- Expanded browser, API, updater and installer checks for Java-mode visibility, backup disclosures, mobile/desktop overflow and external asset delivery. Physical Android/TalkBack verification remains a separate release gate.

## Unreleased — JDK panel UX and selectable backup folders

- Reworked the Project JDK panel into a responsive, consistent section with a compact status header, clear details area and action buttons that appear only when relevant.
- Added a shared-storage folder browser and a custom destination path for local encrypted backups. Blank continues to use `~/storage/shared/TermuxPortable`; GitHub backup keeps its local copy in the same selected folder.
- Enforced a shared-storage-only boundary for custom backup destinations and local restores, rejecting Termux-private paths and paths that resolve outside Android shared storage.
- Recovery notes now point to the exact selected folder, so custom-location backups remain restorable after reinstalling Termux; restore accepts either a snapshot file or a folder containing snapshots.
- The DevConsole self-updater now validates and installs the updated portable backup utility together with the dashboard and CLI.
- Added tests for custom destinations, private-path rejection, restore-path validation, folder browsing, updater packaging and dashboard controls. Device-level visual and restore verification remains outstanding.

## Unreleased — Step 4 JDK layout and custom backup locations

- Reworked the Project JDK card into a responsive status/settings/details/actions layout. Manual override fields, repair/install actions and feedback now stack cleanly on narrow screens and remain aligned on wider screens.
- Added a shared-storage folder browser for both backup destination and local restore selection. Custom backup destinations are accepted only inside Android shared storage; relative paths resolve from shared storage and new folders are created as needed.
- Local and GitHub backups write the encrypted archive, checksum, standalone restore utility and recovery note into the selected folder. The recovery note includes the exact selected path; local restore can select the newest archive in a chosen folder.
- Added dashboard layout assertions and retained regression coverage for default/custom paths, path traversal, symlink escapes, folder restore selection and portable recovery notes.

## Unreleased — Self-repairing JDK toolchain

- The self-updater now validates and installs `tools/jdk_manager.py`, and the full installer records its source checkout so missing or outdated helper copies can be restored atomically using an explicit manager API version.
- Step 4 can install only the Termux OpenJDK package versions required by the selected project's Gradle runtime and declared Java toolchains after explicit confirmation; pinned daemon JVM requirements are respected.
- The installer discovers packages from the configured Termux repositories at runtime, does not run `pkg upgrade`, does not rewrite project Gradle/AGP versions, and blocks local builds until every declared Java toolchain is available.
- Added coverage for package discovery/selection, missing-helper restoration, stale-helper replacement, updater rollback and dashboard maintenance actions. Physical Termux installation and local PodLink build verification are still required.

## Unreleased — Project-aware JDK management

- Added a shared JDK manager that discovers installed JDKs and verifies `java`, `javac`, a real compile/run probe and `jlink` when available.
- Local builds now resolve Java per project from its Gradle Wrapper and Android Gradle Plugin compatibility. Auto mode chooses the newest healthy compatible JDK; the optional manual override is saved to that project profile.
- Debug, Validate and local Release builds share the same resolver, so the dashboard no longer relies on a stale `JAVA_HOME` inherited by its long-running server.
- Added separate reporting for Java toolchains and Kotlin bytecode targets, plus an early compatibility error when an Android Gradle Plugin and wrapper version do not match.
- Added JDK manager unit tests, installed-helper staging and dashboard controls for Auto/manual project selection.

## Unreleased — Complete Android development environment backup

- Full encrypted backups now include the installed Android SDK at `$PREFIX/opt/android-sdk`, all discovered platforms and Build Tools versions, command-line tools, SDK licenses/package metadata, and custom ARM64 tools/wrappers.
- SDK manifests record component revisions, architecture, required paths, native-tool checksums and portable path metadata. Original Google x86-64 binaries remain preserved alongside compatible ARM64 replacements.
- Gradle Wrapper and DevConsole distribution ZIPs and extracted installations are included and checksummed; disposable dependency caches, daemon state and build outputs remain excluded.
- Restore validates the SDK in a staging directory and uses a rollback-aware directory swap. It reconstructs paths for the current Termux PREFIX, validates both Java and Javac before changing Java selection, and reports missing repository packages/distributions.
- Added `doctor --toolchain` checks for SDK/JDK/Gradle/native tool operation, AAPT2 resource compilation and zipalign verification, plus an optional offline Android debug-build test.
- Added a full-backup default and explicit `--lightweight` option, preflight storage estimates/free-space checks, dashboard verification controls, regression tests and recovery documentation.
- Preserved format-version-1 snapshot reading. The Termux app, add-on APKs, Android Studio, system images, disposable dependency caches and build artifacts remain outside the archive.

Validation of physical restore and the PodLink build is still required before this feature is considered complete.
