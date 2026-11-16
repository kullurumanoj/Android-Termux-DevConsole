def _safe_artifact_relative_path(value: object) -> bool:
    """Accept only relative output paths contained by the selected build worktree."""
    if not isinstance(value, str) or not value or len(value) > 300 or "\\" in value or "\x00" in value:
        return False
    parts = value.split("/")
    return not value.startswith("/") and all(part not in ("", ".", "..") for part in parts)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _snapshot_job_artifacts(job: dict) -> None:
    """Snapshot configured output hashes immediately before the build worker starts."""
    context = _safe_job_context(job.get("context", {}))
    build_dir = context.get("build_dir", "")
    snapshots = []
    if build_dir:
        try:
            root = Path(build_dir).resolve()
            for candidate in context.get("artifact_candidates", []):
                relative = candidate["relative_path"]
                try:
                    raw = root / relative
                    path = raw.resolve()
                    if raw.is_symlink() or not _path_is_within(path, root) or not path.is_file():
                        snapshots.append({"relative_path": relative, "exists": False})
                        continue
                    stat = path.stat()
                    snapshots.append({"relative_path": relative, "exists": True,
                                       "size_bytes": stat.st_size, "mtime_ns": stat.st_mtime_ns,
                                       "sha256": _sha256_file(path)})
                except (OSError, ValueError):
                    snapshots.append({"relative_path": relative, "exists": False})
        except OSError:
            snapshots = []
    context["build_started_at"] = now_iso()
    context["build_started_ns"] = time.time_ns()
    context["artifact_snapshot"] = snapshots
    with JOBS_LOCK:
        current = JOBS.get(job.get("id"))
        if current is not None:
            current["context"] = _safe_job_context(context)


def _artifact_validator_path() -> Path | None:
    """Find the bundled validator in either source-checkout or installed layout."""
    candidates = (
        ROOT / "tools" / "artifact_validation.py",
        ROOT.parent / "tools" / "artifact_validation.py",
    )
    for candidate in candidates:
        if candidate.is_file() and not candidate.is_symlink():
            return candidate
    return None


def _validate_job_artifact(path: Path, label: str, context: dict) -> dict:
    """Run the shared APK/AAB validator; missing validation tooling stays explicit."""
    helper = _artifact_validator_path()
    if helper is None:
        return {"state": "incomplete_validation", "errors": ["The DevConsole artifact validator is missing."]}
    kind = "aab" if label == "Release AAB" or path.suffix.lower() == ".aab" else "apk"
    release_artifact = label in ("Release APK", "Release AAB")
    command = [sys.executable, str(helper), "--kind", kind, "--path", str(path)]
    # A production-certificate pin applies only to Release outputs. Debug builds
    # use a different debug key and must not be rejected by the release pin.
    if release_artifact and context.get("expected_signer_sha256"):
        command.extend(["--expected-signer", context["expected_signer_sha256"]])
    if context.get("expected_package"):
        command.extend(["--expected-package", context["expected_package"]])
    if context.get("expected_version_name"):
        command.extend(["--expected-version-name", context["expected_version_name"]])
    if context.get("expected_version_code"):
        command.extend(["--expected-version-code", context["expected_version_code"]])
    if release_artifact:
        command.extend(["--require-signature", "--require-metadata", "--require-release-tools"])
        if context.get("bundletool_path"):
            command.extend(["--bundletool-path", context["bundletool_path"]])
        if context.get("bundletool_sha256"):
            command.extend(["--bundletool-sha256", context["bundletool_sha256"]])
    try:
        completed = subprocess.run(
            command, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=180, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"state": "incomplete_validation", "errors": [f"Artifact validation could not complete: {type(exc).__name__}."]}
    try:
        result = json.loads(completed.stdout)
    except (TypeError, ValueError):
        result = {}
    allowed_states = ("fully_validated", "signature_valid", "structurally_valid",
                      "incomplete_validation", "invalid")
    if not isinstance(result, dict) or result.get("state") not in allowed_states:
        return {"state": "incomplete_validation", "errors": ["Artifact validator returned no recognized result."]}
    if completed.returncode not in (0, 1, 2):
        result["state"] = "incomplete_validation"
        result.setdefault("errors", []).append("Artifact validator exited unexpectedly.")
    return result


def _safe_validation_result(value: object) -> dict:
    """Persist only bounded, non-secret validation fields in job history."""
    if not isinstance(value, dict):
        return {}
    checks = value.get("checks", {})
    return {
        "checks": {str(key)[:40]: str(item)[:40] for key, item in checks.items()}
            if isinstance(checks, dict) else {},
        "missing_tools": [str(item)[:100] for item in value.get("missing_tools", [])[:12]]
            if isinstance(value.get("missing_tools"), list) else [],
        "errors": [str(item)[:300] for item in value.get("errors", [])[:8]]
            if isinstance(value.get("errors"), list) else [],
        "package_id": str(value.get("package_id", ""))[:160],
        "version_code": str(value.get("version_code", ""))[:40],
        "version_name": str(value.get("version_name", ""))[:80],
        "signer_sha256": str(value.get("signer_sha256", ""))[:64],
    }


