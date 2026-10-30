"""process_tree 的测试（需求 4.10、4.11）。

检查在一个子进程中运行：reap_zombie_children 会回收调用进程的子进程，
在 pytest 进程中运行会影响 pytest 的其他子进程（例如其他测试的 Popen 对象）。
"""

import json
import subprocess
import sys

from llm_framework.config import PROJECT_ROOT
from tests.conftest import child_env

# 在子进程中运行。输出一行 JSON，测试检查其中的观察结果。
_CHECK = r"""
import json, os, signal, subprocess, sys, time
sys.path.insert(0, sys.argv[1])
from llm_framework.process_tree import (live_descendants, reap_zombie_children,
                                        set_child_subreaper, signal_pids)

SLEEP = [sys.executable, "-c", "import time; time.sleep(60)"]
me = os.getpid()


def stat(pid):
    try:
        text = open(f"/proc/{pid}/stat").read()
    except OSError:
        return None
    fields = text[text.rindex(")") + 2:].split()
    return {"state": fields[0], "ppid": int(fields[1]), "sid": int(fields[3])}


def wait_until(check, timeout=5.0):
    deadline = time.monotonic() + timeout
    while not check() and time.monotonic() < deadline:
        time.sleep(0.02)
    return check()


def spawn_orphan():
    # 双重 fork 加 setsid：中间进程退出后，孙进程成为孤儿，并且脱离本进程的会话和进程组。
    read_fd, write_fd = os.pipe()
    middle = os.fork()
    if middle == 0:
        os.setsid()
        grandchild = os.fork()
        if grandchild == 0:
            os.execv(sys.executable, SLEEP)
        os.write(write_fd, str(grandchild).encode())
        os._exit(0)
    os.close(write_fd)
    os.waitpid(middle, 0)
    pid = int(os.read(read_fd, 32))
    os.close(read_fd)
    return pid


set_child_subreaper()
result = {"me": me, "my_sid": os.getsid(0)}
orphans = [spawn_orphan(), spawn_orphan()]
# 一个仍有父进程的后代：子进程 parent 启动的孙进程，用于检查按 PPID 逐层查找。
parent = subprocess.Popen([sys.executable, "-c",
    "import subprocess, sys, time\n"
    "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
    "print(p.pid, flush=True)\n"
    "time.sleep(60)\n"], stdout=subprocess.PIPE)
nested = int(parent.stdout.readline())
# 由 Popen 回收的子进程：reap_zombie_children(exclude=它的 PID) 不能回收它。
excluded = subprocess.Popen(SLEEP)
try:
    result["orphan_stats"] = [stat(pid) for pid in orphans]
    found = live_descendants(me)
    result["found"] = sorted(found)
    result["expected"] = sorted(set(orphans) | {parent.pid, nested, excluded.pid})

    # signal_pids 忽略已经结束的进程：pid_max 以上的 PID 一定不存在。
    pid_max = int(open("/proc/sys/kernel/pid_max").read())
    signal_pids([pid_max + 1, *found], signal.SIGKILL)
    wait_until(lambda: not live_descendants(me))
    result["live_after_kill"] = sorted(live_descendants(me))
    result["zombie_states"] = [(stat(pid) or {}).get("state")
                               for pid in [*orphans, excluded.pid]]

    reap_zombie_children(exclude=excluded.pid)
    result["orphans_exist_after_reap"] = [stat(pid) is not None for pid in orphans]
    result["excluded_state_after_reap"] = (stat(excluded.pid) or {}).get("state")
    result["excluded_returncode"] = excluded.wait(5)
    parent.wait(5)
    result["live_at_end"] = sorted(live_descendants(me))
finally:
    signal_pids(live_descendants(me), signal.SIGKILL)
print(json.dumps(result))
"""


def test_orphans_are_found_signalled_and_reaped():
    """验证 4.10、4.11：成为子进程收养者后，双重 fork 加 setsid 产生的孤儿进程被本进程收养，
    live_descendants 能找到它们和按 PPID 逐层的后代；signal_pids 结束它们并忽略已不存在的 PID；
    reap_zombie_children 回收僵尸但不回收 exclude 指定的子进程；之后 live_descendants 为空。

    原因：Backend 的子进程脱离进程组后，Framework 仍要找到并结束它们，
    否则遗留进程会继续占用 GPU 显存和端口。exclude 的进程由 Popen 回收，
    被提前回收时 Framework 读不到 Backend_Process 的真实退出状态（4.8）。
    """
    proc = subprocess.run([sys.executable, "-c", _CHECK, str(PROJECT_ROOT)],
                          env=child_env(), capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stderr
    result = json.loads(proc.stdout)

    for orphan in result["orphan_stats"]:
        # 被收养：父进程是检查进程本身；脱离了检查进程的会话。
        assert orphan["ppid"] == result["me"]
        assert orphan["sid"] != result["my_sid"]
    assert result["found"] == result["expected"]
    assert result["live_after_kill"] == []
    # SIGKILL 之后、回收之前是僵尸进程，live_descendants 不计它们。
    assert result["zombie_states"] == ["Z", "Z", "Z"]
    assert result["orphans_exist_after_reap"] == [False, False]
    assert result["excluded_state_after_reap"] == "Z"
    assert result["excluded_returncode"] == -9
    assert result["live_at_end"] == []
