#!/usr/bin/env python3
"""Loopback-only Android Termux DevConsole Studio workspace server."""
from __future__ import annotations
import argparse, base64, faulthandler, hashlib, io, json, logging, os, platform, re, secrets, shlex, shutil, signal, subprocess, sys, tempfile, threading, time, uuid, zipfile
from contextlib import nullcontext
from concurrent.futures import ThreadPoolExecutor
from collections import deque
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse
from update_support import UpdateError, apply_update, check_for_updates, list_source_branches, read_install_state
from project_security import project_trust_status, accept_project_trust, reset_project_trust
from signer_policy import normalize_fingerprint, read_rotation_history, write_rotation_history, make_rotation_record
try:
    from diagnostics_export import (
        redact_diagnostic_text as _redact_diagnostic_text,
        redact_diagnostic_json as _redact_diagnostic_json,
        without_diagnostic_repository_metadata as _without_diagnostic_repository_metadata,
    )
    from workflow_runs import (
        safe_remote_run_url as _safe_remote_run_url,
        match_dispatched_workflow_run as _match_dispatched_workflow_run,
    )
except ImportError:
    # Compatibility with the previous updater, whose manifest predates these
    # optional helper modules. A normal install/update ships the modules above;
    # the fallback keeps the server startable during a one-step legacy upgrade.
    _DIAGNOSTIC_SECRET_KEY_RE = re.compile(
        r"(?:pass(?:word|phrase)?|passwd|secret|token|api[_-]?key|client[_-]?secret|"
        r"authorization|private[_-]?key|keystore|storepass|keypass|credential)",
        re.IGNORECASE,
    )
    _DIAGNOSTIC_AUTH_RE = re.compile(r"(?im)(\bauthorization\s*[:=]\s*)(?:Bearer|Basic)\s+\S+")
    _DIAGNOSTIC_ASSIGNMENT_RE = re.compile(
        r"(?im)(\b(?:password|passwd|passphrase|token|access[_-]?token|refresh[_-]?token|"
        r"api[_-]?key|client[_-]?secret|authorization|storepass|keypass)\b\s*[:=]\s*)"
        r"(?:\"[^\"]*\"|'[^']*'|[^\s,;]+)"
    )
    _DIAGNOSTIC_TOKEN_RE = re.compile(
        r"(?i)\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
        r"AKIA[A-Z0-9]{16}|sk-[A-Za-z0-9_-]{20,})\b"
    )
    _DIAGNOSTIC_QUERY_SECRET_RE = re.compile(r"(?i)([?&](?:access_token|refresh_token|token|api_key|signature|password)=)[^&#\s]+")
    _DIAGNOSTIC_URL_USERINFO_RE = re.compile(r"(?i)(https?://)[^/@\s:]+(?::[^/@\s]*)?@")
    _DIAGNOSTIC_PRIVATE_KEY_RE = re.compile(
        r"(?is)-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----"
    )
    _DIAGNOSTIC_REPOSITORY_KEYS = {
        "repository", "github_repo", "repo", "remote", "branch", "commit",
        "build_dir", "project_dir", "profile_name", "profile_slug",
        "artifact_candidates", "artifact_snapshot", "relative_path",
    }

    def _redact_diagnostic_text(value: object) -> str:
        text = str(value if value is not None else "")
        text = _DIAGNOSTIC_PRIVATE_KEY_RE.sub("[REDACTED PRIVATE KEY]", text)
        text = _DIAGNOSTIC_AUTH_RE.sub(r"\1[REDACTED]", text)
        text = _DIAGNOSTIC_ASSIGNMENT_RE.sub(r"\1[REDACTED]", text)
        text = _DIAGNOSTIC_TOKEN_RE.sub("[REDACTED TOKEN]", text)
        text = _DIAGNOSTIC_QUERY_SECRET_RE.sub(r"\1[REDACTED]", text)
        text = _DIAGNOSTIC_URL_USERINFO_RE.sub(r"\1[REDACTED]@", text)
        text = re.sub(r"(?i)https?://github\.com/[^/\s?#]+/[^/\s?#]+", "https://github.com/[REDACTED_REPOSITORY]", text)
        text = re.sub(r"(?i)git@github\.com:[^/\s:]+/[^\s]+", "git@github.com:[REDACTED_REPOSITORY]", text)
        text = re.sub(r"(?i)(\b(?:repo|repository|remote|origin)\s*[:=]\s*)[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", r"\1[REDACTED_REPOSITORY]", text)
        for root in {str(Path.home()), os.environ.get("HOME", ""), "/storage/emulated/0"}:
            if root and root not in ("/", "~"):
                text = text.replace(root, "~" if root == str(Path.home()) else "[REDACTED_LOCAL_PATH]")
        return text

    def _redact_diagnostic_json(value: object, key: str = "") -> object:
        if _DIAGNOSTIC_SECRET_KEY_RE.search(key):
            return "[REDACTED]"
        if isinstance(value, dict):
            return {str(name): _redact_diagnostic_json(item, str(name)) for name, item in value.items()}
        if isinstance(value, list):
            return [_redact_diagnostic_json(item) for item in value]
        if isinstance(value, str):
            return _redact_diagnostic_text(value)
        return value

    def _without_diagnostic_repository_metadata(value: object) -> object:
        if isinstance(value, dict):
            return {
                str(key): _without_diagnostic_repository_metadata(item)
                for key, item in value.items()
                if str(key).lower() not in _DIAGNOSTIC_REPOSITORY_KEYS
            }
        if isinstance(value, list):
            return [_without_diagnostic_repository_metadata(item) for item in value]
        return value

    def _safe_remote_run_url(value: object, run_id: object = None) -> str | None:
        if not isinstance(value, str) or len(value) > 500 or run_id is None:
            return None
        run_id_text = str(run_id)
        if not run_id_text.isdigit():
            return None
        try:
            parsed = urlparse(value)
        except ValueError:
            return None
        if (parsed.scheme != "https" or parsed.netloc.lower() != "github.com"
                or parsed.username or parsed.password or parsed.query or parsed.fragment):
            return None
        match = re.fullmatch(r"/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/actions/runs/([0-9]+)", parsed.path)
        if not match or match.group(1) != run_id_text:
            return None
        return f"https://github.com{parsed.path}"

    def _match_dispatched_workflow_run(
        runs: object, previous_run_ids: set[str], branch: str, dispatch_started_at: datetime
    ) -> dict | None:
        if not isinstance(runs, list):
            return None
        matches: list[tuple[datetime, dict]] = []
        for item in runs:
            if not isinstance(item, dict):
                continue
            run_id = str(item.get("databaseId", ""))
            if not run_id.isdigit() or run_id in previous_run_ids:
                continue
            if item.get("event") != "workflow_dispatch" or item.get("headBranch") != branch:
                continue
            created_raw = item.get("createdAt")
            if not isinstance(created_raw, str) or not created_raw:
                continue
            try:
                created_at = datetime.fromisoformat(created_raw.replace("Z", "+00:00"))
                if created_at.tzinfo is None:
                    created_at = created_at.replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            if created_at.timestamp() < dispatch_started_at.timestamp():
                continue
            safe_url = _safe_remote_run_url(item.get("url"), run_id)
            if not safe_url:
                continue
            matched = dict(item)
            matched["url"] = safe_url
            matches.append((created_at, matched))
        if not matches:
            return None
        return min(matches, key=lambda pair: pair[0])[1]
try:
    from project_import import GitHubImportError, import_repository, list_repositories, validate_repository
except ImportError:
    # Older self-updater versions do not know about project_import.py yet.
    # Keep the existing Studio dashboard usable until the full installer
    # installs the companion module; never fail server startup during upgrade.
    class GitHubImportError(ValueError):
        """The GitHub import runtime has not been installed yet."""

    def _project_import_not_installed():
        raise GitHubImportError(
            "The GitHub import component is not installed. Update the DevConsole source checkout "
            "and run bash install.sh once to install all dashboard files."
        )

    def list_repositories():
        return _project_import_not_installed()

    def validate_repository(value):
        return _project_import_not_installed()

    def import_repository(config_root, repository, emit=None, **_kwargs):
        return _project_import_not_installed()

ROOT = Path(__file__).resolve().parent
HTML_PATH = ROOT / "index.html"
CSS_PATH = ROOT / "studio.css"
SCRIPT_PATH = ROOT / "studio.js"
OFFLINE_HTML_PATH = ROOT / "offline.html"
SERVICE_WORKER_PATH = ROOT / "sw.js"
MANIFEST_PATH = ROOT / "manifest.webmanifest"
APP_ICON_PATH = ROOT / "app-icon.svg"
TOKEN = secrets.token_urlsafe(32)
JOBS: dict[str, dict] = {}
JOBS_LOCK = threading.Lock()
JOB_START_LOCK = threading.Lock()
JOB_INDEX_LOCK = threading.Lock()
SETTINGS_LOCK = threading.Lock()
JDK_MANAGER_REPAIR_LOCK = threading.Lock()
PROJECT_REGISTRY_LOCK = threading.RLock()
MAX_JOB_WORKERS = 8
MAX_QUEUED_JOBS = 20
JOB_EXECUTOR = ThreadPoolExecutor(max_workers=MAX_JOB_WORKERS, thread_name_prefix="devconsole-job")

GLOBAL_JOB_ACTIONS = {
    "jdk-install", "self-update", "backup-local", "backup-github",
    "restore-local", "restore-github", "profile", "selftest",
}
INDEPENDENT_JOB_KEYS = {
    "github-import": "github-import",
    "fileshare": "termux-settings",
    "doctor-toolchain": "toolchain-doctor",
}
ALLOWED_ACTIONS = {"status","sync","build","validate","release","signmode","localkey","ghsecrets","ghstatus","install","installrelease","fileshare","copydebug","copyrelease","sshtest","remotessh","profile","backup-local","backup-github","restore-local","restore-github","doctor-toolchain","createkey","exportkey","selftest"}
MAX_BODY = 32 * 1024
MAX_KEYSTORE_BYTES = 20 * 1024 * 1024
MAX_OUTPUT_LINES = 4000
MAX_RETURNED_LOG_BYTES = 1024 * 1024
MAX_OUTPUT_BYTES = MAX_RETURNED_LOG_BYTES
MAX_DURABLE_LOG_BYTES = 4 * 1024 * 1024
DURABLE_LOG_TRUNCATION_MARKER = (
    "[Earlier job output was truncated to keep this saved log within 4 MiB. "
    "The most recent output is retained.]\n"
)
LIVE_OUTPUT_TRUNCATION_MARKER = (
    "[Earlier live output omitted to keep the dashboard response within 1 MiB.]\n"
)
LOG_DOWNLOAD_TRUNCATION_MARKER = (
    "[Showing the most recent 1 MiB of this saved log; earlier output is not included.]\n"
)
MAX_HISTORY_BUILDS = 60
MAX_HISTORY_OPERATIONS = 40
MAX_HISTORY_JOBS = MAX_HISTORY_BUILDS + MAX_HISTORY_OPERATIONS
MAX_HISTORY_INDEX_BYTES = 1024 * 1024
MAX_CLIENT_DIAGNOSTIC_BYTES = 1024 * 1024
MAX_DIAGNOSTIC_FILE_BYTES = 512 * 1024
MAX_DIAGNOSTIC_FILES = 40

RUNTIME_FAULT_STREAM = None
THREAD_DUMP_SIGNAL_READY = False
DEFAULT_MAX_CONCURRENT_PROJECT_JOBS = 5
MIN_MAX_CONCURRENT_PROJECT_JOBS = 1
MAX_MAX_CONCURRENT_PROJECT_JOBS = 10


def _read_max_concurrent_project_jobs(state_root: Path) -> int:
    """Read the user's persistent project-job concurrency preference."""
    settings_path = state_root / "settings.json"
    try:
        with SETTINGS_LOCK:
            if settings_path.is_symlink():
                return DEFAULT_MAX_CONCURRENT_PROJECT_JOBS
            payload = json.loads(settings_path.read_text(encoding="utf-8"))
        value = payload.get("max_concurrent_project_jobs") if isinstance(payload, dict) else None
        if type(value) is int and MIN_MAX_CONCURRENT_PROJECT_JOBS <= value <= MAX_MAX_CONCURRENT_PROJECT_JOBS:
            return value
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        pass
    return DEFAULT_MAX_CONCURRENT_PROJECT_JOBS


def _write_max_concurrent_project_jobs(state_root: Path, value: int) -> bool:
    """Atomically persist the concurrency preference with private file permissions."""
    if type(value) is not int or not MIN_MAX_CONCURRENT_PROJECT_JOBS <= value <= MAX_MAX_CONCURRENT_PROJECT_JOBS:
        return False
    temporary = None
    settings_path = state_root / "settings.json"
    try:
        with SETTINGS_LOCK:
            state_root.mkdir(parents=True, exist_ok=True)
            os.chmod(state_root, 0o700)
            if settings_path.is_symlink():
                return False
            payload = {}
            if settings_path.is_file():
                try:
                    existing = json.loads(settings_path.read_text(encoding="utf-8"))
                    if isinstance(existing, dict):
                        payload.update(existing)
                except (OSError, ValueError, TypeError, json.JSONDecodeError):
                    payload = {}
            payload["max_concurrent_project_jobs"] = value
            temporary = state_root / f".settings-{uuid.uuid4().hex}.tmp"
            temporary.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n",
                                 encoding="utf-8")
            os.chmod(temporary, 0o600)
            os.replace(temporary, settings_path)
            os.chmod(settings_path, 0o600)
        return True
    except OSError:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
        return False


def _job_lock_scope(job: dict) -> str:
    """Return a job's scheduler scope, including safe defaults for older history."""
    explicit = job.get("lock_scope")
    if explicit in ("global", "project", "independent"):
        return explicit
    action = str(job.get("action", ""))
    if action in GLOBAL_JOB_ACTIONS:
        return "global"
    if action in INDEPENDENT_JOB_KEYS:
        return "independent"
    if _safe_job_context(job.get("context", {})).get("profile_slug"):
        return "project"
    return "global"


def _job_lock_key(job: dict) -> str:
    key = job.get("lock_key")
    if isinstance(key, str) and key:
        return key[:80]
    return INDEPENDENT_JOB_KEYS.get(str(job.get("action", "")), "")


def _concurrency_settings_payload(state_root: Path) -> dict:
    with JOBS_LOCK:
        active_project_jobs = sum(
            1 for job in JOBS.values()
            if job.get("status") == "running" and _job_lock_scope(job) == "project"
        )
        queued_project_jobs = sum(
            1 for job in JOBS.values()
            if job.get("status") == "queued" and _job_lock_scope(job) == "project"
        )
    return {
        "max_concurrent_project_jobs": _read_max_concurrent_project_jobs(state_root),
        "default_max_concurrent_project_jobs": DEFAULT_MAX_CONCURRENT_PROJECT_JOBS,
        "minimum_max_concurrent_project_jobs": MIN_MAX_CONCURRENT_PROJECT_JOBS,
        "maximum_max_concurrent_project_jobs": MAX_MAX_CONCURRENT_PROJECT_JOBS,
        "active_project_jobs": active_project_jobs,
        "queued_project_jobs": queued_project_jobs,
    }



def _trim_job_history_locked() -> None:
    """Keep the newest 60 build records and 40 non-build operation records."""
    build_ids = [job_id for job_id, job in JOBS.items()
                 if job.get("action") in ("local-build", "github-build")]
    operation_ids = [job_id for job_id, job in JOBS.items()
                     if job.get("action") not in ("local-build", "github-build")]
    for job_id in build_ids[:-MAX_HISTORY_BUILDS] + operation_ids[:-MAX_HISTORY_OPERATIONS]:
        job = JOBS.get(job_id)
        if job and job.get("status") not in ("queued", "running"):
            JOBS.pop(job_id, None)
DEFAULT_CSP = ("default-src 'self'; base-uri 'none'; object-src 'none'; frame-ancestors 'none'; "
               "form-action 'self'; connect-src 'self'; img-src 'self' data:; "
               "script-src 'self'; script-src-attr 'none'; style-src 'self'; style-src-attr 'none'")


class OperationBusyError(RuntimeError):
    """Raised when a job conflicts with a running or earlier queued operation."""

    def __init__(self, message: str, blocker: dict | None = None, can_queue: bool = True):
        super().__init__(message)
        self.blocker = blocker or {}
        self.can_queue = bool(can_queue)


BRANCH_RE = re.compile(r"^[A-Za-z0-9._/-]{1,240}$")
PROFILE_SLUG_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
WORKFLOW_RE = re.compile(r"^[A-Za-z0-9_./-]{1,180}$")

def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _termux_external_apps_enabled() -> bool:
    properties = Path.home() / ".termux" / "termux.properties"
    enabled = False
    try:
        lines = properties.read_text(encoding="utf-8").splitlines()
    except OSError:
        return False
    for line in lines:
        stripped = line.lstrip()
        if not stripped or stripped.startswith("#"):
            continue
        key, separator, value = stripped.partition("=")
        if separator and key.strip() == "allow-external-apps":
            enabled = value.split("#", 1)[0].strip().lower() == "true"
    return enabled


def _device_readiness() -> dict:
    downloads = Path.home() / "storage" / "downloads"
    downloads_ready = downloads.is_dir() and os.access(downloads, os.W_OK)
    return {
        "termux_open_available": shutil.which("termux-open") is not None,
        "termux_reload_available": shutil.which("termux-reload-settings") is not None,
        "allow_external_apps": _termux_external_apps_enabled(),
        "downloads_ready": downloads_ready,
        "java_available": shutil.which("java") is not None,
        "keytool_available": shutil.which("keytool") is not None,
        "git_available": shutil.which("git") is not None,
        "ssh_available": shutil.which("ssh") is not None,
        "gh_available": shutil.which("gh") is not None,
    }


def _read_profile_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    try: lines = path.read_text(encoding="utf-8").splitlines()
    except OSError: return values
    for line in lines:
        match = re.match(r"^([A-Z][A-Z0-9_]*)=(.*)$", line.strip())
        if not match: continue
        key, raw = match.groups(); raw = raw.strip()
        if len(raw) >= 2 and raw[0] == raw[-1] == '"':
            value = raw[1:-1].replace(r'\"', '"').replace(r"\\", "\\")
        else:
            try:
                parsed = shlex.split(raw, posix=True); value = parsed[0] if parsed else ""
            except ValueError: value = raw
        values[key] = value
    return values

def _expand_path(value: str) -> str:
    home = str(Path.home())
    value = value.replace("${HOME}", home).replace("$HOME", home)
    if value == "~": value = home
    elif value.startswith("~/"): value = str(Path(home) / value[2:])
    return str(Path(value).expanduser()) if value else ""

def _active_profile(config_root: Path, profile_slug: str | None = None) -> tuple[Path | None, dict[str, str]]:
    profiles = config_root / "profiles"; candidate: Path | None = None
    if profile_slug is not None:
        if not isinstance(profile_slug, str) or not PROFILE_SLUG_RE.fullmatch(profile_slug):
            return None, {}
        try:
            selected_path = (profiles / f"{profile_slug}.conf").resolve()
            if selected_path.parent == profiles.resolve() and selected_path.suffix == ".conf" and selected_path.is_file():
                candidate = selected_path
        except OSError:
            candidate = None
    else:
        try:
            selected = (config_root / "active-profile").read_text(encoding="utf-8").strip()
            selected_path = Path(selected).resolve()
            if selected_path.parent == profiles.resolve() and selected_path.suffix == ".conf" and selected_path.is_file():
                candidate = selected_path
        except OSError: pass
    if candidate is None and profile_slug is None:
        try: candidate = sorted(profiles.glob("*.conf"))[0]
        except (OSError, IndexError): candidate = None
    if candidate is None: return None, {}
    values = _read_profile_file(candidate)
    state_file = config_root / "signing" / f"{candidate.stem}.conf"
    state_values = _read_profile_file(state_file)
    for key in ("SIGNING_MODE", "LOCAL_KEYSTORE_PATH", "LOCAL_KEY_ALIAS"):
        if key in state_values: values[key] = state_values[key]
    return candidate, values

def _run_capture(command: list[str], cwd: str | None = None, timeout: int = 12) -> subprocess.CompletedProcess:
    return subprocess.run(command, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, check=False)

def _git_output(project_dir: str, *args: str, timeout: int = 12) -> str:
    result = _run_capture(["git", "-C", project_dir, *args], timeout=timeout)
    return result.stdout.strip() if result.returncode == 0 else ""

def _path_is_within(candidate: Path, parent: Path) -> bool:
    try: candidate.relative_to(parent); return True
    except ValueError: return False

def _safe_job_context(value: object) -> dict:
    """Allowlist metadata for history; secret values and runtime handles never enter the index."""
    if not isinstance(value, dict):
        return {}
    safe = {}
    limits = {"profile_slug": 64, "profile_name": 120, "branch": 240,
              "commit": 40, "mode": 20, "task": 20, "build_dir": 4096,
              "github_repo": 200, "expected_signer_sha256": 64, "expected_package": 160,
              "bundletool_path": 4096, "bundletool_sha256": 64,
              "expected_version_name": 160, "expected_version_code": 12}
    for key, limit in limits.items():
        item = value.get(key, "")
        if isinstance(item, str) and len(item) <= limit:
            safe[key] = item
    candidates = value.get("artifact_candidates", [])
    safe_candidates = []
    if isinstance(candidates, list):
        for candidate in candidates[:6]:
            if not isinstance(candidate, dict):
                continue
            label, relative = candidate.get("label", ""), candidate.get("relative_path", "")
            if not isinstance(label, str) or len(label) > 80:
                continue
            if not isinstance(relative, str) or not relative or len(relative) > 300 or "\\" in relative:
                continue
            relative_path = Path(relative)
            if relative_path.is_absolute() or ".." in relative_path.parts or not relative_path.parts:
                continue
            safe_candidates.append({"label": label, "relative_path": relative})
    safe["artifact_candidates"] = safe_candidates
    started_at = value.get("build_started_at")
    if isinstance(started_at, str) and len(started_at) <= 40:
        safe["build_started_at"] = started_at
    started_ns = value.get("build_started_ns")
    if isinstance(started_ns, int) and not isinstance(started_ns, bool) and 0 <= started_ns <= 10**20:
        safe["build_started_ns"] = started_ns
    snapshot = value.get("artifact_snapshot", [])
    safe_snapshot = []
    if isinstance(snapshot, list):
        for record in snapshot[:6]:
            if not isinstance(record, dict):
                continue
            relative = record.get("relative_path")
            if not _safe_artifact_relative_path(relative):
                continue
            exists = record.get("exists") is True
            size = record.get("size_bytes", 0)
            mtime_ns = record.get("mtime_ns", 0)
            digest = record.get("sha256", "")
            if (not isinstance(size, int) or isinstance(size, bool) or size < 0
                    or not isinstance(mtime_ns, int) or isinstance(mtime_ns, bool) or mtime_ns < 0
                    or not isinstance(digest, str) or (digest and not re.fullmatch(r"[0-9a-f]{64}", digest))):
                continue
            safe_snapshot.append({"relative_path": relative, "exists": exists,
                                  "size_bytes": size, "mtime_ns": mtime_ns, "sha256": digest})
    safe["artifact_snapshot"] = safe_snapshot
    signer = value.get("expected_signer_sha256", "")
    if isinstance(signer, str) and re.fullmatch(r"[0-9a-f]{64}", signer):
        safe["expected_signer_sha256"] = signer
    package = value.get("expected_package", "")
    if isinstance(package, str) and len(package) <= 160:
        safe["expected_package"] = package
    return safe




SIGNING_CREDENTIALS_DIRECTORY = "signing-credentials"
SIGNING_CREDENTIALS_MAX_BYTES = 64 * 1024


def _signing_credentials_path(state_root: Path, profile_slug: str) -> Path:
    if not isinstance(profile_slug, str) or not PROFILE_SLUG_RE.fullmatch(profile_slug):
        raise ValueError("Select a valid project before managing remembered signing passwords.")
    return Path(state_root) / SIGNING_CREDENTIALS_DIRECTORY / (profile_slug + ".json")


