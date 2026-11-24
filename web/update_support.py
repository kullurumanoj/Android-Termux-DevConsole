"""Safe self-update support for Android Termux DevConsole."""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPOSITORY = "kullurumanoj/Android-Termux-DevConsole"
API_ROOT = f"https://api.github.com/repos/{REPOSITORY}"
MAX_ARCHIVE_BYTES = 32 * 1024 * 1024
MAX_FILE_BYTES = 2 * 1024 * 1024
REQUIRED_FILES = ("bin/android-devconsole", "web/server.py", "web/dashboard_supervisor.py", "web/project_import.py", "web/project_security.py", "web/signer_policy.py", "web/diagnostics_export.py", "web/workflow_runs.py", "web/index.html", "web/studio.css", "web/studio.js", "web/offline.html", "web/sw.js", "web/update_support.py", "web/manifest.webmanifest", "web/app-icon.svg", "tools/gradle_distribution.py", "tools/job_runner.py", "tools/jdk_manager.py", "tools/termux_backup.py", "tools/keystore-manager.sh")


class UpdateError(RuntimeError):
    """An expected, user-displayable updater failure."""


def _github_token() -> str:
    """Read the existing GitHub CLI credential without persisting or logging it."""
    gh = shutil.which("gh")
    if not gh:
        raise UpdateError(
            "Private DevConsole updates require GitHub CLI (gh). "
            "Install it in Termux, then run `gh auth login`."
        )
    try:
        result = subprocess.run(
            [gh, "auth", "token", "--hostname", "github.com"],
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise UpdateError(
            "GitHub CLI is not authenticated. In Termux, run `gh auth login` "
            "with an account that can read kullurumanoj/Android-Termux-DevConsole."
        ) from exc
    token = result.stdout.strip()
    if not token:
        raise UpdateError(
            "GitHub CLI did not provide an authenticated token. "
            "In Termux, run `gh auth login` and retry."
        )
    return token


class _SafeGitHubRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Do not forward the GitHub API credential to a different redirect host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirected is not None:
            old_host = urllib.parse.urlsplit(req.full_url).hostname
            new_host = urllib.parse.urlsplit(newurl).hostname
            if old_host != new_host:
                redirected.remove_header("Authorization")
        return redirected


def _request(url: str, limit: int, timeout: int = 12) -> bytes:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Android-Termux-DevConsole-Updater",
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {_github_token()}",
        },
    )
    opener = urllib.request.build_opener(_SafeGitHubRedirectHandler())
    try:
        with opener.open(request, timeout=timeout) as response:
            data = response.read(limit + 1)
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403, 404):
            raise UpdateError(
                "GitHub denied access to the private DevConsole repository. "
                "Run `gh auth status` in Termux, then `gh auth login` if needed; "
                "the signed-in account must have repository read access."
            ) from exc
        raise UpdateError(f"GitHub request failed with HTTP {exc.code}.") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise UpdateError(f"Could not reach GitHub: {exc}") from exc
    if len(data) > limit:
        raise UpdateError("GitHub returned a file larger than the updater limit.")
    return data


def _valid_source_branch(branch: str) -> bool:
    return isinstance(branch, str) and bool(re.fullmatch(r"[A-Za-z0-9._/-]{1,120}", branch)) and not (
        branch.startswith("-") or ".." in branch or branch.endswith(("/", "."))
        or any(part in ("", ".", "..") for part in branch.split("/"))
    )


def read_install_state(state_path: Path) -> dict[str, str]:
    values = {"UPDATE_BRANCH": "main", "INSTALLED_SHA": "", "SOURCE_ROOT": ""}
    try:
        for line in state_path.read_text(encoding="utf-8").splitlines():
            key, separator, value = line.partition("=")
            if separator and key in values:
                values[key] = value.strip()
    except OSError:
        pass
    if not _valid_source_branch(values["UPDATE_BRANCH"]):
        values["UPDATE_BRANCH"] = "main"
    if not re.fullmatch(r"[0-9a-f]{40}", values["INSTALLED_SHA"]):
        values["INSTALLED_SHA"] = ""
    source_root = Path(values["SOURCE_ROOT"]).expanduser() if values["SOURCE_ROOT"] else None
    if (
        source_root is None
        or not source_root.is_absolute()
        or source_root.is_symlink()
        or not source_root.is_dir()
    ):
        values["SOURCE_ROOT"] = ""
    else:
        values["SOURCE_ROOT"] = str(source_root.resolve())
    return values


