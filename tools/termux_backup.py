#!/usr/bin/env python3
"""Manual, encrypted Termux snapshots for Android Termux DevConsole.

Only user-triggered operations are supported. Snapshot assets are AES-256
GPG-encrypted before they are written to shared storage or uploaded to GitHub.
"""
from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import tempfile
import zipfile
import zlib
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

HOME = Path.home()
PREFIX = Path(os.environ.get("PREFIX", "/data/data/com.termux/files/usr"))
DEFAULT_REPO_NAME = "termux-devconsole-backups"
BACKUP_FOLDER = "TermuxPortable"
ARCHIVE_SUFFIX = ".tar.gz.gpg"
FORMAT_VERSION = 2
SUPPORTED_FORMAT_VERSIONS = {1, 2}
MIN_PASSPHRASE_LENGTH = 12
MAX_GITHUB_ASSET_BYTES = 1_900_000_000

MAX_RESTORE_MEMBERS = 200_000
MAX_RESTORE_MEMBER_BYTES = 8 * 1024 * 1024 * 1024
MAX_RESTORE_TOTAL_BYTES = 16 * 1024 * 1024 * 1024
MAX_RESTORE_METADATA_BYTES = 8 * 1024 * 1024
# Local snapshots can exceed the GitHub Release asset limit. Keep local restore
# independent, allowing bounded tar/PAX headers in addition to the payload quota.
MAX_RESTORE_ARCHIVE_BYTES = 17 * 1024 * 1024 * 1024
MAX_RESTORE_PATH_BYTES = 1024
MAX_RESTORE_PATH_DEPTH = 32
MAX_RESTORE_COMPRESSION_RATIO = 500
RESTORE_SPACE_RESERVE_BYTES = 32 * 1024 * 1024
REPO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$")
PACKAGE_RE = re.compile(r"^[A-Za-z0-9+_.:-]+$")
TAG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,100}$")

EXCLUDED_DIRECTORY_NAMES = {
    ".cache", ".npm", "node_modules", "__pycache__", "build", ".pytest_cache",
    ".mypy_cache", ".ruff_cache", ".tox", ".venv-cache",
}
EXCLUDED_GRADLE_PATHS = {
    (".gradle", "caches"),
    (".gradle", "daemon"),
    (".gradle", "native"),
    (".gradle", "notifications"),
    (".gradle", "wrapper", ".tmp"),
}
EXCLUDED_HOME_PREFIXES = {
    (".local", "state", "android-devconsole", "logs"),
    (".local", "state", "android-devconsole", "signing-credentials"),
    (".local", "share", "pip", "cache"),
    (".local", "state", "android-devconsole", "restore-transactions"),
    ("tmp",),
    (".tmp",),
}
PREFIX_ETC_EXCLUDED = {("apt", "lists"), ("apt", "archives"), ("dpkg",)}


class BackupError(RuntimeError):
    pass


def say(message: str) -> None:
    print(message, flush=True)


def sanitize_studio_preferences(value: object) -> dict:
    """Accept only non-secret DevConsole Studio preferences from the dashboard."""
    if not isinstance(value, dict) or value.get("version") != 1:
        raise BackupError("The saved Studio preferences have an unsupported format.")

    def valid_slug(slug: object) -> bool:
        return isinstance(slug, str) and bool(re.fullmatch(r"[a-z0-9][a-z0-9-]{0,47}", slug))

    theme = value.get("theme", "system")
    if theme not in ("light", "dark", "system"):
        raise BackupError("The saved Studio theme preference is invalid.")

    selected = value.get("selected_project", "")
    if selected and not valid_slug(selected):
        raise BackupError("The saved Studio project preference is invalid.")

    backup_location = value.get("backup_location", "")
    if (
        not isinstance(backup_location, str)
        or len(backup_location) > 2048
        or any(ord(char) < 32 for char in backup_location)
    ):
        raise BackupError("The saved backup folder preference is invalid.")

    branches_input = value.get("branches", {})
    builds_input = value.get("build_tasks", {})
    if not isinstance(branches_input, dict) or not isinstance(builds_input, dict):
        raise BackupError("The saved Studio project preferences are invalid.")
    if len(branches_input) > 40 or len(builds_input) > 40:
        raise BackupError("Too many saved Studio project preferences were supplied.")

    branches = {}
    for slug, branch in branches_input.items():
        if not valid_slug(slug) or not isinstance(branch, str) or len(branch) > 255:
            raise BackupError("A saved Studio branch preference is invalid.")
        if branch and (branch.startswith("-") or any(ord(char) < 32 for char in branch)):
            raise BackupError("A saved Studio branch preference contains unsupported characters.")
        branches[slug] = branch

    build_tasks = {}
    for slug, task in builds_input.items():
        if not valid_slug(slug) or task not in ("build", "release"):
            raise BackupError("A saved Studio build preference is invalid.")
        build_tasks[slug] = task

    navigation = value.get("navigation", {})
    if not isinstance(navigation, dict):
        navigation = {}
    step = navigation.get("step", 1)
    if not isinstance(step, int) or isinstance(step, bool) or step not in (1, 2, 3, 4, 5):
        step = 1
    utility_view = navigation.get("utilityView", "")
    if navigation.get("view") == "tools" and utility_view in (
        "utilityHome", "guideView", "deviceChecksView", "historyView", "advancedView", "backupView"
    ):
        safe_navigation = {"view": "tools", "utilityView": utility_view, "step": step}
    else:
        safe_navigation = {"view": "workflow", "step": step}
    return {
        "version": 1,
        "theme": theme,
        "selected_project": selected,
        "backup_location": backup_location,
        "branches": branches,
        "build_tasks": build_tasks,
        "navigation": safe_navigation,
    }


