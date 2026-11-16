"""Safe GitHub repository discovery and local Android project import for DevConsole."""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import select
import signal
import time
import stat
import tempfile
from pathlib import Path
from contextlib import nullcontext
from typing import Callable
from urllib.parse import urlparse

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


def _application_id_details(module_dir: Path, repository_dir: Path) -> dict:
    """Return a static package estimate with explicit source and confidence."""
    build_name = "build.gradle.kts" if (module_dir / "build.gradle.kts").is_file() else "build.gradle"
    source = _read_text(module_dir / build_name)
    application_id = re.search(
        r"""applicationId\s*(?:=\s*)?["']([A-Za-z][A-Za-z0-9_.]+)["']""", source
    )
    if application_id:
        return {"value": application_id.group(1), "source": build_name + " literal applicationId", "confidence": "high"}
    namespace = re.search(
        r"""namespace\s*(?:=\s*)?["']([A-Za-z][A-Za-z0-9_.]+)["']""", source
    )
    if namespace:
        return {"value": namespace.group(1), "source": build_name + " literal namespace", "confidence": "medium"}
    manifest = module_dir / "src" / "main" / "AndroidManifest.xml"
    match = re.search(r"""<manifest[^>]*\bpackage=["']([^"']+)["']""", _read_text(manifest))
    if match:
        return {"value": match.group(1), "source": "src/main/AndroidManifest.xml package", "confidence": "medium"}
    readme = _read_text(repository_dir / "README.md")
    match = re.search(r"""Android application ID:\s*\x60?([A-Za-z][A-Za-z0-9_.]+)""", readme, re.IGNORECASE)
    if match:
        return {"value": match.group(1), "source": "README.md declaration", "confidence": "low"}
    return {"value": "", "source": "not detected by static inspection", "confidence": "unknown"}




def _strip_gradle_comments(source: str) -> str:
    """Remove Gradle comments while preserving quoted literals and line positions."""
    result = list(source)
    state = "code"
    index = 0
    while index < len(source):
        if state == "code":
            if source.startswith("//", index):
                result[index] = result[index + 1] = " "
                index += 2
                state = "line"
            elif source.startswith("/*", index):
                result[index] = result[index + 1] = " "
                index += 2
                state = "block"
            elif source.startswith('"""', index):
                index += 3
                state = "triple_double"
            elif source.startswith("'''", index):
                index += 3
                state = "triple_single"
            elif source[index] == '"':
                index += 1
                state = "double"
            elif source[index] == "'":
                index += 1
                state = "single"
            else:
                index += 1
            continue
        if state == "line":
            if source[index] == "\n":
                state = "code"
            else:
                result[index] = " "
            index += 1
            continue
        if state == "block":
            if source.startswith("*/", index):
                result[index] = result[index + 1] = " "
                index += 2
                state = "code"
            else:
                if source[index] != "\n":
                    result[index] = " "
                index += 1
            continue
        if state in ("single", "double"):
            quote = "'" if state == "single" else '"'
            if source[index] == "\\":
                index += 2
            elif source[index] == quote:
                index += 1
                state = "code"
            else:
                index += 1
            continue
        if state == "triple_double":
            if source.startswith('"""', index):
                index += 3
                state = "code"
            else:
                index += 1
            continue
        if state == "triple_single":
            if source.startswith("'''", index):
                index += 3
                state = "code"
            else:
                index += 1
    return "".join(result)


