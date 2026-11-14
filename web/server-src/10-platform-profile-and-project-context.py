def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _termux_external_apps_enabled() -> bool:
    properties = Path.home() / ".termux" / "termux.properties"
    enabled = False
    try:
        lines = properties.read_text(encoding="utf-8").splitlines()
    except OSError:
        return False
    for line in lines:
        stripped = line.lstrip()
        if not stripped or stripped.startswith("#"):
            continue
        key, separator, value = stripped.partition("=")
        if separator and key.strip() == "allow-external-apps":
            enabled = value.split("#", 1)[0].strip().lower() == "true"
    return enabled


def _device_readiness() -> dict:
    downloads = Path.home() / "storage" / "downloads"
    downloads_ready = downloads.is_dir() and os.access(downloads, os.W_OK)
    return {
        "termux_open_available": shutil.which("termux-open") is not None,
        "termux_reload_available": shutil.which("termux-reload-settings") is not None,
        "allow_external_apps": _termux_external_apps_enabled(),
        "downloads_ready": downloads_ready,
        "java_available": shutil.which("java") is not None,
        "keytool_available": shutil.which("keytool") is not None,
        "git_available": shutil.which("git") is not None,
        "ssh_available": shutil.which("ssh") is not None,
        "gh_available": shutil.which("gh") is not None,
    }


def _read_profile_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    try: lines = path.read_text(encoding="utf-8").splitlines()
    except OSError: return values
    for line in lines:
        match = re.match(r"^([A-Z][A-Z0-9_]*)=(.*)$", line.strip())
        if not match: continue
        key, raw = match.groups(); raw = raw.strip()
        if len(raw) >= 2 and raw[0] == raw[-1] == '"':
            value = raw[1:-1].replace(r'\"', '"').replace(r"\\", "\\")
        else:
            try:
                parsed = shlex.split(raw, posix=True); value = parsed[0] if parsed else ""
            except ValueError: value = raw
        values[key] = value
    return values

def _expand_path(value: str) -> str:
    home = str(Path.home())
    value = value.replace("${HOME}", home).replace("$HOME", home)
    if value == "~": value = home
    elif value.startswith("~/"): value = str(Path(home) / value[2:])
    return str(Path(value).expanduser()) if value else ""

def _active_profile(config_root: Path, profile_slug: str | None = None) -> tuple[Path | None, dict[str, str]]:
    profiles = config_root / "profiles"; candidate: Path | None = None
    if profile_slug is not None:
        if not isinstance(profile_slug, str) or not PROFILE_SLUG_RE.fullmatch(profile_slug):
            return None, {}
        try:
            selected_path = (profiles / f"{profile_slug}.conf").resolve()
            if selected_path.parent == profiles.resolve() and selected_path.suffix == ".conf" and selected_path.is_file():
                candidate = selected_path
        except OSError:
            candidate = None
    else:
        try:
            selected = (config_root / "active-profile").read_text(encoding="utf-8").strip()
            selected_path = Path(selected).resolve()
            if selected_path.parent == profiles.resolve() and selected_path.suffix == ".conf" and selected_path.is_file():
                candidate = selected_path
        except OSError: pass
    if candidate is None and profile_slug is None:
        try: candidate = sorted(profiles.glob("*.conf"))[0]
        except (OSError, IndexError): candidate = None
    if candidate is None: return None, {}
    values = _read_profile_file(candidate)
    state_file = config_root / "signing" / f"{candidate.stem}.conf"
    state_values = _read_profile_file(state_file)
    for key in ("SIGNING_MODE", "LOCAL_KEYSTORE_PATH", "LOCAL_KEY_ALIAS"):
        if key in state_values: values[key] = state_values[key]
    return candidate, values

def _run_capture(command: list[str], cwd: str | None = None, timeout: int = 12) -> subprocess.CompletedProcess:
    return subprocess.run(command, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, check=False)

def _git_output(project_dir: str, *args: str, timeout: int = 12) -> str:
    result = _run_capture(["git", "-C", project_dir, *args], timeout=timeout)
    return result.stdout.strip() if result.returncode == 0 else ""

def _path_is_within(candidate: Path, parent: Path) -> bool:
    try: candidate.relative_to(parent); return True
    except ValueError: return False

def _safe_job_context(value: object) -> dict:
    """Allowlist metadata for history; secret values and runtime handles never enter the index."""
    if not isinstance(value, dict):
        return {}
    safe = {}
    limits = {"profile_slug": 64, "profile_name": 120, "branch": 240,
              "commit": 40, "mode": 20, "task": 20, "build_dir": 4096,
              "github_repo": 200, "expected_signer_sha256": 64, "expected_package": 160,
              "bundletool_path": 4096, "bundletool_sha256": 64,
              "expected_version_name": 160, "expected_version_code": 12}
    for key, limit in limits.items():
        item = value.get(key, "")
        if isinstance(item, str) and len(item) <= limit:
            safe[key] = item
    candidates = value.get("artifact_candidates", [])
    safe_candidates = []
    if isinstance(candidates, list):
        for candidate in candidates[:6]:
            if not isinstance(candidate, dict):
                continue
            label, relative = candidate.get("label", ""), candidate.get("relative_path", "")
            if not isinstance(label, str) or len(label) > 80:
                continue
            if not isinstance(relative, str) or not relative or len(relative) > 300 or "\\" in relative:
                continue
            relative_path = Path(relative)
            if relative_path.is_absolute() or ".." in relative_path.parts or not relative_path.parts:
                continue
            safe_candidates.append({"label": label, "relative_path": relative})
    safe["artifact_candidates"] = safe_candidates
    started_at = value.get("build_started_at")
    if isinstance(started_at, str) and len(started_at) <= 40:
        safe["build_started_at"] = started_at
    started_ns = value.get("build_started_ns")
    if isinstance(started_ns, int) and not isinstance(started_ns, bool) and 0 <= started_ns <= 10**20:
        safe["build_started_ns"] = started_ns
    snapshot = value.get("artifact_snapshot", [])
    safe_snapshot = []
    if isinstance(snapshot, list):
        for record in snapshot[:6]:
            if not isinstance(record, dict):
                continue
            relative = record.get("relative_path")
            if not _safe_artifact_relative_path(relative):
                continue
            exists = record.get("exists") is True
            size = record.get("size_bytes", 0)
            mtime_ns = record.get("mtime_ns", 0)
            digest = record.get("sha256", "")
            if (not isinstance(size, int) or isinstance(size, bool) or size < 0
                    or not isinstance(mtime_ns, int) or isinstance(mtime_ns, bool) or mtime_ns < 0
                    or not isinstance(digest, str) or (digest and not re.fullmatch(r"[0-9a-f]{64}", digest))):
                continue
            safe_snapshot.append({"relative_path": relative, "exists": exists,
                                  "size_bytes": size, "mtime_ns": mtime_ns, "sha256": digest})
    safe["artifact_snapshot"] = safe_snapshot
    signer = value.get("expected_signer_sha256", "")
    if isinstance(signer, str) and re.fullmatch(r"[0-9a-f]{64}", signer):
        safe["expected_signer_sha256"] = signer
    package = value.get("expected_package", "")
    if isinstance(package, str) and len(package) <= 160:
        safe["expected_package"] = package
    return safe


