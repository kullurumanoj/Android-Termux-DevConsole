#!/usr/bin/env python3
"""Offline project execution trust regression tests."""
from __future__ import annotations

import importlib.util
import os
import subprocess
import tempfile
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("project_security", ROOT / "web" / "project_security.py")
security = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(security)


class ProjectTrustTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.project = self.root / "project"
        self.project.mkdir()
        def git(*args):
            return subprocess.run(["git", "-C", str(self.project), *args], check=True,
                                  capture_output=True, text=True)
        git("init", "-q")
        git("config", "user.email", "tests@example.invalid")
        git("config", "user.name", "DevConsole tests")
        (self.project / "settings.gradle").write_text("rootProject.name = 'fixture'\n")
        git("add", "settings.gradle")
        git("commit", "-qm", "initial")
        self.commit = git("rev-parse", "HEAD").stdout.strip()
        self.config = self.root / "config"

    def status(self, branch="main"):
        return security.project_trust_status(
            self.config, "fixture", "owner/repo", branch, self.commit, self.project
        )

    def accept(self, identity):
        return security.accept_project_trust(
            self.config, "fixture", "owner/repo", "main", self.commit,
            self.project, identity,
        )

    def test_android_root_permission_denied_uses_accessible_ancestor(self):
        real_open = security.os.open

        def deny_filesystem_root(path, flags, *args, **kwargs):
            if kwargs.get("dir_fd") is None and os.fspath(path) == os.sep:
                raise PermissionError(13, "Permission denied", os.sep)
            return real_open(path, flags, *args, **kwargs)

        supported_openers = set(security.os.supports_dir_fd)
        supported_openers.add(deny_filesystem_root)
        with mock.patch.object(security.os, "supports_dir_fd", supported_openers):
            with mock.patch.object(security.os, "open", new=deny_filesystem_root):
                state = self.status()

        self.assertTrue(
            state["identity"],
            "project trust must fingerprint an app-owned project even when / cannot be opened",
        )
        self.assertFalse(state["trusted"])

    def test_untrusted_by_default_then_accepts_exact_state(self):
        initial = self.status()
        self.assertFalse(initial["trusted"])
        accepted = self.accept(initial["identity"])
        self.assertTrue(accepted["trusted"])
        self.assertEqual((self.config / "trust" / "fixture.json").stat().st_mode & 0o777, 0o600)

    def test_branch_and_worktree_changes_revoke_trust(self):
        initial = self.status()
        self.accept(initial["identity"])
        self.assertFalse(self.status(branch="feature")["trusted"])
        (self.project / "settings.gradle").write_text("rootProject.name = 'changed'\n")
        self.assertFalse(self.status()["trusted"])

    def test_untracked_file_content_changes_revoke_trust(self):
        initial = self.status()
        self.accept(initial["identity"])
        script = self.project / "local-build.gradle"
        script.write_text("tasks.register('safe') {}\\n")
        self.assertFalse(self.status()["trusted"])
        self.accept(self.status()["identity"])
        script.write_text("tasks.register('changed') {}\\n")
        self.assertFalse(self.status()["trusted"])

    def test_ignored_untracked_gradle_script_changes_revoke_trust(self):
        (self.project / ".gitignore").write_text("ignored.gradle\n")
        subprocess.run(["git", "-C", str(self.project), "add", ".gitignore"], check=True)
        subprocess.run(["git", "-C", str(self.project), "commit", "-qm", "add ignore rule"], check=True)
        self.commit = subprocess.run(
            ["git", "-C", str(self.project), "rev-parse", "HEAD"],
            check=True, capture_output=True, text=True,
        ).stdout.strip()

        script = self.project / "ignored.gradle"
        script.write_text("tasks.register('first') {}\n")
        ignored = subprocess.run(
            ["git", "-C", str(self.project), "check-ignore", "-q", str(script)],
            check=False,
        )
        self.assertEqual(ignored.returncode, 0, "fixture must actually be ignored by Git")
        initial = self.status()
        self.assertTrue(initial["identity"])
        self.accept(initial["identity"])
        script.write_text("tasks.register('changed') {}\n")
        self.assertFalse(self.status()["trusted"])


    def test_unignored_generated_build_output_does_not_invalidate_trust(self):
        initial = self.status()
        self.accept(initial["identity"])

        generated = self.project / "app" / "build" / "outputs" / "apk" / "debug" / "app-debug.apk"
        generated.parent.mkdir(parents=True, exist_ok=True)
        generated.write_bytes(b"generated apk output")

        # This fixture intentionally has no .gitignore rule for app/build.
        unignored = subprocess.run(
            ["git", "-C", str(self.project), "check-ignore", "-q", str(generated)],
            check=False,
        )
        self.assertNotEqual(unignored.returncode, 0, "the generated build output must be unignored")

        # The status portion of the trust fingerprint must not re-introduce
        # generated untracked paths after the content scanner has filtered them.
        status = subprocess.run(
            ["git", "-C", str(self.project), "status", "--porcelain=v1", "--untracked-files=no"],
            check=True, capture_output=True, text=True,
        )
        self.assertNotIn("app/build", status.stdout)

        self.assertTrue(
            self.status()["trusted"],
            "unignored Gradle build output must not revoke consent for unchanged project source",
        )

        generated.write_bytes(b"replaced generated apk output")
        extra = self.project / "app" / "build" / "outputs" / "apk" / "debug" / "second.apk"
        extra.write_bytes(b"another generated artifact")
        self.assertTrue(
            self.status()["trusted"],
            "repeated unignored build outputs must not force users to grant trust again",
        )


    def test_ignored_generated_build_and_cache_output_does_not_invalidate_trust(self):
        ignore_file = self.project / ".gitignore"
        ignore_file.write_text(
            ".gradle/\n.kotlin/\n.idea/\n.cache/\nbuild/\nout/\ntarget/\n"
            "node_modules/\ncoverage/\n"
        )
        subprocess.run(["git", "-C", str(self.project), "add", ".gitignore"], check=True)
        subprocess.run(["git", "-C", str(self.project), "commit", "-qm", "ignore generated build output"], check=True)
        self.commit = subprocess.run(
            ["git", "-C", str(self.project), "rev-parse", "HEAD"],
            check=True, capture_output=True, text=True,
        ).stdout.strip()

        initial = self.status()
        self.accept(initial["identity"])

        generated = {
            ".gradle/caches/8.12/execution.bin": "gradle-cache",
            ".kotlin/daemon/session.bin": "kotlin-cache",
            ".cache/devconsole/state.bin": "tool-cache",
            "app/build/intermediates/compile.bin": "build-output",
            "out/generated/index.bin": "out-output",
            "target/generated/index.bin": "target-output",
            "node_modules/example/cache.bin": "node-cache",
            "coverage/tmp/coverage.bin": "coverage-output",
        }
        for relative, content in generated.items():
            path = self.project / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
            ignored = subprocess.run(
                ["git", "-C", str(self.project), "check-ignore", "-q", relative],
                check=False,
            )
            self.assertEqual(ignored.returncode, 0, f"{relative} must be ignored by Git")

        self.assertTrue(
            self.status()["trusted"],
            "normal generated build/cache output must not revoke project trust",
        )

        for relative in generated:
            (self.project / relative).write_text("changed generated output")
        extra = self.project / "app" / "build" / "intermediates" / "second-build.bin"
        extra.write_text("new output from another build")
        self.assertTrue(
            self.status()["trusted"],
            "repeated build output changes must not force users to grant trust again",
        )

    def test_file_modified_during_hash_fails_closed(self):
        script = self.project / "local-build.gradle"
        script.write_text("tasks.register('before') {}\n")
        real_fstat = security.os.fstat
        changed = False

        def mutate_after_open(descriptor):
            nonlocal changed
            result = real_fstat(descriptor)
            if not changed and result.st_ino == script.stat().st_ino:
                script.write_text("tasks.register('changed-during-fingerprint') {}\n")
                changed = True
            return result

        with mock.patch.object(security.os, "fstat", side_effect=mutate_after_open):
            state = self.status()
        self.assertTrue(changed, "the test must mutate the file after it is opened")
        self.assertFalse(state["trusted"])
        self.assertEqual(state["identity"], "")
        self.assertIn("changed while", state["reason"])

    def test_symlinked_parent_swap_during_fingerprint_fails_closed(self):
        parent = self.project / "nested"
        parent.mkdir()
        (parent / "local.gradle").write_text("tasks.register('inside') {}\n")
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "local.gradle").write_text("tasks.register('outside') {}\n")

        real_open = security.os.open
        swapped = False

        def swap_parent_after_open(path, flags, *args, **kwargs):
            nonlocal swapped
            descriptor = real_open(path, flags, *args, **kwargs)
            if (
                not swapped
                and kwargs.get("dir_fd") is not None
                and os.fspath(path) == "nested"
            ):
                parent.rename(self.project / "nested-original")
                parent.symlink_to(outside, target_is_directory=True)
                swapped = True
            return descriptor

        supported_openers = set(security.os.supports_dir_fd)
        supported_openers.add(swap_parent_after_open)
        with mock.patch.object(security.os, "supports_dir_fd", supported_openers):
            with mock.patch.object(security.os, "open", new=swap_parent_after_open):
                state = self.status()
        self.assertTrue(swapped, "the test must replace the parent after its directory fd is opened")
        self.assertFalse(state["trusted"])
        self.assertEqual(state["identity"], "")

    def test_git_inspection_failure_fails_closed(self):
        with mock.patch.object(security.subprocess, "run", side_effect=OSError("git unavailable")):
            state = self.status()
        self.assertFalse(state["trusted"])
        self.assertEqual(state["identity"], "")
        self.assertIn("Could not verify", state["reason"])

    def test_untracked_symlink_outside_project_fails_closed(self):
        outside = self.root / "outside.gradle"
        outside.write_text("tasks.register('external') {}\n")
        link = self.project / "external.gradle"
        link.symlink_to(outside)
        state = self.status()
        self.assertFalse(state["trusted"])
        self.assertEqual(state["identity"], "")
        self.assertIn("outside the project", state["reason"])

    def test_untracked_symlink_target_changes_revoke_trust(self):
        target_a = self.project / "target-a"
        target_b = self.project / "target-b"
        target_a.write_text("one")
        target_b.write_text("two")
        link = self.project / "local-build.gradle"
        link.symlink_to(target_a.name)
        initial = self.status()
        self.accept(initial["identity"])
        link.unlink()
        link.symlink_to(target_b.name)
        self.assertFalse(self.status()["trusted"])

    def test_stale_consent_and_import_reset(self):
        initial = self.status()
        with self.assertRaisesRegex(ValueError, "changed while trust confirmation"):
            self.accept("0" * 64)
        self.accept(initial["identity"])
        security.reset_project_trust(self.config, "fixture")
        self.assertFalse(self.status()["trusted"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
