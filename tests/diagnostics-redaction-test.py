#!/usr/bin/env python3
"""Regression tests for local diagnostics export redaction."""
from __future__ import annotations
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "web"))
import diagnostics_export as diagnostics


class DiagnosticsRedactionTests(unittest.TestCase):
    def test_redacts_secret_assignments_and_provider_token_formats(self):
        sample = (
            "password=correct-horse token:ghp_123456789012345678901234 "
            "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.sensitive.signature "
            "client_secret='private value' ordinary_timeout=30"
        )
        output = diagnostics.redact_diagnostic_text(sample)
        for secret in ("correct-horse", "ghp_123456789012345678901234",
                       "eyJhbGciOiJIUzI1NiJ9.sensitive.signature", "private value"):
            self.assertNotIn(secret, output)
        self.assertIn("ordinary_timeout=30", output)

    def test_redacts_url_userinfo_query_credentials_and_private_keys(self):
        sample = (
            "https://user:super-secret@example.invalid/path?access_token=secret123 "
            "-----BEGIN PRIVATE KEY-----\nprivate-material\n-----END PRIVATE KEY-----"
        )
        output = diagnostics.redact_diagnostic_text(sample)
        for secret in ("super-secret", "secret123", "private-material"):
            self.assertNotIn(secret, output)
        self.assertIn("[REDACTED PRIVATE KEY]", output)

    def test_redacts_github_repository_urls_and_common_local_roots(self):
        sample = "https://github.com/acme/private-app git@github.com:acme/private-app.git " + str(Path.home() / "projects/private-app")
        output = diagnostics.redact_diagnostic_text(sample)
        self.assertNotIn("acme/private-app", output)
        self.assertNotIn(str(Path.home()), output)
        self.assertIn("[REDACTED_REPOSITORY]", output)

    def test_repository_metadata_can_be_excluded_without_dropping_job_status(self):
        record = {
            "id": "job-1",
            "status": "completed",
            "context": {
                "github_repo": "acme/private",
                "branch": "production",
                "commit": "deadbeef",
                "build_dir": "/private/build",
                "artifact_candidates": [{"relative_path": "app/build.apk"}],
                "task": "release",
            },
        }
        output = diagnostics.without_diagnostic_repository_metadata(record)
        self.assertEqual(output["status"], "completed")
        self.assertEqual(output["context"]["task"], "release")
        for private_value in ("acme/private", "production", "deadbeef", "/private/build", "artifact_candidates"):
            self.assertNotIn(private_value, repr(output))

    def test_recursively_redacts_sensitive_json_keys_and_string_values(self):
        record = {
            "job": "build",
            "environment": {"GITHUB_TOKEN": "fake-token", "status": "password=hunter2"},
            "note": "timeout=20",
        }
        output = diagnostics.redact_diagnostic_json(record)
        self.assertEqual(output["environment"]["GITHUB_TOKEN"], "[REDACTED]")
        self.assertNotIn("hunter2", output["environment"]["status"])
        self.assertEqual(output["note"], "timeout=20")


if __name__ == "__main__":
    unittest.main(verbosity=2)