def _signing_keystore_identity(values: dict[str, str]) -> tuple[str, str]:
    """Bind remembered passwords to the exact configured keystore bytes and alias."""
    raw_path = values.get("LOCAL_KEYSTORE_PATH", "")
    alias = values.get("LOCAL_KEY_ALIAS", "").strip()
    if not raw_path or not alias:
        raise ValueError("Configure the local Release keystore before remembering its passwords.")
    keystore = Path(_expand_path(raw_path))
    if keystore.is_symlink() or not keystore.is_file():
        raise ValueError("The configured local Release keystore is missing or unsafe. Reconfigure it before remembering passwords.")
    try:
        size = keystore.stat().st_size
    except OSError as exc:
        raise ValueError("The configured local Release keystore cannot be read.") from exc
    if size <= 0 or size > MAX_KEYSTORE_BYTES:
        raise ValueError("The configured local Release keystore has an invalid size.")
    digest = hashlib.sha256()
    try:
        with keystore.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError as exc:
        raise ValueError("The configured local Release keystore cannot be read.") from exc
    return digest.hexdigest(), alias


def _write_signing_credentials(
    state_root: Path, profile_slug: str, values: dict[str, str],
    store_password: str, key_password: str,
) -> None:
    """Opt-in device-local storage; never write credentials into project profiles."""
    if (not isinstance(store_password, str) or not store_password or len(store_password) > 4096
            or not isinstance(key_password, str) or not key_password or len(key_password) > 4096):
        raise ValueError("Both Release signing passwords must be non-empty and no longer than 4096 characters.")
    keystore_sha256, key_alias = _signing_keystore_identity(values)
    root = Path(state_root)
    directory = root / SIGNING_CREDENTIALS_DIRECTORY
    target = _signing_credentials_path(root, profile_slug)
    if root.is_symlink() or directory.is_symlink() or target.is_symlink():
        raise OSError("Refusing to save signing passwords through a symbolic link.")
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(root, 0o700)
    directory.mkdir(mode=0o700, exist_ok=True)
    os.chmod(directory, 0o700)
    if target.exists() and not target.is_file():
        raise OSError("The remembered signing-password file is not a regular file.")
    payload = {
        "version": 1,
        "profile_slug": profile_slug,
        "keystore_sha256": keystore_sha256,
        "key_alias": key_alias,
        "store_password": store_password,
        "key_password": key_password,
    }
    temporary = directory / (".credential-" + uuid.uuid4().hex + ".tmp")
    descriptor = None
    try:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            descriptor = None
            stream.write(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, target)
        os.chmod(target, 0o600)
    except Exception:
        if descriptor is not None:
            os.close(descriptor)
        try:
            temporary.unlink()
        except OSError:
            pass
        raise


def _read_signing_credentials(
    state_root: Path, profile_slug: str, values: dict[str, str],
) -> dict[str, str] | None:
    """Return secrets only to the build handler after confirming the signing identity."""
    root = Path(state_root)
    if root.is_symlink():
        return None
    path = _signing_credentials_path(root, profile_slug)
    directory = path.parent
    if directory.is_symlink() or path.is_symlink() or not path.is_file():
        return None
    try:
        if path.stat().st_size > SIGNING_CREDENTIALS_MAX_BYTES:
            _delete_signing_credentials(state_root, profile_slug)
            return None
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        _delete_signing_credentials(state_root, profile_slug)
        return None
    if (not isinstance(payload, dict) or payload.get("version") != 1
            or payload.get("profile_slug") != profile_slug
            or not isinstance(payload.get("store_password"), str) or not payload["store_password"]
            or len(payload["store_password"]) > 4096
            or not isinstance(payload.get("key_password"), str) or not payload["key_password"]
            or len(payload["key_password"]) > 4096):
        _delete_signing_credentials(state_root, profile_slug)
        return None
    try:
        current_sha256, current_alias = _signing_keystore_identity(values)
    except ValueError:
        _delete_signing_credentials(state_root, profile_slug)
        return None
    if payload.get("keystore_sha256") != current_sha256 or payload.get("key_alias") != current_alias:
        _delete_signing_credentials(state_root, profile_slug)
        return None
    return {
        "store_password": payload["store_password"],
        "key_password": payload["key_password"],
    }


def _has_signing_credentials(state_root: Path, profile_slug: str) -> bool:
    """Expose availability only; never return a password or inspect secret contents for the UI."""
    try:
        root = Path(state_root)
        if root.is_symlink():
            return False
        path = _signing_credentials_path(root, profile_slug)
        if path.parent.is_symlink() or path.is_symlink() or not path.is_file():
            return False
        if path.stat().st_size > SIGNING_CREDENTIALS_MAX_BYTES:
            return False
        payload = json.loads(path.read_text(encoding="utf-8"))
        return (
            isinstance(payload, dict) and payload.get("version") == 1
            and payload.get("profile_slug") == profile_slug
            and isinstance(payload.get("store_password"), str) and bool(payload["store_password"])
            and isinstance(payload.get("key_password"), str) and bool(payload["key_password"])
        )
    except (OSError, UnicodeError, ValueError, json.JSONDecodeError):
        return False


def _delete_signing_credentials(state_root: Path, profile_slug: str) -> bool:
    root = Path(state_root)
    if root.is_symlink():
        raise OSError("Refusing to remove remembered signing passwords through a symbolic link.")
    path = _signing_credentials_path(root, profile_slug)
    if path.parent.is_symlink() or path.is_symlink():
        raise OSError("Refusing to remove remembered signing passwords through a symbolic link.")
    try:
        path.unlink()
        return True
    except FileNotFoundError:
        return False
def _safe_artifact_relative_path(value: object) -> bool:
    """Accept only relative output paths contained by the selected build worktree."""
    if not isinstance(value, str) or not value or len(value) > 300 or "\\" in value or "\x00" in value:
        return False
    parts = value.split("/")
    return not value.startswith("/") and all(part not in ("", ".", "..") for part in parts)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _snapshot_job_artifacts(job: dict) -> None:
    """Snapshot configured output hashes immediately before the build worker starts."""
    context = _safe_job_context(job.get("context", {}))
    build_dir = context.get("build_dir", "")
    snapshots = []
    if build_dir:
        try:
            root = Path(build_dir).resolve()
            for candidate in context.get("artifact_candidates", []):
                relative = candidate["relative_path"]
                try:
                    raw = root / relative
                    path = raw.resolve()
                    if raw.is_symlink() or not _path_is_within(path, root) or not path.is_file():
                        snapshots.append({"relative_path": relative, "exists": False})
                        continue
                    stat = path.stat()
                    snapshots.append({"relative_path": relative, "exists": True,
                                       "size_bytes": stat.st_size, "mtime_ns": stat.st_mtime_ns,
                                       "sha256": _sha256_file(path)})
                except (OSError, ValueError):
                    snapshots.append({"relative_path": relative, "exists": False})
        except OSError:
            snapshots = []
    context["build_started_at"] = now_iso()
    context["build_started_ns"] = time.time_ns()
    context["artifact_snapshot"] = snapshots
    with JOBS_LOCK:
        current = JOBS.get(job.get("id"))
        if current is not None:
            current["context"] = _safe_job_context(context)


def _artifact_validator_path() -> Path | None:
    """Find the bundled validator in either source-checkout or installed layout."""
    candidates = (
        ROOT / "tools" / "artifact_validation.py",
        ROOT.parent / "tools" / "artifact_validation.py",
    )
    for candidate in candidates:
        if candidate.is_file() and not candidate.is_symlink():
            return candidate
    return None


def _validate_job_artifact(path: Path, label: str, context: dict) -> dict:
    """Run the shared APK/AAB validator; missing validation tooling stays explicit."""
    helper = _artifact_validator_path()
    if helper is None:
        return {"state": "incomplete_validation", "errors": ["The DevConsole artifact validator is missing."]}
    kind = "aab" if label == "Release AAB" or path.suffix.lower() == ".aab" else "apk"
    release_artifact = label in ("Release APK", "Release AAB")
    command = [sys.executable, str(helper), "--kind", kind, "--path", str(path)]
    # A production-certificate pin applies only to Release outputs. Debug builds
    # use a different debug key and must not be rejected by the release pin.
    if release_artifact and context.get("expected_signer_sha256"):
        command.extend(["--expected-signer", context["expected_signer_sha256"]])
    if context.get("expected_package"):
        command.extend(["--expected-package", context["expected_package"]])
    if context.get("expected_version_name"):
        command.extend(["--expected-version-name", context["expected_version_name"]])
    if context.get("expected_version_code"):
        command.extend(["--expected-version-code", context["expected_version_code"]])
    if release_artifact:
        command.extend(["--require-signature", "--require-metadata", "--require-release-tools"])
        if context.get("bundletool_path"):
            command.extend(["--bundletool-path", context["bundletool_path"]])
        if context.get("bundletool_sha256"):
            command.extend(["--bundletool-sha256", context["bundletool_sha256"]])
    try:
        completed = subprocess.run(
            command, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=180, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"state": "incomplete_validation", "errors": [f"Artifact validation could not complete: {type(exc).__name__}."]}
    try:
        result = json.loads(completed.stdout)
    except (TypeError, ValueError):
        result = {}
    allowed_states = ("fully_validated", "signature_valid", "structurally_valid",
                      "incomplete_validation", "invalid")
    if not isinstance(result, dict) or result.get("state") not in allowed_states:
        return {"state": "incomplete_validation", "errors": ["Artifact validator returned no recognized result."]}
    if completed.returncode not in (0, 1, 2):
        result["state"] = "incomplete_validation"
        result.setdefault("errors", []).append("Artifact validator exited unexpectedly.")
    return result


def _safe_validation_result(value: object) -> dict:
    """Persist only bounded, non-secret validation fields in job history."""
    if not isinstance(value, dict):
        return {}
    checks = value.get("checks", {})
    return {
        "checks": {str(key)[:40]: str(item)[:40] for key, item in checks.items()}
            if isinstance(checks, dict) else {},
        "missing_tools": [str(item)[:100] for item in value.get("missing_tools", [])[:12]]
            if isinstance(value.get("missing_tools"), list) else [],
        "errors": [str(item)[:300] for item in value.get("errors", [])[:8]]
            if isinstance(value.get("errors"), list) else [],
        "package_id": str(value.get("package_id", ""))[:160],
        "version_code": str(value.get("version_code", ""))[:40],
        "version_name": str(value.get("version_name", ""))[:80],
        "signer_sha256": str(value.get("signer_sha256", ""))[:64],
    }


def _collect_job_artifacts(job: dict) -> list[dict]:
    """Return changed files with per-job provenance and shared validator results."""
    context = _safe_job_context(job.get("context", {}))
    build_dir = context.get("build_dir", "")
    if not build_dir:
        return []
    try:
        root = Path(build_dir).resolve()
    except OSError:
        return []
    previous = {item["relative_path"]: item for item in context.get("artifact_snapshot", [])}
    artifacts = []
    for candidate in context.get("artifact_candidates", []):
        relative = candidate["relative_path"]
        try:
            raw = root / relative
            path = raw.resolve()
            if raw.is_symlink() or not _path_is_within(path, root) or not path.is_file():
                continue
            stat = path.stat()
            digest = _sha256_file(path)
            before = previous.get(relative, {"exists": False})
            if before.get("exists") and before.get("sha256") == digest:
                continue
            validation = _validate_job_artifact(path, candidate["label"], context)
            artifacts.append({
                "job_id": str(job.get("id", "")), "label": candidate["label"],
                "filename": path.name, "relative_path": relative,
                "size_bytes": stat.st_size, "sha256": digest, "mtime_ns": stat.st_mtime_ns,
                "repository": context.get("github_repo", "")[:200],
                "branch": context.get("branch", "")[:240],
                "commit": context.get("commit", "")[:40],
                "task": context.get("task", "")[:20],
                "variant": candidate["label"][:80],
                "started_at": context.get("build_started_at", job.get("started_at", "")),
                "finished_at": job.get("finished_at") or now_iso(),
                "validation_state": str(validation.get("state", "incomplete_validation"))[:40],
                "validation": _safe_validation_result(validation),
                "provenance_state": "created_or_changed_by_this_job",
            })
        except (OSError, ValueError):
            continue
    return artifacts


def _write_artifact_manifest(state_root: Path, job: dict, artifacts: list[dict]) -> str:
    """Persist per-job provenance before publishing downloadable artifact records."""
    directory = state_root / "artifact-manifests"
    directory.mkdir(parents=True, exist_ok=True)
    os.chmod(state_root, 0o700)
    os.chmod(directory, 0o700)
    job_id = str(job.get("id", ""))
    if not re.fullmatch(r"[a-f0-9-]{36}", job_id):
        raise ValueError("Invalid job identifier for artifact manifest.")
    target = directory / (job_id + ".json")
    payload = {
        "schema": 1, "job_id": job_id,
        "repository": job.get("context", {}).get("github_repo", ""),
        "branch": job.get("context", {}).get("branch", ""),
        "commit": job.get("context", {}).get("commit", ""),
        "task": job.get("context", {}).get("task", ""),
        "started_at": job.get("context", {}).get("build_started_at", job.get("started_at", "")),
        "finished_at": job.get("finished_at", ""),
        "artifacts": artifacts,
    }
    temporary = target.with_name(target.name + ".tmp-" + uuid.uuid4().hex)
    try:
        temporary.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
        os.chmod(temporary, 0o600)
        os.replace(temporary, target)
        os.chmod(target, 0o600)
    finally:
        temporary.unlink(missing_ok=True)
    return str(target)




def _safe_job_artifacts(value: object) -> list[dict]:
    """Validate the small artifact records restored from the private history index."""
    if not isinstance(value, list):
        return []
    safe = []
    for item in value[:6]:
        if not isinstance(item, dict):
            continue
        label, filename, relative = item.get("label"), item.get("filename"), item.get("relative_path")
        size = item.get("size_bytes")
        if (not isinstance(label, str) or not label or len(label) > 80
                or not isinstance(filename, str) or not filename or len(filename) > 255
                or Path(filename).name != filename or "/" in filename or "\\" in filename
                or not isinstance(relative, str) or not relative or len(relative) > 300 or "\\" in relative
                or not isinstance(size, int) or isinstance(size, bool) or size < 0):
            continue
        relative_path = Path(relative)
        if relative_path.is_absolute() or not relative_path.parts or ".." in relative_path.parts:
            continue
        digest = item.get("sha256", "")
        job_id = item.get("job_id", "")
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            continue
        if not isinstance(job_id, str) or not re.fullmatch(r"[a-f0-9-]{36}", job_id):
            continue
        safe.append({
            "label": label, "filename": filename, "relative_path": relative,
            "size_bytes": size, "job_id": job_id, "sha256": digest,
            "mtime_ns": item.get("mtime_ns", 0),
            "repository": str(item.get("repository", ""))[:200],
            "branch": str(item.get("branch", ""))[:240],
            "commit": str(item.get("commit", ""))[:40],
            "task": str(item.get("task", ""))[:20],
            "variant": str(item.get("variant", ""))[:80],
            "started_at": str(item.get("started_at", ""))[:40],
            "finished_at": str(item.get("finished_at", ""))[:40],
            "validation_state": str(item.get("validation_state", "not_verified"))[:40],
            "validation": _safe_validation_result(item.get("validation", {})),
            "provenance_state": str(item.get("provenance_state", ""))[:60],
        })
    return safe


def _job_index_record(job: dict) -> dict:
    """Serialize only non-secret, bounded job metadata; never include output or process objects."""
    artifacts = _safe_job_artifacts(job.get("artifacts", []))
    return {
        "id": job.get("id", ""),
        "action": str(job.get("action", "unknown"))[:64],
        "label": str(job.get("label", "Previous operation"))[:160],
        "status": job.get("status", "interrupted"),
        "started_at": job.get("started_at", now_iso()),
        "finished_at": job.get("finished_at"),
        "exit_code": job.get("exit_code"),
        "current_task": str(job.get("current_task", ""))[:160],
        "last_output_at": job.get("last_output_at"),
        "cancel_requested": bool(job.get("cancel_requested", False)),
        "runner_pid": job.get("runner_pid") if isinstance(job.get("runner_pid"), int) else None,
        "server_pid": job.get("server_pid") if isinstance(job.get("server_pid"), int) else None,
        "remote_run_id": job.get("remote_run_id"),
        "remote_run_url": _safe_remote_run_url(job.get("remote_run_url"), job.get("remote_run_id")),
        "context": _safe_job_context(job.get("context", {})),
        "lock_scope": _job_lock_scope(job),
        "lock_key": _job_lock_key(job),
        "queue_order": job.get("queue_order", 0),
        "queue_reason": str(job.get("queue_reason", ""))[:240],
        "blocked_by_label": str(job.get("blocked_by_label", ""))[:160],
        "artifacts": artifacts,
    }


def _prune_job_logs(state_root: Path, records: list[dict]) -> None:
    """Remove only orphaned DevConsole dashboard job logs after index persistence."""
    keep = set()
    for record in records:
        job_id = record.get("id") if isinstance(record, dict) else None
        try:
            uuid.UUID(job_id)
        except (ValueError, TypeError, AttributeError):
            continue
        keep.add(f"dashboard-{job_id}.log")
    log_dir = state_root / "logs"
    pattern = re.compile(r"dashboard-[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}\.log$")
    try:
        for path in log_dir.glob("dashboard-*.log"):
            if pattern.fullmatch(path.name) and path.name not in keep and not path.is_symlink():
                try:
                    path.unlink()
                except OSError:
                    pass
    except OSError:
        pass


def _persist_job_index(state_root: Path) -> bool:
    """Atomically save private, bounded history metadata."""
    temporary = None
    try:
        state_root.mkdir(parents=True, exist_ok=True)
        os.chmod(state_root, 0o700)
        path = state_root / "job-history.json"
        with JOB_INDEX_LOCK:
            with JOBS_LOCK:
                _trim_job_history_locked()
                records = [_job_index_record(job) for job in JOBS.values()]
            temporary = path.with_name(path.name + f".tmp-{uuid.uuid4().hex}")
            temporary.write_text(json.dumps(records, ensure_ascii=False, separators=(",", ":")) + "\n",
                                 encoding="utf-8")
            os.chmod(temporary, 0o600)
            os.replace(temporary, path)
        _prune_job_logs(state_root, records)
        return True
    except OSError:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
        return False


def _runner_process_matches(pid: object, script_name: str = "job_runner.py") -> bool:
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 1:
        return False
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, PermissionError, OSError):
        return False
    try:
        arguments = Path(f"/proc/{pid}/cmdline").read_bytes().split(bytes([0]))
        return any(Path(item.decode("utf-8", "replace")).name == script_name
                   for item in arguments if item)
    except OSError:
        return False


def _read_job_runner_state(state_root: Path, job_id: str) -> dict:
    path = state_root / "job-runners" / (job_id + ".json")
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 64 * 1024:
            return {}
        payload = json.loads(path.read_text(encoding="utf-8"))
        return payload if isinstance(payload, dict) and payload.get("job_id") == job_id else {}
    except (OSError, UnicodeError, json.JSONDecodeError):
        return {}


def _runner_process_tree_alive(runner_state: dict) -> bool:
    """Check the CLI and recorded Gradle descendants after a runner disappears."""
    pids = set()
    child_pid = runner_state.get("child_pid")
    if isinstance(child_pid, int):
        pids.add(child_pid)
    gradle_pids = runner_state.get("gradle_pids", [])
    if isinstance(gradle_pids, list):
        pids.update(pid for pid in gradle_pids if isinstance(pid, int))
    process_tree = runner_state.get("process_tree", [])
    if isinstance(process_tree, list):
        pids.update(
            item.get("pid") for item in process_tree
            if isinstance(item, dict) and isinstance(item.get("pid"), int)
        )
    for pid in pids:
        if pid <= 1:
            continue
        try:
            os.kill(pid, 0)
            return True
        except PermissionError:
            return True
        except OSError:
            continue
    return False


def _restore_job_index(state_root: Path) -> None:
    """Restore history and reattach to detached command runners that survived the HTTP server."""
    try:
        state_root.mkdir(parents=True, exist_ok=True)
        log_dir = state_root / "logs"
        runner_dir = state_root / "job-runners"
        log_dir.mkdir(parents=True, exist_ok=True)
        runner_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(state_root, 0o700)
        os.chmod(log_dir, 0o700)
        os.chmod(runner_dir, 0o700)
    except OSError:
        return
    index_path = state_root / "job-history.json"
    try:
        if index_path.stat().st_size > 1024 * 1024:
            return
        records = json.loads(index_path.read_text(encoding="utf-8"))
        if not isinstance(records, list):
            return
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return

    restored = []
    allowed_statuses = {"queued", "running", "completed", "failed", "cancelled", "interrupted"}
    for record in records[-MAX_HISTORY_JOBS:]:
        if not isinstance(record, dict):
            continue
        job_id = record.get("id", "")
        try:
            uuid.UUID(job_id)
        except (ValueError, TypeError, AttributeError):
            continue
        status = record.get("status")
        if status not in allowed_statuses:
            continue
        finished_at = record.get("finished_at")
        current_task = str(record.get("current_task", status))[:160]
        runner_state = _read_job_runner_state(state_root, job_id) if status in ("queued", "running") else {}
        runner_pid = runner_state.get("runner_pid") if isinstance(runner_state.get("runner_pid"), int) else record.get("runner_pid")
        child_pid = runner_state.get("child_pid")
        runner_alive = _runner_process_matches(runner_pid)
        exit_code = runner_state.get("exit_code")
        if status == "queued":
            status = "interrupted"
            finished_at = now_iso()
            current_task = "Queued operation interrupted when Studio restarted"
        elif status == "running":
            runner_status = runner_state.get("status")
            if runner_status in ("completed", "failed") and isinstance(exit_code, int):
                status = "cancelled" if record.get("cancel_requested") else (
                    "completed" if exit_code == 0 else "failed"
                )
                finished_at = runner_state.get("finished_at") or now_iso()
                current_task = "Finished with exit code " + str(exit_code)
            elif runner_alive:
                status = "running"
                current_task = current_task or "Resuming detached operation"
            else:
                status = "interrupted"
                finished_at = now_iso()
                if _runner_process_tree_alive(runner_state):
                    current_task = "Runner exited while its CLI/Gradle process tree may still be active; outcome unknown"
                else:
                    current_task = "Detached runner disappeared without a final exit status"
        log_file = log_dir / f"dashboard-{job_id}.log"
        output = deque(maxlen=MAX_OUTPUT_LINES)
        output_bytes = 0
        output_truncated = False
        log_offset = 0
        try:
            with log_file.open("rb") as stream:
                stream.seek(0, os.SEEK_END)
                end = stream.tell()
                log_offset = end
                stream.seek(max(0, end - MAX_OUTPUT_BYTES))
                tail = stream.read().decode("utf-8", errors="replace")
            lines = tail.splitlines()[-MAX_OUTPUT_LINES:]
            output.extend(line + "\\n" for line in lines)
            output_bytes = sum(len(line.encode("utf-8")) for line in output)
            output_truncated = end > MAX_OUTPUT_BYTES or len(tail.splitlines()) > MAX_OUTPUT_LINES
        except OSError:
            pass
        context = _safe_job_context(record.get("context", {}))
        job = {
            "id": job_id,
            "action": str(record.get("action", "unknown"))[:64],
            "label": str(record.get("label", "Previous operation"))[:160],
            "status": status,
            "started_at": record.get("started_at") if isinstance(record.get("started_at"), str) else now_iso(),
            "finished_at": finished_at if isinstance(finished_at, str) else None,
            "exit_code": int(exit_code) if isinstance(exit_code, int) else (
                record.get("exit_code") if isinstance(record.get("exit_code"), int) else None
            ),
            "log_file": str(log_file),
            "output": output,
            "output_bytes": output_bytes,
            "output_truncated": output_truncated,
            "log_truncated": False,
            "current_task": current_task,
            "last_output_at": runner_state.get("last_output_at") or (
                record.get("last_output_at") if isinstance(record.get("last_output_at"), str) else None
            ),
            "cancel_requested": bool(record.get("cancel_requested", False)),
            "process": None,
            "runner_pid": runner_pid if isinstance(runner_pid, int) else None,
            "runner_state_file": str(runner_dir / (job_id + ".json")),
            "server_pid": (
                record.get("server_pid") if status == "running" and isinstance(record.get("server_pid"), int)
                else os.getpid()
            ),
            "runner_log_offset": log_offset,
            "runner_log_pending": b"",
            "remote_run_id": (str(record.get("remote_run_id"))
                              if str(record.get("remote_run_id", "")).isdigit() else None),
            "remote_run_url": _safe_remote_run_url(
                record.get("remote_run_url"), record.get("remote_run_id")
            ),
            "context": context,
            "lock_scope": record.get("lock_scope") if record.get("lock_scope") in ("global", "project", "independent") else "",
            "lock_key": str(record.get("lock_key", ""))[:80],
            "queue_order": record.get("queue_order") if isinstance(record.get("queue_order"), int) else 0,
            "queue_reason": str(record.get("queue_reason", ""))[:240],
            "blocked_by_label": str(record.get("blocked_by_label", ""))[:160],
            "artifacts": [],
        }
        if status == "completed" and job["action"] == "local-build":
            job["artifacts"] = _collect_job_artifacts(job)
        else:
            job["artifacts"] = _safe_job_artifacts(record.get("artifacts", []))
        restored.append(job)
    with JOBS_LOCK:
        JOBS.clear()
        for job in restored:
            JOBS[job["id"]] = job
        _trim_job_history_locked()
    _persist_job_index(state_root)


