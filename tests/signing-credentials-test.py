#!/usr/bin/env python3
from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "web"))
SPEC = importlib.util.spec_from_file_location("devconsole_server", ROOT / "web" / "server.py")
server = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
sys.modules[SPEC.name] = server
SPEC.loader.exec_module(server)


class RememberedSigningCredentialTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.state_root = root / "state"
        self.keystore = root / "production.jks"
        self.keystore.write_bytes(b"test-keystore-material-v1")
        self.values = {
            "LOCAL_KEYSTORE_PATH": str(self.keystore),
            "LOCAL_KEY_ALIAS": "production",
        }
        self.slug = "sample-project"
        self.store_password = "store-password-fixture"
        self.key_password = "private-key-password-fixture"

    def test_opt_in_store_uses_private_permissions_and_round_trips(self):
        server._write_signing_credentials(
            self.state_root, self.slug, self.values,
            self.store_password, self.key_password,
        )
        directory = self.state_root / server.SIGNING_CREDENTIALS_DIRECTORY
        path = directory / (self.slug + ".json")
        self.assertEqual(directory.stat().st_mode & 0o777, 0o700)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.state_root.stat().st_mode & 0o777, 0o700)
        self.assertTrue(server._has_signing_credentials(self.state_root, self.slug))
        self.assertEqual(
            server._read_signing_credentials(self.state_root, self.slug, self.values),
            {
                "store_password": self.store_password,
                "key_password": self.key_password,
            },
        )

    def test_keystore_replacement_invalidates_saved_passwords(self):
        server._write_signing_credentials(
            self.state_root, self.slug, self.values,
            self.store_password, self.key_password,
        )
        self.keystore.write_bytes(b"different-production-keystore")
        self.assertIsNone(
            server._read_signing_credentials(self.state_root, self.slug, self.values)
        )
        self.assertFalse(
            (self.state_root / server.SIGNING_CREDENTIALS_DIRECTORY / (self.slug + ".json")).exists()
        )

    def test_profile_scoping_and_explicit_forget(self):
        server._write_signing_credentials(
            self.state_root, self.slug, self.values,
            self.store_password, self.key_password,
        )
        self.assertFalse(server._has_signing_credentials(self.state_root, "another-project"))
        self.assertTrue(server._delete_signing_credentials(self.state_root, self.slug))
        self.assertFalse(server._delete_signing_credentials(self.state_root, self.slug))
        self.assertFalse(server._has_signing_credentials(self.state_root, self.slug))

    def test_refuses_symlinked_vault_file(self):
        directory = self.state_root / server.SIGNING_CREDENTIALS_DIRECTORY
        directory.mkdir(parents=True)
        outside = Path(self.temp.name) / "outside.json"
        outside.write_text("do not overwrite", encoding="utf-8")
        (directory / (self.slug + ".json")).symlink_to(outside)
        with self.assertRaises(OSError):
            server._write_signing_credentials(
                self.state_root, self.slug, self.values,
                self.store_password, self.key_password,
            )
        self.assertEqual(outside.read_text(encoding="utf-8"), "do not overwrite")


if __name__ == "__main__":
    unittest.main()
