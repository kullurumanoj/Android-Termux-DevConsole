#!/usr/bin/env python3
"""Project execution trust for DevConsole. This is consent, not an OS sandbox."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = 1
PROFILE_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
SHA_RE = re.compile(r"^[0-9a-f]{40}$")


def _git(project: Path, *args: str) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", str(project), *args], capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=15,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout if result.returncode == 0 else ""


def working_tree_fingerprint(project_dir: str | Path) -> str:
    """Fingerprint staged and unstaged tracked edits plus untracked paths."""
    project = Path(project_dir).expanduser()
    status = _git(project, "status", "--porcelain=v1", "--untracked-files=all")
    diff = _git(project, "diff", "--binary", "HEAD", "--")
    staged = _git(project, "diff", "--cached", "--binary", "--")
    data = (status + "\0" + diff + "\0" + staged).encode("utf-8", errors="replace")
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
