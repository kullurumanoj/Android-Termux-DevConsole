#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import importlib.util
import io
import os
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("termux_backup", ROOT / "tools" / "termux_backup.py")
backup = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
sys.modules[SPEC.name] = backup
SPEC.loader.exec_module(backup)


class BackupPathTests(unittest.TestCase):
    def test_archive_path_accepts_expected_roots(self):
        self.assertEqual(backup.safe_member_path("home/.ssh/id_ed25519").parts,
                         ("home", ".ssh", "id_ed25519"))
        self.assertEqual(backup.safe_member_path("prefix-etc/apt/sources.list").parts,
                         ("prefix-etc", "apt", "sources.list"))
        self.assertEqual(backup.safe_member_path("metadata/manifest.json").parts,
                         ("metadata", "manifest.json"))

    def test_archive_path_rejects_escape_and_noncanonical_segments(self):
        for value in (
            "../outside", "home/../../outside", "/home/file", "home/./file",
            "home//file", "home\\file", "outside/file", "home/name\x00evil",
        ):
            with self.subTest(value=value):
                with self.assertRaises(backup.BackupError):
                    backup.safe_member_path(value)

    def test_symlink_must_be_relative_and_remain_within_tree(self):
        self.assertTrue(backup.safe_relative_symlink(("repo", "link"), "target"))
        self.assertTrue(backup.safe_relative_symlink(("repo", "link"), "../other"))
        self.assertFalse(backup.safe_relative_symlink(("repo", "link"), "../../outside"))
        self.assertFalse(backup.safe_relative_symlink(("home", "repo", "link"), "../../outside", archive_path=True))
        self.assertFalse(backup.safe_relative_symlink(("home", "link"), "../outside", archive_path=True))
        self.assertFalse(backup.safe_relative_symlink(("home", "repo", "link"), "/storage/emulated/0"))
        self.assertFalse(backup.safe_relative_symlink(("home", "repo", "link"), "bad\\target"))
        self.assertFalse(backup.safe_relative_symlink(("home", "repo", "link"), "bad\x00target"))


class BackupSelectionTests(unittest.TestCase):
    def test_generated_caches_and_build_outputs_are_excluded(self):
        excluded = [
            (".cache", "pip"),
            (".npm", "_cacache"),
            ("project", "node_modules", "package"),
            ("project", "build", "outputs", "apk"),
            (".gradle", "caches", "modules-2"),
            (".gradle", "wrapper", "dists", "gradle-9"),
            (".local", "state", "android-devconsole", "logs", "build.log"),
            (".local", "state", "android-devconsole", "gradle-distributions", "gradle-9.zip"),
        ]
        for path in excluded:
            with self.subTest(path=path):
                self.assertTrue(backup.excluded_home_path(path))

    def test_user_data_and_source_repositories_are_kept(self):
        kept = [
            (".ssh", "id_ed25519"),
            (".config", "gh", "hosts.yml"),
            (".termux", "termux.properties"),
            ("projects", "tool.py"),
            ("Android-Termux-DevConsole", ".git", "config"),
            ("venvs", "automation", "bin", "python"),
            ("venvs", "automation", "lib", "python3.13", "site-packages", "requests"),
        ]
        for path in kept:
            with self.subTest(path=path):
                self.assertFalse(backup.excluded_home_path(path))

    def test_repository_name_validation(self):
        for value in ("owner/repo", "user-name/termux-devconsole-backups", "owner/repo.name"):
            self.assertEqual(backup.validate_repository(value), value)
        for value in ("", "owner", "owner/repo/extra", "../repo", "owner/.bad"):
            if value == "":
                continue
            with self.subTest(value=value):
                with self.assertRaises(backup.BackupError):
                    backup.validate_repository(value)


