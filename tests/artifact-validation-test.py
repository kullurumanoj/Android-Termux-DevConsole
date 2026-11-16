#!/usr/bin/env python3
"""APK/AAB validation state and signer-pinning unit tests."""
from __future__ import annotations

import importlib.util
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("artifact_validation", ROOT / "tools" / "artifact_validation.py")
validator = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(validator)


class ArtifactValidationTests(unittest.TestCase):
    def make_apk(self, path):
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("AndroidManifest.xml", b"binary-manifest")
            archive.writestr("classes.dex", b"dex")

    def test_internal_symlink_is_validated_against_target_inside_allowed_root(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            target = root / "release.apk"
            alias = root / "release-alias.apk"
            self.make_apk(target)
            alias.symlink_to(target.name)

            with mock.patch.object(validator, "find_tool", return_value=None):
                result = validator.validate(alias, "apk", allowed_root=str(root))

            self.assertEqual(result["checks"]["zip_integrity"], "passed")
            self.assertEqual(result["state"], "structurally_valid")
            self.assertEqual(result["artifact"], alias.name)

    def test_symlink_without_allowed_root_remains_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            target = root / "release.apk"
            alias = root / "release-alias.apk"
            self.make_apk(target)
            alias.symlink_to(target.name)

            result = validator.validate(alias, "apk")

            self.assertEqual(result["state"], "invalid")
            self.assertIn("symbolic link", result["errors"][0])

    def test_symlink_resolving_outside_allowed_root_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "worktree"
            external = Path(temp) / "external"
            root.mkdir()
            external.mkdir()
            target = external / "release.apk"
            alias = root / "release-alias.apk"
            self.make_apk(target)
            alias.symlink_to(target)

            result = validator.validate(alias, "apk", allowed_root=str(root))

            self.assertEqual(result["state"], "invalid")
            self.assertIn("resolves outside the allowed build root", result["errors"][0])

    def test_symlinked_parent_resolving_outside_allowed_root_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "worktree"
            external = Path(temp) / "external"
            root.mkdir()
            external.mkdir()
            target = external / "release.apk"
            self.make_apk(target)
            (root / "external-dir").symlink_to(external, target_is_directory=True)

            result = validator.validate(
                root / "external-dir" / "release.apk", "apk", allowed_root=str(root)
            )

            self.assertEqual(result["state"], "invalid")
            self.assertIn("resolves outside the allowed build root", result["errors"][0])

    def test_expected_metadata_without_aapt_is_incomplete_not_verified(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "sample.apk"
            self.make_apk(path)
            with mock.patch.object(validator, "find_tool", return_value=None):
                result = validator.validate(
                    path, "apk", expected_package="org.example.app",
                    expected_version_name="1.0.0", expected_version_code="1",
                )
            self.assertEqual(result["state"], "incomplete_validation")
            self.assertTrue(any("aapt" in item.lower() for item in result["missing_tools"]))
            self.assertEqual(result["checks"]["expected_version"], "not_verified")

    def test_exec_format_error_from_sdk_aapt_falls_back_to_termux_aapt2(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "sample.apk"
            self.make_apk(path)

            class Completed:
                returncode = 0
                stdout = "package: name='org.example.app' versionCode='17' versionName='1.7.0'\n"
                stderr = ""

            def locate(name, explicit_path=""):
                return { "aapt": "/sdk/build-tools/36.0.0/aapt",
                         "aapt2": "/data/data/com.termux/files/usr/bin/aapt2" }.get(name)

            def invoke(command, timeout=120):
                if command[0].endswith("/aapt"):
                    raise OSError(8, "Exec format error")
                if command[0].endswith("/aapt2"):
                    self.assertEqual(command[1:3], ["dump", "badging"])
                    return Completed()
                raise AssertionError("Unexpected validation command: " + str(command))

            with mock.patch.object(validator, "find_tool", side_effect=locate), \
                 mock.patch.object(validator, "run", side_effect=invoke):
                result = validator.validate(
                    path, "apk", expected_package="org.example.app",
                    expected_version_name="1.7.0", expected_version_code="17",
                    require_metadata=True,
                )

            self.assertEqual(result["checks"]["metadata"], "passed")
            self.assertEqual(result["checks"]["metadata_tool"], "aapt2")
            self.assertEqual(result["checks"]["expected_version"], "matched")
            self.assertEqual(result["state"], "structurally_valid")
            self.assertTrue(any("Exec format error" in warning for warning in result["warnings"]))

    def test_aapt2_can_validate_metadata_when_legacy_aapt_is_not_installed(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "sample.apk"
            self.make_apk(path)

            class Completed:
                returncode = 0
                stdout = "package: name='org.example.app' versionCode='3' versionName='3.0'\n"
                stderr = ""

            def locate(name, explicit_path=""):
                return "/termux/bin/aapt2" if name == "aapt2" else None

            with mock.patch.object(validator, "find_tool", side_effect=locate), \
                 mock.patch.object(validator, "run", return_value=Completed()):
                result = validator.validate(path, "apk", expected_package="org.example.app",
                                             require_metadata=True)
            self.assertEqual(result["checks"]["metadata"], "passed")
            self.assertEqual(result["checks"]["metadata_tool"], "aapt2")
            self.assertEqual(result["state"], "structurally_valid")

    def test_zip_corruption_and_wrong_type_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "bad.apk"
            path.write_bytes(b"not an archive")
            self.assertEqual(validator.validate(path, "apk")["state"], "invalid")

    def test_missing_release_tools_is_incomplete_not_verified(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "sample.apk"
            self.make_apk(path)
            with mock.patch.object(validator, "find_tool", return_value=None), mock.patch.object(validator.shutil, "which", return_value=None):
                result = validator.validate(path, "apk", require_signature=True, require_release_tools=True)
            self.assertEqual(result["state"], "incomplete_validation")
            self.assertIn("zipalign", result["missing_tools"])
            self.assertIn("apksigner", result["missing_tools"])

    def test_expected_signer_fingerprint_match_and_mismatch(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "sample.apk"
            self.make_apk(path)
            digest = "ab" * 32
            class Completed:
                returncode = 0
                stdout = "Verifies\nSigner #1 certificate SHA-256 digest: " + digest + "\n"
                stderr = ""
            with mock.patch.object(validator, "find_tool", side_effect=lambda name: "/bin/" + name if name in ("zipalign", "apksigner", "aapt") else None), mock.patch.object(validator, "run", return_value=Completed()):
                match = validator.validate(path, "apk", expected_signer=digest)
                mismatch = validator.validate(path, "apk", expected_signer="cd" * 32)
            self.assertEqual(match["checks"]["expected_signer"], "matched")
            self.assertEqual(mismatch["checks"]["expected_signer"], "mismatch")
            self.assertEqual(mismatch["state"], "invalid")

    def test_apk_expected_package_and_version_metadata_mismatches_fail(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "sample.apk"
            self.make_apk(path)
            class Completed:
                returncode = 0
                stdout = "package: name='org.example.app' versionCode='17' versionName='1.7.0'\n"
                stderr = ""
            with mock.patch.object(validator, "find_tool", side_effect=lambda name, explicit_path="": "/bin/aapt" if name == "aapt" else None), mock.patch.object(validator, "run", return_value=Completed()):
                correct = validator.validate(path, "apk", expected_package="org.example.app",
                                              expected_version_name="1.7.0", expected_version_code="17")
                mismatch = validator.validate(path, "apk", expected_package="org.example.app",
                                               expected_version_name="2.0.0", expected_version_code="17")
            self.assertEqual(correct["checks"]["expected_version"], "matched")
            self.assertEqual(mismatch["checks"]["expected_version"], "mismatch")
            self.assertEqual(mismatch["state"], "invalid")

    def test_aab_bundletool_digest_pin_is_required_and_enforced(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "sample.aab"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("BundleConfig.pb", b"cfg")
                archive.writestr("base/manifest/AndroidManifest.xml", b"manifest")
            tool = Path(temp) / "bundletool"
            tool.write_text("#!/bin/sh\nexit 0\n")
            tool.chmod(0o755)
            with mock.patch.object(validator, "find_tool", side_effect=lambda name, explicit_path="": str(tool) if name == "bundletool" else None), mock.patch.object(validator.shutil, "which", return_value=None):
                missing_pin = validator.validate(path, "aab", require_signature=True,
                                                  require_release_tools=True, bundletool_path=str(tool))
                wrong_pin = validator.validate(path, "aab", require_signature=True,
                                               require_release_tools=True, bundletool_path=str(tool),
                                               bundletool_sha256="00" * 32)
            self.assertEqual(missing_pin["state"], "incomplete_validation")
            self.assertIn("pinned bundletool SHA-256", missing_pin["missing_tools"])
            self.assertEqual(wrong_pin["state"], "invalid")
            self.assertEqual(wrong_pin["checks"]["bundletool"], "digest_mismatch")

    def test_aab_expected_signer_fingerprint_match_and_mismatch(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / "sample.aab"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("BundleConfig.pb", b"cfg")
                archive.writestr("base/manifest/AndroidManifest.xml", b"manifest")
            bundletool = root / "bundletool"
            bundletool.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            bundletool.chmod(0o700)
            expected = "ab" * 32

            class Completed:
                def __init__(self, stdout="", returncode=0):
                    self.returncode = returncode
                    self.stdout = stdout
                    self.stderr = ""

            def fake_run(command, timeout=120):
                if command[0] == str(bundletool):
                    return Completed()
                if command[0] == "/usr/bin/jarsigner":
                    return Completed("jar verified.")
                if command[0] == "/usr/bin/keytool":
                    return Completed("SHA256: " + ":".join(expected[i:i + 2] for i in range(0, 64, 2)))
                raise AssertionError("Unexpected validation tool: " + str(command[0]))

            with mock.patch.object(validator, "find_tool",
                                   side_effect=lambda name, explicit_path="": str(bundletool) if name == "bundletool" else None), \
                 mock.patch.object(validator.shutil, "which",
                                   side_effect=lambda name: "/usr/bin/" + name if name in ("jarsigner", "keytool") else None), \
                 mock.patch.object(validator, "run", side_effect=fake_run):
                tool_digest = validator.sha256(bundletool)
                matched = validator.validate(
                    path, "aab", expected_signer=expected,
                    require_signature=True, require_release_tools=True,
                    bundletool_path=str(bundletool), bundletool_sha256=tool_digest,
                )
                mismatch = validator.validate(
                    path, "aab", expected_signer="cd" * 32,
                    require_signature=True, require_release_tools=True,
                    bundletool_path=str(bundletool), bundletool_sha256=tool_digest,
                )
            self.assertEqual(matched["checks"]["signature"], "valid")
            self.assertEqual(matched["checks"]["expected_signer"], "matched")
            self.assertEqual(matched["state"], "fully_validated")
            self.assertEqual(mismatch["checks"]["expected_signer"], "mismatch")
            self.assertEqual(mismatch["state"], "invalid")

    def test_aab_requires_bundletool_and_signature_tools_when_release(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "sample.aab"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("BundleConfig.pb", b"cfg")
                archive.writestr("base/manifest/AndroidManifest.xml", b"manifest")
            with mock.patch.object(validator.shutil, "which", return_value=None):
                result = validator.validate(path, "aab", require_signature=True, require_release_tools=True)
            self.assertEqual(result["state"], "incomplete_validation")
            self.assertIn("bundletool", result["missing_tools"])
            self.assertIn("jarsigner", result["missing_tools"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
