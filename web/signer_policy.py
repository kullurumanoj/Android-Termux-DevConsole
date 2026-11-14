#!/usr/bin/env python3
"""Strict expected-signer fingerprint normalization and private rotation history."""
from __future__ import annotations

import json
import os
import re
import secrets
import stat
import tempfile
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


def _history_name(slug: str) -> str:
    if not isinstance(slug, str) or not SLUG_RE.fullmatch(slug):
        raise ValueError("Invalid project profile slug for signer rotation history.")
    return slug + ".json"


def _directory_flags() -> int:
    directory = getattr(os, "O_DIRECTORY", 0)
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    if (
        not directory
        or not nofollow
        or os.open not in getattr(os, "supports_dir_fd", set())
    ):
        raise OSError("This platform cannot safely access signer history without following symbolic links.")
    return os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | directory | nofollow


def _open_absolute_directory(path: Path) -> int:
    """Open an absolute path without following symlinks below a trusted anchor.

    Android app sandboxes may permit access to HOME and Termux's temporary
    directory while denying an O_RDONLY open of filesystem root. Prefer those
    app-owned anchors when the target is beneath them. Descendants remain
    protected by component-wise O_NOFOLLOW opens through dir_fd. Conventional
    absolute paths outside those anchors retain root-based traversal.
    """
    path = Path(path).expanduser()
    if not path.is_absolute() or any(part in ("", ".", "..") for part in path.parts[1:]):
        raise OSError("Signer history requires a safe absolute configuration directory.")
    flags = _directory_flags()

    anchors: list[Path] = []
    try:
        anchors.append(Path.home().expanduser())
    except (RuntimeError, OSError):
        pass
    try:
        anchors.append(Path(tempfile.gettempdir()))
    except (OSError, RuntimeError):
        pass
    prefix = os.environ.get("PREFIX", "")
    if prefix:
        anchors.append(Path(prefix).expanduser())

    anchor = Path(os.sep)
    remaining = path.parts[1:]
    seen: set[str] = set()
    for candidate in anchors:
        if not candidate.is_absolute() or candidate.is_symlink():
            continue
        candidate_key = os.fspath(candidate)
        if candidate_key in seen:
            continue
        seen.add(candidate_key)
        try:
            relative = path.relative_to(candidate)
        except ValueError:
            continue
        anchor = candidate
        remaining = relative.parts
        break

    descriptor = os.open(os.fspath(anchor), flags)
    try:
        for part in remaining:
            child = os.open(part, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        info = os.fstat(descriptor)
        if not stat.S_ISDIR(info.st_mode):
            raise OSError("Signer history configuration root is not a directory.")
        if info.st_uid != os.getuid():
            raise OSError("Signer history configuration root has an unexpected owner.")
        return descriptor
    except Exception:
        os.close(descriptor)
        raise


def _open_history_directory(config_root: Path, create: bool) -> int | None:
    root_fd = _open_absolute_directory(Path(config_root))
    try:
        name = "signer-rotations"
        flags = _directory_flags()
        try:
            directory_fd = os.open(name, flags, dir_fd=root_fd)
        except FileNotFoundError:
            if not create:
                return None
            try:
                os.mkdir(name, 0o700, dir_fd=root_fd)
            except FileExistsError:
                pass
            directory_fd = os.open(name, flags, dir_fd=root_fd)
        info = os.fstat(directory_fd)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
            os.close(directory_fd)
            raise OSError("Signer rotation history directory has an unexpected owner or type.")
        # Tighten permissions on an existing directory before using it.
        os.fchmod(directory_fd, 0o700)
        return directory_fd
    finally:
        os.close(root_fd)


def _validate_timestamp(value: object) -> str:
    if not isinstance(value, str) or not value or len(value) > 40:
        raise ValueError("Signer rotation history contains an invalid timestamp.")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("Signer rotation history contains an invalid timestamp.") from exc
    if parsed.tzinfo is None:
        raise ValueError("Signer rotation history timestamps must include a timezone.")
    return value


def _validated_record(item: object) -> dict:
    if not isinstance(item, dict):
        raise ValueError("Signer rotation history contains an invalid record.")
    old_value = normalize_fingerprint(item.get("old_sha256", ""))
    new_value = normalize_fingerprint(item.get("new_sha256", ""))
    if old_value == new_value:
        raise ValueError("Signer rotation history contains a record without a fingerprint change.")
    expected_action = "initial_pin" if not old_value else "cleared" if not new_value else "rotation"
    action = item.get("action")
    if action != expected_action:
        raise ValueError("Signer rotation history action does not match its fingerprints.")
    return {
        "at": _validate_timestamp(item.get("at")),
        "action": expected_action,
        "old_sha256": old_value,
        "new_sha256": new_value,
    }


def read_rotation_history(config_root: Path, slug: str) -> list[dict]:
    filename = _history_name(slug)
    try:
        directory_fd = _open_history_directory(Path(config_root), create=False)
    except FileNotFoundError:
        return []
    if directory_fd is None:
        return []
    fd = -1
    try:
        flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(filename, flags, dir_fd=directory_fd)
        except FileNotFoundError:
            return []
        info = os.fstat(fd)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_mode & 0o077
            or info.st_size > MAX_HISTORY_BYTES
        ):
            raise ValueError("Signer rotation history is not a private, regular, bounded file.")
        with os.fdopen(fd, "rb") as stream:
            fd = -1
            data = stream.read(MAX_HISTORY_BYTES + 1)
        if len(data) > MAX_HISTORY_BYTES:
            raise ValueError("Signer rotation history exceeds its storage limit.")
        try:
            payload = json.loads(data.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError("Signer rotation history is malformed.") from exc
        if not isinstance(payload, list) or len(payload) > MAX_HISTORY_ENTRIES:
            raise ValueError("Signer rotation history has an unsupported format or size.")
        return [_validated_record(item) for item in payload]
    finally:
        if fd >= 0:
            os.close(fd)
        os.close(directory_fd)


def make_rotation_record(old_sha256: str, new_sha256: str) -> dict:
    old_value = normalize_fingerprint(old_sha256)
    new_value = normalize_fingerprint(new_sha256)
    if old_value == new_value:
        raise ValueError("Signer pin history records require an actual fingerprint change.")
    action = "initial_pin" if not old_value else "cleared" if not new_value else "rotation"
    return {
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "action": action,
        "old_sha256": old_value,
        "new_sha256": new_value,
    }


def write_rotation_history(config_root: Path, slug: str, entries: list[dict]) -> None:
    filename = _history_name(slug)
    if not isinstance(entries, list) or len(entries) > MAX_HISTORY_ENTRIES:
        raise ValueError("Signer rotation history exceeds the supported entry limit.")
    validated = [_validated_record(item) for item in entries]
    data = (json.dumps(validated, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if len(data) > MAX_HISTORY_BYTES:
        raise ValueError("Signer rotation history exceeds its storage limit.")

    directory_fd = _open_history_directory(Path(config_root), create=True)
    assert directory_fd is not None
    temporary = f".{filename}.tmp-{os.getpid()}-{secrets.token_hex(8)}"
    fd = -1
    try:
        try:
            current = os.stat(filename, dir_fd=directory_fd, follow_symlinks=False)
        except FileNotFoundError:
            current = None
        if current is not None and (
            not stat.S_ISREG(current.st_mode)
            or current.st_uid != os.getuid()
            or current.st_mode & 0o077
        ):
            raise OSError("Refusing to replace a non-private or non-regular signer history file.")

        flags = (
            os.O_WRONLY | os.O_CREAT | os.O_EXCL
            | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
        )
        fd = os.open(temporary, flags, 0o600, dir_fd=directory_fd)
        with os.fdopen(fd, "wb") as stream:
            fd = -1
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        # Both names are resolved relative to the already-open, symlink-safe
        # directory descriptor. Replacing a raced-in symlink cannot follow it.
        os.replace(temporary, filename, src_dir_fd=directory_fd, dst_dir_fd=directory_fd)
        try:
            os.fsync(directory_fd)
        except OSError:
            # Some Android filesystems do not support fsync on directories.
            pass
    except Exception:
        if fd >= 0:
            os.close(fd)
        try:
            os.unlink(temporary, dir_fd=directory_fd)
        except OSError:
            pass
        raise
    finally:
        os.close(directory_fd)
