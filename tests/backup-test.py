#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import sys
import tarfile
import tempfile
import zipfile
import unittest
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("termux_backup", ROOT / "tools" / "termux_backup.py")
backup = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
sys.modules[SPEC.name] = backup
SPEC.loader.exec_module(backup)



def add_required_snapshot_metadata(tar):
    manifest = {
        "format": "android-termux-devconsole-backup",
        "format_version": backup.FORMAT_VERSION,
    }
    for name, payload in (
        ("metadata/manifest.json", json.dumps(manifest).encode("utf-8")),
        ("metadata/packages-manual.txt", b""),
    ):
        info = tarfile.TarInfo(name)
        info.size = len(payload)
        info.mode = 0o600
        tar.addfile(info, io.BytesIO(payload))


class BackupTreeTests(unittest.TestCase):
    def test_remembered_signing_password_vault_is_excluded_from_backups(self):
        relative = (
            ".local", "state", "android-devconsole",
            "signing-credentials", "example-project.json",
        )
        self.assertTrue(backup.excluded_home_path(relative))

    def test_add_tree_summarizes_nonportable_entries_and_continues(self):
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source"
            source.mkdir()
            unsupported = source / "unsupported.socket"
            unsupported.write_text("mock unsupported filesystem entry", encoding="utf-8")
            included = source / "z-kept.txt"
            included.write_text("archive this file", encoding="utf-8")
            outside = root / "outside.txt"
            outside.write_text("must not be followed", encoding="utf-8")
            external_link = source / "external-link"
            external_link.symlink_to(outside)
            archive = root / "snapshot.tar.gz"
            skipped = {}

            with tarfile.open(archive, "w:gz") as tar:
                real_gettarinfo = tar.gettarinfo

                def gettarinfo(name=None, arcname=None, fileobj=None):
                    if Path(name) == unsupported:
                        return None
                    return real_gettarinfo(name, arcname=arcname, fileobj=fileobj)

                with patch.object(tar, "gettarinfo", side_effect=gettarinfo):
                    backup.add_tree(
                        tar, source, "home", (), lambda _relative: False,
                        skipped=skipped,
                    )

            with tarfile.open(archive, "r:gz") as tar:
                archived_names = {member.name for member in tar.getmembers()}

            self.assertIn("home/z-kept.txt", archived_names)
            self.assertNotIn("home/unsupported.socket", archived_names)
            self.assertNotIn("home/external-link", archived_names)
            self.assertEqual(skipped["unsupported"]["count"], 1)
            self.assertEqual(skipped["unsupported"]["examples"], ["home/unsupported.socket"])
            self.assertEqual(skipped["symlink"]["count"], 1)
            self.assertEqual(skipped["symlink"]["examples"], ["home/external-link"])

            with patch.object(backup, "say") as say:
                backup.report_archive_skips(skipped)
            self.assertEqual(say.call_count, 2)
            self.assertIn("Skipped 1 unsupported filesystem entries", say.call_args_list[0].args[0])
            self.assertIn("Skipped 1 non-portable or external symbolic links", say.call_args_list[1].args[0])


