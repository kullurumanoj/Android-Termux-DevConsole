#!/usr/bin/env python3
"""Runtime tests for the CLI bounded streaming log writer."""
from __future__ import annotations
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WRITER = ROOT / "tools" / "bounded_log.py"
SPEC = __import__("importlib.util", fromlist=["spec_from_file_location"])
module_spec = SPEC.spec_from_file_location("bounded_log", WRITER)
bounded = SPEC.module_from_spec(module_spec)
assert module_spec and module_spec.loader
module_spec.loader.exec_module(bounded)


class BoundedLogTests(unittest.TestCase):
    def test_file_stays_bounded_while_stream_is_active(self):
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "nested" / "build.log"
            process = subprocess.Popen(
                [sys.executable, str(WRITER), str(destination)],
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            )
            assert process.stdin is not None
            process.stdin.write(b"A" * (bounded.MAX_LOG_BYTES + 256 * 1024))
            process.stdin.flush()
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and not destination.exists():
                time.sleep(0.02)
            self.assertLessEqual(destination.stat().st_size, bounded.MAX_LOG_BYTES)
            process.stdin.close()
            # Drain and close stderr so a writer-side OSError is visible in
            # the assertion instead of being hidden behind exit status 2.
            process.stdin = None
            _stdout, stderr = process.communicate(timeout=10)
            self.assertEqual(process.returncode, 0, stderr.decode("utf-8", errors="replace"))
            saved = destination.read_bytes()
            expected = (
                bounded.TRUNCATION_MARKER
                + b"A" * (bounded.MAX_LOG_BYTES - len(bounded.TRUNCATION_MARKER))
            )
            self.assertEqual(saved, expected)
            self.assertEqual(destination.stat().st_mode & 0o777, 0o600)

    def test_short_stream_is_preserved(self):
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "short.log"
            result = subprocess.run(
                [sys.executable, str(WRITER), str(destination)],
                input=b"small output\n", capture_output=True, check=False,
            )
            self.assertEqual(result.returncode, 0)
            self.assertEqual(result.stdout, b"small output\n")
            self.assertEqual(destination.read_bytes(), b"small output\n")

    def test_short_output_is_flushed_before_the_input_pipe_closes(self):
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "live.log"
            process = subprocess.Popen(
                [sys.executable, str(WRITER), str(destination)],
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            )
            assert process.stdin is not None
            process.stdin.write(b"first Gradle line\\n")
            process.stdin.flush()
            deadline = time.monotonic() + 2
            observed = b""
            while time.monotonic() < deadline:
                if destination.exists():
                    observed = destination.read_bytes()
                    if b"first Gradle line\\n" in observed:
                        break
                time.sleep(0.02)
            self.assertIn(b"first Gradle line\\n", observed,
                          "short output must reach the log while the producer is still running")
            self.assertIsNone(process.poll(), "the writer should remain alive while stdin stays open")
            process.stdin.close()
            process.stdin = None
            _stdout, stderr = process.communicate(timeout=5)
            self.assertEqual(process.returncode, 0, stderr.decode("utf-8", errors="replace"))

    def test_symlink_destination_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target = root / "target.log"
            target.write_text("preserve")
            link = root / "log"
            link.symlink_to(target)
            result = subprocess.run(
                [sys.executable, str(WRITER), str(link)],
                input=b"overwrite", capture_output=True, check=False,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(target.read_text(), "preserve")


if __name__ == "__main__":
    unittest.main(verbosity=2)
