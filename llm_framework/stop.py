"""Stop this project's Framework, backend processes, and user llama-server instances."""

import os
import select
import signal
import sys
import time
from collections.abc import Callable, Iterable
from pathlib import Path

from llm_framework.config import PROJECT_ROOT
from llm_framework.process_tree import live_descendants

_PREFIX = "[llm-framework] "
_PROJECT_ROOT_ENV = "LLM_FRAMEWORK_PROJECT_ROOT"
_FRAMEWORK_GRACE_S = 35.0  # Allow 30 seconds for Supervisor shutdown plus Python exit time.
_BACKEND_GRACE_S = 10.0
_KILL_TIMEOUT_S = 5.0
_MAX_CLEANUP_PASSES = 3


def _stat_fields(process: Path) -> tuple[str, int, int, int] | None:
    """Return (state, ppid, pgrp, sid) from /proc/<pid>/stat, or None if unreadable."""
    try:
        text = (process / "stat").read_text()
        fields = text[text.rindex(")") + 2:].split()
        return fields[0], int(fields[1]), int(fields[2]), int(fields[3])
    except (OSError, ValueError, IndexError):
        return None


def _self_and_ancestors() -> tuple[set[int], set[int]]:
    """Return PIDs and session IDs of this process and its ancestors."""
    pids: set[int] = set()
    sids: set[int] = set()
    pid = os.getpid()
    while pid > 1 and pid not in pids:
        pids.add(pid)
        fields = _stat_fields(Path("/proc") / str(pid))
        if fields is None:
            break
        _, ppid, _, sid = fields
        sids.add(sid)
        pid = ppid
    return pids, sids


def _read_argv(process: Path) -> list[str] | None:
    try:
        data = (process / "cmdline").read_bytes()
    except OSError:
        return None
    if not data:
        return None
    return [os.fsdecode(part) for part in data.rstrip(b"\0").split(b"\0")]


def _read_cwd(process: Path) -> Path | None:
    try:
        return (process / "cwd").readlink()
    except OSError:
        return None


def _read_environ_entries(process: Path) -> set[bytes]:
    try:
        data = (process / "environ").read_bytes()
    except OSError:
        return set()
    return {entry for entry in data.split(b"\0") if entry}


def _lexical_path(raw: str, cwd: Path | None) -> Path | None:
    """Resolve a path relative to cwd without dereferencing symlinks such as .venv/bin/python."""
    if not raw:
        return None
    if os.path.isabs(raw):
        return Path(os.path.normpath(raw))
    if cwd is None:
        return None
    return Path(os.path.normpath(os.path.join(os.fsdecode(cwd), raw)))


def _is_start_script(process: Path, root: Path) -> bool:
    """True when this process is an in-flight start.sh for root (before exec)."""
    argv = _read_argv(process)
    if not argv or len(argv) < 2:
        return False
    if Path(argv[0]).name not in ("bash", "sh") or argv[1].startswith("-"):
        return False
    script = _lexical_path(argv[1], _read_cwd(process))
    if script is None:
        return False
    try:
        return script.resolve() == (root / "start.sh").resolve()
    except OSError:
        return False


def _is_framework(process: Path, root: Path) -> bool:
    """True when this process is running `python ... -m llm_framework` for root."""
    argv = _read_argv(process)
    if not argv or len(argv) < 3 or argv[-2:] != ["-m", "llm_framework"]:
        return False
    if not Path(argv[0]).name.startswith("python"):
        return False
    cwd = _read_cwd(process)
    if cwd == root:
        return True
    exe_path = _lexical_path(argv[0], cwd)
    return exe_path is not None and exe_path.is_relative_to(root / ".venv")


def _is_llama_server(process: Path) -> bool:
    """True when this process is a llama-server binary, whatever its cwd is."""
    try:
        if (process / "comm").read_text().strip() == "llama-server":
            return True
    except OSError:
        pass
    try:
        if (process / "exe").readlink().name.split(" ")[0] == "llama-server":
            return True
    except OSError:
        pass
    argv = _read_argv(process)
    return bool(argv and Path(argv[0]).name == "llama-server")


