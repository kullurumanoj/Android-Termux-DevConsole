# Publish this project to GitHub from Termux

Repository: https://github.com/kullurumanoj/Android-Termux-DevConsole
Default branch: `main`

The repository was created empty. Follow these steps once, in order.

## 1. Download and extract the project

Download `Android-Termux-DevConsole-GitHub-ready.zip` on your Android phone. In Termux, run:

```bash
pkg update
pkg install -y unzip git openssh dialog python
termux-setup-storage
cd "$HOME"
unzip -o "$HOME/storage/downloads/Android-Termux-DevConsole-GitHub-ready.zip"
cd "$HOME/Android-Termux-DevConsole"
```

When Android asks, allow Termux access to files. The commands extract the project into Termux's private home directory (not the shared Downloads folder), which is the right place for Git operations.

## 2. Install DevConsole

From the same directory, run:

```bash
bash install.sh
```

## 3. Set up SSH once

Open the legacy terminal menu for this one-time setup:

```bash
android-devconsole --terminal
```

Choose **Generate a dedicated GitHub SSH key / configure host alias**. Set a passphrase when prompted (recommended). DevConsole creates a dedicated key without replacing any existing SSH key, and configures the `github.com-devconsole` host alias.

The terminal menu displays the **public key** and copies it to the clipboard when Termux:API clipboard support is available. On your phone, open <https://github.com/settings/keys>, choose **New SSH key**, use a title such as `Termux DevConsole`, choose **Authentication Key**, paste the full public key line, and save it. Never share or upload the private key (the file without `.pub`).

Return to Termux, open the mobile dashboard with `android-devconsole`, and use **Test GitHub SSH**. Continue only after the dashboard confirms that GitHub successfully authenticated.

## 4. Push the project for the first time

Run these commands in Termux. Make sure you are in `~/Android-Termux-DevConsole`:

```bash
cd "$HOME/Android-Termux-DevConsole"
git init -b main
git add -A
git status --short
git commit -m "Initial Android Termux DevConsole"
git remote add origin git@github.com-devconsole:kullurumanoj/Android-Termux-DevConsole.git
git push -u origin main
```

The `git status --short` output should list the project files only. The `.gitignore` excludes common signing files (`.jks`, `.keystore`, `.p12`) and `.env` files. Do not add keystores, passwords, local signing state, or app-specific private configuration.

Open <https://github.com/kullurumanoj/Android-Termux-DevConsole> and verify that the README and project files appear. GitHub Actions will run the repository checks after the push.

If Git asks for your commit identity, set it once (use your own GitHub display name and email):

```bash
git config --global user.name "Your Name"
git config --global user.email "your-github-email@example.com"
```

## 5. Push future changes

After editing and testing the project, run these commands from `~/Android-Termux-DevConsole`:

```bash
git add -A
git status --short
git commit -m "Describe the change"
git push
```

Do not run `git init` or `git remote add` again after the first successful push.

## Important notes

- `profiles/localvault.example.conf` is a sample profile for managing the separate `kullurumanoj/LocalVault` app. Its `GITHUB_REPO` must stay `kullurumanoj/LocalVault`; it is not the DevConsole source remote.
- App profiles, signing state, keystores, credentials, Gradle caches and build logs belong outside this repository.
- This repository is the canonical source for DevConsole changes.
- The connected ChatGPT GitHub integration currently allows repository reads but returned HTTP 403 for write operations. The initial push above uses your Termux SSH key. For ChatGPT to push changes directly in future sessions, re-authorize its GitHub connection with **Contents: Read and write** access to this repository.
