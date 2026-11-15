#!/usr/bin/env python3
from __future__ import annotations

import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("signer_policy", ROOT / "web" / "signer_policy.py")
policy = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(policy)


class SignerPolicyTests(unittest.TestCase):
    def test_normalizes_colons_and_case(self):
        value = "AB" * 32
        colonized = ":".join(value[i:i + 2] for i in range(0, 64, 2))
        self.assertEqual(policy.normalize_fingerprint(colonized), "ab" * 32)

    def test_rejects_malformed_or_non_text_fingerprints(self):
        for value in ("a" * 63, "g" * 64, "ab" * 31 + ":", 123, ["ab"]):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    policy.normalize_fingerprint(value)

    def test_audit_records_initial_pin_rotation_and_clear(self):
        first, second = "ab" * 32, "cd" * 32
        records = [
            policy.make_rotation_record("", first),
            policy.make_rotation_record(first, second),
            policy.make_rotation_record(second, ""),
        ]
        self.assertEqual(
            [item["action"] for item in records],
            ["initial_pin", "rotation", "cleared"],
        )
        with tempfile.TemporaryDirectory() as temp:
            policy.write_rotation_history(Path(temp), "sample-project", records)
            self.assertEqual(policy.read_rotation_history(Path(temp), "sample-project"), records)
            stored = Path(temp) / "signer-rotations" / "sample-project.json"
            self.assertEqual(stored.stat().st_mode & 0o777, 0o600)
            self.assertEqual(stored.parent.stat().st_mode & 0o777, 0o700)

    def test_rejects_path_traversal_and_symlink_history(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with self.assertRaises(ValueError):
                policy.read_rotation_history(root, "../escape")
            target = root / "target.json"
            target.write_text("[]", encoding="utf-8")
            folder = root / "signer-rotations"
            folder.mkdir()
            (folder / "sample-project.json").symlink_to(target)
            with self.assertRaises(OSError):
                policy.read_rotation_history(root, "sample-project")
            with self.assertRaises(OSError):
                policy.write_rotation_history(
                    root, "sample-project", [policy.make_rotation_record("", "ab" * 32)]
                )

    def test_rejects_symlinked_config_root_and_history_directory(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            actual = base / "actual"
            actual.mkdir()
            alias = base / "config-alias"
            alias.symlink_to(actual, target_is_directory=True)
            record = [policy.make_rotation_record("", "ab" * 32)]
            with self.assertRaises(OSError):
                policy.read_rotation_history(alias, "sample-project")
            with self.assertRaises(OSError):
                policy.write_rotation_history(alias, "sample-project", record)

            outside = base / "outside"
            outside.mkdir()
            (actual / "signer-rotations").symlink_to(outside, target_is_directory=True)
            with self.assertRaises(OSError):
                policy.read_rotation_history(actual, "sample-project")
            with self.assertRaises(OSError):
                policy.write_rotation_history(actual, "sample-project", record)
            self.assertEqual(list(outside.iterdir()), [])

    def test_rejects_malformed_history_and_timezone_free_timestamps(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            record = policy.make_rotation_record("", "ab" * 32)
            record["at"] = "2026-11-14T12:00:00"
            with self.assertRaises(ValueError):
                policy.write_rotation_history(root, "sample-project", [record])

    def test_history_access_uses_termux_anchors_when_filesystem_root_is_not_openable(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            home = base / "termux-home"
            home.mkdir()
            temp_anchor = base / "termux-prefix" / "tmp"
            temp_anchor.mkdir(parents=True)
            home_config = home / ".config" / "android-devconsole"
            home_config.mkdir(parents=True)
            temp_config = temp_anchor / "test-config"
            temp_config.mkdir()
            record = [policy.make_rotation_record("", "ab" * 32)]
            real_open = os.open
            root_open_attempts = []

            def deny_filesystem_root(path, *args, **kwargs):
                if os.fspath(path) == os.sep and "dir_fd" not in kwargs:
                    root_open_attempts.append(os.fspath(path))
                    raise PermissionError(13, "simulated Android app-sandbox root restriction", os.sep)
                return real_open(path, *args, **kwargs)

            supported_dir_fd = set(os.supports_dir_fd)
            with patch.object(policy.Path, "home", return_value=home):
                with patch.object(policy.tempfile, "gettempdir", return_value=str(temp_anchor)):
                    with patch.object(policy.os, "open", side_effect=deny_filesystem_root) as patched_open:
                        # The production guard checks the identity of os.open.
                        # Register this test wrapper as dir_fd-capable so the
                        # test exercises anchor selection rather than rejecting
                        # its own monkeypatch before any filesystem operation.
                        with patch.object(policy.os, "supports_dir_fd", supported_dir_fd | {patched_open}):
                            policy.write_rotation_history(home_config, "home-project", record)
                            self.assertEqual(
                                policy.read_rotation_history(home_config, "home-project"),
                                record,
                            )

                            # Temporary test/config roots also use an app-owned
                            # anchor on Termux when they are outside HOME.
                            policy.write_rotation_history(temp_config, "temp-project", record)
                            self.assertEqual(
                                policy.read_rotation_history(temp_config, "temp-project"),
                                record,
                            )

                            # The HOME-relative path walk must still reject symlinked
                            # descendants instead of weakening the original boundary.
                            alias = home / "config-alias"
                            alias.symlink_to(home_config, target_is_directory=True)
                            with self.assertRaises(OSError):
                                policy.read_rotation_history(alias, "home-project")

            self.assertEqual(root_open_attempts, [])

    def test_missing_profile_history_is_empty_even_when_directory_exists(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "signer-rotations"
            folder.mkdir(mode=0o700)
            self.assertEqual(policy.read_rotation_history(Path(temp), "other-project"), [])

    def test_history_entry_count_is_bounded(self):
        with tempfile.TemporaryDirectory() as temp:
            records = [policy.make_rotation_record("", f"{i:064x}") for i in range(101)]
            with self.assertRaises(ValueError):
                policy.write_rotation_history(Path(temp), "sample-project", records)


if __name__ == "__main__":
    unittest.main(verbosity=2)
