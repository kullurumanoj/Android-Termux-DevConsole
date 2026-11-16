#!/usr/bin/env python3
"""Verified, resumable Gradle distribution manager for Android Termux DevConsole.

The manager only handles HTTPS distributions hosted by services.gradle.org or
 downloads.gradle.org. Other project-defined distribution URLs continue to use
the project's own Gradle wrapper unchanged.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import os
import re
import shutil
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath
from typing import Optional

OFFICIAL_HOSTS = ("services.gradle.org", "downloads.gradle.org")
DISTRIBUTION_RE = re.compile(r"^(gradle-[0-9][A-Za-z0-9.+_-]*-(?:bin|all)\.zip)$")
SHA256_RE = re.compile(r"(?i)(?<![0-9a-f])[0-9a-f]{64}(?![0-9a-f])")
USER_AGENT = "Android-Termux-DevConsole/GradleDistributionManager"
DOWNLOAD_TIMEOUT = 60
DOWNLOAD_ATTEMPTS_PER_HOST = 3

# Gradle code is project-controlled. Inherit only Termux/JDK/Android essentials;
# DevConsole, GitHub, cloud, SSH and package-registry credentials are excluded.
GRADLE_ENV_ALLOWLIST = {
    "HOME", "PATH", "PREFIX", "TMPDIR", "TMP", "TEMP", "LANG", "LC_ALL",
    "LC_CTYPE", "TZ", "TERM", "LD_LIBRARY_PATH", "TERMUX_VERSION",
    "TERMUX_EXEC__SYSTEM_LINKER_EXEC__MODE", "ANDROID_HOME", "ANDROID_SDK_ROOT",
    "ANDROID_NDK_HOME", "ANDROID_NDK_ROOT", "ANDROID_NDK_LATEST_HOME",
    "ANDROID_USER_HOME", "ANDROID_PREFS_ROOT", "JAVA_HOME", "GRADLE_USER_HOME",
    "SSL_CERT_FILE", "SSL_CERT_DIR", "USER", "LOGNAME",
}
ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")


def build_gradle_environment(signing_env_names: list[str] | None = None) -> dict[str, str]:
    """Return a minimal Gradle environment; signing vars require explicit opt-in."""
    result = {key: value for key, value in os.environ.items() if key in GRADLE_ENV_ALLOWLIST}

    # A restored Termux SDK lives at $PREFIX/opt/android-sdk. Do not rely on
    # .bashrc having been sourced by a Termux shortcut / non-interactive launch:
    # the Gradle child environment is intentionally sanitized and only receives
    # variables present in this parent process.
    android_home = result.get("ANDROID_HOME", "").strip()
    android_sdk_root = result.get("ANDROID_SDK_ROOT", "").strip()
    if not android_home and not android_sdk_root:
        prefix = result.get("PREFIX", "")
        if prefix:
            default_sdk = Path(prefix) / "opt" / "android-sdk"
            if default_sdk.is_dir():
                android_home = str(default_sdk)
                android_sdk_root = str(default_sdk)
    elif not android_home:
        android_home = android_sdk_root
    elif not android_sdk_root:
        android_sdk_root = android_home
    if android_home:
        result["ANDROID_HOME"] = android_home
    if android_sdk_root:
        result["ANDROID_SDK_ROOT"] = android_sdk_root

    for name in signing_env_names or []:
        if not isinstance(name, str) or not ENV_NAME_RE.fullmatch(name):
            raise DistributionError("An explicitly allowed signing environment-variable name is invalid.")
        if name in GRADLE_ENV_ALLOWLIST:
            raise DistributionError("A signing environment-variable name conflicts with the base environment allowlist.")
        if name in os.environ:
            result[name] = os.environ[name]
    return result


class DistributionError(Exception):
    """A safe-to-display distribution preparation error."""


def log(message: str) -> None:
    print(f"[Gradle distribution] {message}", flush=True)


def fail(message: str) -> int:
    print(f"DEVCONSOLE_DISTRIBUTION_ERROR: {message}", file=sys.stderr, flush=True)
    return 86


def _unescape_property(value: str) -> str:
    out = []
    index = 0
    while index < len(value):
        char = value[index]
        if char != "\\" or index + 1 >= len(value):
            out.append(char)
            index += 1
            continue
        index += 1
        escaped = value[index]
        index += 1
        mapping = {"t": "\t", "n": "\n", "r": "\r", "f": "\f"}
        if escaped == "u" and index + 4 <= len(value):
            digits = value[index:index + 4]
            if re.fullmatch(r"[0-9a-fA-F]{4}", digits):
                out.append(chr(int(digits, 16)))
                index += 4
                continue
        out.append(mapping.get(escaped, escaped))
    return "".join(out)


def read_java_properties(path: Path) -> tuple[dict[str, str], str]:
    """Read Java .properties syntax, including escaped separators/continuations."""
    try:
        raw = path.read_bytes().decode("iso-8859-1")
    except OSError as exc:
        raise DistributionError(f"Could not read Gradle wrapper properties: {exc}") from exc

    physical = raw.splitlines()
    logical: list[str] = []
    pending = ""
    for line in physical:
        if pending:
            line = line.lstrip(" \t\f")
        pending += line
        trailing = len(pending) - len(pending.rstrip("\\"))
        if trailing % 2:
            pending = pending[:-1]
            continue
        logical.append(pending)
        pending = ""
    if pending:
        logical.append(pending)

    properties: dict[str, str] = {}
    for line in logical:
        stripped = line.lstrip(" \t\f")
        if not stripped or stripped[0] in "#!":
            continue
        escaped = False
        separator = len(stripped)
        separator_is_space = False
        for index, char in enumerate(stripped):
            if escaped:
                escaped = False
                continue
            if char == "\\":
                escaped = True
                continue
            if char in "=:":
                separator = index
                break
            if char in " \t\f":
                separator = index
                separator_is_space = True
                break
        key = stripped[:separator]
        value_start = separator
        if value_start < len(stripped) and separator_is_space:
            while value_start < len(stripped) and stripped[value_start] in " \t\f":
                value_start += 1
        if value_start < len(stripped) and stripped[value_start] in "=:":
            value_start += 1
        while value_start < len(stripped) and stripped[value_start] in " \t\f":
            value_start += 1
        properties[_unescape_property(key)] = _unescape_property(stripped[value_start:])
    return properties, raw


def parse_distribution_url(url: str) -> Optional[tuple[str, str, str]]:
    """Return (filename, version directory, edition) for an official fixed URL."""
    try:
        parsed = urllib.parse.urlsplit(url)
    except ValueError:
        return None
    if (
        parsed.scheme.lower() != "https"
        or (parsed.hostname or "").lower() not in OFFICIAL_HOSTS
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        return None
    match = DISTRIBUTION_RE.fullmatch(Path(urllib.parse.unquote(parsed.path)).name)
    if not match or parsed.path != "/distributions/" + match.group(1):
        return None
    filename = match.group(1)
    edition = "bin" if filename.endswith("-bin.zip") else "all"
    version_dir = filename[:-(len(edition) + 5)]
    return filename, version_dir, edition


def candidate_urls(original_url: str, filename: str, suffix: str = "") -> list[str]:
    parsed = urllib.parse.urlsplit(original_url)
    original_host = (parsed.hostname or "").lower()
    hosts = [original_host] + [host for host in OFFICIAL_HOSTS if host != original_host]
    return [f"https://{host}/distributions/{filename}{suffix}" for host in hosts]


def parse_sha256(payload: bytes | str) -> Optional[str]:
    text = payload.decode("ascii", errors="ignore") if isinstance(payload, bytes) else payload
    match = SHA256_RE.search(text)
    return match.group(0).lower() if match else None


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def atomic_write(path: Path, data: str, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + f".tmp.{os.getpid()}")
    try:
        with temporary.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def fetch_official_checksum(original_url: str, filename: str) -> str:
    errors: list[str] = []
    for url in candidate_urls(original_url, filename, ".sha256"):
        for attempt in range(DOWNLOAD_ATTEMPTS_PER_HOST):
            request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            try:
                with urllib.request.urlopen(request, timeout=25) as response:
                    checksum = parse_sha256(response.read(4096))
                if not checksum:
                    raise DistributionError(f"Gradle checksum endpoint returned an invalid SHA-256 value: {url}")
                log(f"Obtained official SHA-256 checksum from {urllib.parse.urlsplit(url).hostname}.")
                return checksum
            except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError) as exc:
                errors.append(f"{url}: {exc}")
                if attempt + 1 < DOWNLOAD_ATTEMPTS_PER_HOST:
                    time.sleep(min(2 ** attempt, 4))
    detail = "; ".join(errors[-4:])
    raise DistributionError(
        "Could not retrieve the official Gradle SHA-256 checksum from either official endpoint. "
        "No unverified archive will be used. " + detail
    )


def _promote_download(partial: Path, archive: Path, checksum_file: Path, expected: str) -> None:
    actual = sha256_file(partial)
    if actual.lower() != expected.lower():
        try:
            partial.unlink()
        except FileNotFoundError:
            pass
        raise DistributionError(
            f"Gradle distribution SHA-256 mismatch. Expected {expected}; received {actual}. "
            "The incomplete or untrusted download was discarded."
        )
    validate_distribution_zip(partial, archive.name)
    os.replace(partial, archive)
    atomic_write(checksum_file, expected.lower() + "\n")
    os.chmod(archive, 0o600)
    log(f"Verified SHA-256 and cached {archive.name}.")


def validate_distribution_zip(archive: Path, filename: str) -> None:
    info = parse_distribution_url("https://downloads.gradle.org/distributions/" + filename)
    if info is None:
        raise DistributionError(f"Unsupported Gradle distribution archive name: {filename}")
    _, version_dir, _ = info
    expected_root = version_dir + "/"
    try:
        with zipfile.ZipFile(archive, "r") as bundle:
            names = bundle.namelist()
            if not any(name == expected_root or name.startswith(expected_root) for name in names):
                raise DistributionError(f"The verified ZIP does not contain the expected {version_dir}/ directory.")
            gradle_launcher = expected_root + "bin/gradle"
            if gradle_launcher not in names:
                raise DistributionError(f"The verified ZIP is missing {gradle_launcher}.")
            for member in bundle.infolist():
                name = member.filename
                member_path = PurePosixPath(name)
                if (
                    not name
                    or name.startswith("/")
                    or "\\" in name
                    or "\x00" in name
                    or any(part in ("", ".", "..") for part in member_path.parts if part != "")
                ):
                    raise DistributionError(f"Unsafe path found inside Gradle distribution ZIP: {name!r}")
                mode = (member.external_attr >> 16) & 0xFFFF
                if stat.S_ISLNK(mode):
                    raise DistributionError(f"Symbolic link found inside Gradle distribution ZIP: {name!r}")
    except zipfile.BadZipFile as exc:
        raise DistributionError(f"The downloaded Gradle archive is not a valid ZIP: {exc}") from exc
    except OSError as exc:
        raise DistributionError(f"Could not inspect Gradle distribution ZIP: {exc}") from exc


def download_distribution(
    original_url: str,
    filename: str,
    archive: Path,
    checksum_file: Path,
    expected: str,
) -> None:
    partial = archive.with_name(archive.name + ".part")
    errors: list[str] = []
    for url in candidate_urls(original_url, filename):
        for attempt in range(DOWNLOAD_ATTEMPTS_PER_HOST):
            if partial.is_symlink():
                raise DistributionError(f"Refusing to resume an unsafe symbolic-link partial download: {partial}")
            offset = partial.stat().st_size if partial.exists() else 0
            headers = {"User-Agent": USER_AGENT}
            if offset:
                headers["Range"] = f"bytes={offset}-"
                log(f"Resuming {filename} at byte {offset:,} from {urllib.parse.urlsplit(url).hostname}.")
            else:
                log(f"Downloading {filename} from {urllib.parse.urlsplit(url).hostname}.")
            request = urllib.request.Request(url, headers=headers)
            try:
                with urllib.request.urlopen(request, timeout=DOWNLOAD_TIMEOUT) as response:
                    status = getattr(response, "status", response.getcode())
                    if status not in (200, 206):
                        raise DistributionError(f"Unexpected HTTP status {status} from {url}.")
                    mode = "wb"
                    start_offset = 0
                    if status == 206:
                        content_range = response.headers.get("Content-Range", "")
                        match = re.fullmatch(r"bytes\s+(\d+)-(\d+)/(\d+|\*)", content_range.strip(), re.I)
                        if not match:
                            raise DistributionError(f"Invalid HTTP Content-Range while downloading from {url}.")
                        start_offset = int(match.group(1))
                        if start_offset != offset:
                            try:
                                partial.unlink()
                            except FileNotFoundError:
                                pass
                            raise DistributionError(
                                f"Download server resumed at byte {start_offset}, expected {offset}; restarting safely."
                            )
                        mode = "ab" if offset else "wb"
                    total = None
                    if status == 206:
                        total_value = match.group(3)
                        total = int(total_value) if total_value != "*" else None
                    else:
                        content_length = response.headers.get("Content-Length")
                        total = int(content_length) if content_length and content_length.isdigit() else None
                    partial.parent.mkdir(parents=True, exist_ok=True)
                    downloaded_bytes = start_offset if mode == "ab" else 0
                    next_progress = ((downloaded_bytes // (16 * 1024 * 1024)) + 1) * (16 * 1024 * 1024)
                    with partial.open(mode) as output:
                        while True:
                            chunk = response.read(1024 * 1024)
                            if not chunk:
                                break
                            output.write(chunk)
                            downloaded_bytes += len(chunk)
                            if downloaded_bytes >= next_progress:
                                log(f"Received {downloaded_bytes:,} bytes of {filename}.")
                                next_progress += 16 * 1024 * 1024
                        output.flush()
                        os.fsync(output.fileno())
                received = partial.stat().st_size
                if total is not None and received != total:
                    raise OSError(f"Download ended at {received:,} of {total:,} bytes.")
                log(f"Downloaded {received:,} bytes; verifying SHA-256 for {filename}.")
                actual = sha256_file(partial)
                if actual.lower() != expected.lower():
                    try:
                        partial.unlink()
                    except FileNotFoundError:
                        pass
                    raise DistributionError(
                        f"SHA-256 mismatch from {urllib.parse.urlsplit(url).hostname}; "
                        "discarded the download and will try the other official endpoint."
                    )
                _promote_download(partial, archive, checksum_file, expected)
                return
            except urllib.error.HTTPError as exc:
                if exc.code == 416 and partial.exists():
                    if sha256_file(partial).lower() == expected.lower():
                        _promote_download(partial, archive, checksum_file, expected)
                        return
                    try:
                        partial.unlink()
                    except FileNotFoundError:
                        pass
                errors.append(f"{url}: HTTP {exc.code} {exc.reason}")
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                errors.append(f"{url}: {exc}")
            except DistributionError as exc:
                errors.append(f"{url}: {exc}")
                # Do not repeatedly download a complete but invalid archive from
                # the same host. Discard it and move to the alternate official host.
                if any(token in str(exc) for token in ("SHA-256 mismatch", "not a valid ZIP", "does not contain", "missing gradle-")):
                    try:
                        partial.unlink()
                    except FileNotFoundError:
                        pass
                    break
            if attempt + 1 < DOWNLOAD_ATTEMPTS_PER_HOST:
                time.sleep(min(2 ** attempt, 4))
    detail = "; ".join(errors[-6:])
    raise DistributionError(
        "The Gradle distribution download failed on both official endpoints after resumable retries. "
        "Any verified cache was preserved and any partial download remains resumable. " + detail
    )


def _safe_relative(value: str, fallback: str) -> Optional[Path]:
    candidate = Path(value or fallback)
    if candidate.is_absolute() or any(part == ".." for part in candidate.parts):
        return None
    return candidate


def _base_path(base: str, gradle_user_home: Path, project_dir: Path) -> Optional[Path]:
    if base == "GRADLE_USER_HOME":
        return gradle_user_home
    if base == "PROJECT":
        return project_dir
    return None


def _base36(value: int) -> str:
    alphabet = "0123456789abcdefghijklmnopqrstuvwxyz"
    if value == 0:
        return "0"
    result = ""
    while value:
        value, remainder = divmod(value, 36)
        result = alphabet[remainder] + result
    return result


def native_wrapper_distribution(
    properties: dict[str, str],
    original_url: str,
    gradle_user_home: Path,
    project_dir: Path,
    filename: str,
) -> Optional[tuple[Path, Path, Path]]:
    """Locate a previously installed Gradle Wrapper distribution and its .ok marker.

    PathAssembler uses MD5(URL UTF-8), converted to base-36, as the cache key.
    This matches Gradle's wrapper cache layout and lets offline builds reuse it.
    """
    dist_name = filename[:-4]
    url_hash = _base36(int.from_bytes(hashlib.md5(original_url.encode("utf-8")).digest(), "big"))
    root = Path(dist_name) / url_hash
    dist_base = _base_path(properties.get("distributionBase", "GRADLE_USER_HOME"), gradle_user_home, project_dir)
    zip_base = _base_path(properties.get("zipStoreBase", "GRADLE_USER_HOME"), gradle_user_home, project_dir)
    dist_path = _safe_relative(properties.get("distributionPath", "wrapper/dists"), "wrapper/dists")
    zip_path = _safe_relative(properties.get("zipStorePath", "wrapper/dists"), "wrapper/dists")
    if dist_base is None or zip_base is None or dist_path is None or zip_path is None:
        return None
    distribution_dir = dist_base / dist_path / root
    zip_file = zip_base / zip_path / root / filename
    marker = zip_file.with_name(zip_file.name + ".ok")
    version_dir = filename.removesuffix("-bin.zip").removesuffix("-all.zip")
    gradle_home = distribution_dir / version_dir
    launcher = gradle_home / "bin" / "gradle"
    if marker.is_file() and not marker.is_symlink() and launcher.is_file() and not launcher.is_symlink() and os.access(launcher, os.X_OK):
        return gradle_home, zip_file, marker
    return None


def cached_archive(archive: Path, checksum_file: Path, expected: Optional[str]) -> Optional[str]:
    if not archive.is_file() or archive.is_symlink() or checksum_file.is_symlink():
        return None
    if expected is None and checksum_file.is_file():
        expected = parse_sha256(checksum_file.read_text(encoding="ascii", errors="ignore"))
    if expected is None:
        return None
    actual = sha256_file(archive)
    if actual.lower() != expected.lower():
        log(f"Cached {archive.name} failed SHA-256 verification; it will not be used.")
        return None
    validate_distribution_zip(archive, archive.name)
    return actual


def _safe_extract(
    archive: Path,
    target_root: Path,
    version_dir: str,
    edition: str,
    checksum: str,
) -> Path:
    if target_root.is_symlink():
        raise DistributionError("Refusing to extract Gradle into a symbolic-link cache directory.")
    target_root.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Keep editions and checksum revisions isolated. A -bin build must not
    # reuse files left by a -all archive (or by an older checksum for this
    # version).
    install_key = f"{version_dir}-{edition}-{checksum[:16]}"
    installed = target_root / install_key
    launcher = installed / "bin" / "gradle"
    marker = installed / ".devconsole-sha256"
    if installed.is_symlink():
        raise DistributionError("Refusing to use a symbolic-link Gradle installation directory.")
    if (
        launcher.is_file()
        and not launcher.is_symlink()
        and os.access(launcher, os.X_OK)
        and marker.is_file()
        and not marker.is_symlink()
        and marker.read_text(encoding="ascii", errors="ignore").strip() == checksum
    ):
        return installed

    staging = target_root / f".{install_key}.extract-{os.getpid()}"
    if staging.exists():
        if staging.is_symlink() or staging.resolve().parent != target_root.resolve():
            raise DistributionError("Refusing to replace an unsafe Gradle extraction staging path.")
        shutil.rmtree(staging)
    staging.mkdir(mode=0o700)
    try:
        with zipfile.ZipFile(archive, "r") as bundle:
            for member in bundle.infolist():
                name = member.filename
                relative = PurePosixPath(name)
                if (
                    not name or name.startswith("/") or "\\" in name or "\x00" in name
                    or any(part in ("", ".", "..") for part in relative.parts if part != "")
                ):
                    raise DistributionError(f"Unsafe path found during Gradle extraction: {name!r}")
                if relative.parts[0] != version_dir:
                    raise DistributionError(f"Unexpected top-level path in Gradle archive: {name!r}")
                destination = staging.joinpath(*relative.parts)
                resolved = destination.resolve()
                if staging.resolve() not in resolved.parents and resolved != staging.resolve():
                    raise DistributionError(f"Gradle archive path escaped the cache directory: {name!r}")
                mode = (member.external_attr >> 16) & 0o777
                if member.is_dir() or name.endswith("/"):
                    destination.mkdir(parents=True, exist_ok=True)
                    continue
                destination.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(member, "r") as source, destination.open("wb") as output:
                    shutil.copyfileobj(source, output, length=1024 * 1024)
                if mode:
                    os.chmod(destination, mode & 0o777)
        extracted = staging / version_dir
        if not (extracted / "bin" / "gradle").is_file():
            raise DistributionError("Gradle ZIP extraction completed without a bin/gradle launcher.")
        launcher_mode = os.stat(extracted / "bin" / "gradle").st_mode & 0o777
        os.chmod(extracted / "bin" / "gradle", launcher_mode | 0o700)
        marker = extracted / ".devconsole-sha256"
        marker.write_text(checksum + "\n", encoding="ascii")
        os.chmod(marker, 0o600)
        if installed.exists():
            if installed.is_symlink() or installed.resolve().parent != target_root.resolve():
                raise DistributionError("Refusing to replace an unsafe existing Gradle distribution directory.")
            shutil.rmtree(installed)
        os.replace(extracted, installed)
        return installed
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)


def run(args: argparse.Namespace) -> int:
    gradle_dir = Path(args.gradle_dir).resolve()
    wrapper = Path(args.wrapper).resolve()
    props_path = gradle_dir / "gradle" / "wrapper" / "gradle-wrapper.properties"
    # Normalize dot segments without resolving the final cache directory; the
    # latter lets us detect and reject a symlink at the configured cache root.
    cache_root = Path(os.path.abspath(os.path.expanduser(args.cache_root)))
    gradle_user_home = Path(args.gradle_user_home).expanduser().resolve()
    offline = bool(args.offline)
    task_args = args.gradle_args

    if not wrapper.is_file() or wrapper.is_symlink():
        raise DistributionError(f"Gradle wrapper script is missing or unsafe: {wrapper}")

    if not props_path.is_file() or props_path.is_symlink():
        if args.require_official:
            raise DistributionError("Release build requires a regular gradle/wrapper/gradle-wrapper.properties with a supported official Gradle distribution URL.")
        log("No standard Gradle wrapper properties found; using the project wrapper with a sanitized environment.")
        return subprocess.run(["bash", str(wrapper), *task_args], cwd=gradle_dir,
                              env=build_gradle_environment(args.signing_env_name), check=False).returncode

    properties, _raw = read_java_properties(props_path)
    original_url = properties.get("distributionUrl", "")
    distribution = parse_distribution_url(original_url)
    if distribution is None:
        if args.require_official:
            raise DistributionError("Release build rejected: the Gradle wrapper distribution URL is not one of the supported official HTTPS Gradle distribution URLs.")
        log("Project uses a non-standard Gradle distribution URL; using its wrapper with a sanitized environment.")
        return subprocess.run(["bash", str(wrapper), *task_args], cwd=gradle_dir,
                              env=build_gradle_environment(args.signing_env_name), check=False).returncode

    filename, version_dir, edition = distribution
    log(f"Project wrapper requests {version_dir} ({edition}); the configured Gradle version will not be changed.")
    explicit_checksum = properties.get("distributionSha256Sum", "").strip().lower()
    if explicit_checksum and not re.fullmatch(r"[0-9a-f]{64}", explicit_checksum):
        raise DistributionError("gradle-wrapper.properties contains an invalid distributionSha256Sum value.")

    native = native_wrapper_distribution(properties, original_url, gradle_user_home, gradle_dir, filename)
    archive_dir = cache_root / "distributions"
    archive = archive_dir / filename
    checksum_file = archive_dir / (filename + ".sha256")
    installed_root = cache_root / "installed"

    # A native Wrapper cache is only a source ZIP candidate. Its extracted
    # directory and .ok marker are not integrity proofs; the ZIP must match a
    # pinned or previously verified cache-sidecar SHA-256, or an official
    # checksum fetched online, and then pass through DevConsole's safe extractor.

    if cache_root.is_symlink() or archive_dir.is_symlink():
        raise DistributionError("Refusing to use a symbolic-link Gradle distribution cache path.")
    if archive.is_symlink() or checksum_file.is_symlink():
        raise DistributionError("Refusing to use a symbolic-link Gradle distribution archive or checksum sidecar.")

    # A profile pin is authoritative. Otherwise a private sidecar written after
    # a successful verification can support offline reuse. If neither exists,
    # offline mode fails before creating cache directories or trusting Gradle's
    # native .ok marker; online mode retrieves the official checksum first.
    sidecar_checksum = None
    if checksum_file.is_file():
        sidecar_checksum = parse_sha256(checksum_file.read_text(encoding="ascii", errors="ignore"))
    expected = explicit_checksum or sidecar_checksum
    if expected is None:
        if offline:
            raise DistributionError(
                f"Offline mode has no SHA-256-verified Gradle distribution cache for {version_dir}. "
                "A Wrapper .ok marker or extracted directory is not proof of integrity. "
                "Run this project once in Online mode or configure distributionSha256Sum, then retry. "
                "No network request was attempted."
            )
        expected = fetch_official_checksum(original_url, filename)

    archive_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(cache_root, 0o700)
    os.chmod(archive_dir, 0o700)
    lock_path = archive_dir / (filename + ".lock")
    if lock_path.is_symlink():
        raise DistributionError("Refusing to use a symbolic-link Gradle download lock.")
    with lock_path.open("a+") as lock_handle:
        os.chmod(lock_path, 0o600)
        fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX)

        # Gradle's native Wrapper cache is not trusted merely because .ok and
        # bin/gradle exist. Verify the retained ZIP against the pinned/official
        # digest, copy it into DevConsole's private cache, and extract it again
        # through the same path used for all other builds.
        if native:
            _native_home, native_zip, _native_marker = native
            if native_zip.is_file() and not native_zip.is_symlink():
                native_digest = sha256_file(native_zip).lower()
                if native_digest == expected.lower():
                    validate_distribution_zip(native_zip, filename)
                    if not archive.exists():
                        temporary_archive = archive.with_name(archive.name + f".native-{os.getpid()}.tmp")
                        try:
                            shutil.copyfile(native_zip, temporary_archive)
                            if sha256_file(temporary_archive).lower() != expected.lower():
                                raise DistributionError("Gradle Wrapper cache ZIP changed while it was being copied.")
                            os.chmod(temporary_archive, 0o600)
                            os.replace(temporary_archive, archive)
                        finally:
                            try:
                                temporary_archive.unlink()
                            except FileNotFoundError:
                                pass
                    log("Reusing the native Wrapper ZIP only after SHA-256 verification; it will be extracted by DevConsole.")
                else:
                    log("Existing Gradle Wrapper cache ZIP failed SHA-256 verification; it will not be used.")
            else:
                log("Existing Gradle Wrapper cache ZIP is missing or unsafe; it will not be used.")

        actual = cached_archive(archive, checksum_file, expected)
        if actual is None:
            if offline:
                raise DistributionError(
                    f"Offline mode requires a verified cached archive for {version_dir}, but it is missing or failed SHA-256 verification. "
                    "No network request was attempted."
                )
            # A damaged cache must not make an obsolete or modified sidecar
            # authoritative for the next download. Refresh the digest from
            # Gradle's official endpoint before replacing a bad cached ZIP.
            if not explicit_checksum and sidecar_checksum and archive.is_file():
                official_checksum = fetch_official_checksum(original_url, filename)
                if official_checksum.lower() != expected.lower():
                    expected = official_checksum
                    actual = cached_archive(archive, checksum_file, expected)
            if actual is None:
                download_distribution(original_url, filename, archive, checksum_file, expected)
            else:
                # The archive matched the freshly obtained official digest;
                # replace a stale sidecar so future offline builds can reuse it.
                atomic_write(checksum_file, expected + "\n")
                log(f"Reusing SHA-256-verified persistent cache: {archive}.")
        else:
            if sidecar_checksum != expected:
                atomic_write(checksum_file, expected + "\n")
            log(f"Reusing SHA-256-verified persistent cache: {archive}.")

        gradle_home = _safe_extract(archive, installed_root, version_dir, edition, expected)
        launcher = gradle_home / "bin" / "gradle"
        if not launcher.is_file():
            raise DistributionError(f"Gradle launcher was not created at {launcher}.")
        log(f"Using cached Gradle {version_dir} at {gradle_home}.")
        log("Project gradlew and gradle-wrapper.properties were left unchanged.")

    command = [str(gradle_home / "bin" / "gradle"), *task_args]
    return subprocess.run(command, cwd=gradle_dir, env=build_gradle_environment(args.signing_env_name), check=False).returncode


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    run_parser = subparsers.add_parser("run", help="prepare the requested distribution and run Gradle tasks")
    run_parser.add_argument("--gradle-dir", required=True)
    run_parser.add_argument("--wrapper", required=True)
    run_parser.add_argument("--cache-root", required=True)
    run_parser.add_argument("--gradle-user-home", required=True)
    run_parser.add_argument("--offline", action="store_true")
    run_parser.add_argument("--require-official", action="store_true",
                            help="Fail closed unless a supported official HTTPS Gradle distribution is verified.")
    run_parser.add_argument("--signing-env-name", action="append", default=[],
                            help="Explicitly pass one signing environment variable to Gradle after consent.")
    run_parser.add_argument("gradle_args", nargs=argparse.REMAINDER)
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    if args.command == "run":
        if args.gradle_args and args.gradle_args[0] == "--":
            args.gradle_args = args.gradle_args[1:]
        try:
            return run(args)
        except DistributionError as exc:
            return fail(str(exc))
        except KeyboardInterrupt:
            return fail("Interrupted while preparing or running the Gradle distribution.")
        except OSError as exc:
            return fail(f"Local Gradle distribution cache error: {exc}")
        except Exception as exc:
            return fail(f"Unexpected Gradle distribution manager error ({type(exc).__name__}): {exc}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
