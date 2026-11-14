# Contributing

Keep Android Termux DevConsole generic. App-specific configuration belongs in user profiles under `~/.config/android-devconsole/profiles/`. The tracked `profiles/localvault.example.conf` is an optional consumer-profile example; do not make shared CLI/server/dashboard behavior depend on LocalVault-specific paths, package IDs, branch names or signing variables.

## Before opening a change

Run the same full verification command used by the **DevConsole tests** GitHub Actions workflow:

```bash
bash tools/devconsole-local-checks.sh

After editing the modular CLI or dashboard source fragments, regenerate the committed runtime files with `python3 tools/build-devconsole-assets.py --write`. Run `python3 tools/build-devconsole-assets.py --check` to verify that `bin/android-devconsole`, `web/studio.css` and `web/studio.js` exactly match their ordered source fragments.
```

The script checks shell and Python syntax, dashboard/service-worker JavaScript, installer and signing safety, Gradle network/distribution handling, Termux device setup, dashboard API/concurrency, project import, updater behavior, GitHub run correlation and bounded job history. It also runs the mobile/desktop Chromium suite when Playwright and Chromium are installed.

GitHub Actions provisions Python, Node.js, Java/keytool, Playwright and Chromium before running this script. It retains the generated dashboard screenshots as a downloadable workflow artifact. A green CI run does not replace the Android device checklist in [docs/DEVICE-ACCEPTANCE.md](docs/DEVICE-ACCEPTANCE.md).

## Project and security rules

- Keep app-specific configuration in user profiles. Treat the LocalVault profile as an example, not a runtime dependency.
- Do not add real keystores, passwords, personal checkout paths, signing state, build outputs, Gradle caches or logs.
- Preserve safe Git behavior: no hard resets, clean operations, force pushes, automatic merges or branch switching in managed application checkouts.
- Keep the dashboard loopback-only. Do not add arbitrary shell execution or weaken request-origin, token or Content Security Policy protections.
- Add regression tests for security-sensitive behavior, updater rollback, credential handling, artifact path validation, cancellation and retention changes.
- Update the README, audit report and `docs/USAGE-GUIDE.md` when behavior, configuration, test coverage or release requirements change.
- Keep the in-app **Workspace tools → How to use Studio** content in `web/index.html` synchronized with the standalone usage guide.
- Keep `web/offline.html` and the offline-recovery sections in both usage guides synchronized when recovery instructions, command strings, clipboard behavior or visual status treatment change.
- Use `docs/DOCUMENTATION-INDEX.md` to find the maintained Markdown, in-dashboard help, offline page and validation references.
- Add or update browser regression coverage when the guide entry point or documented UI flow changes.