class BackupPathTests(unittest.TestCase):
    def test_archive_path_accepts_expected_roots(self):
        self.assertEqual(backup.safe_member_path("home/.ssh/id_ed25519").parts,
                         ("home", ".ssh", "id_ed25519"))
        self.assertEqual(backup.safe_member_path("prefix-etc/apt/sources.list").parts,
                         ("prefix-etc", "apt", "sources.list"))
        self.assertEqual(backup.safe_member_path("metadata/manifest.json").parts,
                         ("metadata", "manifest.json"))
        self.assertEqual(backup.safe_member_path("home/project/").parts,
                         ("home", "project"))

    def test_archive_path_rejects_escape_and_noncanonical_segments(self):
        for value in (
            "../outside", "home/../../outside", "/home/file", "home/./file",
            "home//file", "home\\file", "outside/file", "home/name\x00evil",
        ):
            with self.subTest(value=value):
                with self.assertRaises(backup.BackupError):
                    backup.safe_member_path(value)

    def test_archive_path_enforces_length_and_depth_quotas(self):
        with self.assertRaisesRegex(backup.BackupError, "length limit"):
            backup.safe_member_path("home/" + ("x" * backup.MAX_RESTORE_PATH_BYTES))
        deep_path = "home/" + "/".join("d" for _ in range(backup.MAX_RESTORE_PATH_DEPTH))
        with self.assertRaisesRegex(backup.BackupError, "depth limit"):
            backup.safe_member_path(deep_path)

    def test_tarfile_directory_entries_with_trailing_slash_restore_successfully(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source"
            (source / "nested").mkdir(parents=True)
            (source / "nested" / "value.txt").write_text("staged directory entry", encoding="utf-8")
            archive = root / "directory.tar.gz"
            with tarfile.open(archive, "w:gz") as tar:
                tar.add(source, arcname="home/project")
                for name, payload in (
                    ("metadata/manifest.json", b'{"format":"android-termux-devconsole-backup","format_version":2}'),
                    ("metadata/packages-manual.txt", b""),
                ):
                    info = tarfile.TarInfo(name)
                    info.size = len(payload)
                    tar.addfile(info, io.BytesIO(payload))
            old_home, old_prefix = backup.HOME, backup.PREFIX
            home, prefix = root / "home", root / "prefix"
            home.mkdir()
            prefix.mkdir()
            backup.HOME, backup.PREFIX = home, prefix
            try:
                count, _ = backup.extract_snapshot(archive, {"home"})
                self.assertEqual(count, 1)
                self.assertEqual((home / "project/nested/value.txt").read_text(encoding="utf-8"),
                                 "staged directory entry")
            finally:
                backup.HOME, backup.PREFIX = old_home, old_prefix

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
            (".gradle", "daemon", "9.3.1", "daemon-1.out.log"),
            (".local", "state", "android-devconsole", "logs", "build.log"),
            (".gradle", "caches", "modules-2", "artifact.bin"),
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


class BackupDestinationTests(unittest.TestCase):
    def test_default_backup_folder_is_termux_portable(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp) / "termux-home"
            shared = home / "storage" / "shared"
            shared.mkdir(parents=True)
            with patch.object(backup, "HOME", home):
                result = backup.backup_root()
            self.assertEqual(result, shared / "TermuxPortable")
            self.assertTrue(result.is_dir())

    def test_custom_relative_and_absolute_shared_storage_folders(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp) / "termux-home"
            shared = home / "storage" / "shared"
            shared.mkdir(parents=True)
            with patch.object(backup, "HOME", home):
                relative = backup.backup_root("Documents/DevConsole")
                absolute = backup.backup_root(str(shared / "Backups" / "Termux"))
            self.assertEqual(relative, shared / "Documents" / "DevConsole")
            self.assertEqual(absolute, shared / "Backups" / "Termux")
            self.assertTrue(relative.is_dir())
            self.assertTrue(absolute.is_dir())

    def test_backup_destination_rejects_private_storage_and_path_escape(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            home = root / "termux-home"
            shared = home / "storage" / "shared"
            shared.mkdir(parents=True)
            outside = root / "outside"
            outside.mkdir()
            with patch.object(backup, "HOME", home):
                for invalid in (
                    str(home / ".config" / "private-backups"),
                    str(outside / "backups"),
                    "../outside",
                    "Documents/../../outside",
                    "bad\nfolder",
                ):
                    with self.subTest(invalid=invalid):
                        with self.assertRaises(backup.BackupError):
                            backup.backup_root(invalid)
                (shared / "external-link").symlink_to(outside, target_is_directory=True)
                with self.assertRaises(backup.BackupError):
                    backup.backup_root(shared / "external-link" / "backups")

    def test_local_restore_accepts_custom_shared_storage_directory(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp) / "termux-home"
            shared = home / "storage" / "shared"
            custom = shared / "Documents" / "DevConsole"
            custom.mkdir(parents=True)
            archive = custom / ("snapshot" + backup.ARCHIVE_SUFFIX)
            archive.write_bytes(b"encrypted-test")
            with patch.object(backup, "HOME", home):
                self.assertEqual(backup.allowed_local_snapshot(str(archive)), archive.resolve())

    def test_local_restore_folder_prompts_when_multiple_snapshots_exist(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp) / "termux-home"
            shared = home / "storage" / "shared"
            custom = shared / "Documents" / "DevConsole"
            custom.mkdir(parents=True)
            older = custom / ("termux-devconsole-20261114T100000Z" + backup.ARCHIVE_SUFFIX)
            newer = custom / ("termux-devconsole-20261115T100000Z" + backup.ARCHIVE_SUFFIX)
            for archive in (older, newer):
                archive.write_bytes(b"encrypted-test")
                archive.with_name(archive.name + ".sha256").write_text("0" * 64 + "  " + archive.name + "\n")
            os.utime(older, (100, 100))
            os.utime(newer, (200, 200))
            with patch.object(backup, "HOME", home), patch("builtins.input", return_value="1"):
                selected = backup.allowed_local_snapshot(str(custom), interactive=True)
            self.assertEqual(selected, newer.resolve())

    def test_local_restore_refuses_to_guess_when_multiple_snapshots_exist_noninteractive(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp) / "termux-home"
            shared = home / "storage" / "shared"
            custom = shared / "Documents" / "DevConsole"
            custom.mkdir(parents=True)
            for stamp in ("20261114T100000Z", "20261115T100000Z"):
                archive = custom / ("termux-devconsole-" + stamp + backup.ARCHIVE_SUFFIX)
                archive.write_bytes(b"encrypted-test")
                archive.with_name(archive.name + ".sha256").write_text("0" * 64 + "  " + archive.name + "\n")
            with patch.object(backup, "HOME", home):
                with self.assertRaisesRegex(backup.BackupError, "Refusing to guess"):
                    backup.allowed_local_snapshot(str(custom), interactive=False)

    def test_local_restore_resolves_relative_custom_folder_from_shared_storage(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp) / "termux-home"
            shared = home / "storage" / "shared"
            custom = shared / "Documents" / "DevConsole"
            custom.mkdir(parents=True)
            archive = custom / ("newest" + backup.ARCHIVE_SUFFIX)
            archive.write_bytes(b"encrypted-test")
            archive.with_name(archive.name + ".sha256").write_text("0" * 64 + "  " + archive.name + "\n")
            with patch.object(backup, "HOME", home):
                self.assertEqual(
                    backup.allowed_local_snapshot("Documents/DevConsole"),
                    archive.resolve(),
                )

    def test_portable_recovery_note_selects_its_own_custom_folder(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "termux_backup.py"
            source.write_text("# helper", encoding="utf-8")
            destination = root / "Documents" / "TermuxBackups"
            destination.mkdir(parents=True)
            with patch.object(backup, "__file__", str(source)):
                _, readme = backup.write_portable_restore_helper(destination)
            instructions = readme.read_text(encoding="utf-8")
            self.assertIn(str(destination / "restore.sh"), instructions)

class BackupIntegrityTests(unittest.TestCase):
    def test_local_restore_archive_limit_is_independent_of_github_upload_limit(self):
        self.assertGreater(
            backup.MAX_RESTORE_ARCHIVE_BYTES,
            backup.MAX_GITHUB_ASSET_BYTES,
        )
        self.assertEqual(backup.MAX_RESTORE_ARCHIVE_BYTES, 17 * 1024 * 1024 * 1024)

    def test_terminal_progress_reports_phase_changes_without_protocol_noise(self):
        from contextlib import redirect_stdout
        from unittest.mock import patch

        output = io.StringIO()
        with (
            patch.dict(os.environ, {"ANDROID_DEVCONSOLE_PROGRESS_PROTOCOL": ""}),
            patch.object(backup, "_last_cli_progress_phase", ""),
            redirect_stdout(output),
        ):
            backup.emit_progress(1, "Verifying the backup checksum")
            backup.emit_progress(3, "Verifying the backup checksum")
            backup.emit_progress(8, "Decrypting the backup")

        self.assertEqual(
            output.getvalue().splitlines(),
            ["1% · Verifying the backup checksum", "8% · Decrypting the backup"],
        )
        self.assertNotIn("DEVCONSOLE_PROGRESS", output.getvalue())

    def test_dashboard_progress_uses_machine_readable_protocol_when_requested(self):
        from contextlib import redirect_stdout
        from unittest.mock import patch

        output = io.StringIO()
        with (
            patch.dict(os.environ, {"ANDROID_DEVCONSOLE_PROGRESS_PROTOCOL": "1"}),
            redirect_stdout(output),
        ):
            backup.emit_progress(8, "Decrypting the backup")

        self.assertEqual(output.getvalue(), "DEVCONSOLE_PROGRESS|8|Decrypting the backup\n")

    def test_decrypt_classifies_old_libgcrypt_as_package_mismatch(self):
        import subprocess
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as temp:
            encrypted = Path(temp) / "snapshot.tar.gz.gpg"
            plain = Path(temp) / "snapshot.tar.gz"
            encrypted.write_bytes(b"encrypted snapshot")
            plain.write_bytes(b"partial plaintext")
            result = subprocess.CompletedProcess(
                ["gpg"], 2, stdout=b"",
                stderr=b"gpg: Fatal: libgcrypt is too old (need 1.12.0, have 1.11.0-unknown)",
            )
            with (
                patch.object(backup, "require_tools"),
                patch.object(backup, "emit_progress"),
                patch.object(backup.subprocess, "run", return_value=result),
            ):
                with self.assertRaises(backup.BackupError) as caught:
                    backup.decrypt_archive(encrypted, plain, "a-good-long-passphrase")

        message = str(caught.exception)
        self.assertIn("pkg update && pkg upgrade -y", message)
        self.assertIn("Termux package-version mismatch", message)
        self.assertNotIn("Check the passphrase", message)
        self.assertIn("not a passphrase problem", message)
        self.assertFalse(plain.exists())

    def test_missing_gpg_reports_correct_termux_package_name(self):
        from unittest.mock import patch
        with patch.object(backup.shutil, "which", return_value=None):
            with self.assertRaisesRegex(backup.BackupError, r"pkg install gnupg"):
                backup.require_tools("gpg")

    def test_backup_preflights_gpg_before_passphrase_or_archive_work(self):
        from unittest.mock import patch
        def which(name):
            return "/usr/bin/python" if name == "python" else None
        with patch.object(backup.shutil, "which", side_effect=which), \
             patch.object(backup, "read_passphrase") as read_passphrase, \
             patch.object(backup, "create_snapshot") as create_snapshot, \
             patch.object(backup, "say") as say:
            status = backup.main(["backup", "local", "--passphrase-stdin"])
        self.assertEqual(status, 1)
        read_passphrase.assert_not_called()
        create_snapshot.assert_not_called()
        self.assertIn(
            "pkg install gnupg",
            " ".join(str(call.args[0]) for call in say.call_args_list),
        )

    def test_backup_main_dispatches_without_restore_only_source_argument(self):
        from unittest.mock import patch

        password = "a-good-long-passphrase"
        with (
            patch.object(backup, "require_tools") as require_tools,
            patch.object(backup, "read_passphrase", return_value=password) as read_passphrase,
            patch.object(backup, "backup_command") as backup_command,
            patch.object(backup, "say"),
        ):
            status = backup.main(["backup", "local", "--passphrase-stdin"])

        self.assertEqual(status, 0)
        require_tools.assert_any_call("python")
        require_tools.assert_any_call("gpg")
        read_passphrase.assert_called_once_with(True, confirm=False)
        backup_command.assert_called_once_with("local", None, password, True, None)

    def test_local_restore_main_uses_one_stdin_passphrase(self):
        from unittest.mock import patch

        password = "a-good-long-passphrase"
        selected = Path("/tmp/selected-backup.tar.gz.gpg")
        with (
            patch.object(backup, "require_tools") as require_tools,
            patch.object(backup, "allowed_local_snapshot", return_value=selected) as choose_snapshot,
            patch.object(backup, "read_passphrase", return_value=password) as read_passphrase,
            patch.object(backup, "restore_local_command") as restore_local,
            patch.object(backup, "say"),
        ):
            status = backup.main(["restore", "local", "--passphrase-stdin"])

        self.assertEqual(status, 0)
        require_tools.assert_any_call("python")
        require_tools.assert_any_call("gpg")
        choose_snapshot.assert_called_once_with(None, interactive=False)
        read_passphrase.assert_called_once_with(True, confirm=False)
        restore_local.assert_called_once_with(str(selected), password)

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

    def test_create_snapshot_publishes_encrypted_archive_and_checksum(self):
        from unittest.mock import patch

        class FakeProgress:
            def __init__(self, *args, **kwargs):
                pass

            def advance(self, *args, **kwargs):
                pass

            def finish(self):
                pass

        with tempfile.TemporaryDirectory() as temp:
            destination = Path(temp) / "TermuxPortable"
            destination.mkdir()

            def create_plain_archive(path, include_dev_environment, progress):
                Path(path).write_bytes(b"private plaintext test archive")

            def encrypt_archive(plain, encrypted, password):
                self.assertEqual(password, "a-good-long-passphrase")
                self.assertEqual(plain.read_bytes(), b"private plaintext test archive")
                encrypted.write_bytes(b"mock authenticated encrypted payload")

            with (
                patch.object(backup, "require_tools"),
                patch.object(backup, "backup_root", return_value=destination),
                patch.object(backup, "estimate_backup_size", return_value={"source_bytes": 31}),
                patch.object(backup, "ensure_backup_space"),
                patch.object(backup, "write_portable_restore_helper", return_value=(destination / "helper.py", destination / "README.txt")),
                patch.object(backup, "create_plain_archive", side_effect=create_plain_archive),
                patch.object(backup, "encrypt_archive", side_effect=encrypt_archive),
                patch.object(backup, "ProgressReporter", FakeProgress),
                patch.object(backup, "emit_progress"),
            ):
                archive, checksum = backup.create_snapshot("a-good-long-passphrase")

            self.assertTrue(archive.is_file())
            self.assertTrue(checksum.is_file())
            self.assertTrue(archive.name.endswith(".tar.gz.gpg"))
            self.assertEqual(archive.read_bytes(), b"mock authenticated encrypted payload")
            expected = hashlib.sha256(archive.read_bytes()).hexdigest()
            self.assertEqual(checksum.read_text(encoding="ascii"), f"{expected}  {archive.name}\n")
            self.assertEqual(archive.stat().st_mode & 0o777, 0o600)

    def test_keyboard_interrupt_during_backup_encryption_removes_partial_archive(self):
        from unittest.mock import patch

        class FakeProgress:
            def __init__(self, *args, **kwargs):
                pass
            def advance(self, *args, **kwargs):
                pass
            def finish(self):
                pass

        with tempfile.TemporaryDirectory() as temp:
            destination = Path(temp) / "TermuxPortable"
            destination.mkdir()
            partial_paths = []

            def create_plain_archive(path, include_dev_environment, progress):
                Path(path).write_bytes(b"private plaintext test archive")

            def interrupt_encryption(plain, encrypted, password):
                encrypted.write_bytes(b"incomplete encrypted bytes")
                partial_paths.append(encrypted)
                raise KeyboardInterrupt()

            with (
                patch.object(backup, "require_tools"),
                patch.object(backup, "backup_root", return_value=destination),
                patch.object(backup, "estimate_backup_size", return_value={"source_bytes": 31}),
                patch.object(backup, "ensure_backup_space"),
                patch.object(backup, "write_portable_restore_helper", return_value=(destination / "helper.py", destination / "README.txt")),
                patch.object(backup, "create_plain_archive", side_effect=create_plain_archive),
                patch.object(backup, "encrypt_archive", side_effect=interrupt_encryption),
                patch.object(backup, "ProgressReporter", FakeProgress),
                patch.object(backup, "emit_progress"),
            ):
                with self.assertRaises(KeyboardInterrupt):
                    backup.create_snapshot("a-good-long-passphrase")

            self.assertEqual(len(partial_paths), 1)
            self.assertFalse(partial_paths[0].exists())
            self.assertEqual(list(destination.glob("*.tar.gz.gpg*")), [])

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

    def test_archive_metadata_rejects_duplicate_manifest(self):
        with tempfile.TemporaryDirectory() as temp:
            archive = Path(temp) / "duplicate-manifest.tar.gz"
            with tarfile.open(archive, "w:gz") as tar:
                for name, data in (
                    ("metadata/manifest.json", b'{"format":"android-termux-devconsole-backup","format_version":2}'),
                    ("metadata/manifest.json", b'{"format":"android-termux-devconsole-backup","format_version":2}'),
                    ("metadata/packages-manual.txt", b"git\n"),
                ):
                    info = tarfile.TarInfo(name)
                    info.size = len(data)
                    tar.addfile(info, io.BytesIO(data))
            with self.assertRaisesRegex(backup.BackupError, "duplicate manifest"):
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
            restore_shell = (destination / "restore.sh").read_text(encoding="utf-8")
            self.assertIn("pkg update -y", restore_shell)
            self.assertIn("termux-change-repo", restore_shell)
            self.assertIn("pkg upgrade -y", restore_shell)
            self.assertIn('elif ! gpg --version >/dev/null 2>&1; then', restore_shell)
            self.assertIn("needs_package_repair", restore_shell)
            self.assertIn("libgcrypt", restore_shell)
            self.assertIn("pkg install -y python gnupg", restore_shell)
            self.assertIn("restore local", restore_shell)
            instructions = readme.read_text(encoding="utf-8")
            self.assertIn("termux-setup-storage", instructions)
            self.assertIn("restore.sh", instructions)
            self.assertIn("restore github", instructions)
            self.assertIn(str(script), instructions)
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
                    }
                    for name, data in entries.items():
                        info = tarfile.TarInfo(name)
                        info.size = len(data)
                        info.mode = 0o600
                        tar.addfile(info, io.BytesIO(data))
                    add_required_snapshot_metadata(tar)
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
                    add_required_snapshot_metadata(tar)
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



class RestoreTransactionTests(unittest.TestCase):
    def test_restore_entry_limit_is_enforced_by_full_preflight_and_metadata_reader(self):
        self.assertEqual(backup.MAX_RESTORE_MEMBERS, 350_000)
        self.assertGreater(
            backup.MAX_RESTORE_MEMBERS, 257_828,
            "Restore limit must admit the observed 257,828-entry snapshot.",
        )
        with tempfile.TemporaryDirectory() as temp:
            archive = Path(temp) / "entry-limit.tar.gz"
            with tarfile.open(archive, "w:gz") as tar:
                add_required_snapshot_metadata(tar)
                info = tarfile.TarInfo("home/one.txt")
                payload = b"x"
                info.size = len(payload)
                tar.addfile(info, io.BytesIO(payload))

            with patch.object(backup, "MAX_RESTORE_MEMBERS", 2):
                with self.assertRaisesRegex(backup.BackupError, "too many archive entries"):
                    backup._inspect_snapshot_archive(archive)
                with self.assertRaisesRegex(backup.BackupError, "too many archive entries"):
                    backup.read_archive_metadata(archive)


    def _archive(self, target: Path, entries: dict[str, bytes]) -> Path:
        archive = target / "transaction.tar.gz"
        with tarfile.open(archive, "w:gz") as tar:
            for name, data in (
                ("metadata/manifest.json", b'{"format":"android-termux-devconsole-backup","format_version":2}'),
                ("metadata/packages-manual.txt", b"git\n"),
                *entries.items(),
            ):
                info = tarfile.TarInfo(name)
                info.size = len(data)
                info.mode = 0o600
                tar.addfile(info, io.BytesIO(data))
        return archive

    def test_compression_ratio_and_compressed_size_limits_fail_preflight(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            compressed = self._archive(root, {"home/repeated.bin": b"Z" * (8 * 1024 * 1024)})
            with self.assertRaisesRegex(backup.BackupError, "compression ratio"):
                backup._inspect_snapshot_archive(compressed)
            small = self._archive(root, {"home/file.txt": b"small"})
            from unittest.mock import patch
            with patch.object(backup, "MAX_RESTORE_ARCHIVE_BYTES", small.stat().st_size - 1):
                with self.assertRaisesRegex(backup.BackupError, "Compressed snapshot size"):
                    backup._inspect_snapshot_archive(small)

    def test_archive_quota_and_duplicate_paths_fail_before_live_write(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive = root / "bad.tar.gz"
            with tarfile.open(archive, "w:gz") as tar:
                for name, data in (
                    ("metadata/manifest.json", b'{"format":"android-termux-devconsole-backup","format_version":2}'),
                    ("metadata/packages-manual.txt", b""),
                    ("home/same.txt", b"one"),
                    ("home/same.txt", b"two"),
                ):
                    info = tarfile.TarInfo(name)
                    info.size = len(data)
                    tar.addfile(info, io.BytesIO(data))
            old_home, old_prefix = backup.HOME, backup.PREFIX
            backup.HOME, backup.PREFIX = root / "home", root / "prefix"
            backup.HOME.mkdir()
            backup.PREFIX.mkdir()
            try:
                with self.assertRaisesRegex(backup.BackupError, "duplicate archive paths"):
                    backup.extract_snapshot(archive, {"home"})
                self.assertFalse((backup.HOME / "same.txt").exists())
            finally:
                backup.HOME, backup.PREFIX = old_home, old_prefix

    def test_failed_second_file_rolls_back_first_replacement(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive = self._archive(root, {
                "home/first.txt": b"new-first",
                "home/second.txt": b"new-second",
            })
            old_home, old_prefix = backup.HOME, backup.PREFIX
            home, prefix = root / "home", root / "prefix"
            home.mkdir()
            prefix.mkdir()
            first = home / "first.txt"
            second = home / "second.txt"
            first.write_bytes(b"old-first")
            second.write_bytes(b"old-second")
            original_replace = backup.os.replace
            def fail_second(source, destination):
                if Path(destination) == second and str(source).endswith("second.txt"):
                    raise OSError("injected apply failure")
                return original_replace(source, destination)
            backup.HOME, backup.PREFIX = home, prefix
            try:
                with patch.object(backup.os, "replace", side_effect=fail_second):
                    with self.assertRaisesRegex(backup.BackupError, "rolled back"):
                        backup.extract_snapshot(archive, {"home"})
                self.assertEqual(first.read_bytes(), b"old-first")
                self.assertEqual(second.read_bytes(), b"old-second")
                transaction_root = home / ".local" / "state" / "android-devconsole" / "restore-transactions"
                self.assertFalse(list(transaction_root.glob("restore-*")))
            finally:
                backup.HOME, backup.PREFIX = old_home, old_prefix

    def test_keyboard_interrupt_during_live_apply_rolls_back_restore_transaction(self):
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive = self._archive(root, {
                "home/first.txt": b"new-first",
                "home/second.txt": b"new-second",
            })
            old_home, old_prefix = backup.HOME, backup.PREFIX
            home, prefix = root / "home", root / "prefix"
            home.mkdir()
            prefix.mkdir()
            first = home / "first.txt"
            second = home / "second.txt"
            first.write_bytes(b"old-first")
            second.write_bytes(b"old-second")
            backup.HOME, backup.PREFIX = home, prefix
            original_ensure_parent = backup.ensure_parent_inside
            calls = 0

            def interrupt_after_first_apply(*args, **kwargs):
                nonlocal calls
                calls += 1
                if calls == 2:
                    raise KeyboardInterrupt()
                return original_ensure_parent(*args, **kwargs)

            try:
                with patch.object(backup, "ensure_parent_inside", side_effect=interrupt_after_first_apply):
                    with self.assertRaises(KeyboardInterrupt):
                        backup.extract_snapshot(archive, {"home"})
                self.assertEqual(first.read_bytes(), b"old-first")
                self.assertEqual(second.read_bytes(), b"old-second")
                transaction_root = home / ".local" / "state" / "android-devconsole" / "restore-transactions"
                self.assertFalse(list(transaction_root.glob("restore-*")))
            finally:
                backup.HOME, backup.PREFIX = old_home, old_prefix

    def test_post_apply_configuration_failure_rolls_back_archive_and_guarded_files(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive = self._archive(root, {"home/project/data.txt": b"new data"})
            old_home, old_prefix = backup.HOME, backup.PREFIX
            home, prefix = root / "home", root / "prefix"
            (home / "project").mkdir(parents=True)
            prefix.mkdir()
            (home / "project" / "data.txt").write_bytes(b"old data")
            (home / ".bashrc").write_text("original shell config\n", encoding="utf-8")
            backup.HOME, backup.PREFIX = home, prefix

            def late_configuration_failure():
                (home / ".bashrc").write_text("partially changed\n", encoding="utf-8")
                config = home / ".config" / "android-devconsole"
                config.mkdir(parents=True)
                (config / "android-sdk-env.sh").write_text("new generated config\n", encoding="utf-8")
                raise OSError("injected post-apply configuration failure")

            try:
                with self.assertRaisesRegex(backup.BackupError, "rolled back"):
                    backup.extract_snapshot(
                        archive,
                        {"home"},
                        post_apply=late_configuration_failure,
                        rollback_paths={
                            "home": [
                                ".bashrc",
                                ".config/android-devconsole/android-sdk-env.sh",
                            ],
                        },
                    )
                self.assertEqual((home / "project" / "data.txt").read_bytes(), b"old data")
                self.assertEqual((home / ".bashrc").read_text(encoding="utf-8"), "original shell config\n")
                self.assertFalse((home / ".config" / "android-devconsole" / "android-sdk-env.sh").exists())
                self.assertFalse((home / ".config" / "android-devconsole").exists())
                transaction_root = home / ".local" / "state" / "android-devconsole" / "restore-transactions"
                self.assertFalse(list(transaction_root.glob("restore-*")))
            finally:
                backup.HOME, backup.PREFIX = old_home, old_prefix

    def test_preflight_space_failure_leaves_live_tree_untouched(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive = self._archive(root, {"home/data.bin": b"x" * 1024})
            old_home, old_prefix = backup.HOME, backup.PREFIX
            home, prefix = root / "home", root / "prefix"
            home.mkdir()
            prefix.mkdir()
            existing = home / "keep.txt"
            existing.write_text("unchanged", encoding="utf-8")
            backup.HOME, backup.PREFIX = home, prefix
            try:
                with patch.object(backup.shutil, "disk_usage", return_value=type("Usage", (), {"free": 1})()):
                    with self.assertRaisesRegex(backup.BackupError, "Insufficient free space"):
                        backup.extract_snapshot(archive, {"home"})
                self.assertEqual(existing.read_text(encoding="utf-8"), "unchanged")
                self.assertFalse((home / "data.bin").exists())
            finally:
                backup.HOME, backup.PREFIX = old_home, old_prefix



class AndroidDevelopmentBackupTests(unittest.TestCase):
    def test_doctor_repair_flag_repairs_native_tools_before_verification(self):
        with patch.object(backup, "require_tools") as required:
            with patch.object(backup, "ensure_termux_native_build_tools") as ensure_tools:
                with patch.object(backup, "repair_sdk_native_tools", return_value=[]) as repair_tools:
                    with patch.object(backup, "doctor_toolchain", return_value=0) as doctor:
                        status = backup.main(["doctor", "--toolchain", "--repair-native-tools"])
        self.assertEqual(status, 0)
        required.assert_called_once_with("python")
        ensure_tools.assert_called_once_with()
        repair_tools.assert_called_once_with()
        doctor.assert_called_once_with(None, False)

    def make_sdk(self, root: Path) -> Path:
        sdk = root / "opt" / "android-sdk"
        platform_dir = sdk / "platforms" / "android-36"
        build_dir = sdk / "build-tools" / "36.0.0"
        command_tools = sdk / "cmdline-tools" / "latest" / "bin"
        native_tools = sdk / "native-tools"
        for directory in (platform_dir, build_dir, command_tools, native_tools, sdk / "licenses"):
            directory.mkdir(parents=True, exist_ok=True)
        (platform_dir / "android.jar").write_bytes(b"android-platform-36")
        (platform_dir / "source.properties").write_text(
            "Pkg.Desc=Android SDK Platform 36\nPkg.Revision=2\nPkg.Path=platforms;android-36\n",
            encoding="utf-8",
        )
        (build_dir / "source.properties").write_text(
            "Pkg.Desc=Android SDK Build-Tools 36\nPkg.Revision=36.0.0\nPkg.Path=build-tools;36.0.0\n",
            encoding="utf-8",
        )
        for name, data in (
            ("aapt", b"#!/bin/sh\nexit 0\n"),
            ("aapt2", b"#!/bin/sh\nexit 0\n"),
            ("zipalign", b"#!/bin/sh\nexit 0\n"),
            ("apksigner", b"#!/bin/sh\nexit 0\n"),
            ("d8", b"#!/bin/sh\nexit 0\n"),
            ("aidl", b"#!/bin/sh\nexit 0\n"),
            ("aapt.google-x86_64", b"original-google-aapt"),
            ("aapt2.google-x86_64", b"original-google-aapt2"),
            ("zipalign.google-x86_64", b"original-google-zipalign"),
        ):
            target = build_dir / name
            target.write_bytes(data)
            if name in {"aapt", "aapt2", "zipalign", "apksigner", "d8", "aidl"}:
                target.chmod(0o755)
        for tool in ("aapt", "aapt2"):
            native = native_tools / tool
            native.write_bytes(b"#!/bin/sh\nexit 0\n")
            native.chmod(0o755)
        sdkmanager = command_tools / "sdkmanager"
        sdkmanager.write_bytes(b"#!/bin/sh\necho 1.0\n")
        sdkmanager.chmod(0o755)
        (sdk / "licenses" / "android-sdk-license").write_text("accepted\n", encoding="utf-8")
        (sdk / "packages.xml").write_text("<packages />\n", encoding="utf-8")
        return sdk

    def test_doctor_resolves_missing_android_sdk_environment_from_prefix(self):
        with tempfile.TemporaryDirectory() as temp:
            sdk = Path(temp) / "prefix" / "opt" / "android-sdk"
            sdk.mkdir(parents=True)
            with patch.dict(backup.os.environ, {"ANDROID_HOME": "", "ANDROID_SDK_ROOT": ""}, clear=False):
                backup.os.environ.pop("ANDROID_HOME", None)
                backup.os.environ.pop("ANDROID_SDK_ROOT", None)
                ok, detail = backup.ensure_android_sdk_environment(sdk)
                self.assertTrue(ok)
                self.assertEqual(detail, str(sdk.resolve()))
                self.assertEqual(backup.os.environ["ANDROID_HOME"], str(sdk.resolve()))
                self.assertEqual(backup.os.environ["ANDROID_SDK_ROOT"], str(sdk.resolve()))

    def test_doctor_rejects_explicit_wrong_android_sdk_environment(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            sdk = root / "prefix" / "opt" / "android-sdk"
            sdk.mkdir(parents=True)
            wrong = root / "other-sdk"
            wrong.mkdir()
            with patch.dict(backup.os.environ, {"ANDROID_HOME": str(wrong), "ANDROID_SDK_ROOT": str(sdk)}):
                ok, detail = backup.ensure_android_sdk_environment(sdk)
            self.assertFalse(ok)
            self.assertIn("ANDROID_HOME", detail)

    def test_sdkmanager_java_environment_derives_valid_home_from_java_executable(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            java_home = root / "lib" / "jvm" / "java-21-openjdk"
            java_bin = java_home / "bin" / "java"
            java_bin.parent.mkdir(parents=True)
            java_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            java_bin.chmod(0o755)
            termux_bin = root / "bin"
            termux_bin.mkdir()
            java_link = termux_bin / "java"
            java_link.symlink_to(java_bin)

            with patch.dict(backup.os.environ, {"JAVA_HOME": "/old/invalid/jdk", "PATH": str(termux_bin)}):
                environment = backup.sdkmanager_java_environment(str(java_link))

            self.assertEqual(environment["JAVA_HOME"], str(java_home))
            self.assertTrue(environment["PATH"].startswith(str(java_home / "bin") + os.pathsep))

    def test_sdkmanager_java_environment_leaves_unknown_java_layout_unchanged(self):
        with tempfile.TemporaryDirectory() as temp:
            java = Path(temp) / "custom-java"
            java.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            java.chmod(0o755)
            with patch.dict(backup.os.environ, {"JAVA_HOME": "", "PATH": "/usr/bin"}):
                environment = backup.sdkmanager_java_environment(str(java))
            self.assertEqual(environment.get("JAVA_HOME", ""), "")

    def test_full_archive_includes_sdk_native_tools_and_gradle_distributions(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            home = root / "home"
            prefix = root / "prefix"
            home.mkdir()
            prefix.mkdir()
            self.make_sdk(prefix)
            wrapper_zip = home / ".gradle" / "wrapper" / "dists" / "gradle-9.3.1-bin" / "abc" / "gradle-9.3.1-bin.zip"
            wrapper_zip.parent.mkdir(parents=True)
            with zipfile.ZipFile(wrapper_zip, "w") as archive:
                archive.writestr("gradle-9.3.1/bin/gradle", "#!/bin/sh\nexit 0\n")
            devconsole_zip = home / ".local" / "state" / "android-devconsole" / "gradle-distributions" / "gradle-9.3.1-bin.zip"
            devconsole_zip.parent.mkdir(parents=True)
            with zipfile.ZipFile(devconsole_zip, "w") as archive:
                archive.writestr("gradle-9.3.1/bin/gradle", "#!/bin/sh\nexit 0\n")
            disposable = home / ".gradle" / "caches" / "modules-2" / "cache.bin"
            disposable.parent.mkdir(parents=True)
            disposable.write_bytes(b"disposable")
            plain = root / "snapshot.tar.gz"
            with patch.object(backup, "HOME", home), patch.object(backup, "PREFIX", prefix), \
                 patch.object(backup, "read_manual_packages", return_value=[]), \
                 patch.object(backup.shutil, "which", return_value=None):
                manifest = backup.create_plain_archive(plain)
                with tarfile.open(plain, "r:gz") as archive:
                    names = set(archive.getnames())
            self.assertIn("prefix-opt/android-sdk/platforms/android-36/android.jar", names)
            self.assertIn("prefix-opt/android-sdk/native-tools/aapt", names)
            self.assertIn("prefix-opt/android-sdk/native-tools/aapt2", names)
            self.assertIn("prefix-opt/android-sdk/build-tools/36.0.0/aapt.google-x86_64", names)
            self.assertIn("prefix-opt/android-sdk/build-tools/36.0.0/aapt2.google-x86_64", names)
            self.assertIn("home/.gradle/wrapper/dists/gradle-9.3.1-bin/abc/gradle-9.3.1-bin.zip", names)
            self.assertIn("home/.local/state/android-devconsole/gradle-distributions/gradle-9.3.1-bin.zip", names)
            self.assertNotIn("home/.gradle/caches/modules-2/cache.bin", names)
            self.assertTrue(manifest["android_development"]["sdk"]["present"])
            self.assertEqual(manifest["android_development"]["sdk"]["components"][0]["revision"], "2")
            records = manifest["android_development"]["gradle"]["distribution_archives"]
            self.assertEqual(len(records), 2)
            self.assertTrue(all(record["verified_zip"] for record in records))

    def test_sdk_restore_preserves_executable_bits_and_original_binaries(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            prefix = root / "new-prefix"
            prefix.mkdir()
            source_prefix = root / "source-prefix"
            source_prefix.mkdir()
            sdk = self.make_sdk(source_prefix)
            archive = root / "snapshot.tar.gz"
            with tarfile.open(archive, "w:gz") as tar:
                tar.add(sdk, arcname="prefix-opt/android-sdk")
                add_required_snapshot_metadata(tar)
            old_prefix = backup.PREFIX
            try:
                backup.PREFIX = source_prefix
                inventory = backup._sdk_inventory()
                backup.PREFIX = prefix
                restored = backup.restore_android_sdk(archive, {"android_development": {"sdk": inventory}})
                self.assertTrue(restored)
                target = prefix / "opt" / "android-sdk"
                self.assertTrue(os.access(target / "build-tools/36.0.0/aapt", os.X_OK))
                self.assertEqual((target / "build-tools/36.0.0/aapt.google-x86_64").read_bytes(), b"original-google-aapt")
                self.assertTrue(os.access(target / "build-tools/36.0.0/aapt2", os.X_OK))
                self.assertEqual((target / "build-tools/36.0.0/aapt2.google-x86_64").read_bytes(), b"original-google-aapt2")
                self.assertEqual((target / "build-tools/36.0.0/zipalign.google-x86_64").read_bytes(), b"original-google-zipalign")
                self.assertTrue(os.access(target / "native-tools/aapt", os.X_OK))
                self.assertTrue(os.access(target / "native-tools/aapt2", os.X_OK))
                self.assertTrue((target / "packages.xml").is_file())
            finally:
                backup.PREFIX = old_prefix

    def test_repair_sdk_native_tools_recreates_missing_build_tools_links(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            prefix = root / "prefix"
            sdk = prefix / "opt" / "android-sdk"
            build = sdk / "build-tools" / "36.0.0"
            native_bin = prefix / "bin"
            build.mkdir(parents=True)
            native_bin.mkdir(parents=True)
            tool_names = ("aapt", "aapt2", "aidl", "zipalign")
            native_sources = {}
            for tool in tool_names:
                source = native_bin / tool
                source.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
                source.chmod(0o755)
                native_sources[tool] = source.resolve()

            # AAPT still has an incompatible binary. The other three tools
            # only have their preserved Google originals because absolute
            # Termux links are not portable archive entries.
            (build / "aapt").write_bytes(b"original-google-aapt")
            preserved = {
                "aapt2": b"original-google-aapt2",
                "aidl": b"original-google-aidl",
                "zipalign": b"original-google-zipalign",
            }
            for tool, data in preserved.items():
                (build / (tool + ".google-x86_64")).write_bytes(data)

            def fake_elf_machine(path):
                try:
                    resolved = path.resolve(strict=True)
                except OSError:
                    return None
                if resolved in set(native_sources.values()):
                    return 183  # EM_AARCH64
                if path.parent == build and path.name in tool_names:
                    return 62  # EM_X86_64
                return None

            with patch.object(backup, "PREFIX", prefix):
                with patch.object(backup.platform, "machine", return_value="aarch64"):
                    with patch.object(backup, "_elf_machine", side_effect=fake_elf_machine):
                        problems = backup.repair_sdk_native_tools()

            self.assertEqual(problems, [])
            for tool in tool_names:
                sdk_tool = build / tool
                native_tool = sdk / "native-tools" / tool
                self.assertTrue(sdk_tool.is_symlink(), tool)
                self.assertTrue(sdk_tool.is_file(), tool)
                self.assertEqual(sdk_tool.resolve(), native_sources[tool], tool)
                self.assertTrue(os.access(sdk_tool, os.X_OK), tool)
                self.assertTrue(native_tool.is_symlink(), tool)
                self.assertEqual(native_tool.resolve(), native_sources[tool], tool)

            self.assertEqual((build / "aapt.google-x86_64").read_bytes(), b"original-google-aapt")
            for tool, data in preserved.items():
                self.assertEqual((build / (tool + ".google-x86_64")).read_bytes(), data)

    def test_invalid_partial_sdk_does_not_replace_working_sdk(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            prefix = root / "prefix"
            target = prefix / "opt" / "android-sdk"
            target.mkdir(parents=True)
            original = target / "working.txt"
            original.write_text("keep", encoding="utf-8")
            archive = root / "partial.tar.gz"
            with tarfile.open(archive, "w:gz") as tar:
                data = b"partial"
                info = tarfile.TarInfo("prefix-opt/android-sdk/platforms/android-36/android.jar")
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
                add_required_snapshot_metadata(tar)
            old_prefix = backup.PREFIX
            backup.PREFIX = prefix
            try:
                manifest = {"android_development": {"sdk": {
                    "present": True, "components": [{"type": "platform"}],
                    "required_paths": ["platforms/android-36/android.jar"],
                    "checksums": [{"path": "platforms/android-36/android.jar", "sha256": "0" * 64}],
                }}}
                with self.assertRaisesRegex(backup.BackupError, "validation failed"):
                    backup.restore_android_sdk(archive, manifest)
                self.assertEqual(original.read_text(encoding="utf-8"), "keep")
            finally:
                backup.PREFIX = old_prefix

    def test_snapshot_without_sdk_leaves_existing_sdk_untouched(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            prefix = root / "prefix"
            sdk = prefix / "opt" / "android-sdk"
            sdk.mkdir(parents=True)
            marker = sdk / "keep.txt"
            marker.write_text("working sdk", encoding="utf-8")
            old_prefix = backup.PREFIX
            backup.PREFIX = prefix
            try:
                self.assertFalse(backup.restore_android_sdk(root / "empty.tar.gz", {
                    "android_development": {"sdk": {"present": False, "components": []}}
                }))
                self.assertEqual(marker.read_text(encoding="utf-8"), "working sdk")
            finally:
                backup.PREFIX = old_prefix

    def test_portable_prefix_path_is_rebased_on_restore(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            old_prefix = backup.PREFIX
            try:
                backup.PREFIX = root / "old-prefix"
                source = backup.PREFIX / "lib" / "jvm" / "openjdk-26"
                source.mkdir(parents=True)
                encoded = backup.portable_path(source)
                self.assertEqual(encoded, "prefix/lib/jvm/openjdk-26")
                backup.PREFIX = root / "new-prefix"
                self.assertEqual(backup.resolve_portable_path(encoded), backup.PREFIX / "lib/jvm/openjdk-26")
                self.assertIsNone(backup.resolve_portable_path(str(root / "untrusted" / "absolute-path")))
            finally:
                backup.PREFIX = old_prefix

    def test_saved_jdk_requires_working_java_and_javac_before_selection(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            prefix = root / "prefix"
            jdk = prefix / "lib" / "jvm" / "openjdk-26"
            binaries = jdk / "bin"
            binaries.mkdir(parents=True)
            java = binaries / "java"
            javac = binaries / "javac"
            java.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            javac.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            java.chmod(0o755)
            javac.chmod(0o755)
            old_path = os.environ.get("PATH", "")
            old_java_home = os.environ.get("JAVA_HOME")
            old_prefix = backup.PREFIX
            try:
                backup.PREFIX = prefix
                manifest = {"android_development": {"java": {
                    "java_path": backup.portable_path(java),
                    "javac_path": backup.portable_path(javac),
                    "java_home": backup.portable_path(jdk),
                }}}
                with patch.object(backup.shutil, "which", return_value=None):
                    self.assertTrue(backup.restore_java_selection(manifest))
                self.assertEqual(os.environ.get("JAVA_HOME"), str(jdk))
                bad = {"android_development": {"java": {
                    "java_path": backup.portable_path(java),
                    "javac_path": "prefix/lib/jvm/missing/bin/javac",
                    "java_home": backup.portable_path(jdk),
                }}}
                with patch.object(backup.shutil, "which", return_value=None):
                    self.assertFalse(backup.restore_java_selection(bad))
            finally:
                backup.PREFIX = old_prefix
                os.environ["PATH"] = old_path
                if old_java_home is None:
                    os.environ.pop("JAVA_HOME", None)
                else:
                    os.environ["JAVA_HOME"] = old_java_home

    def test_gradle_distribution_checksums_and_crc_are_verified(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            home = root / "home"
            dist = home / ".local" / "state" / "android-devconsole" / "gradle-distributions" / "gradle-9.3.1-bin.zip"
            dist.parent.mkdir(parents=True)
            with zipfile.ZipFile(dist, "w") as archive:
                archive.writestr("gradle-9.3.1/bin/gradle", b"gradle")
            old_home = backup.HOME
            backup.HOME = home
            try:
                record = {"path": "home/" + dist.relative_to(home).as_posix(), "size": dist.stat().st_size,
                          "sha256": backup.sha256_file(dist), "verified_zip": True}
                manifest = {"gradle": {"distribution_archives": [record], "extracted_installations": []}}
                self.assertEqual(backup.verify_gradle_distributions(manifest), [])
                dist.write_bytes(b"tampered")
                self.assertTrue(any("checksum mismatch" in item for item in backup.verify_gradle_distributions(manifest)))
            finally:
                backup.HOME = old_home

    def test_extracted_gradle_launcher_checksum_is_verified(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            home = root / "home"
            launcher = home / ".local" / "state" / "android-devconsole" / "gradle-distributions" / "gradle-9.3.1" / "bin" / "gradle"
            launcher.parent.mkdir(parents=True)
            launcher.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            launcher.chmod(0o755)
            old_home = backup.HOME
            backup.HOME = home
            try:
                record = {"path": "home/" + launcher.relative_to(home).as_posix(),
                          "size": launcher.stat().st_size, "sha256": backup.sha256_file(launcher)}
                self.assertEqual(backup.verify_gradle_distributions({"gradle": {"extracted_installations": [record]}}), [])
            finally:
                backup.HOME = old_home

    def test_openjdk_pinned_version_is_attempted_then_falls_back(self):
        from unittest.mock import patch
        calls = []
        def fake_run(command, timeout=0):
            calls.append(command)
            if command[:3] == ["pkg", "install", "-y"] and "=" in command[-1]:
                return 1
            return 0
        with patch.object(backup.shutil, "which", return_value="/usr/bin/pkg"), \
             patch.object(backup, "run_live", side_effect=fake_run):
            skipped = backup.install_saved_packages(
                ["openjdk-26", "git"],
                [{"name": "openjdk-26", "version": "26.0.2-1"}],
            )
        self.assertEqual(skipped, [])
        self.assertIn(["pkg", "install", "-y", "openjdk-26=26.0.2-1"], calls)
        self.assertIn(["pkg", "install", "-y", "openjdk-26"], calls)
        self.assertTrue(any(call[:4] == ["pkg", "install", "-y", "git"] for call in calls))


    def test_unavailable_saved_packages_are_reported_without_pkg(self):
        from unittest.mock import patch
        with patch.object(backup.shutil, "which", return_value=None):
            self.assertEqual(backup.install_saved_packages(["openjdk-26", "aapt", "termux-tools"]),
                             ["openjdk-26", "aapt", "termux-tools"])

    def test_manifest_version_one_remains_readable(self):
        with tempfile.TemporaryDirectory() as temp:
            archive = Path(temp) / "old-snapshot.tar.gz"
            with tarfile.open(archive, "w:gz") as tar:
                for name, data in (
                    ("metadata/manifest.json", b'{"format":"android-termux-devconsole-backup","format_version":1,"java_path":"/data/data/com.termux/files/usr/bin/java"}'),
                    ("metadata/packages-manual.txt", b"git\n"),
                ):
                    info = tarfile.TarInfo(name)
                    info.size = len(data)
                    tar.addfile(info, io.BytesIO(data))
            manifest, packages = backup.read_archive_metadata(archive)
            self.assertEqual(manifest["format_version"], 1)
            self.assertEqual(packages, ["git"])

    def test_local_and_github_restore_routes_share_authenticated_restore(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive = root / "snapshot.tar.gz.gpg"
            checksum = root / "snapshot.tar.gz.gpg.sha256"
            with patch.object(backup, "allowed_local_snapshot", return_value=archive), \
                 patch.object(backup, "restore_decrypted_archive") as restore:
                backup.restore_local_command(None, "a-long-test-passphrase")
                restore.assert_called_once_with(archive, archive.with_name(archive.name + ".sha256"), "a-long-test-passphrase")
            with patch.object(backup, "require_tools"), \
                 patch.object(backup, "download_github_snapshot", return_value=(archive, checksum, "owner/private-backups")), \
                 patch.object(backup, "restore_decrypted_archive") as restore:
                backup.restore_github_command("owner/private-backups", "snapshot-tag", "a-long-test-passphrase")
                restore.assert_called_once_with(archive, checksum, "a-long-test-passphrase")

    def test_backup_parser_accepts_custom_destination_path(self):
        args = backup.build_parser().parse_args([
            "backup", "local", "--path", "Documents/DevConsole", "--passphrase-stdin",
        ])
        self.assertEqual(args.path, "Documents/DevConsole")

    def test_full_backup_is_default_and_lightweight_is_explicit(self):
        args = backup.build_parser().parse_args(["backup", "local", "--passphrase-stdin"])
        self.assertFalse(args.lightweight)
        smaller = backup.build_parser().parse_args(["backup", "local", "--lightweight", "--passphrase-stdin"])
        self.assertTrue(smaller.lightweight)


    def test_interrupted_sdk_swap_recovers_previous_sdk_on_retry(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            prefix = root / "prefix"
            opt = prefix / "opt"
            rollback = opt / ".android-sdk.rollback-interrupted"
            rollback.mkdir(parents=True)
            marker = rollback / "previous-sdk.txt"
            marker.write_text("previous working SDK", encoding="utf-8")
            archive = root / "partial.tar.gz"
            with tarfile.open(archive, "w:gz") as tar:
                data = b"partial"
                info = tarfile.TarInfo("prefix-opt/android-sdk/platforms/android-36/android.jar")
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
                add_required_snapshot_metadata(tar)
            old_prefix = backup.PREFIX
            backup.PREFIX = prefix
            try:
                manifest = {"android_development": {"sdk": {
                    "present": True, "components": [{"type": "platform"}],
                    "required_paths": ["platforms/android-36/android.jar"],
                    "checksums": [{"path": "platforms/android-36/android.jar", "sha256": "0" * 64}],
                }}}
                with self.assertRaisesRegex(backup.BackupError, "validation failed"):
                    backup.restore_android_sdk(archive, manifest)
                recovered = opt / "android-sdk" / "previous-sdk.txt"
                self.assertEqual(recovered.read_text(encoding="utf-8"), "previous working SDK")
                self.assertFalse(rollback.exists())
            finally:
                backup.PREFIX = old_prefix

    @unittest.skipUnless(backup.shutil.which("gpg"), "GPG is not installed in this test environment")
    def test_local_and_github_encrypted_restore_use_gpg_verification(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            home = root / "home"
            prefix = root / "prefix"
            home.mkdir()
            prefix.mkdir()
            plain = root / "plain.tar.gz"
            manifest = {
                "format": "android-termux-devconsole-backup",
                "format_version": backup.FORMAT_VERSION,
                "created_at": "2026-01-01T00:00:00+00:00",
                "manual_packages": [],
                "android_development": {"included": False},
            }
            with tarfile.open(plain, "w:gz") as tar:
                for name, data in (
                    ("metadata/manifest.json", __import__("json").dumps(manifest).encode("utf-8")),
                    ("metadata/packages-manual.txt", b""),
                    ("home/restored-toolchain-state.txt", b"restored"),
                ):
                    info = tarfile.TarInfo(name)
                    info.size = len(data)
                    info.mode = 0o600
                    tar.addfile(info, io.BytesIO(data))
            encrypted = root / "snapshot.tar.gz.gpg"
            password = "local-github-test-passphrase"
            backup.encrypt_archive(plain, encrypted, password)
            checksum_path = backup.write_checksum(encrypted)

            with patch.object(backup, "HOME", home), patch.object(backup, "PREFIX", prefix), \
                 patch.object(backup, "install_saved_packages", return_value=[]), \
                 patch.object(backup, "restore_android_sdk", return_value=False), \
                 patch.object(backup, "restore_java_selection", return_value=False), \
                 patch.object(backup, "restore_environment_configuration"), \
                 patch.object(backup, "rerun_devconsole_installer"), \
                 patch.object(backup, "doctor_toolchain", return_value=1):
                with patch.object(backup, "allowed_local_snapshot", return_value=encrypted):
                    backup.restore_local_command(None, password)
                self.assertEqual((home / "restored-toolchain-state.txt").read_bytes(), b"restored")
                with patch.object(backup, "require_tools"), \
                     patch.object(backup, "download_github_snapshot", return_value=(encrypted, checksum_path, "owner/private-backups")):
                    backup.restore_github_command("owner/private-backups", "backup-2026", password)
                self.assertEqual((home / "restored-toolchain-state.txt").read_bytes(), b"restored")


class DevConsoleRecoveryTests(unittest.TestCase):
    @staticmethod
    def _write_elf(path: Path, machine: int) -> bytes:
        header = bytearray(20)
        header[:4] = b"\x7fELF"
        header[5] = 1
        header[18:20] = machine.to_bytes(2, "little")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(header)
        path.chmod(0o755)
        return bytes(header)

    def test_elf_machine_detects_aarch64_and_x86_64(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            arm64 = root / "arm64-tool"
            x86_64 = root / "x86-tool"
            self._write_elf(arm64, 183)
            self._write_elf(x86_64, 62)
            self.assertEqual(backup._elf_machine(arm64), 183)
            self.assertEqual(backup._elf_machine(x86_64), 62)
            self.assertIsNone(backup._elf_machine(root / "missing"))

    def test_sdk_native_tool_repair_preserves_google_binaries_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            prefix = root / "prefix"
            sdk = prefix / "opt" / "android-sdk"
            build = sdk / "build-tools" / "36.0.0"
            originals = {}
            native_sources = {}
            for tool in ("aapt", "aapt2", "aidl", "zipalign"):
                originals[tool] = self._write_elf(build / tool, 62)
                native_sources[tool] = self._write_elf(prefix / "bin" / tool, 183)

            with patch.object(backup, "PREFIX", prefix), \
                 patch.object(backup.platform, "machine", return_value="aarch64"):
                self.assertEqual(backup.repair_sdk_native_tools(), [])
                for tool in ("aapt", "aapt2", "aidl", "zipalign"):
                    sdk_tool = build / tool
                    saved_original = build / (tool + ".google-x86_64")
                    self.assertTrue(sdk_tool.is_symlink())
                    self.assertEqual(sdk_tool.resolve(), (prefix / "bin" / tool).resolve())
                    self.assertEqual(saved_original.read_bytes(), originals[tool])
                    self.assertEqual(backup._elf_machine(sdk_tool), 183)
                    self.assertTrue((sdk / "native-tools" / tool).is_symlink())
                    self.assertEqual(
                        (sdk / "native-tools" / tool).resolve(),
                        (prefix / "bin" / tool).resolve(),
                    )

                # Re-running after an interrupted/partial setup is safe and keeps originals.
                self.assertEqual(backup.repair_sdk_native_tools(), [])
                for tool in ("aapt", "aapt2", "aidl", "zipalign"):
                    self.assertEqual(
                        (build / (tool + ".google-x86_64")).read_bytes(),
                        originals[tool],
                    )

    def test_aidl_doctor_probe_compiles_interface_and_checks_generated_java(self):
        with tempfile.TemporaryDirectory() as temp:
            compiler = Path(temp) / "fake-aidl"
            compiler.write_text(
                "#!" + sys.executable + "\n"
                "from pathlib import Path\n"
                "import sys\n"
                "output = next(arg.split('=', 1)[1] for arg in sys.argv if arg.startswith('--out='))\n"
                "include = next(arg.split('=', 1)[1] for arg in sys.argv if arg.startswith('--include='))\n"
                "assert (Path(include) / 'com' / 'example' / 'IDevConsoleProbe.aidl').is_file()\n"
                "target = Path(output) / 'com' / 'example' / 'IDevConsoleProbe.java'\n"
                "target.parent.mkdir(parents=True, exist_ok=True)\n"
                "target.write_text('class IDevConsoleProbe {}', encoding='utf-8')\n",
                encoding="utf-8",
            )
            compiler.chmod(0o755)
            with patch.object(backup, "say") as say:
                self.assertTrue(backup._aidl_compile_probe(compiler, "AIDL compilation probe"))
            self.assertIn("PASS", say.call_args.args[0])

    def test_saved_devconsole_branch_and_source_root_are_read_without_shell_evaluation(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp) / "home"
            config = home / ".config"
            source = home / "Android-Termux-DevConsole"
            source.mkdir(parents=True)
            state = config / "android-devconsole" / "install-state"
            state.parent.mkdir(parents=True)
            marker = home / "should-not-run"
            state.write_text(
                "UPDATE_BRANCH=security-hardening/phase-1-to-6\n"
                "SOURCE_ROOT=" + str(source) + "\n"
                "IGNORED=$(touch " + str(marker) + ")\n",
                encoding="utf-8",
            )
            with patch.object(backup, "HOME", home), \
                 patch.dict(backup.os.environ, {"XDG_CONFIG_HOME": str(config)}):
                branch, saved_root = backup._read_saved_devconsole_install_state()
            self.assertEqual(branch, "security-hardening/phase-1-to-6")
            self.assertEqual(saved_root, source.resolve())
            self.assertFalse(marker.exists())

    def test_invalid_saved_branch_and_source_outside_home_are_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            home = root / "home"
            home.mkdir()
            state = home / ".config" / "android-devconsole" / "install-state"
            state.parent.mkdir(parents=True)
            state.write_text(
                "UPDATE_BRANCH=../../main\n"
                "SOURCE_ROOT=" + str(root / "outside-checkout") + "\n",
                encoding="utf-8",
            )
            with patch.object(backup, "HOME", home), \
                 patch.dict(backup.os.environ, {"XDG_CONFIG_HOME": str(home / ".config")}):
                branch, saved_root = backup._read_saved_devconsole_install_state()
            self.assertEqual(branch, "main")
            self.assertIsNone(saved_root)

    def test_generated_portable_restore_note_contains_automatic_recovery_steps(self):
        with tempfile.TemporaryDirectory() as temp:
            script, note = backup.write_portable_restore_helper(Path(temp))
            content = note.read_text(encoding="utf-8")
            self.assertTrue(script.is_file())
            self.assertIn("numbered list", content)
            self.assertIn("restore.sh", content)
            restore_shell = (Path(temp) / "restore.sh").read_text(encoding="utf-8")
            self.assertIn("pkg install -y python gnupg", restore_shell)
            self.assertIn('elif ! gpg --version >/dev/null 2>&1; then', restore_shell)
            self.assertIn("pkg upgrade -y", restore_shell)
            self.assertIn("libgcrypt", restore_shell)
            self.assertIn("Termux-native AAPT, AAPT2, AIDL and zipalign", content)
            self.assertIn("recorded UPDATE_BRANCH", content)
            self.assertIn("android-devconsole --web", content)

    def test_missing_checkout_clones_saved_private_branch_and_runs_installer(self):
        import subprocess
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            home = root / "home"
            prefix = root / "prefix"
            home.mkdir()
            config = home / ".config"
            state = config / "android-devconsole" / "install-state"
            state.parent.mkdir(parents=True)
            source = home / "Android-Termux-DevConsole"
            branch = "security-hardening/phase-1-to-6"
            state.write_text(
                "UPDATE_BRANCH=" + branch + "\n"
                "SOURCE_ROOT=" + str(source) + "\n",
                encoding="utf-8",
            )
            captured = []
            launched = []
            installed_packages = set()

            def fake_which(name):
                package_for_command = {
                    "dirname": "coreutils",
                    "find": "findutils",
                    "python3": "python",
                }
                if name in {"pkg", "bash"} or name in installed_packages or package_for_command.get(name) in installed_packages:
                    return "/usr/bin/" + name
                return None

            def fake_run_live(command, timeout=3600):
                captured.append(command)
                if command[:3] == ["pkg", "install", "-y"]:
                    installed_packages.update(command[3:])
                elif command[:2] == ["git", "clone"]:
                    destination = Path(command[-1])
                    destination.mkdir(parents=True)
                    (destination / "install.sh").write_text("#!/bin/sh\n", encoding="utf-8")
                elif command[0] == "bash":
                    launcher = prefix / "bin" / "android-devconsole"
                    launcher.parent.mkdir(parents=True, exist_ok=True)
                    launcher.write_text("#!/bin/sh\n", encoding="utf-8")
                    launcher.chmod(0o755)
                    launched.append(command[1])
                return 0

            with patch.object(backup, "HOME", home), \
                 patch.object(backup, "PREFIX", prefix), \
                 patch.dict(backup.os.environ, {"XDG_CONFIG_HOME": str(config)}), \
                 patch.object(backup.shutil, "which", side_effect=fake_which), \
                 patch.object(backup, "capture", return_value=subprocess.CompletedProcess([], 0, "", "")), \
                 patch.object(backup, "run_live", side_effect=fake_run_live), \
                 patch.object(backup, "_is_devconsole_repository", side_effect=[False, False, True]), \
                 patch.object(backup, "say"):
                self.assertTrue(backup.rerun_devconsole_installer())

            package_setups = [command for command in captured if command[:2] == ["pkg", "install"]]
            self.assertEqual(
                package_setups,
                [
                    ["pkg", "install", "-y", "git", "coreutils", "findutils", "python"],
                    ["pkg", "install", "-y", "gh"],
                ],
            )
            clone = next(command for command in captured if command[:2] == ["git", "clone"])
            self.assertEqual(clone[3], branch)
            self.assertEqual(launched, [str(source / "install.sh")])
            self.assertTrue((prefix / "bin" / "android-devconsole").is_file())

    @unittest.skipUnless(backup.shutil.which("git"), "Git is not installed in this test environment")
    def test_devconsole_checkout_requires_canonical_origin(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "checkout"
            root.mkdir()
            (root / "install.sh").write_text("#!/bin/sh\n", encoding="utf-8")
            subprocess = __import__("subprocess")
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            subprocess.run([
                "git", "-C", str(root), "remote", "add", "origin",
                "https://github.com/kullurumanoj/Android-Termux-DevConsole.git",
            ], check=True)
            self.assertFalse(backup._is_devconsole_repository(root), "an incomplete checkout must not be reused")
            for relative in backup.DEVCONSOLE_INSTALL_REQUIRED_FILES:
                candidate = root / relative
                candidate.parent.mkdir(parents=True, exist_ok=True)
                candidate.write_text("# test fixture\n", encoding="utf-8")
            self.assertTrue(backup._is_devconsole_repository(root))
            subprocess.run([
                "git", "-C", str(root), "remote", "set-url", "origin",
                "https://github.com/another-user/not-devconsole.git",
            ], check=True)
            self.assertFalse(backup._is_devconsole_repository(root))




if __name__ == "__main__":
    unittest.main(verbosity=2)
