"""Stop Framework and native llama-server processes in this project."""

import os
import select
import signal
import sys
import time
from collections.abc import Callable
from pathlib import Path

from llm_framework.config import PROJECT_ROOT

_PREFIX = "[llm-framework] "
_START_COMMAND = b".venv/bin/python\0-m\0llm_framework\0"
_STOP_TIMEOUT_S = 35  # Allow 30 seconds for Supervisor shutdown and time for Python to exit.


def _signal_instance(process: Path, root: Path, matches: Callable[[Path], bool]) -> int | None:
    """Return a pidfd for a matching instance after sending SIGTERM."""
    try:
        fd = os.pidfd_open(int(process.name))
    except ProcessLookupError:
        return None

    signaled = False
    try:
        try:
            is_target = (process.stat().st_uid == os.geteuid()
                         and (process / "cwd").readlink() == root
                         and matches(process))
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            return None
        if not is_target:
            return None
        signal.pidfd_send_signal(fd, signal.SIGTERM)
        signaled = True
        return fd
    except ProcessLookupError:
        return None
    finally:
        if not signaled:
            os.close(fd)


def _stop_instances(root: Path, name: str, matches: Callable[[Path], bool]) -> bool:
    poller = select.poll()
    pending = {}
    try:
        for process in Path("/proc").iterdir():
            if not process.name.isdigit():
                continue
            fd = _signal_instance(process, root, matches)
            if fd is not None:
                pending[fd] = process.name
                poller.register(fd, select.POLLIN)
        if not pending:
            return False

        print(f"{_PREFIX}正在停止 {name}。", flush=True)
        deadline = time.monotonic() + _STOP_TIMEOUT_S
        while pending:
            remaining_ms = max(0, int((deadline - time.monotonic()) * 1000))
            for fd, _ in poller.poll(remaining_ms):
                poller.unregister(fd)
                os.close(fd)
                del pending[fd]
            if pending and time.monotonic() >= deadline:
                pids = ", ".join(pending.values())
                raise TimeoutError(f"等待 {name} 退出超时，PID {pids}")
        print(f"{_PREFIX}{name} 已退出。")
        return True
    finally:
        for fd in pending:
            os.close(fd)


def main() -> int:
    root = PROJECT_ROOT
    try:
        framework_stopped = _stop_instances(
            root, "Framework", lambda process: (process / "cmdline").read_bytes() == _START_COMMAND)
        # The supervisor stops its child first. Check for a remaining native server after it exits.
        llama_server = (root / ".venv/bin/llama-server").resolve()
        llama_stopped = _stop_instances(
            root, "llama-server", lambda process: (process / "exe").readlink() == llama_server)
        if not (framework_stopped or llama_stopped):
            print(f"{_PREFIX}本项目没有正在运行的 Framework 或 llama-server。")
        return 0
    except OSError as exc:
        print(f"{_PREFIX}停止服务失败。{exc}", file=sys.stderr)
        return 1
