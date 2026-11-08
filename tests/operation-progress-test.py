#!/usr/bin/env python3
"""Regression checks for the dashboard's persistent operation status UI."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
IMPORTER = (ROOT / "web" / "project_import.py").read_text(encoding="utf-8")
SERVER = (ROOT / "web" / "server.py").read_text(encoding="utf-8")

required_elements = (
    'id="operationDock"', 'id="operationTitle"', 'id="operationStatus"',
    'id="operationTask"', 'id="operationElapsed"', 'id="operationLastOutput"',
    'id="operationLog"',
)
for element in required_elements:
    if HTML.count(element) != 1:
        raise SystemExit("Expected exactly one " + element)

required_behaviours = (
    "function beginOperation(", "function updateOperation(",
    "updateOperation(job,purpose)", 'pollJob(started.job_id,"studio-update")',
    'beginOperation(purpose,purpose==="import"',
    'beginOperation("install","Opening Android Package Installer for "+label',
    'pollJob(started.job_id,"install")',
)
for behaviour in required_behaviours:
    if behaviour not in HTML:
        raise SystemExit("Missing operation progress behaviour: " + behaviour)

for style in (".operation-dock{", ".operation-dock[data-state=running]", "@media(prefers-reduced-motion:reduce)"):
    if style not in HTML:
        raise SystemExit("Missing shared responsive status style: " + style)

for importer_feature in ("def _stream_clone_output(", 'emit=log,', '"--progress"', "select.select("):
    if importer_feature not in IMPORTER:
        raise SystemExit("Missing streamed Git clone feature: " + importer_feature)

if 'JOBS[job_id]["status"] = "running"' not in SERVER:
    raise SystemExit("GitHub imports must change from queued to running.")
print("PASS: operation panel, update/import tracking, responsive states and live clone stream.")
