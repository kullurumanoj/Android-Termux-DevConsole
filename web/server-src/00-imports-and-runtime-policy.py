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

