#!/usr/bin/env python3
"""Regression tests for detached, durable DevConsole command runners."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "tools" / "job_runner.py"


class JobRunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.state_root = self.root / "state"
        self.logs = self.state_root / "logs"
        self.runners = self.state_root / "job-runners"
        self.cwd = self.root / "project"
        self.logs.mkdir(parents=True)
        self.runners.mkdir(parents=True)
        self.cwd.mkdir()
        os.chmod(self.state_root, 0o700)
        os.chmod(self.logs, 0o700)
        os.chmod(self.runners, 0o700)
        self.job_id = str(uuid.uuid4())
        self.log_path = self.logs / ("dashboard-" + self.job_id + ".log")
        self.state_path = self.runners / (self.job_id + ".json")
        self.spec_path = self.runners / ("." + self.job_id + ".launch.json")

    def tearDown(self):
        self.temp.cleanup()

    def write_spec(self, command):
        payload = {
            "job_id": self.job_id,
            "command": command,
            "cwd": str(self.cwd),
            "state_root": str(self.state_root),
            "state_file": str(self.state_path),
            "log_file": str(self.log_path),
        }
        self.spec_path.write_text(json.dumps(payload), encoding="utf-8")
        os.chmod(self.spec_path, 0o600)

    def test_short_output_is_durable_while_command_is_still_running(self):
        self.write_spec([
            sys.executable, "-c",
            "import sys,time; print('first Gradle task', flush=True); time.sleep(1.0); print('BUILD SUCCESSFUL', flush=True)",
        ])
        with self.log_path.open("ab", buffering=0) as runner_output:
            process = subprocess.Popen(
                [sys.executable, str(RUNNER), "--spec", str(self.spec_path)],
                stdin=subprocess.DEVNULL,
                stdout=runner_output,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
            deadline = time.monotonic() + 3
            first_line = False
            while time.monotonic() < deadline:
                if self.log_path.exists() and b"first Gradle task" in self.log_path.read_bytes():
                    first_line = True
                    break
                time.sleep(0.02)
            self.assertTrue(first_line, "short output should be flushed before the command exits")
            self.assertIsNone(process.poll(), "the command should still be running after its first output")

        self.assertEqual(process.wait(timeout=5), 0)
        state = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.assertEqual(state["status"], "completed")
        self.assertEqual(state["exit_code"], 0)
        self.assertGreater(state["child_pid"], 0)
        self.assertEqual(state["process_group_id"], state["runner_pid"])
        self.assertTrue(any(item.get("pid") == state["child_pid"] for item in state["process_tree"]))
        self.assertIsInstance(state.get("gradle_pids"), list)
        self.assertTrue(state.get("last_output_at"))
        saved = self.log_path.read_text(encoding="utf-8")
        self.assertIn("first Gradle task", saved)
        self.assertIn("BUILD SUCCESSFUL", saved)
        self.assertFalse(self.spec_path.exists())
        self.assertEqual(self.state_path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.log_path.stat().st_mode & 0o777, 0o600)

    def test_gradle_jvm_descendant_pid_is_tracked(self):
        self.write_spec([
            sys.executable, "-c",
            "import time; time.sleep(1.5)",
            "org.gradle.launcher.daemon.bootstrap.GradleDaemon",
        ])
        with self.log_path.open("ab", buffering=0) as runner_output:
            process = subprocess.Popen(
                [sys.executable, str(RUNNER), "--spec", str(self.spec_path)],
                stdin=subprocess.DEVNULL,
                stdout=runner_output,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
            deadline = time.monotonic() + 2
            state = {}
            while time.monotonic() < deadline:
                if self.state_path.exists():
                    state = json.loads(self.state_path.read_text(encoding="utf-8"))
                    if state.get("gradle_pids"):
                        break
                time.sleep(0.02)
            self.assertIn(state.get("child_pid"), state.get("gradle_pids", []),
                          "Gradle JVM candidate PID should be captured from process cmdline")
            self.assertEqual(state["process_group_id"], state["runner_pid"])
        self.assertEqual(process.wait(timeout=5), 0)

    def test_nonzero_exit_is_persisted(self):
        self.write_spec([sys.executable, "-c", "print('compile failed', flush=True); raise SystemExit(19)"])
        process = subprocess.Popen(
            [sys.executable, str(RUNNER), "--spec", str(self.spec_path)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        self.assertEqual(process.wait(timeout=5), 19)
        state = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.assertEqual(state["status"], "failed")
        self.assertEqual(state["exit_code"], 19)
        self.assertIn("compile failed", self.log_path.read_text(encoding="utf-8"))

    def test_runner_rejects_a_log_path_outside_private_state_root(self):
        payload = {
            "job_id": self.job_id,
            "command": [sys.executable, "-c", "pass"],
            "cwd": str(self.cwd),
            "state_root": str(self.state_root),
            "state_file": str(self.state_path),
            "log_file": str(self.root / "outside.log"),
        }
        self.spec_path.write_text(json.dumps(payload), encoding="utf-8")
        os.chmod(self.spec_path, 0o600)
        result = subprocess.run(
            [sys.executable, str(RUNNER), "--spec", str(self.spec_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 127)
        self.assertFalse((self.root / "outside.log").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
