# DevConsole documentation index

_Last reviewed: 2026-11-11 · Canonical branch: `main` · Active implementation branch: `feat/studio-11-out-of-10-ux-overhaul`_

## Project boundary

Android Termux DevConsole is a reusable Termux tool for managing Android/Gradle projects. It is separate from the LocalVault Android app. The tracked `profiles/localvault.example.conf` is only a sample consumer profile; it must not make the shared CLI, server or dashboard depend on LocalVault-specific paths, package IDs, signing variables or branch names.

## Maintained documentation

- [README](../README.md) — installation, requirements, command entry points, project profiles, workflow, signing, safety and feature overview.
- [Engineering audit](../AUDIT.md) — product/UX/engineering findings, current branch review, validation boundary and follow-up risks.
- [LocalVault / DevConsole parity audit](LOCALVAULT_DEV_CONSOLE_PARITY_AUDIT.md) — source inventory, design-system comparison, contextual-action review, implementation log and verification gaps.
- [Contributing guide](../CONTRIBUTING.md) — source checks, browser tests, project-genericity and security rules.
- [Publishing guide](../PUBLISH.md) — Termux maintainer setup, authenticated GitHub workflow, branch/PR flow and secret-handling rules.
- [Branch protection guide](BRANCH-PROTECTION.md) — recommended GitHub rules for the canonical `main` branch; the document does not itself enable protection.
- [Android device acceptance checklist](DEVICE-ACCEPTANCE.md) — manual Termux, browser, TalkBack, appearance, offline recovery, Downloads and Package Installer checks.
- [Studio usage guide](USAGE-GUIDE.md) — complete standalone guide mirrored in the dashboard's Workspace tools.
- [Studio design system](STUDIO-DESIGN-SYSTEM.md) — UI tokens, shared component rules, responsive and accessibility standards, and the external dashboard asset architecture.
- [Encrypted Termux backup and restore](TERMUX-BACKUP-RESTORE.md) — manual GPG AES-256 local/GitHub snapshots and recovery after uninstall/reinstall.

## Documentation presented by the application

The Android-facing product here is a local Termux/browser tool, not an APK. Its user help is shipped as static web content:

- **Dashboard shell and screens:** [`web/index.html`](../web/index.html), with generated runtime bundles in [`web/studio.css`](../web/studio.css) and [`web/studio.js`](../web/studio.js). Maintained stylesheet source lives in [`web/styles/`](../web/styles/), while the ordered dashboard script fragments live in [`web/studio-src/`](../web/studio-src/). Regenerate or verify both shipped bundles with [`tools/build-studio-assets.py`](../tools/build-studio-assets.py); the installer and self-updater continue to ship one CSS file and one JavaScript file. and behavior in [`web/studio.js`](../web/studio.js). The server and installer ship all three as one runtime. Server-side diagnostic redaction and GitHub Actions run correlation are isolated in [`web/diagnostics_export.py`](../web/diagnostics_export.py) and [`web/workflow_runs.py`](../web/workflow_runs.py), and are installed/staged with the server. In-dashboard help remains under **Workspace tools → How to use Studio**. It covers setup, the five-step flow, signing, results, workspace tools, encrypted backup/restore, source updates and offline recovery. Keep its content synchronized with [`docs/USAGE-GUIDE.md`](USAGE-GUIDE.md).
- **Offline recovery page:** [`web/offline.html`](../web/offline.html). The service worker caches this page, manifest and icon only. It shows the red/orange **OFFLINE · DEVCONSOLE UNAVAILABLE** banner, a copyable `android-devconsole --web` launch command, and a copyable update/reinstall sequence. It does not cache project data or wake Termux.
- **CLI help:** [`bin/android-devconsole`](../bin/android-devconsole), the `--help` / `-h` output. Keep command names and safety statements aligned with the README and usage guide.
- **Installer output:** [`install.sh`](../install.sh), which prints the installed commands, Widget shortcut, profile directory and loopback-only reminder.

## Automated documentation and UI checks

- [Chromium dashboard tests](../tests/dashboard-browser-test.py) exercise the five-step dashboard, workflow entrance motion, terminal build-activity state, in-app guide navigation, offline recovery page, touch target size, reduced-motion behavior, theme/keyboard behavior, responsive layouts and glass overlays.
- [Local verification script](../tools/devconsole-local-checks.sh) runs shell/Python syntax checks, API/integration/security tests, JavaScript syntax checks and the Chromium dashboard suite when Playwright and Chromium are installed. The [DevConsole tests workflow](../.github/workflows/tests.yml) now provisions those tools and runs the same script on pushes to `main` and the current Studio overhaul branch, pull requests targeting `main` and manual dispatch. It uploads the mobile/desktop PNG screenshots as a short-lived workflow artifact.
- [Smoke/integration tests](../tests) cover CLI setup, worktrees, signing, network modes, server state, updater behavior, job history and related security invariants.

## What must be updated together

| Change | Update |
|---|---|
| Dashboard workflow, labels, profile settings or signing behavior | `README.md`, `docs/USAGE-GUIDE.md`, in-dashboard help in `web/index.html`, and `AUDIT.md` when a finding or validation boundary changes |
| Offline recovery wording, command sequence, banner, colors or clipboard behavior | `web/offline.html`, `README.md`, `docs/USAGE-GUIDE.md`, in-dashboard help in `web/index.html`, `docs/DEVICE-ACCEPTANCE.md`, browser tests and this index if the surface changes |
| Installation, dependency or CLI options | `install.sh`, `bin/android-devconsole`, `README.md`, `PUBLISH.md` and the CLI entry in this index |
| CI/test coverage or branch policy | `CONTRIBUTING.md`, `docs/BRANCH-PROTECTION.md`, `AUDIT.md` and `.github/workflows/tests.yml` as needed |
| User/device acceptance or visual accessibility | `docs/DEVICE-ACCEPTANCE.md`, `docs/USAGE-GUIDE.md`, in-dashboard help and browser tests |

## Review rules

1. Treat source code and current test results as authoritative; documentation must describe observed behavior, not intended behavior.
2. Keep the README, standalone Studio guide and in-dashboard guide aligned whenever visible workflow behavior changes.
3. Keep the offline HTML page, its two copy-button command strings, the standalone/in-dashboard instructions and browser assertions synchronized.
4. Do not describe the sample LocalVault profile as part of DevConsole itself.
5. Distinguish browser/CI validation from physical Android acceptance. A successful CI run does not prove TalkBack, Android Downloads or Package Installer behavior on a device.
6. Review the rendered Markdown and the five-step mobile guide at phone and desktop widths after editing.