def _git_commit_metadata(commit_sha: str) -> tuple[str, str, str]:
    """Read commit metadata without downloading the changed-file diff."""
    raw = _request(f"{API_ROOT}/git/commits/{commit_sha}", 256 * 1024)
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise UpdateError("GitHub returned unreadable branch commit metadata.") from exc
    if not isinstance(payload, dict):
        raise UpdateError("GitHub returned invalid branch commit metadata.")
    committer = payload.get("committer", {})
    date = committer.get("date", "") if isinstance(committer, dict) else ""
    message = payload.get("message", "")
    first_line = message.splitlines()[0][:120] if isinstance(message, str) and message.splitlines() else ""
    html_url = payload.get("html_url", "")
    return (
        date if isinstance(date, str) else "",
        first_line,
        html_url if isinstance(html_url, str) else "",
    )


def _commit_metadata(commit_sha: str) -> tuple[str, str]:
    """Fetch lightweight Git commit metadata for a branch-list entry."""
    try:
        date, message, _url = _git_commit_metadata(commit_sha)
    except UpdateError:
        # Keep the branch picker usable when GitHub cannot supply optional labels.
        return "", ""
    return date, message

def list_source_branches(state_path: Path) -> dict:
    """List private repository branches without exposing the GitHub credential."""
    state = read_install_state(state_path)
    raw = _request(f"{API_ROOT}/branches?per_page=100", 2 * 1024 * 1024)
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise UpdateError("GitHub returned an unreadable source-branch list.") from exc
    if not isinstance(payload, list):
        raise UpdateError("GitHub did not return a valid source-branch list.")
    branches = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        name = item.get("name", "")
        commit = item.get("commit", {})
        sha = commit.get("sha", "") if isinstance(commit, dict) else ""
        details = commit.get("commit", {}) if isinstance(commit, dict) else {}
        committer = details.get("committer", {}) if isinstance(details, dict) else {}
        message = details.get("message", "") if isinstance(details, dict) else ""
        if not _valid_source_branch(name) or not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha):
            continue
        branches.append({
            "name": name,
            "sha": sha,
            "last_commit_at": committer.get("date", "") if isinstance(committer, dict) else "",
            "message": (message.splitlines()[0][:120] if isinstance(message, str) and message.splitlines() else ""),
            "installed": name == state["UPDATE_BRANCH"],
        })
    if not branches:
        raise UpdateError("No valid source branches were returned for the private DevConsole repository.")

    # GitHub's /branches response normally includes only the commit SHA and URL.
    # Resolve missing dates/messages from the commit endpoint so the UI can show
    # an accurate per-branch last-updated timestamp. Bound concurrency for larger repos.
    missing_metadata = [item for item in branches if not item["last_commit_at"] or not item["message"]]
    if missing_metadata:
        workers = min(8, len(missing_metadata))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            metadata = list(pool.map(lambda item: _commit_metadata(item["sha"]), missing_metadata))
        for item, (date, message) in zip(missing_metadata, metadata):
            if not item["last_commit_at"]:
                item["last_commit_at"] = date
            if not item["message"]:
                item["message"] = message

    branches.sort(key=lambda item: (item["name"] != state["UPDATE_BRANCH"], item["name"].casefold()))
    return {"installed_branch": state["UPDATE_BRANCH"], "branches": branches}


def _latest_commit(branch: str) -> dict:
    """Resolve a branch tip, then fetch its compact Git object metadata."""
    encoded_branch = urllib.parse.quote(branch, safe="")
    raw = _request(f"{API_ROOT}/branches/{encoded_branch}", 64 * 1024)
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise UpdateError("GitHub returned an unreadable update response.") from exc
    branch_commit = payload.get("commit", {}) if isinstance(payload, dict) else {}
    sha = branch_commit.get("sha", "") if isinstance(branch_commit, dict) else ""
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise UpdateError("GitHub did not return a valid source commit.")
    date, message, url = _git_commit_metadata(sha)
    if not url and isinstance(branch_commit, dict):
        branch_url = branch_commit.get("html_url", "")
        url = branch_url if isinstance(branch_url, str) else ""
    return {"sha": sha, "date": date, "message": message, "url": url}


