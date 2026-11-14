#!/usr/bin/env python3
"""Offline project execution trust regression tests."""
from __future__ import annotations

import importlib.util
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
