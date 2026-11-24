#!/usr/bin/env python3
"""Local tests for dashboard supervision, exit capture and stale-session recovery."""
from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUPERVISOR = ROOT / "web" / "dashboard_supervisor.py"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def read_events(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    records = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(item, dict):
            records.append(item)
    return records


class DashboardSupervisorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.state = self.root / "state"
        self.config = self.root / "config"
        self.web = self.root / "web"
        self.state.mkdir()
        self.config.mkdir()
        self.web.mkdir()
        self.cli = self.root / "android-devconsole"
        self.cli.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        self.server = self.web / "server.py"
        self.fast_supervisor = self.web / "dashboard_supervisor.py"
        self.server_pid = self.state / "dashboard.pid"
        self.supervisor_pid = self.state / "dashboard-supervisor.pid"
        self.state_file = self.state / "dashboard-supervisor-state.json"
        self.lifecycle = self.state / "logs" / "dashboard-lifecycle.log"
        self.supervisor_log = self.state / "logs" / "dashboard-supervisor.log"

    def tearDown(self):
        self.temp.cleanup()

    def launch(self, port: int, *, prior_state: dict | None = None, supervisor_script: Path = SUPERVISOR):
        if prior_state is not None:
            self.state_file.write_text(json.dumps(prior_state), encoding="utf-8")
        process = subprocess.Popen(
            [
                sys.executable, str(supervisor_script),
                "--server", str(self.server),
                "--cli", str(self.cli),
                "--config-root", str(self.config),
                "--state-root", str(self.state),
                "--server-pid-file", str(self.server_pid),
                "--supervisor-pid-file", str(self.supervisor_pid),
                "--host", "127.0.0.1",
                "--port", str(port),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return process

    def wait_for(self, predicate, process: subprocess.Popen | None = None, timeout: float = 12.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return
            if process is not None and process.poll() is not None:
                self.fail(f"Supervisor exited early with code {process.returncode}: {read_events(self.lifecycle)}")
            time.sleep(0.1)
        self.fail(f"Timed out waiting for supervisor state: {read_json(self.state_file)}; events={read_events(self.lifecycle)}")

    def stop_cleanly(self, process: subprocess.Popen):
        if process.poll() is None:
            process.send_signal(signal.SIGTERM)
        try:
            return_code = process.wait(timeout=12)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=3)
            self.fail("Supervisor did not stop after SIGTERM.")
        self.assertEqual(return_code, 0, read_events(self.lifecycle))
        return read_events(self.lifecycle)

    def healthy_server_source(self) -> str:
        return """#!/usr/bin/env python3
import json
import signal
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/api/health":
            self.send_response(404)
            self.end_headers()
            return
        data = json.dumps({"ok": True}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
    def log_message(self, *_args):
        pass

server = HTTPServer(("127.0.0.1", PORT), Handler)
def stop(_signum, _frame):
    threading.Thread(target=server.shutdown, daemon=True).start()
signal.signal(signal.SIGTERM, stop)
server.serve_forever()
server.server_close()
""".replace("PORT", "__PORT__")

    def test_healthy_worker_is_monitored_and_stops_cleanly(self):
        port = free_port()
        self.server.write_text(self.healthy_server_source().replace("__PORT__", str(port)), encoding="utf-8")
        process = self.launch(port)
        try:
            self.wait_for(lambda: read_json(self.state_file).get("health_state") == "healthy", process)
            state = read_json(self.state_file)
            self.assertEqual(state["status"], "running")
            self.assertTrue(state.get("heartbeat_at"))
            self.assertEqual(state.get("health_state"), "healthy")
            events = self.stop_cleanly(process)
            names = [item.get("event") for item in events]
            for expected in ("supervisor_started", "server_started", "health_restored",
                             "supervisor_signal_received", "server_shutdown_requested", "server_exited"):
                self.assertIn(expected, names)
            exited = next(item for item in events if item.get("event") == "server_exited")
            self.assertEqual(exited["cause"], "requested_shutdown")
            self.assertEqual(exited["exit_code"], 0)
            self.assertEqual(read_json(self.state_file)["status"], "stopped")
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=3)

    def test_unresponsive_health_endpoint_triggers_thread_snapshot(self):
        import textwrap

        runner = textwrap.dedent(f"""
            import sys
            sys.path.insert(0, {str(ROOT / "web")!r})
            import dashboard_supervisor as supervisor
            supervisor.HEALTH_CHECK_SECONDS = 0.1
            supervisor.HEALTH_FAILURE_LIMIT = 2
            supervisor.STARTUP_GRACE_SECONDS = 0.0
            supervisor.STOP_TIMEOUT_SECONDS = 0.5
            supervisor.main()
        """)
        self.fast_supervisor.write_text(runner, encoding="utf-8")
        port = free_port()
        self.server.write_text(
            "import faulthandler, json, signal, sys, time\n"
            "from pathlib import Path\n"
            "from http.server import BaseHTTPRequestHandler, HTTPServer\n"
            "state = Path(sys.argv[sys.argv.index('--state-root') + 1])\n"
            "faults = (state / 'logs' / 'dashboard-faults.log').open('ab', buffering=0)\n"
            "faulthandler.register(signal.SIGUSR1, file=faults, all_threads=True, chain=False)\n"
            "class Handler(BaseHTTPRequestHandler):\n"
            "    def do_GET(self):\n"
            "        self.server.health_count += 1\n"
            "        if self.server.health_count == 1:\n"
            "            data = json.dumps({'ok': True, 'capabilities': ['on_demand_thread_dump']}).encode()\n"
            "            self.send_response(200)\n"
            "            self.send_header('Content-Length', str(len(data)))\n"
            "            self.end_headers()\n"
            "            self.wfile.write(data)\n"
            "            return\n"
            "        time.sleep(60)\n"
            "    def log_message(self, *_args): pass\n"
            "server = HTTPServer(('127.0.0.1', PORT), Handler)\n"
            "server.health_count = 0\n"
            "server.serve_forever()\n".replace("PORT", str(port)),
            encoding="utf-8",
        )
        process = self.launch(port, supervisor_script=self.fast_supervisor)
        try:
            self.wait_for(
                lambda: any(item.get("event") == "thread_dump_requested" for item in read_events(self.lifecycle)),
                process,
                timeout=10,
            )
            self.wait_for(
                lambda: any(item.get("event") == "server_auto_restart_stopped" for item in read_events(self.lifecycle)),
                process,
                timeout=10,
            )
            events = read_events(self.lifecycle)
            self.assertTrue(any(item.get("event") == "health_unreachable" for item in events))
            self.assertTrue(any(item.get("event") == "server_auto_restart" for item in events))
            self.assertTrue(self.supervisor_log.exists() or self.lifecycle.exists())
            fault_log = self.state / "logs" / "dashboard-faults.log"
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline and (not fault_log.exists() or fault_log.stat().st_size == 0):
                time.sleep(0.05)
            self.assertTrue(fault_log.is_file() and fault_log.stat().st_size > 0)
            self.stop_cleanly(process)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=3)

    def test_no_thread_dump_signal_is_sent_without_capability(self):
        import textwrap

        runner = textwrap.dedent(f"""
            import sys
            sys.path.insert(0, {str(ROOT / "web")!r})
            import dashboard_supervisor as supervisor
            supervisor.HEALTH_CHECK_SECONDS = 0.1
            supervisor.HEALTH_FAILURE_LIMIT = 2
            supervisor.STARTUP_GRACE_SECONDS = 0.0
            supervisor.STOP_TIMEOUT_SECONDS = 0.5
            supervisor.main()
        """)
        self.fast_supervisor.write_text(runner, encoding="utf-8")
        port = free_port()
        self.server.write_text(
            "import json, time\n"
            "from http.server import BaseHTTPRequestHandler, HTTPServer\n"
            "class Handler(BaseHTTPRequestHandler):\n"
            "    def do_GET(self):\n"
            "        self.server.health_count += 1\n"
            "        if self.server.health_count == 1:\n"
            "            data = json.dumps({'ok': True, 'capabilities': []}).encode()\n"
            "            self.send_response(200)\n"
            "            self.send_header('Content-Length', str(len(data)))\n"
            "            self.end_headers()\n"
            "            self.wfile.write(data)\n"
            "            return\n"
            "        time.sleep(60)\n"
            "    def log_message(self, *_args): pass\n"
            "server = HTTPServer(('127.0.0.1', PORT), Handler)\n"
            "server.health_count = 0\n"
            "server.serve_forever()\n".replace("PORT", "__PORT__").replace("__PORT__", str(port)),
            encoding="utf-8",
        )
        process = self.launch(port, supervisor_script=self.fast_supervisor)
        try:
            self.wait_for(lambda: self.server_pid.is_file(), process, timeout=5)
            first_worker_pid = int(self.server_pid.read_text(encoding="ascii").strip())
            self.wait_for(
                lambda: any(item.get("event") == "thread_dump_unavailable" for item in read_events(self.lifecycle)),
                process,
                timeout=10,
            )
            self.wait_for(
                lambda: any(item.get("event") == "server_auto_restart" for item in read_events(self.lifecycle))
                and int(self.server_pid.read_text(encoding="ascii").strip()) != first_worker_pid,
                process,
                timeout=10,
            )
            worker_pid = int(self.server_pid.read_text(encoding="ascii").strip())
            os.kill(worker_pid, 0)
            self.assertIsNone(process.poll(), "supervisor should remain alive after safely restarting the worker")
            self.assertTrue(any(item.get("event") == "health_unreachable" for item in read_events(self.lifecycle)))
            self.stop_cleanly(process)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=3)

    def test_detached_runner_is_safe_but_surviving_gradle_child_blocks_recovery(self):
        import textwrap
        sys.path.insert(0, str(ROOT / "web"))
        import dashboard_supervisor
        runner_script = self.state / "job_runner.py"
        runner_script.write_text("import time\ntime.sleep(30)\n", encoding="utf-8")
        runner = subprocess.Popen([sys.executable, str(runner_script)])
        try:
            self.wait_for(lambda: runner.poll() is None, timeout=2)
            runner_dir = self.state / "job-runners"
            runner_dir.mkdir(exist_ok=True)
            job_id = "12345678-1234-1234-1234-123456789abc"
            (runner_dir / (job_id + ".json")).write_text(json.dumps({
                "job_id": job_id, "status": "starting", "runner_pid": runner.pid,
                "child_pid": None, "gradle_pids": [], "process_tree": [],
            }), encoding="utf-8")
            self.state.joinpath("job-history.json").write_text(json.dumps([{
                "id": job_id,
                "action": "local-build",
                "status": "running",
                "runner_pid": None,
            }]), encoding="utf-8")
            safe, detail = dashboard_supervisor._safe_to_restart_server(self.state)
            self.assertTrue(safe, detail)
            self.assertEqual(detail["reason"], "all_active_jobs_are_detached_or_finished")
        finally:
            runner.terminate()
            runner.wait(timeout=3)

        child_script = self.state / "gradle-child.py"
        child_script.write_text("import time\ntime.sleep(30)\n", encoding="utf-8")
        child = subprocess.Popen([sys.executable, str(child_script)])
        try:
            (self.state / "job-runners").mkdir(exist_ok=True)
            (self.state / "job-runners" / "12345678-1234-1234-1234-123456789abc.json").write_text(
                json.dumps({
                    "job_id": "12345678-1234-1234-1234-123456789abc",
                    "status": "running",
                    "runner_pid": 987654321,
                    "child_pid": child.pid,
                    "gradle_pids": [child.pid],
                    "process_tree": [{"pid": child.pid, "role": "gradle"}],
                }), encoding="utf-8"
            )
            safe, detail = dashboard_supervisor._safe_to_restart_server(self.state)
            self.assertFalse(safe)
            self.assertEqual(detail["reason"], "active_job_not_owned_by_a_live_detached_runner")
            child.terminate()
            child.wait(timeout=3)
            safe, detail = dashboard_supervisor._safe_to_restart_server(self.state)
            self.assertTrue(safe, detail)
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=3)

    def test_legacy_in_process_job_blocks_automatic_server_restart(self):
        import textwrap
        port = free_port()
        (self.state / "job-history.json").write_text(json.dumps([{
            "id": "12345678-1234-1234-1234-123456789abc",
            "action": "local-build",
            "status": "running",
            "label": "Legacy build without detached runner metadata",
        }]), encoding="utf-8")
        runner = textwrap.dedent(f"""
            import sys
            sys.path.insert(0, {str(ROOT / "web")!r})
            import dashboard_supervisor as supervisor
            supervisor.HEALTH_CHECK_SECONDS = 0.1
            supervisor.HEALTH_FAILURE_LIMIT = 2
            supervisor.STARTUP_GRACE_SECONDS = 0.0
            supervisor.STOP_TIMEOUT_SECONDS = 0.5
            supervisor.main()
        """)
        self.fast_supervisor.write_text(runner, encoding="utf-8")
        self.server.write_text(
            "import json, time\n"
            "from http.server import BaseHTTPRequestHandler, HTTPServer\n"
            "class Handler(BaseHTTPRequestHandler):\n"
            "    def do_GET(self):\n"
            "        self.server.health_count += 1\n"
            "        if self.server.health_count == 1:\n"
            "            data = json.dumps({'ok': True, 'capabilities': []}).encode()\n"
            "            self.send_response(200); self.send_header('Content-Length', str(len(data))); self.end_headers(); self.wfile.write(data)\n"
            "            return\n"
            "        time.sleep(60)\n"
            "    def log_message(self, *_args): pass\n"
            "server = HTTPServer(('127.0.0.1', PORT), Handler)\n"
            "server.health_count = 0\n"
            "server.serve_forever()\n".replace("PORT", str(port)),
            encoding="utf-8",
        )
        process = self.launch(port, supervisor_script=self.fast_supervisor)
        try:
            self.wait_for(
                lambda: any(item.get("event") == "server_auto_restart_blocked" for item in read_events(self.lifecycle)),
                process,
                timeout=10,
            )
            worker_pid = int(self.server_pid.read_text(encoding="ascii").strip())
            os.kill(worker_pid, 0)
            events = read_events(self.lifecycle)
            self.assertTrue(any(item.get("reason") == "active_job_not_owned_by_a_live_detached_runner"
                                for item in events if item.get("event") == "server_auto_restart_blocked"))
            self.assertFalse(any(item.get("event") == "server_auto_restart" for item in events))
            self.stop_cleanly(process)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=3)

    def test_nonzero_server_exit_is_restarted_and_recorded(self):
        port = free_port()
        self.server.write_text(
            "import json, pathlib, signal, sys, threading\n"
            "from http.server import BaseHTTPRequestHandler, HTTPServer\n"
            "count_file = pathlib.Path('server-start-count')\n"
            "count = int(count_file.read_text()) + 1 if count_file.exists() else 1\n"
            "count_file.write_text(str(count))\n"
            "if count == 1: sys.exit(23)\n"
            "class Handler(BaseHTTPRequestHandler):\n"
            "    def do_GET(self):\n"
            "        data = json.dumps({'ok': True, 'capabilities': []}).encode()\n"
            "        self.send_response(200); self.send_header('Content-Length', str(len(data))); self.end_headers(); self.wfile.write(data)\n"
            "    def log_message(self, *_args): pass\n"
            "server = HTTPServer(('127.0.0.1', PORT), Handler)\n"
            "def stop(_signum, _frame): threading.Thread(target=server.shutdown, daemon=True).start()\n"
            "signal.signal(signal.SIGTERM, stop)\n"
            "server.serve_forever()\n".replace("PORT", str(port)),
            encoding="utf-8",
        )
        process = self.launch(port)
        try:
            self.wait_for(lambda: read_json(self.state_file).get("health_state") == "healthy", process)
            events = read_events(self.lifecycle)
            exited = next(item for item in events if item.get("event") == "server_exited")
            self.assertEqual(exited["exit_code"], 23)
            self.assertIsNone(exited["signal_name"])
            self.assertEqual(exited["cause"], "nonzero_exit")
            self.assertTrue(any(item.get("event") == "server_auto_restart" for item in events))
            self.assertEqual((self.web / "server-start-count").read_text(), "2")
            self.stop_cleanly(process)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=3)
    def test_python_signal_exit_is_recorded_then_worker_is_restarted(self):
        port = free_port()
        self.server.write_text(
            "import json, pathlib, signal, sys, threading\n"
            "from http.server import BaseHTTPRequestHandler, HTTPServer\n"
            "pathlib.Path('ready').write_text('ready')\n"
            "class Handler(BaseHTTPRequestHandler):\n"
            "    def do_GET(self):\n"
            "        data = json.dumps({'ok': True, 'capabilities': []}).encode()\n"
            "        self.send_response(200); self.send_header('Content-Length', str(len(data))); self.end_headers(); self.wfile.write(data)\n"
            "    def log_message(self, *_args): pass\n"
            "server = HTTPServer(('127.0.0.1', PORT), Handler)\n"
            "def stop(signum, _frame): sys.exit(128 + signum)\n"
            "signal.signal(signal.SIGTERM, stop)\n"
            "server.serve_forever()\n".replace("PORT", str(port)),
            encoding="utf-8",
        )
        process = self.launch(port)
        try:
            self.wait_for(lambda: read_json(self.state_file).get("health_state") == "healthy", process)
            first_pid = int(self.server_pid.read_text(encoding="ascii").strip())
            os.kill(first_pid, signal.SIGTERM)
            self.wait_for(
                lambda: any(item.get("event") == "server_auto_restart" for item in read_events(self.lifecycle))
                and int(self.server_pid.read_text(encoding="ascii").strip()) != first_pid
                and read_json(self.state_file).get("health_state") == "healthy",
                process,
                timeout=10,
            )
            events = read_events(self.lifecycle)
            exited = next(item for item in events if item.get("event") == "server_exited" and item.get("server_pid") == first_pid)
            self.assertEqual(exited["exit_code"], 128 + signal.SIGTERM)
            self.assertEqual(exited["signal_name"], "SIGTERM")
            self.assertEqual(exited["cause"], "terminated_by_signal")
            self.stop_cleanly(process)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=3)
    def test_sigkill_server_exit_is_recorded_then_worker_is_restarted(self):
        port = free_port()
        self.server.write_text(
            "import json, os, pathlib, signal, threading\n"
            "from http.server import BaseHTTPRequestHandler, HTTPServer\n"
            "count_file = pathlib.Path('server-start-count')\n"
            "count = int(count_file.read_text()) + 1 if count_file.exists() else 1\n"
            "count_file.write_text(str(count))\n"
            "if count == 1: os.kill(os.getpid(), signal.SIGKILL)\n"
            "class Handler(BaseHTTPRequestHandler):\n"
            "    def do_GET(self):\n"
            "        data = json.dumps({'ok': True, 'capabilities': []}).encode()\n"
            "        self.send_response(200); self.send_header('Content-Length', str(len(data))); self.end_headers(); self.wfile.write(data)\n"
            "    def log_message(self, *_args): pass\n"
            "server = HTTPServer(('127.0.0.1', PORT), Handler)\n"
            "def stop(_signum, _frame): threading.Thread(target=server.shutdown, daemon=True).start()\n"
            "signal.signal(signal.SIGTERM, stop)\n"
            "server.serve_forever()\n".replace("PORT", str(port)),
            encoding="utf-8",
        )
        process = self.launch(port)
        try:
            self.wait_for(lambda: read_json(self.state_file).get("health_state") == "healthy", process)
            events = read_events(self.lifecycle)
            exited = next(item for item in events if item.get("event") == "server_exited")
            self.assertEqual(exited["exit_code"], -signal.SIGKILL)
            self.assertEqual(exited["signal_name"], "SIGKILL")
            self.assertEqual(exited["cause"], "terminated_by_signal")
            self.assertTrue(any(item.get("event") == "server_auto_restart" for item in events))
            self.assertEqual((self.web / "server-start-count").read_text(), "2")
            self.stop_cleanly(process)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=3)
    def test_previous_active_session_is_reported_after_processes_disappear(self):
        port = free_port()
        self.server.write_text(self.healthy_server_source().replace("__PORT__", str(port)), encoding="utf-8")
        prior = {
            "schema": 1,
            "status": "running",
            "supervisor_pid": 987654321,
            "server_pid": 987654322,
            "heartbeat_at": "2026-01-01T00:00:00Z",
            "health_state": "healthy",
            "boot_id": "",
            "system_sample": {"memavailable_kb": 123456},
        }
        process = self.launch(port, prior_state=prior)
        try:
            def current_session_is_healthy():
                state = read_json(self.state_file)
                return (
                    state.get("schema") == 2
                    and state.get("supervisor_pid") == process.pid
                    and state.get("health_state") == "healthy"
                )

            # The fixture's old state is deliberately healthy too. Do not let
            # that stale value satisfy the wait before the new supervisor runs.
            self.wait_for(current_session_is_healthy, process)
            events = read_events(self.lifecycle)
            recovered = next(
                (item for item in events if item.get("event") == "previous_session_recovered"),
                None,
            )
            self.assertIsNotNone(
                recovered,
                "Previous active session was not recorded; "
                f"state={read_json(self.state_file)!r}; events={events!r}; "
                f"previous_log={(self.state / 'logs' / 'dashboard-lifecycle-previous.log').exists()}",
            )
            self.assertEqual(recovered["reason"], "processes_disappeared_without_shutdown_record")
            self.assertFalse(recovered["supervisor_process_present"])
            self.assertFalse(recovered["server_process_present"])
            self.assertEqual(recovered["previous_health_state"], "healthy")
            self.assertEqual(recovered["previous_system_sample"]["memavailable_kb"], 123456)
            self.stop_cleanly(process)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