def _refresh_restored_runner_job(state_root: Path, job_id: str) -> None:
    """Refresh a runner owned by an earlier server process while a tab polls it."""
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if not job or job.get("server_pid") == os.getpid() or job.get("status") not in ("queued", "running"):
            return
        runner_pid = job.get("runner_pid")
        log_file = Path(job["log_file"])
        offset = int(job.get("runner_log_offset", 0) or 0)
        pending = job.get("runner_log_pending", b"")
        cancel_requested = bool(job.get("cancel_requested"))
        snapshot = dict(job)
    runner_state = _read_job_runner_state(state_root, job_id)
    runner_status = runner_state.get("status")
    state_pid = runner_state.get("runner_pid")
    if isinstance(state_pid, int):
        runner_pid = state_pid
    runner_alive = _runner_process_matches(runner_pid)
    changed = False
    if runner_status in ("completed", "failed") and isinstance(runner_state.get("exit_code"), int):
        # Drain the runner's final bytes before changing the visible job to terminal.
        try:
            size = log_file.stat().st_size
            if size < offset:
                offset = 0
                pending = b""
            with log_file.open("rb") as stream:
                stream.seek(offset)
                pending += stream.read()
            if pending:
                _publish_job_output(snapshot, pending.decode("utf-8", errors="replace"))
                pending = b""
        except OSError:
            pass
        exit_code = int(runner_state["exit_code"])
        final_status = "cancelled" if cancel_requested else ("completed" if exit_code == 0 else "failed")
        with JOBS_LOCK:
            current = JOBS.get(job_id)
            if current and current.get("server_pid") != os.getpid() and current.get("status") in ("queued", "running"):
                current["status"] = final_status
                current["exit_code"] = exit_code
                current["finished_at"] = runner_state.get("finished_at") or now_iso()
                current["last_output_at"] = runner_state.get("last_output_at") or current.get("last_output_at")
                current["current_task"] = "Finished with exit code " + str(exit_code)
                current["server_pid"] = os.getpid()
                current["runner_pid"] = runner_pid
                current["output"] = snapshot.get("output", current.get("output"))
                current["output_bytes"] = snapshot.get("output_bytes", current.get("output_bytes", 0))
                current["output_truncated"] = snapshot.get("output_truncated", current.get("output_truncated", False))
                changed = True
                job = current
        if changed and final_status == "completed" and job.get("action") == "local-build":
            job["artifacts"] = _collect_job_artifacts(job)
            with JOBS_LOCK:
                current = JOBS.get(job_id)
                if current:
                    current["artifacts"] = job["artifacts"]
    elif runner_alive:
        try:
            size = log_file.stat().st_size
            if size < offset:
                offset = 0
                pending = b""
            with log_file.open("rb") as stream:
                stream.seek(offset)
                chunk = stream.read(64 * 1024)
            if chunk:
                offset += len(chunk)
                pending += chunk
                while b"\n" in pending:
                    line, pending = pending.split(b"\n", 1)
                    _publish_job_output(snapshot, line.decode("utf-8", errors="replace"))
                with JOBS_LOCK:
                    current = JOBS.get(job_id)
                    if current and current.get("server_pid") != os.getpid():
                        current["output"] = snapshot.get("output", current.get("output"))
                        current["output_bytes"] = snapshot.get("output_bytes", current.get("output_bytes", 0))
                        current["output_truncated"] = snapshot.get("output_truncated", current.get("output_truncated", False))
                        current["last_output_at"] = runner_state.get("last_output_at") or current.get("last_output_at")
                        current["runner_log_offset"] = offset
                        current["runner_log_pending"] = pending
        except OSError:
            pass
    else:
        with JOBS_LOCK:
            current = JOBS.get(job_id)
            if current and current.get("server_pid") != os.getpid() and current.get("status") in ("queued", "running"):
                current["status"] = "interrupted"
                current["finished_at"] = now_iso()
                current["current_task"] = (
                    "Runner exited while its CLI/Gradle process tree may still be active; outcome unknown"
                    if _runner_process_tree_alive(runner_state)
                    else "Detached runner disappeared without a final exit status"
                )
                current["server_pid"] = os.getpid()
                changed = True
    if changed:
        _persist_job_index(state_root)


def _refresh_restored_runner_jobs(state_root: Path) -> None:
    with JOBS_LOCK:
        job_ids = [
            job.get("id") for job in JOBS.values()
            if job.get("server_pid") != os.getpid() and job.get("status") in ("queued", "running")
        ]
    for job_id in job_ids:
        if isinstance(job_id, str):
            _refresh_restored_runner_job(state_root, job_id)
def _remove_project_profile(config_root: Path, slug: str) -> dict:
    """Unregister a project from DevConsole without deleting its source or build files."""
    if not isinstance(slug, str) or not PROFILE_SLUG_RE.fullmatch(slug):
        raise ValueError("The selected project profile is invalid.")

    profiles_dir = config_root / "profiles"
    if profiles_dir.is_symlink():
        raise ValueError("The project profiles directory is not a safe local directory.")
    profiles_root = profiles_dir.resolve()
    profile_path = profiles_dir / f"{slug}.conf"
    if profile_path.is_symlink():
        raise ValueError("The selected project profile is a symbolic link and cannot be removed safely.")
    if not profile_path.is_file():
        raise FileNotFoundError("That project is no longer registered in DevConsole.")
    resolved_profile = profile_path.resolve()
    if resolved_profile.parent != profiles_root or resolved_profile.suffix != ".conf":
        raise ValueError("The selected project profile is outside the DevConsole profiles directory.")

    values = _read_profile_file(profile_path)
    display_name = values.get("PROFILE_NAME", slug)

    # Validate the associated signing metadata before deleting anything. The
    # keystore itself may live in a user-managed location and is never deleted.
    signing_path = config_root / "signing" / f"{slug}.conf"
    if (config_root / "signing").is_symlink():
        raise ValueError("The DevConsole signing directory is not a safe local directory.")
    if signing_path.exists() and not signing_path.is_symlink():
        signing_root = (config_root / "signing").resolve()
        if not signing_path.is_file() or signing_path.resolve().parent != signing_root:
            raise ValueError("The project's signing settings are not a safe local file.")

    active_pointer = config_root / "active-profile"
    was_active = False
    if active_pointer.is_file() and not active_pointer.is_symlink():
        try:
            active_value = active_pointer.read_text(encoding="utf-8").strip()
            was_active = bool(active_value and Path(active_value).resolve() == resolved_profile)
        except (OSError, ValueError):
            was_active = False

    profile_path.unlink()
    if signing_path.is_symlink():
        # Remove the link itself only; never follow it to an external target.
        signing_path.unlink()
    elif signing_path.is_file():
        signing_path.unlink()

    # Keep the global active-profile pointer valid when the removed project
    # was active. If no profiles remain, remove the pointer; the dashboard can
    # then show its empty project state and allow a fresh import.
    if was_active:
        remaining = []
        try:
            for candidate in sorted(profiles_dir.glob("*.conf")):
                if candidate.is_symlink() or not candidate.is_file():
                    continue
                resolved = candidate.resolve()
                if resolved.parent == profiles_root and resolved.suffix == ".conf":
                    remaining.append(resolved)
        except OSError:
            remaining = []
        if remaining:
            temporary = config_root / f".active-profile-{uuid.uuid4().hex}.tmp"
            try:
                temporary.write_text(str(remaining[0]) + "\n", encoding="utf-8")
                os.chmod(temporary, 0o600)
                os.replace(temporary, active_pointer)
                os.chmod(active_pointer, 0o600)
            finally:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass
        else:
            if active_pointer.is_symlink():
                active_pointer.unlink()
            elif active_pointer.exists():
                active_pointer.unlink()

    return {
        "slug": slug,
        "name": display_name,
        "remaining_profiles": sum(
            1 for item in profiles_dir.glob("*.conf")
            if item.is_file() and not item.is_symlink()
        ),
        "source_and_build_files_preserved": True,
        "keystore_files_preserved": True,
        "build_history_preserved": True,
    }


def _profile_state(config_root: Path, profile_slug: str | None = None) -> dict:
    candidate, values = _active_profile(config_root, profile_slug)
    options = []
    try:
        for entry in sorted((config_root / "profiles").glob("*.conf")):
            pv = _read_profile_file(entry)
            options.append({"slug": entry.stem, "name": pv.get("PROFILE_NAME", entry.stem),
                            "active": bool(candidate and entry.resolve() == candidate.resolve())})
    except OSError: pass
    project_dir = _expand_path(values.get("PROJECT_DIR", ""))
    build_dir = _expand_path(values.get("BUILD_WORKTREE_DIR", ""))
    worktree_root = _expand_path(values.get("BUILD_WORKTREE_ROOT", values.get("BUILD_WORKTREE_DIR", "")))
    source_head = _git_output(project_dir, "rev-parse", "HEAD") if project_dir else ""
    source_branch = _git_output(project_dir, "branch", "--show-current") if project_dir else ""
    source_dirty = _git_output(project_dir, "status", "--short") if project_dir else ""
    build_head = _git_output(build_dir, "rev-parse", "HEAD") if build_dir else ""
    build_dirty = _git_output(build_dir, "status", "--short") if build_dir else ""
    def artifact(relative: str) -> dict:
        if not _safe_artifact_relative_path(relative): return {"path": "", "exists": False, "size": 0}
        path = Path(build_dir) / relative if build_dir and relative else Path("")
        exists = bool(relative and path.is_file())
        return {"path": str(path) if relative else "", "exists": exists, "size": path.stat().st_size if exists else 0}
    debug_relative = values.get("APK_RELATIVE_PATH", "app/build/outputs/apk/debug/app-debug.apk")
    release_relative = values.get("RELEASE_APK_RELATIVE_PATH", "app/build/outputs/apk/release/app-release.apk")
    aab_relative = values.get("RELEASE_AAB_RELATIVE_PATH", "app/build/outputs/bundle/release/app-release.aab")
    signing_mode = values.get("SIGNING_MODE", "unsigned")
    if signing_mode not in ("local", "github", "unsigned"): signing_mode = "unsigned"
    local_keystore_path = _expand_path(values.get("LOCAL_KEYSTORE_PATH", ""))
    local_keystore_configured = bool(local_keystore_path and Path(local_keystore_path).is_file())
    raw_expected_signer = values.get("RELEASE_EXPECTED_SIGNER_SHA256", "")
    expected_signer_invalid = False
    try:
        expected_signer = normalize_fingerprint(raw_expected_signer)
    except ValueError:
        expected_signer = ""
        expected_signer_invalid = True
    result = {
        "name": values.get("PROFILE_NAME", candidate.stem if candidate else "No project profile"),
        "slug": candidate.stem if candidate else "", "profiles": options,
        "branch": values.get("TARGET_BRANCH", "Not configured"),
        "repo": values.get("GITHUB_REPO", "Not configured"),
        "remote": values.get("REMOTE_NAME", "origin"), "signing_mode": signing_mode,
        "project_dir": project_dir, "profile_file": str(candidate) if candidate else "",
        "build_worktree_dir": build_dir, "build_dir": build_dir, "build_worktree_root": worktree_root,
        "source_branch": source_branch or "(detached)", "source_head": source_head,
        "source_commit": source_head[:12] if source_head else "unavailable",
        "source_dirty_count": len(source_dirty.splitlines()) if source_dirty else 0,
        "build_head": build_head, "build_commit": build_head[:12] if build_head else "not synced",
        "build_dirty_count": len(build_dirty.splitlines()) if build_dirty else 0,
        "last_sync_at": values.get("LAST_SYNC_AT", ""),
        "last_sync_branch": values.get("LAST_SYNC_BRANCH", ""),
        "package": values.get("ANDROID_PACKAGE", ""),
        "package_source": values.get("ANDROID_PACKAGE_SOURCE", "not recorded"),
        "package_confidence": values.get("ANDROID_PACKAGE_CONFIDENCE", "unknown"),
        "version_name": values.get("ANDROID_VERSION_NAME", ""),
        "version_name_source": values.get("ANDROID_VERSION_NAME_SOURCE", "not configured"),
        "version_code": values.get("ANDROID_VERSION_CODE", ""),
        "version_code_source": values.get("ANDROID_VERSION_CODE_SOURCE", "not configured"),
        "flavor": values.get("ANDROID_FLAVOR", ""),
        "flavor_source": values.get("ANDROID_FLAVOR_SOURCE", "not configured"),
        "build_type": values.get("ANDROID_BUILD_TYPE", ""),
        "build_type_source": values.get("ANDROID_BUILD_TYPE_SOURCE", "not configured"),
        "version_name_confidence": values.get("ANDROID_VERSION_NAME_CONFIDENCE", "unknown"),
        "version_code_confidence": values.get("ANDROID_VERSION_CODE_CONFIDENCE", "unknown"),
        "flavor_candidates": [item for item in values.get("ANDROID_FLAVOR_CANDIDATES", "").split(",") if item],
        "flavor_candidates_source": values.get("ANDROID_FLAVOR_CANDIDATES_SOURCE", "not detected by static inspection"),
        "build_type_candidates": [item for item in values.get("ANDROID_BUILD_TYPE_CANDIDATES", "").split(",") if item],
        "build_type_candidates_source": values.get("ANDROID_BUILD_TYPE_CANDIDATES_SOURCE", "not detected by static inspection"),
        "gradle_project_dir": values.get("GRADLE_PROJECT_DIR", ""),
        "gradle_module_name": values.get("GRADLE_MODULE_NAME", ""),
        "gradle_module_source": values.get("GRADLE_MODULE_SOURCE", "not recorded"),
        "gradle_module_confidence": values.get("GRADLE_MODULE_CONFIDENCE", "unknown"),
        "metadata_inspection_note": "Version, flavor and build type remain unknown until trusted Gradle model or produced-artifact inspection.",
        "gradle_prepare_script": values.get("GRADLE_PREPARE_SCRIPT", ""),
        "debug_apk": artifact(debug_relative), "release_apk": artifact(release_relative),
        "release_aab": artifact(aab_relative), "network_mode": "online",
        "gradle_tasks": {"build": values.get("GRADLE_BUILD_TASKS", "assembleDebug"),
                         "validate": values.get("GRADLE_VALIDATE_TASKS", ""),
                         "release": values.get("GRADLE_RELEASE_TASKS", "assembleRelease")},
        "github_build_ready": bool(values.get("GITHUB_REPO")),
        "jdk_selection": values.get("JDK_SELECTION", "auto"),
        "jdk_home": values.get("JDK_HOME", ""),
        "jdk_selection": values.get("JDK_SELECTION", "auto"), "jdk_home": values.get("JDK_HOME", ""),
        "local_keystore_configured": local_keystore_configured,
        "local_keystore_alias": values.get("LOCAL_KEY_ALIAS", ""),
        "expected_signer_sha256": expected_signer,
        "expected_signer_configured": bool(expected_signer),
        "expected_signer_invalid": expected_signer_invalid,
        "signer_rotation_history": read_rotation_history(config_root, candidate.stem) if candidate else [],
        "github_release_workflow": values.get("GITHUB_RELEASE_WORKFLOW", "release-signed.yml"),
        "github_release_ref": values.get("GITHUB_RELEASE_REF", "main"),
    }
    if candidate and project_dir and build_dir:
        result["project_trust"] = project_trust_status(
            config_root, candidate.stem, values.get("GITHUB_REPO") or project_dir,
            values.get("TARGET_BRANCH", "main"), build_head, build_dir,
        )
    else:
        result["project_trust"] = {"trusted": False, "identity": "", "reason": "Prepare the selected branch before trusting its build code."}
    return result


def _write_profile_values(profile_path: Path, updates: dict[str, str]) -> None:
    """Atomically persist non-secret project preferences without sourcing shell code."""
    if profile_path.is_symlink() or not profile_path.is_file():
        raise ValueError("The selected project profile is missing or unsafe.")
    profiles_root = profile_path.parent.resolve()
    if profile_path.resolve().parent != profiles_root:
        raise ValueError("The selected project profile is outside the profile directory.")
    lines = profile_path.read_text(encoding="utf-8").splitlines()
    for key, value in updates.items():
        if not re.fullmatch(r"[A-Z][A-Z0-9_]*", key) or "\n" in value or "\r" in value:
            raise ValueError("Invalid project preference.")
        replacement = key + "=" + shlex.quote(value)
        matches = [index for index, line in enumerate(lines) if line.startswith(key + "=")]
        if matches:
            lines[matches[-1]] = replacement
        else:
            lines.append(replacement)
    mode = profile_path.stat().st_mode & 0o777
    fd, temporary = tempfile.mkstemp(prefix=profile_path.name + ".tmp.", dir=str(profiles_root))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write("\n".join(lines) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, profile_path)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


JDK_MANAGER_API_VERSION = 4


def _jdk_manager_is_current(candidate: Path) -> bool:
    """Reject stale helpers whose CLI does not implement the current dashboard contract."""
    if candidate.is_symlink() or not candidate.is_file():
        return False
    try:
        with candidate.open("r", encoding="utf-8") as source:
            for _ in range(80):
                line = source.readline()
                if not line:
                    break
                if re.fullmatch(
                    rf"JDK_MANAGER_API_VERSION\s*=\s*{JDK_MANAGER_API_VERSION}\s*\n?",
                    line,
                ):
                    return True
    except (OSError, UnicodeError):
        return False
    return False


def _jdk_manager_path(
    config_root: Path | None = None, install_root: Path | None = None
) -> Path | None:
    """Find a current manager, or atomically refresh a missing/stale helper from source."""
    root = install_root or ROOT
    installed = (root / "tools" / "jdk_manager.py", root.parent / "tools" / "jdk_manager.py")
    for candidate in installed:
        if _jdk_manager_is_current(candidate):
            return candidate

    source_roots: list[Path] = []
    if config_root is not None:
        source_value = read_install_state(config_root / "install-state").get("SOURCE_ROOT", "")
        if source_value:
            source_roots.append(Path(source_value).expanduser())
    # Backward-compatible discovery for existing installs created before
    # SOURCE_ROOT was recorded by the full installer.
    source_roots.append(Path.home() / "Android-Termux-DevConsole")

    destination = root / "tools" / "jdk_manager.py"
    for source_root in source_roots:
        if not source_root.is_absolute() or source_root.is_symlink() or not source_root.is_dir():
            continue
        source = source_root / "tools" / "jdk_manager.py"
        if not _jdk_manager_is_current(source):
            continue
        try:
            with JDK_MANAGER_REPAIR_LOCK:
                for candidate in installed:
                    if _jdk_manager_is_current(candidate):
                        return candidate
                destination.parent.mkdir(parents=True, exist_ok=True)
                if destination.is_symlink() or (destination.exists() and not destination.is_file()):
                    continue
                fd, temporary = tempfile.mkstemp(
                    prefix="jdk_manager.py.repair.", dir=str(destination.parent)
                )
                try:
                    with os.fdopen(fd, "wb") as target, source.open("rb") as original:
                        shutil.copyfileobj(original, target)
                        target.flush()
                        os.fsync(target.fileno())
                    os.chmod(temporary, 0o644)
                    os.replace(temporary, destination)
                except Exception:
                    try:
                        os.unlink(temporary)
                    except OSError:
                        pass
                    raise
                if _jdk_manager_is_current(destination):
                    return destination
        except OSError:
            continue
    return None


def _backup_shared_directory(relative_path: str = "") -> dict:
    """List child folders below Android shared storage without following symlinks."""
    shared_link = Path.home() / "storage" / "shared"
    if not shared_link.is_dir():
        raise FileNotFoundError(
            "Android shared storage is not ready. Open Termux and run termux-setup-storage, then grant permission."
        )
    shared = shared_link.resolve(strict=True)
    if not os.access(shared, os.R_OK | os.X_OK):
        raise PermissionError("Termux cannot read Android shared storage. Re-run termux-setup-storage and grant permission.")

    raw = relative_path.strip()
    if len(raw) > 2048 or "\\" in raw or raw.startswith("/"):
        raise ValueError("Choose a folder inside Android shared storage.")
    parts = [] if not raw else raw.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError("The selected folder path is invalid.")

    current = shared
    for part in parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("The folder browser does not follow symbolic links.")
        if not current.is_dir():
            raise FileNotFoundError("That shared-storage folder no longer exists.")
    current = current.resolve(strict=True)
    try:
        current.relative_to(shared)
    except ValueError as exc:
        raise ValueError("The selected folder must remain inside Android shared storage.") from exc

    folders = []
    archives = []
    try:
        for child in current.iterdir():
            if child.name.startswith(".") or child.is_symlink():
                continue
            try:
                resolved = child.resolve(strict=True)
                resolved.relative_to(shared)
            except (OSError, ValueError):
                continue
            if child.is_dir():
                folders.append({"name": child.name, "relative_path": "/".join(parts + [child.name])})
            elif child.is_file() and child.name.endswith(".tar.gz.gpg"):
                try:
                    stat = resolved.stat()
                except OSError:
                    continue
                checksum_path = resolved.with_name(resolved.name + ".sha256")
                archives.append({
                    "name": child.name,
                    "relative_path": "/".join(parts + [child.name]),
                    "size_bytes": stat.st_size,
                    "created_at": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
                    "checksum_present": checksum_path.is_file() and not checksum_path.is_symlink(),
                })
    except OSError as exc:
        raise PermissionError("Termux could not list this folder. Check shared-storage permission.") from exc
    folders.sort(key=lambda item: item["name"].casefold())
    archives.sort(key=lambda item: item["created_at"], reverse=True)
    return {
        "path": str(current),
        "relative_path": "/".join(parts),
        "parent": "/".join(parts[:-1]) if parts else None,
        "is_root": not parts,
        "folders": folders[:250],
        "archives": archives[:100],
    }


def _backup_storage_directory(requested_path: str = "") -> tuple[Path, Path, tuple[str, ...]]:
    """Resolve a backup folder strictly inside Android shared storage."""
    shared_link = Path.home() / "storage" / "shared"
    if not shared_link.is_dir():
        raise FileNotFoundError(
            "Android shared storage is not ready. Run termux-setup-storage and grant permission."
        )
    shared = shared_link.resolve(strict=True)
    if not os.access(shared, os.R_OK | os.X_OK):
        raise PermissionError("Termux cannot read Android shared storage. Check storage permission.")

    raw = requested_path.strip()
    if len(raw) > 2048 or any(character in raw for character in ("\x00", "\n", "\r")):
        raise ValueError("Choose a valid folder inside Android shared storage.")
    if not raw:
        parts = ("TermuxPortable",)
    else:
        candidate = Path(raw).expanduser()
        if candidate.is_absolute():
            try:
                relative = candidate.resolve(strict=False).relative_to(shared)
            except (ValueError, OSError, RuntimeError) as exc:
                raise ValueError("The backup folder must remain inside Android shared storage.") from exc
            parts = relative.parts
        else:
            if "\\" in raw or raw.startswith("/"):
                raise ValueError("Choose a folder inside Android shared storage.")
            parts = tuple(raw.split("/"))
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError("The selected backup folder path is invalid.")

    directory = shared
    for part in parts:
        directory = directory / part
        if directory.is_symlink():
            raise ValueError("Backup management does not follow symbolic links.")
    if directory.exists():
        if not directory.is_dir():
            raise FileNotFoundError("The selected backup location is not a folder.")
        directory = directory.resolve(strict=True)
        try:
            directory.relative_to(shared)
        except ValueError as exc:
            raise ValueError("The selected backup folder must remain inside Android shared storage.") from exc
        if not os.access(directory, os.R_OK | os.X_OK):
            raise PermissionError("Termux cannot read the selected backup folder.")
    return shared, directory, parts


