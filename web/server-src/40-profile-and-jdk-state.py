def _remove_project_profile(config_root: Path, slug: str) -> dict:
    """Unregister a project from DevConsole without deleting its source or build files."""
    if not isinstance(slug, str) or not PROFILE_SLUG_RE.fullmatch(slug):
        raise ValueError("The selected project profile is invalid.")

    profiles_dir = config_root / "profiles"
    if profiles_dir.is_symlink():
        raise ValueError("The project profiles directory is not a safe local directory.")
    profiles_root = profiles_dir.resolve()
    profile_path = profiles_dir / f"{slug}.conf"
    if profile_path.is_symlink():
        raise ValueError("The selected project profile is a symbolic link and cannot be removed safely.")
    if not profile_path.is_file():
        raise FileNotFoundError("That project is no longer registered in DevConsole.")
    resolved_profile = profile_path.resolve()
    if resolved_profile.parent != profiles_root or resolved_profile.suffix != ".conf":
        raise ValueError("The selected project profile is outside the DevConsole profiles directory.")

    values = _read_profile_file(profile_path)
    display_name = values.get("PROFILE_NAME", slug)

    # Validate the associated signing metadata before deleting anything. The
    # keystore itself may live in a user-managed location and is never deleted.
    signing_path = config_root / "signing" / f"{slug}.conf"
    if (config_root / "signing").is_symlink():
        raise ValueError("The DevConsole signing directory is not a safe local directory.")
    if signing_path.exists() and not signing_path.is_symlink():
        signing_root = (config_root / "signing").resolve()
        if not signing_path.is_file() or signing_path.resolve().parent != signing_root:
            raise ValueError("The project's signing settings are not a safe local file.")

    active_pointer = config_root / "active-profile"
    was_active = False
    if active_pointer.is_file() and not active_pointer.is_symlink():
        try:
            active_value = active_pointer.read_text(encoding="utf-8").strip()
            was_active = bool(active_value and Path(active_value).resolve() == resolved_profile)
        except (OSError, ValueError):
            was_active = False

    profile_path.unlink()
    if signing_path.is_symlink():
        # Remove the link itself only; never follow it to an external target.
        signing_path.unlink()
    elif signing_path.is_file():
        signing_path.unlink()

    # Keep the global active-profile pointer valid when the removed project
    # was active. If no profiles remain, remove the pointer; the dashboard can
    # then show its empty project state and allow a fresh import.
    if was_active:
        remaining = []
        try:
            for candidate in sorted(profiles_dir.glob("*.conf")):
                if candidate.is_symlink() or not candidate.is_file():
                    continue
                resolved = candidate.resolve()
                if resolved.parent == profiles_root and resolved.suffix == ".conf":
                    remaining.append(resolved)
        except OSError:
            remaining = []
        if remaining:
            temporary = config_root / f".active-profile-{uuid.uuid4().hex}.tmp"
            try:
                temporary.write_text(str(remaining[0]) + "\n", encoding="utf-8")
                os.chmod(temporary, 0o600)
                os.replace(temporary, active_pointer)
                os.chmod(active_pointer, 0o600)
            finally:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass
        else:
            if active_pointer.is_symlink():
                active_pointer.unlink()
            elif active_pointer.exists():
                active_pointer.unlink()

    return {
        "slug": slug,
        "name": display_name,
        "remaining_profiles": sum(
            1 for item in profiles_dir.glob("*.conf")
            if item.is_file() and not item.is_symlink()
        ),
        "source_and_build_files_preserved": True,
        "keystore_files_preserved": True,
        "build_history_preserved": True,
    }


