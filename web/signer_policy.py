#!/usr/bin/env python3
"""Strict expected-signer fingerprint normalization and rotation audit storage."""
from __future__ import annotations
import json, os, re, tempfile
from datetime import datetime, timezone
from pathlib import Path

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
FINGERPRINT_RE = re.compile(r"^[0-9a-f]{64}$")
MAX_HISTORY_ENTRIES = 100
MAX_HISTORY_BYTES = 64 * 1024


def normalize_fingerprint(value: object) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError("Expected signer SHA-256 fingerprint must be text.")
    normalized = value.strip().replace(":", "").lower()
    if not normalized:
        return ""
    if not FINGERPRINT_RE.fullmatch(normalized):
        raise ValueError("Expected signer fingerprint must contain exactly 64 hexadecimal characters.")
    return normalized


def _history_path(config_root: Path, slug: str) -> Path:
    if not isinstance(slug, str) or not SLUG_RE.fullmatch(slug):
        raise ValueError("Invalid project profile slug for signer rotation history.")
    return Path(config_root) / "signer-rotations" / (slug + ".json")


def read_rotation_history(config_root: Path, slug: str) -> list[dict]:
    path = _history_path(config_root, slug)
    if path.parent.is_symlink() or path.is_symlink():
        raise OSError("Refusing to read signer rotation history through a symbolic link.")
    if not path.exists():
        return []
    if not path.is_file() or path.stat().st_size > MAX_HISTORY_BYTES:
        raise ValueError("Signer rotation history is not a regular bounded file.")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("Signer rotation history is malformed.") from exc
    if not isinstance(payload, list) or len(payload) > MAX_HISTORY_ENTRIES:
        raise ValueError("Signer rotation history has an unsupported format or size.")
    clean = []
    for item in payload:
        if not isinstance(item, dict):
            raise ValueError("Signer rotation history contains an invalid record.")
        old_value = normalize_fingerprint(item.get("old_sha256", ""))
        new_value = normalize_fingerprint(item.get("new_sha256", ""))
        action = item.get("action")
        if action not in ("initial_pin", "rotation", "cleared"):
            raise ValueError("Signer rotation history contains an unknown action.")
        at = item.get("at")
        if not isinstance(at, str) or len(at) > 40:
            raise ValueError("Signer rotation history contains an invalid timestamp.")
        clean.append({"at": at, "action": action, "old_sha256": old_value, "new_sha256": new_value})
    return clean


def make_rotation_record(old_sha256: str, new_sha256: str) -> dict:
    old_value = normalize_fingerprint(old_sha256)
    new_value = normalize_fingerprint(new_sha256)
    if old_value == new_value:
        raise ValueError("Signer pin history records require an actual fingerprint change.")
    action = "initial_pin" if not old_value else "cleared" if not new_value else "rotation"
    return {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "action": action, "old_sha256": old_value, "new_sha256": new_value}


def write_rotation_history(config_root: Path, slug: str, entries: list[dict]) -> None:
    path = _history_path(config_root, slug)
    if not isinstance(entries, list) or len(entries) > MAX_HISTORY_ENTRIES:
        raise ValueError("Signer rotation history exceeds the supported entry limit.")
    if path.is_symlink():
        raise OSError("Refusing to replace a symlinked signer rotation history file.")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.parent.is_symlink():
        raise OSError("Refusing to write signer rotation history through a symbolic link.")
    os.chmod(path.parent, 0o700)
    validated = []
    for item in entries:
        if not isinstance(item, dict):
            raise ValueError("Signer rotation history contains an invalid record.")
        checked = {"at": str(item.get("at", ""))[:40], "action": item.get("action"),
                   "old_sha256": normalize_fingerprint(item.get("old_sha256", "")),
                   "new_sha256": normalize_fingerprint(item.get("new_sha256", ""))}
        if checked["action"] not in ("initial_pin", "rotation", "cleared"):
            raise ValueError("Signer rotation history action is invalid.")
        validated.append(checked)
    data = (json.dumps(validated, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if len(data) > MAX_HISTORY_BYTES:
        raise ValueError("Signer rotation history exceeds its storage limit.")
    fd, temporary = tempfile.mkstemp(prefix=path.name + ".tmp.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