def check_for_updates(state_path: Path, branch: str | None = None) -> dict:
    state = read_install_state(state_path)
    target_branch = branch if branch is not None else state["UPDATE_BRANCH"]
    if not _valid_source_branch(target_branch):
        raise UpdateError("Choose a valid DevConsole source branch.")
    latest = _latest_commit(target_branch)
    installed = state["INSTALLED_SHA"]
    return {
        "branch": target_branch,
        "installed_branch": state["UPDATE_BRANCH"],
        "branch_switch": target_branch != state["UPDATE_BRANCH"],
        "installed_sha": installed,
        "installed_short": installed[:7] if installed else "unknown",
        "latest_sha": latest["sha"],
        "latest_short": latest["sha"][:7],
        "latest_date": latest["date"],
        "latest_message": latest["message"],
        "latest_url": latest["url"],
        "update_available": bool(
            target_branch != state["UPDATE_BRANCH"] or not installed or latest["sha"] != installed
        ),
        "installed_version_known": bool(installed),
    }


def _read_archive_files(archive_data: bytes) -> dict[str, bytes]:
    found: dict[str, bytes] = {}
    try:
        with tarfile.open(fileobj=io.BytesIO(archive_data), mode="r:gz") as archive:
            for member in archive.getmembers():
                # GitHub archive files are rooted in one generated top-level directory.
                parts = member.name.split("/", 1)
                if len(parts) != 2:
                    continue
                relative = parts[1]
                if relative not in REQUIRED_FILES:
                    continue
                if not member.isfile() or member.issym() or member.islnk():
                    raise UpdateError(f"Refusing a non-regular update file: {relative}")
                if member.size < 1 or member.size > MAX_FILE_BYTES:
                    raise UpdateError(f"Update file size is invalid: {relative}")
                stream = archive.extractfile(member)
                if stream is None:
                    raise UpdateError(f"Could not read update file: {relative}")
                data = stream.read(MAX_FILE_BYTES + 1)
                if len(data) != member.size or len(data) > MAX_FILE_BYTES:
                    raise UpdateError(f"Update file is truncated or too large: {relative}")
                found[relative] = data
    except (tarfile.TarError, OSError) as exc:
        raise UpdateError("GitHub returned an invalid source archive.") from exc
    missing = sorted(set(REQUIRED_FILES) - set(found))
    if missing:
        raise UpdateError("The source archive is missing required files: " + ", ".join(missing))
    return found



def _validate_javascript_sources(dashboard_text: str, service_worker_text: str, log) -> None:
    """Syntax-check the external dashboard runtime and service worker when Node.js is available."""
    node = shutil.which("node")
    if not node:
        log("Node.js unavailable; repository CI performs the mandatory JavaScript syntax check.")
        return
    if not dashboard_text.strip():
        raise UpdateError("The downloaded dashboard runtime is empty.")
    for label, source in (("dashboard", dashboard_text), ("service worker", service_worker_text)):
        with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8") as stream:
            stream.write(source)
            stream.flush()
            try:
                subprocess.run([node, "--check", stream.name], check=True, capture_output=True, text=True, timeout=15)
            except subprocess.CalledProcessError as exc:
                detail = (exc.stderr or exc.stdout or "Syntax check failed").strip()[:500]
                raise UpdateError(f"The downloaded {label} JavaScript failed syntax validation: {detail}") from exc


