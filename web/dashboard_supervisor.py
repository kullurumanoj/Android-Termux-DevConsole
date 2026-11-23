#!/usr/bin/env python3
"""Supervise the DevConsole HTTP worker and persist its lifecycle evidence.

The supervisor deliberately does not restart a failed worker: builds may still be
running or holding shared resources. It records the exact child exit status and
signal when the supervisor survives, and records the last heartbeat when the
whole Termux process tree disappears.
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

MAX_LIFECYCLE_LOG_BYTES = 1024 * 1024
HEARTBEAT_SECONDS = 5.0
HEALTH_CHECK_SECONDS = 5.0
HEALTH_FAILURE_LIMIT = 3
STARTUP_GRACE_SECONDS = 18.0
STOP_TIMEOUT_SECONDS = 8.0
ACTIVE_STATES = {"starting", "running", "degraded", "stopping"}
_STOP_SIGNAL: int | None = None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _read_json(path: Path) -> dict:
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 128 * 1024:
            return {}
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, UnicodeError, json.JSONDecodeError):
        return {}


def _boot_id() -> str:
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()[:80]
    except OSError:
        return ""


def _pid_alive(pid: object) -> bool:
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 1:
        return False
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True
    except OSError:
        return False


def _pid_matches(pid: object, script_name: str) -> bool:
    if not _pid_alive(pid):
        return False
    try:
        args = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
        return any(Path(item.decode("utf-8", "replace")).name == script_name for item in args if item)
    except OSError:
        return False


def _process_snapshot(pid: int | None) -> dict:
    snapshot: dict[str, object] = {}
    try:
        for line in Path("/proc/meminfo").read_text(encoding="ascii").splitlines():
            key, _, raw = line.partition(":")
            if key in ("MemAvailable", "MemFree", "SwapFree"):
                try:
                    snapshot[key.lower() + "_kb"] = int(raw.strip().split()[0])
                except (ValueError, IndexError):
                    pass
    except OSError:
        pass
    try:
        pressure = Path("/proc/pressure/memory").read_text(encoding="ascii")
        snapshot["memory_pressure"] = pressure[:512].strip()
    except OSError:
        pass
    try:
        load = os.getloadavg()
        snapshot["load_average"] = [round(value, 2) for value in load]
    except (AttributeError, OSError):
        pass
    if isinstance(pid, int) and pid > 1:
        proc = Path(f"/proc/{pid}")
        try:
            for line in (proc / "status").read_text(encoding="ascii").splitlines():
                key, _, raw = line.partition(":")
                if key in ("State", "VmRSS", "VmSize", "Threads"):
                    snapshot["process_" + key.lower()] = raw.strip()[:80]
        except OSError:
            snapshot["process_state"] = "unavailable"
        for name in ("oom_score", "oom_score_adj"):
            try:
                snapshot["process_" + name] = int((proc / name).read_text(encoding="ascii").strip())
            except (OSError, ValueError):
                pass
    return snapshot


def _rotate_lifecycle_log(path: Path) -> None:
    try:
        if path.is_symlink() or path.stat().st_size <= MAX_LIFECYCLE_LOG_BYTES:
            return
        previous = path.with_name("dashboard-lifecycle-previous.log")
        if previous.exists() and not previous.is_symlink():
            previous.unlink()
        os.replace(path, previous)
    except OSError:
        pass


def _event(log_path: Path, session_id: str, name: str, **fields: object) -> None:
    record = {"time": _now(), "event": name, "session_id": session_id}
    record.update(fields)
    try:
        if log_path.is_symlink():
            return
        _rotate_lifecycle_log(log_path)
        payload = (json.dumps(record, ensure_ascii=True, separators=(",", ":")) + "\n").encode("utf-8")
        descriptor = os.open(log_path, os.O_APPEND | os.O_CREAT | os.O_WRONLY, 0o600)
        try:
            os.write(descriptor, payload)
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        os.chmod(log_path, 0o600)
    except OSError:
        pass


def _write_state(path: Path, state: dict) -> None:
    if path.is_symlink():
        raise OSError("Refusing to write through a symlinked supervisor-state file.")
    descriptor, temporary_name = tempfile.mkstemp(prefix=".dashboard-supervisor-", suffix=".tmp", dir=str(path.parent))
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(state, stream, ensure_ascii=True, separators=(",", ":"))
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
        os.chmod(path, 0o600)
    except Exception:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise


def _write_pid(path: Path, pid: int) -> None:
    if path.is_symlink():
        raise OSError("Refusing to write through a symlinked dashboard PID file.")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{pid}\n", encoding="ascii")
    os.chmod(path, 0o600)


def _remove_pid(path: Path, expected_pid: int) -> None:
    try:
        if path.is_symlink():
            return
        if path.read_text(encoding="ascii").strip() == str(expected_pid):
            path.unlink()
    except OSError:
        pass


def _record_previous_session(log_path: Path, previous: dict, boot_id: str, session_id: str) -> None:
    if previous.get("status") not in ACTIVE_STATES:
        return
    old_supervisor = previous.get("supervisor_pid")
    old_server = previous.get("server_pid")
    supervisor_alive = old_supervisor != os.getpid() and _pid_matches(old_supervisor, "dashboard_supervisor.py")
    server_alive = _pid_matches(old_server, "server.py")
    previous_boot = str(previous.get("boot_id") or "")
    if previous_boot and boot_id and previous_boot != boot_id:
        reason = "device_rebooted_since_last_heartbeat"
    elif not supervisor_alive and not server_alive:
        reason = "processes_disappeared_without_shutdown_record"
    elif not supervisor_alive and server_alive:
        reason = "supervisor_disappeared_but_server_process_remains"
    elif supervisor_alive and not server_alive:
        reason = "server_disappeared_while_supervisor_remains"
    else:
        reason = "previous_processes_still_present"
    heartbeat = previous.get("heartbeat_at")
    age_seconds = None
    if isinstance(heartbeat, str):
        try:
            age_seconds = max(0, int((datetime.now(timezone.utc) -
                                      datetime.fromisoformat(heartbeat.replace("Z", "+00:00"))).total_seconds()))
        except ValueError:
            pass
    _event(
        log_path, session_id, "previous_session_recovered",
        reason=reason, previous_status=str(previous.get("status", "")),
        previous_supervisor_pid=old_supervisor if isinstance(old_supervisor, int) else None,
        previous_server_pid=old_server if isinstance(old_server, int) else None,
        supervisor_process_present=supervisor_alive, server_process_present=server_alive,
        last_heartbeat_at=heartbeat, heartbeat_age_seconds=age_seconds,
        previous_health_state=str(previous.get("health_state", "unknown")),
        previous_system_sample=previous.get("system_sample", {}),
    )


def _health_probe(host: str, port: int) -> tuple[bool, str, bool]:
    address = f"[{host}]" if ":" in host else host
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"http://{address}:{port}/api/health", timeout=1.5) as response:
            if response.status != 200:
                return False, f"http_{response.status}", False
            payload = json.loads(response.read().decode("utf-8"))
        if not isinstance(payload, dict) or payload.get("ok") is not True:
            return False, "health_payload_not_ok", False
        capabilities = payload.get("capabilities", [])
        thread_dump_ready = isinstance(capabilities, list) and "on_demand_thread_dump" in capabilities
        return True, "", thread_dump_ready
    except Exception as exc:
        return False, type(exc).__name__, False


def _signal_name(return_code: int) -> str | None:
    if return_code < 0:
        signal_number = -return_code
    elif 128 < return_code < 128 + getattr(signal, "NSIG", 65):
        # The HTTP server deliberately logs SIGTERM/SIGINT and exits with
        # 128+signal so its finally block can close the listening socket.
        signal_number = return_code - 128
    else:
        return None
    try:
        return signal.Signals(signal_number).name
    except ValueError:
        return f"SIG{signal_number}"


def _on_signal(received_signal: int, _frame: object) -> None:
    global _STOP_SIGNAL
    _STOP_SIGNAL = received_signal


def _run(args: argparse.Namespace) -> int:
    state_root = Path(args.state_root)
    if state_root.is_symlink():
        raise OSError("Refusing to use a symlinked DevConsole state directory.")
    state_root.mkdir(parents=True, exist_ok=True)
    log_dir = state_root / "logs"
    if log_dir.is_symlink():
        raise OSError("Refusing to use a symlinked DevConsole log directory.")
    log_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(state_root, 0o700)
    os.chmod(log_dir, 0o700)

    server_path = Path(args.server).resolve()
    cli_path = Path(args.cli).resolve()
    config_root = Path(args.config_root).resolve()
    if not server_path.is_file() or not cli_path.is_file():
        raise FileNotFoundError("The dashboard server or CLI installation is missing.")
    if args.host not in ("127.0.0.1", "::1"):
        raise ValueError("The dashboard supervisor only permits loopback binding.")

    state_path = state_root / "dashboard-supervisor-state.json"
    server_pid_path = Path(args.server_pid_file)
    supervisor_pid_path = Path(args.supervisor_pid_file)
    lifecycle_log = log_dir / "dashboard-lifecycle.log"
    server_log = log_dir / "dashboard-server.log"
    boot_id = _boot_id()
    session_id = str(uuid.uuid4())
    previous = _read_json(state_path)
    _record_previous_session(lifecycle_log, previous, boot_id, session_id)

    previous_server_pid = None
    try:
        raw_pid = server_pid_path.read_text(encoding="ascii").strip()
        if raw_pid.isdigit():
            previous_server_pid = int(raw_pid)
    except OSError:
        pass
    if previous_server_pid and _pid_matches(previous_server_pid, "server.py"):
        _event(lifecycle_log, session_id, "orphan_server_detected",
               server_pid=previous_server_pid, action="refusing_to_start_duplicate_worker")
        return 2

    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)
    supervisor_pid = os.getpid()
    state: dict[str, object] = {
        "schema": 1, "session_id": session_id, "status": "starting",
        "supervisor_pid": supervisor_pid, "server_pid": None,
        "started_at": _now(), "heartbeat_at": _now(),
        "last_health_ok_at": None, "health_state": "starting",
        "last_health_error": "", "server_exit_code": None,
        "server_exit_signal": None, "end_reason": None,
        "boot_id": boot_id, "python_version": sys.version.split()[0],
        "system_sample": {},
    }
    _write_pid(supervisor_pid_path, supervisor_pid)
    _event(lifecycle_log, session_id, "supervisor_started",
           supervisor_pid=supervisor_pid, port=args.port, boot_id=boot_id,
           previous_status=str(previous.get("status", "unknown")))
    _write_state(state_path, state)

    server_output = None
    child: subprocess.Popen | None = None
    try:
        server_output = server_log.open("ab", buffering=0)
        os.chmod(server_log, 0o600)
        child_args = [
            sys.executable, "-u", str(server_path), "--cli", str(cli_path),
            "--config-root", str(config_root), "--state-root", str(state_root),
            "--host", args.host, "--port", str(args.port),
        ]
        child = subprocess.Popen(
            child_args, stdin=subprocess.DEVNULL, stdout=server_output,
            stderr=subprocess.STDOUT, cwd=str(server_path.parent), close_fds=True,
        )
        state["server_pid"] = child.pid
        state["heartbeat_at"] = _now()
        _write_pid(server_pid_path, child.pid)
        _event(lifecycle_log, session_id, "server_started",
               supervisor_pid=supervisor_pid, server_pid=child.pid, port=args.port)
        started = time.monotonic()
        last_heartbeat = 0.0
        last_probe = 0.0
        last_sample = 0.0
        failed_probes = 0
        ever_healthy = False
        dump_requested = False
        dump_unavailable_logged = False
        thread_dump_supported = False
        health_state = "starting"

        while True:
            return_code = child.poll()
            if return_code is not None:
                break

            now_mono = time.monotonic()
            if now_mono - last_probe >= HEALTH_CHECK_SECONDS:
                last_probe = now_mono
                healthy, reason, thread_dump_ready = _health_probe(args.host, args.port)
                if healthy:
                    thread_dump_supported = thread_dump_ready
                    failed_probes = 0
                    if not ever_healthy or health_state != "healthy":
                        _event(lifecycle_log, session_id, "health_restored",
                               server_pid=child.pid, seconds_since_start=round(now_mono - started, 1))
                    ever_healthy = True
                    dump_requested = False
                    health_state = "healthy"
                    state["last_health_ok_at"] = _now()
                    state["last_health_error"] = ""
                else:
                    failed_probes += 1
                    state["last_health_error"] = reason
                    if failed_probes >= HEALTH_FAILURE_LIMIT and (
                        ever_healthy or now_mono - started >= STARTUP_GRACE_SECONDS
                    ):
                        if health_state != "degraded":
                            health_state = "degraded"
                            _event(lifecycle_log, session_id, "health_unreachable",
                                   server_pid=child.pid, consecutive_failures=failed_probes,
                                   last_error=reason, process_sample=_process_snapshot(child.pid))
                        if not dump_requested:
                            if thread_dump_supported and hasattr(signal, "SIGUSR1"):
                                try:
                                    os.kill(child.pid, signal.SIGUSR1)
                                    _event(lifecycle_log, session_id, "thread_dump_requested",
                                           server_pid=child.pid, trigger="health_probe_failures")
                                    dump_requested = True
                                except OSError as exc:
                                    _event(lifecycle_log, session_id, "thread_dump_request_failed",
                                           server_pid=child.pid, error=type(exc).__name__)
                                    dump_requested = True
                            elif not dump_unavailable_logged:
                                _event(lifecycle_log, session_id, "thread_dump_unavailable",
                                       server_pid=child.pid,
                                       reason="server_did_not_advertise_on_demand_thread_dump")
                                dump_unavailable_logged = True
                state["health_state"] = health_state
                state["status"] = "degraded" if health_state == "degraded" else (
                    "running" if health_state == "healthy" else "starting"
                )

            if now_mono - last_sample >= 5.0:
                last_sample = now_mono
                state["system_sample"] = _process_snapshot(child.pid)

            if now_mono - last_heartbeat >= HEARTBEAT_SECONDS:
                last_heartbeat = now_mono
                state["heartbeat_at"] = _now()
                state["supervisor_pid"] = supervisor_pid
                state["server_pid"] = child.pid
                _write_state(state_path, state)

            if _STOP_SIGNAL is not None:
                _event(lifecycle_log, session_id, "supervisor_signal_received",
                       signal_number=_STOP_SIGNAL, signal_name=signal.Signals(_STOP_SIGNAL).name)
                state["status"] = "stopping"
                state["end_reason"] = "supervisor_signal"
                state["heartbeat_at"] = _now()
                _write_state(state_path, state)
                _event(lifecycle_log, session_id, "server_shutdown_requested",
                       server_pid=child.pid, requested_by="supervisor", signal_name="SIGTERM")
                try:
                    child.terminate()
                    child.wait(timeout=STOP_TIMEOUT_SECONDS)
                except subprocess.TimeoutExpired:
                    _event(lifecycle_log, session_id, "server_shutdown_escalated",
                           server_pid=child.pid, signal_name="SIGKILL", timeout_seconds=STOP_TIMEOUT_SECONDS)
                    child.kill()
                    child.wait(timeout=3)
                return_code = child.returncode
                break

            time.sleep(0.5)

        expected_stop = _STOP_SIGNAL is not None
        exit_signal = _signal_name(int(return_code))
        if expected_stop:
            cause = "requested_shutdown"
        elif exit_signal:
            cause = "terminated_by_signal"
        elif return_code != 0:
            cause = "nonzero_exit"
        else:
            cause = "server_exited_without_stop_request"
        _event(lifecycle_log, session_id, "server_exited",
               server_pid=child.pid, exit_code=int(return_code), signal_name=exit_signal, cause=cause,
               final_process_sample=_process_snapshot(child.pid))
        state["status"] = "stopped" if expected_stop else "server_exited"
        state["server_exit_code"] = int(return_code)
        state["server_exit_signal"] = exit_signal
        state["end_reason"] = cause
        state["ended_at"] = _now()
        state["heartbeat_at"] = _now()
        state["health_state"] = health_state
        _write_state(state_path, state)
        _remove_pid(server_pid_path, child.pid)
        _remove_pid(supervisor_pid_path, supervisor_pid)
        return 0 if expected_stop else (int(return_code) if return_code >= 0 else 128 + abs(int(return_code)))
    except BaseException as exc:
        _event(lifecycle_log, session_id, "supervisor_error",
               error_type=type(exc).__name__, server_pid=child.pid if child else None)
        state["status"] = "supervisor_error"
        state["end_reason"] = type(exc).__name__
        state["ended_at"] = _now()
        state["heartbeat_at"] = _now()
        try:
            _write_state(state_path, state)
        except OSError:
            pass
        if child is not None and child.poll() is None:
            try:
                child.terminate()
                child.wait(timeout=3)
            except Exception:
                try:
                    child.kill()
                except OSError:
                    pass
        _remove_pid(server_pid_path, child.pid if child else -1)
        _remove_pid(supervisor_pid_path, supervisor_pid)
        raise
    finally:
        if server_output is not None:
            server_output.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", required=True)
    parser.add_argument("--cli", required=True)
    parser.add_argument("--config-root", required=True)
    parser.add_argument("--state-root", required=True)
    parser.add_argument("--server-pid-file", required=True)
    parser.add_argument("--supervisor-pid-file", required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    try:
        return _run(args)
    except Exception as exc:
        print(f"DevConsole dashboard supervisor failed: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