class BackupIntegrityTests(unittest.TestCase):
    def test_passphrase_minimum_length(self):
        original = sys.stdin
        try:
            sys.stdin = io.StringIO("short\n")
            with self.assertRaises(backup.BackupError):
                backup.read_passphrase(from_stdin=True)
            sys.stdin = io.StringIO("a-good-long-passphrase\n")
            self.assertEqual(backup.read_passphrase(from_stdin=True), "a-good-long-passphrase")
        finally:
            sys.stdin = original

    def test_sha256_verification_and_tamper_detection(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive = root / "snapshot.tar.gz.gpg"
            archive.write_bytes(b"encrypted snapshot bytes")
            checksum = backup.write_checksum(archive)
            backup.verify_checksum(archive, checksum)
            archive.write_bytes(b"modified snapshot")
            with self.assertRaisesRegex(backup.BackupError, "SHA-256 verification failed"):
                backup.verify_checksum(archive, checksum)

    def test_archive_metadata_rejects_unrecognized_format(self):
        with tempfile.TemporaryDirectory() as temp:
            archive = Path(temp) / "snapshot.tar.gz"
            with tarfile.open(archive, "w:gz") as tar:
                for name, data in (
                    ("metadata/manifest.json", b'{"format":"wrong","format_version":1}'),
                    ("metadata/packages-manual.txt", b"git\n"),
                ):
                    info = tarfile.TarInfo(name)
                    info.size = len(data)
                    tar.addfile(info, io.BytesIO(data))
            with self.assertRaisesRegex(backup.BackupError, "not a DevConsole Termux backup"):
                backup.read_archive_metadata(archive)

    def test_manifest_and_manual_package_inventory(self):
        with tempfile.TemporaryDirectory() as temp:
            archive = Path(temp) / "snapshot.tar.gz"
            manifest = {
                "format": "android-termux-devconsole-backup",
                "format_version": backup.FORMAT_VERSION,
                "manual_packages": ["git", "python"],
            }
            with tarfile.open(archive, "w:gz") as tar:
                entries = (
                    ("metadata/manifest.json", __import__("json").dumps(manifest).encode()),
                    ("metadata/packages-manual.txt", b"git\npython\nnot a package name!\n"),
                )
                for name, data in entries:
                    info = tarfile.TarInfo(name)
                    info.size = len(data)
                    tar.addfile(info, io.BytesIO(data))
            parsed, packages = backup.read_archive_metadata(archive)
            self.assertEqual(parsed["format"], "android-termux-devconsole-backup")
            self.assertEqual(packages, ["git", "python"])


class PortableBootstrapTests(unittest.TestCase):
    def test_backup_copies_standalone_restore_helper_and_instructions(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "installed-backup-tool.py"
            source.write_text("# portable helper test\n", encoding="utf-8")
            destination = root / "TermuxPortable"
            destination.mkdir()
            with patch.object(backup, "__file__", str(source)):
                script, readme = backup.write_portable_restore_helper(destination)
            self.assertEqual(script.read_text(encoding="utf-8"), "# portable helper test\n")
            self.assertEqual(script.stat().st_mode & 0o777, 0o600)
            instructions = readme.read_text(encoding="utf-8")
            self.assertIn("termux-setup-storage", instructions)
            self.assertIn("restore local", instructions)
            self.assertIn("restore github", instructions)
            self.assertIn("The Termux Android app itself", instructions)


class BackupRestoreTests(unittest.TestCase):
    def test_extract_restores_home_and_prefix_etc(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            old_home, old_prefix = backup.HOME, backup.PREFIX
            backup.HOME, backup.PREFIX = root / "home", root / "prefix"
            backup.HOME.mkdir()
            backup.PREFIX.mkdir()
            archive = root / "snapshot.tar.gz"
            try:
                with tarfile.open(archive, "w:gz") as tar:
                    entries = {
                        "home/.ssh/id_ed25519": b"PRIVATE-KEY-TEST",
                        "prefix-etc/apt/sources.list.d/tur.list": b"deb https://example.invalid tur-packages tur\n",
                        "metadata/manifest.json": b"{}",
                    }
                    for name, data in entries.items():
                        info = tarfile.TarInfo(name)
                        info.size = len(data)
                        info.mode = 0o600
                        tar.addfile(info, io.BytesIO(data))
                count, skipped = backup.extract_snapshot(archive)
                self.assertEqual(count, 2)
                self.assertEqual(skipped, 0)
                self.assertEqual((backup.HOME / ".ssh/id_ed25519").read_bytes(), b"PRIVATE-KEY-TEST")
                self.assertEqual(
                    (backup.PREFIX / "etc/apt/sources.list.d/tur.list").read_bytes(),
                    b"deb https://example.invalid tur-packages tur\n",
                )
            finally:
                backup.HOME, backup.PREFIX = old_home, old_prefix

    def test_prefix_only_restore_does_not_touch_home(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            old_home, old_prefix = backup.HOME, backup.PREFIX
            backup.HOME, backup.PREFIX = root / "home", root / "prefix"
            backup.HOME.mkdir()
            backup.PREFIX.mkdir()
            (backup.HOME / "keep.txt").write_text("existing", encoding="utf-8")
            archive = root / "snapshot.tar.gz"
            try:
                with tarfile.open(archive, "w:gz") as tar:
                    for name, data in (
                        ("home/replace.txt", b"from snapshot"),
                        ("prefix-etc/apt/sources.list", b"deb example stable main\n"),
                    ):
                        info = tarfile.TarInfo(name)
                        info.size = len(data)
                        tar.addfile(info, io.BytesIO(data))
                count, _ = backup.extract_snapshot(archive, {"prefix-etc"})
                self.assertEqual(count, 1)
                self.assertTrue((backup.HOME / "keep.txt").is_file())
                self.assertFalse((backup.HOME / "replace.txt").exists())
                self.assertTrue((backup.PREFIX / "etc/apt/sources.list").is_file())
            finally:
                backup.HOME, backup.PREFIX = old_home, old_prefix

    def test_restore_rejects_archive_path_traversal_before_writing(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            old_home, old_prefix = backup.HOME, backup.PREFIX
            backup.HOME, backup.PREFIX = root / "home", root / "prefix"
            backup.HOME.mkdir()
            backup.PREFIX.mkdir()
            archive = root / "malicious.tar.gz"
            try:
                with tarfile.open(archive, "w:gz") as tar:
                    info = tarfile.TarInfo("home/../../outside.txt")
                    data = b"must not be written"
                    info.size = len(data)
                    tar.addfile(info, io.BytesIO(data))
                with self.assertRaises(backup.BackupError):
                    backup.extract_snapshot(archive)
                self.assertFalse((root / "outside.txt").exists())
            finally:
                backup.HOME, backup.PREFIX = old_home, old_prefix


if __name__ == "__main__":
    unittest.main(verbosity=2)