def apply_update(
    cli_path: Path,
    server_path: Path,
    html_path: Path,
    update_support_path: Path,
    state_path: Path,
    branch: str,
    commit_sha: str,
    log,
) -> dict:
    if not _valid_source_branch(branch):
        raise UpdateError("The configured update branch is invalid.")
    if not re.fullmatch(r"[0-9a-f]{40}", commit_sha):
        raise UpdateError("The requested update commit is invalid.")

    log("Checking the selected GitHub commit…")
    latest = _latest_commit(branch)
    if latest["sha"] != commit_sha:
        raise UpdateError("The branch changed after the check. Check for updates again before applying.")

    log(f"Downloading source archive for {commit_sha[:7]}…")
    archive_data = _request(f"{API_ROOT}/tarball/{commit_sha}", MAX_ARCHIVE_BYTES, timeout=30)
    files = _read_archive_files(archive_data)

    # Validate both scripts before touching the installed files.
    try:
        cli_text = files["bin/android-devconsole"].decode("utf-8")
        server_text = files["web/server.py"].decode("utf-8")
        supervisor_text = files["web/dashboard_supervisor.py"].decode("utf-8")
        project_import_text = files["web/project_import.py"].decode("utf-8")
        project_security_text = files["web/project_security.py"].decode("utf-8")
        signer_policy_text = files["web/signer_policy.py"].decode("utf-8")
        diagnostics_export_text = files["web/diagnostics_export.py"].decode("utf-8")
        workflow_runs_text = files["web/workflow_runs.py"].decode("utf-8")
        update_text = files["web/update_support.py"].decode("utf-8")
        html_text = files["web/index.html"].decode("utf-8")
        studio_css_text = files["web/studio.css"].decode("utf-8")
        studio_js_text = files["web/studio.js"].decode("utf-8")
        offline_text = files["web/offline.html"].decode("utf-8")
        service_worker_text = files["web/sw.js"].decode("utf-8")
        manifest_text = files["web/manifest.webmanifest"].decode("utf-8")
        app_icon_text = files["web/app-icon.svg"].decode("utf-8")
        gradle_distribution_text = files["tools/gradle_distribution.py"].decode("utf-8")
        job_runner_text = files["tools/job_runner.py"].decode("utf-8")
        jdk_manager_text = files["tools/jdk_manager.py"].decode("utf-8")
        termux_backup_text = files["tools/termux_backup.py"].decode("utf-8")
        keystore_manager_text = files["tools/keystore-manager.sh"].decode("utf-8")
        manifest = json.loads(manifest_text)
        if manifest.get("name") != "DevConsole Studio" or manifest.get("start_url") != "/" or not manifest.get("icons"):
            raise UpdateError("The downloaded Studio app manifest did not pass validation.")
        if "<svg" not in app_icon_text or "</svg>" not in app_icon_text:
            raise UpdateError("The downloaded Studio app icon did not pass validation.")
        subprocess.run(["bash", "-n"], input=cli_text, text=True, check=True, capture_output=True, timeout=10)
        subprocess.run(["bash", "-n"], input=keystore_manager_text, text=True, check=True, capture_output=True, timeout=10)
        compile(server_text, str(server_path), "exec")
        compile(supervisor_text, "dashboard_supervisor.py", "exec")
        compile(project_import_text, "project_import.py", "exec")
        compile(project_security_text, "project_security.py", "exec")
        compile(signer_policy_text, "signer_policy.py", "exec")
        compile(diagnostics_export_text, "diagnostics_export.py", "exec")
        compile(workflow_runs_text, "workflow_runs.py", "exec")
        compile(update_text, "update_support.py", "exec")
        compile(gradle_distribution_text, "gradle_distribution.py", "exec")
        compile(job_runner_text, "job_runner.py", "exec")
        compile(jdk_manager_text, "jdk_manager.py", "exec")
        compile(termux_backup_text, "termux_backup.py", "exec")
        if "<!doctype html>" not in html_text.lower():
            raise UpdateError("The downloaded dashboard HTML did not pass validation.")
        if '<link rel="stylesheet" href="/studio.css">' not in html_text or '<script src="/studio.js" defer></script>' not in html_text:
            raise UpdateError("The dashboard must load its versioned CSS and JavaScript assets.")
        if not studio_css_text.strip():
            raise UpdateError("The downloaded Studio stylesheet is empty.")
        if "<!doctype html>" not in offline_text.lower() or "DevConsole is not running" not in offline_text:
            raise UpdateError("The downloaded offline recovery page did not pass validation.")
        if "addEventListener" not in service_worker_text or "offline.html" not in service_worker_text:
            raise UpdateError("The downloaded offline service worker did not pass validation.")
        _validate_javascript_sources(studio_js_text, service_worker_text, log)

        # A locally installed Studio UI can be newer than the selected source
        # branch. Refuse a downgrade before staging or replacing any runtime file.
        try:
            installed_html = html_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            installed_html = ""
        if "DevConsole Studio" in installed_html and "DevConsole Studio" not in html_text:
            raise UpdateError(
                "The installed DevConsole Studio dashboard is newer than this source commit. "
                "The update was stopped to protect Studio. Update the source branch to a "
                "commit that includes DevConsole Studio before retrying."
            )
    except (UnicodeDecodeError, subprocess.SubprocessError, SyntaxError, json.JSONDecodeError) as exc:
        raise UpdateError(f"The downloaded update failed validation: {exc}") from exc

    targets = {
        cli_path: files["bin/android-devconsole"],
        server_path: files["web/server.py"],
        server_path.with_name("dashboard_supervisor.py"): files["web/dashboard_supervisor.py"],
        server_path.with_name("project_import.py"): files["web/project_import.py"],
        server_path.with_name("project_security.py"): files["web/project_security.py"],
        server_path.with_name("signer_policy.py"): files["web/signer_policy.py"],
        server_path.with_name("diagnostics_export.py"): files["web/diagnostics_export.py"],
        server_path.with_name("workflow_runs.py"): files["web/workflow_runs.py"],
        update_support_path: files["web/update_support.py"],
        server_path.parent / "tools" / "gradle_distribution.py": files["tools/gradle_distribution.py"],
        server_path.parent / "tools" / "job_runner.py": files["tools/job_runner.py"],
        server_path.parent / "tools" / "jdk_manager.py": files["tools/jdk_manager.py"],
        server_path.parent / "tools" / "termux_backup.py": files["tools/termux_backup.py"],
        server_path.parent / "tools" / "keystore-manager.sh": files["tools/keystore-manager.sh"],
        html_path: files["web/index.html"],
        server_path.with_name("studio.css"): files["web/studio.css"],
        server_path.with_name("studio.js"): files["web/studio.js"],
        server_path.with_name("offline.html"): files["web/offline.html"],
        server_path.with_name("sw.js"): files["web/sw.js"],
        server_path.with_name("manifest.webmanifest"): files["web/manifest.webmanifest"],
        server_path.with_name("app-icon.svg"): files["web/app-icon.svg"],
    }
    state_path.parent.mkdir(parents=True, exist_ok=True)
    source_root = read_install_state(state_path).get("SOURCE_ROOT", "")
    if not source_root:
        # Older installs did not record the source checkout. Recover the
        # conventional Termux clone path when its JDK helper is present so
        # the manager can still self-repair after this first dashboard update.
        conventional_checkout = Path.home() / "Android-Termux-DevConsole"
        conventional_helper = conventional_checkout / "tools" / "jdk_manager.py"
        if (
            conventional_checkout.is_dir()
            and not conventional_checkout.is_symlink()
            and conventional_helper.is_file()
            and not conventional_helper.is_symlink()
        ):
            source_root = str(conventional_checkout.resolve())
    staging = Path(tempfile.mkdtemp(prefix="devconsole-update-"))
    backups: dict[Path, Path] = {}
    staged: dict[Path, Path] = {}
    state_backup: Path | None = None
    try:
        for index, (target, data) in enumerate(targets.items()):
            target.parent.mkdir(parents=True, exist_ok=True)
            stage = staging / f"new-{index}"
            stage.write_bytes(data)
            os.chmod(stage, 0o755 if target == cli_path else (0o700 if target.name == "keystore-manager.sh" else 0o644))
            staged[target] = stage
            if target.exists():
                backup = staging / f"backup-{index}"
                shutil.copy2(target, backup)
                backups[target] = backup

        if state_path.exists():
            state_backup = staging / "install-state-backup"
            shutil.copy2(state_path, state_backup)

        log("Installing the DevConsole CLI and dashboard assets…")
        replaced: list[Path] = []
        try:
            for target, stage in staged.items():
                os.replace(stage, target)
                replaced.append(target)
            state_tmp = staging / "install-state-new"
            state_tmp.write_text(
                f"UPDATE_BRANCH={branch}\nINSTALLED_SHA={commit_sha}\nSOURCE_ROOT={source_root}\n",
                encoding="utf-8",
            )
            os.chmod(state_tmp, 0o600)
            os.replace(state_tmp, state_path)
        except Exception:
            for target in reversed(replaced):
                backup = backups.get(target)
                if backup and backup.exists():
                    os.replace(backup, target)
                else:
                    target.unlink(missing_ok=True)
            if state_backup and state_backup.exists():
                os.replace(state_backup, state_path)
            raise

        log("DevConsole files updated. The dashboard will restart to load the new server.")
        return {"commit_sha": commit_sha, "updated_files": len(targets)}
    finally:
        shutil.rmtree(staging, ignore_errors=True)
