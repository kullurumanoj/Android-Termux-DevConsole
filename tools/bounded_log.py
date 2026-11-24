#!/usr/bin/env python3
"""Stream child output while retaining only a bounded on-disk tail."""
from __future__ import annotations
import os
import sys
from pathlib import Path

MAX_LOG_BYTES = 4 * 1024 * 1024
TRUNCATION_MARKER = (
    b"[Earlier CLI output was truncated to keep this saved log within 4 MiB. "
    b"The most recent output is retained.]\n"
)


def stream_bounded(destination: Path) -> int:
    if destination.is_symlink():
        raise OSError("Refusing to write a log through a symbolic link.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    # The bounded-tail rollover seeks backward and reads the retained tail
    # before writing the new chunk, so this descriptor must be read/write.
    flags = os.O_RDWR | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(destination, flags, 0o600)
    os.chmod(destination, 0o600)
    log_failed = False
    stdout_failed = False
    truncated = False
    tail_capacity = MAX_LOG_BYTES - len(TRUNCATION_MARKER)
    with os.fdopen(descriptor, "w+b") as log:
        while True:
            # read1() returns currently available pipe data instead of waiting
            # for a full 64 KiB buffer or EOF. Flush below so a live build log
            # remains useful while Gradle is still running.
            chunk = sys.stdin.buffer.read1(64 * 1024)
            if not chunk:
                break
            if not stdout_failed:
                try:
                    sys.stdout.buffer.write(chunk)
                    sys.stdout.buffer.flush()
                except BrokenPipeError:
                    stdout_failed = True
            if log_failed:
                continue
            try:
                current_size = log.tell()
                marker_size = len(TRUNCATION_MARKER) if truncated else 0
                current_tail_size = max(0, current_size - marker_size)
                if current_tail_size + len(chunk) > tail_capacity:
                    keep = max(0, tail_capacity - len(chunk))
                    start = max(marker_size, current_size - keep)
                    log.seek(start)
                    previous_tail = log.read(keep) if keep else b""
                    tail = (previous_tail + chunk)[-tail_capacity:]
                    log.seek(0)
                    log.truncate()
                    # Truncation clears the old marker too, so rewrite it on
                    # every rollover before writing the retained tail.
                    log.write(TRUNCATION_MARKER)
                    truncated = True
                    log.write(tail)
                else:
                    log.seek(0, os.SEEK_END)
                    log.write(chunk)
                log.flush()
            except OSError as exc:
                log_failed = True
                print("DevConsole: bounded log write failed: " + str(exc), file=sys.stderr)
        log.flush()
    return 2 if log_failed else 0


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: bounded_log.py LOG_PATH", file=sys.stderr)
        return 2
    try:
        return stream_bounded(Path(sys.argv[1]).expanduser())
    except OSError as exc:
        print("DevConsole bounded log error: " + str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
