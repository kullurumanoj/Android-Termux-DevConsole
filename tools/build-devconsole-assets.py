#!/usr/bin/env python3
"""Build or verify DevConsole runtime bundles from their ordered source sections."""
from __future__ import annotations

import argparse
import os
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CSS_PARTS = (
    "web/styles/00-base.css",
    "web/styles/10-motion-glass.css",
    "web/styles/20-product-components.css",
)
CLI_PARTS = (
    "bin/cli-src/00-bootstrap.sh",
    "bin/cli-src/10-project-and-gradle.sh",
    "bin/cli-src/20-signing-and-artifacts.sh",
    "bin/cli-src/30-github-release.sh",
    "bin/cli-src/40-terminal-and-operations.sh",
    "bin/cli-src/50-dashboard-and-entrypoint.sh",
)
SERVER_PARTS = (
    "web/server-src/00-imports-and-runtime-policy.py",
    "web/server-src/10-platform-profile-and-project-context.py",
    "web/server-src/20-artifact-validation-and-provenance.py",
    "web/server-src/30-job-history-persistence.py",
    "web/server-src/40-profile-and-jdk-state.py",
    "web/server-src/50-job-output-and-handler-core.py",
    "web/server-src/60-project-sync-and-remote-workflows.py",
    "web/server-src/70-http-read-routes-and-diagnostics.py",
    "web/server-src/80-http-write-routes-and-job-workers.py",
    "web/server-src/90-runtime-entrypoint.py",
)
JS_PARTS = (
    "web/studio-src/00-core.js",
    "web/studio-src/10-navigation-history.js",
    "web/studio-src/20-project-branch.js",
    "web/studio-src/30-jobs-and-jdk.js",
    "web/studio-src/40-build-and-results.js",
    "web/studio-src/50-updates-signing-backup.js",
    "web/studio-src/60-selectors.js",
    "web/studio-src/70-bindings-and-startup.js",
    "web/studio-src/80-init.js",
)
BUNDLES = (
    ("bin/android-devconsole", CLI_PARTS, 0o755),
    ("web/server.py", SERVER_PARTS, 0o644),
    ("web/studio.css", CSS_PARTS, 0o644),
    ("web/studio.js", JS_PARTS, 0o644),
)


def assemble(parts: tuple[str, ...]) -> bytes:
    chunks = []
    for relative in parts:
        path = ROOT / relative
        if path.is_symlink() or not path.is_file():
            raise FileNotFoundError(f"Missing or unsafe Studio source part: {relative}")
        data = path.read_bytes()
        if not data:
            raise ValueError(f"Studio source part is empty: {relative}")
        chunks.append(data)
    return b"".join(chunks)


def write_atomic(target: Path, payload: bytes, mode: int) -> None:
    if target.is_symlink() or (target.exists() and not target.is_file()):
        raise OSError(f"Refusing to replace a non-regular DevConsole bundle: {target}")
    temporary = target.with_name(f".{target.name}.tmp-{os.getpid()}-{secrets.token_hex(6)}")
    try:
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        descriptor = os.open(temporary, flags, 0o600)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, target)
    except Exception:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="fail if generated bundles are stale (default)")
    mode.add_argument("--write", action="store_true", help="atomically regenerate all runtime bundles")
    args = parser.parse_args()

    stale = []
    for output_name, source_parts, output_mode in BUNDLES:
        output = ROOT / output_name
        expected = assemble(source_parts)
        if args.write:
            write_atomic(output, expected, output_mode)
            print(f"UPDATED {output_name} ({len(expected)} bytes)")
        else:
            if output.is_symlink() or not output.is_file() or output.read_bytes() != expected:
                stale.append(output_name)
            else:
                print(f"OK {output_name} ({len(expected)} bytes)")
    if stale:
        print("DevConsole bundles are stale: " + ", ".join(stale), file=sys.stderr)
        print("Run: python3 tools/build-devconsole-assets.py --write", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