def _profile_state(config_root: Path, profile_slug: str | None = None) -> dict:
    candidate, values = _active_profile(config_root, profile_slug)
    options = []
    try:
        for entry in sorted((config_root / "profiles").glob("*.conf")):
            pv = _read_profile_file(entry)
            options.append({"slug": entry.stem, "name": pv.get("PROFILE_NAME", entry.stem),
                            "active": bool(candidate and entry.resolve() == candidate.resolve())})
    except OSError: pass
    project_dir = _expand_path(values.get("PROJECT_DIR", ""))
    build_dir = _expand_path(values.get("BUILD_WORKTREE_DIR", ""))
    worktree_root = _expand_path(values.get("BUILD_WORKTREE_ROOT", values.get("BUILD_WORKTREE_DIR", "")))
    source_head = _git_output(project_dir, "rev-parse", "HEAD") if project_dir else ""
    source_branch = _git_output(project_dir, "branch", "--show-current") if project_dir else ""
    source_dirty = _git_output(project_dir, "status", "--short") if project_dir else ""
    build_head = _git_output(build_dir, "rev-parse", "HEAD") if build_dir else ""
    build_dirty = _git_output(build_dir, "status", "--short") if build_dir else ""
    def artifact(relative: str) -> dict:
        if not _safe_artifact_relative_path(relative): return {"path": "", "exists": False, "size": 0}
        path = Path(build_dir) / relative if build_dir and relative else Path("")
        exists = bool(relative and path.is_file())
        return {"path": str(path) if relative else "", "exists": exists, "size": path.stat().st_size if exists else 0}
    debug_relative = values.get("APK_RELATIVE_PATH", "app/build/outputs/apk/debug/app-debug.apk")
    release_relative = values.get("RELEASE_APK_RELATIVE_PATH", "app/build/outputs/apk/release/app-release.apk")
    aab_relative = values.get("RELEASE_AAB_RELATIVE_PATH", "app/build/outputs/bundle/release/app-release.aab")
    signing_mode = values.get("SIGNING_MODE", "unsigned")
    if signing_mode not in ("local", "github", "unsigned"): signing_mode = "unsigned"
    local_keystore_path = _expand_path(values.get("LOCAL_KEYSTORE_PATH", ""))
    local_keystore_configured = bool(local_keystore_path and Path(local_keystore_path).is_file())
    raw_expected_signer = values.get("RELEASE_EXPECTED_SIGNER_SHA256", "")
    expected_signer_invalid = False
    try:
        expected_signer = normalize_fingerprint(raw_expected_signer)
    except ValueError:
        expected_signer = ""
        expected_signer_invalid = True
    result = {
        "name": values.get("PROFILE_NAME", candidate.stem if candidate else "No project profile"),
        "slug": candidate.stem if candidate else "", "profiles": options,
        "branch": values.get("TARGET_BRANCH", "Not configured"),
        "repo": values.get("GITHUB_REPO", "Not configured"),
        "remote": values.get("REMOTE_NAME", "origin"), "signing_mode": signing_mode,
        "project_dir": project_dir, "profile_file": str(candidate) if candidate else "",
        "build_worktree_dir": build_dir, "build_dir": build_dir, "build_worktree_root": worktree_root,
        "source_branch": source_branch or "(detached)", "source_head": source_head,
        "source_commit": source_head[:12] if source_head else "unavailable",
        "source_dirty_count": len(source_dirty.splitlines()) if source_dirty else 0,
        "build_head": build_head, "build_commit": build_head[:12] if build_head else "not synced",
        "build_dirty_count": len(build_dirty.splitlines()) if build_dirty else 0,
        "last_sync_at": values.get("LAST_SYNC_AT", ""),
        "last_sync_branch": values.get("LAST_SYNC_BRANCH", ""),
        "package": values.get("ANDROID_PACKAGE", ""),
        "package_source": values.get("ANDROID_PACKAGE_SOURCE", "not recorded"),
        "package_confidence": values.get("ANDROID_PACKAGE_CONFIDENCE", "unknown"),
        "version_name": values.get("ANDROID_VERSION_NAME", ""),
        "version_name_source": values.get("ANDROID_VERSION_NAME_SOURCE", "not configured"),
        "version_code": values.get("ANDROID_VERSION_CODE", ""),
        "version_code_source": values.get("ANDROID_VERSION_CODE_SOURCE", "not configured"),
        "flavor": values.get("ANDROID_FLAVOR", ""),
        "flavor_source": values.get("ANDROID_FLAVOR_SOURCE", "not configured"),
        "build_type": values.get("ANDROID_BUILD_TYPE", ""),
        "build_type_source": values.get("ANDROID_BUILD_TYPE_SOURCE", "not configured"),
        "version_name_confidence": values.get("ANDROID_VERSION_NAME_CONFIDENCE", "unknown"),
        "version_code_confidence": values.get("ANDROID_VERSION_CODE_CONFIDENCE", "unknown"),
        "flavor_candidates": [item for item in values.get("ANDROID_FLAVOR_CANDIDATES", "").split(",") if item],
        "flavor_candidates_source": values.get("ANDROID_FLAVOR_CANDIDATES_SOURCE", "not detected by static inspection"),
        "build_type_candidates": [item for item in values.get("ANDROID_BUILD_TYPE_CANDIDATES", "").split(",") if item],
        "build_type_candidates_source": values.get("ANDROID_BUILD_TYPE_CANDIDATES_SOURCE", "not detected by static inspection"),
        "gradle_project_dir": values.get("GRADLE_PROJECT_DIR", ""),
        "gradle_module_name": values.get("GRADLE_MODULE_NAME", ""),
        "gradle_module_source": values.get("GRADLE_MODULE_SOURCE", "not recorded"),
        "gradle_module_confidence": values.get("GRADLE_MODULE_CONFIDENCE", "unknown"),
        "metadata_inspection_note": "Version, flavor and build type remain unknown until trusted Gradle model or produced-artifact inspection.",
        "gradle_prepare_script": values.get("GRADLE_PREPARE_SCRIPT", ""),
        "debug_apk": artifact(debug_relative), "release_apk": artifact(release_relative),
        "release_aab": artifact(aab_relative), "network_mode": "online",
        "gradle_tasks": {"build": values.get("GRADLE_BUILD_TASKS", "assembleDebug"),
                         "validate": values.get("GRADLE_VALIDATE_TASKS", ""),
                         "release": values.get("GRADLE_RELEASE_TASKS", "assembleRelease")},
        "github_build_ready": bool(values.get("GITHUB_REPO")),
        "jdk_selection": values.get("JDK_SELECTION", "auto"),
        "jdk_home": values.get("JDK_HOME", ""),
        "jdk_selection": values.get("JDK_SELECTION", "auto"), "jdk_home": values.get("JDK_HOME", ""),
        "local_keystore_configured": local_keystore_configured,
        "local_keystore_alias": values.get("LOCAL_KEY_ALIAS", ""),
        "expected_signer_sha256": expected_signer,
        "expected_signer_configured": bool(expected_signer),
        "expected_signer_invalid": expected_signer_invalid,
        "signer_rotation_history": read_rotation_history(config_root, candidate.stem) if candidate else [],
        "github_release_workflow": values.get("GITHUB_RELEASE_WORKFLOW", "release-signed.yml"),
        "github_release_ref": values.get("GITHUB_RELEASE_REF", "main"),
    }
    if candidate and project_dir and build_dir:
        result["project_trust"] = project_trust_status(
            config_root, candidate.stem, values.get("GITHUB_REPO") or project_dir,
            values.get("TARGET_BRANCH", "main"), build_head, build_dir,
        )
    else:
        result["project_trust"] = {"trusted": False, "identity": "", "reason": "Prepare the selected branch before trusting its build code."}
    return result


