"""子进程收养者（subreaper）和 /proc 进程树（需求 4.10、4.11）。只在 Linux 上使用。

Framework 成为子进程收养者后，Backend_Process 的子进程即使脱离父进程或进程组，
也会被 Framework 收养，所以 Framework 能从 /proc 找到并结束它们。
"""

import ctypes
import os
from pathlib import Path
from typing import Iterable

_PR_SET_CHILD_SUBREAPER = 36


def set_child_subreaper() -> None:
    """调用 prctl(PR_SET_CHILD_SUBREAPER, 1)。失败时抛 OSError。"""
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(_PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0) != 0:
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err))


def _processes() -> dict[int, tuple[int, str]]:
    """读取 /proc/*/stat，返回 {PID: (PPID, 状态)}。读取时已结束的进程被跳过。"""
    result = {}
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            text = (entry / "stat").read_text()
        except OSError:
            continue
        # 格式为 "PID (comm) 状态 PPID ..."；comm 中可以有空格和括号，所以从最后一个 ")" 分开。
        fields = text[text.rindex(")") + 2:].split()
        result[int(entry.name)] = (int(fields[1]), fields[0])
    return result


def live_descendants(root_pid: int) -> set[int]:
    """root_pid 的全部后代进程（不含 root_pid 自己），不计僵尸进程。"""
    children: dict[int, list[int]] = {}
    states = {}
    for pid, (ppid, state) in _processes().items():
        children.setdefault(ppid, []).append(pid)
        states[pid] = state
    found = set()
    pending = list(children.get(root_pid, ()))
    while pending:
        pid = pending.pop()
        if pid in found:
            continue
        found.add(pid)
        pending.extend(children.get(pid, ()))
    return {pid for pid in found if states[pid] not in ("Z", "X")}


def signal_pids(pids: Iterable[int], sig: int) -> None:
    """向每个 PID 发送信号。已经结束的进程（ProcessLookupError）被忽略。"""
    for pid in pids:
        try:
            os.kill(pid, sig)
        except ProcessLookupError:
            pass


def reap_zombie_children(exclude: int) -> None:
    """回收本进程已结束的子进程（包括被收养的进程），PID 等于 exclude 的除外。

    exclude 是 Backend_Process 的 PID：它由 subprocess.Popen 回收，
    这里回收它会使 Popen 得不到真实的退出状态（4.8）。
    """
    me = os.getpid()
    for pid, (ppid, state) in _processes().items():
        if ppid == me and state == "Z" and pid != exclude:
            try:
                os.waitpid(pid, os.WNOHANG)
            except ChildProcessError:
                pass
