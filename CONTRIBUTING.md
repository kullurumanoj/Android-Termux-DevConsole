# Contributing

Keep Android Termux DevConsole generic. App-specific configuration belongs in user profiles under `~/.config/android-devconsole/profiles/`. The tracked `profiles/localvault.example.conf` is an optional consumer-profile example; do not make shared CLI/server/dashboard behavior depend on LocalVault-specific paths, package IDs, branch names or signing variables.

## Before opening a change

Run the same source-level checks as CI:

```bash
bash -n bin/android-devconsole install.sh tools/setup-aapt2-compat.sh tests/smoke-test.sh tests/termux-device-setup-test.sh tests/signing-integration-test.sh tests/gradle-network-mode-test.sh tests/aapt2-compat-test.sh
python3 -m py_compile web/server.py web/update_support.py tests/dashboard-test.py tests/dashboard-browser-test.py tests/update-test.py tests/github-run-correlation-test.py tests/job-history-test.py
python3 - <<'PY'
import re
import subprocess
import tempfile
from pathlib import Path

html = Path("web/index.html").read_text(encoding="utf-8")
scripts = re.findall(r"<script>(.*?)</script>", html, flags=re.DOTALL)
if len(scripts) != 1:
    raise SystemExit(f"Expected one inline Studio script, found {len(scripts)}")
for source in (scripts[0], Path("web/sw.js").read_text(encoding="utf-8")):
    with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8") as script:
        script.write(source)
        script.flush()
        subprocess.run(["node", "--check", script.name], check=True)
PY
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

The Chromium dashboard regression suite is also required by GitHub Actions:

```bash
python3 -m pip install playwright
python3 -m playwright install chromium
python3 tests/dashboard-browser-test.py
```

Run it locally where Playwright and Chromium are available. A green source-level CI run does not replace the Android device checklist in [docs/DEVICE-ACCEPTANCE.md](docs/DEVICE-ACCEPTANCE.md).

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
