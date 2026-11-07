# Maintainer workflow from Termux

This guide covers cloning, installing and publishing changes to the existing Android Termux DevConsole repository. The repository is already initialized on GitHub; do **not** run `git init` or add a second `origin`.

Repository: <https://github.com/kullurumanoj/Android-Termux-DevConsole>  
Canonical branch: `main`

## 1. Install the Termux prerequisites

Use Termux from the same distribution source as its add-ons:

```bash
pkg update
pkg install -y git gh python
# Optional: only when using SSH remotes or direct Android APK installer hand-off
pkg install -y openssh termux-tools
```

The DevConsole installer checks required commands and can offer to install missing Termux packages. OpenSSH (SSH remotes/key setup) and termux-tools (direct APK installer hand-off) are optional; missing either does not block the dashboard, builds or APK export to Downloads. `dialog` is also optional; the mobile browser dashboard is the primary interface.

## 2. Clone and install

The repository is private. Authenticate GitHub CLI before cloning; HTTPS through gh avoids requiring SSH key setup:

```bash
gh auth login --hostname github.com --git-protocol https --web
gh auth setup-git
cd "$HOME"
gh repo clone kullurumanoj/Android-Termux-DevConsole
cd Android-Termux-DevConsole
git switch main
git pull --ff-only origin main
bash install.sh
```

Launch the dashboard with:

```bash
android-devconsole
```

The dashboard binds to `127.0.0.1` only. Do not change it to listen on Wi-Fi or a public interface.

## 3. Optional dedicated GitHub SSH setup

For authenticated pushes, open the legacy terminal menu:

```bash
android-devconsole --terminal
```

Choose **Generate a dedicated GitHub SSH key / configure host alias**. DevConsole creates a separate key without replacing existing SSH keys and configures the `github.com-devconsole` host alias.

Add only the displayed public key (the `.pub` file) at <https://github.com/settings/keys>. Never share or upload the private key. Return to Studio and use **Test GitHub SSH**. Continue after GitHub confirms authentication.

After SSH is configured, change this repository's remote once:

```bash
cd "$HOME/Android-Termux-DevConsole"
git remote set-url origin git@github.com-devconsole:kullurumanoj/Android-Termux-DevConsole.git
git remote -v
```

HTTPS remains a valid option; SSH is not required to run DevConsole.

## 4. Publish a change

Use a feature branch and a pull request into `main`:

```bash
cd "$HOME/Android-Termux-DevConsole"
git switch main
git pull --ff-only origin main
git switch -c docs/describe-your-change
# Edit files, then review what will be committed:
git status --short
git diff
git add README.md AUDIT.md CONTRIBUTING.md PUBLISH.md docs/
git diff --cached
git commit -m "Update DevConsole documentation"
git push -u origin docs/describe-your-change
```

Open a pull request with base `main`. Wait for the **DevConsole tests / shell-tests** check, review the rendered Markdown and diff, then merge according to the repository's branch rules. For non-documentation changes, stage only the intended files rather than copying the example command verbatim.

For subsequent updates:

```bash
git switch main
git pull --ff-only origin main
```

## 5. Keep secrets and consumer profiles out of Git

- `profiles/localvault.example.conf` is a sample consumer profile for the separate `kullurumanoj/LocalVault` project. Its `GITHUB_REPO` and LocalVault-specific signing variable names are intentional example values; DevConsole itself must remain generic.
- Add your own machine-specific profiles under `~/.config/android-devconsole/profiles/`, not to the repository.
- Never commit keystores, passwords, GitHub tokens, private SSH keys, local signing state, build outputs, Gradle caches or logs.
- The repository's `.gitignore` excludes common signing-key and environment-file patterns, but always inspect `git status --short` before committing.

See [README.md](README.md) for installation and feature documentation, [docs/DOCUMENTATION-INDEX.md](docs/DOCUMENTATION-INDEX.md) for the maintained documentation map, [docs/USAGE-GUIDE.md](docs/USAGE-GUIDE.md) for the detailed Studio walkthrough (also available in-app under Workspace tools → How to use Studio), [CONTRIBUTING.md](CONTRIBUTING.md) for required checks, and [docs/BRANCH-PROTECTION.md](docs/BRANCH-PROTECTION.md) for the recommended `main` branch rules.