def _is_project_backend(process: Path, root: Path) -> bool:
    """True for orphaned backend servers or workers belonging to this project."""
    entries = _read_environ_entries(process)
    if os.fsencode(f"{_PROJECT_ROOT_ENV}={root}") in entries:
        return True

    venv = root / ".venv"
    venv_bin = venv / "bin"
    venv_marker = os.fsencode(f"VIRTUAL_ENV={venv}")
    cwd = _read_cwd(process)
    argv = _read_argv(process) or []

    for index in (0, 1):
        if index < len(argv):
            cmd_path = _lexical_path(argv[index], cwd)
            if (cmd_path in (venv_bin / "vllm", venv_bin / "transformers")
                    and "serve" in argv[index + 1:index + 3]):
                return True
            if cmd_path == venv_bin / "muse" and "--serve" in argv[index + 1:]:
                return True
            if cmd_path == venv_bin / "basalt" and ("serve" in argv[index + 1:index + 3] or "--serve" in argv[index + 1:]):
                return True
            if (cmd_path is not None
                    and cmd_path.is_relative_to(venv / ".llm-framework")
                    and "basalt-" in cmd_path.as_posix()):
                return True

    try:
        comm = (process / "comm").read_text().strip()
    except OSError:
        comm = ""
    if comm.startswith("VLLM::") or (argv and argv[0].startswith("VLLM::")):
        if venv_marker in entries or cwd == root:
            return True

    if argv and venv_marker in entries and b"VLLM_NO_USAGE_STATS=1" in entries:
        exe_path = _lexical_path(argv[0], cwd)
        if (exe_path is not None and exe_path.is_relative_to(venv_bin)
                and any("multiprocessing." in arg for arg in argv[1:])):
            return True
    return False


def _open_verified_pidfd(process: Path, uid: int, skip_pids: set[int],
                         matches: Callable[[Path], bool]) -> tuple[int, int, int] | None:
    """Open and verify a pidfd for a matching live process owned by uid.

    Returns (fd, pid, sid) or None.
    """
    try:
        pid = int(process.name)
    except ValueError:
        return None
    if pid in skip_pids:
        return None
    try:
        if process.stat().st_uid != uid:
            return None
        fields = _stat_fields(process)
        if fields is None or fields[0] in ("Z", "X") or not matches(process):
            return None
    except OSError:
        return None

    try:
        fd = os.pidfd_open(pid)
    except OSError:
        return None

    try:
        if process.stat().st_uid != uid:
            os.close(fd)
            return None
        fields = _stat_fields(process)
        if fields is None or fields[0] in ("Z", "X") or not matches(process):
            os.close(fd)
            return None
        return fd, pid, fields[3]
    except OSError:
        os.close(fd)
        return None


def _scan_handles(uid: int, skip_pids: set[int],
                  matches: Callable[[Path], bool]) -> tuple[dict[int, int], set[int]]:
    """Scan /proc for matching live processes and return ({pidfd: pid}, sids)."""
    handles: dict[int, int] = {}
    sids: set[int] = set()
    try:
        for process in Path("/proc").iterdir():
            if not process.name.isdigit():
                continue
            opened = _open_verified_pidfd(process, uid, skip_pids, matches)
            if opened is not None:
                fd, pid, sid = opened
                handles[fd] = pid
                sids.add(sid)
    except BaseException:
        _close_handles(handles)
        raise
    return handles, sids


def _snapshot_descendants(root_pids: Iterable[int], uid: int, skip_pids: set[int],
                          protected_sids: set[int]) -> tuple[dict[int, int], set[int]]:
    """Open pidfds for live descendants of root_pids and record child session IDs."""
    handles: dict[int, int] = {}
    tracked_sids: set[int] = set()
    seen_pids = set(root_pids) | skip_pids
    try:
        for parent_pid in root_pids:
            for pid in live_descendants(parent_pid):
                if pid in seen_pids:
                    continue
                seen_pids.add(pid)
                opened = _open_verified_pidfd(
                    Path("/proc") / str(pid), uid, skip_pids, lambda _: True)
                if opened is not None:
                    fd, _, sid = opened
                    handles[fd] = pid
                    if sid not in protected_sids:
                        tracked_sids.add(sid)
    except BaseException:
        _close_handles(handles)
        raise
    return handles, tracked_sids


def _close_handles(handles: dict[int, int]) -> None:
    for fd in list(handles):
        handles.pop(fd, None)
        try:
            os.close(fd)
        except OSError:
            pass


def _drop_exited(handles: dict[int, int]) -> None:
    """Close and remove pidfds whose processes have already exited."""
    if not handles:
        return
    poller = select.poll()
    for fd in handles:
        poller.register(fd, select.POLLIN)
    for fd, _ in poller.poll(0):
        handles.pop(fd, None)
        os.close(fd)


