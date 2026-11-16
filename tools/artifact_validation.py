#!/usr/bin/env python3
"""Validate APK/AAB container, alignment, signature, signer and package metadata."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path


def find_tool(name: str, explicit_path: str = "") -> str | None:
    if explicit_path:
        candidate = Path(explicit_path).expanduser()
        if candidate.is_file() and not candidate.is_symlink() and os.access(candidate, os.X_OK):
            return str(candidate.resolve())
        return None
    found = shutil.which(name)
    if found:
        return found
    roots = []
    for env_name in ("ANDROID_SDK_ROOT", "ANDROID_HOME"):
        value = os.environ.get(env_name)
        if value:
            roots.append(Path(value).expanduser() / "build-tools")
    for root in roots:
        try:
            for version in sorted((p for p in root.iterdir() if p.is_dir()), reverse=True):
                candidate = version / name
                if candidate.is_file() and os.access(candidate, os.X_OK):
                    return str(candidate)
        except OSError:
            pass
    return None


def run(command: list[str], timeout: int = 120) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout, check=False)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def apk_badging(path: Path) -> tuple[subprocess.CompletedProcess[str] | None, str, list[str], bool]:
    """Read APK metadata with native AAPT first and AAPT2 as a portable fallback.

    A restored SDK may contain host x86-64 binaries on an ARM64 Termux device.
    An Exec format error from that AAPT must not prevent trying Termux's native
    AAPT2, which supports the same `dump badging` manifest inspection.
    """
    failures: list[str] = []
    found_tool = False
    candidates = (
        ("aapt", "AAPT", ["dump", "badging", str(path)]),
        ("aapt2", "AAPT2", ["dump", "badging", str(path)]),
    )
    seen: set[str] = set()
    for name, label, arguments in candidates:
        executable = find_tool(name)
        if not executable:
            continue
        resolved = str(Path(executable).resolve(strict=False))
        if resolved in seen:
            continue
        seen.add(resolved)
        found_tool = True
        try:
            result = run([executable, *arguments])
        except (OSError, subprocess.TimeoutExpired) as exc:
            failures.append(label + " could not run: " + str(exc))
            continue
        if result.returncode == 0:
            return result, label, failures, found_tool
        detail = (result.stderr or result.stdout).strip().splitlines()
        failures.append(label + " metadata dump failed" + (": " + detail[0][:300] if detail else ""))
    return None, "", failures, found_tool


def fingerprint(text: str) -> str:
    patterns = (
        r"(?i)certificate\s+SHA-256\s+digest\s*:\s*([0-9a-f:]{64,95})",
        r"(?i)SHA-?256\s*:\s*([0-9a-f:]{64,95})",
    )
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            value = re.sub(r"[^0-9a-f]", "", match.group(1).lower())
            if len(value) == 64:
                return value
    return ""


def resolve_artifact_path(path: Path, allowed_root: str = "") -> tuple[Path, str]:
    """Resolve an artifact safely, optionally allowing symlinks contained in a trusted root."""
    supplied = path.expanduser()
    if not allowed_root:
        if not supplied.is_file() or supplied.is_symlink():
            return supplied, "Artifact is missing, empty, non-regular or a symbolic link."
        return supplied, ""

    try:
        # Check both the caller-supplied path and its final target. The first
        # check prevents an external alias from pointing back into the root;
        # the second prevents an in-root symlink (including a parent directory
        # symlink) from escaping to a file elsewhere on the device.
        root_input = Path(os.path.abspath(os.path.expanduser(allowed_root)))
        candidate_input = Path(os.path.abspath(os.path.expanduser(str(supplied))))
        try:
            candidate_input.relative_to(root_input)
        except ValueError:
            return supplied, "Artifact path is outside the allowed build root."

        root = root_input.resolve(strict=True)
        resolved = candidate_input.resolve(strict=True)
        try:
            resolved.relative_to(root)
        except ValueError:
            return supplied, "Artifact symlink resolves outside the allowed build root."
        if not root.is_dir():
            return supplied, "Allowed artifact root is not a directory."
        if not resolved.is_file():
            return supplied, "Artifact target is not a regular file."
        return resolved, ""
    except (OSError, RuntimeError, ValueError) as exc:
        return supplied, f"Artifact path could not be resolved safely: {exc}"


def validate(path: Path, kind: str, expected_signer: str = "",
             expected_package: str = "", require_signature: bool = False,
             require_metadata: bool = False, require_release_tools: bool = False,
             bundletool_path: str = "", bundletool_sha256: str = "",
             expected_version_name: str = "", expected_version_code: str = "",
             allowed_root: str = "") -> dict:
    result = {
        "artifact": path.name, "kind": kind, "state": "incomplete_validation",
        "sha256": "", "size_bytes": 0, "package_id": "", "version_code": "",
        "version_name": "", "signer_sha256": "",
        "checks": {
            "zip_integrity": "not_checked", "zipalign": "not_applicable",
            "signature": "not_checked", "expected_signer": "not_configured",
            "expected_version": "not_configured",
            "metadata": "not_checked", "bundletool": "not_applicable",
        },
        "missing_tools": [], "errors": [], "warnings": [],
    }
    path, path_error = resolve_artifact_path(path, allowed_root)
    if path_error:
        result["state"] = "invalid"
        result["errors"].append(path_error)
        return result
    if path.stat().st_size <= 0:
        result["state"] = "invalid"
        result["errors"].append("Artifact is empty.")
        return result
    result["size_bytes"] = path.stat().st_size
    with path.open("rb") as stream:
        if stream.read(4)[:2] != b"PK":
            result["state"] = "invalid"
            result["errors"].append("Artifact content is not a ZIP container.")
            return result
    try:
        with zipfile.ZipFile(path) as archive:
            corrupt = archive.testzip()
            if corrupt:
                raise ValueError("Corrupt ZIP member: " + corrupt)
            names = set(archive.namelist())
            if kind == "apk":
                if "AndroidManifest.xml" not in names:
                    raise ValueError("APK has no AndroidManifest.xml.")
                if not any(re.fullmatch(r"classes(?:[0-9]+)?\.dex", name) for name in names):
                    raise ValueError("APK has no DEX bytecode.")
            else:
                if "BundleConfig.pb" not in names or "base/manifest/AndroidManifest.xml" not in names:
                    raise ValueError("AAB is missing BundleConfig.pb or the base AndroidManifest.xml.")
    except (OSError, zipfile.BadZipFile, ValueError) as exc:
        result["state"] = "invalid"
        result["errors"].append(str(exc))
        return result
    result["checks"]["zip_integrity"] = "passed"

    required_missing = []
    invalid = False
    expected = re.sub(r"[^0-9a-f]", "", expected_signer.lower())
    if expected and not re.fullmatch(r"[0-9a-f]{64}", expected):
        result["state"] = "invalid"
        result["errors"].append("Expected signer SHA-256 fingerprint must contain exactly 64 hexadecimal characters.")
        return result

    if kind == "apk":
        zipalign = find_tool("zipalign")
        if zipalign:
            aligned = run([zipalign, "-c", "-v", "4", str(path)])
            if aligned.returncode == 0:
                result["checks"]["zipalign"] = "passed"
            else:
                result["checks"]["zipalign"] = "failed"
                result["errors"].append(("zipalign validation failed: " + (aligned.stderr or aligned.stdout))[:1000])
                invalid = True
        elif require_release_tools:
            required_missing.append("zipalign")
            result["checks"]["zipalign"] = "not_verified"

        apksigner = find_tool("apksigner")
        if apksigner:
            verified = run([apksigner, "verify", "--verbose", "--print-certs", str(path)])
            if verified.returncode == 0:
                result["checks"]["signature"] = "valid"
                result["signer_sha256"] = fingerprint(verified.stdout + "\n" + verified.stderr)
            else:
                result["checks"]["signature"] = "invalid"
                result["errors"].append(("apksigner verification failed: " + (verified.stderr or verified.stdout))[:1000])
                invalid = True
        elif require_signature or expected or require_release_tools:
            required_missing.append("apksigner")
            result["checks"]["signature"] = "not_verified"
        if expected:
            if result["signer_sha256"] and result["signer_sha256"] == expected:
                result["checks"]["expected_signer"] = "matched"
            elif result["signer_sha256"]:
                result["checks"]["expected_signer"] = "mismatch"
                result["errors"].append("APK signer certificate does not match the configured expected SHA-256 fingerprint.")
                invalid = True
            else:
                result["checks"]["expected_signer"] = "not_verified"
                required_missing.append("apksigner signer fingerprint output")
        metadata, metadata_tool, metadata_failures, metadata_tool_found = apk_badging(path)
        if metadata is not None:
            if metadata_failures:
                result["warnings"].extend(metadata_failures)
            match = re.search(r"^package:\s+name='([^']+)'(?:\s+versionCode='([^']*)')?(?:\s+versionName='([^']*)')?", metadata.stdout, re.M)
            if match:
                result["package_id"] = match.group(1)
                result["version_code"] = match.group(2) or ""
                result["version_name"] = match.group(3) or ""
                result["checks"]["metadata"] = "passed"
                result["checks"]["metadata_tool"] = metadata_tool.lower()
                if expected_package and result["package_id"] != expected_package:
                    result["checks"]["metadata"] = "mismatch"
                    result["errors"].append("APK package ID does not match the configured expected package.")
                    invalid = True
                version_mismatches = []
                if expected_version_name and result["version_name"] != expected_version_name:
                    version_mismatches.append("version name")
                if expected_version_code and result["version_code"] != expected_version_code:
                    version_mismatches.append("version code")
                if version_mismatches:
                    result["checks"]["expected_version"] = "mismatch"
                    result["errors"].append("APK " + " and ".join(version_mismatches) + " does not match the configured project profile.")
                    invalid = True
                elif expected_version_name or expected_version_code:
                    result["checks"]["expected_version"] = "matched"
            else:
                result["checks"]["metadata"] = "incomplete"
                if require_metadata or expected_package or expected_version_name or expected_version_code:
                    required_missing.append("parseable APK package metadata from AAPT or AAPT2")
                    if expected_version_name or expected_version_code:
                        result["checks"]["expected_version"] = "not_verified"
        else:
            result["checks"]["metadata"] = "incomplete"
            if metadata_failures:
                result["errors"].extend(("APK metadata: " + item)[:1000] for item in metadata_failures)
            if require_metadata or expected_package or expected_version_name or expected_version_code:
                required_missing.append(
                    "AAPT or AAPT2 APK metadata" if metadata_tool_found else "AAPT or AAPT2"
                )
                if expected_version_name or expected_version_code:
                    result["checks"]["expected_version"] = "not_verified"
    else:
        expected_bundletool = re.sub(r"[^0-9a-f]", "", bundletool_sha256.lower())
        if bundletool_sha256 and not re.fullmatch(r"[0-9a-f]{64}", expected_bundletool):
            result["state"] = "invalid"
            result["errors"].append("Bundletool SHA-256 pin must contain exactly 64 hexadecimal characters.")
            return result
        if require_release_tools and not expected_bundletool:
            required_missing.append("pinned bundletool SHA-256")
        bundletool = find_tool("bundletool", bundletool_path)
        if bundletool and expected_bundletool:
            actual_bundletool = sha256(Path(bundletool))
            if actual_bundletool != expected_bundletool:
                result["state"] = "invalid"
                result["checks"]["bundletool"] = "digest_mismatch"
                result["errors"].append("Bundletool executable SHA-256 does not match the configured profile pin.")
                invalid = True
                bundletool = None
        if bundletool:
            validation = run([bundletool, "validate", "--bundle=" + str(path)])
            if validation.returncode == 0:
                result["checks"]["bundletool"] = "passed"
            else:
                result["checks"]["bundletool"] = "failed"
                result["errors"].append(("bundletool validation failed: " + (validation.stderr or validation.stdout))[:1000])
                invalid = True
        elif require_release_tools and result["checks"]["bundletool"] != "digest_mismatch":
            # A present tool with the wrong pinned digest is invalid, not missing.
            # Do not overwrite the more specific digest-mismatch result.
            required_missing.append("bundletool")
            result["checks"]["bundletool"] = "not_verified"

        jarsigner = shutil.which("jarsigner")
        if jarsigner:
            signature = run([jarsigner, "-verify", "-certs", str(path)])
            if signature.returncode == 0 and "jar verified" in (signature.stdout + signature.stderr).lower():
                result["checks"]["signature"] = "valid"
            else:
                result["checks"]["signature"] = "invalid"
                result["errors"].append(("AAB JAR signature verification failed: " + (signature.stderr or signature.stdout))[:1000])
                invalid = True
        elif require_signature or expected or require_release_tools:
            required_missing.append("jarsigner")
            result["checks"]["signature"] = "not_verified"

        keytool = shutil.which("keytool")
        if keytool:
            cert = run([keytool, "-printcert", "-jarfile", str(path)])
            result["signer_sha256"] = fingerprint(cert.stdout + "\n" + cert.stderr) if cert.returncode == 0 else ""
        elif expected or require_release_tools:
            required_missing.append("keytool signer fingerprint")
        if expected:
            if result["signer_sha256"] and result["signer_sha256"] == expected:
                result["checks"]["expected_signer"] = "matched"
            elif result["signer_sha256"]:
                result["checks"]["expected_signer"] = "mismatch"
                result["errors"].append("AAB signer certificate does not match the configured expected SHA-256 fingerprint.")
                invalid = True
            else:
                result["checks"]["expected_signer"] = "not_verified"
                required_missing.append("keytool signer fingerprint")

        if bundletool and (expected_package or require_metadata):
            manifest = run([bundletool, "dump", "manifest", "--bundle=" + str(path), "--module=base"])
            if manifest.returncode == 0:
                package = re.search(r'\bpackage=["\']([^"\']+)["\']', manifest.stdout)
                version_code = re.search(r'\bandroid:versionCode=["\']([^"\']+)["\']', manifest.stdout)
                version_name = re.search(r'\bandroid:versionName=["\']([^"\']+)["\']', manifest.stdout)
                if package:
                    result["package_id"] = package.group(1)
                    result["version_code"] = version_code.group(1) if version_code else ""
                    result["version_name"] = version_name.group(1) if version_name else ""
                    if expected_package and result["package_id"] != expected_package:
                        result["errors"].append("AAB package ID does not match the configured expected package.")
                        result["checks"]["metadata"] = "mismatch"
                        invalid = True
                    else:
                        result["checks"]["metadata"] = "passed"
                    version_mismatches = []
                    if expected_version_name and result["version_name"] != expected_version_name:
                        version_mismatches.append("version name")
                    if expected_version_code and result["version_code"] != expected_version_code:
                        version_mismatches.append("version code")
                    if version_mismatches:
                        result["checks"]["expected_version"] = "mismatch"
                        result["errors"].append("AAB " + " and ".join(version_mismatches) + " does not match the configured project profile.")
                        invalid = True
                    elif expected_version_name or expected_version_code:
                        result["checks"]["expected_version"] = "matched"
                else:
                    result["checks"]["metadata"] = "incomplete"
                    if require_metadata:
                        required_missing.append("parseable AAB manifest metadata")
                        if expected_version_name or expected_version_code:
                            result["checks"]["expected_version"] = "not_verified"
            elif require_metadata:
                result["checks"]["metadata"] = "incomplete"
                required_missing.append("bundletool manifest metadata")
                if expected_version_name or expected_version_code:
                    result["checks"]["expected_version"] = "not_verified"
        elif require_metadata:
            required_missing.append("bundletool manifest metadata")
            result["checks"]["metadata"] = "not_verified"
            if expected_version_name or expected_version_code:
                result["checks"]["expected_version"] = "not_verified"

    result["sha256"] = sha256(path)
    if invalid:
        result["state"] = "invalid"
    elif required_missing:
        result["state"] = "incomplete_validation"
        result["missing_tools"] = sorted(set(required_missing))
    elif result["checks"]["zip_integrity"] == "passed":
        signature_state = result["checks"]["signature"]
        if signature_state == "valid":
            result["state"] = "signature_valid" if not expected else "fully_validated"
        else:
            result["state"] = "structurally_valid"
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kind", choices=("apk", "aab"), required=True)
    parser.add_argument("--path", required=True)
    parser.add_argument("--expected-signer", default="")
    parser.add_argument("--expected-package", default="")
    parser.add_argument("--require-signature", action="store_true")
    parser.add_argument("--require-metadata", action="store_true")
    parser.add_argument("--require-release-tools", action="store_true")
    parser.add_argument("--bundletool-path", default="")
    parser.add_argument("--bundletool-sha256", default="")
    parser.add_argument("--expected-version-name", default="")
    parser.add_argument("--expected-version-code", default="")
    parser.add_argument(
        "--allowed-root", default="",
        help="Allow artifact symlinks only when their resolved target stays inside this directory.",
    )
    args = parser.parse_args()
    try:
        result = validate(Path(args.path), args.kind, args.expected_signer,
                          args.expected_package, args.require_signature,
                          args.require_metadata, args.require_release_tools,
                          args.bundletool_path, args.bundletool_sha256,
                          args.expected_version_name, args.expected_version_code,
                          args.allowed_root)
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(json.dumps({"state": "incomplete_validation", "error": str(exc)}))
        return 2
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return {"fully_validated": 0, "signature_valid": 0, "structurally_valid": 0,
            "incomplete_validation": 2, "invalid": 1}.get(result["state"], 2)


if __name__ == "__main__":
    raise SystemExit(main())