def _write_profile_values(profile_path: Path, updates: dict[str, str]) -> None:
    """Atomically persist non-secret project preferences without sourcing shell code."""
    if profile_path.is_symlink() or not profile_path.is_file():
        raise ValueError("The selected project profile is missing or unsafe.")
    profiles_root = profile_path.parent.resolve()
    if profile_path.resolve().parent != profiles_root:
        raise ValueError("The selected project profile is outside the profile directory.")
    lines = profile_path.read_text(encoding="utf-8").splitlines()
    for key, value in updates.items():
        if not re.fullmatch(r"[A-Z][A-Z0-9_]*", key) or "\n" in value or "\r" in value:
            raise ValueError("Invalid project preference.")
        replacement = key + "=" + shlex.quote(value)
        matches = [index for index, line in enumerate(lines) if line.startswith(key + "=")]
        if matches:
            lines[matches[-1]] = replacement
        else:
            lines.append(replacement)
    mode = profile_path.stat().st_mode & 0o777
    fd, temporary = tempfile.mkstemp(prefix=profile_path.name + ".tmp.", dir=str(profiles_root))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write("\n".join(lines) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, profile_path)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


JDK_MANAGER_API_VERSION = 4


def _jdk_manager_is_current(candidate: Path) -> bool:
    """Reject stale helpers whose CLI does not implement the current dashboard contract."""
    if candidate.is_symlink() or not candidate.is_file():
        return False
    try:
        with candidate.open("r", encoding="utf-8") as source:
            for _ in range(80):
                line = source.readline()
                if not line:
                    break
                if re.fullmatch(
                    rf"JDK_MANAGER_API_VERSION\s*=\s*{JDK_MANAGER_API_VERSION}\s*\n?",
                    line,
                ):
                    return True
    except (OSError, UnicodeError):
        return False
    return False


