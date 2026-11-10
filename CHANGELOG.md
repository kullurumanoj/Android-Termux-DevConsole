# Changelog

## Unreleased — Complete Android development environment backup

- Full encrypted backups now include the installed Android SDK at `$PREFIX/opt/android-sdk`, all discovered platforms and Build Tools versions, command-line tools, SDK licenses/package metadata, and custom ARM64 tools/wrappers.
- SDK manifests record component revisions, architecture, required paths, native-tool checksums and portable path metadata. Original Google x86-64 binaries remain preserved alongside compatible ARM64 replacements.
- Gradle Wrapper and DevConsole distribution ZIPs and extracted installations are included and checksummed; disposable dependency caches, daemon state and build outputs remain excluded.
- Restore validates the SDK in a staging directory and uses a rollback-aware directory swap. It reconstructs paths for the current Termux PREFIX, validates both Java and Javac before changing Java selection, and reports missing repository packages/distributions.
- Added `doctor --toolchain` checks for SDK/JDK/Gradle/native tool operation, AAPT2 resource compilation and zipalign verification, plus an optional offline Android debug-build test.
- Added a full-backup default and explicit `--lightweight` option, preflight storage estimates/free-space checks, dashboard verification controls, regression tests and recovery documentation.
- Preserved format-version-1 snapshot reading. The Termux app, add-on APKs, Android Studio, system images, disposable dependency caches and build artifacts remain outside the archive.

Validation of physical restore and the PodLink build is still required before this feature is considered complete.