def _list_backup_snapshots(requested_path: str = "") -> dict:
    """List completed DevConsole snapshots without decrypting their contents."""
    _shared, directory, parts = _backup_storage_directory(requested_path)
    snapshots = []
    total_bytes = 0
    if directory.is_dir():
        snapshot_pattern = re.compile(r"^termux-devconsole-(\d{8}T\d{6}Z)\.tar\.gz\.gpg$")
        try:
            candidates = list(directory.iterdir())
        except OSError as exc:
            raise PermissionError("Termux could not read the selected backup folder.") from exc
        for candidate in candidates:
            match = snapshot_pattern.fullmatch(candidate.name)
            if not match or candidate.is_symlink() or not candidate.is_file():
                continue
            try:
                stat_result = candidate.stat()
                created_at = datetime.strptime(
                    match.group(1), "%Y%m%dT%H%M%SZ"
                ).replace(tzinfo=timezone.utc).isoformat()
                checksum = candidate.with_name(candidate.name + ".sha256")
                checksum_present = (
                    not checksum.is_symlink() and checksum.is_file()
                )
            except (OSError, ValueError):
                continue
            size_bytes = int(stat_result.st_size)
            total_bytes += size_bytes
            snapshots.append({
                "name": candidate.name,
                "relative_path": "/".join((*parts, candidate.name)),
                "size_bytes": size_bytes,
                "created_at": created_at,
                "checksum_present": checksum_present,
            })
    snapshots.sort(key=lambda item: (item["created_at"], item["name"]), reverse=True)
    return {
        "path": str(directory),
        "relative_folder": "/".join(parts),
        "items": snapshots,
        "total_bytes": total_bytes,
    }


def _delete_backup_snapshot(requested_path: str, name: str) -> dict:
    """Delete one named encrypted snapshot and its checksum, never arbitrary files."""
    if not re.fullmatch(r"termux-devconsole-\d{8}T\d{6}Z\.tar\.gz\.gpg", name):
        raise ValueError("Select a valid DevConsole backup file.")
    _shared, directory, _parts = _backup_storage_directory(requested_path)
    archive = directory / name
    if archive.is_symlink() or not archive.is_file():
        raise FileNotFoundError("The selected backup no longer exists.")
    checksum = archive.with_name(archive.name + ".sha256")
    if checksum.exists() and (checksum.is_symlink() or not checksum.is_file()):
        raise ValueError("The backup checksum path is not a regular file.")
    size_bytes = int(archive.stat().st_size)
    archive.unlink()
    try:
        checksum.unlink()
    except FileNotFoundError:
        pass
    return {"name": name, "size_bytes": size_bytes}


def _jdk_project_directory(values: dict[str, str], state: dict) -> Path:
    """Resolve the Gradle root from the isolated worktree, then the source checkout."""
    relative = values.get("GRADLE_PROJECT_DIR", "")
    if relative and (
        Path(relative).is_absolute() or "\\" in relative
        or any(part in ("", ".", "..") for part in Path(relative).parts)
    ):
        raise ValueError("The configured Gradle project directory is unsafe.")
    roots = []
    missing_roots = []
    for raw in (state.get("build_dir", ""), state.get("project_dir", "")):
        if raw:
            try:
                supplied = Path(raw).expanduser()
                root = supplied.resolve()
                if not root.is_dir():
                    missing_roots.append(str(supplied))
                    continue
                if root not in roots:
                    roots.append(root)
            except OSError:
                missing_roots.append(str(raw))
    checked_candidates = []
    for root in roots:
        candidate = (root / relative).resolve() if relative else root
        try:
            candidate.relative_to(root)
        except ValueError:
            continue
        checked_candidates.append(str(candidate))
        if candidate.is_dir() and (candidate / "gradlew").is_file() and not (candidate / "gradlew").is_symlink():
            return candidate
    if not roots:
        details = (" Missing saved path(s): " + "; ".join(missing_roots[:3])) if missing_roots else ""
        raise ValueError(
            "The selected project's saved source/build path no longer exists. "
            "Open Project settings and correct the source checkout path, or re-import the existing checkout, "
            "then Sync the selected branch before inspecting Java." + details
        )
    details = (" Checked Gradle root(s): " + "; ".join(checked_candidates[:3])) if checked_candidates else ""
    raise ValueError(
        "The selected project has no usable Gradle wrapper at its configured project root. "
        "Check the Gradle project/module directory in Project settings, then Sync the selected branch." + details
    )

def _inspect_project_jdk(
    values: dict[str, str], state: dict, config_root: Path | None = None
) -> dict:
    manager = _jdk_manager_path(config_root)
    if manager is None:
        raise FileNotFoundError("The project JDK manager is not installed. Update DevConsole and run bash install.sh again.")
    project = _jdk_project_directory(values, state)
    selection = values.get("JDK_SELECTION", "auto")
    if selection not in ("auto", "custom"):
        selection = "auto"
    jdk_home = values.get("JDK_HOME", "")
    command = [
        sys.executable, str(manager), "inspect", "--project", str(project),
        "--selection", selection, "--jdk-home", jdk_home, "--json",
    ]
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=90, check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("JDK discovery took too long. Check installed JDKs and retry.") from exc
    try:
        payload = json.loads(result.stdout)
    except (json.JSONDecodeError, TypeError) as exc:
        detail = (result.stderr or result.stdout).strip()[:1000]
        raise RuntimeError("JDK manager returned an invalid response. " + detail) from exc
    payload["project_directory"] = str(project)
    payload["profile_selection"] = selection
    payload["profile_jdk_home"] = jdk_home
    return payload


def _trim_job_log(job: dict) -> None:
    """Keep the durable job log bounded, preserving its most recent output."""
    try:
        log_path = Path(job["log_file"])
        if log_path.stat().st_size <= MAX_DURABLE_LOG_BYTES:
            return
        marker_bytes = DURABLE_LOG_TRUNCATION_MARKER.encode("utf-8")
        keep_bytes = MAX_DURABLE_LOG_BYTES - len(marker_bytes)
        with log_path.open("rb") as saved_log:
            saved_log.seek(0, os.SEEK_END)
            current_size = saved_log.tell()
            offset = max(0, current_size - keep_bytes)
            saved_log.seek(offset)
            tail_bytes = saved_log.read()
        if offset:
            first_newline = tail_bytes.find(b"\n")
            if first_newline >= 0:
                tail_bytes = tail_bytes[first_newline + 1:]
        tail_bytes = tail_bytes[-keep_bytes:]
        # Truncate the existing inode in place: the Gradle child and the live
        # reader already hold file descriptors to it while the build is running.
        with log_path.open("r+b") as output:
            output.seek(0)
            output.truncate(0)
            output.write(marker_bytes + tail_bytes)
            output.flush()
        job["log_truncated"] = True
    except OSError:
        # A transient trim failure must not terminate the Gradle worker.
        logging.exception("Could not trim the durable output log for job %s", job.get("id", "unknown"))


def _publish_job_output(job: dict, text: str) -> None:
    """Publish output already written to disk into the bounded live dashboard tail."""
    if not text:
        return
    if not text.endswith("\n"):
        text += "\n"
    live_text = text
    live_bytes = live_text.encode("utf-8", errors="replace")
    if len(live_bytes) > MAX_OUTPUT_BYTES:
        prefix = "[An oversized output line was shortened in the live view.]\n"
        available = max(0, MAX_OUTPUT_BYTES - len(prefix.encode("utf-8")))
        live_text = prefix + live_bytes[-available:].decode("utf-8", errors="replace")
    live_size = len(live_text.encode("utf-8"))
    with JOBS_LOCK:
        output = job.setdefault("output", deque(maxlen=MAX_OUTPUT_LINES))
        output_bytes = job.get("output_bytes")
        if not isinstance(output_bytes, int):
            output_bytes = sum(len(item.encode("utf-8")) for item in output)
        while output and (output_bytes + live_size > MAX_OUTPUT_BYTES or len(output) >= MAX_OUTPUT_LINES):
            removed = output.popleft()
            output_bytes -= len(removed.encode("utf-8"))
            job["output_truncated"] = True
        output.append(live_text)
        job["output_bytes"] = output_bytes + live_size
        job["last_output_at"] = now_iso()
        last = text.rstrip()
        task_match = re.search(r"> Task ([^\s]+)", last)
        if task_match: job["current_task"] = task_match.group(1)
        elif last.startswith("> Configure project"): job["current_task"] = "Configure project"
        elif last.startswith("FAILURE:"): job["current_task"] = "Build failed"
        elif last.startswith("BUILD SUCCESSFUL"): job["current_task"] = "Finishing build"


def _append_job(job: dict, log, text: str) -> None:
    """Append generated output to the private log and publish it to the live tail."""
    if not text:
        return
    if not text.endswith("\n"):
        text += "\n"
    log.write(text)
    log.flush()
    _trim_job_log(job)
    try:
        # Keep caller-owned handles positioned at EOF after an in-place trim.
        log.seek(0, os.SEEK_END)
    except (OSError, AttributeError):
        pass
    _publish_job_output(job, text)

class DevConsoleServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def handle_error(self, request, client_address):
        exc_type, exc, _ = sys.exc_info()
        if exc_type and issubclass(exc_type, (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)):
            logging.debug("Browser connection closed while serving %s", client_address)
            return
        logging.exception("Unhandled HTTP request error from %s", client_address)

