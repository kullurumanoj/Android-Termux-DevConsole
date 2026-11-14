#!/usr/bin/env python3
"""Ensure shipped DevConsole runtime bundles are the exact concatenation of maintained source sections."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
result = subprocess.run(
    [sys.executable, str(ROOT / "tools" / "build-devconsole-assets.py"), "--check"],
    cwd=ROOT,
    text=True,
    capture_output=True,
    check=False,
)
if result.returncode:
    sys.stderr.write(result.stdout)
    sys.stderr.write(result.stderr)
    raise SystemExit(result.returncode)
print(result.stdout, end="")
