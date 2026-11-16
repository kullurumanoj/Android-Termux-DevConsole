#!/usr/bin/env python3
"""Project execution trust for DevConsole. This is consent, not an OS sandbox."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = 1
PROFILE_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
IGNORED_GENERATED_DIRS = frozenset({".gradle", ".kotlin", ".idea", ".cache", "build", "out", "target", "node_modules", "coverage"})


def _git(project: Path, *args: str) -> str:
    """Read Git state or fail closed; an unavailable status is not a clean tree."""
    try:
        result = subprocess.run(
            ["git", "-C", str(project), *args], capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=15,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise OSError("Could not verify the project working-tree state for trust.") from exc
    if result.returncode != 0:
        raise OSError("Could not verify the project working-tree state for trust.")
    return result.stdout


def _directory_open_flags() -> int:
    """Return flags that make every directory traversal component no-follow."""
    directory = getattr(os, "O_DIRECTORY", 0)
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    if (
        not directory or not nofollow
        or os.open not in getattr(os, "supports_dir_fd", set())
        or os.stat not in getattr(os, "supports_dir_fd", set())
        or os.stat not in getattr(os, "supports_follow_symlinks", set())
        or os.readlink not in getattr(os, "supports_dir_fd", set())
    ):
        raise OSError("This platform cannot safely fingerprint project paths without following symlinked parents.")
    return os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | directory | nofollow


def _open_absolute_directory(path: Path) -> int:
    """Open a resolved directory without following links, even when Android hides /."""
    if not path.is_absolute():
        raise OSError("The project path must be absolute for safe trust fingerprinting.")
    canonical = path.resolve(strict=True)
    parts = canonical.parts
    flags = _directory_open_flags()
    last_permission_error = None

    # Some Android/Termux builds allow access to an app-owned project path but
    # deny opening the filesystem root itself. Start at the highest ancestor
    # this process can open, then walk every remaining component relative to
    # that pinned descriptor with O_NOFOLLOW. If an ancestor cannot be opened
    # or traversed, retry from the next deeper canonical ancestor.
    for anchor_end in range(1, len(parts) + 1):
        anchor = Path(*parts[:anchor_end])
        try:
            descriptor = os.open(anchor, flags)
        except PermissionError as exc:
            last_permission_error = exc
            continue

        try:
            for part in parts[anchor_end:]:
                if part in ("", ".", ".."):
                    raise OSError("The project directory path is unsafe.")
                child = os.open(part, flags, dir_fd=descriptor)
                os.close(descriptor)
                descriptor = child
            if not stat.S_ISDIR(os.fstat(descriptor).st_mode):
                raise OSError("The project root is not a directory.")
            return descriptor
        except PermissionError as exc:
            os.close(descriptor)
            last_permission_error = exc
            continue
        except Exception:
            os.close(descriptor)
            raise

    if last_permission_error is not None:
        raise last_permission_error
    raise OSError("Could not safely open the project directory.")


def _open_project_directory(root_fd: int, parts: tuple[str, ...] | list[str]) -> int:
    """Open a directory below root_fd without following any component symlink."""
    flags = _directory_open_flags()
    descriptor = os.dup(root_fd)
    try:
        for part in parts:
            if part in ("", ".", "..") or "/" in part:
                raise OSError("An untracked project path contains an unsafe directory component.")
            child = os.open(part, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        return descriptor
    except Exception:
        os.close(descriptor)
        raise


def _verify_project_directory(
    root_fd: int, parts: tuple[str, ...] | list[str], expected_stat: os.stat_result,
) -> None:
    """Reject a directory that was replaced or redirected during file hashing."""
    descriptor = _open_project_directory(root_fd, parts)
    try:
        current = os.fstat(descriptor)
        if (current.st_dev, current.st_ino) != (expected_stat.st_dev, expected_stat.st_ino):
            raise OSError("An untracked project directory changed while its trust fingerprint was calculated.")
    finally:
        os.close(descriptor)


def _hash_regular_file(parent_fd: int, name: str, expected_stat: os.stat_result) -> bytes:
    """Hash a regular file relative to a pinned parent directory descriptor."""
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(name, flags, dir_fd=parent_fd)
    except OSError as exc:
        raise OSError("An untracked project file changed while its trust fingerprint was calculated.") from exc
    digest = hashlib.sha256()
    actual_size = 0
    owned_descriptor = descriptor
    try:
        stream = os.fdopen(descriptor, "rb")
        owned_descriptor = -1
        with stream:
            opened_stat = os.fstat(stream.fileno())
            stable_fields = ("st_dev", "st_ino", "st_mode", "st_size", "st_mtime_ns", "st_ctime_ns")
            if (
                not stat.S_ISREG(opened_stat.st_mode)
                or any(getattr(opened_stat, field) != getattr(expected_stat, field) for field in stable_fields)
            ):
                raise OSError("An untracked project file changed while its trust fingerprint was calculated.")
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                actual_size += len(chunk)
                if actual_size > 64 * 1024 * 1024:
                    raise OSError("An untracked file changed or exceeded the trust-fingerprint limit.")
                digest.update(chunk)
            final_stat = os.fstat(stream.fileno())
            path_stat = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
            if (
                actual_size != opened_stat.st_size
                or any(getattr(opened_stat, field) != getattr(final_stat, field) for field in stable_fields)
                or any(getattr(final_stat, field) != getattr(path_stat, field) for field in stable_fields)
            ):
                raise OSError("An untracked project file changed while its trust fingerprint was calculated.")
    finally:
        if owned_descriptor >= 0:
            os.close(owned_descriptor)
    return digest.digest()


def _untracked_content_fingerprint(project: Path) -> str:
    """Hash untracked and relevant ignored files, excluding standard generated trees."""
    try:
        # Ignored project files can still be loaded by Gradle, so include them.
        # Generated build/cache trees are excluded to avoid revoking trust after each build.
        common = ["git", "-C", str(project), "ls-files", "--others"]
        visible = subprocess.run(
            [*common, "--exclude-standard", "-z"],
            capture_output=True, timeout=30, check=False,
        )
        ignored = subprocess.run(
            [*common, "--ignored", "--exclude-standard", "-z"],
            capture_output=True, timeout=30, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise OSError("Could not inspect untracked project files for trust.") from exc
    if visible.returncode != 0 or ignored.returncode != 0:
        raise OSError("Could not list untracked project files for trust.")
    def is_generated_output(raw_path: bytes) -> bool:
        return bool(set(Path(os.fsdecode(raw_path)).parts) & IGNORED_GENERATED_DIRS)

    # Filter standard generated trees from both normal untracked files and
    # ignored files. Some Gradle projects have no .gitignore rule for app/build;
    # those outputs must not revoke consent after a successful build.
    visible_paths = [
        item for item in visible.stdout.split(b"\\0")
        if item and not is_generated_output(item)
    ]
    ignored_paths = [
        item for item in ignored.stdout.split(b"\\0")
        if item and not is_generated_output(item)
    ]
    paths = sorted(set(visible_paths + ignored_paths))
    if len(paths) > 10000:
        raise OSError("Too many untracked files to fingerprint safely; remove generated files or add intended sources to Git.")
    root = project.resolve(strict=True)
    root_fd = _open_absolute_directory(root)
    try:
        root_stat = os.fstat(root_fd)
        digest = hashlib.sha256()
        total_bytes = 0
        for raw_path in paths:
            relative = Path(os.fsdecode(raw_path))
            if relative.is_absolute() or any(part in ("", ".", "..") for part in relative.parts):
                raise OSError("An untracked project path is unsafe; trust was not granted.")
            if not relative.parts:
                raise OSError("An untracked project path is empty; trust was not granted.")

            try:
                parent_fd = _open_project_directory(root_fd, relative.parts[:-1])
            except OSError as exc:
                raise OSError("An untracked project path contains a symlink or changed parent; trust was not granted.") from exc
            try:
                parent_stat = os.fstat(parent_fd)
                try:
                    metadata = os.stat(relative.name, dir_fd=parent_fd, follow_symlinks=False)
                except OSError as exc:
                    raise OSError("An untracked project file changed while its trust fingerprint was calculated.") from exc
                digest.update(raw_path + b"\0")
                digest.update(str(metadata.st_mode & 0o7777).encode("ascii") + b"\0")

                if stat.S_ISLNK(metadata.st_mode):
                    try:
                        target = os.readlink(relative.name, dir_fd=parent_fd)
                        after_link_stat = os.stat(relative.name, dir_fd=parent_fd, follow_symlinks=False)
                        resolved_target = (root / relative).resolve(strict=True)
                        target_relative = resolved_target.relative_to(root)
                    except (OSError, ValueError, RuntimeError) as exc:
                        raise OSError("An untracked symlink is dangling or resolves outside the project; trust was not granted.") from exc
                    if (
                        (metadata.st_dev, metadata.st_ino) != (after_link_stat.st_dev, after_link_stat.st_ino)
                        or target != os.readlink(relative.name, dir_fd=parent_fd)
                        or not stat.S_ISLNK(after_link_stat.st_mode)
                    ):
                        raise OSError("An untracked symlink changed while its trust fingerprint was calculated.")
                    if not target_relative.parts:
                        raise OSError("An untracked symlink must resolve to a regular file inside the project.")
                    try:
                        target_parent_fd = _open_project_directory(root_fd, target_relative.parts[:-1])
                    except OSError as exc:
                        raise OSError("An untracked symlink target contains a symlink or changed parent; trust was not granted.") from exc
                    try:
                        target_parent_stat = os.fstat(target_parent_fd)
                        try:
                            target_stat = os.stat(target_relative.name, dir_fd=target_parent_fd, follow_symlinks=False)
                        except OSError as exc:
                            raise OSError("An untracked symlink target changed while its trust fingerprint was calculated.") from exc
                        if not stat.S_ISREG(target_stat.st_mode):
                            raise OSError("Untracked symlinks must resolve to regular files inside the project.")
                        if target_stat.st_size > 64 * 1024 * 1024:
                            raise OSError("An untracked symlink target exceeds the 64 MiB trust-fingerprint limit.")
                        total_bytes += target_stat.st_size
                        if total_bytes > 256 * 1024 * 1024:
                            raise OSError("Untracked project files exceed the 256 MiB trust-fingerprint limit.")
                        digest.update(b"symlink\0" + os.fsencode(target) + b"\0")
                        digest.update(_hash_regular_file(target_parent_fd, target_relative.name, target_stat))
                        _verify_project_directory(root_fd, target_relative.parts[:-1], target_parent_stat)
                    finally:
                        os.close(target_parent_fd)
                    final_link_stat = os.stat(relative.name, dir_fd=parent_fd, follow_symlinks=False)
                    final_target = os.readlink(relative.name, dir_fd=parent_fd)
                    if (
                        (metadata.st_dev, metadata.st_ino) != (final_link_stat.st_dev, final_link_stat.st_ino)
                        or target != final_target
                    ):
                        raise OSError("An untracked symlink changed while its trust fingerprint was calculated.")
                    _verify_project_directory(root_fd, relative.parts[:-1], parent_stat)
                    continue

                if not stat.S_ISREG(metadata.st_mode):
                    raise OSError("An untracked project entry is not a regular file or symlink; trust was not granted.")
                if metadata.st_size > 64 * 1024 * 1024:
                    raise OSError("An untracked file exceeds the 64 MiB trust-fingerprint limit.")
                total_bytes += metadata.st_size
                if total_bytes > 256 * 1024 * 1024:
                    raise OSError("Untracked project files exceed the 256 MiB trust-fingerprint limit.")
                digest.update(b"file\0" + _hash_regular_file(parent_fd, relative.name, metadata))
                _verify_project_directory(root_fd, relative.parts[:-1], parent_stat)
            finally:
                os.close(parent_fd)

        # Re-open the project path to ensure its directory was not replaced mid-scan.
        current_root_fd = _open_absolute_directory(root)
        try:
            current_root_stat = os.fstat(current_root_fd)
            if (root_stat.st_dev, root_stat.st_ino) != (current_root_stat.st_dev, current_root_stat.st_ino):
                raise OSError("The project root changed while its trust fingerprint was calculated.")
        finally:
            os.close(current_root_fd)
        return digest.hexdigest()
    finally:
        os.close(root_fd)

def working_tree_fingerprint(project_dir: str | Path) -> str:
    """Fingerprint tracked edits plus untracked file contents and symlink targets."""
    project = Path(project_dir).expanduser()
    status = _git(project, "status", "--porcelain=v1", "--untracked-files=all")
    diff = _git(project, "diff", "--binary", "HEAD", "--")
    staged = _git(project, "diff", "--cached", "--binary", "--")
    untracked = _untracked_content_fingerprint(project)
    data = (status + "\0" + diff + "\0" + staged + "\0" + untracked).encode("utf-8", errors="replace")
    return hashlib.sha256(data).hexdigest()


def identity_payload(repository: str, branch: str, commit: str, project_dir: str | Path) -> dict:
    commit = str(commit or "").lower()
    if not SHA_RE.fullmatch(commit):
        raise ValueError("The selected build worktree has no verified 40-character commit SHA.")
    if not isinstance(repository, str) or not repository.strip() or len(repository) > 512:
        raise ValueError("The project repository identity is missing or invalid.")
    if not isinstance(branch, str) or not branch.strip() or len(branch) > 240:
        raise ValueError("The selected project branch is missing or invalid.")
    return {
        "repository": repository.strip()[:512],
        "branch": branch.strip()[:240],
        "commit": commit,
        "working_tree_sha256": working_tree_fingerprint(project_dir),
    }


def identity_fingerprint(repository: str, branch: str, commit: str, project_dir: str | Path) -> str:
    canonical = json.dumps(
        identity_payload(repository, branch, commit, project_dir),
        sort_keys=True, separators=(",", ":"), ensure_ascii=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _trust_path(config_root: str | Path, profile_slug: str) -> Path:
    if not PROFILE_RE.fullmatch(profile_slug or ""):
        raise ValueError("The project profile identifier is invalid.")
    root = Path(config_root).expanduser()
    trust_dir = root / "trust"
    if trust_dir.is_symlink():
        raise ValueError("The project trust directory is not a safe local directory.")
    trust_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(root, 0o700)
    os.chmod(trust_dir, 0o700)
    path = trust_dir / (profile_slug + ".json")
    if path.is_symlink():
        raise ValueError("The project trust record is a symbolic link.")
    return path


def read_trust_record(config_root: str | Path, profile_slug: str) -> dict:
    path = _trust_path(config_root, profile_slug)
    try:
        if not path.is_file() or path.stat().st_size > 16 * 1024:
            return {}
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError, json.JSONDecodeError):
        return {}


def project_trust_status(
    config_root: str | Path, profile_slug: str, repository: str,
    branch: str, commit: str, project_dir: str | Path,
) -> dict:
    try:
        details = identity_payload(repository, branch, commit, project_dir)
        fingerprint = identity_fingerprint(repository, branch, commit, project_dir)
    except (ValueError, OSError) as exc:
        return {
            "trusted": False, "identity": "",
            "repository": str(repository or "")[:512],
            "branch": str(branch or "")[:240], "commit": str(commit or "")[:40],
            "reason": str(exc), "accepted_at": "",
        }
    try:
        record = read_trust_record(config_root, profile_slug)
        reason = "Trust has not been granted for this repository, branch and commit."
    except ValueError as exc:
        record = {}
        reason = str(exc)
    stored = record.get("identity")
    trusted = (
        record.get("schema") == SCHEMA_VERSION
        and isinstance(stored, str)
        and hashlib.sha256(stored.encode("utf-8")).digest()
        == hashlib.sha256(fingerprint.encode("utf-8")).digest()
    )
    if trusted:
        reason = "The current project identity matches the explicitly accepted trust record."
    elif stored:
        reason = "The repository, branch, commit or working-tree changes since trust was granted."
    return {
        "trusted": trusted, "identity": fingerprint, **details,
        "reason": reason,
        "accepted_at": str(record.get("accepted_at", ""))[:40] if trusted else "",
    }


def accept_project_trust(
    config_root: str | Path, profile_slug: str, repository: str,
    branch: str, commit: str, project_dir: str | Path, expected_identity: str,
) -> dict:
    current = project_trust_status(
        config_root, profile_slug, repository, branch, commit, project_dir
    )
    if (
        not current.get("identity")
        or not isinstance(expected_identity, str)
        or hashlib.sha256(current["identity"].encode("utf-8")).digest()
        != hashlib.sha256(expected_identity.encode("utf-8")).digest()
    ):
        raise ValueError("The project changed while trust confirmation was open. Review the current repository, branch and commit again.")
    path = _trust_path(config_root, profile_slug)
    record = {
        "schema": SCHEMA_VERSION, "identity": current["identity"],
        "repository": current["repository"], "branch": current["branch"],
        "commit": current["commit"],
        "working_tree_sha256": current["working_tree_sha256"],
        "accepted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "consent": "project-controlled-build-code-execution",
    }
    fd, temporary = tempfile.mkstemp(prefix=path.name + ".tmp-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(record, stream, sort_keys=True, separators=(",", ":"))
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
        os.chmod(path, 0o600)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    return project_trust_status(
        config_root, profile_slug, repository, branch, commit, project_dir
    )


def reset_project_trust(config_root: str | Path, profile_slug: str) -> None:
    path = _trust_path(config_root, profile_slug)
    if path.exists() and not path.is_symlink():
        path.unlink()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("status", "accept", "reset"):
        item = sub.add_parser(command)
        item.add_argument("--config-root", required=True)
        item.add_argument("--profile", required=True)
        if command != "reset":
            item.add_argument("--repo", required=True)
            item.add_argument("--branch", required=True)
            item.add_argument("--commit", required=True)
            item.add_argument("--project-dir", required=True)
            item.add_argument("--json", action="store_true")
        if command == "accept":
            item.add_argument("--identity", required=True)
    args = parser.parse_args()
    try:
        if args.command == "reset":
            reset_project_trust(args.config_root, args.profile)
            return 0
        result = project_trust_status(
            args.config_root, args.profile, args.repo, args.branch,
            args.commit, args.project_dir,
        )
        if args.command == "accept":
            result = accept_project_trust(
                args.config_root, args.profile, args.repo, args.branch,
                args.commit, args.project_dir, args.identity,
            )
        if args.json:
            print(json.dumps(result, sort_keys=True))
        return 0 if result.get("trusted") else 3
    except (OSError, ValueError) as exc:
        print("Project trust error: " + str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
