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




SIGNING_CREDENTIALS_DIRECTORY = "signing-credentials"
SIGNING_CREDENTIALS_MAX_BYTES = 64 * 1024


def _signing_credentials_path(state_root: Path, profile_slug: str) -> Path:
    if not isinstance(profile_slug, str) or not PROFILE_SLUG_RE.fullmatch(profile_slug):
        raise ValueError("Select a valid project before managing remembered signing passwords.")
    return Path(state_root) / SIGNING_CREDENTIALS_DIRECTORY / (profile_slug + ".json")


def _signing_keystore_identity(values: dict[str, str]) -> tuple[str, str]:
    """Bind remembered passwords to the exact configured keystore bytes and alias."""
    raw_path = values.get("LOCAL_KEYSTORE_PATH", "")
    alias = values.get("LOCAL_KEY_ALIAS", "").strip()
    if not raw_path or not alias:
        raise ValueError("Configure the local Release keystore before remembering its passwords.")
    keystore = Path(_expand_path(raw_path))
    if keystore.is_symlink() or not keystore.is_file():
        raise ValueError("The configured local Release keystore is missing or unsafe. Reconfigure it before remembering passwords.")
    try:
        size = keystore.stat().st_size
    except OSError as exc:
        raise ValueError("The configured local Release keystore cannot be read.") from exc
    if size <= 0 or size > MAX_KEYSTORE_BYTES:
        raise ValueError("The configured local Release keystore has an invalid size.")
    digest = hashlib.sha256()
    try:
        with keystore.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError as exc:
        raise ValueError("The configured local Release keystore cannot be read.") from exc
    return digest.hexdigest(), alias


def _write_signing_credentials(
    state_root: Path, profile_slug: str, values: dict[str, str],
    store_password: str, key_password: str,
) -> None:
    """Opt-in device-local storage; never write credentials into project profiles."""
    if (not isinstance(store_password, str) or not store_password or len(store_password) > 4096
            or not isinstance(key_password, str) or not key_password or len(key_password) > 4096):
        raise ValueError("Both Release signing passwords must be non-empty and no longer than 4096 characters.")
    keystore_sha256, key_alias = _signing_keystore_identity(values)
    root = Path(state_root)
    directory = root / SIGNING_CREDENTIALS_DIRECTORY
    target = _signing_credentials_path(root, profile_slug)
    if root.is_symlink() or directory.is_symlink() or target.is_symlink():
        raise OSError("Refusing to save signing passwords through a symbolic link.")
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(root, 0o700)
    directory.mkdir(mode=0o700, exist_ok=True)
    os.chmod(directory, 0o700)
    if target.exists() and not target.is_file():
        raise OSError("The remembered signing-password file is not a regular file.")
    payload = {
        "version": 1,
        "profile_slug": profile_slug,
        "keystore_sha256": keystore_sha256,
        "key_alias": key_alias,
        "store_password": store_password,
        "key_password": key_password,
    }
    temporary = directory / (".credential-" + uuid.uuid4().hex + ".tmp")
    descriptor = None
    try:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            descriptor = None
            stream.write(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, target)
        os.chmod(target, 0o600)
    except Exception:
        if descriptor is not None:
            os.close(descriptor)
        try:
            temporary.unlink()
        except OSError:
            pass
        raise


def _read_signing_credentials(
    state_root: Path, profile_slug: str, values: dict[str, str],
) -> dict[str, str] | None:
    """Return secrets only to the build handler after confirming the signing identity."""
    root = Path(state_root)
    if root.is_symlink():
        return None
    path = _signing_credentials_path(root, profile_slug)
    directory = path.parent
    if directory.is_symlink() or path.is_symlink() or not path.is_file():
        return None
    try:
        if path.stat().st_size > SIGNING_CREDENTIALS_MAX_BYTES:
            _delete_signing_credentials(state_root, profile_slug)
            return None
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        _delete_signing_credentials(state_root, profile_slug)
        return None
    if (not isinstance(payload, dict) or payload.get("version") != 1
            or payload.get("profile_slug") != profile_slug
            or not isinstance(payload.get("store_password"), str) or not payload["store_password"]
            or len(payload["store_password"]) > 4096
            or not isinstance(payload.get("key_password"), str) or not payload["key_password"]
            or len(payload["key_password"]) > 4096):
        _delete_signing_credentials(state_root, profile_slug)
        return None
    try:
        current_sha256, current_alias = _signing_keystore_identity(values)
    except ValueError:
        _delete_signing_credentials(state_root, profile_slug)
        return None
    if payload.get("keystore_sha256") != current_sha256 or payload.get("key_alias") != current_alias:
        _delete_signing_credentials(state_root, profile_slug)
        return None
    return {
        "store_password": payload["store_password"],
        "key_password": payload["key_password"],
    }


def _has_signing_credentials(state_root: Path, profile_slug: str) -> bool:
    """Expose availability only; never return a password or inspect secret contents for the UI."""
    try:
        root = Path(state_root)
        if root.is_symlink():
            return False
        path = _signing_credentials_path(root, profile_slug)
        if path.parent.is_symlink() or path.is_symlink() or not path.is_file():
            return False
        if path.stat().st_size > SIGNING_CREDENTIALS_MAX_BYTES:
            return False
        payload = json.loads(path.read_text(encoding="utf-8"))
        return (
            isinstance(payload, dict) and payload.get("version") == 1
            and payload.get("profile_slug") == profile_slug
            and isinstance(payload.get("store_password"), str) and bool(payload["store_password"])
            and isinstance(payload.get("key_password"), str) and bool(payload["key_password"])
        )
    except (OSError, UnicodeError, ValueError, json.JSONDecodeError):
        return False


def _delete_signing_credentials(state_root: Path, profile_slug: str) -> bool:
    root = Path(state_root)
    if root.is_symlink():
        raise OSError("Refusing to remove remembered signing passwords through a symbolic link.")
    path = _signing_credentials_path(root, profile_slug)
    if path.parent.is_symlink() or path.is_symlink():
        raise OSError("Refusing to remove remembered signing passwords through a symbolic link.")
    try:
        path.unlink()
        return True
    except FileNotFoundError:
        return False
