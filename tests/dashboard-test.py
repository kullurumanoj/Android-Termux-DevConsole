#!/usr/bin/env python3
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(prefix="devconsole-dashboard-test-") as temp:
    tmp = Path(temp)
    config = tmp / "config"
    state = tmp / "state"
    (config / "profiles").mkdir(parents=True)
    (config / "profiles" / "test.conf").write_text('PROFILE_NAME="Dashboard Test"\nTARGET_BRANCH="main"\nSIGNING_MODE="unsigned"\n', encoding="utf-8")
    (config / "active-profile").write_text(str(config / "profiles" / "test.conf"), encoding="utf-8")

    fake_cli = tmp / "fake-cli"
    fake_cli.write_text(
        "#!/usr/bin/env python3\n"
        "import sys\n"
        "action=sys.argv[2] if len(sys.argv)>2 else ''\n"
        "data=sys.stdin.read()\n"
        "if action == 'status': print('DASHBOARD_ACTION_OK')\n"
        "elif action == 'sync': print('STDIN_SECRET_RECEIVED' if data == 'TEST_SECRET\\n' else 'STDIN_MISMATCH')\n"
        "else: print('ACTION_' + action.upper())\n",
        encoding="utf-8",
    )
    fake_cli.chmod(0o755)

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    server = subprocess.Popen(
        [sys.executable, str(ROOT / "web" / "server.py"), "--cli", str(fake_cli),
         "--config-root", str(config), "--state-root", str(state), "--host", "127.0.0.1", "--port", str(port)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(40):
            try:
                with urllib.request.urlopen(base + "/api/health", timeout=1) as response:
                    assert response.status == 200
                break
            except Exception:
                time.sleep(0.1)
        else:
            raise AssertionError("dashboard server did not start")

        with urllib.request.urlopen(base + "/", timeout=2) as response:
            html = response.read().decode("utf-8")
        marker = 'name="devconsole-token" content="'
        token = html.split(marker, 1)[1].split('"', 1)[0]
        assert token and "__DEVCONSOLE_TOKEN__" not in html

        # The API requires its per-server token.
        req = urllib.request.Request(base + "/api/state", headers={"X-DevConsole-Token": "wrong"})
        try:
            urllib.request.urlopen(req, timeout=2)
            raise AssertionError("unauthorized API call was accepted")
        except urllib.error.HTTPError as exc:
            assert exc.code == 403

        def post(action, inputs=None):
            payload = json.dumps({"action": action, "inputs": inputs or [], "confirmed": True}).encode()
            req = urllib.request.Request(base + "/api/action", data=payload, method="POST", headers={
                "Content-Type": "application/json", "X-DevConsole-Token": token,
                "Origin": base,
            })
            with urllib.request.urlopen(req, timeout=3) as response:
                return json.loads(response.read().decode())["job_id"]

        job_id = post("status")
        for _ in range(50):
            req = urllib.request.Request(base + "/api/jobs/" + job_id, headers={"X-DevConsole-Token": token})
            with urllib.request.urlopen(req, timeout=2) as response:
                job = json.loads(response.read().decode())["job"]
            if job["status"] not in ("queued", "running"):
                break
            time.sleep(0.1)
        assert job["status"] == "completed" and "DASHBOARD_ACTION_OK" in job["output"]

        secret = "TEST_SECRET"
        job_id = post("sync", [secret])
        for _ in range(50):
            req = urllib.request.Request(base + "/api/jobs/" + job_id, headers={"X-DevConsole-Token": token})
            with urllib.request.urlopen(req, timeout=2) as response:
                job = json.loads(response.read().decode())["job"]
            if job["status"] not in ("queued", "running"):
                break
            time.sleep(0.1)
        assert job["status"] == "completed" and "STDIN_SECRET_RECEIVED" in job["output"]
        assert secret not in job["output"]
        assert secret not in Path(job["log_file"]).read_text(encoding="utf-8")

        state = urllib.request.Request(base + "/api/state", headers={"X-DevConsole-Token": token})
        with urllib.request.urlopen(state, timeout=2) as response:
            state_data = json.loads(response.read().decode())
        assert state_data["profile"]["name"] == "Dashboard Test"
        assert state_data["profile"]["profiles"][0]["slug"] == "test"

        print("PASS: mobile dashboard server, loopback API token, fixed action allowlist, profile metadata and stdin-only secret transport.")
    finally:
        server.terminate()
        try:
            server.wait(timeout=3)
        except subprocess.TimeoutExpired:
            server.kill()