def _send_signal(handles: dict[int, int], poller: select.poll, sig: int,
                 *, wake_stopped: bool = False) -> list[int]:
    """Send sig to every pending pidfd; return PIDs that failed with PermissionError."""
    failed: list[int] = []
    for fd, pid in list(handles.items()):
        try:
            if wake_stopped:
                fields = _stat_fields(Path("/proc") / str(pid))
                if fields is not None and fields[0] in ("T", "t"):
                    signal.pidfd_send_signal(fd, signal.SIGCONT)
            signal.pidfd_send_signal(fd, sig)
        except ProcessLookupError:
            poller.unregister(fd)
            handles.pop(fd, None)
            os.close(fd)
        except OSError:
            failed.append(pid)
            poller.unregister(fd)
            handles.pop(fd, None)
            os.close(fd)
    return failed


def _wait_handles(handles: dict[int, int], poller: select.poll, timeout_s: float) -> None:
    deadline = time.monotonic() + max(0.0, timeout_s)
    while handles:
        remaining_ms = max(0, int((deadline - time.monotonic()) * 1000))
        for fd, _ in poller.poll(remaining_ms):
            poller.unregister(fd)
            handles.pop(fd, None)
            os.close(fd)
        if handles and time.monotonic() >= deadline:
            break


def _terminate_handles(handles: dict[int, int], name: str, *,
                       grace_s: float, kill_timeout_s: float) -> tuple[bool, list[int]]:
    """Stop all live pidfds in handles with SIGTERM, escalating to SIGKILL on timeout.

    Consumes and closes every fd in handles. Returns (had_live_targets, survivor_pids).
    """
    try:
        _drop_exited(handles)
        if not handles:
            return False, []

        poller = select.poll()
        for fd in handles:
            poller.register(fd, select.POLLIN)

        print(f"{_PREFIX}正在停止 {name}。", flush=True)
        failed = _send_signal(handles, poller, signal.SIGTERM, wake_stopped=True)
        _wait_handles(handles, poller, grace_s)

        if handles:
            pids_text = ", ".join(str(pid) for pid in sorted(handles.values()))
            print(f"{_PREFIX}警告：{name} 在 {grace_s:g} 秒内没有退出，发送 SIGKILL：PID {pids_text}",
                  file=sys.stderr, flush=True)
            failed.extend(_send_signal(handles, poller, signal.SIGKILL))
            _wait_handles(handles, poller, kill_timeout_s)

        survivors = sorted(set(failed) | set(handles.values()))
        if survivors:
            pids_text = ", ".join(str(pid) for pid in survivors)
            print(f"{_PREFIX}警告：{name} 在 SIGKILL 之后仍在运行：PID {pids_text}",
                  file=sys.stderr, flush=True)
            return True, survivors

        print(f"{_PREFIX}{name} 已退出。", flush=True)
        return True, []
    finally:
        _close_handles(handles)


def _stop_matching_loop(name: str, uid: int, skip_pids: set[int], protected_sids: set[int],
                        matches: Callable[[Path], bool], *,
                        grace_s: float, kill_timeout_s: float,
                        initial_handles: dict[int, int] | None = None) -> tuple[bool, list[int]]:
    """Repeatedly stop matching processes and their descendants until clean or pass cap."""
    stopped_any = False
    survivors: list[int] = []
    pending_initial = initial_handles if initial_handles is not None else {}
    tracked_sids: set[int] = set()

    try:
        for _ in range(_MAX_CLEANUP_PASSES):
            batch: dict[int, int] = {}
            seen_pids: set[int] = set()
            if pending_initial:
                _drop_exited(pending_initial)
                for fd, pid in list(pending_initial.items()):
                    pending_initial.pop(fd)
                    if pid in skip_pids or pid in seen_pids:
                        os.close(fd)
                        continue
                    batch[fd] = pid
                    seen_pids.add(pid)

            scanned, scanned_sids = _scan_handles(
                uid, skip_pids | seen_pids,
                lambda process: matches(process) or _in_sessions(process, tracked_sids))
            tracked_sids.update(scanned_sids - protected_sids)
            for fd, pid in scanned.items():
                batch[fd] = pid
                seen_pids.add(pid)

            if not batch:
                break

            descendants, child_sids = _snapshot_descendants(
                list(batch.values()), uid, skip_pids | seen_pids, protected_sids)
            tracked_sids.update(child_sids)
            for fd, pid in descendants.items():
                batch[fd] = pid
                seen_pids.add(pid)

            stopped, pass_survivors = _terminate_handles(
                batch, name, grace_s=grace_s, kill_timeout_s=kill_timeout_s)
            stopped_any = stopped_any or stopped
            if pass_survivors:
                survivors.extend(pass_survivors)
                skip_pids.update(pass_survivors)
    finally:
        _close_handles(pending_initial)
    return stopped_any, sorted(set(survivors))


