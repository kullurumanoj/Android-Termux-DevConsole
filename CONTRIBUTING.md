# Contributing

Keep Android Termux DevConsole generic. App-specific configuration belongs in user profiles under `~/.config/android-devconsole/profiles/`, not in the shared scripts or tracked example profile unless it is explicitly a reusable example.

Before opening a change, run:

```bash
bash -n bin/android-devconsole install.sh tests/smoke-test.sh tests/signing-integration-test.sh
python3 -m py_compile web/server.py tests/dashboard-test.py
bash tests/smoke-test.sh
bash tests/signing-integration-test.sh
```

Do not add real keystores, passwords, personal checkout paths, signing state, build outputs, Gradle caches or logs. Preserve safe Git behavior: no hard resets, clean operations, force pushes, automatic merges or branch switching in managed application checkouts.