def _jdk_manager_path(
    config_root: Path | None = None, install_root: Path | None = None
) -> Path | None:
    """Find a current manager, or atomically refresh a missing/stale helper from source."""
    root = install_root or ROOT
    installed = (root / "tools" / "jdk_manager.py", root.parent / "tools" / "jdk_manager.py")
    for candidate in installed:
        if _jdk_manager_is_current(candidate):
            return candidate

    source_roots: list[Path] = []
    if config_root is not None:
        source_value = read_install_state(config_root / "install-state").get("SOURCE_ROOT", "")
        if source_value:
            source_roots.append(Path(source_value).expanduser())
    # Backward-compatible discovery for existing installs created before
    # SOURCE_ROOT was recorded by the full installer.
    source_roots.append(Path.home() / "Android-Termux-DevConsole")

    destination = root / "tools" / "jdk_manager.py"
    for source_root in source_roots:
        if not source_root.is_absolute() or source_root.is_symlink() or not source_root.is_dir():
            continue
        source = source_root / "tools" / "jdk_manager.py"
        if not _jdk_manager_is_current(source):
            continue
        try:
            with JDK_MANAGER_REPAIR_LOCK:
                for candidate in installed:
                    if _jdk_manager_is_current(candidate):
                        return candidate
                destination.parent.mkdir(parents=True, exist_ok=True)
                if destination.is_symlink() or (destination.exists() and not destination.is_file()):
                    continue
                fd, temporary = tempfile.mkstemp(
                    prefix="jdk_manager.py.repair.", dir=str(destination.parent)
                )
                try:
                    with os.fdopen(fd, "wb") as target, source.open("rb") as original:
                        shutil.copyfileobj(original, target)
                        target.flush()
                        os.fsync(target.fileno())
                    os.chmod(temporary, 0o644)
                    os.replace(temporary, destination)
                except Exception:
                    try:
                        os.unlink(temporary)
                    except OSError:
                        pass
                    raise
                if _jdk_manager_is_current(destination):
                    return destination
        except OSError:
            continue
    return None


def _backup_shared_directory(relative_path: str = "") -> dict:
    """List child folders below Android shared storage without following symlinks."""
    shared_link = Path.home() / "storage" / "shared"
    if not shared_link.is_dir():
        raise FileNotFoundError(
            "Android shared storage is not ready. Open Termux and run termux-setup-storage, then grant permission."
        )
    shared = shared_link.resolve(strict=True)
    if not os.access(shared, os.R_OK | os.X_OK):
        raise PermissionError("Termux cannot read Android shared storage. Re-run termux-setup-storage and grant permission.")

    raw = relative_path.strip()
    if len(raw) > 2048 or "\\" in raw or raw.startswith("/"):
        raise ValueError("Choose a folder inside Android shared storage.")
    parts = [] if not raw else raw.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError("The selected folder path is invalid.")

    current = shared
    for part in parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("The folder browser does not follow symbolic links.")
        if not current.is_dir():
            raise FileNotFoundError("That shared-storage folder no longer exists.")
    current = current.resolve(strict=True)
    try:
        current.relative_to(shared)
    except ValueError as exc:
        raise ValueError("The selected folder must remain inside Android shared storage.") from exc

    folders = []
    archives = []
    try:
        for child in current.iterdir():
            if child.name.startswith(".") or child.is_symlink():
                continue
            try:
                resolved = child.resolve(strict=True)
                resolved.relative_to(shared)
            except (OSError, ValueError):
                continue
            if child.is_dir():
                folders.append({"name": child.name, "relative_path": "/".join(parts + [child.name])})
            elif child.is_file() and child.name.endswith(".tar.gz.gpg"):
                try:
                    stat = resolved.stat()
                except OSError:
                    continue
                checksum_path = resolved.with_name(resolved.name + ".sha256")
                archives.append({
                    "name": child.name,
                    "relative_path": "/".join(parts + [child.name]),
                    "size_bytes": stat.st_size,
                    "created_at": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
                    "checksum_present": checksum_path.is_file() and not checksum_path.is_symlink(),
                })
    except OSError as exc:
        raise PermissionError("Termux could not list this folder. Check shared-storage permission.") from exc
    folders.sort(key=lambda item: item["name"].casefold())
    archives.sort(key=lambda item: item["created_at"], reverse=True)
    return {
        "path": str(current),
        "relative_path": "/".join(parts),
        "parent": "/".join(parts[:-1]) if parts else None,
        "is_root": not parts,
        "folders": folders[:250],
        "archives": archives[:100],
    }