def _in_sessions(process: Path, sids: set[int]) -> bool:
    if not sids:
        return False
    fields = _stat_fields(process)
    return fields is not None and fields[3] in sids


def main(root: Path = PROJECT_ROOT, *,
         framework_grace_s: float = _FRAMEWORK_GRACE_S,
         backend_grace_s: float = _BACKEND_GRACE_S,
         kill_timeout_s: float = _KILL_TIMEOUT_S) -> int:
    root = Path(root).resolve()
    uid = os.geteuid()
    skip_pids, protected_sids = _self_and_ancestors()
    stopped_any = False
    survivors: list[int] = []
    tracked_descendants: dict[int, int] = {}
    tracked_sids: set[int] = set()
    start_handles: dict[int, int] = {}
    framework_handles: dict[int, int] = {}

    try:
        start_handles, start_sids = _scan_handles(
            uid, skip_pids, lambda process: _is_start_script(process, root))
        framework_handles, fw_sids = _scan_handles(
            uid, skip_pids | set(start_handles.values()),
            lambda process: _is_framework(process, root))
        protected_sids.update(start_sids | fw_sids)

        leader_pids = list(start_handles.values()) + list(framework_handles.values())
        if leader_pids:
            tracked_descendants, tracked_sids = _snapshot_descendants(
                leader_pids, uid, skip_pids | set(leader_pids), protected_sids)

        if start_handles:
            stopped, failed = _terminate_handles(
                start_handles, "start.sh",
                grace_s=backend_grace_s, kill_timeout_s=kill_timeout_s)
            stopped_any = stopped_any or stopped
            survivors.extend(failed)
            skip_pids.update(failed)

        if framework_handles:
            stopped, failed = _terminate_handles(
                framework_handles, "Framework",
                grace_s=framework_grace_s, kill_timeout_s=kill_timeout_s)
            stopped_any = stopped_any or stopped
            survivors.extend(failed)
            skip_pids.update(failed)

        # Leave llama-server instances for the dedicated llama-server pass below.
        _drop_exited(tracked_descendants)
        backend_initial: dict[int, int] = {}
        for fd, pid in list(tracked_descendants.items()):
            tracked_descendants.pop(fd)
            if _is_llama_server(Path("/proc") / str(pid)):
                os.close(fd)
            else:
                backend_initial[fd] = pid

        stopped, failed = _stop_matching_loop(
            "后端进程", uid, skip_pids, protected_sids,
            lambda process: (
                not _is_llama_server(process)
                and (_in_sessions(process, tracked_sids) or _is_project_backend(process, root))),
            grace_s=backend_grace_s, kill_timeout_s=kill_timeout_s,
            initial_handles=backend_initial)
        stopped_any = stopped_any or stopped
        survivors.extend(failed)
        skip_pids.update(failed)

        # Framework 退出后，再停止当前用户在本机上的 llama-server（含其子进程），不限工作目录和路径。
        stopped, failed = _stop_matching_loop(
            "llama-server", uid, skip_pids, protected_sids, _is_llama_server,
            grace_s=backend_grace_s, kill_timeout_s=kill_timeout_s)
        stopped_any = stopped_any or stopped
        survivors.extend(failed)

        if survivors:
            pids_text = ", ".join(str(pid) for pid in sorted(set(survivors)))
            print(f"{_PREFIX}停止服务失败。以下进程仍在运行：PID {pids_text}",
                  file=sys.stderr, flush=True)
            return 1
        if not stopped_any:
            print(f"{_PREFIX}本项目没有正在运行的 Framework，本机也没有正在运行的 llama-server。")
        return 0
    except OSError as exc:
        print(f"{_PREFIX}停止服务失败。{exc}", file=sys.stderr, flush=True)
        return 1
    finally:
        _close_handles(start_handles)
        _close_handles(framework_handles)
        _close_handles(tracked_descendants)