def save_studio_preferences_from_stdin() -> None:
    """Store the dashboard's safe, portable preferences before archiving HOME."""
    raw = sys.stdin.readline()
    if raw == "":
        raise BackupError("The dashboard did not supply its Studio preferences.")
    raw = raw.rstrip("\r\n")
    if not raw or len(raw.encode("utf-8")) > 16_384:
        raise BackupError("The saved Studio preferences are empty or too large.")
    try:
        preferences = sanitize_studio_preferences(json.loads(raw))
    except json.JSONDecodeError as exc:
        raise BackupError("The saved Studio preferences are not valid JSON.") from exc

    directory = HOME / ".config" / "android-devconsole"
    destination = directory / "studio-preferences.json"
    if directory.is_symlink() or destination.is_symlink():
        raise BackupError("Refusing to write Studio preferences through a symbolic link.")
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(directory, 0o700)
    if destination.exists() and not destination.is_file():
        raise BackupError("The saved Studio preferences path is not a regular file.")
    temporary = directory / (".studio-preferences-" + str(os.getpid()) + ".tmp")
    try:
        temporary.write_text(json.dumps(preferences, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.chmod(temporary, 0o600)
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    say("DevConsole Studio theme, selected project, branch and build preferences saved for this backup.")


_last_cli_progress_phase = ""


def emit_progress(percent: int, phase: str) -> None:
    """Emit dashboard protocol records or concise phase changes for terminal users."""
    global _last_cli_progress_phase
    value = max(0, min(100, int(percent)))
    label = str(phase).replace("|", " ").replace(chr(13), " ").replace(chr(10), " ").strip()[:100]
    if os.environ.get("ANDROID_DEVCONSOLE_PROGRESS_PROTOCOL") == "1":
        print(f"DEVCONSOLE_PROGRESS|{value}|{label}", flush=True)
        return
    if label and label != _last_cli_progress_phase:
        say(f"{value}% · {label}")
        _last_cli_progress_phase = label


class ProgressReporter:
    """Map byte/item counts to a monotonic percentage within one operation stage."""
    def __init__(self, start: int, end: int, total: int, phase: str, report=None):
        self.start = max(0, min(100, int(start)))
        self.end = max(self.start, min(100, int(end)))
        self.total = max(0, int(total))
        self.phase = phase
        self.report = report or emit_progress
        self.current = 0
        self.last_percent = None
        self.report(self.start, self.phase)

    def advance(self, amount: int) -> None:
        self.current += max(0, int(amount))
        if self.total <= 0:
            percent = self.end
        else:
            fraction = min(1.0, self.current / self.total)
            percent = self.start + int((self.end - self.start) * fraction)
        if percent != self.last_percent:
            self.last_percent = percent
            self.report(percent, self.phase)

    def finish(self) -> None:
        if self.last_percent != self.end:
            self.last_percent = self.end
            self.report(self.end, self.phase)


def record_archive_skip(
    skipped: dict | None, category: str, archive_name: str, message: str
) -> None:
    """Record routine non-portable entries for one concise archive summary."""
    if skipped is None:
        say(message)
        return
    item = skipped.setdefault(category, {"count": 0, "examples": []})
    item["count"] = int(item.get("count", 0)) + 1
    examples = item.setdefault("examples", [])
    if len(examples) < 3:
        examples.append(archive_name)


def report_archive_skips(skipped: dict) -> None:
    """Report skipped entry totals without flooding the live operation log."""
    labels = (
        ("unsupported", "unsupported filesystem entries"),
        ("symlink", "non-portable or external symbolic links"),
        ("special", "unsupported file types"),
    )
    for category, label in labels:
        item = skipped.get(category, {})
        count = int(item.get("count", 0))
        if not count:
            continue
        examples = item.get("examples", [])
        detail = "; examples: " + ", ".join(str(value) for value in examples) if examples else ""
        if count > len(examples):
            detail += "; additional entries omitted"
        say(f"Skipped {count} {label}{detail}.")


class ProgressReader:
    """Count bytes as tarfile consumes a source file."""
    def __init__(self, stream, progress):
        self.stream = stream
        self.progress = progress

    def read(self, size=-1):
        chunk = self.stream.read(size)
        if chunk and self.progress is not None:
            self.progress.advance(len(chunk))
        return chunk


def capture(command: list[str], timeout: int = 60) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            command, text=True, encoding="utf-8", errors="replace",
            capture_output=True, timeout=timeout, check=False,
        )
    except FileNotFoundError as exc:
        raise BackupError(f"Required command not found: {command[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise BackupError(f"Command timed out: {command[0]}") from exc


def run_live(command: list[str], timeout: int = 3600) -> int:
    try:
        result = subprocess.run(command, timeout=timeout, check=False)
        return result.returncode
    except FileNotFoundError as exc:
        say(f"Command not found: {command[0]}")
        return 127
    except subprocess.TimeoutExpired:
        say(f"Command timed out: {command[0]}")
        return 124


def require_tools(*names: str) -> None:
    missing = [name for name in names if shutil.which(name) is None]
    if missing:
        termux_packages = {"gpg": "gnupg"}
        install_packages = list(dict.fromkeys(termux_packages.get(name, name) for name in missing))
        install = " ".join(install_packages)
        raise BackupError(
            "Missing required tools: " + ", ".join(missing)
            + ". Install the required Termux package(s) with: pkg install " + install
        )


def shared_storage_root() -> Path:
    """Return Android shared storage, never Termux's private app-data directory."""
    shared = HOME / "storage" / "shared"
    if not shared.is_dir():
        raise BackupError(
            "Android shared storage is not ready. Open Termux and run "
            "termux-setup-storage, grant permission, then retry. Backups must "
            "be outside Termux private storage so uninstalling Termux does not erase them."
        )
    try:
        resolved = shared.resolve(strict=True)
    except OSError as exc:
        raise BackupError("Android shared storage cannot be accessed. Re-run termux-setup-storage.") from exc
    if not resolved.is_dir() or not os.access(resolved, os.W_OK):
        raise BackupError(
            "Termux cannot write to Android shared storage. Re-run termux-setup-storage "
            "and grant the requested permission."
        )
    return resolved


def backup_root(destination: str | Path | None = None) -> Path:
    """Resolve or create a backup folder that remains inside Android shared storage."""
    shared = shared_storage_root()
    if destination is None or not str(destination).strip():
        requested = shared / BACKUP_FOLDER
    else:
        raw = str(destination).strip()
        if "\x00" in raw or "\n" in raw or "\r" in raw:
            raise BackupError("The backup folder path contains an unsupported character.")
        requested = Path(raw).expanduser()
        if not requested.is_absolute():
            requested = shared / requested

    try:
        directory = requested.resolve(strict=False)
        if not directory.is_relative_to(shared):
            raise BackupError(
                "Choose a backup folder inside Android shared storage. "
                "Termux private app storage is not safe for portable backups."
            )
        directory.mkdir(parents=True, exist_ok=True)
        directory = directory.resolve(strict=True)
    except BackupError:
        raise
    except OSError as exc:
        raise BackupError("The selected backup folder could not be created. Check its path and storage permission.") from exc

    if not directory.is_relative_to(shared) or not directory.is_dir():
        raise BackupError("The selected backup folder must be a directory inside Android shared storage.")
    if not os.access(directory, os.W_OK):
        raise BackupError("Termux cannot write to the selected backup folder.")
    return directory


def read_manual_packages() -> list[str]:
    result = capture(["apt-mark", "showmanual"])
    values = []
    for line in result.stdout.splitlines():
        name = line.strip()
        if name and PACKAGE_RE.fullmatch(name):
            values.append(name)
    return sorted(set(values))


def selected_java_path() -> str:
    java = shutil.which("java")
    if not java:
        return ""
    result = capture(["readlink", "-f", java])
    return result.stdout.strip() if result.returncode == 0 else java


def selected_java_version() -> str:
    java = shutil.which("java")
    if not java:
        return ""
    result = capture([java, "-version"])
    return (result.stderr or result.stdout).strip()[:800]


SDK_EXCLUDED_DIRECTORY_NAMES = {".temp", ".downloadIntermediates", "__pycache__"}
SDK_EXCLUDED_SUFFIXES = (".tmp", ".part", ".partial", ".lock", ".lck")
GRADLE_DISTRIBUTION_ROOTS = (
    (".gradle", "wrapper", "dists"),
    (".local", "state", "android-devconsole", "gradle-distributions"),
)
ANDROID_NATIVE_TOOL_NAMES = {"aapt", "aapt2", "aidl", "apksigner", "zipalign", "d8", "sdkmanager"}


def portable_path(value: str | Path | None) -> str:
    """Encode an absolute Termux path without storing the old device PREFIX."""
    if not value:
        return ""
    try:
        candidate = Path(value).expanduser()
        if not candidate.is_absolute():
            return candidate.as_posix()
        resolved = candidate.resolve(strict=False)
        for label, root in (("prefix", PREFIX), ("home", HOME)):
            try:
                return label + "/" + resolved.relative_to(root.resolve(strict=False)).as_posix()
            except ValueError:
                continue
    except (OSError, RuntimeError):
        return ""
    return ""


def resolve_portable_path(value: str | None) -> Path | None:
    """Resolve a manifest path against this Termux installation."""
    if not isinstance(value, str) or not value:
        return None
    if value.startswith("prefix/"):
        candidate = PREFIX / value[len("prefix/"):]
    elif value.startswith("home/"):
        candidate = HOME / value[len("home/"):]
    else:
        candidate = Path(value)
        # Version-1 snapshots stored absolute paths. Accept only a path that
        # already belongs to this installation; never recreate an old PREFIX.
        if candidate.is_absolute():
            try:
                candidate.resolve(strict=False).relative_to(PREFIX.resolve(strict=False))
            except (ValueError, OSError, RuntimeError):
                return None
        else:
            return None
    try:
        resolved = candidate.resolve(strict=False)
        if not resolved.is_relative_to(PREFIX.resolve(strict=False)) and not resolved.is_relative_to(HOME.resolve(strict=False)):
            return None
        return resolved
    except (OSError, RuntimeError):
        return None


def parse_properties_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith(("#", "!")) or "=" not in stripped:
                continue
            key, value = stripped.split("=", 1)
            values[key.strip()] = value.strip()
    except OSError:
        pass
    return values


def _read_source_properties(path: Path) -> dict[str, str]:
    values = parse_properties_file(path)
    return {
        key: value for key, value in values.items()
        if key in {"Pkg.Desc", "Pkg.Revision", "Pkg.Path", "AndroidVersion.ApiLevel", "Platform.Version"}
    }


def _package_versions() -> list[dict[str, str]]:
    if not shutil.which("dpkg-query"):
        return []
    result = capture(["dpkg-query", "-W", "-f=${Package}\t${Version}\n"], timeout=120)
    if result.returncode != 0:
        return []
    records = []
    for line in result.stdout.splitlines():
        fields = line.split("\t", 1)
        if len(fields) == 2 and PACKAGE_RE.fullmatch(fields[0]):
            records.append({"name": fields[0], "version": fields[1][:160]})
    return records


def _java_inventory(packages: list[str]) -> dict:
    java = shutil.which("java") or ""
    javac = shutil.which("javac") or ""
    if java and shutil.which("readlink"):
        result = capture(["readlink", "-f", java])
        java = result.stdout.strip() if result.returncode == 0 else java
    if javac and shutil.which("readlink"):
        result = capture(["readlink", "-f", javac])
        javac = result.stdout.strip() if result.returncode == 0 else javac
    java_home = os.environ.get("JAVA_HOME", "")
    if not java_home and java:
        java_home = str(Path(java).parent.parent)
    return {
        "java_path": portable_path(java),
        "javac_path": portable_path(javac),
        "java_home": portable_path(java_home),
        "java_version": selected_java_version(),
        "packages": [name for name in packages if name.startswith(("openjdk-", "openjdk"))],
    }


def _gradle_inventory() -> dict:
    roots = [
        HOME / ".gradle" / "wrapper" / "dists",
        HOME / ".local" / "state" / "android-devconsole" / "gradle-distributions",
    ]
    distributions: list[dict] = []
    extracted: list[dict[str, str]] = []
    for root in roots:
        if not root.is_dir():
            continue
        for current, dirs, files in os.walk(root, followlinks=False):
            dirs[:] = sorted(d for d in dirs if d not in SDK_EXCLUDED_DIRECTORY_NAMES and not d.endswith(SDK_EXCLUDED_SUFFIXES))
            current_path = Path(current)
            for name in sorted(files):
                candidate = current_path / name
                if name.lower().endswith(".zip") and not name.endswith(SDK_EXCLUDED_SUFFIXES):
                    try:
                        match = re.search(r"gradle-([0-9]+(?:\.[0-9]+)*)", name)
                        valid_zip = False
                        if zipfile.is_zipfile(candidate):
                            try:
                                with zipfile.ZipFile(candidate) as distribution:
                                    valid_zip = distribution.testzip() is None
                            except (OSError, zipfile.BadZipFile):
                                valid_zip = False
                        distributions.append({
                            "path": "home/" + candidate.relative_to(HOME).as_posix(),
                            "size": candidate.stat().st_size,
                            "sha256": sha256_file(candidate),
                            "version": match.group(1) if match else "",
                            "verified_zip": valid_zip,
                        })
                    except OSError:
                        continue
            gradle_executable = current_path / "bin" / "gradle"
            if gradle_executable.is_file() and os.access(gradle_executable, os.X_OK):
                extracted.append({
                    "size": gradle_executable.stat().st_size,
                    "sha256": sha256_file(gradle_executable),
                    "path": "home/" + gradle_executable.relative_to(HOME).as_posix(),
                    "version_dir": current_path.name,
                })
    override = parse_properties_file(HOME / ".gradle" / "gradle.properties").get("android.aapt2FromMavenOverride", "")
    return {
        "distribution_archives": distributions,
        "extracted_installations": extracted,
        "wrapper_cache_present": (HOME / ".gradle" / "wrapper" / "dists").is_dir(),
        "devconsole_cache_present": (HOME / ".local" / "state" / "android-devconsole" / "gradle-distributions").is_dir(),
        "aapt2_override": portable_path(override) if Path(override).is_absolute() else override,
    }


def _sdk_inventory() -> dict:
    sdk = PREFIX / "opt" / "android-sdk"
    inventory: dict = {
        "present": sdk.is_dir(),
        "root": "prefix/opt/android-sdk",
        "architecture": platform.machine(),
        "components": [],
        "required_paths": [],
        "checksums": [],
        "licenses_present": (sdk / "licenses").is_dir(),
        "package_metadata_present": (sdk / "packages.xml").is_file(),
    }
    if not sdk.is_dir():
        return inventory
    components: list[dict[str, str]] = []
    for collection, kind in (("platforms", "platform"), ("build-tools", "build-tools"), ("cmdline-tools", "command-line-tools")):
        base = sdk / collection
        if not base.is_dir():
            continue
        for directory in sorted(base.iterdir(), key=lambda p: p.name):
            if directory.is_symlink() or not directory.is_dir():
                continue
            properties = _read_source_properties(directory / "source.properties")
            record = {
                "type": kind,
                "directory": collection + "/" + directory.name,
                "revision": properties.get("Pkg.Revision", ""),
                "package_path": properties.get("Pkg.Path", ""),
                "description": properties.get("Pkg.Desc", ""),
            }
            if kind == "platform":
                record["android_jar"] = "platforms/" + directory.name + "/android.jar"
                inventory["required_paths"].append(record["android_jar"])
                for tool in ("aapt2", "zipalign", "apksigner", "d8", "aidl"):
                    if (directory / tool).exists():
                        inventory["required_paths"].append(collection + "/" + directory.name + "/" + tool)
            elif kind == "command-line-tools":
                if (directory / "bin" / "sdkmanager").is_file():
                    inventory["required_paths"].append(collection + "/" + directory.name + "/bin/sdkmanager")
            if (directory / "source.properties").is_file():
                inventory["required_paths"].append(collection + "/" + directory.name + "/source.properties")
            components.append(record)
    inventory["components"] = components
    checksums: list[dict] = []
    for current, dirs, files in os.walk(sdk, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in SDK_EXCLUDED_DIRECTORY_NAMES and not d.endswith(SDK_EXCLUDED_SUFFIXES))
        current_path = Path(current)
        for name in sorted(files):
            candidate = current_path / name
            relative = candidate.relative_to(sdk).as_posix()
            sdk_relative_parts = current_path.relative_to(sdk).parts
            should_hash = (
                name in ANDROID_NATIVE_TOOL_NAMES
                or name.startswith(("aapt2.", "zipalign."))
                or name in {"android.jar", "source.properties", "packages.xml"}
                or "licenses" in sdk_relative_parts
            )
            if not should_hash or candidate.is_symlink() or not candidate.is_file():
                continue
            try:
                checksums.append({
                    "path": relative, "size": candidate.stat().st_size,
                    "sha256": sha256_file(candidate),
                })
            except OSError:
                continue
    inventory["checksums"] = checksums
    return inventory


def collect_android_dev_environment(packages: list[str]) -> dict:
    relevant_packages = [
        name for name in packages
        if name in ANDROID_NATIVE_TOOL_NAMES or name.startswith(("openjdk-", "aapt", "android-tools"))
    ]
    return {
        "architecture": platform.machine(),
        "sdk": _sdk_inventory(),
        "java": _java_inventory(packages),
        "gradle": _gradle_inventory(),
        "termux_native_packages": relevant_packages,
        "installed_package_versions": _package_versions(),
        "environment_paths": {
            "ANDROID_HOME": portable_path(os.environ.get("ANDROID_HOME", "")),
            "ANDROID_SDK_ROOT": portable_path(os.environ.get("ANDROID_SDK_ROOT", "")),
            "JAVA_HOME": portable_path(os.environ.get("JAVA_HOME", "")),
        },
    }


def _tree_size(root: Path, exclude) -> int:
    total = 0
    if not root.exists() or root.is_symlink():
        return total
    try:
        with os.scandir(root) as entries:
            for entry in entries:
                try:
                    relative = (entry.name,)
                    if exclude(relative) or entry.is_symlink():
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        total += _tree_size(Path(entry.path), lambda nested, prefix=relative: exclude(prefix + nested))
                    elif entry.is_file(follow_symlinks=False):
                        total += entry.stat(follow_symlinks=False).st_size
                except OSError:
                    continue
    except OSError:
        return total
    return total


def format_bytes(value: int) -> str:
    amount = float(max(0, value))
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if amount < 1024 or unit == "TiB":
            return f"{amount:.1f} {unit}"
        amount /= 1024
    return f"{amount:.1f} TiB"


def estimate_backup_size(include_dev_environment: bool = True) -> dict[str, int]:
    home_bytes = _tree_size(HOME, lambda relative: excluded_home_path(relative, include_dev_environment))
    prefix_etc_bytes = _tree_size(PREFIX / "etc", excluded_prefix_etc_path)
    sdk = PREFIX / "opt" / "android-sdk"
    sdk_bytes = _tree_size(sdk, excluded_sdk_path) if include_dev_environment else 0
    source_bytes = home_bytes + prefix_etc_bytes + sdk_bytes
    reserve = max(16 * 1024 * 1024, int(source_bytes * 0.05))
    return {
        "home_bytes": home_bytes, "prefix_etc_bytes": prefix_etc_bytes,
        "sdk_bytes": sdk_bytes, "source_bytes": source_bytes,
        "private_required": source_bytes + reserve, "shared_required": source_bytes + reserve,
    }


def ensure_backup_space(destination: Path, estimate: dict[str, int]) -> None:
    private_free = shutil.disk_usage(tempfile.gettempdir()).free
    shared_free = shutil.disk_usage(destination).free
    same_device = os.stat(tempfile.gettempdir()).st_dev == os.stat(destination).st_dev
    private_required = estimate["private_required"] + (estimate["shared_required"] if same_device else 0)
    say("Full backup size estimate (uncompressed inputs):")
    say(f"  HOME/projects/configuration: {format_bytes(estimate['home_bytes'])}")
    say(f"  Android SDK: {format_bytes(estimate['sdk_bytes'])}")
    say(f"  Included source data: {format_bytes(estimate['source_bytes'])}")
    say(f"  Conservative temporary-storage requirement: {format_bytes(estimate['private_required'])}")
    say(f"  Encrypted shared-storage reserve: {format_bytes(estimate['shared_required'])}")
    if private_free < private_required or shared_free < estimate["shared_required"]:
        raise BackupError(
            "Insufficient free storage for a safe snapshot. "
            f"Private storage has {format_bytes(private_free)} free; "
            f"shared storage has {format_bytes(shared_free)} free. "
            "No existing snapshot was changed."
        )


def excluded_sdk_path(relative: tuple[str, ...]) -> bool:
    return (
        any(part in SDK_EXCLUDED_DIRECTORY_NAMES for part in relative)
        or (relative and relative[-1].endswith(SDK_EXCLUDED_SUFFIXES))
    )


def collect_manifest(packages: list[str], include_dev_environment: bool = True) -> dict:
    return {
        "format": "android-termux-devconsole-backup",
        "format_version": FORMAT_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "termux_version": os.environ.get("TERMUX_VERSION", ""),
        "home_path": "$HOME",
        "prefix_path": "$PREFIX",
        "python_version": sys.version,
        "manual_packages": packages,
        "java_path": portable_path(selected_java_path()),
        "java_version": selected_java_version(),
        "android_development": collect_android_dev_environment(packages) if include_dev_environment else {"included": False},
        "excluded_generated_data": [
            "Gradle dependency caches, daemon state, native transform caches and temporary files",
            "Android/Gradle build output directories named build",
            "node_modules, npm/pip caches and Python bytecode caches",
            "DevConsole operation log files",
        ],
        "excluded_sensitive_data": [
            "Remembered DevConsole Release-signing passwords; re-enter them after restoring on a device",
        ],
        "included_user_data": [
            "Termux HOME, projects and Git history",
            "shell and application configuration",
            "GitHub CLI authentication, SSH keys and local signing keystores",
            "DevConsole Studio theme, selected project, branch and build preferences",
            "Termux package inventory and selected Java executable",
            "Android SDK under PREFIX/opt/android-sdk, including installed platforms, Build Tools, command-line tools and custom ARM64 utilities",
            "Verified Gradle distribution archives and extracted Gradle installations, excluding dependency caches and daemon state",
            "Termux PREFIX/opt Android SDK and PREFIX/etc configuration (excluding apt package lists and dpkg state)",
        ],
        "encryption": "GnuPG symmetric encryption, AES-256, SHA-512 S2K",
    }


def excluded_home_path(relative: tuple[str, ...], include_dev_environment: bool = True) -> bool:
    if not relative:
        return False
    if any(part in EXCLUDED_DIRECTORY_NAMES for part in relative):
        return True
    if any(relative[:len(prefix)] == prefix for prefix in EXCLUDED_GRADLE_PATHS):
        return True
    if any(relative[:len(prefix)] == prefix for prefix in EXCLUDED_HOME_PREFIXES):
        return True
    if relative[-1].endswith(SDK_EXCLUDED_SUFFIXES):
        return True
    if not include_dev_environment and any(relative[:len(prefix)] == prefix for prefix in GRADLE_DISTRIBUTION_ROOTS):
        return True
    return False


def safe_relative_symlink(relative: tuple[str, ...], linkname: str, *, archive_path: bool = False) -> bool:
    """Permit only relative links whose lexical target remains inside their tree."""
    if not linkname or linkname.startswith("/") or "\x00" in linkname or "\\" in linkname:
        return False
    import posixpath
    parent_parts = relative[1:-1] if archive_path else relative[:-1]
    parent = "/".join(parent_parts)
    normalized = posixpath.normpath(posixpath.join(parent, linkname))
    return normalized == "." or (normalized != ".." and not normalized.startswith("../") and not normalized.startswith("/"))


def excluded_prefix_etc_path(relative: tuple[str, ...]) -> bool:
    return any(relative[:len(prefix)] == prefix for prefix in PREFIX_ETC_EXCLUDED)


def add_tree(
    tar: tarfile.TarFile, source: Path, archive_name: str,
    relative: tuple[str, ...], exclude, progress=None, skipped: dict | None = None
) -> None:
    """Add files one at a time; never follow symlinks while walking."""
    if relative and exclude(relative):
        return
    try:
        info = tar.gettarinfo(str(source), arcname=archive_name)
    except OSError as exc:
        say(f"Skipping unreadable path: {archive_name} ({exc})")
        return

    if info is None:
        record_archive_skip(
            skipped, "unsupported", archive_name,
            f"Skipping unsupported filesystem entry: {archive_name}",
        )
        return

    if info.isdir():
        tar.addfile(info)
        try:
            children = sorted(os.scandir(source), key=lambda entry: entry.name.casefold())
        except OSError as exc:
            say(f"Could not read directory: {archive_name} ({exc})")
            return
        for child in children:
            child_path = source / child.name
            child_relative = relative + (child.name,)
            add_tree(
                tar, child_path, archive_name + "/" + child.name,
                child_relative, exclude, progress, skipped,
            )
        return

    if info.isfile():
        try:
            with source.open("rb") as stream:
                tar.addfile(info, ProgressReader(stream, progress))
        except OSError as exc:
            say(f"Skipping unreadable file: {archive_name} ({exc})")
        return

    if info.issym():
        if safe_relative_symlink(relative, info.linkname):
            tar.addfile(info)
        else:
            record_archive_skip(
                skipped, "symlink", archive_name,
                f"Skipping non-portable or external symlink: {archive_name}",
            )
        return

    # Sockets, devices, FIFOs and other special files are not portable.
    record_archive_skip(
        skipped, "special", archive_name,
        f"Skipping unsupported file type: {archive_name}",
    )


def add_metadata(tar: tarfile.TarFile, name: str, payload: bytes) -> None:
    info = tarfile.TarInfo(name)
    info.size = len(payload)
    info.mode = 0o600
    info.mtime = int(datetime.now(timezone.utc).timestamp())
    tar.addfile(info, __import__("io").BytesIO(payload))


def create_plain_archive(path: Path, include_dev_environment: bool = True, progress=None) -> dict:
    emit_progress(2, "Collecting package, project and toolchain inventory")
    packages = read_manual_packages()
    manifest = collect_manifest(packages, include_dev_environment)
    say("Creating inventory of installed Termux packages…")

    skipped_entries: dict = {}
    with tarfile.open(path, mode="w:gz", compresslevel=6, format=tarfile.PAX_FORMAT) as tar:
        say("Archiving Termux HOME, project repositories and selected Gradle distributions…")
        add_tree(
            tar, HOME, "home", (),
            lambda relative: excluded_home_path(relative, include_dev_environment),
            progress, skipped_entries,
        )
        etc = PREFIX / "etc"
        if etc.is_dir():
            say("Archiving Termux configuration under PREFIX/etc…")
            add_tree(tar, etc, "prefix-etc", (), excluded_prefix_etc_path, progress, skipped_entries)

        sdk = PREFIX / "opt" / "android-sdk"
        if include_dev_environment and sdk.is_dir():
            say("Archiving the complete installed Android SDK and custom native tools…")
            add_tree(tar, sdk, "prefix-opt/android-sdk", (), excluded_sdk_path, progress, skipped_entries)
        elif include_dev_environment:
            say("Android SDK directory is absent; the manifest records that no SDK was available.")

        add_metadata(
            tar, "metadata/manifest.json",
            (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
        )
        add_metadata(
            tar, "metadata/packages-manual.txt",
            ("\n".join(packages) + ("\n" if packages else "")).encode("utf-8"),
        )

        pip = shutil.which("python")
        if pip:
            result = capture([pip, "-m", "pip", "freeze"], timeout=120)
            if result.returncode == 0:
                add_metadata(tar, "metadata/pip-default.txt", result.stdout.encode("utf-8"))

    report_archive_skips(skipped_entries)
    return manifest


def read_passphrase(from_stdin: bool, confirm: bool = False) -> str:
    if from_stdin:
        value = sys.stdin.readline()
        if value == "":
            raise BackupError("No encryption passphrase was received.")
        password = value.rstrip("\r\n")
    else:
        password = getpass.getpass("Encryption passphrase (minimum 12 characters): ")
        if confirm:
            second = getpass.getpass("Confirm encryption passphrase: ")
            if password != second:
                raise BackupError("The passphrases do not match.")
    if len(password) < MIN_PASSPHRASE_LENGTH:
        raise BackupError("Use an encryption passphrase with at least 12 characters.")
    if len(password) > 1024 or "\n" in password or "\r" in password:
        raise BackupError("The encryption passphrase is too long or contains a line break.")
    return password


def _run_gpg_with_progress(
    command: list[str],
    password: str,
    target_path: Path,
    expected_bytes: int,
    start_pct: int,
    end_pct: int,
    phase_label: str,
) -> tuple[int, str]:
    done = threading.Event()

    def _watch() -> None:
        last_pct = start_pct
        while not done.wait(0.4):
            if expected_bytes > 0 and target_path.exists():
                try:
                    written = target_path.stat().st_size
                    ratio = min(1.0, written / max(1, expected_bytes))
                    pct = start_pct + int((end_pct - start_pct) * ratio)
                    if pct > last_pct:
                        last_pct = pct
                        emit_progress(pct, phase_label)
                except OSError:
                    pass

    watcher = threading.Thread(target=_watch, daemon=True)
    watcher.start()
    try:
        result = subprocess.run(
            command,
            input=(password + "\n").encode("utf-8"),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            check=False,
        )
    finally:
        done.set()
        watcher.join(timeout=1.0)
    detail = result.stderr.decode("utf-8", errors="replace").strip() if result.stderr else ""
    return result.returncode, detail


def encrypt_archive(plain: Path, encrypted: Path, password: str) -> None:
    require_tools("gpg")
    say("Encrypting the snapshot with GPG AES-256…")
    command = [
        "gpg", "--batch", "--yes", "--no-tty", "--pinentry-mode", "loopback",
        "--passphrase-fd", "0", "--symmetric", "--cipher-algo", "AES256",
        "--s2k-digest-algo", "SHA512", "--output", str(encrypted), str(plain),
    ]
    expected = plain.stat().st_size if plain.exists() else 0
    rc, detail = _run_gpg_with_progress(
        command, password, encrypted, expected, 80, 92, "Encrypting the backup snapshot"
    )
    if rc != 0:
        encrypted.unlink(missing_ok=True)
        raise BackupError("GPG encryption failed. " + detail[-700:])
    os.chmod(encrypted, 0o600)


def sha256_file(path: Path, progress=None) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
            if progress is not None:
                progress.advance(len(chunk))
    if progress is not None:
        progress.finish()
    return digest.hexdigest()


def write_checksum(archive: Path, progress=None) -> Path:
    checksum = archive.with_name(archive.name + ".sha256")
    data = f"{sha256_file(archive, progress)}  {archive.name}\n"
    temporary = checksum.with_name(checksum.name + ".tmp")
    temporary.write_text(data, encoding="ascii")
    os.chmod(temporary, 0o600)
    os.replace(temporary, checksum)
    return checksum


def write_portable_restore_helper(destination: Path) -> tuple[Path, Path]:
    """Copy a standalone Python restore utility plus a pre-Python shell bootstrap."""
    source = Path(__file__).resolve()
    script_target = destination / "termux_backup.py"
    shutil.copyfile(source, script_target)
    os.chmod(script_target, 0o600)

    shell_target = destination / "restore.sh"
    shell_script = """#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)"

if [[ ! -d "$HOME/storage/shared" ]]; then
  echo "Requesting Android shared-storage access..."
  if command -v termux-setup-storage >/dev/null 2>&1; then
    termux-setup-storage || true
  fi
fi
if [[ ! -d "$HOME/storage/shared" ]]; then
  echo "Shared storage is not available. Run termux-setup-storage, grant Android permission, then rerun this script."
  exit 1
fi
if [[ ! -r "$SCRIPT_DIR" ]]; then
  echo "The backup folder is not readable: $SCRIPT_DIR"
  exit 1
fi
if ! command -v pkg >/dev/null 2>&1; then
  echo "The Termux package manager is unavailable. Reinstall Termux from the same trusted distribution source."
  exit 1
fi

# Termux is a rolling release: do not leave GnuPG linked against an older
# libgcrypt after installing/updating only part of the package set. Check that
# GnuPG can actually start; command -v alone does not detect a shared-library
# ABI mismatch such as "libgcrypt is too old".
needs_package_repair=false
if ! command -v python >/dev/null 2>&1 || ! command -v gpg >/dev/null 2>&1; then
  needs_package_repair=true
elif ! gpg --version >/dev/null 2>&1; then
  echo "GnuPG is installed but cannot start. Repairing the Termux package set..."
  needs_package_repair=true
fi

if [[ "$needs_package_repair" == true ]]; then
  if ! pkg update -y; then
    echo "The configured Termux mirror failed. Choose a working official main mirror and retry."
    if ! command -v termux-change-repo >/dev/null 2>&1; then
      echo "termux-change-repo is unavailable. Check your Termux installation and network."
      exit 1
    fi
    termux-change-repo
    pkg update -y || {
      echo "Package index refresh still failed. Fix the mirror/network, then rerun: bash \"$0\""
      exit 1
    }
  fi
  echo "Updating the complete Termux rolling package set to keep GnuPG and libgcrypt compatible..."
  pkg upgrade -y || {
    echo "The Termux package upgrade failed. Fix the mirror/network, then rerun: bash \"$0\""
    exit 1
  }
  pkg install -y python gnupg || {
    echo "Could not install Python and GnuPG. Fix the selected Termux mirror/network and rerun this script."
    exit 1
  }
fi

command -v python >/dev/null 2>&1 || { echo "Python was not installed successfully."; exit 1; }
command -v gpg >/dev/null 2>&1 || { echo "GnuPG was not installed successfully."; exit 1; }
gpg --version >/dev/null 2>&1 || {
  echo "GnuPG still cannot start after the Termux package repair. Run termux-change-repo, select a current official main mirror, then run pkg update && pkg upgrade -y and retry."
  exit 1
}

echo "GnuPG runtime check passed:"
gpg --version | head -n 2
echo "Starting the local restore. When several backups exist, choose one from the numbered list."
exec python "$SCRIPT_DIR/termux_backup.py" restore local "$SCRIPT_DIR"
"""
    shell_target.write_text(shell_script, encoding="utf-8")
    os.chmod(shell_target, 0o700)

    readme_target = destination / "RESTORE-AFTER-TERMUX-REINSTALL.txt"
    shell_command = "bash " + shlex.quote(str(shell_target))
    script_command = "python " + shlex.quote(str(script_target))
    instructions = f"""ANDROID TERMUX DEVCONSOLE - PORTABLE RESTORE

This folder contains an encrypted backup, its SHA-256 checksum, a standalone
restore utility and a shell bootstrap. The helper files contain no credentials.

1. Reinstall the Termux Android app from the SAME trusted distribution source
   and signing identity as before.
2. Open Termux and run:
     termux-setup-storage
   Grant Android shared-storage permission when prompted.
3. Start the self-bootstrapping restore:
     {shell_command}
   The shell helper checks that GnuPG actually starts, not merely that its
   executable exists. If Python/GnuPG is missing or GnuPG reports a shared
   library error such as an old libgcrypt, it refreshes package indexes and
   runs a full pkg upgrade to keep Termux's rolling packages compatible.
   It offers termux-change-repo if the configured mirror fails. You do not
   need to install Python or GnuPG manually first.
4. If multiple encrypted backups are present, choose the intended snapshot
   from the numbered list showing its date, size and checksum availability.
   The restore never silently picks the newest file when several snapshots exist.
   Enter the SAME encryption passphrase used when the backup was made.

The local data restore does not require a DevConsole clone or a GitHub request.
After restoring files and packages, the helper:
- installs missing Termux-native AAPT, AAPT2, AIDL and zipalign tools where available;
- on ARM64, preserves incompatible Google x86-64 SDK tools and links the
  corresponding Termux-native executables into the restored Android SDK;
- uses the saved GitHub CLI login and recorded UPDATE_BRANCH to clone the
  private DevConsole source checkout if it is missing or incomplete;
- reinstalls the DevConsole launcher/dashboard and runs the toolchain doctor.

Do not run the toolchain doctor before restoring the backup. Java, Javac and
Android SDK checks are expected to fail on a fresh Termux installation. The
restore runs the doctor after files, packages and SDK components are recovered.

If the private GitHub login is missing or expired, the helper reports it and
prints the authentication steps. Complete them in Termux with:
     pkg install -y git gh
     gh auth login --hostname github.com --git-protocol https --web
     gh auth setup-git
Then use the branch-aware recovery commands in the browser's offline recovery
page or the repository's TERMUX-BACKUP-RESTORE.md guide. Do not switch blindly
to main; the original DevConsole branch is stored in install-state when present.

For a GitHub-only restore, install GitHub CLI and authenticate first:
     pkg install -y gh
     gh auth login --hostname github.com --git-protocol https --web
     {script_command} restore github
The CLI account must be able to read the private backup repository.

The restore script verifies the SHA-256 checksum and GPG authentication before
writing data. It then restores Termux configuration and packages, projects,
the Android SDK, verified Gradle distributions, Java selection and shell paths.
Package-manager changes, native SDK tool normalization, private repository
cloning and the DevConsole installer are post-commit operations and cannot all
be rolled back as one unit. Review the restore summary and any manual steps.

To rerun the toolchain doctor after restore:
     {script_command} doctor --toolchain
After closing and reopening Termux, launch the dashboard with:
     android-devconsole --web

The Termux Android app itself, Termux add-on APKs, Android Studio and other
Android/desktop applications are not included. Install those separately.
Disposable Gradle dependency caches, daemon state, build outputs, node_modules
and other temporary caches are excluded and will be recreated as needed.

Keep the encryption passphrase separately. It is not saved in this folder.
"""
    temporary = readme_target.with_name(readme_target.name + ".tmp")
    temporary.write_text(instructions, encoding="utf-8")
    os.chmod(temporary, 0o600)
    os.replace(temporary, readme_target)
    return script_target, readme_target


def create_snapshot(
    password: str,
    include_dev_environment: bool = True,
    destination_path: str | Path | None = None,
) -> tuple[Path, Path]:
    require_tools("gpg")
    emit_progress(1, "Checking storage and preparing the backup")
    destination = backup_root(destination_path)
    estimate = estimate_backup_size(include_dev_environment)
    ensure_backup_space(destination, estimate)
    helper_script, helper_readme = write_portable_restore_helper(destination)
    say(f"Portable restore utility: {helper_script}")
    say(f"Recovery instructions: {helper_readme}")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    name = f"termux-devconsole-{stamp}{ARCHIVE_SUFFIX}"
    target = destination / name
    encrypted_tmp = destination / (name + ".partial")
    if target.exists() or encrypted_tmp.exists():
        raise BackupError("A snapshot with this timestamp already exists. Retry in a few seconds.")

    try:
        with tempfile.TemporaryDirectory(prefix="devconsole-backup-") as temporary:
            plain = Path(temporary) / "snapshot.tar.gz"
            archive_progress = ProgressReporter(
                4, 68, estimate["source_bytes"], "Archiving Termux files and development tools"
            )
            create_plain_archive(plain, include_dev_environment, archive_progress)
            archive_progress.finish()
            # Keep plaintext only in Termux-private temporary storage. GPG writes
            # the encrypted partial directly to shared storage, avoiding another
            # large encrypted copy in private storage.
            emit_progress(70, "Encrypting the snapshot with GPG AES-256")
            encrypt_archive(plain, encrypted_tmp, password)
        os.chmod(encrypted_tmp, 0o600)
        os.replace(encrypted_tmp, target)
        checksum_progress = ProgressReporter(
            86, 98, target.stat().st_size, "Calculating the encrypted archive SHA-256 checksum"
        )
        checksum = write_checksum(target, checksum_progress)
        emit_progress(99, "Verifying the completed encrypted snapshot")
    except BaseException:
        # SIGINT from the dashboard Cancel control must not leave a partial or
        # apparently complete encrypted snapshot behind.
        encrypted_tmp.unlink(missing_ok=True)
        target.unlink(missing_ok=True)
        target.with_name(target.name + ".sha256").unlink(missing_ok=True)
        raise

    say(f"Encrypted local snapshot: {target}")
    say(f"Encrypted archive size: {format_bytes(target.stat().st_size)}")
    say(f"SHA-256 checksum: {target.name}.sha256")
    emit_progress(99, "Encrypted snapshot saved and verified")
    return target, checksum


def validate_repository(value: str | None) -> str:
    repo = (value or "").strip()
    if not repo:
        result = capture(["gh", "api", "user", "--jq", ".login"])
        owner = result.stdout.strip()
        if result.returncode != 0 or not re.fullmatch(r"[A-Za-z0-9-]{1,39}", owner):
            raise BackupError("Could not determine the GitHub account. Run gh auth login first.")
        repo = f"{owner}/{DEFAULT_REPO_NAME}"
    if not REPO_RE.fullmatch(repo):
        raise BackupError("Repository must be in owner/name format using a valid GitHub name.")
    return repo


def ensure_private_repository(repo: str) -> None:
    require_tools("gh")
    auth = capture(["gh", "auth", "status", "--hostname", "github.com"])
    if auth.returncode != 0:
        raise BackupError("GitHub CLI is not authenticated. Run gh auth login and retry.")

    view = capture(["gh", "repo", "view", repo, "--json", "isPrivate", "--jq", ".isPrivate"])
    if view.returncode != 0:
        say(f"Creating private GitHub backup repository: {repo}")
        created = capture([
            "gh", "repo", "create", repo, "--private", "--add-readme",
            "--description", "Private repository for client-side encrypted Termux DevConsole backups.",
        ], timeout=180)
        if created.returncode != 0:
            raise BackupError("Could not create the private backup repository. " + created.stderr.strip()[-700:])
        view = capture(["gh", "repo", "view", repo, "--json", "isPrivate", "--jq", ".isPrivate"])

    if view.returncode != 0 or view.stdout.strip().lower() != "true":
        raise BackupError(
            f"Refusing to upload: {repo} is not confirmed private. "
            "Choose a private GitHub repository; DevConsole never uploads snapshots to public repositories."
        )


def upload_snapshot(archive: Path, checksum: Path, repo_value: str | None) -> str:
    if archive.stat().st_size > MAX_GITHUB_ASSET_BYTES:
        raise BackupError(
            "The encrypted snapshot exceeds the GitHub Release asset size limit configured by DevConsole. "
            "The local encrypted copy is preserved; use the local backup route or reduce included data."
        )
    repo = validate_repository(repo_value)
    ensure_private_repository(repo)
    tag = "termux-backup-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    title = "Termux encrypted backup " + datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    notes = (
        "Client-side GPG AES-256 encrypted Termux DevConsole snapshot. "
        "The release contains only an encrypted archive and SHA-256 checksum; "
        "no plaintext home directory, credentials, SSH keys or keystores are committed."
    )
    say(f"Uploading encrypted snapshot to private repository {repo}…")
    result = capture([
        "gh", "release", "create", tag, str(archive), str(checksum),
        "--repo", repo, "--title", title, "--notes", notes,
    ], timeout=1800)
    if result.returncode != 0:
        raise BackupError(
            "GitHub upload failed. The encrypted local copy is still available at "
            + str(archive) + ". " + result.stderr.strip()[-900:]
        )
    say(f"GitHub backup published: {repo} · {tag}")
    return tag


def verify_checksum(archive: Path, checksum: Path, progress=None) -> None:
    if not checksum.is_file():
        raise BackupError(f"Checksum file is missing: {checksum}")
    try:
        fields = checksum.read_text(encoding="ascii").strip().split()
    except (OSError, UnicodeError) as exc:
        raise BackupError("Could not read the SHA-256 checksum file.") from exc
    if len(fields) < 1 or not re.fullmatch(r"[0-9a-fA-F]{64}", fields[0]):
        raise BackupError("The SHA-256 checksum file is malformed.")
    actual = sha256_file(archive, progress)
    if actual.lower() != fields[0].lower():
        raise BackupError("SHA-256 verification failed. The encrypted snapshot may be incomplete or modified.")


def latest_local_snapshot(directory_path: str | Path | None = None) -> Path:
    directory = backup_root(directory_path)
    candidates = sorted(
        (path for path in directory.glob("*" + ARCHIVE_SUFFIX) if path.is_file()),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    if not candidates:
        raise BackupError(f"No local encrypted snapshots were found in {directory}.")
    return candidates[0]


def _local_snapshot_candidates(directory: Path) -> list[Path]:
    """List regular encrypted snapshots in newest-first order, without following symlinks."""
    try:
        candidates = [
            path for path in directory.iterdir()
            if path.name.endswith(ARCHIVE_SUFFIX)
            and not path.is_symlink()
            and path.is_file()
        ]
    except OSError as exc:
        raise BackupError(f"Could not list local backups in {directory}: {exc}") from exc
    return sorted(candidates, key=lambda path: path.stat().st_mtime_ns, reverse=True)


def _snapshot_has_checksum(archive: Path) -> bool:
    checksum = archive.with_name(archive.name + ".sha256")
    return not checksum.is_symlink() and checksum.is_file()


def _format_snapshot_size(size: int) -> str:
    value = float(max(0, size))
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024 or unit == "TiB":
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TiB"


def _format_snapshot_date(archive: Path) -> str:
    match = re.fullmatch(r"termux-devconsole-(\d{8}T\d{6}Z)" + re.escape(ARCHIVE_SUFFIX), archive.name)
    try:
        if match:
            created = datetime.strptime(match.group(1), "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
            return created.astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
        return datetime.fromtimestamp(archive.stat().st_mtime).astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
    except (OSError, ValueError, OverflowError):
        return "date unavailable"


def _choose_local_snapshot(directory: Path, interactive: bool = False) -> Path:
    candidates = _local_snapshot_candidates(directory)
    if not candidates:
        raise BackupError(f"No local encrypted snapshots were found in {directory}.")

    if len(candidates) == 1:
        selected = candidates[0]
        if not _snapshot_has_checksum(selected):
            raise BackupError(
                f"The only local snapshot is missing its checksum file: "
                f"{selected.name}. Restore cannot continue safely."
            )
        say("Only one local backup was found; selecting: " + selected.name)
        return selected

    say(f"Found {len(candidates)} local encrypted backups in {directory}:")
    for index, candidate in enumerate(candidates, 1):
        try:
            size = _format_snapshot_size(candidate.stat().st_size)
        except OSError:
            size = "size unavailable"
        checksum_label = "checksum available" if _snapshot_has_checksum(candidate) else "CHECKSUM MISSING - not restorable"
        say(
            f"  {index}. {_format_snapshot_date(candidate)} · {size} · "
            f"{candidate.name} · {checksum_label}"
        )

    if not interactive:
        raise BackupError(
            "Multiple local backups were found. Refusing to guess which one to restore. "
            "Run this command in an interactive Termux terminal to choose a numbered backup, "
            "or provide the exact encrypted archive path."
        )

    while True:
        try:
            choice = input("Enter the backup number to restore, or q to cancel: ").strip()
        except (EOFError, KeyboardInterrupt) as exc:
            raise BackupError("Backup selection was cancelled; no restore was started.") from exc
        if choice.casefold() in ("q", "quit", "cancel"):
            raise BackupError("Backup selection was cancelled; no restore was started.")
        if not choice.isdigit() or not (1 <= int(choice) <= len(candidates)):
            say(f"Enter a number from 1 to {len(candidates)}, or q to cancel.")
            continue
        selected = candidates[int(choice) - 1]
        if not _snapshot_has_checksum(selected):
            say("That backup has no checksum file and cannot be restored. Choose another entry.")
            continue
        say("Selected local snapshot: " + selected.name)
        return selected


def allowed_local_snapshot(value: str | None, interactive: bool = False) -> Path:
    shared = shared_storage_root()
    if not value:
        requested = backup_root()
    else:
        requested = Path(value).expanduser()
        if not requested.is_absolute():
            requested = shared / requested

    try:
        resolved = requested.resolve(strict=True)
    except OSError as exc:
        raise BackupError("The selected local snapshot or folder does not exist or cannot be accessed.") from exc

    allowed = [shared, (HOME / "storage" / "downloads").resolve()]
    if not any(resolved.is_relative_to(root) for root in allowed):
        raise BackupError(
            "For safety, local restore accepts snapshots only from Android shared storage "
            "or Downloads. Termux private app storage is not supported."
        )

    if resolved.is_dir():
        return _choose_local_snapshot(resolved, interactive=interactive)
    if not resolved.is_file() or not resolved.name.endswith(ARCHIVE_SUFFIX):
        raise BackupError("Select a DevConsole encrypted .tar.gz.gpg snapshot or a folder containing backups.")
    return resolved


def github_release_tag(repo: str, requested_tag: str | None) -> str:
    if requested_tag:
        if not TAG_RE.fullmatch(requested_tag):
            raise BackupError("The GitHub release tag contains unsupported characters.")
        return requested_tag
    result = capture([
        "gh", "release", "list", "--repo", repo, "--limit", "100",
        "--json", "tagName,isDraft,isPrerelease,createdAt",
    ], timeout=60)
    if result.returncode != 0:
        raise BackupError("Could not list GitHub backup releases. " + result.stderr.strip()[-700:])
    try:
        releases = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise BackupError("GitHub returned an invalid release list.") from exc
    available = [
        item for item in releases
        if isinstance(item, dict) and not item.get("isDraft") and not item.get("isPrerelease")
        and isinstance(item.get("tagName"), str)
    ]
    available.sort(key=lambda item: str(item.get("createdAt", "")), reverse=True)
    if not available:
        raise BackupError(f"No published backup releases were found in {repo}.")
    return available[0]["tagName"]


def download_github_snapshot(repo_value: str | None, requested_tag: str | None,
                             directory: Path) -> tuple[Path, Path, str]:
    repo = validate_repository(repo_value)
    ensure_private_repository(repo)
    tag = github_release_tag(repo, requested_tag)
    emit_progress(1, "Downloading the encrypted backup from the private GitHub repository")
    say(f"Downloading encrypted backup {repo} · {tag}…")
    result = capture([
        "gh", "release", "download", tag, "--repo", repo, "--dir", str(directory),
        "--pattern", "*" + ARCHIVE_SUFFIX, "--pattern", "*.sha256",
    ], timeout=1800)
    if result.returncode != 0:
        raise BackupError("Could not download the selected encrypted release. " + result.stderr.strip()[-700:])
    archives = list(directory.glob("*" + ARCHIVE_SUFFIX))
    checksums = list(directory.glob("*.sha256"))
    if len(archives) != 1 or len(checksums) != 1:
        raise BackupError("The GitHub release must contain exactly one encrypted snapshot and one checksum.")
    return archives[0], checksums[0], repo


def decrypt_archive(encrypted: Path, plain: Path, password: str) -> None:
    require_tools("gpg")
    emit_progress(8, "Decrypting and authenticating the encrypted snapshot")
    command = [
        "gpg", "--batch", "--yes", "--no-tty", "--pinentry-mode", "loopback",
        "--passphrase-fd", "0", "--decrypt", "--output", str(plain), str(encrypted),
    ]
    expected = encrypted.stat().st_size if encrypted.exists() else 0
    rc, detail = _run_gpg_with_progress(
        command, password, plain, expected, 8, 13, "Decrypting the backup snapshot"
    )
    if rc != 0:
        plain.unlink(missing_ok=True)
        if "libgcrypt is too old" in detail.lower():
            raise BackupError(
                "GnuPG cannot decrypt because the installed libgcrypt library is older than the "
                "version required by GnuPG. The SHA-256 check has already passed; this is a Termux "
                "package-version mismatch, not a passphrase problem. In Termux run "
                "`pkg update && pkg upgrade -y`, then retry the restore. If no libgcrypt update "
                "is offered, run `termux-change-repo`, select a current official main mirror, "
                "and repeat the update. GPG detail: " + detail[-500:]
            )
        raise BackupError(
            "GPG could not decrypt this snapshot. Check the passphrase and confirm that the archive "
            "is the matching DevConsole backup. " + detail[-500:]
        )
    emit_progress(13, "Encrypted snapshot decrypted successfully")


def safe_member_path(name: str) -> PurePosixPath:
    if not name or "\x00" in name or "\\" in name:
        raise BackupError("The snapshot contains an invalid archive path.")
    if len(name.encode("utf-8", errors="surrogatepass")) > MAX_RESTORE_PATH_BYTES:
        raise BackupError("The snapshot contains an archive path above the configured length limit.")
    # tarfile writes directory names with one trailing slash. Normalize only
    # that canonical directory form; internal or repeated empty segments remain invalid.
    if name.endswith("/"):
        name = name[:-1]
        if not name or name.endswith("/"):
            raise BackupError("The snapshot contains a path that could escape its restore directory.")
    raw_parts = name.split("/")
    if len(raw_parts) > MAX_RESTORE_PATH_DEPTH:
        raise BackupError("The snapshot contains an archive path above the configured depth limit.")
    if any(part in ("", ".", "..") for part in raw_parts):
        raise BackupError("The snapshot contains a path that could escape its restore directory.")
    path = PurePosixPath(name)
    if path.is_absolute() or any(part in ("", ".", "..") for part in path.parts):
        raise BackupError("The snapshot contains a path that could escape its restore directory.")
    if not path.parts or path.parts[0] not in ("home", "prefix-etc", "prefix-opt", "metadata"):
        raise BackupError("The snapshot contains an unexpected top-level archive path.")
    return path


def _inspect_snapshot_archive(
    archive_path: Path, verify_payload: bool = False,
) -> tuple[dict, list[tuple[tarfile.TarInfo, PurePosixPath]]]:
    """Validate archive shape, paths, member counts and declared/actual payload bounds."""
    try:
        if archive_path.is_symlink() or not archive_path.is_file():
            raise BackupError("The restore snapshot must be a regular, non-symlink archive file.")
        compressed_size = archive_path.stat().st_size
        if compressed_size <= 0 or compressed_size > MAX_RESTORE_ARCHIVE_BYTES:
            raise BackupError(
                f"Compressed snapshot size {compressed_size} is outside the allowed 1..{MAX_RESTORE_ARCHIVE_BYTES} byte range."
            )
        with tarfile.open(archive_path, "r:gz") as tar:
            members = tar.getmembers()
            if len(members) > MAX_RESTORE_MEMBERS:
                raise BackupError(f"Snapshot has too many archive entries ({len(members)}; limit {MAX_RESTORE_MEMBERS}).")
            validated: list[tuple[tarfile.TarInfo, PurePosixPath]] = []
            seen: set[PurePosixPath] = set()
            symlink_names: set[PurePosixPath] = set()
            non_directory_paths: set[PurePosixPath] = set()
            total_declared = 0
            regular_files = 0
            metadata_names: set[str] = set()
            for member in members:
                path = safe_member_path(member.name)
                if member.name.endswith("/") and not member.isdir():
                    raise BackupError("Only directory entries may have a trailing slash.")
                if path in seen:
                    raise BackupError("The snapshot contains duplicate archive paths; restore was stopped.")
                seen.add(path)
                if member.size < 0:
                    raise BackupError("The snapshot contains a negative file size.")
                if member.size > MAX_RESTORE_MEMBER_BYTES:
                    raise BackupError("The snapshot contains a file above the per-file restore quota.")
                if path.parts[0] == "metadata":
                    if member.size > MAX_RESTORE_METADATA_BYTES:
                        raise BackupError("Snapshot metadata exceeds the 8 MiB safety limit.")
                    if member.name in ("metadata/manifest.json", "metadata/packages-manual.txt"):
                        metadata_names.add(member.name)
                    if member.issym() or member.islnk() or not (member.isdir() or member.isfile()):
                        raise BackupError("Snapshot metadata contains an unsupported file type.")
                if not member.isdir():
                    non_directory_paths.add(path)
                if member.issym():
                    symlink_names.add(path)
                    if path.parts[0] == "metadata" or not safe_relative_symlink(
                        tuple(path.parts), member.linkname, archive_path=True
                    ):
                        raise BackupError("The snapshot contains an absolute or escaping symbolic link.")
                elif member.islnk():
                    raise BackupError("Hard links are not supported in a restore snapshot.")
                elif not (member.isdir() or member.isfile()):
                    raise BackupError("The snapshot contains a special file type that cannot be restored.")
                if member.isfile():
                    regular_files += 1
                    total_declared += member.size
                    if total_declared > MAX_RESTORE_TOTAL_BYTES:
                        raise BackupError("Snapshot uncompressed data exceeds the 16 GiB restore quota.")
                validated.append((member, path))

            if not {"metadata/manifest.json", "metadata/packages-manual.txt"}.issubset(metadata_names):
                raise BackupError("The snapshot is missing required manifest or package inventory metadata.")
            if total_declared and total_declared / max(1, compressed_size) > MAX_RESTORE_COMPRESSION_RATIO:
                raise BackupError(
                    "Snapshot compression ratio exceeds the configured safety threshold; possible decompression bomb."
                )

            for _member, path in validated:
                for depth in range(1, len(path.parts)):
                    ancestor = path.parts[:depth]
                    if ancestor in symlink_names:
                        raise BackupError("The snapshot contains files nested beneath a symbolic link; restore was stopped.")
                    if ancestor in non_directory_paths:
                        raise BackupError("The snapshot contains a file or link used as a parent directory; restore was stopped.")

            actual_total = 0
            if verify_payload:
                for member, _path in validated:
                    if not member.isfile():
                        continue
                    stream = tar.extractfile(member)
                    if stream is None:
                        raise BackupError("The snapshot contains an unreadable file entry.")
                    actual_size = 0
                    while True:
                        chunk = stream.read(1024 * 1024)
                        if not chunk:
                            break
                        actual_size += len(chunk)
                        actual_total += len(chunk)
                        if actual_size > member.size or actual_total > MAX_RESTORE_TOTAL_BYTES:
                            raise BackupError("Snapshot payload exceeded its declared size or restore quota.")
                    if actual_size != member.size:
                        raise BackupError("A snapshot file is shorter than its declared archive size.")
            return {
                "member_count": len(members),
                "regular_file_count": regular_files,
                "declared_uncompressed_bytes": total_declared,
                "verified_uncompressed_bytes": actual_total if verify_payload else None,
            }, validated
    except BackupError:
        raise


def read_archive_metadata(archive_path: Path) -> tuple[dict, list[str]]:
    """Read and validate the manifest and package inventory without extracting files."""
    try:
        if archive_path.is_symlink() or not archive_path.is_file():
            raise BackupError("The restore snapshot must be a regular, non-symlink archive file.")
        compressed_size = archive_path.stat().st_size
        if compressed_size <= 0 or compressed_size > MAX_RESTORE_ARCHIVE_BYTES:
            raise BackupError("The compressed snapshot size is outside the configured restore limit.")

        required = {"metadata/manifest.json", "metadata/packages-manual.txt"}
        found: dict[str, tarfile.TarInfo] = {}
        with tarfile.open(archive_path, "r:gz") as tar:
            members = tar.getmembers()
            if len(members) > MAX_RESTORE_MEMBERS:
                raise BackupError(
                    f"Snapshot has too many archive entries ({len(members)}; limit {MAX_RESTORE_MEMBERS})."
                )
            for member in members:
                if member.name not in required:
                    continue
                if member.name in found:
                    raise BackupError("The snapshot contains duplicate manifest or package inventory metadata.")
                if not member.isfile():
                    raise BackupError("Snapshot manifest and package inventory must be regular files.")
                if member.size < 0 or member.size > MAX_RESTORE_METADATA_BYTES:
                    raise BackupError("Snapshot metadata exceeds the 8 MiB safety limit.")
                found[member.name] = member

            if set(found) != required:
                raise BackupError("The snapshot is missing required manifest or package inventory metadata.")

            payloads: dict[str, bytes] = {}
            for name, member in found.items():
                stream = tar.extractfile(member)
                if stream is None:
                    raise BackupError("The snapshot contains unreadable manifest or package metadata.")
                with stream:
                    payload = stream.read(MAX_RESTORE_METADATA_BYTES + 1)
                if len(payload) != member.size or len(payload) > MAX_RESTORE_METADATA_BYTES:
                    raise BackupError("Snapshot metadata is truncated or exceeds the 8 MiB safety limit.")
                payloads[name] = payload

        try:
            manifest_text = payloads["metadata/manifest.json"].decode("utf-8")
            manifest = json.loads(manifest_text)
            packages_text = payloads["metadata/packages-manual.txt"].decode("utf-8")
        except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
            raise BackupError("The snapshot manifest or package inventory is not valid UTF-8 metadata.") from exc

        if not isinstance(manifest, dict):
            raise BackupError("The snapshot manifest is not a valid DevConsole backup manifest.")
        if manifest.get("format") != "android-termux-devconsole-backup":
            raise BackupError("The snapshot is not a DevConsole Termux backup.")
        version = manifest.get("format_version")
        if type(version) is not int or version not in SUPPORTED_FORMAT_VERSIONS:
            raise BackupError("The snapshot uses an unsupported DevConsole backup format version.")
        if "manual_packages" in manifest and not isinstance(manifest["manual_packages"], list):
            raise BackupError("The snapshot manifest contains an invalid manual package inventory.")

        packages = sorted({
            name
            for line in packages_text.splitlines()
            if (name := line.strip()) and PACKAGE_RE.fullmatch(name)
        })
        return manifest, packages
    except BackupError:
        raise
    except (OSError, tarfile.TarError, EOFError, ValueError) as exc:
        raise BackupError("Could not read the DevConsole snapshot manifest and package inventory.") from exc


def _restore_roots(root_overrides: dict[str, Path] | None = None) -> dict[str, Path]:
    roots = {"home": HOME, "prefix-etc": PREFIX / "etc", "prefix-opt": PREFIX / "opt"}
    roots.update(root_overrides or {})
    return roots


def _restore_transaction_root() -> Path:
    current = HOME
    for part in (".local", "state", "android-devconsole", "restore-transactions"):
        current = current / part
        if current.is_symlink():
            raise BackupError("Refusing to use a symlinked restore transaction directory.")
        current.mkdir(exist_ok=True)
        if not current.is_dir():
            raise BackupError("Restore transaction path is not a directory.")
        os.chmod(current, 0o700)
    return current


def _write_restore_journal(transaction: Path, journal: dict) -> None:
    temporary = transaction / "journal.json.tmp"
    target = transaction / "journal.json"
    temporary.write_text(json.dumps(journal, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    os.chmod(temporary, 0o600)
    os.replace(temporary, target)
    os.chmod(target, 0o600)


def _safe_restore_destination(roots: dict[str, Path], root_name: str, relative: str) -> Path:
    if root_name not in roots or not relative:
        raise BackupError("Restore journal contains an invalid target path.")
    safe = safe_member_path(root_name + "/" + relative)
    if safe.parts[0] != root_name or len(safe.parts) < 2:
        raise BackupError("Restore journal contains an invalid target path.")
    root = roots[root_name]
    current = root
    for part in safe.parts[1:-1]:
        current = current / part
        if current.is_symlink():
            raise BackupError("Restore rollback stopped at a symlinked parent directory.")
        if current.exists() and not current.is_dir():
            raise BackupError("Restore rollback found a non-directory parent path.")
    return root.joinpath(*safe.parts[1:])


def _restore_remove_target(target: Path) -> None:
    if target.is_symlink() or target.is_file():
        target.unlink()
    elif target.is_dir():
        target.rmdir()
    elif target.exists():
        raise BackupError("Restore rollback encountered an unsupported file type.")


def _rollback_restore_transaction(transaction: Path, roots: dict[str, Path]) -> None:
    journal_path = transaction / "journal.json"
    if not journal_path.is_file() or journal_path.is_symlink():
        shutil.rmtree(transaction, ignore_errors=True)
        return
    try:
        journal = json.loads(journal_path.read_text(encoding="utf-8"))
        if not isinstance(journal, dict) or journal.get("format") != "devconsole-restore-transaction-v1":
            raise BackupError("Restore recovery journal is not recognized.")
        saved_roots = journal.get("roots", {})
        for name, root in roots.items():
            if name in saved_roots and saved_roots[name] != str(root):
                raise BackupError("Restore recovery journal belongs to a different Termux path layout.")
        entries = journal.get("entries", [])
        created_dirs = journal.get("created_dirs", [])
        if not isinstance(entries, list) or not isinstance(created_dirs, list):
            raise BackupError("Restore recovery journal is malformed.")
        journal["status"] = "rolling_back"
        _write_restore_journal(transaction, journal)

        # Remove new content deepest-first before restoring originals. This makes
        # recovery repeatable after a second interruption during rollback.
        for entry in sorted(entries, key=lambda item: len(str(item.get("relative", "")).split("/")), reverse=True):
            root_name = entry.get("root")
            relative = entry.get("relative")
            if not isinstance(root_name, str) or not isinstance(relative, str):
                raise BackupError("Restore recovery journal contains an invalid entry.")
            target = _safe_restore_destination(roots, root_name, relative)
            old_kind = entry.get("old_kind")
            if old_kind != "directory" and (target.exists() or target.is_symlink()):
                _restore_remove_target(target)

        # Recreate files and links only after all new children have been removed.
        for entry in entries:
            root_name = entry["root"]
            relative = entry["relative"]
            target = _safe_restore_destination(roots, root_name, relative)
            old_kind = entry.get("old_kind")
            target.parent.mkdir(parents=True, exist_ok=True)
            if old_kind == "file":
                backup_name = entry.get("backup")
                if not isinstance(backup_name, str) or not re.fullmatch(r"file-[0-9]{1,8}", backup_name):
                    raise BackupError("Restore recovery journal has an invalid file backup reference.")
                source = transaction / "backups" / backup_name
                if not source.is_file() or source.is_symlink():
                    raise BackupError("A required pre-restore file backup is missing.")
                shutil.copy2(source, target)
            elif old_kind == "symlink":
                link_target = entry.get("link_target")
                if not isinstance(link_target, str) or not link_target or "\x00" in link_target or len(link_target) > 4096:
                    raise BackupError("Restore recovery journal contains an invalid original symbolic link.")
                os.symlink(link_target, target)
            elif old_kind == "directory":
                target.mkdir(parents=True, exist_ok=True)
                os.chmod(target, int(entry.get("mode", 0o700)) & 0o777)
                atime_ns = int(entry.get("atime_ns", 0))
                mtime_ns = int(entry.get("mtime_ns", 0))
                if atime_ns > 0 and mtime_ns > 0:
                    os.utime(target, ns=(atime_ns, mtime_ns), follow_symlinks=False)
            elif old_kind == "missing":
                pass
            else:
                raise BackupError("Restore recovery journal contains an unknown original file type.")

        for item in sorted(created_dirs, key=lambda value: len(value.get("relative", "").split("/")), reverse=True):
            root_name = item.get("root")
            relative = item.get("relative", "")
            if root_name not in roots or not isinstance(relative, str):
                raise BackupError("Restore recovery journal contains an invalid directory record.")
            target = roots[root_name] if not relative else _safe_restore_destination(roots, root_name, relative)
            try:
                if target.is_dir() and not target.is_symlink():
                    target.rmdir()
            except OSError:
                # A directory with content not owned by this transaction is retained.
                pass
        shutil.rmtree(transaction)
    except Exception as exc:
        try:
            journal = json.loads(journal_path.read_text(encoding="utf-8"))
            journal["status"] = "rollback_failed"
            journal["rollback_error"] = str(exc)[:500]
            _write_restore_journal(transaction, journal)
        except Exception:
            pass
        if isinstance(exc, BackupError):
            raise
        raise BackupError("Restore rollback is incomplete; recovery journal retained at " + str(transaction)) from exc


def recover_incomplete_restore_transactions(root_overrides: dict[str, Path] | None = None) -> None:
    """Rollback a previously interrupted live-tree apply before starting another restore."""
    transaction_root = _restore_transaction_root()
    roots = _restore_roots(root_overrides)
    for transaction in sorted(transaction_root.glob("restore-*")):
        if transaction.is_symlink() or not transaction.is_dir():
            continue
        journal_path = transaction / "journal.json"
        if not journal_path.is_file() or journal_path.is_symlink():
            shutil.rmtree(transaction, ignore_errors=True)
            continue
        try:
            journal = json.loads(journal_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise BackupError("An incomplete restore journal is unreadable; inspect " + str(transaction)) from exc
        status = journal.get("status") if isinstance(journal, dict) else None
        if status in ("applying", "rolling_back", "rollback_failed"):
            say("Recovering an interrupted restore transaction before continuing…")
            _rollback_restore_transaction(transaction, roots)
        else:
            shutil.rmtree(transaction, ignore_errors=True)


def _restore_parent_plan(root: Path, relative_parts: tuple[str, ...]) -> list[tuple[str, ...]]:
    if root.is_symlink():
        raise BackupError("Refusing to restore through a symlinked root directory.")
    if root.exists() and not root.is_dir():
        raise BackupError("Restore root is occupied by a non-directory.")
    missing: list[tuple[str, ...]] = []
    current = root
    if not root.exists():
        missing.append(())
    for index, part in enumerate(relative_parts):
        current = current / part
        prefix = relative_parts[:index + 1]
        if current.is_symlink():
            raise BackupError("Refusing to restore through an existing symlink.")
        if current.exists() and not current.is_dir():
            raise BackupError("Restore path is occupied by a non-directory.")
        if not current.exists():
            missing.append(prefix)
    return missing


def extract_snapshot(
    archive_path: Path,
    roots_to_restore: set[str] | None = None,
    root_overrides: dict[str, Path] | None = None,
    sdk_manifest: dict | None = None,
    post_apply=None,
    rollback_paths: dict[str, list[str]] | None = None,
    progress_callback=None,
) -> tuple[int, int]:
    """Preflight, stage and transactionally apply selected archive trees.

    A private write-ahead journal and per-path pre-restore copies permit rollback
    after an ordinary error or recovery on the next restore after process death.
    """
    roots_to_restore = roots_to_restore if roots_to_restore is not None else {"home", "prefix-etc"}
    roots = _restore_roots(root_overrides)
    if not roots_to_restore.issubset(roots):
        raise BackupError("The requested restore contains an unsupported top-level directory.")
    recover_incomplete_restore_transactions(root_overrides)

    report = progress_callback or emit_progress
    report(19, "Checking archive paths, contents and integrity")
    summary, validated = _inspect_snapshot_archive(archive_path, verify_payload=True)
    report(21, "Archive preflight passed; preparing a safe restore")
    selected = [
        (member, path) for member, path in validated
        if path.parts[0] in roots_to_restore and path.parts[0] != "metadata" and len(path.parts) > 1
    ]
    transaction_root = _restore_transaction_root()
    transaction_device = transaction_root.stat().st_dev
    for root_name in roots_to_restore:
        root = roots[root_name]
        probe = root if root.exists() else root.parent
        if probe.stat().st_dev != transaction_device:
            raise BackupError("HOME and PREFIX are on different filesystems; whole-tree rollback cannot be guaranteed.")

    transaction = transaction_root / ("restore-" + str(time.time_ns()))
    transaction.mkdir(mode=0o700)
    os.chmod(transaction, 0o700)
    stage_root = transaction / "stage"
    backup_root = transaction / "backups"
    stage_root.mkdir(mode=0o700)
    backup_root.mkdir(mode=0o700)
    journal = {
        "format": "devconsole-restore-transaction-v1",
        "status": "staging",
        "roots": {name: str(root) for name, root in roots.items()},
        "entries": [],
        "created_dirs": [],
    }
    _write_restore_journal(transaction, journal)

    try:
        # Plan all mutations and estimate rollback storage before extracting anything.
        plan = []
        created_dirs: set[tuple[str, tuple[str, ...]]] = set()
        backup_bytes = 0
        backup_index = 0
        for member, path in selected:
            root_name = path.parts[0]
            relative_parts = tuple(path.parts[1:])
            root = roots[root_name]
            missing = _restore_parent_plan(root, relative_parts[:-1])
            for missing_path in missing:
                created_dirs.add((root_name, missing_path))
            target = root.joinpath(*relative_parts)
            if target.is_symlink():
                old_kind = "symlink"
                link_target = os.readlink(target)
                mode = atime_ns = mtime_ns = 0
                backup_name = ""
            elif target.exists() and target.is_dir():
                if not member.isdir():
                    raise BackupError("Snapshot would replace an existing directory with a file or symbolic link; refusing destructive replacement.")
                old_kind = "directory"
                stat = target.stat()
                mode, atime_ns, mtime_ns = stat.st_mode & 0o777, stat.st_atime_ns, stat.st_mtime_ns
                link_target = ""
                backup_name = ""
            elif target.exists():
                if not target.is_file():
                    raise BackupError("Snapshot would replace an unsupported special file; restore was stopped.")
                old_kind = "file"
                stat = target.stat()
                mode, atime_ns, mtime_ns = stat.st_mode & 0o777, stat.st_atime_ns, stat.st_mtime_ns
                link_target = ""
                backup_name = "file-" + str(backup_index)
                backup_index += 1
                backup_bytes += stat.st_size
            else:
                old_kind = "missing"
                mode = atime_ns = mtime_ns = 0
                link_target = ""
                backup_name = ""
            if member.isdir() and old_kind in ("file", "symlink", "missing"):
                created_dirs.add((root_name, relative_parts))
            entry = {
                "root": root_name,
                "relative": "/".join(relative_parts),
                "member_type": "directory" if member.isdir() else "symlink" if member.issym() else "file",
                "old_kind": old_kind,
                "mode": mode,
                "atime_ns": atime_ns,
                "mtime_ns": mtime_ns,
                "link_target": link_target,
                "backup": backup_name,
            }
            plan.append((member, path, entry))

        # Snapshot configuration files generated after extraction in the same
        # journal. A late callback failure can therefore restore or remove them.
        rollback_entries = []
        planned_targets = {(entry["root"], entry["relative"]) for _member, _path, entry in plan}
        for root_name, relative_names in (rollback_paths or {}).items():
            if root_name not in roots or not isinstance(relative_names, list):
                raise BackupError("Restore rollback-path configuration is invalid.")
            root = roots[root_name]
            for relative_name in relative_names:
                if not isinstance(relative_name, str) or not relative_name:
                    raise BackupError("A guarded restore configuration path is invalid.")
                guarded_path = safe_member_path(root_name + "/" + relative_name)
                relative_parts = tuple(guarded_path.parts[1:])
                relative_value = "/".join(relative_parts)
                if (root_name, relative_value) in planned_targets:
                    continue
                missing = _restore_parent_plan(root, relative_parts[:-1])
                for missing_path in missing:
                    created_dirs.add((root_name, missing_path))
                target = root.joinpath(*relative_parts)
                if target.is_symlink():
                    old_kind = "symlink"
                    link_target = os.readlink(target)
                    mode = atime_ns = mtime_ns = 0
                    backup_name = ""
                elif target.exists() and target.is_dir():
                    raise BackupError("A guarded restore configuration file is unexpectedly a directory.")
                elif target.exists():
                    if not target.is_file():
                        raise BackupError("A guarded restore configuration path is an unsupported special file.")
                    old_kind = "file"
                    stat = target.stat()
                    mode, atime_ns, mtime_ns = stat.st_mode & 0o777, stat.st_atime_ns, stat.st_mtime_ns
                    link_target = ""
                    backup_name = "file-" + str(backup_index)
                    backup_index += 1
                    backup_bytes += stat.st_size
                else:
                    old_kind = "missing"
                    mode = atime_ns = mtime_ns = 0
                    link_target = ""
                    backup_name = ""
                rollback_entries.append({
                    "root": root_name,
                    "relative": relative_value,
                    "member_type": "guarded-file",
                    "old_kind": old_kind,
                    "mode": mode,
                    "atime_ns": atime_ns,
                    "mtime_ns": mtime_ns,
                    "link_target": link_target,
                    "backup": backup_name,
                })
                planned_targets.add((root_name, relative_value))

        required_space = int(summary["declared_uncompressed_bytes"]) + backup_bytes + RESTORE_SPACE_RESERVE_BYTES
        free_space = shutil.disk_usage(transaction_root).free
        if free_space < required_space:
            raise BackupError(
                f"Insufficient free space for safe restore staging and rollback: need about "
                f"{required_space // (1024 * 1024)} MiB, have {free_space // (1024 * 1024)} MiB."
            )

        # Stage regular files and directory metadata without touching live paths.
        staged_directory_modes: list[tuple[Path, int, float]] = []
        actual_staged_bytes = 0
        stage_total_bytes = sum(member.size for member, _path in selected if member.isfile())
        stage_progress = ProgressReporter(
            22, 62, stage_total_bytes, "Staging and validating restored files", report
        )
        with tarfile.open(archive_path, "r:gz") as tar:
            for member, path in selected:
                if member.issym():
                    continue
                root_name = path.parts[0]
                relative_parts = tuple(path.parts[1:])
                destination = stage_root / root_name
                for part in relative_parts:
                    destination = destination / part
                parent = destination.parent
                parent.mkdir(parents=True, exist_ok=True)
                if member.isdir():
                    destination.mkdir(exist_ok=True)
                    staged_directory_modes.append((destination, member.mode & 0o777, member.mtime))
                    continue
                stream = tar.extractfile(member)
                if stream is None:
                    raise BackupError("A snapshot file could not be read during staging.")
                with destination.open("xb") as output:
                    actual_size = 0
                    while True:
                        chunk = stream.read(1024 * 1024)
                        if not chunk:
                            break
                        actual_size += len(chunk)
                        actual_staged_bytes += len(chunk)
                        stage_progress.advance(len(chunk))
                        if actual_size > member.size or actual_staged_bytes > MAX_RESTORE_TOTAL_BYTES:
                            raise BackupError("Staged restore data exceeded the declared size or restore quota.")
                        output.write(chunk)
                if actual_size != member.size:
                    raise BackupError("A staged snapshot file is shorter than its declared archive size.")
                os.chmod(destination, member.mode & 0o777)
                os.utime(destination, (member.mtime, member.mtime), follow_symlinks=False)
        stage_progress.finish()
        for directory, mode, mtime in reversed(staged_directory_modes):
            os.chmod(directory, mode | 0o700)
            os.utime(directory, (mtime, mtime), follow_symlinks=False)

        if isinstance(sdk_manifest, dict) and sdk_manifest.get("present"):
            staged_sdk = stage_root / "prefix-opt" / "android-sdk"
            if not staged_sdk.is_dir() or staged_sdk.is_symlink():
                raise BackupError("The manifest declares an Android SDK, but the staged SDK directory is missing.")
            problems = verify_sdk_tree(staged_sdk, sdk_manifest)
            if problems:
                raise BackupError("The staged Android SDK failed validation; no live files were changed: " + "; ".join(problems[:8]))

        # Copy every pre-existing file that may be changed by archive extraction
        # or the post-apply configuration callback before any live write occurs.
        journal_entries = [entry for _member, _path, entry in plan] + rollback_entries
        backup_progress = ProgressReporter(
            64, 81, backup_bytes, "Saving rollback copies of existing files", report
        )
        for entry in journal_entries:
            if entry["old_kind"] == "file":
                source = roots[entry["root"]] / Path(entry["relative"])
                if source.is_symlink() or not source.is_file():
                    raise BackupError("A pre-restore file changed type while its rollback copy was being made.")
                destination = backup_root / entry["backup"]
                with source.open("rb") as input_stream, destination.open("xb") as output_stream:
                    while True:
                        chunk = input_stream.read(1024 * 1024)
                        if not chunk:
                            break
                        output_stream.write(chunk)
                        backup_progress.advance(len(chunk))
                shutil.copystat(source, destination, follow_symlinks=False)
                os.chmod(destination, 0o600)
        backup_progress.finish()
        journal["entries"] = journal_entries
        journal["created_dirs"] = [
            {"root": name, "relative": "/".join(parts)}
            for name, parts in sorted(created_dirs, key=lambda item: (item[0], len(item[1])))
        ]
        journal["status"] = "applying"
        _write_restore_journal(transaction, journal)

        extracted_files = 0
        skipped_files = 0
        directory_modes: list[tuple[Path, int, float]] = []
        apply_progress = ProgressReporter(
            82, 94, len(plan), "Applying verified files to Termux", report
        )
        for member, path, _entry in plan:
            root_name = path.parts[0]
            relative_parts = tuple(path.parts[1:])
            root = roots[root_name]
            if not root.exists():
                root.mkdir(parents=True)
            parent = ensure_parent_inside(root, relative_parts[:-1])
            destination = parent / relative_parts[-1]
            if member.isdir():
                if destination.is_symlink() or (destination.exists() and not destination.is_dir()):
                    destination.unlink()
                destination.mkdir(exist_ok=True)
                directory_modes.append((destination, member.mode & 0o777, member.mtime))
                apply_progress.advance(1)
                continue
            if member.issym():
                if destination.exists() or destination.is_symlink():
                    if destination.is_dir() and not destination.is_symlink():
                        raise BackupError("Refusing to replace a directory with a symbolic link.")
                    destination.unlink()
                os.symlink(member.linkname, destination)
                apply_progress.advance(1)
                continue
            staged_file = stage_root / root_name
            for part in relative_parts:
                staged_file = staged_file / part
            if destination.exists() or destination.is_symlink():
                if destination.is_dir() and not destination.is_symlink():
                    raise BackupError("Refusing to replace a directory during staged file restore.")
                destination.unlink()
            os.replace(staged_file, destination)
            os.chmod(destination, member.mode & 0o777)
            os.utime(destination, (member.mtime, member.mtime), follow_symlinks=False)
            extracted_files += 1
            apply_progress.advance(1)

        apply_progress.finish()
        for directory, mode, mtime in reversed(directory_modes):
            if directory.exists() and not directory.is_symlink():
                os.chmod(directory, mode)
                os.utime(directory, (mtime, mtime), follow_symlinks=False)

        # Keep generated settings inside the file transaction. If this callback
        # fails, the same journal rolls back the restored files and guarded paths.
        if post_apply is not None:
            post_apply()

        journal["status"] = "committed"
        _write_restore_journal(transaction, journal)
        shutil.rmtree(transaction)
        report(95, "Restore file transaction committed")
        return extracted_files, skipped_files
    except BaseException as exc:
        try:
            journal_path = transaction / "journal.json"
            current = json.loads(journal_path.read_text(encoding="utf-8")) if journal_path.is_file() else journal
            if current.get("status") == "applying":
                _rollback_restore_transaction(transaction, roots)
            else:
                shutil.rmtree(transaction, ignore_errors=True)
        except Exception as rollback_error:
            raise BackupError(
                "Restore failed and automatic rollback did not finish. Recovery journal retained at "
                + str(transaction) + ": " + str(rollback_error)
            ) from exc
        if isinstance(exc, (BackupError, KeyboardInterrupt)):
            raise
        if isinstance(exc, Exception):
            raise BackupError("Restore failed; all file changes were rolled back: " + str(exc)) from exc
        raise
def install_saved_packages(
    packages: list[str],
    package_versions: list[dict[str, str]] | None = None,
) -> list[str]:
    skipped: list[str] = []
    if not packages:
        say("The snapshot contains no manual package inventory.")
        return skipped
    if shutil.which("pkg") is None:
        say("Termux pkg command is unavailable; package installation was skipped.")
        return packages

    repository_packages = [name for name in packages if name.endswith("-repo")]
    remaining = [name for name in packages if name not in repository_packages]
    if repository_packages:
        say("Restoring third-party repository packages first…")
        for package in repository_packages:
            if run_live(["pkg", "install", "-y", package], timeout=900) != 0:
                skipped.append(package)

    say("Refreshing Termux package indexes…")
    update_status = run_live(["pkg", "update", "-y"], timeout=900)
    if update_status != 0:
        say("Package index refresh failed; attempting installation with the current index.")

    version_map = {
        record.get("name"): record.get("version")
        for record in (package_versions or [])
        if isinstance(record, dict)
        and isinstance(record.get("name"), str)
        and isinstance(record.get("version"), str)
        and PACKAGE_RE.fullmatch(record["name"])
        and len(record["version"]) <= 160
    }
    jdk_packages = [name for name in remaining if name.startswith("openjdk-") and version_map.get(name)]
    for package in jdk_packages:
        version = version_map[package]
        say("Attempting saved JDK package version: " + package + " " + version)
        if run_live(["pkg", "install", "-y", package + "=" + version], timeout=900) != 0:
            say("Saved JDK package version is unavailable; trying the current repository version for " + package + ".")
            if run_live(["pkg", "install", "-y", package], timeout=900) != 0:
                skipped.append(package)
    remaining = [name for name in remaining if name not in jdk_packages]

    for offset in range(0, len(remaining), 20):
        batch = remaining[offset:offset + 20]
        status = run_live(["pkg", "install", "-y", *batch], timeout=1800)
        if status != 0:
            for package in batch:
                if run_live(["pkg", "install", "-y", package], timeout=600) != 0:
                    skipped.append(package)
    return sorted(set(skipped))


def ensure_parent_inside(root: Path, relative_parts: tuple[str, ...]) -> Path:
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    current = root
    for part in relative_parts:
        current = current / part
        if current.is_symlink():
            raise BackupError(f"Refusing to write through an existing symlink: {current}")
        if current.exists() and not current.is_dir():
            raise BackupError(f"Restore path is occupied by a non-directory: {current}")
        current.mkdir(exist_ok=True)
        if not current.resolve().is_relative_to(root):
            raise BackupError("A restore path resolves outside its intended Termux directory.")
    return current



def verify_sdk_tree(sdk_root: Path, sdk_manifest: dict) -> list[str]:
    """Validate a staged SDK tree before replacing a working installation."""
    problems: list[str] = []
    for relative in sdk_manifest.get("required_paths", []):
        if not isinstance(relative, str):
            problems.append("Invalid required SDK path in manifest")
            continue
        try:
            safe = safe_member_path("prefix-opt/android-sdk/" + relative)
            candidate = sdk_root.joinpath(*safe.parts[2:])
            if not candidate.is_file():
                problems.append("Missing SDK component: " + relative)
        except BackupError:
            problems.append("Unsafe SDK path in manifest")
    for record in sdk_manifest.get("checksums", []):
        if not isinstance(record, dict) or not isinstance(record.get("path"), str):
            problems.append("Invalid SDK checksum record")
            continue
        relative = PurePosixPath(record["path"])
        if relative.is_absolute() or any(part in ("", ".", "..") for part in relative.parts):
            problems.append("Unsafe SDK checksum path")
            continue
        candidate = sdk_root.joinpath(*relative.parts)
        if not candidate.is_file():
            problems.append("Missing native SDK tool: " + record["path"])
            continue
        if sha256_file(candidate) != record.get("sha256"):
            problems.append("SDK tool checksum mismatch: " + record["path"])
    return problems


def restore_android_sdk(archive_path: Path, manifest: dict) -> bool:
    development = manifest.get("android_development", {})
    sdk_manifest = development.get("sdk", {}) if isinstance(development, dict) else {}
    if not isinstance(sdk_manifest, dict) or not sdk_manifest.get("components"):
        say("Snapshot contains an incomplete/empty SDK inventory; existing Android SDK was left untouched.")
        return False
    if not sdk_manifest or not sdk_manifest.get("present"):
        say("Snapshot contains no Android SDK. Existing SDK was left untouched.")
        return False

    opt = PREFIX / "opt"
    if opt.is_symlink():
        raise BackupError("Refusing to restore Android SDK through a symlinked PREFIX/opt.")
    opt.mkdir(parents=True, exist_ok=True)
    target_sdk = opt / "android-sdk"
    if target_sdk.is_symlink():
        raise BackupError("Existing Android SDK path is a symlink; it was left untouched.")
    rollback_dirs = sorted(
        (p for p in opt.glob(".android-sdk.rollback-*") if p.is_dir() and not p.is_symlink()),
        key=lambda p: p.name,
    )
    if not target_sdk.exists() and rollback_dirs:
        if len(rollback_dirs) != 1:
            raise BackupError("Multiple interrupted SDK rollback copies found; inspect PREFIX/opt before retrying.")
        os.replace(rollback_dirs[0], target_sdk)
        rollback_dirs = []
        say("Recovered the previous Android SDK from an interrupted restore.")
    elif target_sdk.exists() and rollback_dirs:
        if target_sdk.is_symlink() or not target_sdk.is_dir():
            raise BackupError("Existing Android SDK path is not a normal directory; left untouched.")
        target_problems = verify_sdk_tree(target_sdk, sdk_manifest)
        if target_problems and len(rollback_dirs) == 1:
            quarantine = opt / (".android-sdk.failed-" + str(time.time_ns()))
            os.replace(target_sdk, quarantine)
            try:
                os.replace(rollback_dirs[0], target_sdk)
            except Exception:
                os.replace(quarantine, target_sdk)
                raise
            shutil.rmtree(quarantine, ignore_errors=True)
            rollback_dirs = []
            say("Recovered the previous SDK after detecting an interrupted, invalid replacement.")
        elif target_problems:
            raise BackupError("Existing SDK failed validation and rollback is ambiguous; no SDK was changed.")
        else:
            for old_sdk in rollback_dirs:
                shutil.rmtree(old_sdk)
            rollback_dirs = []
            say("Cleaned up a verified SDK restore interrupted after its atomic swap.")

    for stale_stage in opt.glob(".android-sdk.restore-*"):
        if stale_stage.is_dir() and not stale_stage.is_symlink():
            shutil.rmtree(stale_stage, ignore_errors=True)

    stage_parent = Path(tempfile.mkdtemp(prefix=".android-sdk.restore-", dir=opt))
    staged_sdk = stage_parent / "android-sdk"
    rollback_sdk = opt / (".android-sdk.rollback-" + str(time.time_ns()))
    moved_old = False
    installed_new = False
    try:
        say("Extracting Android SDK into a staging directory; the current SDK remains untouched…")
        extract_snapshot(archive_path, {"prefix-opt"}, {"prefix-opt": stage_parent})
        if not staged_sdk.is_dir() or staged_sdk.is_symlink():
            raise BackupError("The snapshot did not contain the expected Android SDK directory.")
        problems = verify_sdk_tree(staged_sdk, sdk_manifest)
        if problems:
            raise BackupError("Staged Android SDK validation failed: " + "; ".join(problems[:12]))
        if target_sdk.exists():
            if target_sdk.is_symlink() or not target_sdk.is_dir():
                raise BackupError("Existing Android SDK path is not a normal directory; left untouched.")
            os.replace(target_sdk, rollback_sdk)
            moved_old = True
        os.replace(staged_sdk, target_sdk)
        installed_new = True
        problems = verify_sdk_tree(target_sdk, sdk_manifest)
        if problems:
            raise BackupError("Restored Android SDK failed post-swap validation: " + "; ".join(problems[:12]))
        if moved_old:
            shutil.rmtree(rollback_sdk)
            moved_old = False
        say("Android SDK restored and required-file/checksum validation passed.")
        return True
    except Exception:
        if installed_new and target_sdk.exists() and not target_sdk.is_symlink():
            shutil.rmtree(target_sdk, ignore_errors=True)
        if moved_old and rollback_sdk.exists():
            os.replace(rollback_sdk, target_sdk)
            moved_old = False
        raise
    finally:
        if stage_parent.exists():
            shutil.rmtree(stage_parent, ignore_errors=True)
        if rollback_sdk.exists() and not moved_old:
            shutil.rmtree(rollback_sdk, ignore_errors=True)


def verify_gradle_distributions(development: dict) -> list[str]:
    problems: list[str] = []
    gradle = development.get("gradle", {}) if isinstance(development, dict) else {}
    for record in gradle.get("distribution_archives", []):
        if not isinstance(record, dict):
            problems.append("Malformed Gradle distribution record")
            continue
        path = resolve_portable_path(record.get("path"))
        if path is None or not path.is_file():
            problems.append("Missing Gradle distribution archive: " + str(record.get("path", "(unknown)")))
            continue
        if path.stat().st_size != record.get("size") or sha256_file(path) != record.get("sha256"):
            problems.append("Gradle distribution checksum mismatch: " + str(record.get("path")))
            continue
        if record.get("verified_zip"):
            try:
                with zipfile.ZipFile(path) as distribution:
                    if distribution.testzip() is not None:
                        problems.append("Gradle distribution ZIP CRC failed: " + str(record.get("path")))
            except (OSError, zipfile.BadZipFile):
                problems.append("Gradle distribution ZIP is unreadable: " + str(record.get("path")))
        else:
            problems.append("Gradle distribution ZIP was not valid when backed up: " + str(record.get("path")))
    for record in gradle.get("extracted_installations", []):
        if not isinstance(record, dict):
            problems.append("Malformed extracted Gradle installation record")
            continue
        executable = resolve_portable_path(record.get("path"))
        if executable is None or not executable.is_file() or not os.access(executable, os.X_OK):
            problems.append("Missing extracted Gradle executable: " + str(record.get("path", "(unknown)")))
            continue
        if executable.stat().st_size != record.get("size") or sha256_file(executable) != record.get("sha256"):
            problems.append("Extracted Gradle executable checksum mismatch: " + str(record.get("path")))
    return problems


def saved_java_selection_is_usable(manifest: dict) -> bool:
    """Check saved Java/Javac executables without changing alternatives or PATH."""
    development = manifest.get("android_development", {})
    java_record = development.get("java", {}) if isinstance(development, dict) else {}
    java_path = resolve_portable_path(java_record.get("java_path") or manifest.get("java_path"))
    javac_path = resolve_portable_path(java_record.get("javac_path"))
    if not java_path or not javac_path or not java_path.is_file() or not javac_path.is_file():
        return False
    if not os.access(java_path, os.X_OK) or not os.access(javac_path, os.X_OK):
        return False
    return (
        capture([str(java_path), "-version"], timeout=30).returncode == 0
        and capture([str(javac_path), "-version"], timeout=30).returncode == 0
    )


def restore_java_selection(manifest: dict) -> bool:
    development = manifest.get("android_development", {})
    java_record = development.get("java", {}) if isinstance(development, dict) else {}
    java_path = resolve_portable_path(java_record.get("java_path") or manifest.get("java_path"))
    javac_path = resolve_portable_path(java_record.get("javac_path"))
    java_home = resolve_portable_path(java_record.get("java_home"))
    if not java_path or not javac_path or not java_path.is_file() or not javac_path.is_file():
        say("Saved JDK is incomplete (both java and javac are required); current Java selection was left unchanged.")
        return False
    if not os.access(java_path, os.X_OK) or not os.access(javac_path, os.X_OK):
        say("Saved JDK executables are not executable; current Java selection was left unchanged.")
        return False
    java_result = capture([str(java_path), "-version"], timeout=30)
    javac_result = capture([str(javac_path), "-version"], timeout=30)
    if java_result.returncode != 0 or javac_result.returncode != 0:
        say("Saved JDK failed runtime/compiler execution checks; current Java selection was left unchanged.")
        return False

    alternatives = shutil.which("update-alternatives")
    if alternatives:
        old_paths: dict[str, str] = {}
        for name in ("java", "javac"):
            current = shutil.which(name)
            if current:
                resolved = capture(["readlink", "-f", current])
                old_paths[name] = resolved.stdout.strip() if resolved.returncode == 0 else current
        failures = []
        for name, candidate in (("java", java_path), ("javac", javac_path)):
            result = capture([alternatives, "--set", name, str(candidate)])
            if result.returncode != 0:
                failures.append(name)
                break
        if failures:
            # Do not leave a half-switched JDK if one alternatives group is absent.
            for name, old_path in old_paths.items():
                capture([alternatives, "--set", name, old_path])
            say("update-alternatives could not select the complete saved JDK; using the verified JAVA_HOME/PATH selection instead.")
    if not java_home or not java_home.is_dir():
        try:
            resolved_java = java_path.resolve(strict=True)
            inferred_home = resolved_java.parent.parent if resolved_java.name == "java" and resolved_java.parent.name == "bin" else None
            java_home = inferred_home if inferred_home and (inferred_home / "bin" / "java").is_file() else None
        except (OSError, RuntimeError):
            java_home = None
    if java_home and java_home.is_dir():
        os.environ["JAVA_HOME"] = str(java_home)
    else:
        os.environ.pop("JAVA_HOME", None)
    os.environ["PATH"] = str(java_path.parent) + os.pathsep + os.environ.get("PATH", "")
    say("Saved JDK selection restored after both java and javac passed execution checks.")
    return True


def restore_environment_configuration(manifest: dict, java_restored: bool = False) -> None:
    development = manifest.get("android_development", {})
    if not isinstance(development, dict) or not development:
        return
    sdk_root = PREFIX / "opt" / "android-sdk"
    if sdk_root.is_dir():
        config_dir = HOME / ".config" / "android-devconsole"
        if config_dir.is_symlink():
            say("DevConsole config directory is a symlink; toolchain shell configuration was not written.")
            return
        config_dir.mkdir(parents=True, exist_ok=True)
        env_file = config_dir / "android-sdk-env.sh"
        if env_file.is_symlink():
            say("Toolchain environment file is a symlink; it was not overwritten.")
            return
        lines = [
            '# Generated by Android Termux DevConsole backup restore.',
            'export ANDROID_HOME="$PREFIX/opt/android-sdk"',
            'export ANDROID_SDK_ROOT="$ANDROID_HOME"',
            'if [ -d "$ANDROID_HOME/native-tools" ]; then PATH="$ANDROID_HOME/native-tools:$PATH"; fi',
        ]
        for parent, folder, child in (
            (sdk_root, "cmdline-tools", "bin"),
            (sdk_root, "build-tools", ""),
        ):
            base = parent / folder
            if base.is_dir():
                for entry in sorted((p for p in base.iterdir() if p.is_dir() and not p.is_symlink()), key=lambda p: p.name):
                    if not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", entry.name):
                        continue
                    suffix = "/" + child if child else ""
                    lines.append(
                        'if [ -d "$ANDROID_HOME/' + folder + "/" + entry.name + suffix +
                        '" ]; then PATH="$ANDROID_HOME/' + folder + "/" + entry.name + suffix + ':$PATH"; fi'
                    )
        java_record = development.get("java", {})
        java_home = resolve_portable_path(java_record.get("java_home") if isinstance(java_record, dict) else None)
        if java_restored and (not java_home or not java_home.is_dir()):
            saved_java = resolve_portable_path(java_record.get("java_path") if isinstance(java_record, dict) else None)
            try:
                resolved_java = saved_java.resolve(strict=True) if saved_java else None
                inferred_home = (
                    resolved_java.parent.parent
                    if resolved_java and resolved_java.name == "java" and resolved_java.parent.name == "bin"
                    else None
                )
                java_home = inferred_home if inferred_home and (inferred_home / "bin" / "java").is_file() else None
            except (OSError, RuntimeError):
                java_home = None
        if java_restored and java_home and java_home.is_dir():
            lines.append("export JAVA_HOME=" + shlex.quote(str(java_home)))
            lines.append('if [ -d "$JAVA_HOME/bin" ]; then PATH="$JAVA_HOME/bin:$PATH"; fi')
        lines.extend(["export PATH", ""])
        temporary = env_file.with_name(env_file.name + ".tmp")
        temporary.write_text("\n".join(lines), encoding="utf-8")
        os.chmod(temporary, 0o600)
        os.replace(temporary, env_file)

        bashrc = HOME / ".bashrc"
        marker = "# Android DevConsole restored toolchain environment"
        hook = '[ -r "$HOME/.config/android-devconsole/android-sdk-env.sh" ] && . "$HOME/.config/android-devconsole/android-sdk-env.sh"'
        if bashrc.is_symlink():
            say("Termux .bashrc is a symlink; toolchain shell hook was not appended.")
        else:
            old = bashrc.read_text(encoding="utf-8", errors="replace") if bashrc.is_file() else ""
            if marker not in old:
                updated = old.rstrip() + ("\n\n" if old.strip() else "") + marker + "\n" + hook + "\n"
                temporary = bashrc.with_name(bashrc.name + ".devconsole-restore-tmp")
                temporary.write_text(updated, encoding="utf-8")
                os.chmod(temporary, 0o600)
                os.replace(temporary, bashrc)

    gradle = development.get("gradle", {})
    override = resolve_portable_path(gradle.get("aapt2_override") if isinstance(gradle, dict) else None)
    if override and override.is_file():
        properties = HOME / ".gradle" / "gradle.properties"
        gradle_home = HOME / ".gradle"
        if gradle_home.is_symlink() or properties.is_symlink():
            say("Gradle configuration path is a symlink; AAPT2 override was not rewritten.")
        else:
            gradle_home.mkdir(parents=True, exist_ok=True)
            original = properties.read_text(encoding="utf-8", errors="replace") if properties.is_file() else ""
            key = "android.aapt2FromMavenOverride"
            new_line = key + "=" + str(override)
            preserved = [line for line in original.splitlines() if not line.lstrip().startswith(key + "=")]
            preserved.append(new_line)
            temporary = properties.with_name(properties.name + ".devconsole-restore-tmp")
            temporary.write_text("\n".join(preserved).strip() + "\n", encoding="utf-8")
            os.chmod(temporary, 0o600)
            os.replace(temporary, properties)
            say("Gradle AAPT2 compatibility override was rebased to the current Termux PREFIX.")
    elif isinstance(gradle, dict) and gradle.get("aapt2_override"):
        say("Saved AAPT2 override target is unavailable; the original Gradle property was left unchanged.")


def verify_sdk_metadata_consistency(sdk_root: Path) -> tuple[bool, str]:
    metadata = sdk_root / "packages.xml"
    if not metadata.is_file():
        return False, "packages.xml is missing"
    try:
        document = ET.parse(metadata)
    except (ET.ParseError, OSError) as exc:
        return False, "packages.xml is unreadable: " + str(exc)
    installed = {
        element.attrib.get("path", "")
        for element in document.findall(".//localPackage")
        if element.attrib.get("path")
    }
    expected: set[str] = set()
    for collection in ("platforms", "build-tools", "cmdline-tools"):
        base = sdk_root / collection
        if not base.is_dir():
            continue
        for directory in base.iterdir():
            if directory.is_symlink() or not directory.is_dir():
                continue
            properties = _read_source_properties(directory / "source.properties")
            package_path = properties.get("Pkg.Path")
            if package_path:
                expected.add(package_path)
    missing = sorted(expected - installed)
    if missing:
        return False, "packages.xml does not list: " + ", ".join(missing[:8])
    if not installed:
        return False, "packages.xml contains no localPackage entries"
    return True, f"{len(installed)} installed SDK package record(s) are present"


def _tool_result(label: str, ok: bool, detail: str = "", severity: str = "fail") -> bool:
    status = "PASS" if ok else ("WARN" if severity == "warn" else "FAIL")
    say(f"[{status}] {label}" + (": " + detail if detail else ""))
    return ok or severity == "warn"


def _run_tool(
    label: str,
    command: list[str],
    timeout: int = 45,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
) -> bool:
    try:
        result = subprocess.run(command, cwd=str(cwd) if cwd else None, env=env,
                                text=True, encoding="utf-8", errors="replace",
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        _tool_result(label, False, str(exc))
        return False
    detail = (result.stdout or result.stderr).strip().splitlines()
    _tool_result(label, result.returncode == 0, detail[0][:180] if detail else "")
    return result.returncode == 0


def _aapt2_resource_probe(executable: Path, label: str) -> bool:
    if not executable.is_file() or not os.access(executable, os.X_OK):
        _tool_result(label, False, "not found or not executable")
        return False
    try:
        with tempfile.TemporaryDirectory(prefix="devconsole-aapt2-probe-") as temp:
            root = Path(temp)
            resource_dir = root / "res" / "drawable"
            resource_dir.mkdir(parents=True)
            xml = resource_dir / "devconsole_probe.xml"
            xml.write_text(
                '<vector xmlns:android="http://schemas.android.com/apk/res/android" '
                'android:width="1dp" android:height="1dp" android:viewportWidth="1" '
                'android:viewportHeight="1"><path android:fillColor="#FFFF0000" '
                'android:pathData="M0,0h1v1h-1z"/></vector>',
                encoding="utf-8",
            )
            output = root / "compiled-resources.zip"
            passed = _run_tool(label, [str(executable), "compile", "-o", str(output), str(xml)])
            return passed and output.is_file() and zipfile.is_zipfile(output)
    except OSError as exc:
        _tool_result(label, False, str(exc))
        return False


def _find_gradle_binary() -> Path | None:
    on_path = shutil.which("gradle")
    if on_path:
        return Path(on_path)
    roots = (
        HOME / ".local" / "state" / "android-devconsole" / "gradle-distributions",
        HOME / ".gradle" / "wrapper" / "dists",
    )
    candidates: list[Path] = []
    for root in roots:
        if not root.is_dir():
            continue
        for current, dirs, files in os.walk(root, followlinks=False):
            dirs[:] = [name for name in dirs if name not in {".tmp", "caches", "daemon"}]
            if "gradle" in files:
                candidate = Path(current) / "gradle"
                if candidate.is_file() and os.access(candidate, os.X_OK):
                    candidates.append(candidate)
    return candidates[0] if candidates else None


def _find_gradle_project(project: str | None) -> Path | None:
    if project:
        candidate = Path(project).expanduser().resolve()
        return candidate if (candidate / "gradlew").is_file() else None
    skip = {".git", ".gradle", ".cache", "build", "node_modules", "storage", "venvs", ".local", ".config"}
    for current, dirs, files in os.walk(HOME, followlinks=False):
        dirs[:] = [name for name in dirs if name not in skip and not name.startswith(".")]
        if "gradlew" in files and (Path(current) / "gradlew").is_file():
            return Path(current)
    return None


def _wrapper_distribution_is_cached(project_dir: Path) -> bool:
    properties = project_dir / "gradle" / "wrapper" / "gradle-wrapper.properties"
    values = parse_properties_file(properties)
    url = values.get("distributionUrl", "")
    match = re.search(r"gradle-([0-9][A-Za-z0-9.+-]*)-(?:bin|all)\.zip", url)
    if not match:
        return False
    version = match.group(1)
    roots = (HOME / ".gradle" / "wrapper" / "dists", HOME / ".local" / "state" / "android-devconsole" / "gradle-distributions")
    for root in roots:
        if not root.is_dir():
            continue
        for current, dirs, files in os.walk(root, followlinks=False):
            dirs[:] = [name for name in dirs if name not in {".tmp", "caches", "daemon"}]
            if Path(current).name == "gradle-" + version and (Path(current) / "bin" / "gradle").is_file():
                return True
            if "gradle-" + version + ".zip" in files:
                return True
    return False



def _aidl_compile_probe(executable: Path, label: str) -> bool:
    """Compile a tiny AIDL interface to verify the compiler, not a fake --version flag."""
    if not executable.is_file() or not os.access(executable, os.X_OK):
        _tool_result(label, False, "not found or not executable")
        return False
    try:
        with tempfile.TemporaryDirectory(prefix="devconsole-aidl-probe-") as temp:
            root = Path(temp)
            source = root / "src" / "com" / "example" / "IDevConsoleProbe.aidl"
            output = root / "generated"
            source.parent.mkdir(parents=True)
            output.mkdir()
            source.write_text(
                "package com.example;\n"
                "interface IDevConsoleProbe {\n"
                "    void ping();\n"
                "}\n",
                encoding="utf-8",
            )
            result = subprocess.run(
                [
                    str(executable),
                    "--lang=java",
                    "--include=" + str(root / "src"),
                    "--out=" + str(output),
                    str(source),
                ],
                text=True, encoding="utf-8", errors="replace",
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                timeout=45, check=False,
            )
            generated = list(output.rglob("IDevConsoleProbe.java"))
            detail = (result.stdout or result.stderr).strip().splitlines()
            ok = result.returncode == 0 and bool(generated) and generated[0].is_file()
            _tool_result(label, ok, detail[0][:360] if detail else ("Generated Java source" if ok else "no Java output generated"))
            return ok
    except (OSError, subprocess.TimeoutExpired) as exc:
        _tool_result(label, False, str(exc))
        return False


def _elf_machine(path: Path) -> int | None:
    """Read ELF e_machine without invoking file(1) or executing the binary."""
    try:
        with path.open("rb") as stream:
            header = stream.read(20)
        if len(header) < 20 or header[:4] != b"\x7fELF":
            return None
        byte_order = {1: "little", 2: "big"}.get(header[5])
        if byte_order is None:
            return None
        return int.from_bytes(header[18:20], byte_order)
    except OSError:
        return None


def _atomic_sdk_symlink(source: Path, destination: Path) -> None:
    temporary = destination.with_name(destination.name + ".devconsole-link-" + str(os.getpid()))
    if temporary.exists() or temporary.is_symlink():
        if temporary.is_dir() and not temporary.is_symlink():
            raise BackupError("Refusing to replace a non-file SDK link staging path: " + str(temporary))
        temporary.unlink()
    os.symlink(str(source), temporary)
    os.replace(temporary, destination)


def repair_sdk_native_tools() -> list[str]:
    """Replace restored x86-64 SDK AAPT/AAPT2/AIDL/zipalign with Termux ARM64 tools."""
    problems: list[str] = []
    if platform.machine().lower() not in ("aarch64", "arm64"):
        return problems
    sdk = PREFIX / "opt" / "android-sdk"
    if not sdk.is_dir():
        return problems

    native_sources: dict[str, Path] = {}
    for tool in ("aapt", "aapt2", "aidl", "zipalign"):
        source = PREFIX / "bin" / tool
        if not source.is_file() or not os.access(source, os.X_OK):
            problems.append("Termux native tool is unavailable: " + str(source))
            continue
        if _elf_machine(source) != 183:
            problems.append("Termux tool is not an AArch64 ELF executable: " + str(source))
            continue
        native_sources[tool] = source.resolve()

    if not native_sources:
        say("[WARN] No verified Termux ARM64 AAPT/AAPT2/AIDL/zipalign binaries are available; SDK binaries were left unchanged.")
        return problems

    native_dir = sdk / "native-tools"
    if native_dir.exists() and (native_dir.is_symlink() or not native_dir.is_dir()):
        problems.append("SDK native-tools path is not a normal directory: " + str(native_dir))
        native_dir = None
    elif not native_dir.exists():
        try:
            native_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            problems.append("Could not create SDK native-tools directory: " + str(exc))
            native_dir = None

    for tool, source in native_sources.items():
        if native_dir is not None:
            native_target = native_dir / tool
            try:
                if native_target.is_symlink() and native_target.resolve(strict=False) == source:
                    pass
                elif native_target.exists() or native_target.is_symlink():
                    machine = _elf_machine(native_target)
                    if machine == 62:
                        backup = native_dir / (tool + ".google-x86_64")
                        if backup.exists() or backup.is_symlink():
                            if backup.is_symlink() or not backup.is_file():
                                raise BackupError("Existing native-tools backup is not a regular file: " + str(backup))
                        else:
                            shutil.copy2(native_target, backup)
                        _atomic_sdk_symlink(source, native_target)
                        say("Preserved x86-64 native-tools/" + tool + " and linked the Termux ARM64 executable.")
                    elif machine != 183:
                        problems.append("Left unrecognized SDK native tool untouched: " + str(native_target))
                else:
                    _atomic_sdk_symlink(source, native_target)
                    say("Installed Termux ARM64 native-tools/" + tool + ".")
            except (OSError, BackupError) as exc:
                problems.append("Could not normalize native-tools/" + tool + ": " + str(exc))

        build_tools = sdk / "build-tools"
        if not build_tools.is_dir():
            continue
        for build_dir in sorted(build_tools.iterdir(), key=lambda item: item.name):
            if build_dir.is_symlink() or not build_dir.is_dir():
                continue
            target = build_dir / tool
            if not target.exists() and not target.is_symlink():
                try:
                    _atomic_sdk_symlink(source, target)
                    say("Created missing SDK " + tool + " link in " + build_dir.name + ".")
                except (OSError, BackupError) as exc:
                    problems.append("Could not create SDK " + tool + " link in " + build_dir.name + ": " + str(exc))
                continue
            if target.is_symlink() and target.resolve(strict=False) == source:
                continue
            machine = _elf_machine(target)
            if machine == 183:
                continue
            if machine != 62:
                problems.append("Left unrecognized Build Tools executable untouched: " + str(target))
                continue
            backup = build_dir / (tool + ".google-x86_64")
            try:
                if backup.exists() or backup.is_symlink():
                    if backup.is_symlink() or not backup.is_file():
                        raise BackupError("Existing preserved binary is not a regular file: " + str(backup))
                else:
                    shutil.copy2(target, backup)
                    say("Preserved original Google x86-64 binary: " + str(backup))
                _atomic_sdk_symlink(source, target)
                say("Replaced incompatible SDK " + tool + " with the Termux ARM64 executable in " + build_dir.name + ".")
            except (OSError, BackupError) as exc:
                problems.append("Could not replace SDK " + tool + " in " + build_dir.name + ": " + str(exc))

    return problems


def ensure_termux_native_build_tools() -> None:
    """Install ARM64 Termux-native tools only when an Android SDK was restored."""
    if platform.machine().lower() not in ("aarch64", "arm64"):
        return
    if not (PREFIX / "opt" / "android-sdk").is_dir():
        return
    missing = [
        name for name in ("aapt", "aapt2", "aidl", "zipalign")
        if not (PREFIX / "bin" / name).is_file() or not os.access(PREFIX / "bin" / name, os.X_OK)
    ]
    if not missing:
        return
    if shutil.which("pkg") is None:
        say("Termux-native SDK tools are missing. Install them after restore with: pkg install " + " ".join(missing))
        return
    say("Installing missing Termux-native Android build tools: " + ", ".join(missing))
    if run_live(["pkg", "install", "-y", *missing], timeout=900) != 0:
        say("Could not install all Termux-native Android build tools. SDK host binaries were not overwritten.")

def sdkmanager_java_environment(java_executable: str) -> dict[str, str]:
    """Return an environment with JAVA_HOME derived from a verified Java binary.

    The SDK Manager shell launcher otherwise falls back to an external
    "which java" lookup when JAVA_HOME is unset. Python can resolve Java on
    PATH even when that helper command is absent.
    """
    environment = os.environ.copy()
    try:
        java_path = Path(java_executable).resolve(strict=True)
    except (OSError, RuntimeError):
        return environment

    if java_path.name != "java" or java_path.parent.name != "bin":
        return environment
    java_home = java_path.parent.parent
    java_in_home = java_home / "bin" / "java"
    if not java_home.is_dir() or not java_in_home.is_file() or not os.access(java_in_home, os.X_OK):
        return environment

    environment["JAVA_HOME"] = str(java_home)
    environment["PATH"] = str(java_home / "bin") + os.pathsep + environment.get("PATH", "")
    return environment


def ensure_android_sdk_environment(sdk: Path) -> tuple[bool, str]:
    """Resolve missing Android SDK environment variables to the standard Termux SDK."""
    if not sdk.is_dir():
        return False, str(sdk)
    resolved_sdk = sdk.resolve(strict=False)
    android_home = os.environ.get("ANDROID_HOME", "").strip()
    android_sdk_root = os.environ.get("ANDROID_SDK_ROOT", "").strip()

    for name, value in (("ANDROID_HOME", android_home), ("ANDROID_SDK_ROOT", android_sdk_root)):
        if value and Path(value).expanduser().resolve(strict=False) != resolved_sdk:
            return False, name + " does not resolve to the current PREFIX SDK"

    if not android_home and not android_sdk_root:
        android_home = android_sdk_root = str(resolved_sdk)
    elif not android_home:
        android_home = android_sdk_root
    elif not android_sdk_root:
        android_sdk_root = android_home

    os.environ["ANDROID_HOME"] = android_home
    os.environ["ANDROID_SDK_ROOT"] = android_sdk_root
    return True, str(resolved_sdk)


def doctor_toolchain(project: str | None = None, build_test: bool = False) -> int:
    say("Android DevConsole toolchain verification")
    failures = 0
    architecture = platform.machine().lower()
    if not _tool_result("Termux architecture", architecture in ("aarch64", "arm64"), architecture or "unknown"):
        failures += 1

    java = shutil.which("java")
    javac = shutil.which("javac")
    java_ok = bool(java and _run_tool("java -version", [java, "-version"]))
    javac_ok = bool(javac and _run_tool("javac -version", [javac, "-version"]))
    if not _tool_result("Java runtime available", java_ok, java or "java not found"):
        failures += 1
    if not _tool_result("Java compiler available", javac_ok, javac or "javac not found"):
        failures += 1

    sdk = PREFIX / "opt" / "android-sdk"
    sdk_env_ok, sdk_env_detail = ensure_android_sdk_environment(sdk)
    sdk_ok = sdk.is_dir()
    if not _tool_result("Android SDK root", sdk_ok and sdk_env_ok, sdk_env_detail):
        failures += 1
    if sdk_ok:
        platforms = sorted((p.name for p in (sdk / "platforms").iterdir() if p.is_dir())) if (sdk / "platforms").is_dir() else []
        build_versions = sorted((p.name for p in (sdk / "build-tools").iterdir() if p.is_dir())) if (sdk / "build-tools").is_dir() else []
        _tool_result("Installed SDK platforms", bool(platforms), ", ".join(platforms) or "none", severity="warn")
        _tool_result("Installed Build Tools versions", bool(build_versions), ", ".join(build_versions) or "none", severity="warn")
        jar = sdk / "platforms" / "android-36" / "android.jar"
        if not _tool_result("Android 36 platform android.jar", jar.is_file(), str(jar)):
            failures += 1
        build = sdk / "build-tools" / "36.0.0"
        if not _tool_result("Build Tools 36.0.0", build.is_dir(), str(build)):
            failures += 1

        sdk_aapt = build / "aapt"
        native_aapt = shutil.which("aapt")
        aapt_executable = Path(native_aapt) if native_aapt else sdk_aapt
        aapt_label = "Termux-native AAPT execution" if native_aapt else "Build Tools AAPT execution"
        if not aapt_executable.is_file() or not os.access(aapt_executable, os.X_OK) or not _run_tool(aapt_label, [str(aapt_executable), "version"]):
            _tool_result(aapt_label, False, "missing or failed")
            failures += 1

        sdk_aapt2 = build / "aapt2"
        aapt2_exec_ok = sdk_aapt2.is_file() and _run_tool("Build Tools AAPT2 execution", [str(sdk_aapt2), "version"])
        if not aapt2_exec_ok:
            _tool_result("Build Tools AAPT2 execution", False, "not found or failed")
            failures += 1
        if not _aapt2_resource_probe(sdk_aapt2, "Build Tools AAPT2 resource compilation"):
            failures += 1
        native_aapt2 = sdk / "native-tools" / "aapt2"
        if native_aapt2.is_file():
            if not _run_tool("Native-tools AAPT2 execution", [str(native_aapt2), "version"]):
                failures += 1
            if not _aapt2_resource_probe(native_aapt2, "Native-tools AAPT2 resource compilation"):
                failures += 1
        else:
            _tool_result("Native-tools AAPT2", False, "not present; Build Tools AAPT2 remains the active check", severity="warn")

        for original_name in ("aapt.google-x86_64", "aapt2.google-x86_64", "aidl.google-x86_64", "zipalign.google-x86_64"):
            original_binary = build / original_name
            _tool_result("Preserved original " + original_name, original_binary.is_file(), str(original_binary), severity="warn")
        for tool, args in (("apksigner", ["version"]), ("d8", ["--version"])):
            executable = build / tool
            if not executable.is_file() or not os.access(executable, os.X_OK) or not _run_tool("SDK " + tool, [str(executable), *args]):
                _tool_result("SDK " + tool, False, "missing or failed")
                failures += 1
        sdk_aidl = build / "aidl"
        if not _aidl_compile_probe(sdk_aidl, "SDK AIDL compilation"):
            failures += 1

        sdkmanager_candidates = sorted(sdk.glob("cmdline-tools/*/bin/sdkmanager"))
        sdkmanager = sdk / "cmdline-tools" / "latest" / "bin" / "sdkmanager"
        if not sdkmanager.is_file() and sdkmanager_candidates:
            sdkmanager = sdkmanager_candidates[-1]
        sdkmanager_env = sdkmanager_java_environment(java) if java else os.environ.copy()
        sdkmanager_java_home = sdkmanager_env.get("JAVA_HOME", "")
        if sdkmanager.is_file() and _run_tool(
            "SDK Manager execution", [str(sdkmanager), "--version"], timeout=90, env=sdkmanager_env
        ):
            _tool_result("SDK Manager JAVA_HOME", bool(sdkmanager_java_home), sdkmanager_java_home or "not resolved")
        else:
            _tool_result("SDK Manager execution", False, "cmdline-tools/*/bin/sdkmanager missing or failed")
            failures += 1
        license_dir = sdk / "licenses"
        license_files = [item for item in license_dir.iterdir() if item.is_file()] if license_dir.is_dir() else []
        if not _tool_result("SDK licenses", bool(license_files), f"{len(license_files)} license file(s)"):
            failures += 1
        metadata_ok, metadata_detail = verify_sdk_metadata_consistency(sdk)
        _tool_result("SDK package metadata consistency", metadata_ok, metadata_detail, severity="warn")

        zipalign = build / "zipalign"
        if zipalign.is_file() and os.access(zipalign, os.X_OK):
            try:
                with tempfile.TemporaryDirectory(prefix="devconsole-zipalign-test-") as temp:
                    source = Path(temp) / "source.zip"
                    target = Path(temp) / "aligned.zip"
                    with zipfile.ZipFile(source, "w") as sample:
                        sample.writestr("probe.txt", "alignment-check")
                    aligned = subprocess.run([str(zipalign), "-f", "4", str(source), str(target)],
                                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=45, check=False)
                    checked = subprocess.run([str(zipalign), "-c", "4", str(target)],
                                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=45, check=False) if aligned.returncode == 0 else aligned
                    aligned_ok = aligned.returncode == 0 and checked.returncode == 0
            except (OSError, subprocess.TimeoutExpired) as exc:
                aligned_ok = False
                say("[WARN] zipalign probe: " + str(exc))
        else:
            aligned_ok = False
        if not _tool_result("zipalign ZIP alignment and verification", aligned_ok):
            failures += 1
    properties = parse_properties_file(HOME / ".gradle" / "gradle.properties")
    override = properties.get("android.aapt2FromMavenOverride", "")
    if override:
        override_path = Path(override).expanduser()
        override_ok = override_path.is_file() and os.access(override_path, os.X_OK)
        _tool_result("Gradle AAPT2 override", override_ok, str(override_path), severity="warn")
        if override_ok:
            _run_tool("Gradle AAPT2 override execution", [str(override_path), "version"])
    else:
        _tool_result("Gradle AAPT2 override", False, "not configured", severity="warn")

    gradle = _find_gradle_binary()
    if gradle:
        if not _run_tool("Cached Gradle distribution", [str(gradle), "--version"], timeout=120):
            failures += 1
    else:
        _tool_result("Cached Gradle distribution", False, "no extracted Gradle installation found", severity="warn")

    project_dir = _find_gradle_project(project)
    if project_dir:
        wrapper = project_dir / "gradlew"
        if not os.access(wrapper, os.X_OK):
            _tool_result("Gradle Wrapper executable bit", False, str(wrapper))
            failures += 1
        elif not _wrapper_distribution_is_cached(project_dir):
            _tool_result("Gradle Wrapper execution", False, "matching distribution is not cached; not attempting a network download", severity="fail")
            failures += 1
        else:
            passed = _run_tool("Gradle Wrapper execution", [str(wrapper), "--offline", "--no-daemon", "--version"], timeout=180, cwd=project_dir)
            if not passed:
                failures += 1
            elif build_test and not _run_tool("Sample Android Gradle debug build", [str(wrapper), "--offline", "--no-daemon", "assembleDebug"], timeout=1800, cwd=project_dir):
                failures += 1
    elif build_test:
        _tool_result("Gradle Wrapper execution", False, "No Gradle project with a cached wrapper distribution was found")
        failures += 1
    else:
        _tool_result("Gradle Wrapper execution", False, "no project wrapper selected; pass --project to verify a specific app", severity="warn")

    say(f"Toolchain doctor: {'PASS' if failures == 0 else 'FAIL'} ({failures} required check(s) failed).")
    return 0 if failures == 0 else 1
def _read_saved_devconsole_install_state() -> tuple[str, Path | None]:
    """Read only the installer-owned branch/path fields; never evaluate shell content."""
    config_home = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config")
    state_file = config_home / "android-devconsole" / "install-state"
    values: dict[str, str] = {}
    try:
        for line in state_file.read_text(encoding="utf-8", errors="replace").splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                if key in {"UPDATE_BRANCH", "SOURCE_ROOT"}:
                    values[key] = value
    except OSError:
        pass

    branch = values.get("UPDATE_BRANCH", "main")
    if (
        not re.fullmatch(r"[A-Za-z0-9._/-]{1,120}", branch)
        or branch.startswith("/")
        or branch.endswith("/")
        or ".." in branch
        or "//" in branch
    ):
        branch = "main"

    source_root: Path | None = None
    raw_root = values.get("SOURCE_ROOT", "")
    if raw_root:
        try:
            candidate = Path(raw_root).expanduser()
            home_root = HOME.resolve(strict=False)
            resolved = candidate.resolve(strict=False)
            if candidate.is_absolute() and resolved != home_root and resolved.is_relative_to(home_root):
                source_root = resolved
        except (OSError, RuntimeError, ValueError):
            source_root = None
    return branch, source_root


DEVCONSOLE_INSTALL_REQUIRED_FILES = (
    "install.sh",
    "bin/android-devconsole",
    "web/server.py",
    "web/index.html",
    "web/studio.css",
    "web/studio.js",
    "web/offline.html",
    "web/sw.js",
    "web/manifest.webmanifest",
    "web/app-icon.svg",
    "web/update_support.py",
    "web/project_import.py",
    "web/project_security.py",
    "web/signer_policy.py",
    "web/diagnostics_export.py",
    "web/workflow_runs.py",
    "tools/aapt2-compat",
    "tools/setup-aapt2-compat.sh",
    "tools/gradle_distribution.py",
    "tools/artifact_validation.py",
    "tools/bounded_log.py",
    "tools/jdk_manager.py",
    "tools/termux_backup.py",
    "tools/keystore-manager.sh",
)


def _is_devconsole_repository(root: Path) -> bool:
    """Accept only a complete Git checkout of this private DevConsole repository."""
    if root.is_symlink() or not root.is_dir():
        return False
    for relative in DEVCONSOLE_INSTALL_REQUIRED_FILES:
        parts = Path(relative).parts
        for depth in range(1, len(parts)):
            if root.joinpath(*parts[:depth]).is_symlink():
                return False
        candidate = root / relative
        if candidate.is_symlink() or not candidate.is_file():
            return False
    if shutil.which("git") is None:
        return False
    try:
        inside = capture(["git", "-C", str(root), "rev-parse", "--is-inside-work-tree"], timeout=20)
        if inside.returncode != 0 or inside.stdout.strip() != "true":
            return False
        remote = capture(["git", "-C", str(root), "remote", "get-url", "origin"], timeout=20)
        if remote.returncode != 0:
            return False
    except (BackupError, OSError):
        return False
    value = remote.stdout.strip().lower().removesuffix(".git").rstrip("/")
    return value in {
        "https://github.com/kullurumanoj/android-termux-devconsole",
        "http://github.com/kullurumanoj/android-termux-devconsole",
        "git@github.com:kullurumanoj/android-termux-devconsole",
        "ssh://git@github.com/kullurumanoj/android-termux-devconsole",
        "git@github.com-devconsole:kullurumanoj/android-termux-devconsole",
        "ssh://git@github.com-devconsole/kullurumanoj/android-termux-devconsole",
    }


def _devconsole_clone_destination(saved_root: Path | None) -> Path:
    """Choose a fresh HOME-local path and never overwrite restored user files."""
    candidates: list[Path] = []
    if saved_root is not None:
        candidates.append(saved_root)
    candidates.extend([
        HOME / "Android-Termux-DevConsole",
        HOME / "Android-Termux-DevConsole-recovered",
        HOME / "Android-Termux-DevConsole-recovered-2",
    ])
    for candidate in candidates:
        try:
            resolved = candidate.resolve(strict=False)
            if (
                candidate.is_absolute()
                and resolved != HOME.resolve(strict=False)
                and resolved.is_relative_to(HOME.resolve(strict=False))
                and not candidate.exists()
                and not candidate.is_symlink()
            ):
                return candidate
        except (OSError, RuntimeError, ValueError):
            continue
    raise BackupError(
        "No safe DevConsole checkout destination is available under HOME. "
        "Move an existing Android-Termux-DevConsole folder aside, then rerun the restore helper."
    )


def _ensure_devconsole_install_packages(require_github_cli: bool = False) -> bool:
    """Make the installer prerequisites available without prompting from install.sh."""
    required = [
        ("bash", "bash"),
        ("git", "git"),
        ("coreutils", "dirname"),
        ("findutils", "find"),
        ("python", "python3"),
    ]
    if require_github_cli:
        required.append(("gh", "gh"))
    missing = [package for package, executable in required if shutil.which(executable) is None]
    if missing:
        if shutil.which("pkg") is None:
            say("Termux package manager is unavailable. Install these prerequisites manually: pkg install " + " ".join(missing))
            return False
        say("Installing missing DevConsole recovery prerequisites: " + ", ".join(missing))
        if run_live(["pkg", "install", "-y", *missing], timeout=900) != 0:
            say("Could not install DevConsole recovery prerequisites. Retry in Termux with: pkg install " + " ".join(missing))
            return False
    still_missing = [executable for _package, executable in required if shutil.which(executable) is None]
    if still_missing:
        say("Required DevConsole commands are still unavailable after package installation: " + ", ".join(still_missing))
        return False
    return True


def rerun_devconsole_installer() -> bool:
    """Reinstall DevConsole from its restored checkout or clone the saved private branch."""
    branch, saved_root = _read_saved_devconsole_install_state()
    if not _ensure_devconsole_install_packages():
        return False
    canonical_root = HOME / "Android-Termux-DevConsole"
    source_root = next(
        (root for root in (saved_root, canonical_root) if root is not None and _is_devconsole_repository(root)),
        None,
    )

    if source_root is None:
        say("DevConsole source checkout is not available in the restored HOME; rebuilding it from the saved GitHub branch…")
        if not _ensure_devconsole_install_packages(require_github_cli=True):
            return False

        auth = capture(["gh", "auth", "status", "--hostname", "github.com"], timeout=30)
        if auth.returncode != 0:
            say("Private GitHub authentication is not ready. In Termux, run:")
            say("  gh auth login --hostname github.com --git-protocol https --web")
            say("  gh auth setup-git")
            return False
        if run_live(["gh", "auth", "setup-git"], timeout=30) != 0:
            say("GitHub CLI could not configure Git authentication. Run: gh auth setup-git")
            return False

        branch_check = capture(["git", "check-ref-format", "--branch", branch], timeout=20)
        if branch_check.returncode != 0:
            say("The saved DevConsole branch name is invalid; using the repository default branch main.")
            branch = "main"
        try:
            destination = _devconsole_clone_destination(saved_root)
        except BackupError as exc:
            say("DevConsole source clone was skipped: " + str(exc))
            return False
        say("Cloning kullurumanoj/Android-Termux-DevConsole branch " + branch + " into " + str(destination))
        old_prompt = os.environ.get("GIT_TERMINAL_PROMPT")
        os.environ["GIT_TERMINAL_PROMPT"] = "0"
        try:
            clone_status = run_live([
                "git", "clone", "--branch", branch,
                "https://github.com/kullurumanoj/Android-Termux-DevConsole.git",
                str(destination),
            ], timeout=1800)
        finally:
            if old_prompt is None:
                os.environ.pop("GIT_TERMINAL_PROMPT", None)
            else:
                os.environ["GIT_TERMINAL_PROMPT"] = old_prompt
        if clone_status != 0 or not _is_devconsole_repository(destination):
            say("Automatic DevConsole clone did not complete. Your restored files and Android SDK were left intact.")
            say("Retry after confirming GitHub access with: gh auth status")
            say("Saved branch: " + branch)
            say("Clone destination: " + str(destination))
            return False
        source_root = destination

    installer = source_root / "install.sh"
    if not installer.is_file() or installer.is_symlink() or shutil.which("bash") is None:
        say("DevConsole installer is missing or unsafe at " + str(installer))
        return False

    say("Installing the DevConsole launcher, dashboard and supporting tools from " + str(source_root) + "…")
    status = run_live(["bash", str(installer)], timeout=900)
    launcher = PREFIX / "bin" / "android-devconsole"
    if status != 0 or not launcher.is_file() or not os.access(launcher, os.X_OK):
        say("DevConsole installation did not complete. The source checkout and restored environment were preserved.")
        say("Retry with:")
        say("  cd " + shlex.quote(str(source_root)))
        say("  bash install.sh")
        return False

    say("DevConsole installation completed. After reopening Termux, launch it with: android-devconsole --web")
    return True


def restore_decrypted_archive(encrypted: Path, checksum: Path, password: str) -> None:
    require_tools("gpg")
    emit_progress(1, "Verifying the encrypted backup checksum")
    checksum_progress = ProgressReporter(
        1, 7, encrypted.stat().st_size, "Verifying the backup SHA-256 checksum"
    )
    verify_checksum(encrypted, checksum, checksum_progress)
    say("SHA-256 check passed.")
    emit_progress(8, "Decrypting the backup")
    with tempfile.TemporaryDirectory(prefix="devconsole-restore-") as temporary:
        plain = Path(temporary) / "snapshot.tar.gz"
        decrypt_archive(encrypted, plain, password)
        emit_progress(14, "Validating the decrypted archive structure")
        summary, validated = _inspect_snapshot_archive(plain, verify_payload=False)
        manifest, packages = read_archive_metadata(plain)

        say(f"Snapshot created: {manifest.get('created_at', 'unknown time')}")
        say(f"Saved manual package count: {len(packages)}")
        say("Termux package-manager state is never copied. Saved OpenJDK versions are attempted first when still published; other packages use current repository versions.")
        say("Preflight and restore preview…")
        emit_progress(18, "Restore preview complete; preparing the file transaction")
        say(
            "Snapshot contents: " + str(summary["member_count"]) + " entries, "
            + str(summary["regular_file_count"]) + " files, about "
            + str(summary["declared_uncompressed_bytes"] // (1024 * 1024)) + " MiB uncompressed"
        )
        included_roots = sorted({
            path.parts[0] for _member, path in validated
            if path.parts[0] in ("home", "prefix-etc", "prefix-opt") and len(path.parts) > 1
        })
        root_labels = {
            "home": "Termux HOME → " + str(HOME),
            "prefix-etc": "$PREFIX/etc → " + str(PREFIX / "etc"),
            "prefix-opt": "$PREFIX/opt → " + str(PREFIX / "opt"),
        }
        say("Restore targets (matching archive paths are replaced; unrelated files are preserved):")
        for root_name in included_roots:
            say("  - " + root_labels[root_name])
        if not included_roots:
            say("  - No filesystem components were selected from the archive.")
        say("Generated configuration protected by the same file transaction:")
        for relative in (
            ".config/android-devconsole/android-sdk-env.sh",
            ".bashrc",
            ".gradle/gradle.properties",
        ):
            say("  - " + str(HOME / relative))
        development_inventory = manifest.get("android_development", {})
        sdk_inventory = development_inventory.get("sdk", {}) if isinstance(development_inventory, dict) else {}
        java_ready = saved_java_selection_is_usable(manifest)
        say("Restoring HOME, Termux configuration, Android SDK and generated shell/Gradle configuration through one staged file transaction…")
        files, skipped_files = extract_snapshot(
            plain,
            {"home", "prefix-etc", "prefix-opt"},
            sdk_manifest=sdk_inventory if isinstance(sdk_inventory, dict) else None,
            post_apply=lambda: restore_environment_configuration(manifest, java_ready),
            rollback_paths={
                "home": [
                    ".config/android-devconsole/android-sdk-env.sh",
                    ".bashrc",
                    ".gradle/gradle.properties",
                ],
            },
            progress_callback=emit_progress,
        )
        sdk_restored = bool(
            isinstance(sdk_inventory, dict) and sdk_inventory.get("present")
            and not verify_sdk_tree(PREFIX / "opt" / "android-sdk", sdk_inventory)
        )
        say("Restoring saved Termux packages…")
        emit_progress(96, "Restoring the saved Termux package inventory")
        saved_versions = development_inventory.get("installed_package_versions", []) if isinstance(development_inventory, dict) else []
        try:
            skipped = install_saved_packages(packages, saved_versions)
        except (BackupError, OSError, subprocess.SubprocessError) as exc:
            skipped = list(packages)
            say("[WARN] Saved package restoration did not complete: " + str(exc))
        try:
            ensure_termux_native_build_tools()
            native_tool_problems = repair_sdk_native_tools()
        except (BackupError, OSError, subprocess.SubprocessError) as exc:
            native_tool_problems = ["Native SDK tool repair did not complete: " + str(exc)]
        for problem in native_tool_problems:
            say("[WARN] " + problem)
        emit_progress(97, "Termux packages and native Android SDK tools restored")

        say("Verifying restored Gradle distributions…")
        development = manifest.get("android_development", {})
        try:
            gradle_problems = verify_gradle_distributions(development) if isinstance(development, dict) else []
        except (BackupError, OSError, ValueError) as exc:
            gradle_problems = ["Gradle distribution verification did not complete: " + str(exc)]
        for problem in gradle_problems:
            say("[WARN] " + problem)
        try:
            java_restored = restore_java_selection(manifest)
        except (BackupError, OSError, subprocess.SubprocessError) as exc:
            java_restored = False
            say("[WARN] Saved Java selection could not be applied: " + str(exc))
        try:
            devconsole_installed = rerun_devconsole_installer()
        except (BackupError, OSError, subprocess.SubprocessError) as exc:
            devconsole_installed = False
            say("[WARN] DevConsole source recovery/installation did not complete: " + str(exc))

        say("Running automatic Android toolchain verification…")
        emit_progress(98, "Verifying the restored Android development toolchain")
        try:
            doctor_status = doctor_toolchain()
        except (BackupError, OSError, subprocess.SubprocessError, ValueError) as exc:
            doctor_status = 1
            say("[WARN] Automatic toolchain verification could not complete: " + str(exc))

    say(f"Restored HOME files: {files}")
    if skipped_files:
        say(f"Skipped unsupported file entries: {skipped_files}")
    if skipped:
        say("Packages unavailable from current repositories: " + ", ".join(skipped))
    if not sdk_restored:
        say("Android SDK was not present in the snapshot and was not replaced.")
    say(f"Gradle distribution verification warnings: {len(gradle_problems)}")
    if not java_restored:
        say("Saved Java alternatives were not selected; the existing Java selection was retained.")
    if not devconsole_installed:
        say("DevConsole was not installed automatically. Resolve the GitHub/source-checkout message above, then run bash install.sh from the cloned repository.")
    post_warnings = []
    if skipped:
        post_warnings.append(f"{len(skipped)} saved package(s) unavailable: {', '.join(skipped[:8])}")
    if native_tool_problems:
        post_warnings.extend(native_tool_problems[:4])
    if gradle_problems:
        post_warnings.append(f"{len(gradle_problems)} Gradle distribution verification warning(s)")
    if not devconsole_installed:
        post_warnings.append("DevConsole installer did not complete automatically")
    if devconsole_installed:
        say("[RESTART_REQUIRED] DevConsole files were updated on disk. Restart the dashboard server in Termux: android-devconsole --web-stop && android-devconsole --web")
        say("For a later toolchain check, run: android-devconsole doctor --toolchain")
    else:
        say("After the source checkout is installed, run: android-devconsole --web")
    say("The Termux Android app, Termux add-ons, Android Studio and other Android APK apps are not part of this archive.")
    say("Disposable Gradle dependency caches, daemon state, build outputs and temporary files were intentionally excluded.")
    if doctor_status:
        summary_msg = (
            "Restore files were applied, but post-restore toolchain verification failed"
            + (f" ({'; '.join(post_warnings[:3])})" if post_warnings else "")
            + ". Run `android-devconsole doctor --toolchain` in Termux to inspect and repair."
        )
        say("[RESTORE_WARNING] RESTORE FILE TRANSACTION COMMITTED, BUT POST-RESTORE TOOLCHAIN VERIFICATION FAILED. " + summary_msg)
        emit_progress(100, "Restore finished with toolchain warnings")
    else:
        say("Android toolchain verification passed.")
        emit_progress(100, "Restore completed and verified")


def backup_command(
    kind: str,
    repo: str | None,
    password: str,
    include_dev_environment: bool = True,
    destination_path: str | Path | None = None,
) -> None:
    if os.environ.get("ANDROID_DEVCONSOLE_BACKUP_LIGHTWEIGHT") == "1":
        include_dev_environment = False
    archive, checksum = create_snapshot(password, include_dev_environment, destination_path)
    if kind == "local":
        say("Local-only backup complete. No GitHub request was made.")
        emit_progress(100, "Local backup completed successfully")
        return
    emit_progress(99, "Uploading the encrypted snapshot to the private GitHub repository")
    upload_snapshot(archive, checksum, repo)
    say("GitHub backup complete. The same encrypted snapshot is retained in Android shared storage.")
    emit_progress(100, "Backup and GitHub upload completed successfully")


def restore_local_command(value: str | None, password: str) -> None:
    require_tools("gpg")
    emit_progress(1, "Opening the selected local backup")
    archive = allowed_local_snapshot(value)
    checksum = archive.with_name(archive.name + ".sha256")
    say("Selected local snapshot: " + str(archive))
    restore_decrypted_archive(archive, checksum, password)


def restore_github_command(repo_value: str | None, tag: str | None, password: str) -> None:
    require_tools("gh", "gpg")
    emit_progress(1, "Checking the private GitHub backup repository")
    with tempfile.TemporaryDirectory(prefix="devconsole-github-restore-") as temporary:
        archive, checksum, repo = download_github_snapshot(repo_value, tag, Path(temporary))
        say(f"Selected private GitHub backup: {repo} · {archive.name}")
        restore_decrypted_archive(archive, checksum, password)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="android-devconsole",
        description="Create and restore manual encrypted Termux snapshots.",
    )
    sub = parser.add_subparsers(dest="operation", required=True)
    backup = sub.add_parser("backup", help="Create an encrypted local or GitHub snapshot.")
    backup.add_argument("destination", choices=("local", "github", "both"))
    backup.add_argument("--repo", help="Private GitHub owner/repository.")
    backup.add_argument(
        "--path", "--directory", dest="path",
        help="Backup folder inside Android shared storage. Blank uses TermuxPortable.",
    )
    backup.add_argument("--lightweight", action="store_true",
                        help="Explicitly omit the Android SDK and Gradle distributions.")
    backup.add_argument("--passphrase-stdin", action="store_true", help=argparse.SUPPRESS)
    backup.add_argument("--studio-preferences-stdin", action="store_true", help=argparse.SUPPRESS)

    restore = sub.add_parser("restore", help="Restore a selected encrypted snapshot.")
    restore.add_argument("source", choices=("local", "github"))
    restore.add_argument("path", nargs="?", help="Local encrypted snapshot file or folder; with multiple backups, interactive terminals ask you to choose.")
    restore.add_argument("--repo", help="Private GitHub repository owner/name.")
    restore.add_argument("--tag", help="GitHub Release tag; omitted means the newest published backup.")
    restore.add_argument("--passphrase-stdin", action="store_true", help=argparse.SUPPRESS)

    doctor = sub.add_parser("doctor", help="Verify the restored Android development toolchain.")
    doctor.add_argument("--toolchain", action="store_true", required=True)
    doctor.add_argument("--project", help="Android Gradle project directory containing gradlew.")
    doctor.add_argument("--build-test", action="store_true",
                        help="Run an offline assembleDebug test in the selected project.")
    doctor.add_argument(
        "--repair-native-tools", action="store_true",
        help="Recreate missing ARM64 SDK Build Tools links from verified Termux-native tools before verification.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        require_tools("python")
        if args.operation == "doctor":
            if args.build_test and not args.project:
                raise BackupError("Use --project PATH with --build-test.")
            if args.repair_native_tools:
                ensure_termux_native_build_tools()
                repair_problems = repair_sdk_native_tools()
                for problem in repair_problems:
                    say("[WARN] " + problem)
                doctor_status = doctor_toolchain(args.project, args.build_test)
                return 1 if repair_problems else doctor_status
            return doctor_toolchain(args.project, args.build_test)

        # Validate encryption and optional upload tools before prompting or
        # beginning the multi-gigabyte archive operation.
        if args.operation == "backup":
            require_tools("gpg")
            if args.destination in ("github", "both"):
                require_tools("gh")
        else:
            require_tools("gpg")
            if args.source == "github":
                require_tools("gh")

        selected_local_snapshot = None
        if args.operation == "restore" and args.source == "local":
            interactive_selection = (
                sys.stdin.isatty()
                and not args.passphrase_stdin
                and os.environ.get("ANDROID_DEVCONSOLE_NONINTERACTIVE") != "1"
            )
            selected_local_snapshot = allowed_local_snapshot(
                args.path, interactive=interactive_selection
            )

        password = read_passphrase(
            args.passphrase_stdin,
            confirm=args.operation == "backup" and not args.passphrase_stdin,
        )
        if args.operation == "backup":
            if args.studio_preferences_stdin:
                if not args.passphrase_stdin:
                    raise BackupError("Dashboard preferences may only be supplied with passphrase-stdin.")
                save_studio_preferences_from_stdin()
            include_dev_environment = not args.lightweight
            if not include_dev_environment:
                say("LIGHTWEIGHT backup selected: Android SDK and Gradle distributions will be omitted.")
            if args.destination in ("github", "both"):
                backup_command("github", args.repo, password, include_dev_environment, args.path)
            else:
                backup_command("local", None, password, include_dev_environment, args.path)
        elif args.source == "local":
            restore_local_command(str(selected_local_snapshot), password)
        else:
            if args.path:
                raise BackupError("For GitHub restore, use --tag TAG; a positional path is only valid for local restore.")
            restore_github_command(args.repo, args.tag, password)
        return 0
    except KeyboardInterrupt:
        say(
            "Backup/restore cancelled. An in-progress restore file transaction was rolled back; "
            "package or installer changes completed after the file transaction committed are not "
            "automatically undone."
        )
        return 130
    except (BackupError, OSError, tarfile.TarError, json.JSONDecodeError, ValueError) as exc:
        say("Backup/restore failed: " + str(exc))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