def _backup_storage_directory(requested_path: str = "") -> tuple[Path, Path, tuple[str, ...]]:
    """Resolve a backup folder strictly inside Android shared storage."""
    shared_link = Path.home() / "storage" / "shared"
    if not shared_link.is_dir():
        raise FileNotFoundError(
            "Android shared storage is not ready. Run termux-setup-storage and grant permission."
        )
    shared = shared_link.resolve(strict=True)
    if not os.access(shared, os.R_OK | os.X_OK):
        raise PermissionError("Termux cannot read Android shared storage. Check storage permission.")

    raw = requested_path.strip()
    if len(raw) > 2048 or any(character in raw for character in ("\x00", "\n", "\r")):
        raise ValueError("Choose a valid folder inside Android shared storage.")
    if not raw:
        parts = ("TermuxPortable",)
    else:
        candidate = Path(raw).expanduser()
        if candidate.is_absolute():
            try:
                relative = candidate.resolve(strict=False).relative_to(shared)
            except (ValueError, OSError, RuntimeError) as exc:
                raise ValueError("The backup folder must remain inside Android shared storage.") from exc
            parts = relative.parts
        else:
            if "\\" in raw or raw.startswith("/"):
                raise ValueError("Choose a folder inside Android shared storage.")
            parts = tuple(raw.split("/"))
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError("The selected backup folder path is invalid.")

    directory = shared
    for part in parts:
        directory = directory / part
        if directory.is_symlink():
            raise ValueError("Backup management does not follow symbolic links.")
    if directory.exists():
        if not directory.is_dir():
            raise FileNotFoundError("The selected backup location is not a folder.")
        directory = directory.resolve(strict=True)
        try:
            directory.relative_to(shared)
        except ValueError as exc:
            raise ValueError("The selected backup folder must remain inside Android shared storage.") from exc
        if not os.access(directory, os.R_OK | os.X_OK):
            raise PermissionError("Termux cannot read the selected backup folder.")
    return shared, directory, parts


def _list_backup_snapshots(requested_path: str = "") -> dict:
    """List completed DevConsole snapshots without decrypting their contents."""
    _shared, directory, parts = _backup_storage_directory(requested_path)
    snapshots = []
    total_bytes = 0
    if directory.is_dir():
        snapshot_pattern = re.compile(r"^termux-devconsole-(\d{8}T\d{6}Z)\.tar\.gz\.gpg$")
        try:
            candidates = list(directory.iterdir())
        except OSError as exc:
            raise PermissionError("Termux could not read the selected backup folder.") from exc
        for candidate in candidates:
            match = snapshot_pattern.fullmatch(candidate.name)
            if not match or candidate.is_symlink() or not candidate.is_file():
                continue
            try:
                stat_result = candidate.stat()
                created_at = datetime.strptime(
                    match.group(1), "%Y%m%dT%H%M%SZ"
                ).replace(tzinfo=timezone.utc).isoformat()
                checksum = candidate.with_name(candidate.name + ".sha256")
                checksum_present = (
                    not checksum.is_symlink() and checksum.is_file()
                )
            except (OSError, ValueError):
                continue
            size_bytes = int(stat_result.st_size)
            total_bytes += size_bytes
            snapshots.append({
                "name": candidate.name,
                "relative_path": "/".join((*parts, candidate.name)),
                "size_bytes": size_bytes,
                "created_at": created_at,
                "checksum_present": checksum_present,
            })
    snapshots.sort(key=lambda item: (item["created_at"], item["name"]), reverse=True)
    return {
        "path": str(directory),
        "relative_folder": "/".join(parts),
        "items": snapshots,
        "total_bytes": total_bytes,
    }