def _gradle_named_block(source: str, name: str) -> str:
    """Extract a balanced named Gradle block, ignoring braces inside string literals."""
    clean = _strip_gradle_comments(source)
    match = re.search(r"\b" + re.escape(name) + r"\s*\{", clean)
    if not match:
        return ""
    opening = clean.find("{", match.start(), match.end())
    depth = 0
    state = "code"
    index = opening
    while index < len(clean):
        if state == "code":
            if clean.startswith('"""', index):
                index += 3
                state = "triple_double"
                continue
            if clean.startswith("'''", index):
                index += 3
                state = "triple_single"
                continue
            if clean[index] == '"':
                index += 1
                state = "double"
                continue
            if clean[index] == "'":
                index += 1
                state = "single"
                continue
            if clean[index] == "{":
                depth += 1
            elif clean[index] == "}":
                depth -= 1
                if depth == 0:
                    return clean[opening + 1:index]
            index += 1
            continue
        if state in ("single", "double"):
            quote = "'" if state == "single" else '"'
            if clean[index] == "\\":
                index += 2
            elif clean[index] == quote:
                index += 1
                state = "code"
            else:
                index += 1
            continue
        if state == "triple_double":
            if clean.startswith('"""', index):
                index += 3
                state = "code"
            else:
                index += 1
            continue
        if state == "triple_single":
            if clean.startswith("'''", index):
                index += 3
                state = "code"
            else:
                index += 1
    return ""


def _declared_gradle_blocks(block: str) -> list[str]:
    """List literal nested block names without guessing which variant is selected."""
    names = set(re.findall(r"(?m)^\s*([A-Za-z][A-Za-z0-9_-]*)\s*\{", block))
    names.update(re.findall(
        r"""(?m)^\s*(?:create|register)\s*\(\s*["']([A-Za-z][A-Za-z0-9_-]*)["']\s*\)\s*\{""",
        block,
    ))
    return sorted(names, key=str.casefold)


def _static_android_metadata(module_dir: Path) -> dict:
    """Read only unambiguous literal defaultConfig versions; never evaluate Gradle code."""
    build_name = "build.gradle.kts" if (module_dir / "build.gradle.kts").is_file() else "build.gradle"
    source = _read_text(module_dir / build_name)
    default_config = _gradle_named_block(source, "defaultConfig")
    version_names = re.findall(
        r"""(?m)\bversionName\s*(?:=\s*)?["']([^"'\r\n]{1,160})["']""",
        default_config,
    )
    version_codes = re.findall(
        r"""(?m)\bversionCode\s*(?:=\s*)?([0-9]{1,12})(?=\s*(?:;|$|\}))""",
        default_config,
    )
    version_name = version_names[0] if len(version_names) == 1 else ""
    if "$" in version_name or "\\" in version_name:
        version_name = ""
    version_code = version_codes[0] if len(version_codes) == 1 else ""
    flavors = _declared_gradle_blocks(_gradle_named_block(source, "productFlavors"))
    build_types = _declared_gradle_blocks(_gradle_named_block(source, "buildTypes"))
    return {
        "version_name": version_name,
        "version_name_source": build_name + " literal defaultConfig.versionName" if version_name else "not detected by static inspection",
        "version_name_confidence": "high" if version_name else "unknown",
        "version_code": version_code,
        "version_code_source": build_name + " literal defaultConfig.versionCode" if version_code else "not detected by static inspection",
        "version_code_confidence": "high" if version_code else "unknown",
        "flavor_candidates": flavors,
        "flavor_candidates_source": build_name + " productFlavors declarations" if flavors else "not detected by static inspection",
        "build_type_candidates": build_types,
        "build_type_candidates_source": build_name + " buildTypes declarations" if build_types else "not detected by static inspection",
    }

def _application_id(module_dir: Path, repository_dir: Path) -> str:
    """Compatibility wrapper for callers that need only the estimated package string."""
    return str(_application_id_details(module_dir, repository_dir)["value"])


