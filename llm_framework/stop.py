"""Stop Framework instances started by start.sh in this project."""

import os
import select
import signal
import sys
import time
from pathlib import Path

_START_COMMAND = b".venv/bin/python\0-m\0llm_framework\0"
_STOP_TIMEOUT_S = 35  # Allow 30 seconds for Supervisor shutdown and time for Python to exit.


def _signal_instance(process: Path, root: Path) -> int | None:
    """Return a pidfd for a matching instance after sending SIGTERM."""
    try:
        fd = os.pidfd_open(int(process.name))
    except ProcessLookupError:
        return None

    signaled = False
    try:
        try:
            matches = (process.stat().st_uid == os.geteuid()
                       and (process / "cmdline").read_bytes() == _START_COMMAND
                       and (process / "cwd").readlink() == root)
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            return None
        if not matches:
            return None
        signal.pidfd_send_signal(fd, signal.SIGTERM)
        signaled = True
        return fd
    except ProcessLookupError:
        return None
    finally:
        if not signaled:
            os.close(fd)


def main() -> int:
    root = Path.cwd()
    poller = select.poll()
    pending = {}
    try:
        for process in Path("/proc").iterdir():
            if not process.name.isdigit():
                continue
            fd = _signal_instance(process, root)
            if fd is not None:
                pending[fd] = process.name
                poller.register(fd, select.POLLIN)
        if not pending:
            print("[stop.sh] 本项目没有正在运行的 Framework。")
            return 0

        print("[stop.sh] 正在停止 Framework 并等待后端退出。", flush=True)
        deadline = time.monotonic() + _STOP_TIMEOUT_S
        while pending:
            remaining_ms = max(0, int((deadline - time.monotonic()) * 1000))
            for fd, _ in poller.poll(remaining_ms):
                poller.unregister(fd)
                os.close(fd)
                del pending[fd]
            if pending and time.monotonic() >= deadline:
                print("[stop.sh] 等待 Framework 退出超时，PID " + ", ".join(pending.values()),
                      file=sys.stderr)
                return 1
        print("[stop.sh] Framework 已退出。")
        return 0
    except OSError as exc:
        print(f"[stop.sh] 无法停止 Framework。{exc}", file=sys.stderr)
        return 1
    finally:
        for fd in pending:
            os.close(fd)


if __name__ == "__main__":
    sys.exit(main())
