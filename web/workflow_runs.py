"""Pure GitHub Actions run URL validation and dispatch correlation."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from urllib.parse import urlparse


def safe_remote_run_url(value: object, run_id: object = None) -> str | None:
    """Accept only canonical GitHub Actions run URLs whose numeric ID matches."""
    if not isinstance(value, str) or len(value) > 500 or run_id is None:
        return None
    run_id_text = str(run_id)
    if not run_id_text.isdigit():
        return None
    try:
        parsed = urlparse(value)
    except ValueError:
        return None
    if (
        parsed.scheme != "https"
        or parsed.netloc.lower() != "github.com"
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        return None
    match = re.fullmatch(
        r"/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/actions/runs/([0-9]+)",
        parsed.path,
    )
    if not match or match.group(1) != run_id_text:
        return None
    return f"https://github.com{parsed.path}"


def match_dispatched_workflow_run(
    runs: object, previous_run_ids: set[str], branch: str, dispatch_started_at: datetime
) -> dict | None:
    """Find only a new workflow_dispatch run for the selected branch and dispatch window."""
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
        safe_url = safe_remote_run_url(item.get("url"), run_id)
        if not safe_url:
            continue
        matched = dict(item)
        matched["url"] = safe_url
        matches.append((created_at, matched))
    if not matches:
        return None
    return min(matches, key=lambda pair: pair[0])[1]