def _module_detection_details(gradle_root: Path, module_dir: Path) -> dict:
    build_file = module_dir / ("build.gradle.kts" if (module_dir / "build.gradle.kts").is_file() else "build.gradle")
    source = _read_text(build_file)
    if re.search(r"""com\.android\.application""", source):
        return {"source": str(build_file.relative_to(gradle_root)), "confidence": "high"}
    if module_dir == gradle_root / "app":
        return {"source": "conventional app/ module directory", "confidence": "low"}
    return {"source": "static Gradle module directory heuristic", "confidence": "medium"}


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
            package = _application_id_details(module_dir, repository_dir)
            metadata = _static_android_metadata(module_dir)
            return {
                "gradle_project_dir": gradle_relative,
                "prepare_script": "build.sh",
                "prepare_args": "--extract-only",
                "module_name": module_name,
                "module_detection_source": "build.sh archive source layout",
                "module_detection_confidence": "low",
                "application_id": package["value"],
                "application_id_source": package["source"],
                "application_id_confidence": package["confidence"],
                **metadata,
            }
        raise GitHubImportError(
            "This repository does not contain a detectable Android Gradle project or supported build.sh source archive."
        )

    module_name, module_dir = _android_module(gradle_root)
    gradle_relative = str(gradle_root.relative_to(repository_dir))
    if gradle_relative == ".":
        gradle_relative = ""
    module = _module_detection_details(gradle_root, module_dir)
    package = _application_id_details(module_dir, repository_dir)
    metadata = _static_android_metadata(module_dir)
    return {
        "gradle_project_dir": gradle_relative,
        "prepare_script": "",
        "prepare_args": "",
        "module_name": module_name,
        "module_detection_source": module["source"],
        "module_detection_confidence": module["confidence"],
        "application_id": package["value"],
        "application_id_source": package["source"],
        "application_id_confidence": package["confidence"],
        **metadata,
    }


def _slug(value: str) -> str:
    result = _SLUG_RE.sub("-", value.lower()).strip("-")
    return result[:48] or "android-project"


def _display_name(value: str) -> str:
    separated = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", value)
    return re.sub(r"[-_]+", " ", separated).strip() or value


def _shell_assignment(key: str, value: str) -> str:
    return key + "=" + shlex.quote(value)



