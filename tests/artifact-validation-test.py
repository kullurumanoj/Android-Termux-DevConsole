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
                stdout = "Verifies\\nSigner #1 certificate SHA-256 digest: " + digest + "\\n"
                stderr = ""
            with mock.patch.object(validator, "find_tool", side_effect=lambda name: "/bin/" + name if name in ("zipalign", "apksigner", "aapt") else None), mock.patch.object(validator, "run", return_value=Completed()):
                match = validator.validate(path, "apk", expected_signer=digest)
                mismatch = validator.validate(path, "apk", expected_signer="cd" * 32)
            self.assertEqual(match["checks"]["expected_signer"], "matched")
            self.assertEqual(mismatch["checks"]["expected_signer"], "mismatch")
            self.assertEqual(mismatch["state"], "invalid")

    def test_aab_bundletool_digest_pin_is_required_and_enforced(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "sample.aab"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("BundleConfig.pb", b"cfg")
                archive.writestr("base/manifest/AndroidManifest.xml", b"manifest")
            tool = Path(temp) / "bundletool"
            tool.write_text("#!/bin/sh\\nexit 0\\n")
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
