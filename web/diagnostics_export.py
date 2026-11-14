"""Secret and repository-metadata redaction for diagnostic exports."""
from __future__ import annotations

import os
import re
from pathlib import Path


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


def redact_diagnostic_text(value: object) -> str:
    """Redact secrets, GitHub repository URLs and common local paths."""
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


def redact_diagnostic_json(value: object, key: str = "") -> object:
    """Recursively redact sensitive JSON keys and sanitize each string value."""
    if _DIAGNOSTIC_SECRET_KEY_RE.search(key):
        return "[REDACTED]"
    if isinstance(value, dict):
        return {str(name): redact_diagnostic_json(item, str(name)) for name, item in value.items()}
    if isinstance(value, list):
        return [redact_diagnostic_json(item) for item in value]
    if isinstance(value, str):
        return redact_diagnostic_text(value)
    return value


def without_diagnostic_repository_metadata(value: object) -> object:
    """Remove project identifiers when the user excludes them from an export."""
    if isinstance(value, dict):
        return {
            str(key): without_diagnostic_repository_metadata(item)
            for key, item in value.items()
            if str(key).lower() not in _DIAGNOSTIC_REPOSITORY_KEYS
        }
    if isinstance(value, list):
        return [without_diagnostic_repository_metadata(item) for item in value]
    return value