def _delete_backup_snapshot(requested_path: str, name: str) -> dict:
    """Delete one named encrypted snapshot and its checksum, never arbitrary files."""
    if not re.fullmatch(r"termux-devconsole-\d{8}T\d{6}Z\.tar\.gz\.gpg", name):
        raise ValueError("Select a valid DevConsole backup file.")
    _shared, directory, _parts = _backup_storage_directory(requested_path)
    archive = directory / name
    if archive.is_symlink() or not archive.is_file():
        raise FileNotFoundError("The selected backup no longer exists.")
    checksum = archive.with_name(archive.name + ".sha256")
    if checksum.exists() and (checksum.is_symlink() or not checksum.is_file()):
        raise ValueError("The backup checksum path is not a regular file.")
    size_bytes = int(archive.stat().st_size)
    archive.unlink()
    try:
        checksum.unlink()
    except FileNotFoundError:
        pass
    return {"name": name, "size_bytes": size_bytes}


def _jdk_project_directory(values: dict[str, str], state: dict) -> Path:
    """Resolve the Gradle root from the isolated worktree, then the source checkout."""
    relative = values.get("GRADLE_PROJECT_DIR", "")
    if relative and (
        Path(relative).is_absolute() or "\\" in relative
        or any(part in ("", ".", "..") for part in Path(relative).parts)
    ):
        raise ValueError("The configured Gradle project directory is unsafe.")
    roots = []
    missing_roots = []
    for raw in (state.get("build_dir", ""), state.get("project_dir", "")):
        if raw:
            try:
                supplied = Path(raw).expanduser()
                root = supplied.resolve()
                if not root.is_dir():
                    missing_roots.append(str(supplied))
                    continue
                if root not in roots:
                    roots.append(root)
            except OSError:
                missing_roots.append(str(raw))
    checked_candidates = []
    for root in roots:
        candidate = (root / relative).resolve() if relative else root
        try:
            candidate.relative_to(root)
        except ValueError:
            continue
        checked_candidates.append(str(candidate))
        if candidate.is_dir() and (candidate / "gradlew").is_file() and not (candidate / "gradlew").is_symlink():
            return candidate
    if not roots:
        details = (" Missing saved path(s): " + "; ".join(missing_roots[:3])) if missing_roots else ""
        raise ValueError(
            "The selected project's saved source/build path no longer exists. "
            "Open Project settings and correct the source checkout path, or re-import the existing checkout, "
            "then Sync the selected branch before inspecting Java." + details
        )
    details = (" Checked Gradle root(s): " + "; ".join(checked_candidates[:3])) if checked_candidates else ""
    raise ValueError(
        "The selected project has no usable Gradle wrapper at its configured project root. "
        "Check the Gradle project/module directory in Project settings, then Sync the selected branch." + details
    )

def _inspect_project_jdk(
    values: dict[str, str], state: dict, config_root: Path | None = None
) -> dict:
    manager = _jdk_manager_path(config_root)
    if manager is None:
        raise FileNotFoundError("The project JDK manager is not installed. Update DevConsole and run bash install.sh again.")
    project = _jdk_project_directory(values, state)
    selection = values.get("JDK_SELECTION", "auto")
    if selection not in ("auto", "custom"):
        selection = "auto"
    jdk_home = values.get("JDK_HOME", "")
    command = [
        sys.executable, str(manager), "inspect", "--project", str(project),
        "--selection", selection, "--jdk-home", jdk_home, "--json",
    ]
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=90, check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("JDK discovery took too long. Check installed JDKs and retry.") from exc
    try:
        payload = json.loads(result.stdout)
    except (json.JSONDecodeError, TypeError) as exc:
        detail = (result.stderr or result.stdout).strip()[:1000]
        raise RuntimeError("JDK manager returned an invalid response. " + detail) from exc
    payload["project_directory"] = str(project)
    payload["profile_selection"] = selection
    payload["profile_jdk_home"] = jdk_home
    return payload


