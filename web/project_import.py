"""Safe GitHub repository discovery and local Android project import for DevConsole."""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path
from typing import Callable

_REPOSITORY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}/[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$")
_SLUG_RE = re.compile(r"[^a-z0-9]+")


class GitHubImportError(ValueError):
    """A user-actionable GitHub discovery or import failure."""


def validate_repository(value: object) -> str:
    if not isinstance(value, str) or not _REPOSITORY_RE.fullmatch(value):
        raise GitHubImportError("Choose a valid GitHub repository in owner/name format.")
    owner, name = value.split("/", 1)
    if owner in (".", "..") or name in (".", ".."):
        raise GitHubImportError("The GitHub repository name is invalid.")
    return owner + "/" + name


def _gh(args: list[str], timeout: int = 30) -> str:
    executable = shutil.which("gh")
    if not executable:
        raise GitHubImportError("GitHub CLI is not installed. In Termux run: pkg install gh")
    try:
        result = subprocess.run(
            [executable, *args], check=False, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise GitHubImportError("GitHub did not respond in time. Check your connection and retry.") from exc
    except OSError as exc:
        raise GitHubImportError("Could not start GitHub CLI: " + str(exc)) from exc
    if result.returncode:
        detail = (result.stderr or result.stdout or "GitHub CLI returned an error").strip()
        lowered = detail.lower()
        if "not logged" in lowered or "authentication" in lowered or "gh auth login" in lowered:
            raise GitHubImportError("GitHub CLI is not authenticated. In Termux run: gh auth login")
        if "permission" in lowered or "403" in lowered:
            raise GitHubImportError("Your GitHub account does not have permission to access this repository.")
        raise GitHubImportError(detail[-1200:])
    return result.stdout


def list_repositories() -> list[dict]:
    """Return personal repositories visible to the authenticated GitHub account."""
    _gh(["auth", "status", "--hostname", "github.com"], timeout=20)
    raw = _gh([
        "repo", "list", "--limit", "500",
        "--json", "name,nameWithOwner,description,isPrivate,defaultBranchRef,updatedAt",
    ], timeout=45)
    try:
        items = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise GitHubImportError("GitHub CLI returned an unreadable repository list.") from exc
    if not isinstance(items, list):
        raise GitHubImportError("GitHub CLI returned an unexpected repository list.")
    repositories = []
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            full_name = validate_repository(item.get("nameWithOwner"))
        except GitHubImportError:
            continue
        branch = item.get("defaultBranchRef")
        repositories.append({
            "name": str(item.get("name") or full_name.split("/", 1)[1])[:100],
            "name_with_owner": full_name,
            "description": str(item.get("description") or "")[:240],
            "is_private": bool(item.get("isPrivate")),
            "default_branch": str(branch.get("name") or "main")[:240] if isinstance(branch, dict) else "main",
            "updated_at": str(item.get("updatedAt") or "")[:40],
        })
    repositories.sort(
        key=lambda item: (item["updated_at"], item["name_with_owner"].casefold()),
        reverse=True,
    )
    return repositories


def _read_text(path: Path, limit: int = 500_000) -> str:
    try:
        if path.is_file() and path.stat().st_size <= limit:
            return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        pass
    return ""


def _gradle_files(folder: Path) -> bool:
    return any((folder / name).is_file() for name in ("build.gradle", "build.gradle.kts"))


def _find_gradle_root(repository_dir: Path) -> Path | None:
    candidates: list[Path] = []
    excluded = {".git", ".gradle", "build", "node_modules", ".build-source", ".idea"}
    for current, directories, files in os.walk(repository_dir, followlinks=False):
        relative = Path(current).relative_to(repository_dir)
        depth = len(relative.parts)
        directories[:] = [
            name for name in directories
            if name not in excluded and not (Path(current) / name).is_symlink()
        ]
        if depth > 5:
            directories[:] = []
            continue
        if "gradlew" in files and ({"settings.gradle", "settings.gradle.kts"} & set(files)):
            candidates.append(Path(current))
    if not candidates:
        return None
    candidates.sort(key=lambda path: (len(path.relative_to(repository_dir).parts), str(path)))
    return candidates[0]


def _android_module(gradle_root: Path) -> tuple[str, Path]:
    app_dir = gradle_root / "app"
    if _gradle_files(app_dir):
        return "app", app_dir

    settings = _read_text(gradle_root / "settings.gradle.kts") or _read_text(gradle_root / "settings.gradle")
    included = re.findall(r"""["'](:[A-Za-z0-9_:-]+)["']""", settings)
    for module in included:
        directory = gradle_root / module.lstrip(":").replace(":", os.sep)
        if not _gradle_files(directory):
            continue
        build_file = directory / ("build.gradle.kts" if (directory / "build.gradle.kts").is_file() else "build.gradle")
        source = _read_text(build_file)
        if "com.android.application" in source:
            return module.lstrip(":"), directory

    for child in sorted(gradle_root.iterdir()):
        if not child.is_dir() or child.name.startswith(".") or not _gradle_files(child):
            continue
        build_file = child / ("build.gradle.kts" if (child / "build.gradle.kts").is_file() else "build.gradle")
        if "com.android.application" in _read_text(build_file):
            return child.name, child

    if _gradle_files(gradle_root):
        build_file = gradle_root / ("build.gradle.kts" if (gradle_root / "build.gradle.kts").is_file() else "build.gradle")
        if "com.android.application" in _read_text(build_file):
            return "", gradle_root
    raise GitHubImportError("A Gradle wrapper was found, but no Android application module could be detected.")


def _application_id(module_dir: Path, repository_dir: Path) -> str:
    build_file = module_dir / ("build.gradle.kts" if (module_dir / "build.gradle.kts").is_file() else "build.gradle")
    source = _read_text(build_file)
    for pattern in (
        r"""applicationId\s*(?:=\s*)?["']([A-Za-z][A-Za-z0-9_.]+)["']""",
        r"""namespace\s*(?:=\s*)?["']([A-Za-z][A-Za-z0-9_.]+)["']""",
    ):
        match = re.search(pattern, source)
        if match:
            return match.group(1)
    manifest = module_dir / "src" / "main" / "AndroidManifest.xml"
    match = re.search(r"""<manifest[^>]*\bpackage=["']([^"']+)["']""", _read_text(manifest))
    if match:
        return match.group(1)
    readme = _read_text(repository_dir / "README.md")
    match = re.search(r"""Android application ID:\s*\x60?([A-Za-z][A-Za-z0-9_.]+)""", readme, re.IGNORECASE)
    return match.group(1) if match else ""


def _detect_project(repository_dir: Path) -> dict:
    gradle_root = _find_gradle_root(repository_dir)
    if gradle_root is None:
        helper = repository_dir / "build.sh"
        helper_text = _read_text(helper)
        archives = list(repository_dir.glob("*.tar.xz"))
        source_match = re.search(r"""SOURCE_DIR=["']\$SOURCE_HOME/([^"']+)["']""", helper_text)
        if helper.is_file() and archives and source_match:
            nested_name = source_match.group(1).strip("/")
            if not nested_name or ".." in Path(nested_name).parts or Path(nested_name).is_absolute():
                raise GitHubImportError("The repository build helper contains an unsafe Gradle source path.")
            gradle_relative = str(Path(".build-source") / nested_name)
            module_name = "app"
            module_dir = repository_dir / gradle_relative / module_name
            return {
                "gradle_project_dir": gradle_relative,
                "prepare_script": "build.sh",
                "prepare_args": "--extract-only",
                "module_name": module_name,
                "application_id": _application_id(module_dir, repository_dir),
            }
        raise GitHubImportError(
            "This repository does not contain a detectable Android Gradle project or supported build.sh source archive."
        )

    module_name, module_dir = _android_module(gradle_root)
    gradle_relative = str(gradle_root.relative_to(repository_dir))
    if gradle_relative == ".":
        gradle_relative = ""
    return {
        "gradle_project_dir": gradle_relative,
        "prepare_script": "",
        "prepare_args": "",
        "module_name": module_name,
        "application_id": _application_id(module_dir, repository_dir),
    }


def _slug(value: str) -> str:
    result = _SLUG_RE.sub("-", value.lower()).strip("-")
    return result[:48] or "android-project"


def _display_name(value: str) -> str:
    separated = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", value)
    return re.sub(r"[-_]+", " ", separated).strip() or value


def _shell_assignment(key: str, value: str) -> str:
    return key + "=" + shlex.quote(value)


def import_repository(
    config_root: Path, repository: str, emit: Callable[[str], None] | None = None
) -> dict:
    """Clone a repo without overwriting local data, then add and activate a profile."""
    repository = validate_repository(repository)
    log = emit or (lambda _message: None)
    _gh(["auth", "status", "--hostname", "github.com"], timeout=20)
    metadata_raw = _gh([
        "repo", "view", repository, "--json",
        "name,nameWithOwner,isPrivate,defaultBranchRef",
    ], timeout=30)
    try:
        metadata = json.loads(metadata_raw)
    except json.JSONDecodeError as exc:
        raise GitHubImportError("GitHub returned invalid repository metadata.") from exc
    if not isinstance(metadata, dict):
        raise GitHubImportError("GitHub returned unexpected repository metadata.")
    canonical = validate_repository(metadata.get("nameWithOwner"))
    if canonical.casefold() != repository.casefold():
        raise GitHubImportError("GitHub returned metadata for a different repository.")
    branch_data = metadata.get("defaultBranchRef")
    default_branch = str(branch_data.get("name") or "main") if isinstance(branch_data, dict) else "main"
    if not re.fullmatch(r"[A-Za-z0-9._/-]{1,240}", default_branch) or ".." in Path(default_branch).parts:
        raise GitHubImportError("The repository default branch name is invalid.")

    _owner, repo_name = canonical.split("/", 1)
    projects_root = Path.home() / "AndroidProjects"
    projects_root.mkdir(parents=True, exist_ok=True)
    os.chmod(projects_root, 0o700)
    destination = projects_root / repo_name
    if destination.exists() or destination.is_symlink():
        raise GitHubImportError(
            "The local destination already exists: " + str(destination)
            + ". Nothing was overwritten. Rename or move it manually, then retry."
        )

    log("Authenticated with GitHub CLI.")
    log("Cloning " + canonical + " into " + str(destination))
    executable = shutil.which("gh")
    if not executable:
        raise GitHubImportError("GitHub CLI is not installed. In Termux run: pkg install gh")
    try:
        result = subprocess.run(
            [executable, "repo", "clone", canonical, str(destination)],
            check=False, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=900,
        )
    except subprocess.TimeoutExpired as exc:
        if destination.is_dir() and not destination.is_symlink():
            shutil.rmtree(destination, ignore_errors=True)
        raise GitHubImportError("The clone timed out. Any partial checkout from this attempt was removed; retry after checking your connection.") from exc
    except OSError as exc:
        if destination.is_dir() and not destination.is_symlink():
            shutil.rmtree(destination, ignore_errors=True)
        raise GitHubImportError("Could not start the GitHub clone: " + str(exc)) from exc
    clone_output = (result.stdout + "\n" + result.stderr).strip()
    if clone_output:
        for line in clone_output.splitlines()[-30:]:
            log(line[:1000])
    if result.returncode:
        if destination.is_dir() and not destination.is_symlink():
            shutil.rmtree(destination, ignore_errors=True)
        raise GitHubImportError("GitHub clone failed. Any partial checkout from this attempt was removed. " + (clone_output[-1000:] or "Check GitHub authentication and connectivity."))

    try:
        if not destination.is_dir() or destination.is_symlink():
            raise GitHubImportError("GitHub clone did not create the expected local folder.")
        log("Detecting Android Gradle project and build outputs…")
        detected = _detect_project(destination)

        profile_dir = config_root / "profiles"
        profile_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(config_root, 0o700)
        os.chmod(profile_dir, 0o700)
        base_slug = _slug(repo_name)
        slug = base_slug
        suffix = 2
        while (profile_dir / (slug + ".conf")).exists():
            slug = (base_slug[:44] + "-" + str(suffix))[:64]
            suffix += 1
        profile_name = _display_name(repo_name)
        gradle_project_dir = detected["gradle_project_dir"]
        prefix_path = (gradle_project_dir + "/") if gradle_project_dir else ""
        module = detected["module_name"]
        task_prefix = (":" + module.replace("/", ":").strip(":") + ":") if module else ""
        profile_values = [
            ("PROFILE_NAME", profile_name),
            ("PROJECT_DIR", str(destination)),
            ("TARGET_BRANCH", default_branch),
            ("BUILD_WORKTREE_DIR", str(projects_root / (slug + "-devconsole"))),
            ("GRADLE_BUILD_TASKS", task_prefix + "assembleDebug"),
            ("GRADLE_VALIDATE_TASKS", task_prefix + "testDebugUnitTest " + task_prefix + "assembleDebug"),
            ("GRADLE_RELEASE_TASKS", task_prefix + "assembleRelease"),
            ("GRADLE_ARGS", "--no-daemon"),
            ("GRADLE_PROJECT_DIR", gradle_project_dir),
            ("GRADLE_PREPARE_SCRIPT", detected["prepare_script"]),
            ("GRADLE_PREPARE_ARGS", detected["prepare_args"]),
            ("APK_RELATIVE_PATH", prefix_path + module + "/build/outputs/apk/debug/app-debug.apk" if module else prefix_path + "build/outputs/apk/debug/app-debug.apk"),
            ("RELEASE_APK_RELATIVE_PATH", prefix_path + module + "/build/outputs/apk/release/app-release.apk" if module else prefix_path + "build/outputs/apk/release/app-release.apk"),
            ("RELEASE_AAB_RELATIVE_PATH", prefix_path + module + "/build/outputs/bundle/release/app-release.aab" if module else prefix_path + "build/outputs/bundle/release/app-release.aab"),
            ("ANDROID_PACKAGE", detected["application_id"]),
            ("GITHUB_REPO", canonical),
            ("GITHUB_SIGNING_ENVIRONMENT", "production-release"),
            ("GITHUB_RELEASE_WORKFLOW", "release-signed.yml"),
            ("GITHUB_RELEASE_REF", default_branch),
            ("SIGNING_MODE", "unsigned"),
        ]
        profile_path = profile_dir / (slug + ".conf")
        profile_content = "# Description: Imported from GitHub by DevConsole Studio.\n"
        profile_content += "\n".join(_shell_assignment(key, value) for key, value in profile_values) + "\n"
        temporary = profile_path.with_name(profile_path.name + ".tmp")
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(profile_content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, profile_path)
        active_file = config_root / "active-profile"
        active_tmp = active_file.with_name(active_file.name + ".tmp")
        descriptor = os.open(active_tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(str(profile_path) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(active_tmp, active_file)
    except Exception:
        if destination.is_dir() and not destination.is_symlink():
            shutil.rmtree(destination, ignore_errors=True)
        raise

    log("Created profile " + profile_name + " and selected it in Studio.")
    log("Source checkout: " + str(destination))
    log("Build worktree: " + str(projects_root / (slug + "-devconsole")))
    return {
        "slug": slug, "name": profile_name, "repository": canonical,
        "project_dir": str(destination),
        "build_worktree_dir": str(projects_root / (slug + "-devconsole")),
        "gradle_project_dir": gradle_project_dir,
        "application_id": detected["application_id"],
    }