class Handler(BaseHTTPRequestHandler):
    server_version = "DevConsoleStudio/3.0"
    def log_message(self, fmt, *args):
        message = fmt % args if args else str(fmt)
        if re.search(r"\s[45][0-9]{2}\s", message):
            logging.warning("HTTP %s", message[:400])

    def _html_with_nonce(self, html: str) -> tuple[str, str]:
        nonce = base64.b64encode(secrets.token_bytes(18)).decode("ascii")
        def add_nonce(match):
            tag, attributes = match.group(1), match.group(2)
            if re.search(r"\bnonce\s*=", attributes, flags=re.I):
                return match.group(0)
            if tag.lower() == "script" and re.search(r"\bsrc\s*=", attributes, flags=re.I):
                return match.group(0)
            return f'<{tag}{attributes} nonce="{nonce}">'
        html = re.sub(r"<(script|style)(\b[^>]*)>", add_nonce, html, flags=re.I)
        policy = ("default-src 'self'; base-uri 'none'; object-src 'none'; frame-ancestors 'none'; "
                  "form-action 'self'; connect-src 'self'; img-src 'self' data:; "
                  f"script-src 'self' 'nonce-{nonce}'; script-src-attr 'none'; "
                  f"style-src 'self' 'nonce-{nonce}'; style-src-attr 'none'")
        return html, policy

    def _send(self, status: int, payload: bytes, content_type: str, extra: dict | None = None):
        self.send_response(status); self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        cache_control = next((value for key, value in (extra or {}).items() if key.lower() == "cache-control"), "no-store")
        self.send_header("Cache-Control", cache_control)
        self.send_header("X-Content-Type-Options", "nosniff"); self.send_header("Referrer-Policy", "no-referrer"); self.send_header("Cross-Origin-Resource-Policy", "same-origin"); self.send_header("X-Frame-Options", "DENY")
        csp_value = next((value for key, value in (extra or {}).items() if key.lower() == "content-security-policy"), DEFAULT_CSP)
        self.send_header("Content-Security-Policy", csp_value)
        if extra:
            for key, value in extra.items():
                if key.lower() not in ("content-security-policy", "cache-control"): self.send_header(key, value)
        self.end_headers(); self.wfile.write(payload)

    def _json(self, status: int, obj: dict):
        self._send(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _authorized(self) -> bool:
        if self.client_address[0] not in ("127.0.0.1", "::1"): return False
        host = self.headers.get("Host", "")
        if host not in (f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}", f"[::1]:{self.server.server_port}"): return False
        origin = self.headers.get("Origin")
        if origin and origin not in (f"http://127.0.0.1:{self.server.server_port}", f"http://localhost:{self.server.server_port}"): return False
        # Fetch Metadata provides an additional browser CSRF boundary. Older clients
        # may omit the header; when present, API requests must be same-origin.
        fetch_site = self.headers.get("Sec-Fetch-Site", "")
        if fetch_site and fetch_site != "same-origin": return False
        return secrets.compare_digest(self.headers.get("X-DevConsole-Token", ""), TOKEN)

    def _body_json(self, limit: int = MAX_BODY) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > limit: raise ValueError("Request is empty or too large.")
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        if not isinstance(payload, dict): raise ValueError("Invalid request object.")
        return payload

    def _requested_profile_slug(self) -> str | None:
        values = parse_qs(urlparse(self.path).query, keep_blank_values=True).get("profile", [])
        if len(values) > 1:
            raise ValueError("Choose exactly one project profile.")
        if not values or not values[0]:
            return None
        slug = values[0]
        if not PROFILE_SLUG_RE.fullmatch(slug):
            raise ValueError("The selected project profile is invalid.")
        return slug


    def _new_job(self, action, label, context=None, lock_scope="global", lock_key=""):
        job_id = str(uuid.uuid4())
        log_dir = self.server.state_root / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.server.state_root, 0o700)
        os.chmod(log_dir, 0o700)
        job = {
            "id": job_id, "action": action, "label": label, "status": "queued",
            "started_at": now_iso(), "finished_at": None, "exit_code": None,
            "log_file": str(log_dir / f"dashboard-{job_id}.log"),
            "output": deque(maxlen=MAX_OUTPUT_LINES), "output_bytes": 0,
            "output_truncated": False, "log_truncated": False,
            "current_task": "Queued", "last_output_at": now_iso(),
            "cancel_requested": False, "process": None, "runner_pid": None,
            "runner_state_file": "", "server_pid": os.getpid(),
            "remote_run_id": None, "remote_run_url": None,
            "context": _safe_job_context(context or {}),
            "artifacts": [], "lock_scope": lock_scope, "lock_key": lock_key,
            "queue_order": time.time_ns(), "queue_reason": "", "blocked_by_label": "",
        }
        with JOBS_LOCK:
            JOBS[job_id] = job
            _trim_job_history_locked()
        return job

    @staticmethod
    def _scope_conflicts(requested_scope, requested_slug, requested_key,
                         existing_scope, existing_slug, existing_key):
        if requested_scope == "global" or existing_scope == "global":
            return True
        if requested_scope == "project" and existing_scope == "project":
            return bool(requested_slug and requested_slug == existing_slug)
        if requested_scope == "independent" and existing_scope == "independent":
            return bool(requested_key and requested_key == existing_key)
        return False

    def _job_blocker_locked(self, lock_scope, lock_key, profile_slug, queue_order, exclude_job_id=""):
        """Find the earliest conflicting job. Caller must hold JOBS_LOCK."""
        active = []
        for item in JOBS.values():
            if item.get("id") == exclude_job_id or item.get("status") not in ("queued", "running"):
                continue
            # Running jobs own their locks; earlier queued jobs hold queue priority.
            if item.get("status") == "queued" and int(item.get("queue_order", 0) or 0) >= queue_order:
                continue
            active.append(item)
        active.sort(key=lambda item: int(item.get("queue_order", 0) or 0))
        for item in active:
            item_context = _safe_job_context(item.get("context", {}))
            if self._scope_conflicts(
                lock_scope, profile_slug, lock_key,
                _job_lock_scope(item), item_context.get("profile_slug", ""), _job_lock_key(item),
            ):
                return item
        if lock_scope == "project":
            occupied = [item for item in active if _job_lock_scope(item) == "project"]
            limit = _read_max_concurrent_project_jobs(self.server.state_root)
            if len(occupied) >= limit:
                return {
                    "id": "", "label": f"Parallel project-job limit ({limit})",
                    "status": "running", "action": "project-capacity", "lock_scope": "capacity",
                }
        return None

    @staticmethod
    def _busy_message(blocker, requested_scope, profile_slug):
        label = str(blocker.get("label") or blocker.get("action") or "Another operation")
        status = str(blocker.get("status") or "active")
        if blocker.get("action") == "project-capacity":
            return f"{label} is currently full. Queue this project operation or wait for a slot to open."
        if _job_lock_scope(blocker) == "global":
            return f"{label} is {status}. It needs exclusive access to shared Termux resources."
        if requested_scope == "project":
            return f"{label} is {status} for this project. Only one active operation per project is allowed."
        if requested_scope == "independent":
            return f"{label} is {status}. Another operation of this type is already in progress."
        return f"{label} is {status}. This operation needs all project jobs to finish first."

    @staticmethod
    def _public_blocker(blocker):
        if not blocker:
            return {}
        scope = blocker.get("lock_scope")
        if scope not in ("global", "project", "independent", "capacity"):
            scope = _job_lock_scope(blocker)
        return {
            "id": str(blocker.get("id") or ""),
            "label": str(blocker.get("label") or blocker.get("action") or "Another operation")[:160],
            "status": str(blocker.get("status") or "active"),
            "scope": scope,
        }

    def _dispatch_job(self, job_id, target, args):
        """Wait for the scoped lock/worker slot, then run the admitted operation."""
        last_reason = ""
        while True:
            admitted = cancelled = changed = False
            with JOB_START_LOCK:
                with JOBS_LOCK:
                    job = JOBS.get(job_id)
                    if not job or job.get("status") not in ("queued", "running"):
                        return
                    if job.get("cancel_requested"):
                        cancelled = True
                    else:
                        context = _safe_job_context(job.get("context", {}))
                        scope = _job_lock_scope(job)
                        blocker = self._job_blocker_locked(
                            scope, _job_lock_key(job), context.get("profile_slug", ""),
                            int(job.get("queue_order", 0) or 0), exclude_job_id=job_id,
                        )
                        if blocker is None:
                            job["status"] = "running"
                            job["current_task"] = "Starting operation…"
                            job["queue_reason"] = ""
                            job["blocked_by_label"] = ""
                            admitted = changed = True
                        else:
                            reason = self._busy_message(blocker, scope, context.get("profile_slug", ""))
                            if reason != last_reason:
                                job["current_task"] = "Waiting for: " + reason
                                job["queue_reason"] = reason[:240]
                                job["blocked_by_label"] = str(blocker.get("label") or blocker.get("action") or "")[:160]
                                last_reason = reason
                                changed = True
            if cancelled:
                self._finish_job(job_id, 130, "Operation cancelled while waiting in the queue.")
                return
            if changed:
                _persist_job_index(self.server.state_root)
            if admitted:
                try:
                    with JOBS_LOCK:
                        admitted_job = JOBS.get(job_id)
                    if admitted_job and admitted_job.get("action") == "local-build":
                        _snapshot_job_artifacts(admitted_job)
                        _persist_job_index(self.server.state_root)
                    target(job_id, *args)
                except Exception as exc:
                    self._finish_job(job_id, 1, f"DevConsole operation failed: {type(exc).__name__}: {exc}")
                return
            time.sleep(0.25)

    def _start_job(self, action, label, target, args=(), context=None,
                   lock_scope=None, lock_key=None, queue_if_busy=False, allow_duplicate=False):
        safe_context = _safe_job_context(context or {})
        requested_slug = safe_context.get("profile_slug", "")
        if lock_scope is None:
            if action in GLOBAL_JOB_ACTIONS:
                lock_scope = "global"
            elif action in INDEPENDENT_JOB_KEYS:
                lock_scope = "independent"
            elif requested_slug:
                lock_scope = "project"
            else:
                lock_scope = "global"
        if lock_scope not in ("global", "project", "independent"):
            raise ValueError("Invalid DevConsole operation lock scope.")
        if lock_scope == "project" and not requested_slug:
            raise ValueError("A project-scoped operation requires a selected project profile.")
        if lock_key is None:
            lock_key = INDEPENDENT_JOB_KEYS.get(action, "")
        with JOB_START_LOCK:
            # Imports and removals share this registry lock with project admission.
            # If an import is resolving/reusing an existing profile, a build cannot
            # enter that profile in the middle of its settings update (and vice versa).
            registry_guard = PROJECT_REGISTRY_LOCK if lock_scope == "project" else nullcontext()
            with registry_guard:
                with JOBS_LOCK:
                    queued_count = sum(1 for item in JOBS.values() if item.get("status") == "queued")
                    if queued_count >= MAX_QUEUED_JOBS:
                        raise OperationBusyError(
                            f"The DevConsole job queue is full ({MAX_QUEUED_JOBS} waiting jobs). Wait for a slot before submitting more work.",
                            {"action": "queue-capacity", "label": "Job queue capacity", "status": "full", "lock_scope": "capacity"},
                            can_queue=False,
                        )
                    if action in ("local-build", "github-build") and not allow_duplicate:
                        requested = safe_context
                        duplicate = next((item for item in JOBS.values()
                            if item.get("status") in ("queued", "running")
                            and item.get("action") == action
                            and (existing := _safe_job_context(item.get("context", {}))).get("profile_slug") == requested.get("profile_slug")
                            and existing.get("branch") == requested.get("branch")
                            and existing.get("task") == requested.get("task")
                            and existing.get("mode") == requested.get("mode")), None)
                        if duplicate:
                            raise OperationBusyError(
                                "An equivalent build is already queued or running for this project, branch and task.",
                                self._public_blocker(duplicate),
                            )
                job = self._new_job(action, label, safe_context, lock_scope, lock_key or "")
                with JOBS_LOCK:
                    blocker = self._job_blocker_locked(
                        lock_scope, lock_key or "", requested_slug,
                        int(job["queue_order"]), exclude_job_id=job["id"],
                    )
                    if blocker and not queue_if_busy:
                        JOBS.pop(job["id"], None)
                        raise OperationBusyError(
                            self._busy_message(blocker, lock_scope, requested_slug),
                            self._public_blocker(blocker),
                        )
                    if blocker:
                        reason = self._busy_message(blocker, lock_scope, requested_slug)
                        job["current_task"] = "Waiting for: " + reason
                        job["queue_reason"] = reason[:240]
                        job["blocked_by_label"] = str(blocker.get("label") or blocker.get("action") or "")[:160]
                if not _persist_job_index(self.server.state_root):
                    with JOBS_LOCK:
                        JOBS.pop(job["id"], None)
                    raise OSError("Cannot save job history in Termux storage. Check the DevConsole state directory permissions.")
                JOB_EXECUTOR.submit(self._dispatch_job, job["id"], target, args)
                return job["id"]

    @staticmethod
    def _public_job(job: dict, include_output: bool = False) -> dict:
        data = {key: job.get(key) for key in ("id","action","label","status","started_at","finished_at",
               "exit_code","log_file","current_task","last_output_at","cancel_requested","remote_run_id",
               "lock_scope","queue_reason","blocked_by_label")}
        data["remote_run_url"] = _safe_remote_run_url(
            job.get("remote_run_url"), data.get("remote_run_id")
        )
        try:
            started = datetime.fromisoformat(job["started_at"])
            ended_raw = job.get("finished_at")
            ended = datetime.fromisoformat(ended_raw) if ended_raw else datetime.now(timezone.utc)
            data["elapsed_seconds"] = max(0, int((ended - started).total_seconds()))
        except (KeyError, ValueError, TypeError): data["elapsed_seconds"] = 0
        context = job.get("context", {})
        for key in ("profile_slug", "profile_name", "branch", "commit", "mode", "task"):
            data[key] = context.get(key, "")
        data["artifacts"] = job.get("artifacts", [])
        truncation_note = LIVE_OUTPUT_TRUNCATION_MARKER if job.get("output_truncated") else ""
        if include_output: data["output"] = truncation_note + "".join(job.get("output", []))
        else: data["tail"] = truncation_note + "".join(list(job.get("output", []))[-8:])
        return data

    def _append_job_message(self, job_id: str, message: str):
        job = JOBS[job_id]
        with open(job["log_file"], "a", encoding="utf-8") as log: _append_job(job, log, message)

    def _run_stream(self, job_id: str, command: list[str], cwd: str | None = None,
                    env: dict | None = None, input_text: str | None = None) -> int:
        """Run a detached CLI worker and tail its durable log while it runs.

        The runner owns the child stdout pipe and persists its PID/exit state.
        If this HTTP server exits, the runner and Gradle process keep running.
        """
        state_root = self.server.state_root
        runner_dir = state_root / "job-runners"
        runner_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(state_root, 0o700)
        os.chmod(runner_dir, 0o700)
        with JOBS_LOCK:
            job = JOBS[job_id]
            if job["cancel_requested"]:
                return 130
            job["status"] = "running"
            job["current_task"] = command[0] if command else "Starting"
            log_file = Path(job["log_file"])
        runner_state = runner_dir / (job_id + ".json")
        spec_path = runner_dir / ("." + job_id + ".launch.json")
        if runner_dir.is_symlink() or runner_state.is_symlink() or spec_path.is_symlink() or log_file.is_symlink():
            raise OSError("Refusing to use a symlinked DevConsole job-runner path.")
        runner_script = Path(__file__).resolve().parent / "tools" / "job_runner.py"
        if not runner_script.is_file():
            # Repository tests run the source server directly; the Termux
            # installer places the helper under the installed web/tools folder.
            runner_script = Path(__file__).resolve().parent.parent / "tools" / "job_runner.py"
        if not runner_script.is_file() or runner_script.is_symlink():
            raise FileNotFoundError("The detached DevConsole job runner is missing. Update DevConsole and run bash install.sh.")
        launch = {
            "job_id": job_id,
            "command": [str(item) for item in command],
            "cwd": str(Path(cwd or Path.home()).resolve()),
            "state_root": str(state_root.resolve()),
            "state_file": str(runner_state),
            "log_file": str(log_file),
        }
        temporary = spec_path.with_name(spec_path.name + ".tmp")
        try:
            temporary.write_text(json.dumps(launch, ensure_ascii=True, separators=(",", ":")) + "\n",
                                 encoding="utf-8")
            os.chmod(temporary, 0o600)
            os.replace(temporary, spec_path)
            os.chmod(spec_path, 0o600)
        except Exception:
            temporary.unlink(missing_ok=True)
            raise
        _persist_job_index(state_root)
        start_offset = log_file.stat().st_size if log_file.exists() else 0
        runner_output = log_file.open("ab", buffering=0)
        try:
            os.chmod(log_file, 0o600)
            proc = subprocess.Popen(
                [sys.executable, "-u", str(runner_script), "--spec", str(spec_path)],
                cwd=str(Path.home()),
                stdin=subprocess.PIPE if input_text is not None else subprocess.DEVNULL,
                stdout=runner_output,
                stderr=subprocess.STDOUT,
                bufsize=64 * 1024,
                close_fds=True,
                start_new_session=True,
                env=env or os.environ.copy(),
            )
        except Exception:
            runner_output.close()
            spec_path.unlink(missing_ok=True)
            raise
        with JOBS_LOCK:
            job["process"] = proc
            job["runner_pid"] = proc.pid
            job["runner_state_file"] = str(runner_state)
            job["server_pid"] = os.getpid()
        _persist_job_index(state_root)
        if input_text is not None and proc.stdin is not None:
            try:
                proc.stdin.write(input_text.encode("utf-8"))
                proc.stdin.flush()
            except (BrokenPipeError, OSError):
                pass
            finally:
                proc.stdin.close()
                input_text = None

        offset = start_offset
        pending = b""
        try:
            while True:
                try:
                    current_size = log_file.stat().st_size
                except OSError:
                    current_size = offset
                if current_size < offset:
                    # The detached runner may have rolled the bounded log over.
                    offset = 0
                    pending = b""
                chunk = b""
                try:
                    with log_file.open("rb") as stream:
                        stream.seek(offset)
                        chunk = stream.read(64 * 1024)
                except OSError:
                    pass
                if chunk:
                    offset += len(chunk)
                    pending += chunk
                    while b"\n" in pending:
                        line, pending = pending.split(b"\n", 1)
                        _publish_job_output(job, line.decode("utf-8", errors="replace"))
                return_code = proc.poll()
                if return_code is not None:
                    # The runner has exited and closed its log descriptor. Drain
                    # the final bytes before returning to the outer job worker.
                    try:
                        final_size = log_file.stat().st_size
                        if final_size < offset:
                            offset = 0
                        with log_file.open("rb") as stream:
                            stream.seek(offset)
                            tail = stream.read()
                        pending += tail
                    except OSError:
                        pass
                    if pending:
                        _publish_job_output(job, pending.decode("utf-8", errors="replace"))
                        pending = b""
                    break
                time.sleep(0.15)
            code = proc.wait()
            _trim_job_log(job)
        finally:
            runner_output.close()
            spec_path.unlink(missing_ok=True)
            with JOBS_LOCK:
                current = JOBS.get(job_id)
                if current is not None:
                    current["process"] = None
            _persist_job_index(state_root)
        try:
            runner_result = json.loads(runner_state.read_text(encoding="utf-8"))
            if isinstance(runner_result, dict) and isinstance(runner_result.get("exit_code"), int):
                code = int(runner_result["exit_code"])
        except (OSError, UnicodeError, json.JSONDecodeError):
            pass
        return code

    def _run_jdk_install(self, job_id: str, project_dir: str, profile_slug: str) -> int:
        manager = _jdk_manager_path(self.server.config_root)
        if manager is None:
            raise FileNotFoundError(
                "The project JDK manager is missing and could not be restored. "
                "Update the DevConsole source checkout and run bash install.sh once."
            )
        command = [
            sys.executable, str(manager), "install", "--project", project_dir,
        ]
        code = self._run_stream(job_id, command, cwd=str(Path.home()))
        if code:
            return code
        state, values, _ = self._profile_or_error(profile_slug)
        inspection = _inspect_project_jdk(values, state, self.server.config_root)
        if not inspection.get("ok"):
            self._append_job_message(
                job_id,
                "The package installation ended, but the project still has no compatible, healthy JDK: "
                + str(inspection.get("error") or "JDK verification failed."),
            )
            return 1
        selected = inspection["selected"]
        self._append_job_message(
            job_id,
            f"Verified JDK {selected['version']} at {selected['home']}. The project is ready for a local build.",
        )
        return 0

    def _finish_job(self, job_id: str, code: int, error: str = ""):
        with JOBS_LOCK:
            job = JOBS.get(job_id)
        if not job:
            return
        if error:
            with open(job["log_file"], "a", encoding="utf-8") as log:
                _append_job(job, log, error.rstrip())
        with JOBS_LOCK:
            job["exit_code"] = code
            job["finished_at"] = now_iso()
            job["status"] = "cancelled" if job["cancel_requested"] else ("completed" if code == 0 else "failed")
            job["process"] = None
            if job["status"] != "cancelled" and job.get("current_task") in ("Queued", ""):
                job["current_task"] = "Completed" if code == 0 else "Failed"
            completed_local_build = job["status"] == "completed" and job.get("action") == "local-build"
        if completed_local_build:
            artifacts = _collect_job_artifacts(job)
            failed_release_validation = [
                item for item in artifacts
                if item.get("label") in ("Release APK", "Release AAB")
                and item.get("validation_state") not in ("signature_valid", "fully_validated")
            ]
            try:
                _write_artifact_manifest(self.server.state_root, job, artifacts)
            except (OSError, ValueError) as exc:
                artifacts = []
                self._append_job_message(job_id, "Artifact provenance manifest could not be saved; no artifacts were published: " + str(exc))
            with JOBS_LOCK:
                current = JOBS.get(job_id)
                if current is not None:
                    current["artifacts"] = artifacts
                    if failed_release_validation:
                        current["status"] = "failed"
                        current["exit_code"] = 1
                        current["current_task"] = "Release artifact validation failed"
            if failed_release_validation:
                details = "; ".join(
                    item.get("label", "Release artifact") + ": " + item.get("validation_state", "not_verified")
                    for item in failed_release_validation
                )
                self._append_job_message(
                    job_id,
                    "Release build was not accepted because artifact validation was invalid or incomplete. "
                    + details + ". Install the required Android SDK/bundletool validation tools or correct the artifact before distribution."
                )
            if not artifacts:
                self._append_job_message(job_id, "No new APK/AAB output was produced by this job. Existing files from earlier builds were not attached.")
        _persist_job_index(self.server.state_root)

    def _guard_worker(self, job_id: str, worker, *args):
        try: self._finish_job(job_id, worker(job_id, *args))
        except Exception as exc: self._finish_job(job_id, 1, f"DevConsole operation failed: {type(exc).__name__}: {exc}")

    def _profile_or_error(self, profile_slug: str | None = None) -> tuple[dict, dict[str, str], Path]:
        state = _profile_state(self.server.config_root, profile_slug)
        candidate, values = _active_profile(self.server.config_root, profile_slug)
        if not candidate or not state["project_dir"]: raise ValueError("Select a configured project profile first.")
        project = Path(state["project_dir"]).resolve()
        if _run_capture(["git", "-C", str(project), "rev-parse", "--is-inside-work-tree"]).returncode:
            raise ValueError("The configured source checkout is missing or is not a Git repository.")
        return state, values, candidate

    def _run_fetch_branches(self, job_id: str, profile_slug: str | None = None):
        state, values, _ = self._profile_or_error(profile_slug); remote = values.get("REMOTE_NAME", "origin")
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", remote): raise ValueError("The configured Git remote name is invalid.")
        return self._run_stream(job_id, ["git","-C",state["project_dir"],"fetch","--prune","--no-tags",remote,
                                         f"+refs/heads/*:refs/remotes/{remote}/*"], cwd=str(Path.home()))

    @staticmethod
    def _valid_branch(branch: str) -> bool:
        return isinstance(branch, str) and bool(BRANCH_RE.fullmatch(branch)) and not (
            branch.startswith("-") or ".." in branch or branch.endswith("/") or branch.endswith(".")
            or any(part in ("", ".", "..") for part in branch.split("/")))

    def _update_profile_source(self, profile_file: Path, branch: str, root: Path, worktree: Path):
        original = profile_file.read_text(encoding="utf-8")
        updates = {"TARGET_BRANCH": branch, "BUILD_WORKTREE_ROOT": str(root), "BUILD_WORKTREE_DIR": str(worktree),
                   "LAST_SYNC_AT": now_iso(), "LAST_SYNC_BRANCH": branch}
        lines = original.splitlines(); seen = set(); out = []
        for line in lines:
            match = re.match(r"^([A-Z][A-Z0-9_]*)=", line)
            if match and match.group(1) in updates:
                key = match.group(1); out.append(f'{key}="{updates[key]}"'); seen.add(key)
            else: out.append(line)
        for key, value in updates.items():
            if key not in seen: out.append(f'{key}="{value}"')
        tmp = profile_file.with_name(profile_file.name + f".tmp-{uuid.uuid4().hex}")
        tmp.write_text("\n".join(out).rstrip() + "\n", encoding="utf-8")
        os.chmod(tmp, 0o600); os.replace(tmp, profile_file)

    def _run_sync_branch(self, job_id: str, branch: str, profile_slug: str | None = None):
        state, values, profile_file = self._profile_or_error(profile_slug)
        if not self._valid_branch(branch): raise ValueError("The selected branch name is invalid.")
        if _run_capture(["git","check-ref-format","--branch",branch],cwd=state["project_dir"]).returncode:
            raise ValueError("Git rejected this branch name.")
        project = Path(state["project_dir"]).resolve(); remote = values.get("REMOTE_NAME", "origin")
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}",remote): raise ValueError("The configured Git remote name is invalid.")
        remote_ref = f"refs/remotes/{remote}/{branch}"
        local_ref = f"refs/heads/{branch}"
        if _git_output(str(project), "rev-parse", "--verify", remote_ref):
            code = self._run_stream(job_id,["git","-C",str(project),"fetch","--no-tags",remote,
                                           f"+refs/heads/{branch}:{remote_ref}"],cwd=str(Path.home()))
            if code: return code
            target_ref = remote_ref
            source_label = f"{remote}/{branch}"
        elif _git_output(str(project), "rev-parse", "--verify", local_ref):
            # Local-only branches are valid picker choices. Build directly from the
            # local ref; never guess a remote branch or silently substitute main.
            target_ref = local_ref
            source_label = f"local {branch}"
            self._append_job_message(job_id, f"Selected branch {branch} exists only in the local checkout; using its local commit.")
        else:
            raise ValueError("The selected branch no longer exists locally or on the configured remote. Fetch branches and select an available branch.")
        target_sha = _git_output(str(project),"rev-parse","--verify",target_ref)
        if not re.fullmatch(r"[0-9a-f]{40}",target_sha): raise ValueError("Git did not resolve the selected branch to a commit.")
        root_value = state.get("build_worktree_root") or state.get("build_worktree_dir")
        if not root_value: raise ValueError("The profile does not define a separate build worktree path.")
        root = Path(root_value).expanduser().resolve()
        if root == project or _path_is_within(root,project) or _path_is_within(project,root):
            raise ValueError("The build worktree must be separate from and outside the source checkout.")
        slug = re.sub(r"[^A-Za-z0-9_-]+","-",branch).strip("-")[:72] or "branch"
        branch_root = root.parent / (root.name + "-branches")
        candidates = [root,branch_root/slug,branch_root/(slug+"-"+target_sha[:8])]
        chosen = None
        source_common = _git_output(str(project),"rev-parse","--path-format=absolute","--git-common-dir")
        for candidate in candidates:
            if candidate.exists():
                candidate_real=candidate.resolve()
                if candidate_real==project or _path_is_within(candidate_real,project) or _path_is_within(project,candidate_real): continue
                if _run_capture(["git","-C",str(candidate_real),"rev-parse","--git-common-dir"]).returncode: continue
                if source_common!=_git_output(str(candidate_real),"rev-parse","--path-format=absolute","--git-common-dir"): continue
                head=_git_output(str(candidate_real),"rev-parse","HEAD")
                if head==target_sha: chosen=candidate_real; break
                dirty=_git_output(str(candidate_real),"status","--porcelain")
                ancestor=_run_capture(["git","-C",str(candidate_real),"merge-base","--is-ancestor","HEAD",target_sha])
                if not dirty and ancestor.returncode==0:
                    merge_code=self._run_stream(job_id,["git","-C",str(candidate_real),"merge","--ff-only",target_sha],cwd=str(candidate_real))
                    if merge_code==0: chosen=candidate_real; break
            else:
                candidate.parent.mkdir(parents=True,exist_ok=True)
                add_code=self._run_stream(job_id,["git","-C",str(project),"worktree","add","--detach",str(candidate),target_sha],cwd=str(project))
                if add_code==0: chosen=candidate.resolve(); break
        if chosen is None: raise RuntimeError("Could not prepare an isolated worktree. Existing worktree changes were preserved.")
        self._update_profile_source(profile_file,branch,root,chosen)
        self._append_job_message(job_id,f"Prepared {source_label} at {target_sha[:12]} in {chosen}")
        return 0

    def _run_gh_workflow(self, job_id: str, repo: str, workflow: str, branch: str):
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+",repo) or ".." in repo:
            raise ValueError("The configured GitHub repository is invalid.")
        if not WORKFLOW_RE.fullmatch(workflow) or workflow.startswith("-") or ".." in workflow.split("/"):
            raise ValueError("Select a valid GitHub Actions workflow.")

        list_command = [
            "gh", "run", "list", "--repo", repo, "--workflow", workflow,
            "--branch", branch, "--limit", "50",
            "--json", "databaseId,event,headBranch,createdAt,url,displayTitle",
        ]
        previous_run_ids: set[str] = set()
        baseline = _run_capture(list_command, timeout=15)
        if baseline.returncode != 0:
            raise RuntimeError(
                "Could not list existing GitHub Actions runs before dispatch. "
                "Check GitHub CLI authentication and workflow read access; no workflow was dispatched."
            )
        try:
            previous = json.loads(baseline.stdout)
        except json.JSONDecodeError as exc:
            raise RuntimeError(
                "GitHub returned invalid workflow-run data before dispatch; no workflow was dispatched."
            ) from exc
        if not isinstance(previous, list):
            raise RuntimeError(
                "GitHub returned an unexpected workflow-run response before dispatch; no workflow was dispatched."
            )
        previous_run_ids = {
            str(item.get("databaseId")) for item in previous
            if isinstance(item, dict) and str(item.get("databaseId", "")).isdigit()
        }

        dispatch_started_at = datetime.now(timezone.utc).replace(microsecond=0)
        code = self._run_stream(
            job_id,
            ["gh", "workflow", "run", workflow, "--repo", repo, "--ref", branch],
            cwd=str(Path.home()),
        )
        if code:
            return code
        self._append_job_message(job_id, f"GitHub accepted the workflow dispatch for {branch}. Looking up this run…")
        for _ in range(30):
            result = _run_capture(list_command, timeout=15)
            if result.returncode == 0:
                try:
                    runs = json.loads(result.stdout)
                except json.JSONDecodeError:
                    runs = []
                matched = _match_dispatched_workflow_run(
                    runs, previous_run_ids, branch, dispatch_started_at
                )
                if matched:
                    run_id = str(matched["databaseId"])
                    run_url = matched["url"]
                    with JOBS_LOCK:
                        JOBS[job_id]["remote_run_id"] = run_id
                        JOBS[job_id]["remote_run_url"] = run_url
                    _persist_job_index(self.server.state_root)
                    with JOBS_LOCK: cancel_requested=JOBS[job_id]["cancel_requested"]
                    if cancel_requested:
                        cancelled=_run_capture(["gh","run","cancel",run_id,"--repo",repo],timeout=20)
                        self._append_job_message(job_id,f"Cancellation was requested before run discovery completed; GitHub cancellation {'succeeded' if cancelled.returncode==0 else 'was not confirmed'} for run {run_id}.")
                        return 130
                    self._append_job_message(job_id, f"Matching GitHub Actions run {run_id}: {run_url}")
                    return self._run_stream(job_id,["gh","run","watch",run_id,"--exit-status","--repo",repo],cwd=str(Path.home()))
            with JOBS_LOCK: cancel_requested=JOBS[job_id]["cancel_requested"]
            if cancel_requested: self._append_job_message(job_id,"Cancellation requested. Waiting for GitHub to expose the new run ID so Studio can cancel it…")
            time.sleep(2)
        with JOBS_LOCK: cancel_requested=JOBS[job_id]["cancel_requested"]
        if cancel_requested:
            self._append_job_message(job_id,"Cancellation was requested, but GitHub did not expose the matching run within 60 seconds. The remote workflow may still be running; cancel it manually from Actions.")
            return 130
        self._append_job_message(job_id,"GitHub accepted the dispatch, but Studio could not identify a new matching workflow_dispatch run. Build success is unconfirmed; open the workflow page and verify the run manually.")
        return 2

    def do_GET(self):
        path=urlparse(self.path).path
        if path=="/api/health":
            with JOBS_LOCK:
                active_jobs = sum(1 for job in JOBS.values()
                                  if job.get("status") == "running" and _job_lock_scope(job) == "project")
            self._json(200, {
                "ok": True, "app": "DevConsole Studio", "api_version": 3,
                "capabilities": ["project_profile_removal", "configurable_project_concurrency",
                                 "encrypted_termux_backup_restore",
                                  "local_backup_management", "project_aware_jdk",
                                 "jdk_manager_self_repair", "termux_jdk_auto_install",
                                 "shared_storage_backup_locations", "portable_studio_preferences",
                                 "measurable_backup_restore_progress", "remembered_local_signing_credentials",
                                 "operation_scoped_locking", "branch_revision_preflight",
                                 "queued_job_admission", "client_diagnostics", "diagnostics_bundle", "server_supervision_diagnostics",
                                 "detached_job_runner", "detached_gradle_process_tracking",
                                 "safe_server_auto_recovery", "android_memory_pressure_diagnostics",
                                 "prebuild_validation"] + (["on_demand_thread_dump"] if THREAD_DUMP_SIGNAL_READY else []),
                "active_project_jobs": active_jobs,
            }); return
        if path=="/":
            # The dashboard is loopback-only; allow normal browser entry points to load it.
            # API mutations retain their own token and same-origin Fetch Metadata checks.
            try: html=HTML_PATH.read_text(encoding="utf-8").replace("__DEVCONSOLE_TOKEN__",TOKEN)
            except OSError: self._json(500,{"error":"Dashboard assets are missing. Run install.sh again."}); return
            html,csp_value=self._html_with_nonce(html)
            self._send(200,html.encode("utf-8"),"text/html; charset=utf-8",{"Content-Security-Policy":csp_value,"Cache-Control":"no-store"}); return
        if path=="/studio.css":
            try: payload=CSS_PATH.read_bytes()
            except OSError: self._json(404,{"error":"Studio stylesheet is missing. Run install.sh again."}); return
            self._send(200,payload,"text/css; charset=utf-8",{"Cache-Control":"no-cache"}); return
        if path=="/studio.js":
            try: payload=SCRIPT_PATH.read_bytes()
            except OSError: self._json(404,{"error":"Studio dashboard runtime is missing. Run install.sh again."}); return
            self._send(200,payload,"application/javascript; charset=utf-8",{"Cache-Control":"no-cache"}); return
        if path=="/manifest.webmanifest":
            try: payload=MANIFEST_PATH.read_bytes()
            except OSError: self._json(404,{"error":"App manifest is missing. Run install.sh again."}); return
            self._send(200,payload,"application/manifest+json; charset=utf-8",{"Cache-Control":"no-cache"}); return
        if path=="/app-icon.svg":
            try: payload=APP_ICON_PATH.read_bytes()
            except OSError: self._json(404,{"error":"App icon is missing. Run install.sh again."}); return
            self._send(200,payload,"image/svg+xml; charset=utf-8",{"Cache-Control":"public, max-age=86400"}); return
        if path=="/offline.html":
            try: html=OFFLINE_HTML_PATH.read_text(encoding="utf-8")
            except OSError: self._json(404,{"error":"Offline help page is missing. Run install.sh again."}); return
            html,csp_value=self._html_with_nonce(html)
            self._send(200,html.encode("utf-8"),"text/html; charset=utf-8",{"Cache-Control":"no-cache","Content-Security-Policy":csp_value}); return
        if path=="/sw.js":
            try: payload=SERVICE_WORKER_PATH.read_bytes()
            except OSError: self._json(404,{"error":"Offline service worker is missing. Run install.sh again."}); return
            self._send(200,payload,"application/javascript; charset=utf-8",
                       {"Cache-Control":"no-cache","Service-Worker-Allowed":"/"}); return
        if path.startswith("/api/") and not self._authorized():
            self._json(403,{"error":"Local dashboard authorization failed. Reopen it from Termux."}); return
        if path == "/api/studio-preferences":
            preference_path = self.server.config_root / "studio-preferences.json"
            try:
                if preference_path.is_symlink() or not preference_path.is_file():
                    self._json(200, {"preferences": None}); return
                raw_preferences = json.loads(preference_path.read_text(encoding="utf-8"))
                if not isinstance(raw_preferences, dict) or raw_preferences.get("version") != 1:
                    self._json(200, {"preferences": None}); return
                theme = raw_preferences.get("theme", "system")
                selected = raw_preferences.get("selected_project", "")
                backup_location = raw_preferences.get("backup_location", "")
                if (
                    theme not in ("light", "dark", "system")
                    or (selected and not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,47}", str(selected)))
                    or not isinstance(backup_location, str)
                    or len(backup_location) > 2048
                    or any(ord(char) < 32 for char in backup_location)
                ):
                    self._json(200, {"preferences": None}); return
                branches = raw_preferences.get("branches", {})
                builds = raw_preferences.get("build_tasks", {})
                if not isinstance(branches, dict) or not isinstance(builds, dict):
                    self._json(200, {"preferences": None}); return
                safe_branches = {
                    slug: branch for slug, branch in list(branches.items())[:40]
                    if isinstance(slug, str) and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,47}", slug)
                    and isinstance(branch, str) and len(branch) <= 255
                }
                safe_builds = {
                    slug: task for slug, task in list(builds.items())[:40]
                    if isinstance(slug, str) and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,47}", slug)
                    and task in ("build", "release")
                }
                navigation = raw_preferences.get("navigation", {})
                step = navigation.get("step", 1) if isinstance(navigation, dict) else 1
                if not isinstance(step, int) or isinstance(step, bool) or step not in (1, 2, 3, 4, 5):
                    step = 1
                utility_view = navigation.get("utilityView", "") if isinstance(navigation, dict) else ""
                if isinstance(navigation, dict) and navigation.get("view") == "tools" and utility_view in (
                    "utilityHome", "guideView", "deviceChecksView", "historyView", "advancedView", "backupView"
                ):
                    safe_navigation = {"view": "tools", "utilityView": utility_view, "step": step}
                else:
                    safe_navigation = {"view": "workflow", "step": step}
                self._json(200, {"preferences": {
                    "version": 1, "theme": theme, "selected_project": selected,
                    "backup_location": backup_location,
                    "branches": safe_branches, "build_tasks": safe_builds,
                    "navigation": safe_navigation,
                }})
            except (OSError, UnicodeError, json.JSONDecodeError):
                self._json(200, {"preferences": None})
            return
        if path == "/api/trust":
            try:
                profile_slug = self._requested_profile_slug()
                state, values, _ = self._profile_or_error(profile_slug)
                trust = project_trust_status(
                    self.server.config_root, state["slug"], values.get("GITHUB_REPO") or state["project_dir"],
                    values.get("TARGET_BRANCH", "main"), state.get("build_head", ""), state["build_dir"],
                )
                self._json(200, trust)
            except (ValueError, OSError) as exc:
                self._json(400, {"error": str(exc)})
            return
        if path == "/api/diagnostics":
            if parse_qs(urlparse(self.path).query).get("preview") == ["1"]:
                self._send_diagnostics_preview()
            else:
                self._send_diagnostics_bundle()
            return
        try:
            profile_slug = self._requested_profile_slug()
        except ValueError as exc:
            self._json(400, {"error": str(exc)}); return
        if path=="/api/backups":
            try:
                query = parse_qs(urlparse(self.path).query, keep_blank_values=True)
                requested = query.get("path", [""])
                if len(requested) != 1:
                    raise ValueError("Choose exactly one backup folder.")
                self._json(200, _list_backup_snapshots(requested[0]))
            except FileNotFoundError as exc:
                self._json(404, {"error": str(exc)})
            except PermissionError as exc:
                self._json(403, {"error": str(exc)})
            except (ValueError, OSError, RuntimeError) as exc:
                self._json(400, {"error": str(exc)})
            return
        if path=="/api/backup/locations":
            try:
                query = parse_qs(urlparse(self.path).query, keep_blank_values=True)
                requested = query.get("path", [""])
                if len(requested) != 1:
                    raise ValueError("Choose exactly one shared-storage folder.")
                self._json(200, _backup_shared_directory(requested[0]))
            except FileNotFoundError as exc:
                self._json(404, {"error": str(exc)})
            except PermissionError as exc:
                self._json(403, {"error": str(exc)})
            except (ValueError, OSError) as exc:
                self._json(400, {"error": str(exc)})
            return
        if path=="/api/settings":
            self._json(200, _concurrency_settings_payload(self.server.state_root)); return
        if path=="/api/state":
            state = _profile_state(self.server.config_root, profile_slug)
            if profile_slug and not state["slug"]:
                self._json(404, {"error": "The selected project profile no longer exists."}); return
            state["remembered_signing_credentials"] = bool(state.get("slug")) and _has_signing_credentials(self.server.state_root, state["slug"])
            self._json(200,{"profile":state,"port":self.server.server_port}); return
        if path=="/api/jdk":
            try:
                state, values, _ = self._profile_or_error(profile_slug)
                self._json(200, _inspect_project_jdk(values, state, self.server.config_root))
            except FileNotFoundError as exc: self._json(503, {"error":str(exc)})
            except (ValueError, RuntimeError, OSError) as exc: self._json(400, {"error":str(exc)})
            return
        if path=="/api/github/repositories":
            try: self._json(200,{"repositories":list_repositories()})
            except GitHubImportError as exc: self._json(400,{"error":str(exc)})
            return
        if path=="/api/device-readiness":
            self._json(200,_device_readiness()); return
        if path=="/api/update-branches":
            try: self._json(200,{"ok":True,**list_source_branches(self.server.config_root/"install-state")})
            except UpdateError as exc: self._json(200,{"ok":False,"error":str(exc)})
            return
        if path=="/api/update-check":
            try:
                query=parse_qs(urlparse(self.path).query,keep_blank_values=True)
                requested=query.get("branch",[])
                if len(requested)>1: raise UpdateError("Choose exactly one DevConsole source branch.")
                selected_branch=requested[0] if requested else None
                self._json(200,{"ok":True,**check_for_updates(self.server.config_root/"install-state",selected_branch)})
            except UpdateError as exc: self._json(200,{"ok":False,"error":str(exc)})
            return
        if path=="/api/branches":
            try:
                state,values,_=self._profile_or_error(profile_slug); project=state["project_dir"]; remote=values.get("REMOTE_NAME","origin"); prefix=remote+"/"
                local={}; remote_branches={}
                for ref in ("refs/heads",f"refs/remotes/{remote}"):
                    result=_run_capture(["git","-C",project,"for-each-ref","--format=%(refname:short)%09%(objectname)%09%(committerdate:unix)%09%(upstream:track)",ref])
                    if result.returncode: continue
                    for line in result.stdout.splitlines():
                        name,_,details=line.partition("\t")
                        sha,_,metadata=details.partition("\t")
                        timestamp_raw,_,upstream_track=metadata.partition("\t")
                        if not name or name.endswith("/HEAD"): continue
                        try: last_commit_at=int(timestamp_raw)
                        except ValueError: last_commit_at=0
                        branch_info={"sha":sha,"last_commit_at":last_commit_at}
                        if ref=="refs/heads":
                            # Keep genuine local-only branches, but hide a local branch whose
                            # configured upstream was deleted from the selected remote.
                            if upstream_track.strip()=="[gone]": continue
                            local[name]=branch_info
                        elif name.startswith(prefix): remote_branches[name[len(prefix):]]=branch_info
                items=[]
                for name in set(local)|set(remote_branches):
                    branch_info=remote_branches.get(name) or local.get(name,{})
                    items.append({"name":name,"local":name in local,"remote":name in remote_branches,
                                  "sha":branch_info.get("sha",""),"last_commit_at":branch_info.get("last_commit_at",0),
                                  "source":"remote" if name in remote_branches else "local","selected":name==state["branch"]})
                items.sort(key=lambda item:(-item["last_commit_at"],item["name"].casefold()))
                self._json(200,{"branches":items,"current_branch":state["branch"],"source_branch":state["source_branch"],
                                "source_sha":state["source_head"],"build_sha":state["build_head"],"remote":remote})
            except (ValueError,OSError) as exc: self._json(400,{"error":str(exc)})
            return
        if path=="/api/workflows":
            try:
                state,values,_=self._profile_or_error(profile_slug); repo=values.get("GITHUB_REPO","")
                if not repo: self._json(200,{"available":False,"workflows":[],"error":"Set GITHUB_REPO in this project profile."}); return
                result=_run_capture(["gh","workflow","list","--repo",repo,"--json","name,path,state"],timeout=20)
                if result.returncode:
                    self._json(200,{"available":False,"workflows":[],"error":result.stderr.strip() or "GitHub CLI is not installed or authenticated."}); return
                workflows=json.loads(result.stdout)
                self._json(200,{"available":True,"workflows":[{"name":item.get("name",item.get("path","Workflow")),
                    "path":item.get("path",""),"state":item.get("state","")} for item in workflows if item.get("path")]})
            except (ValueError,OSError,json.JSONDecodeError) as exc: self._json(200,{"available":False,"workflows":[],"error":str(exc)})
            return
        if path=="/api/history":
            _refresh_restored_runner_jobs(self.server.state_root)
            # Recent Builds is intentionally global across every project. The client
            # appends its selected profile to API requests, but this history endpoint
            # must ignore it; the 60-build retention limit is global as well.
            with JOBS_LOCK:
                builds = [job for job in JOBS.values() if job.get("action") in ("local-build", "github-build")]
                jobs = [self._public_job(job) for job in builds[-MAX_HISTORY_BUILDS:]][::-1]
            self._json(200, {"jobs": jobs, "retained": len(jobs)}); return
        if path=="/api/jobs":
            _refresh_restored_runner_jobs(self.server.state_root)
            with JOBS_LOCK:
                visible = list(JOBS.values())
                if profile_slug:
                    visible = [job for job in visible
                               if _safe_job_context(job.get("context", {})).get("profile_slug") == profile_slug]
                jobs=[self._public_job(job) for job in visible[-MAX_HISTORY_JOBS:]]
            self._json(200,{"jobs":jobs}); return
        artifact_match = re.fullmatch(r"/api/history/([a-f0-9-]{36})/artifacts/([0-5])", path)
        if artifact_match:
            with JOBS_LOCK:
                job = JOBS.get(artifact_match.group(1))
                if not job or job.get("action") != "local-build" or job.get("status") != "completed":
                    self._json(404, {"error": "Build artifact not found."}); return
                context = _safe_job_context(job.get("context", {}))
                artifacts = job.get("artifacts", [])
                artifact_index = int(artifact_match.group(2))
                if not isinstance(artifacts, list) or artifact_index >= len(artifacts):
                    self._json(404, {"error": "Build artifact not found."}); return
                selected = artifacts[artifact_index]
                validation_state = selected.get("validation_state", "not_verified")
                allowed_validation = ("signature_valid", "fully_validated") if selected.get("label") in ("Release APK", "Release AAB") else ("structurally_valid", "signature_valid", "fully_validated")
                if validation_state not in allowed_validation:
                    self._json(409, {
                        "error": "This artifact is not downloadable because its validation is " + str(validation_state) + ". Review the validation report and install the missing tools or rebuild."
                    }); return
            try:
                root = Path(context.get("build_dir", "")).resolve()
                relative = selected.get("relative_path", "")
                candidate = Path(relative)
                if not relative or candidate.is_absolute() or ".." in candidate.parts:
                    self._json(404, {"error": "Build artifact path is invalid."}); return
                artifact_path = (root / candidate).resolve()
                if not _path_is_within(artifact_path, root) or not artifact_path.is_file():
                    self._json(404, {"error": "Build artifact is no longer available."}); return
                size = artifact_path.stat().st_size
                expected_sha256 = selected.get("sha256", "")
                if not re.fullmatch(r"[0-9a-f]{64}", expected_sha256):
                    self._json(409, {"error": "This historical artifact has no verified provenance record."}); return
                if _sha256_file(artifact_path) != expected_sha256:
                    self._json(409, {"error": "The artifact changed after this build. It will not be downloaded as the historical job output."}); return
                if size > 256 * 1024 * 1024:
                    self._json(413, {"error": "Artifact exceeds the 256 MB download limit."}); return
                payload = artifact_path.read_bytes()
                safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", artifact_path.name)[:180] or "devconsole-artifact.apk"
                self._send(200, payload, "application/octet-stream",
                           {"Content-Disposition": f'attachment; filename="{safe_name}"'})
            except OSError:
                self._json(404, {"error": "Could not read the saved build artifact."})
            return
        match=re.fullmatch(r"/api/jobs/([a-f0-9-]{36})(/log)?",path)
        if match:
            _refresh_restored_runner_job(self.server.state_root, match.group(1))
            with JOBS_LOCK:
                job=JOBS.get(match.group(1))
                if not job: self._json(404,{"error":"Job not found"}); return
                log_file=Path(job["log_file"]); public=self._public_job(job,include_output=True)
            if match.group(2)=="/log":
                try: payload=log_file.read_bytes()
                except OSError: payload=(public.get("output") or "").encode("utf-8")
                if len(payload) > MAX_RETURNED_LOG_BYTES:
                    payload = LOG_DOWNLOAD_TRUNCATION_MARKER.encode("utf-8") + payload[-MAX_RETURNED_LOG_BYTES:]
                self._send(200,payload,"text/plain; charset=utf-8",
                           {"Content-Disposition":'attachment; filename="devconsole-build.log"'})
            else: self._json(200,{"job":public})
            return
        self._json(404,{"error":"Not found"})

    def _diagnostics_inventory(self):
        """Return a bounded, path-free inventory shared by preview and export."""
        log_dir = self.server.state_root / "logs"
        if log_dir.is_symlink():
            raise OSError("Refusing to read diagnostics through a symlinked log directory.")
        log_dir.mkdir(parents=True, exist_ok=True)
        priority = ["dashboard-lifecycle.log", "dashboard-lifecycle-previous.log", "dashboard-supervisor.log", "dashboard-faults.log", "dashboard-server.log", "dashboard-runtime.log", "dashboard-client.log"]
        candidates = []
        seen = set()
        for name in priority:
            candidate = log_dir / name
            if candidate.is_file() and not candidate.is_symlink():
                candidates.append(candidate)
                seen.add(candidate.name)
        try:
            others = sorted(
                (path for path in log_dir.glob("*.log")
                 if path.name not in seen and path.is_file() and not path.is_symlink()),
                key=lambda path: path.stat().st_mtime,
                reverse=True,
            )
        except OSError:
            others = []
        candidates.extend(others[:max(0, MAX_DIAGNOSTIC_FILES - len(candidates))])
        index_path = self.server.state_root / "job-history.json"
        history_available = index_path.is_file() and not index_path.is_symlink()
        return log_dir, candidates[:MAX_DIAGNOSTIC_FILES], index_path, history_available

    def _send_diagnostics_preview(self):
        """Show which local data classes will be included before export."""
        _log_dir, candidates, _index_path, history_available = self._diagnostics_inventory()
        with JOBS_LOCK:
            job_count = min(len(JOBS), MAX_HISTORY_JOBS)
        files = []
        for candidate in candidates:
            try:
                files.append({
                    "name": candidate.name,
                    "included_tail_bytes_max": MAX_DIAGNOSTIC_FILE_BYTES,
                    "current_size_bytes": candidate.stat().st_size,
                })
            except OSError:
                continue
        self._json(200, {
            "preview": True,
            "job_count": job_count,
            "logs": files,
            "history_included": history_available,
            "history_max_bytes": MAX_HISTORY_INDEX_BYTES if history_available else 0,
            "redactions": [
                "Password/passphrase/token/API-key/authorization values",
                "Bearer/basic credentials and common provider token formats",
                "URL userinfo, signed URL query credentials and private-key blocks",
                "GitHub repository URLs and common private local path prefixes",
            ],
            "note": "The preview lists files and limits; export content is redacted automatically. Inspect the bundle before sharing it.",
        })

    def _send_diagnostics_bundle(self):
        """Download a bounded diagnostics bundle with explicit user-selected data classes."""
        _log_dir, candidates, index_path, history_available = self._diagnostics_inventory()
        options = parse_qs(urlparse(self.path).query)
        include_logs = options.get("logs", ["1"])[0] == "1"
        include_history = options.get("history", ["1"])[0] == "1"
        include_repository_metadata = options.get("repo", ["1"])[0] == "1"
        with JOBS_LOCK:
            jobs = list(JOBS.values())
            job_summary = [{
                "id": str(job.get("id", "")),
                "action": str(job.get("action", ""))[:64],
                "label": _redact_diagnostic_text(str(job.get("label", ""))[:160]),
                "status": str(job.get("status", ""))[:32],
                "started_at": job.get("started_at"),
                "finished_at": job.get("finished_at"),
                "current_task": _redact_diagnostic_text(str(job.get("current_task", ""))[:160]),
            } for job in jobs[-MAX_HISTORY_JOBS:]]
        metadata = {
            "app": "Android Termux DevConsole Studio",
            "api_version": 3,
            "generated_at": now_iso(),
            "export_options": {
                "logs": include_logs,
                "history": include_history and history_available,
                "repository_metadata": include_repository_metadata,
            },
            "python": sys.version.split()[0],
            "platform": _redact_diagnostic_text(platform.platform()),
            "uptime_seconds": max(0, int(time.time() - getattr(self.server, "started_at", time.time()))),
            "jobs": job_summary,
            "notes": [
                "Sensitive values, private-key blocks, URL userinfo, GitHub repository URLs and common local path prefixes are redacted.",
                "The export is local and user-triggered; inspect it before sharing.",
                "Each included log is limited to its most recent 512 KiB and redacted before packaging.",
            ],
        }
        supervisor_state_path = self.server.state_root / "dashboard-supervisor-state.json"
        if supervisor_state_path.is_file() and not supervisor_state_path.is_symlink():
            try:
                supervisor_state = json.loads(supervisor_state_path.read_text(encoding="utf-8"))
                if isinstance(supervisor_state, dict):
                    metadata["server_supervision"] = _redact_diagnostic_json(supervisor_state)
            except (OSError, UnicodeError, json.JSONDecodeError):
                metadata["server_supervision"] = {"available": False}
        runner_states = []
        runner_dir = self.server.state_root / "job-runners"
        if runner_dir.is_dir() and not runner_dir.is_symlink():
            try:
                runner_paths = sorted(
                    (path for path in runner_dir.glob("*.json")
                     if not path.name.startswith(".")
                     and path.is_file() and not path.is_symlink() and path.stat().st_size <= 64 * 1024),
                    key=lambda path: path.stat().st_mtime,
                    reverse=True,
                )[:MAX_HISTORY_BUILDS]
                for runner_path in runner_paths:
                    try:
                        runner_state = json.loads(runner_path.read_text(encoding="utf-8"))
                        if isinstance(runner_state, dict):
                            runner_states.append(_redact_diagnostic_json(runner_state))
                    except (OSError, UnicodeError, json.JSONDecodeError):
                        continue
            except OSError:
                pass
        metadata["job_runner_states"] = runner_states
        payload = io.BytesIO()
        with zipfile.ZipFile(payload, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("diagnostics.json", json.dumps(metadata, ensure_ascii=False, indent=2) + "\n")
            if include_history and history_available:
                try:
                    raw_history = index_path.read_bytes()[-MAX_HISTORY_INDEX_BYTES:]
                    try:
                        history = json.loads(raw_history.decode("utf-8"))
                        if not include_repository_metadata:
                            history = _without_diagnostic_repository_metadata(history)
                        sanitized_history = json.dumps(
                            _redact_diagnostic_json(history), ensure_ascii=False, indent=2
                        ) + "\n"
                    except (UnicodeError, json.JSONDecodeError):
                        sanitized_history = _redact_diagnostic_text(raw_history.decode("utf-8", errors="replace"))
                    archive.writestr("job-history.json", sanitized_history)
                except OSError:
                    pass
            if runner_states:
                archive.writestr(
                    "job-runners/index.json",
                    json.dumps(runner_states, ensure_ascii=False, indent=2) + "\n",
                )
            if include_logs:
                for candidate in candidates:
                    try:
                        with candidate.open("rb") as stream:
                            stream.seek(0, os.SEEK_END)
                            size = stream.tell()
                            stream.seek(max(0, size - MAX_DIAGNOSTIC_FILE_BYTES))
                            content = stream.read(MAX_DIAGNOSTIC_FILE_BYTES)
                        text = content.decode("utf-8", errors="replace")
                        archive.writestr("logs/" + candidate.name, _redact_diagnostic_text(text))
                    except OSError:
                        continue
        self._send(
            200, payload.getvalue(), "application/zip",
            {"Content-Disposition": 'attachment; filename="devconsole-diagnostics-redacted.zip"'},
        )

    def do_POST(self):
        path=urlparse(self.path).path
        if not self._authorized(): self._json(403,{"error":"Local dashboard authorization failed. Reload the page."}); return
        if path == "/api/signing-credentials/forget":
            try:
                payload = self._body_json(4096)
                if payload != {}:
                    raise ValueError("This action does not accept input values.")
                profile_slug = self._requested_profile_slug()
                state, _values, _profile_path = self._profile_or_error(profile_slug)
                slug = state["slug"]
                with JOB_START_LOCK:
                    with JOBS_LOCK:
                        active_release = next((
                            job for job in JOBS.values()
                            if job.get("action") == "local-build"
                            and job.get("status") in ("queued", "running")
                            and _safe_job_context(job.get("context", {})).get("profile_slug") == slug
                            and _safe_job_context(job.get("context", {})).get("task") == "release"
                        ), None)
                    if active_release:
                        raise OperationBusyError("A local Release build is active. Forget saved signing passwords after it finishes.")
                    removed = _delete_signing_credentials(self.server.state_root, slug)
                self._json(200, {"removed": removed})
            except OperationBusyError as exc:
                self._json(409, {"error": str(exc)})
            except (ValueError, OSError) as exc:
                self._json(400, {"error": str(exc)})
            return
        if path == "/api/backup/delete":
            try:
                payload = self._body_json(4096)
                folder = payload.get("folder", "")
                name = payload.get("name", "")
                if not isinstance(folder, str) or not isinstance(name, str):
                    raise ValueError("Invalid backup selection.")
                with JOBS_LOCK:
                    active_backup = any(
                        job.get("action") in ("backup-local", "backup-github", "restore-local", "restore-github")
                        and job.get("status") in ("queued", "running")
                        for job in JOBS.values()
                    )
                    if active_backup:
                        self._json(409, {"error": "Wait for the current backup or restore to finish before deleting a snapshot."})
                        return
                    deleted = _delete_backup_snapshot(folder, name)
                self._json(200, {"ok": True, **deleted})
            except FileNotFoundError as exc:
                self._json(404, {"error": str(exc)})
            except PermissionError as exc:
                self._json(403, {"error": str(exc)})
            except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                self._json(400, {"error": str(exc)})
            except OSError as exc:
                self._json(500, {"error": "Could not delete the backup: " + str(exc)})
            return
        if path == "/api/client-diagnostics":
            try:
                diagnostic_payload = self._body_json(16 * 1024)
            except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                self._json(400, {"error": str(exc)}); return
            client_id = str(diagnostic_payload.get("client_id", ""))
            events = diagnostic_payload.get("events", [])
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", client_id) or not isinstance(events, list):
                self._json(400, {"error": "Invalid client diagnostics payload."}); return
            safe_lines = []
            for item in events[:25]:
                if not isinstance(item, dict):
                    continue
                event_name = str(item.get("event", ""))[:48]
                if not re.fullmatch(r"[a-z0-9_-]{1,48}", event_name):
                    continue
                detail = _redact_diagnostic_text(re.sub(r"[\r\n\t]+", " ", str(item.get("detail", "")))[:320])
                profile = str(item.get("profile", ""))
                if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", profile):
                    profile = ""
                job_id = str(item.get("job_id", ""))
                try:
                    job_id = str(uuid.UUID(job_id)) if job_id else ""
                except (ValueError, TypeError, AttributeError):
                    job_id = ""
                step = item.get("step")
                if type(step) is not int or not 1 <= step <= 5:
                    step = None
                safe_lines.append(json.dumps({
                    "server_received_at": now_iso(),
                    "client_at": str(item.get("at", ""))[:40],
                    "client_id": client_id,
                    "event": event_name,
                    "detail": detail,
                    "online": item.get("online") if type(item.get("online")) is bool else None,
                    "visibility": item.get("visibility") if item.get("visibility") in ("visible", "hidden", "prerender", "unloaded") else "",
                    "view": item.get("view") if item.get("view") in ("workflow", "tools") else "",
                    "step": step,
                    "profile": profile,
                    "job_id": job_id,
                }, ensure_ascii=False))
            if not safe_lines:
                self._json(202, {"accepted": 0}); return
            log_dir = self.server.state_root / "logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            client_log = log_dir / "dashboard-client.log"
            try:
                os.chmod(self.server.state_root, 0o700); os.chmod(log_dir, 0o700)
                with client_log.open("a", encoding="utf-8") as stream:
                    os.chmod(client_log, 0o600)
                    stream.write("\n".join(safe_lines) + "\n"); stream.flush()
                if client_log.stat().st_size > MAX_CLIENT_DIAGNOSTIC_BYTES:
                    with client_log.open("rb") as stream:
                        stream.seek(-MAX_CLIENT_DIAGNOSTIC_BYTES, os.SEEK_END)
                        tail = stream.read()
                    newline = tail.find(b"\n")
                    if newline >= 0:
                        tail = tail[newline + 1:]
                    temporary = client_log.with_name(client_log.name + ".tmp")
                    temporary.write_bytes(b"[Earlier browser diagnostics were trimmed to the most recent 1 MiB.]\n" + tail)
                    os.chmod(temporary, 0o600); os.replace(temporary, client_log)
            except OSError as exc:
                logging.exception("Could not persist browser diagnostics")
                self._json(500, {"error": "Could not save browser diagnostics: " + str(exc)}); return
            self._json(202, {"accepted": len(safe_lines)}); return
        try:
            profile_slug = self._requested_profile_slug()
        except ValueError as exc:
            self._json(400, {"error": str(exc)}); return

        if path == "/api/trust/accept":
            try:
                payload = self._body_json(8192)
                state, values, _ = self._profile_or_error(profile_slug)
                trust = accept_project_trust(
                    self.server.config_root, state["slug"], values.get("GITHUB_REPO") or state["project_dir"],
                    values.get("TARGET_BRANCH", "main"), state.get("build_head", ""), state["build_dir"],
                    payload.get("identity", ""),
                )
                self._json(200, trust)
            except (ValueError, OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                self._json(409, {"error": str(exc)})
            return

        if path == "/api/profile/signer":
            try:
                payload = self._body_json(8192)
                if not isinstance(payload, dict) or set(payload) - {"sha256", "confirmed"}:
                    raise ValueError("Submit only the signer SHA-256 fingerprint and explicit confirmation.")
                new_fingerprint = normalize_fingerprint(payload.get("sha256", ""))
                confirmed = payload.get("confirmed") is True
                with JOB_START_LOCK:
                    with PROJECT_REGISTRY_LOCK:
                        state, values, profile_path = self._profile_or_error(profile_slug)
                        slug = state["slug"]
                        try:
                            old_fingerprint = normalize_fingerprint(values.get("RELEASE_EXPECTED_SIGNER_SHA256", ""))
                        except ValueError as exc:
                            raise ValueError("The existing signer fingerprint is malformed. Correct RELEASE_EXPECTED_SIGNER_SHA256 in the profile before changing the pin.") from exc
                        with JOBS_LOCK:
                            active = [
                                job for job in JOBS.values()
                                if job.get("status") in ("queued", "running")
                                and _safe_job_context(job.get("context", {})).get("profile_slug") == slug
                            ]
                        if active:
                            raise OperationBusyError("This project's operation is still running. Change the signer pin after it finishes.")
                        if old_fingerprint != new_fingerprint:
                            if not confirmed:
                                raise ValueError("Explicit confirmation is required to add, rotate or clear the expected signer fingerprint.")
                            previous_history = read_rotation_history(self.server.config_root, slug)
                            updated_history = (previous_history + [make_rotation_record(old_fingerprint, new_fingerprint)])[-100:]
                            write_rotation_history(self.server.config_root, slug, updated_history)
                            try:
                                _write_profile_values(profile_path, {"RELEASE_EXPECTED_SIGNER_SHA256": new_fingerprint})
                            except Exception:
                                write_rotation_history(self.server.config_root, slug, previous_history)
                                raise
                self._json(200, {"saved": True, "profile": _profile_state(self.server.config_root, slug)})
            except OperationBusyError as exc:
                self._json(409, {"error": str(exc)})
            except (ValueError, OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                self._json(400, {"error": str(exc)})
            return

        if path=="/api/jdk/repair":
            try:
                state, values, _ = self._profile_or_error(profile_slug)
                if _jdk_manager_path(self.server.config_root) is None:
                    raise FileNotFoundError(
                        "The JDK manager could not be restored. Open the DevConsole source checkout "
                        "in Termux and run bash install.sh, then retry."
                    )
                self._json(200, _inspect_project_jdk(values, state, self.server.config_root))
            except FileNotFoundError as exc:
                self._json(503, {"error": str(exc)})
            except (ValueError, RuntimeError, OSError) as exc:
                self._json(400, {"error": str(exc)})
            return

        if path=="/api/jdk/install":
            try:
                state, values, _ = self._profile_or_error(profile_slug)
                if values.get("JDK_SELECTION", "auto") != "auto":
                    raise ValueError("Switch this project's JDK selection to Auto before installing a compatible JDK.")
                project = _jdk_project_directory(values, state)
                if _jdk_manager_path(self.server.config_root) is None:
                    raise FileNotFoundError(
                        "The JDK manager is unavailable. Repair the DevConsole installation before installing Java."
                    )
                # pkg updates the Termux package index globally, so this maintenance
                # operation waits until every project job has finished.
                queue_payload = self._body_json(4096)
                job_id = self._start_job(
                    "jdk-install", "Install compatible Termux JDK",
                    self._guard_worker,
                    (self._run_jdk_install, str(project), state["slug"]),
                    context={"profile_slug": state["slug"], "profile_name": state["name"]},
                    lock_scope="global", queue_if_busy=queue_payload.get("queue_when_busy") is True,
                )
                self._json(202, {"job_id": job_id})
            except OperationBusyError as exc:
                self._json(409, {"error": str(exc), "code": "operation_busy", "can_queue": exc.can_queue, "blocker": exc.blocker})
            except FileNotFoundError as exc:
                self._json(503, {"error": str(exc)})
            except (ValueError, OSError) as exc:
                self._json(400, {"error": str(exc)})
            return

        if path=="/api/profile/jdk":
            try:
                payload = self._body_json(8192)
                selection = payload.get("selection", "auto")
                jdk_home = payload.get("jdk_home", "")
                if selection not in ("auto", "custom"):
                    raise ValueError("Choose automatic selection or a manual JDK override.")
                if not isinstance(jdk_home, str) or len(jdk_home) > 4096 or any(ch in jdk_home for ch in ("\n", "\r", "\x00")):
                    raise ValueError("The selected JDK path is invalid.")
                if selection == "custom" and (not jdk_home or not Path(jdk_home).expanduser().is_absolute()):
                    raise ValueError("Choose an absolute path for the manual JDK override.")
                with JOB_START_LOCK:
                    # Serialize profile writes with GitHub import/reuse and project removal.
                    with PROJECT_REGISTRY_LOCK:
                        state, values, profile_path = self._profile_or_error(profile_slug)
                        slug = state["slug"]
                        with JOBS_LOCK:
                            active = [
                                job for job in JOBS.values()
                                if job.get("status") in ("queued", "running")
                                and _safe_job_context(job.get("context", {})).get("profile_slug") == slug
                            ]
                        if active:
                            raise OperationBusyError("This project's build or operation is still running. Change its JDK setting after it finishes.")
                        if selection == "custom":
                            manager = _jdk_manager_path(self.server.config_root)
                            if manager is None:
                                raise FileNotFoundError("The project JDK manager is not installed. Update DevConsole and run bash install.sh again.")
                            project = _jdk_project_directory(values, state)
                            check = subprocess.run(
                                [sys.executable, str(manager), "inspect", "--project", str(project),
                                 "--selection", "custom", "--jdk-home", jdk_home, "--json"],
                                capture_output=True, text=True, encoding="utf-8", errors="replace",
                                timeout=90, check=False,
                            )
                            try:
                                checked = json.loads(check.stdout)
                            except json.JSONDecodeError as exc:
                                raise RuntimeError("JDK manager returned an invalid response. " + (check.stderr or check.stdout)[:1000]) from exc
                            if not checked.get("ok"):
                                raise ValueError(checked.get("error") or "The selected JDK is not compatible with this project.")
                        _write_profile_values(profile_path, {
                            "JDK_SELECTION": selection,
                            "JDK_HOME": jdk_home if selection == "custom" else "",
                        })
                updated_state, updated_values, _ = self._profile_or_error(slug)
                result = _inspect_project_jdk(updated_values, updated_state)
                self._json(200, {"saved": True, **result})
            except OperationBusyError as exc:
                self._json(409, {"error": str(exc)})
            except FileNotFoundError as exc:
                self._json(503, {"error": str(exc)})
            except (ValueError, RuntimeError, OSError, UnicodeDecodeError, json.JSONDecodeError, subprocess.TimeoutExpired) as exc:
                self._json(400, {"error": str(exc)})
            return

        if path=="/api/profile/metadata":
            try:
                payload = self._body_json(8192)
                allowed_fields = {"package", "version_name", "version_code", "flavor", "build_type"}
                if not isinstance(payload, dict) or set(payload) - allowed_fields:
                    raise ValueError("Submit only supported Android metadata fields.")
                raw_values = {}
                for field in allowed_fields:
                    value = payload.get(field, "")
                    if not isinstance(value, str) or len(value) > 160 or any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
                        raise ValueError(f"The {field.replace('_', ' ')} value is invalid or too long.")
                    raw_values[field] = value.strip()
                package = raw_values["package"]
                if package and not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+", package):
                    raise ValueError("Application ID must use dot-separated Android package segments.")
                if raw_values["version_code"] and not re.fullmatch(r"[1-9][0-9]{0,11}", raw_values["version_code"]):
                    raise ValueError("Version code must be a positive integer.")
                for field in ("flavor", "build_type"):
                    value = raw_values[field]
                    if value and not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", value):
                        raise ValueError(f"{field.replace('_', ' ').title()} may contain letters, numbers, dot, underscore and hyphen only.")
                field_keys = {
                    "package": "ANDROID_PACKAGE", "version_name": "ANDROID_VERSION_NAME",
                    "version_code": "ANDROID_VERSION_CODE", "flavor": "ANDROID_FLAVOR",
                    "build_type": "ANDROID_BUILD_TYPE",
                }
                updates = {field_keys[field]: value for field, value in raw_values.items()}
                for field, value in raw_values.items():
                    key = field_keys[field]
                    updates[key + "_SOURCE"] = "user-verified manual override" if value else "not configured"
                updates["ANDROID_PACKAGE_CONFIDENCE"] = "user-verified" if package else "unknown"
                with JOB_START_LOCK:
                    with PROJECT_REGISTRY_LOCK:
                        state, _values, profile_path = self._profile_or_error(profile_slug)
                        slug = state["slug"]
                        with JOBS_LOCK:
                            active = [
                                job for job in JOBS.values()
                                if job.get("status") in ("queued", "running")
                                and _safe_job_context(job.get("context", {})).get("profile_slug") == slug
                            ]
                        if active:
                            raise OperationBusyError("This project's operation is still running. Save metadata after it finishes.")
                        _write_profile_values(profile_path, updates)
                self._json(200, {"saved": True, "profile": _profile_state(self.server.config_root, slug)})
            except OperationBusyError as exc:
                self._json(409, {"error": str(exc)})
            except (ValueError, OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                self._json(400, {"error": str(exc)})
            return

        if path=="/api/projects/remove":
            try:
                payload = self._body_json(4096)
                slug = payload.get("slug")
                if not isinstance(slug, str) or not PROFILE_SLUG_RE.fullmatch(slug):
                    raise ValueError("Choose a valid configured project to remove.")
                # Profile registry writes are serialized with imports. Removal only
                # conflicts with a global operation or work on the selected project.
                with JOB_START_LOCK:
                    with PROJECT_REGISTRY_LOCK:
                        with JOBS_LOCK:
                            active = [
                                job for job in JOBS.values()
                                if job.get("status") in ("queued", "running")
                                and (
                                    _job_lock_scope(job) == "global"
                                    or (_job_lock_scope(job) == "project"
                                        and _safe_job_context(job.get("context", {})).get("profile_slug") == slug)
                                )
                            ]
                        if active:
                            blocker = active[0]
                            label = blocker.get("label") or blocker.get("action") or "A project operation"
                            raise OperationBusyError(
                                f"{label} is still {blocker['status']}. Finish the conflicting operation before removing this project.",
                                self._public_blocker(blocker),
                            )
                        _delete_signing_credentials(self.server.state_root, slug)
                        result = _remove_project_profile(self.server.config_root, slug)
                self._json(200, {
                    "removed": True,
                    "message": result["name"] + " was removed from DevConsole. Its source checkout, build worktree, APK/AAB files, keystore files and build history were left untouched.",
                    **result,
                })
            except OperationBusyError as exc:
                self._json(409, {"error": str(exc), "code": "project_busy", "blocker": exc.blocker})
            except FileNotFoundError as exc:
                self._json(404, {"error": str(exc)})
            except (ValueError, OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                self._json(400, {"error": str(exc)})
            return
        if path=="/api/settings/concurrency":
            try:
                payload = self._body_json(4096)
                value = payload.get("max_concurrent_project_jobs")
                if type(value) is not int:
                    raise ValueError("Concurrency limit must be a whole number.")
                if not MIN_MAX_CONCURRENT_PROJECT_JOBS <= value <= MAX_MAX_CONCURRENT_PROJECT_JOBS:
                    raise ValueError(
                        f"Choose a concurrency limit from {MIN_MAX_CONCURRENT_PROJECT_JOBS} "
                        f"to {MAX_MAX_CONCURRENT_PROJECT_JOBS}."
                    )
                # Serialize preference changes with job admission so new starts
                # always observe the saved limit.
                with JOB_START_LOCK:
                    if not _write_max_concurrent_project_jobs(self.server.state_root, value):
                        raise OSError("Could not save the concurrency setting in Termux storage.")
                self._json(200, _concurrency_settings_payload(self.server.state_root))
            except (ValueError, OSError, UnicodeDecodeError) as exc:
                self._json(400, {"error": str(exc)})
            return
        if path=="/api/github/import":
            try:
                payload = self._body_json(4096)
                repository = validate_repository(payload.get("repository"))
                job_id = self._start_job(
                    "github-import", "Import GitHub repository: " + repository,
                    self._guard_worker, (self._github_import_worker, repository),
                    lock_scope="independent", lock_key="github-import",
                    queue_if_busy=payload.get("queue_when_busy") is True,
                )
                self._json(202, {"job_id": job_id})
            except OperationBusyError as exc:
                self._json(409, {"error": str(exc), "code": "operation_busy", "can_queue": exc.can_queue, "blocker": exc.blocker})
            except (GitHubImportError,ValueError,UnicodeDecodeError,json.JSONDecodeError) as exc:
                self._json(400,{"error":str(exc)})
            return
        if path=="/api/keystore-upload":
            try:
                length=int(self.headers.get("Content-Length","0"))
                if length<=0 or length>MAX_KEYSTORE_BYTES: self._json(413,{"error":"Keystore must be between 1 byte and 20 MB."}); return
                filename=unquote(self.headers.get("X-File-Name","keystore.jks")); suffix=Path(filename).suffix.lower()
                if suffix not in (".jks",".keystore",".p12",".pfx"): self._json(400,{"error":"Choose a .jks, .keystore, .p12 or .pfx file."}); return
                state=_profile_state(self.server.config_root, profile_slug); slug=state.get("slug","")
                if not slug: self._json(400,{"error":"Select a project before uploading a keystore."}); return
                content=self.rfile.read(length)
                if len(content)!=length: self._json(400,{"error":"The keystore upload was incomplete."}); return
                directory=self.server.config_root/"keystores"/slug; directory.mkdir(parents=True,exist_ok=True)
                os.chmod(self.server.config_root,0o700); os.chmod(directory.parent,0o700); os.chmod(directory,0o700)
                cutoff=time.time()-24*60*60
                for prior in directory.glob("picker-*"):
                    try:
                        if re.fullmatch(r"picker-[0-9a-f]{32}\.(jks|keystore|p12|pfx)",prior.name) and prior.is_file() and not prior.is_symlink() and prior.stat().st_mtime<cutoff:
                            prior.unlink()
                    except OSError:
                        pass
                destination=directory/f"picker-{uuid.uuid4().hex}{suffix}"
                destination.write_bytes(content); os.chmod(destination,0o600)
                self._json(201,{"path":str(destination),"name":Path(filename).name,"size":length})
            except (ValueError,OSError) as exc: self._json(400,{"error":str(exc)})
            return
        if path=="/api/history/clear":
            with JOBS_LOCK:
                removable = [job_id for job_id, job in JOBS.items()
                             if job.get("action") in ("local-build", "github-build")
                             and job.get("status") not in ("queued", "running")]
                for job_id in removable:
                    JOBS.pop(job_id, None)
            if not _persist_job_index(self.server.state_root):
                self._json(500, {"error": "Could not persist the cleared build history. No build outputs or logs were deleted."}); return
            self._json(200, {"cleared": len(removable),
                             "message": "Build records and their matching DevConsole logs were cleared. APK/AAB outputs in worktrees and Downloads were left untouched; other operation logs were preserved."})
            return
        if path=="/api/update":
            try: payload=self._body_json(4096)
            except (ValueError,UnicodeDecodeError,json.JSONDecodeError) as exc: self._json(400,{"error":str(exc)}); return
            commit_sha=payload.get("commit_sha","")
            requested_branch=payload.get("branch")
            installed_state=read_install_state(self.server.config_root/"install-state")
            selected_branch=requested_branch if requested_branch is not None else installed_state["UPDATE_BRANCH"]
            if not self._valid_branch(selected_branch):
                self._json(400,{"error":"Choose a valid DevConsole source branch."}); return
            if not isinstance(commit_sha,str) or not re.fullmatch(r"[0-9a-f]{40}",commit_sha):
                self._json(400,{"error":"Check the selected source branch again before applying."}); return
            try:
                label=("Switch DevConsole to " if selected_branch!=installed_state["UPDATE_BRANCH"] else "Update DevConsole from ")+selected_branch
                job_id = self._start_job(
                    "self-update", label, self._update_worker, (selected_branch, commit_sha),
                    lock_scope="global", queue_if_busy=payload.get("queue_when_busy") is True,
                )
            except OperationBusyError as exc:
                self._json(409, {"error": str(exc), "code": "operation_busy", "can_queue": exc.can_queue, "blocker": exc.blocker})
                return
            self._json(202,{"job_id":job_id}); return
        if path in ("/api/branches/fetch", "/api/branches/sync"):
            try:
                payload = self._body_json(4096)
                state, _, _ = self._profile_or_error(profile_slug)
                context = {"profile_slug": state["slug"], "profile_name": state["name"]}
                if path.endswith("/sync"):
                    branch = payload.get("branch")
                    if not self._valid_branch(branch): raise ValueError("Select a valid branch.")
                    job_id = self._start_job(
                        "branch-sync", "Prepare isolated source worktree", self._guard_worker,
                        (self._run_sync_branch, branch, state["slug"]), context=context,
                        lock_scope="project", queue_if_busy=payload.get("queue_when_busy") is True,
                    )
                else:
                    job_id = self._start_job(
                        "branch-fetch", "Fetch remote branches", self._guard_worker,
                        (self._run_fetch_branches, state["slug"]), context=context,
                        lock_scope="project", queue_if_busy=payload.get("queue_when_busy") is True,
                    )
                self._json(202, {"job_id": job_id})
            except OperationBusyError as exc:
                self._json(409, {"error": str(exc), "code": "operation_busy", "can_queue": exc.can_queue, "blocker": exc.blocker})
            except (ValueError,UnicodeDecodeError,json.JSONDecodeError) as exc: self._json(400,{"error":str(exc)})
            return
        if path=="/api/build":
            try:
                payload=self._body_json(32 * 1024); task=payload.get("task","build"); mode=payload.get("mode","online")
                branch=payload.get("branch",""); workflow=payload.get("workflow",""); inputs=payload.get("inputs",[])
                if task not in ("build","validate","release"): raise ValueError("Choose a valid build task.")
                if mode not in ("offline","online","github"): raise ValueError("Choose Local Offline, Local Online or GitHub Actions.")
                if not isinstance(inputs,list) or len(inputs)>3 or any(not isinstance(v,str) or len(v)>4096 or "\n" in v or "\r" in v for v in inputs):
                    raise ValueError("Invalid build input.")
                state,values,_=self._profile_or_error(profile_slug)
                if not isinstance(branch,str) or not self._valid_branch(branch) or branch!=state["branch"]:
                    raise ValueError("Prepare the selected branch before starting a build.")
                remote=values.get("REMOTE_NAME","origin")
                if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}",remote):
                    raise ValueError("The configured Git remote name is invalid.")
                remote_ref=f"refs/remotes/{remote}/{branch}"
                local_ref=f"refs/heads/{branch}"
                current_branch_head=(
                    _git_output(state["project_dir"],"rev-parse","--verify",remote_ref)
                    or _git_output(state["project_dir"],"rev-parse","--verify",local_ref)
                )
                if not current_branch_head or state.get("build_head")!=current_branch_head:
                    raise ValueError("The selected branch has advanced since its build worktree was prepared. Refresh branches and prepare the branch again before building.")
                remember_signing_credentials = payload.get("remember_signing_credentials") is True
                if remember_signing_credentials and not (
                    task == "release" and mode != "github" and state.get("signing_mode") == "local"
                ):
                    raise ValueError("Remembered passwords are available only for local Release signing.")
                expected_signer = str(values.get("RELEASE_EXPECTED_SIGNER_SHA256", "")).replace(":", "").strip().lower()
                if expected_signer and not re.fullmatch(r"[0-9a-f]{64}", expected_signer):
                    raise ValueError("RELEASE_EXPECTED_SIGNER_SHA256 must be a SHA-256 certificate fingerprint with exactly 64 hexadecimal characters (colons are optional).")
                trust = project_trust_status(
                    self.server.config_root, state["slug"], values.get("GITHUB_REPO") or state["project_dir"],
                    values.get("TARGET_BRANCH", "main"), state.get("build_head", ""), state["build_dir"],
                )
                if not trust.get("trusted"):
                    raise ValueError("Project execution is not trusted for this branch, commit and working tree. Review and accept the project trust warning before running Gradle.")
                if task == "release" and mode != "github" and state.get("signing_mode") == "local" and payload.get("signing_consent") is not True:
                    raise ValueError("Explicit local Release signing consent is required. Gradle build logic can access the configured keystore and passwords.")
                artifact_defaults = {"APK_RELATIVE_PATH": "app/build/outputs/apk/debug/app-debug.apk",
                    "RELEASE_APK_RELATIVE_PATH": "app/build/outputs/apk/release/app-release.apk",
                    "RELEASE_AAB_RELATIVE_PATH": "app/build/outputs/bundle/release/app-release.aab"}
                for key, default in artifact_defaults.items():
                    if not _safe_artifact_relative_path(values.get(key, default)):
                        raise ValueError(f"{key} must be a relative path inside the build worktree.")
                if mode=="github":
                    if not branch or branch!=state["branch"]: raise ValueError("The selected branch must be synchronized before a GitHub Actions build.")
                    if not workflow: raise ValueError("Select a GitHub Actions workflow.")
                    if task=="release":
                        release_ref=(values.get("GITHUB_RELEASE_REF","main").strip() or "main")
                        allow_override=payload.get("allow_non_release_ref") is True
                        if branch!=release_ref and not allow_override:
                            raise ValueError(
                                f"This project's GitHub Release ref is configured as {release_ref}. "
                                "Select that branch, allow a non-release branch in Studio, or change GITHUB_RELEASE_REF in the project profile."
                            )
                    history_context = {
                        "profile_slug": state["slug"], "profile_name": state["name"],
                        "branch": branch, "commit": state["build_commit"], "mode": mode, "task": task,
                        "github_repo": values.get("GITHUB_REPO", ""),
                        "expected_package": values.get("ANDROID_PACKAGE", ""),
                        "expected_signer_sha256": expected_signer,
                        "bundletool_path": values.get("BUNDLETOOL_PATH", ""),
                        "bundletool_sha256": values.get("BUNDLETOOL_SHA256", "").replace(":", "").lower(),
                        "expected_version_name": values.get("ANDROID_VERSION_NAME", ""),
                        "expected_version_code": values.get("ANDROID_VERSION_CODE", ""),
                        "artifact_candidates": [
                            {"label": "Debug APK", "relative_path": values.get("APK_RELATIVE_PATH", "app/build/outputs/apk/debug/app-debug.apk")},
                            {"label": "Release APK", "relative_path": values.get("RELEASE_APK_RELATIVE_PATH", "app/build/outputs/apk/release/app-release.apk")},
                            {"label": "Release AAB", "relative_path": values.get("RELEASE_AAB_RELATIVE_PATH", "app/build/outputs/bundle/release/app-release.aab")},
                        ],
                    }
                    job_id=self._start_job(
                        "github-build", "GitHub Actions: " + task, self._guard_worker,
                        (self._run_gh_workflow, values.get("GITHUB_REPO", ""), workflow, branch),
                        context=history_context, lock_scope="project",
                        queue_if_busy=payload.get("queue_when_busy") is True)
                else:
                    if task == "release" and state["signing_mode"] == "local":
                        if len(inputs) == 0:
                            saved_credentials = _read_signing_credentials(self.server.state_root, state["slug"], values)
                            if not saved_credentials:
                                raise ValueError("No usable remembered signing passwords were found for this keystore. Enter both passwords again.")
                            inputs = [saved_credentials["store_password"], saved_credentials["key_password"]]
                        elif len(inputs) == 2:
                            if remember_signing_credentials:
                                _write_signing_credentials(
                                    self.server.state_root, state["slug"], values, inputs[0], inputs[1]
                                )
                            else:
                                _delete_signing_credentials(self.server.state_root, state["slug"])
                        else:
                            raise ValueError("Enter both Release signing passwords or choose the saved passwords.")
                    elif task != "release":
                        inputs = []
                    input_blob="".join(value+"\n" for value in inputs)
                    history_context = {
                        "profile_slug": state["slug"], "profile_name": state["name"],
                        "branch": branch, "commit": state["build_commit"], "mode": mode, "task": task,
                        "build_dir": state["build_dir"],
                        "github_repo": values.get("GITHUB_REPO", ""),
                        "expected_package": values.get("ANDROID_PACKAGE", ""),
                        "expected_signer_sha256": expected_signer,
                        "bundletool_path": values.get("BUNDLETOOL_PATH", ""),
                        "bundletool_sha256": values.get("BUNDLETOOL_SHA256", "").replace(":", "").lower(),
                        "expected_version_name": values.get("ANDROID_VERSION_NAME", ""),
                        "expected_version_code": values.get("ANDROID_VERSION_CODE", ""),
                        "artifact_candidates": [
                            {"label": "Debug APK", "relative_path": values.get("APK_RELATIVE_PATH", "app/build/outputs/apk/debug/app-debug.apk")},
                            {"label": "Release APK", "relative_path": values.get("RELEASE_APK_RELATIVE_PATH", "app/build/outputs/apk/release/app-release.apk")},
                            {"label": "Release AAB", "relative_path": values.get("RELEASE_AAB_RELATIVE_PATH", "app/build/outputs/bundle/release/app-release.aab")},
                        ],
                    }
                    run_validation = payload.get("run_validation") is True and task in ("build", "release")
                    if run_validation and not str(values.get("GRADLE_VALIDATE_TASKS", "")).strip():
                        raise ValueError("No project validation tasks are configured. Set GRADLE_VALIDATE_TASKS in this project's profile before enabling extra checks.")
                    job_id=self._start_job(
                        "local-build", "Local " + mode.title() + ": " + task, self._guard_worker,
                        (self._cli_worker, task, input_blob, True, mode, run_validation), context=history_context,
                        lock_scope="project", queue_if_busy=payload.get("queue_when_busy") is True,
                        allow_duplicate=payload.get("allow_duplicate") is True)
                self._json(202,{"job_id":job_id})
            except OperationBusyError as exc:
                self._json(409, {"error": str(exc), "code": "operation_busy", "can_queue": exc.can_queue, "blocker": exc.blocker})
            except (ValueError,OSError,UnicodeDecodeError,json.JSONDecodeError) as exc: self._json(400,{"error":str(exc)})
            return
        match=re.fullmatch(r"/api/jobs/([a-f0-9-]{36})/cancel",path)
        if match:
            job_id=match.group(1)
            with JOBS_LOCK:
                job=JOBS.get(job_id)
                if not job: self._json(404,{"error":"Job not found"}); return
                if job["status"] not in ("queued","running"): self._json(409,{"error":"This job has already finished."}); return
                job["cancel_requested"]=True
                process=job.get("process")
                runner_pid=job.get("runner_pid")
                remote_run_id=job.get("remote_run_id")
                action=job.get("action")
                github_repo=_safe_job_context(job.get("context", {})).get("github_repo", "")
            _persist_job_index(self.server.state_root)
            target_pid = process.pid if process is not None else (
                runner_pid if isinstance(runner_pid, int) and _runner_process_matches(runner_pid) else None
            )
            if target_pid is not None:
                def target_alive():
                    if process is not None:
                        return process.poll() is None
                    return _runner_process_matches(target_pid)
                try:
                    os.killpg(target_pid, signal.SIGINT)
                except (ProcessLookupError, PermissionError, OSError):
                    pass
                if action not in ("backup-local", "backup-github", "restore-local", "restore-github"):
                    def escalate_cancel(pid, job_ref):
                        # A detached runner survives HTTP-server restarts. Signal its
                        # process group directly and only escalate while cancellation
                        # is still requested for this exact job.
                        for _ in range(32):
                            if not target_alive(): return
                            with JOBS_LOCK:
                                still_cancelling = JOBS.get(job_ref, {}).get("cancel_requested", False)
                            if not still_cancelling: return
                            time.sleep(0.25)
                        if not target_alive(): return
                        try: os.killpg(pid, signal.SIGTERM)
                        except (ProcessLookupError, PermissionError, OSError): return
                        for _ in range(12):
                            if not target_alive(): return
                            time.sleep(0.25)
                        try: os.killpg(pid, signal.SIGKILL)
                        except (ProcessLookupError, PermissionError, OSError): pass
                    threading.Thread(target=escalate_cancel,args=(target_pid,job_id),daemon=True).start()
            if remote_run_id and action=="github-build" and github_repo:
                threading.Thread(target=lambda:_run_capture(["gh","run","cancel",str(remote_run_id),"--repo",github_repo],timeout=20),daemon=True).start()
            self._json(202,{"cancel_requested":True}); return
        if path!="/api/action": self._json(404,{"error":"Not found"}); return
        try: payload=self._body_json()
        except (ValueError,UnicodeDecodeError,json.JSONDecodeError) as exc: self._json(400,{"error":str(exc)}); return
        action=payload.get("action"); inputs=payload.get("inputs",[])
        if action not in ALLOWED_ACTIONS: self._json(400,{"error":"Unsupported action"}); return
        if not isinstance(inputs,list) or len(inputs)>16 or any(not isinstance(v,str) or len(v)>16_384 or "\n" in v or "\r" in v for v in inputs):
            self._json(400,{"error":"Invalid action input"}); return
        if action in ("fileshare","copydebug","copyrelease") and inputs:
            self._json(400,{"error":"This Termux file operation does not accept input values."}); return
        if action=="localkey" and (len(inputs)!=3 or not inputs[0].strip() or not inputs[1].strip() or not inputs[2]):
            self._json(400,{"error":"Choose a keystore file, enter the alias and password."}); return
        if action=="createkey" and (
            len(inputs) not in (12, 13)
            or not inputs[0].strip() or len(inputs[0])>1024
            or not (inputs[0].startswith("~/") or inputs[0].startswith("/") or re.fullmatch(r"[A-Za-z0-9_.-][A-Za-z0-9_./-]*", inputs[0]))
            or not re.search(r"\.(jks|keystore)$", inputs[0], re.I)
            or not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", inputs[1])
            or not re.fullmatch(r"[0-9]{1,6}", inputs[2]) or int(inputs[2])<365 or int(inputs[2])>36500
            or not inputs[3].strip() or not inputs[4].strip()
            or any(len(value)>128 or re.search(r'[,+=<>#;"\\]', value) for value in inputs[3:9])
            or (inputs[9] and not re.fullmatch(r"[A-Za-z]{2}", inputs[9]))
            or len(inputs[10])<6 or len(inputs[11])<6
            or (len(inputs)==13 and inputs[12] != "replace")
        ):
            self._json(400,{"error":"Enter a valid keystore path, alias, certificate identity, validity of 1–100 years and passwords of at least 6 characters. Use a two-letter country code. Replacement must be explicitly confirmed."}); return
        if action in ("exportkey","selftest") and inputs:
            self._json(400,{"error":"This action does not accept input values."}); return
        if action in ("createkey", "exportkey") and payload.get("confirmed") is not True:
            self._json(400,{"error":"Explicit confirmation is required for this signing-key operation."}); return
        if action=="ghsecrets" and (len(inputs)!=3 or any(not v for v in inputs)):
            self._json(400,{"error":"Enter all three signing secret values."}); return
        if action=="signmode" and (len(inputs)!=1 or inputs[0] not in ("local","github","unsigned")):
            self._json(400,{"error":"Select a valid signing mode."}); return
        if action in ("build", "validate", "release"):
            try:
                state, values, _ = self._profile_or_error(profile_slug)
                trust = project_trust_status(
                    self.server.config_root, state["slug"], values.get("GITHUB_REPO") or state["project_dir"],
                    values.get("TARGET_BRANCH", "main"), state.get("build_head", ""), state["build_dir"],
                )
                if not trust.get("trusted"):
                    self._json(428, {"error": "Project execution is not trusted for this branch, commit and working tree. Review and accept the project trust warning before running Gradle."}); return
            except (ValueError, OSError) as exc:
                self._json(400, {"error": str(exc)}); return
        if action=="profile" and (len(inputs)!=1 or not PROFILE_SLUG_RE.fullmatch(inputs[0])):
            self._json(400,{"error":"Select a valid project profile."}); return
        backup_repo_pattern = re.compile(r"^[A-Za-z0-9-]{1,39}/[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$")
        backup_tag_pattern = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,100}$")
        backup_actions = {"backup-local", "backup-github", "restore-local", "restore-github"}
        if action == "backup-local":
            valid_length = len(inputs) in (1, 2, 3, 4)
            valid_path = len(inputs) < 2 or len(inputs[1]) <= 2048
            valid_preferences = True
            if len(inputs) == 3:
                try:
                    preferences = json.loads(inputs[2])
                    valid_preferences = len(inputs[2].encode("utf-8")) <= 16_384 and isinstance(preferences, dict) and preferences.get("version") == 1
                except (json.JSONDecodeError, UnicodeError):
                    valid_preferences = False
            if not valid_length or len(inputs[0]) < 12 or not valid_path or not valid_preferences:
                self._json(400, {"error":"Use a passphrase of at least 12 characters, an optional shared-storage folder and valid portable Studio preferences."}); return
        if action == "backup-github":
            valid_length = len(inputs) in (2, 3, 4, 5)
            valid_path = len(inputs) < 3 or len(inputs[2]) <= 2048
            valid_preferences = True
            if len(inputs) == 4:
                try:
                    preferences = json.loads(inputs[3])
                    valid_preferences = len(inputs[3].encode("utf-8")) <= 16_384 and isinstance(preferences, dict) and preferences.get("version") == 1
                except (json.JSONDecodeError, UnicodeError):
                    valid_preferences = False
            if not valid_length or len(inputs[1]) < 12 or (inputs[0] and not backup_repo_pattern.fullmatch(inputs[0])) or not valid_path or not valid_preferences:
                self._json(400, {"error":"Enter a valid private repository, passphrase of at least 12 characters, optional folder and portable Studio preferences."}); return
        if action == "restore-local" and (
            len(inputs) != 2 or not inputs[0].strip() or len(inputs[1]) < 12
        ):
            self._json(400, {"error":"Select a specific local snapshot from Saved backups (or enter its exact archive path) and enter its encryption passphrase."}); return
        if action == "restore-github" and (
            len(inputs) != 3 or len(inputs[2]) < 12
            or (inputs[0] and not backup_repo_pattern.fullmatch(inputs[0]))
            or (inputs[1] and not backup_tag_pattern.fullmatch(inputs[1]))
        ):
            self._json(400, {"error":"Enter an optional GitHub owner/repository, optional release tag and encryption passphrase of at least 12 characters."}); return
        if action == "doctor-toolchain" and inputs:
            self._json(400, {"error":"Toolchain verification does not accept input values."}); return
        network_mode=payload.get("network_mode","online")
        if network_mode not in ("offline","online"): self._json(400,{"error":"Invalid local Gradle network mode."}); return
        input_blob="".join(v+"\n" for v in inputs)
        context = None
        if action not in ("fileshare", "profile", "backup-local", "backup-github", "restore-local", "restore-github", "doctor-toolchain", "selftest"):
            try:
                state, _, _ = self._profile_or_error(profile_slug)
            except ValueError as exc:
                self._json(400, {"error": str(exc)}); return
            context = {"profile_slug": state["slug"], "profile_name": state["name"]}
            if action in ("localkey", "createkey"):
                _delete_signing_credentials(self.server.state_root, state["slug"])
        if action in ("backup-local", "backup-github", "restore-local", "restore-github", "profile", "selftest"):
            lock_scope, lock_key = "global", ""
        elif action in ("fileshare", "doctor-toolchain"):
            lock_scope, lock_key = "independent", INDEPENDENT_JOB_KEYS[action]
        else:
            lock_scope, lock_key = "project", ""
        try:
            job_id = self._start_job(
                action, action.title(), self._guard_worker,
                (self._cli_worker, action, input_blob, bool(payload.get("confirmed", False)), network_mode),
                context=context, lock_scope=lock_scope, lock_key=lock_key,
                queue_if_busy=payload.get("queue_when_busy") is True,
            )
        except OperationBusyError as exc:
            self._json(409, {"error": str(exc), "code": "operation_busy", "can_queue": exc.can_queue, "blocker": exc.blocker})
            return
        self._json(202, {"job_id": job_id})

    def _cleanup_uploaded_keystore(self, input_blob: str, profile_slug: str = "") -> None:
        """Delete a transient native-picker upload, never a permanent signing copy."""
        try:
            source = input_blob.splitlines()[0] if input_blob else ""
            slug = _profile_state(self.server.config_root, profile_slug or None).get("slug", "")
            if not source or not slug:
                return
            directory = (self.server.config_root / "keystores" / slug).resolve()
            candidate = Path(os.path.abspath(source))
            if candidate.parent.resolve() != directory or candidate.is_symlink():
                return
            if not re.fullmatch(r"picker-[0-9a-f]{32}\.(jks|keystore|p12|pfx)", candidate.name):
                return
            if candidate.is_file():
                candidate.unlink()
        except (OSError, ValueError, IndexError):
            pass

    def _cli_worker(self,job_id:str,action:str,input_blob:str,confirmed:bool,network_mode:str="online",run_validation:bool=False):
        with JOBS_LOCK:
            profile_slug = _safe_job_context(JOBS[job_id].get("context", {})).get("profile_slug", "")
        env=os.environ.copy(); env["ANDROID_DEVCONSOLE_NONINTERACTIVE"]="1"
        env["ANDROID_DEVCONSOLE_CONFIRM"]="1" if confirmed else "0"
        env["ANDROID_DEVCONSOLE_GRADLE_MODE"]=network_mode
        if action in ("backup-local", "backup-github", "restore-local", "restore-github"):
            env["ANDROID_DEVCONSOLE_PROGRESS_PROTOCOL"] = "1"
            if action in ("backup-local", "backup-github"):
                lines = input_blob.splitlines()
                if lines and lines[-1] == "lightweight":
                    env["ANDROID_DEVCONSOLE_BACKUP_LIGHTWEIGHT"] = "1"
                    input_blob = "".join(line + "\n" for line in lines[:-1])
        if action in ("build", "validate", "release"):
            # Some Termux SDK tools are static ET_EXEC binaries. The default
            # termux-exec system-linker interception rejects them with
            # "has unexpected e_type: 2"; let the Android kernel launch them.
            env["TERMUX_EXEC__SYSTEM_LINKER_EXEC__MODE"] = "disable"
        if profile_slug: env["ANDROID_DEVCONSOLE_PROFILE_SLUG"] = profile_slug
        try:
            if run_validation and action in ("build", "release"):
                self._append_job_message(job_id, "Running extra checks before building…")
                with JOBS_LOCK:
                    if JOBS[job_id]["status"] != "cancelled":
                        JOBS[job_id]["current_task"] = "Running checks"
                # Never pass Release signing passwords into pre-build validation.
                validate_code = self._run_stream(
                    job_id, [self.server.cli_path, "--web-action", "validate"],
                    cwd=str(Path.home()), env=env.copy(), input_text="",
                )
                with JOBS_LOCK:
                    cancelled = JOBS[job_id]["status"] == "cancelled"
                if validate_code != 0 or cancelled:
                    with JOBS_LOCK:
                        if JOBS[job_id]["status"] != "cancelled":
                            JOBS[job_id]["current_task"] = "Finished with exit code " + str(validate_code)
                    return validate_code
                self._append_job_message(job_id, "Extra checks passed. Starting " + ("Release" if action == "release" else "Debug") + " build…")
                with JOBS_LOCK:
                    if JOBS[job_id]["status"] != "cancelled":
                        JOBS[job_id]["current_task"] = "Starting " + ("Release" if action == "release" else "Debug") + " build"
            code=self._run_stream(job_id,[self.server.cli_path,"--web-action",action],cwd=str(Path.home()),env=env,input_text=input_blob)
            if code==0 and action in ("build","release"):
                copy_action="copyrelease" if action=="release" else "copydebug"
                with JOBS_LOCK:
                    cancelled=JOBS[job_id]["status"]=="cancelled"
                if not cancelled:
                    self._append_job_message(job_id,"Build succeeded. Copying the versioned APK to Android Downloads when shared-storage access is available…")
                    copy_env=os.environ.copy(); copy_env["ANDROID_DEVCONSOLE_NONINTERACTIVE"]="1"
                    if profile_slug: copy_env["ANDROID_DEVCONSOLE_PROFILE_SLUG"] = profile_slug
                    copy_code=self._run_stream(job_id,[self.server.cli_path,"--web-action",copy_action],
                                                cwd=str(Path.home()),env=copy_env)
                    if copy_code!=0:
                        self._append_job_message(job_id,"Automatic APK copy was skipped. Run termux-setup-storage in the Termux app, grant shared-storage access, then use Copy to Downloads on the Result screen.")
            with JOBS_LOCK:
                if JOBS[job_id]["status"]!="cancelled": JOBS[job_id]["current_task"]="Finished with exit code "+str(code)
            return code
        except Exception as exc: raise RuntimeError(f"Dashboard action could not start: {type(exc).__name__}: {exc}") from exc
        finally:
            if action=="localkey": self._cleanup_uploaded_keystore(input_blob, profile_slug)
            input_blob=""

    def _github_import_worker(self,job_id:str,repository:str):
        with JOBS_LOCK:
            JOBS[job_id]["status"] = "running"
            JOBS[job_id]["current_task"] = "Authenticating with GitHub"
        _persist_job_index(self.server.state_root)
        def emit(message:str): self._append_job_message(job_id,message)
        def profile_is_busy(slug: str) -> bool:
            with JOBS_LOCK:
                return any(
                    job.get("status") in ("queued", "running")
                    and _job_lock_scope(job) == "project"
                    and _safe_job_context(job.get("context", {})).get("profile_slug") == slug
                    for job in JOBS.values()
                )
        try:
            result = import_repository(
                self.server.config_root, repository, emit=emit,
                profile_lock=PROJECT_REGISTRY_LOCK, profile_is_busy=profile_is_busy,
            )
            reset_project_trust(self.server.config_root, result["slug"])
            emit("Project re-imported. Any previous execution trust was revoked; review the repository again before building.")
            return 0
        except Exception as exc:
            emit("Import failed: "+str(exc))
            raise

    def _update_worker(self,job_id:str,selected_branch:str,commit_sha:str):
        with JOBS_LOCK: JOBS[job_id]["status"]="running"
        _persist_job_index(self.server.state_root)
        try:
            with open(JOBS[job_id]["log_file"],"a",encoding="utf-8") as log:
                os.chmod(JOBS[job_id]["log_file"],0o600)
                def write_line(message:str): _append_job(JOBS[job_id],log,message.rstrip("\n"))
                state=read_install_state(self.server.config_root/"install-state")
                write_line(f"Installed source branch: {state['UPDATE_BRANCH']}")
                write_line(f"Selected source branch: {selected_branch}")
                result=apply_update(Path(self.server.cli_path),Path(__file__).resolve(),HTML_PATH,
                    Path(__file__).with_name("update_support.py"),self.server.config_root/"install-state",
                    selected_branch,commit_sha,write_line)
            with JOBS_LOCK: JOBS[job_id]["updated_sha"]=result["commit_sha"]
            self._finish_job(job_id,0)
            threading.Timer(2.0,self._restart_server).start()
        except Exception as exc: self._finish_job(job_id,1,f"DevConsole update failed: {type(exc).__name__}: {exc}")

    @staticmethod
    def _restart_server():
        logging.warning("Restarting DevConsole server after a self-update.")
        os.execv(sys.executable,[sys.executable,*sys.argv])

def _configure_runtime_diagnostics(state_root: Path) -> None:
    """Capture server crashes, uncaught worker exceptions and termination signals."""
    global RUNTIME_FAULT_STREAM, THREAD_DUMP_SIGNAL_READY
    THREAD_DUMP_SIGNAL_READY = False
    log_dir = state_root / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(state_root, 0o700); os.chmod(log_dir, 0o700)
    runtime_log = log_dir / "dashboard-runtime.log"
    handler = logging.FileHandler(runtime_log, encoding="utf-8")
    os.chmod(runtime_log, 0o600)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(threadName)s %(message)s",
        handlers=[handler, logging.StreamHandler(sys.stderr)],
        force=True,
    )
    def uncaught(exc_type, exc_value, exc_traceback):
        logging.critical("Uncaught main-thread exception", exc_info=(exc_type, exc_value, exc_traceback))
    sys.excepthook = uncaught
    if hasattr(threading, "excepthook"):
        def thread_uncaught(args):
            logging.error("Uncaught exception in thread %s", args.thread.name if args.thread else "unknown",
                          exc_info=(args.exc_type, args.exc_value, args.exc_traceback))
        threading.excepthook = thread_uncaught
    fault_log = log_dir / "dashboard-faults.log"
    RUNTIME_FAULT_STREAM = fault_log.open("ab", buffering=0)
    os.chmod(fault_log, 0o600)
    faulthandler.enable(file=RUNTIME_FAULT_STREAM, all_threads=True)
    if hasattr(signal, "SIGUSR1"):
        try:
            faulthandler.register(signal.SIGUSR1, file=RUNTIME_FAULT_STREAM,
                                  all_threads=True, chain=False)
            THREAD_DUMP_SIGNAL_READY = True
            logging.info("Thread-stack snapshots are enabled on SIGUSR1.")
        except (OSError, RuntimeError, ValueError) as exc:
            logging.warning("Could not enable on-demand thread-stack snapshots: %s", type(exc).__name__)
    for signum in (signal.SIGTERM, signal.SIGINT):
        def log_termination(received_signal, _frame):
            logging.warning("DevConsole server received signal %s; shutting down.", received_signal)
            raise SystemExit(128 + received_signal)
        signal.signal(signum, log_termination)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--cli",required=True); parser.add_argument("--config-root",required=True)
    parser.add_argument("--state-root",required=True); parser.add_argument("--host",default="127.0.0.1")
    parser.add_argument("--port",type=int,default=8765); args=parser.parse_args()
    if args.host not in ("127.0.0.1","::1"): raise SystemExit("Refusing to bind the dashboard to a non-loopback address.")
    if not Path(args.cli).is_file() or not os.access(args.cli,os.X_OK):
        raise SystemExit("DevConsole CLI was not found or is not executable. Run install.sh again.")
    server=DevConsoleServer((args.host,args.port),Handler)
    server.cli_path=args.cli; server.config_root=Path(args.config_root); server.state_root=Path(args.state_root)
    server.started_at=time.time()
    _configure_runtime_diagnostics(server.state_root)
    _restore_job_index(server.state_root)
    logging.info("DevConsole Studio starting: pid=%s port=%s python=%s", os.getpid(), args.port, sys.version.split()[0])
    print(f"DevConsole Studio listening on http://127.0.0.1:{args.port}",flush=True)
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        logging.warning("DevConsole server stopped by keyboard interrupt.")
    finally:
        server.server_close()
        logging.info("DevConsole Studio stopped: pid=%s", os.getpid())

if __name__=="__main__": main()