def _collect_job_artifacts(job: dict) -> list[dict]:
    """Return changed files with per-job provenance and shared validator results."""
    context = _safe_job_context(job.get("context", {}))
    build_dir = context.get("build_dir", "")
    if not build_dir:
        return []
    try:
        root = Path(build_dir).resolve()
    except OSError:
        return []
    previous = {item["relative_path"]: item for item in context.get("artifact_snapshot", [])}
    artifacts = []
    for candidate in context.get("artifact_candidates", []):
        relative = candidate["relative_path"]
        try:
            raw = root / relative
            path = raw.resolve()
            if raw.is_symlink() or not _path_is_within(path, root) or not path.is_file():
                continue
            stat = path.stat()
            digest = _sha256_file(path)
            before = previous.get(relative, {"exists": False})
            if before.get("exists") and before.get("sha256") == digest:
                continue
            validation = _validate_job_artifact(path, candidate["label"], context)
            artifacts.append({
                "job_id": str(job.get("id", "")), "label": candidate["label"],
                "filename": path.name, "relative_path": relative,
                "size_bytes": stat.st_size, "sha256": digest, "mtime_ns": stat.st_mtime_ns,
                "repository": context.get("github_repo", "")[:200],
                "branch": context.get("branch", "")[:240],
                "commit": context.get("commit", "")[:40],
                "task": context.get("task", "")[:20],
                "variant": candidate["label"][:80],
                "started_at": context.get("build_started_at", job.get("started_at", "")),
                "finished_at": job.get("finished_at") or now_iso(),
                "validation_state": str(validation.get("state", "incomplete_validation"))[:40],
                "validation": _safe_validation_result(validation),
                "provenance_state": "created_or_changed_by_this_job",
            })
        except (OSError, ValueError):
            continue
    return artifacts


def _write_artifact_manifest(state_root: Path, job: dict, artifacts: list[dict]) -> str:
    """Persist per-job provenance before publishing downloadable artifact records."""
    directory = state_root / "artifact-manifests"
    directory.mkdir(parents=True, exist_ok=True)
    os.chmod(state_root, 0o700)
    os.chmod(directory, 0o700)
    job_id = str(job.get("id", ""))
    if not re.fullmatch(r"[a-f0-9-]{36}", job_id):
        raise ValueError("Invalid job identifier for artifact manifest.")
    target = directory / (job_id + ".json")
    payload = {
        "schema": 1, "job_id": job_id,
        "repository": job.get("context", {}).get("github_repo", ""),
        "branch": job.get("context", {}).get("branch", ""),
        "commit": job.get("context", {}).get("commit", ""),
        "task": job.get("context", {}).get("task", ""),
        "started_at": job.get("context", {}).get("build_started_at", job.get("started_at", "")),
        "finished_at": job.get("finished_at", ""),
        "artifacts": artifacts,
    }
    temporary = target.with_name(target.name + ".tmp-" + uuid.uuid4().hex)
    try:
        temporary.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
        os.chmod(temporary, 0o600)
        os.replace(temporary, target)
        os.chmod(target, 0o600)
    finally:
        temporary.unlink(missing_ok=True)
    return str(target)




def _safe_job_artifacts(value: object) -> list[dict]:
    """Validate the small artifact records restored from the private history index."""
    if not isinstance(value, list):
        return []
    safe = []
    for item in value[:6]:
        if not isinstance(item, dict):
            continue
        label, filename, relative = item.get("label"), item.get("filename"), item.get("relative_path")
        size = item.get("size_bytes")
        if (not isinstance(label, str) or not label or len(label) > 80
                or not isinstance(filename, str) or not filename or len(filename) > 255
                or Path(filename).name != filename or "/" in filename or "\\" in filename
                or not isinstance(relative, str) or not relative or len(relative) > 300 or "\\" in relative
                or not isinstance(size, int) or isinstance(size, bool) or size < 0):
            continue
        relative_path = Path(relative)
        if relative_path.is_absolute() or not relative_path.parts or ".." in relative_path.parts:
            continue
        digest = item.get("sha256", "")
        job_id = item.get("job_id", "")
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            continue
        if not isinstance(job_id, str) or not re.fullmatch(r"[a-f0-9-]{36}", job_id):
            continue
        safe.append({
            "label": label, "filename": filename, "relative_path": relative,
            "size_bytes": size, "job_id": job_id, "sha256": digest,
            "mtime_ns": item.get("mtime_ns", 0),
            "repository": str(item.get("repository", ""))[:200],
            "branch": str(item.get("branch", ""))[:240],
            "commit": str(item.get("commit", ""))[:40],
            "task": str(item.get("task", ""))[:20],
            "variant": str(item.get("variant", ""))[:80],
            "started_at": str(item.get("started_at", ""))[:40],
            "finished_at": str(item.get("finished_at", ""))[:40],
            "validation_state": str(item.get("validation_state", "not_verified"))[:40],
            "validation": _safe_validation_result(item.get("validation", {})),
            "provenance_state": str(item.get("provenance_state", ""))[:60],
        })
    return safe