def _git_output(repository_dir: Path, args: list[str], timeout: int = 15) -> str:
    """Run a read-only Git query against a local checkout."""
    executable = shutil.which("git")
    if not executable:
        return ""
    try:
        result = subprocess.run(
            [executable, "-C", str(repository_dir), *args],
            check=False, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def _repository_from_remote(remote: str) -> str:
    """Return owner/name for a GitHub remote URL, or an empty string."""
    remote = remote.strip()
    if not remote:
        return ""
    scp_match = re.fullmatch(
        r"(?:[^@/]+@)?github\.com:([^/]+)/([^/]+)",
        remote, re.IGNORECASE,
    )
    if scp_match:
        owner, name = scp_match.groups()
    else:
        try:
            parsed = urlparse(remote if "://" in remote else "https://" + remote)
        except ValueError:
            return ""
        if (parsed.hostname or "").casefold() != "github.com":
            return ""
        parts = parsed.path.strip("/").split("/")
        if len(parts) != 2 or not all(parts):
            return ""
        owner, name = parts
    if name.casefold().endswith(".git"):
        name = name[:-4]
    try:
        return validate_repository(owner + "/" + name)
    except GitHubImportError:
        return ""


def _is_matching_git_checkout(repository_dir: Path, repository: str) -> bool:
    """Only reuse a real checkout rooted here whose origin is the requested repo."""
    if repository_dir.is_symlink() or not repository_dir.is_dir():
        return False
    root = _git_output(repository_dir, ["rev-parse", "--show-toplevel"])
    remote = _git_output(repository_dir, ["remote", "get-url", "origin"])
    if not root or not remote:
        return False
    try:
        if Path(root).resolve(strict=True) != repository_dir.resolve(strict=True):
            return False
    except OSError:
        return False
    return _repository_from_remote(remote).casefold() == repository.casefold()


def _select_project_destination(
    projects_root: Path, repo_name: str, repository: str
) -> tuple[Path, bool]:
    """Reuse a matching checkout or find a free sibling without touching collisions."""
    for suffix in range(1, 1001):
        folder_name = repo_name if suffix == 1 else repo_name + "-" + str(suffix)
        candidate = projects_root / folder_name
        if candidate.is_symlink():
            continue
        if not candidate.exists():
            return candidate, False
        if _is_matching_git_checkout(candidate, repository):
            return candidate, True
    raise GitHubImportError(
        "Could not find a safe local destination for " + repository
        + ". Existing folders were left untouched."
    )


def _profile_assignment(profile_path: Path, key: str) -> str:
    """Read the last shell-style assignment for a key from a DevConsole profile."""
    content = _read_text(profile_path)
    value = ""
    for line in content.splitlines():
        try:
            parts = shlex.split(line, comments=True, posix=True)
        except ValueError:
            continue
        if len(parts) != 1:
            continue
        name, separator, candidate = parts[0].partition("=")
        if separator and name == key:
            value = candidate
    return value


def _write_profile_assignments(profile_path: Path, updates: dict[str, str]) -> None:
    """Atomically update effective profile assignments while preserving other settings."""
    if profile_path.is_symlink() or not profile_path.is_file():
        raise GitHubImportError("Refusing to update a missing or symlinked DevConsole profile.")
    lines = profile_path.read_text(encoding="utf-8").splitlines()
    for key, value in updates.items():
        replacement = key + "=" + shlex.quote(value)
        matches = [index for index, line in enumerate(lines) if line.startswith(key + "=")]
        if matches: lines[matches[-1]] = replacement
        else: lines.append(replacement)
    mode = stat.S_IMODE(profile_path.stat().st_mode)
    fd, temporary = tempfile.mkstemp(prefix=profile_path.name + ".tmp.", dir=str(profile_path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write("\n".join(lines) + "\n"); stream.flush(); os.fsync(stream.fileno())
        os.chmod(temporary, mode); os.replace(temporary, profile_path)
    except Exception:
        try: os.unlink(temporary)
        except OSError: pass
        raise


def _migrate_legacy_profile_layout(profile_path: Path, repository_dir: Path, detected: dict) -> bool:
    """Remove a stale archive-extraction step when the checkout is now a Gradle project."""
    old_helper = _profile_assignment(profile_path, "GRADLE_PREPARE_SCRIPT")
    if not old_helper or detected.get("prepare_script"): return False
    repository_real = repository_dir.resolve()
    helper_path = (repository_dir / old_helper).resolve()
    try: helper_path.relative_to(repository_real)
    except ValueError: return False
    if helper_path.is_file() and not (repository_dir / old_helper).is_symlink(): return False
    old_gradle_dir = _profile_assignment(profile_path, "GRADLE_PROJECT_DIR").strip("/")
    new_gradle_dir = detected.get("gradle_project_dir", "").strip("/")
    module = detected.get("module_name") or ""
    updates = {"GRADLE_PROJECT_DIR": new_gradle_dir, "GRADLE_PREPARE_SCRIPT": "", "GRADLE_PREPARE_ARGS": ""}
    if old_gradle_dir and module:
        new_prefix = (new_gradle_dir + "/") if new_gradle_dir else ""
        artifacts = {
            "APK_RELATIVE_PATH": "build/outputs/apk/debug/app-debug.apk",
            "RELEASE_APK_RELATIVE_PATH": "build/outputs/apk/release/app-release.apk",
            "RELEASE_AAB_RELATIVE_PATH": "build/outputs/bundle/release/app-release.aab",
        }
        for key, suffix in artifacts.items():
            old_expected = old_gradle_dir + "/" + module + "/" + suffix
            if _profile_assignment(profile_path, key) == old_expected:
                updates[key] = new_prefix + module + "/" + suffix
    if not _profile_assignment(profile_path, "ANDROID_PACKAGE") and detected.get("application_id"):
        updates["ANDROID_PACKAGE"] = detected["application_id"]
    _write_profile_assignments(profile_path, updates)
    return True

def _find_profile_for_checkout(
    config_root: Path, repository: str, repository_dir: Path
) -> Path | None:
    """Find an existing profile for this exact GitHub repo and local checkout."""
    profile_dir = config_root / "profiles"
    if profile_dir.is_symlink() or not profile_dir.is_dir():
        return None
    checkout = repository_dir.resolve()
    matches: list[Path] = []
    for profile_path in profile_dir.glob("*.conf"):
        if profile_path.is_symlink() or not profile_path.is_file():
            continue
        if _profile_assignment(profile_path, "GITHUB_REPO").casefold() != repository.casefold():
            continue
        project_dir = _profile_assignment(profile_path, "PROJECT_DIR")
        if not project_dir:
            continue
        try:
            if Path(project_dir).expanduser().resolve() == checkout:
                matches.append(profile_path)
        except OSError:
            continue
    if not matches:
        return None
    active_value = _read_text(config_root / "active-profile", limit=4096).strip()
    if active_value:
        try:
            active_path = Path(active_value).resolve()
            for match in matches:
                if match.resolve() == active_path:
                    return match
        except OSError:
            pass
    return sorted(matches, key=lambda item: item.name.casefold())[0]


def _stream_clone_output(command: list[str], emit: Callable[[str], None], timeout: int = 900) -> tuple[int, list[str]]:
    """Stream Git clone output as it arrives instead of buffering it until completion."""
    if os.name != "posix":
        result = subprocess.run(command, check=False, capture_output=True, text=True,
                                encoding="utf-8", errors="replace", timeout=timeout)
        lines = (result.stdout + "\n" + result.stderr).splitlines()[-40:]
        for line in lines:
            if line.strip():
                emit(line[:1000])
        return result.returncode, lines
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               bufsize=0, start_new_session=True)
    if process.stdout is None:
        raise OSError("Could not read GitHub clone output.")
    tail: list[str] = []
    pending = bytearray()
    deadline = time.monotonic() + timeout
    def record(raw: bytes) -> None:
        message = raw.decode("utf-8", errors="replace").strip()
        if message:
            tail.append(message)
            del tail[:-40]
            emit(message[:1000])
    def stop_process() -> None:
        if process.poll() is not None:
            return
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError, OSError):
            try: process.terminate()
            except OSError: pass
        try: process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            try: os.killpg(process.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError, OSError):
                try: process.kill()
                except OSError: pass
            process.wait()
    try:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise subprocess.TimeoutExpired(command, timeout, output="\n".join(tail))
            readable, _, _ = select.select([process.stdout], [], [], min(1.0, remaining))
            if not readable: continue
            chunk = os.read(process.stdout.fileno(), 4096)
            if not chunk:
                if pending: record(bytes(pending)); pending.clear()
                break
            pending.extend(chunk)
            while True:
                positions = [p for p in (pending.find(b"\n"), pending.find(b"\r")) if p >= 0]
                if not positions: break
                p = min(positions); record(bytes(pending[:p])); del pending[:p + 1]
        return process.wait(), tail
    except subprocess.TimeoutExpired as exc:
        stop_process()
        raise subprocess.TimeoutExpired(command, timeout, output="\n".join(tail)) from exc
    except BaseException:
        stop_process()
        raise
    finally:
        process.stdout.close()


def import_repository(
    config_root: Path, repository: str, emit: Callable[[str], None] | None = None,
    profile_lock=None, profile_is_busy: Callable[[str], bool] | None = None,
) -> dict:
    """Safely import a repo, reusing matching local checkouts and profiles."""
    repository = validate_repository(repository)
    log = emit or (lambda _message: None)
    log("Checking GitHub CLI authentication…")
    _gh(["auth", "status", "--hostname", "github.com"], timeout=20)
    log("Reading repository metadata from GitHub…")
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
    log("Repository access verified. Default branch: " + default_branch + ".")
    if not re.fullmatch(r"[A-Za-z0-9._/-]{1,240}", default_branch) or ".." in Path(default_branch).parts:
        raise GitHubImportError("The repository default branch name is invalid.")

    _owner, repo_name = canonical.split("/", 1)
    projects_root = Path.home() / "AndroidProjects"
    projects_root.mkdir(parents=True, exist_ok=True)
    os.chmod(projects_root, 0o700)
    log("Checking for a safe local project destination…")
    destination, reused_checkout = _select_project_destination(
        projects_root, repo_name, canonical
    )
    created_destination = False

    log("Authenticated with GitHub CLI.")
    if reused_checkout:
        log("Found an existing Git checkout for " + canonical + " at " + str(destination) + ".")
        log("Reusing it without fetching, switching branches, resetting files, or cleaning local data.")
    else:
        preferred_destination = projects_root / repo_name
        if destination != preferred_destination:
            log(
                "The default folder is already occupied by unrelated data. "
                "It will be preserved; importing into " + str(destination) + "."
            )
        log("Cloning " + canonical + " into " + str(destination))
        log("Git clone progress will stream here while repository objects are downloaded…")
        executable = shutil.which("gh")
        if not executable:
            raise GitHubImportError("GitHub CLI is not installed. In Termux run: pkg install gh")
        if destination.exists() or destination.is_symlink():
            raise GitHubImportError(
                "The selected destination became occupied during import. "
                "No existing files were modified; retry the import."
            )
        created_destination = True
        try:
            result_code, clone_lines = _stream_clone_output(
                [executable, "repo", "clone", canonical, str(destination), "--", "--progress"],
                emit=log, timeout=900,
            )
        except subprocess.TimeoutExpired as exc:
            if created_destination and destination.is_dir() and not destination.is_symlink():
                shutil.rmtree(destination, ignore_errors=True)
            raise GitHubImportError("The clone timed out. Any partial checkout from this attempt was removed; retry after checking your connection.") from exc
        except OSError as exc:
            if created_destination and destination.is_dir() and not destination.is_symlink():
                shutil.rmtree(destination, ignore_errors=True)
            raise GitHubImportError("Could not start the GitHub clone: " + str(exc)) from exc
        clone_output = "\n".join(clone_lines)
        log("Clone command finished. Verifying the local Git checkout…")
        if result_code:
            if created_destination and destination.is_dir() and not destination.is_symlink():
                shutil.rmtree(destination, ignore_errors=True)
            raise GitHubImportError("GitHub clone failed. Any partial checkout from this attempt was removed. " + (clone_output[-1000:] or "Check GitHub authentication and connectivity."))
        if not _is_matching_git_checkout(destination, canonical):
            if created_destination and destination.is_dir() and not destination.is_symlink():
                shutil.rmtree(destination, ignore_errors=True)
            raise GitHubImportError(
                "GitHub clone completed, but the local checkout could not be verified "
                "against " + canonical + ". The import was stopped to protect local data."
            )

    try:
        if not destination.is_dir() or destination.is_symlink():
            raise GitHubImportError("The selected local project folder is not a safe directory.")
        log("Detecting Android Gradle project and build outputs…")
        detected = _detect_project(destination)
        log(
            "Static project estimate: module " + (detected.get("module_name") or "unknown")
            + " (" + detected.get("module_detection_confidence", "unknown") + "; "
            + detected.get("module_detection_source", "source unknown") + "); application ID "
            + (detected.get("application_id") or "unknown") + " ("
            + detected.get("application_id_confidence", "unknown") + "; "
            + detected.get("application_id_source", "source unknown") + ")."
        )
        if detected.get("version_name") or detected.get("version_code"):
            log("Literal defaultConfig version: name " + (detected.get("version_name") or "unknown")
                + " (" + detected.get("version_name_confidence", "unknown") + "), code "
                + (detected.get("version_code") or "unknown") + " (" + detected.get("version_code_confidence", "unknown") + ").")
        else:
            log("No unambiguous literal defaultConfig version name/code was detected; dynamic Gradle expressions remain unknown.")
        log("Product flavor/build type declarations are candidates only; no selected variant is inferred.")
        log("Preparing the DevConsole project profile…")

        with (profile_lock if profile_lock is not None else nullcontext()):
            profile_dir = config_root / "profiles"
            profile_dir.mkdir(parents=True, exist_ok=True)
            os.chmod(config_root, 0o700)
            os.chmod(profile_dir, 0o700)
            gradle_project_dir = detected["gradle_project_dir"]
            existing_profile = _find_profile_for_checkout(config_root, canonical, destination)
            reused_profile = existing_profile is not None
            profile_migrated = False
            if existing_profile:
                profile_path = existing_profile
                slug = profile_path.stem
                if profile_is_busy is not None and profile_is_busy(slug):
                    raise GitHubImportError(
                        "This repository already has an active operation in DevConsole. "
                        "Finish it before importing or reusing this project profile."
                    )
                log("Reusing existing DevConsole profile " + slug + ".")
                profile_migrated = _migrate_legacy_profile_layout(
                    profile_path, destination, detected
                )
                existing_package = _profile_assignment(profile_path, "ANDROID_PACKAGE").strip()
                existing_package_source = _profile_assignment(profile_path, "ANDROID_PACKAGE_SOURCE").strip()
                package_source = detected.get("application_id_source", "not detected")
                package_confidence = detected.get("application_id_confidence", "unknown")
                if existing_package and existing_package_source == "user-verified manual override":
                    package_source = existing_package_source
                    package_confidence = "user-verified"
                elif existing_package and existing_package != detected.get("application_id", ""):
                    package_source = "existing local profile value (manually managed; not artifact verified)"
                    package_confidence = "user-specified-unverified"
                profile_updates = {
                    "GRADLE_MODULE_NAME": detected.get("module_name", ""),
                    "GRADLE_MODULE_SOURCE": detected.get("module_detection_source", "unknown"),
                    "GRADLE_MODULE_CONFIDENCE": detected.get("module_detection_confidence", "unknown"),
                    "ANDROID_PACKAGE_SOURCE": package_source,
                    "ANDROID_PACKAGE_CONFIDENCE": package_confidence,
                    "ANDROID_FLAVOR_CANDIDATES": ",".join(detected.get("flavor_candidates", [])),
                    "ANDROID_FLAVOR_CANDIDATES_SOURCE": detected.get("flavor_candidates_source", "not detected"),
                    "ANDROID_BUILD_TYPE_CANDIDATES": ",".join(detected.get("build_type_candidates", [])),
                    "ANDROID_BUILD_TYPE_CANDIDATES_SOURCE": detected.get("build_type_candidates_source", "not detected"),
                }
                for field, confidence in (("VERSION_NAME", "version_name_confidence"), ("VERSION_CODE", "version_code_confidence")):
                    profile_key = "ANDROID_" + field
                    if not _profile_assignment(profile_path, profile_key).strip() and detected.get(field.lower()):
                        profile_updates[profile_key] = detected[field.lower()]
                        profile_updates[profile_key + "_SOURCE"] = detected[field.lower() + "_source"]
                        profile_updates[profile_key + "_CONFIDENCE"] = detected.get(confidence, "unknown")
                for field in ("FLAVOR", "BUILD_TYPE"):
                    if not _profile_assignment(profile_path, "ANDROID_" + field).strip():
                        source_key = "ANDROID_" + field + "_SOURCE"
                        if not _profile_assignment(profile_path, source_key).strip():
                            profile_updates[source_key] = "not selected; see declared candidates"
                _write_profile_assignments(profile_path, profile_updates)
                if profile_migrated:
                    log("Migrated the obsolete archive-based Gradle settings to the currently detected project root.")
            else:
                base_slug = _slug(repo_name)
                slug = base_slug
                suffix = 2
                while (profile_dir / (slug + ".conf")).exists() or (profile_dir / (slug + ".conf")).is_symlink():
                    slug = (base_slug[:44] + "-" + str(suffix))[:64]
                    suffix += 1
                profile_name = _display_name(repo_name)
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
                    ("GRADLE_MODULE_NAME", detected.get("module_name", "")),
                    ("GRADLE_MODULE_SOURCE", detected.get("module_detection_source", "unknown")),
                    ("GRADLE_MODULE_CONFIDENCE", detected.get("module_detection_confidence", "unknown")),
                    ("ANDROID_PACKAGE_SOURCE", detected.get("application_id_source", "unknown")),
                    ("ANDROID_PACKAGE_CONFIDENCE", detected.get("application_id_confidence", "unknown")),
                     ("ANDROID_VERSION_NAME", detected.get("version_name", "")),
                     ("ANDROID_VERSION_NAME_SOURCE", detected.get("version_name_source", "not detected by static inspection")),
                     ("ANDROID_VERSION_NAME_CONFIDENCE", detected.get("version_name_confidence", "unknown")),
                     ("ANDROID_VERSION_CODE", detected.get("version_code", "")),
                     ("ANDROID_VERSION_CODE_SOURCE", detected.get("version_code_source", "not detected by static inspection")),
                     ("ANDROID_VERSION_CODE_CONFIDENCE", detected.get("version_code_confidence", "unknown")),
                     ("ANDROID_FLAVOR_CANDIDATES", ",".join(detected.get("flavor_candidates", []))),
                     ("ANDROID_FLAVOR_CANDIDATES_SOURCE", detected.get("flavor_candidates_source", "not detected by static inspection")),
                     ("ANDROID_BUILD_TYPE_CANDIDATES", ",".join(detected.get("build_type_candidates", []))),
                     ("ANDROID_BUILD_TYPE_CANDIDATES_SOURCE", detected.get("build_type_candidates_source", "not detected by static inspection")),
                     ("ANDROID_FLAVOR_SOURCE", "not selected; see declared candidates"),
                     ("ANDROID_BUILD_TYPE_SOURCE", "not selected; see declared candidates"),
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
            profile_name = _profile_assignment(profile_path, "PROFILE_NAME") or _display_name(repo_name)
            build_worktree_dir = _profile_assignment(profile_path, "BUILD_WORKTREE_DIR") or str(projects_root / (slug + "-devconsole"))
            active_file = config_root / "active-profile"
            active_tmp = active_file.with_name(active_file.name + ".tmp")
            descriptor = os.open(active_tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                stream.write(str(profile_path) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(active_tmp, active_file)
    except Exception:
        if created_destination and destination.is_dir() and not destination.is_symlink():
            shutil.rmtree(destination, ignore_errors=True)
        raise

    log(("Reused profile " if reused_profile else "Created profile ") + profile_name + " and selected it in Studio.")
    log("Source checkout: " + str(destination))
    log("Build worktree: " + build_worktree_dir)
    return {
        "slug": slug, "name": profile_name, "repository": canonical,
        "project_dir": str(destination),
        "build_worktree_dir": build_worktree_dir,
        "gradle_project_dir": gradle_project_dir,
        "application_id": detected["application_id"],
        "application_id_source": detected.get("application_id_source", "unknown"),
        "application_id_confidence": detected.get("application_id_confidence", "unknown"),
         "version_name": detected.get("version_name", ""),
         "version_name_source": detected.get("version_name_source", "unknown"),
         "version_name_confidence": detected.get("version_name_confidence", "unknown"),
         "version_code": detected.get("version_code", ""),
         "version_code_source": detected.get("version_code_source", "unknown"),
         "version_code_confidence": detected.get("version_code_confidence", "unknown"),
         "flavor_candidates": detected.get("flavor_candidates", []),
         "build_type_candidates": detected.get("build_type_candidates", []),
        "module_name": detected.get("module_name", ""),
        "module_detection_source": detected.get("module_detection_source", "unknown"),
        "module_detection_confidence": detected.get("module_detection_confidence", "unknown"),
         "prebuild_metadata_note": "Only unambiguous literal defaultConfig version values are estimated statically. Flavor/build-type declarations are candidates, not selected variants; dynamic Gradle values require trusted project or artifact inspection.",
        "reused_checkout": reused_checkout,
        "reused_profile": reused_profile,
        "profile_migrated": profile_migrated,
    }
