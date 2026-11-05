"""Test_Suite 的公用设置：环境净化、网络守卫、Env_File 保护和公用函数。

本模块在被导入时净化环境变量。pytest 在导入任何测试模块之前导入 conftest，
所以这一步早于任何测试模块导入 huggingface_hub（7.2、7.10、7.11）。
"""

import errno
import hashlib
import ipaddress
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

# config.py、process_tree.py 只导入标准库，在这里导入它们不会提前导入 huggingface_hub。
from llm_framework.config import CONFIG_KEYS, PROJECT_ROOT
from llm_framework.process_tree import (live_descendants, reap_zombie_children,
                                        set_child_subreaper, signal_pids)

# 7.10 列出的 8 个代理变量。测试用它在子进程的环境中设置代理变量。
PROXY_VARS = ("http_proxy", "https_proxy", "all_proxy", "no_proxy",
              "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY")

# 净化之前的原始环境变量，包括代理变量。集成测试用它启动真实的 start.sh（7.14）。
ORIGINAL_ENVIRON = dict(os.environ)

for _key in list(os.environ):
    # 代理变量：名称转为小写后等于 PROXY_VARS 中的一个小写名称。这也包括 urllib.request.getproxies()
    # 同样读取的大小写混合的写法（例如 Https_Proxy）。huggingface_hub 的 HTTP 客户端读取代理变量，
    # 不删除时，发往 HF_Hub 替身（127.0.0.1）的请求被发给代理（7.10）。
    if (_key in CONFIG_KEYS or _key.startswith("HF_")
            or _key.startswith("HUGGING_FACE_") or _key.lower() in PROXY_VARS):
        del os.environ[_key]

# 会话临时目录作为 HF_HOME。测试不读写用户真实的 Model_Cache（7.11）。
SESSION_HF_HOME = tempfile.mkdtemp(prefix="llm-framework-test-hf-home-")
os.environ["HF_HOME"] = SESSION_HF_HOME
# 与 downloader.ensure_model 在导入 huggingface_hub 之前设置的值相同。不设置时，
# 测试进程中的 huggingface_hub 会请求 https://huggingface.co/api/agent-harnesses（7.2）。
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"

# 净化之后的环境变量。child_env() 从它构造子进程的环境变量。
SANITIZED_ENVIRON = dict(os.environ)

PROTECTED_FILES = (PROJECT_ROOT / ".env", PROJECT_ROOT / "configs/.env.example")


def free_port() -> int:
    """绑定 ("127.0.0.1", 0) 取得一个空闲端口。从不返回 8000（7.10）。"""
    while True:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        if port != 8000:
            return port


def closed_port_url() -> str:
    """返回一个没有进程监听的本机地址，用于"无法连接"的情况。"""
    return f"http://127.0.0.1:{free_port()}"


def child_env(**overrides: str) -> dict[str, str]:
    """从净化后的环境构造子进程的环境变量。

    总是显式设置全部 8 个 Config_Item，所以子进程不会读到用户环境中的值（7.10）。
    HF_ENDPOINT 默认指向已关闭的端口，所以误发的请求不会离开本机（7.2）。
    """
    env = dict(SANITIZED_ENVIRON)
    for key in CONFIG_KEYS:
        env[key] = SANITIZED_ENVIRON.get(key, "")
    env["HF_ENDPOINT"] = closed_port_url()
    env.update(overrides)
    return env


def _is_loopback(host) -> bool:
    if not isinstance(host, str):
        return False
    try:
        return ipaddress.ip_address(host.split("%", 1)[0]).is_loopback
    except ValueError:
        return False


def _file_state(path: Path):
    if not path.exists():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def kill_process_tree(proc: subprocess.Popen, timeout_s: float = 5.0) -> None:
    """用 SIGKILL 结束 proc 和它的全部后代进程，并等待它们结束（7.12）。

    启动子进程的 fixture 在结束时调用。必须在 proc 结束之前取得后代进程：
    proc 结束后，它的后代进程被 pytest 进程收养，不再是 proc 的后代。
    """
    deadline = time.monotonic() + timeout_s
    pids = live_descendants(proc.pid)
    if proc.poll() is None:
        signal_pids(pids | {proc.pid}, signal.SIGKILL)
    proc.wait(timeout_s)
    # pytest 是子进程收养者，所以这些进程在结束之前一直是 pytest 的后代。
    while pids & live_descendants(os.getpid()) and time.monotonic() < deadline:
        signal_pids(pids, signal.SIGKILL)
        time.sleep(0.05)
    # 被 pytest 收养的进程结束后是 pytest 的僵尸子进程。只回收这些 PID，
    # 以免使其他 Popen 对象得不到真实的退出状态。
    for pid in pids:
        try:
            os.waitpid(pid, os.WNOHANG)
        except ChildProcessError:
            pass


def pytest_sessionstart(session):
    # 成为子进程收养者：测试启动的进程的后代即使脱离父进程，也仍是 pytest 的后代，
    # 会话结束时能被找到并结束（7.12）。
    set_child_subreaper()
    session.config._llm_protected_state = {
        path: _file_state(path) for path in PROTECTED_FILES}


def _finish_descendants(session) -> None:
    """结束剩余的后代进程；仍有存活进程时使会话失败（7.12）。"""
    me = os.getpid()
    leftover = live_descendants(me)
    if not leftover:
        return
    sys.stderr.write(
        "\n测试会话结束时仍有后代进程在运行，用 SIGKILL 结束：PID "
        + ", ".join(map(str, sorted(leftover))) + "\n")
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        signal_pids(live_descendants(me), signal.SIGKILL)
        reap_zombie_children(exclude=0)
        if not live_descendants(me):
            return
        time.sleep(0.05)
    survivors = live_descendants(me)
    sys.stderr.write(
        "\nSIGKILL 之后仍有后代进程在运行（7.12）：PID "
        + ", ".join(map(str, sorted(survivors))) + "\n")
    session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_sessionfinish(session, exitstatus):
    _finish_descendants(session)
    shutil.rmtree(SESSION_HF_HOME, ignore_errors=True)
    before = getattr(session.config, "_llm_protected_state", {})
    changed = [str(path) for path, state in before.items()
               if _file_state(path) != state]
    if changed:
        sys.stderr.write(
            "\n测试会话改变了以下文件的存在状态或内容（7.11）："
            + ", ".join(changed) + "\n")
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


@pytest.fixture(autouse=True)
def _network_guard(request, monkeypatch):
    """拒绝连接回环地址和 Unix socket 以外的目标（7.2）。

    被拒绝的连接抛出 ENETUNREACH，与没有外部网络时相同；
    同时记录下来，测试结束时使测试失败，即使被测代码捕获了这个错误。
    带 integration 标记的测试需要真实网络，不启用这个守卫。
    """
    if request.node.get_closest_marker("integration"):
        yield
        return
    violations = []
    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex

    def check(sock, address):
        if sock.family == socket.AF_UNIX:
            return
        if (sock.family in (socket.AF_INET, socket.AF_INET6)
                and isinstance(address, tuple) and _is_loopback(address[0])):
            return
        violations.append(address)
        raise OSError(errno.ENETUNREACH,
                      f"测试中禁止连接回环地址以外的目标：{address!r}")

    def guarded_connect(sock, address):
        check(sock, address)
        return original_connect(sock, address)

    def guarded_connect_ex(sock, address):
        check(sock, address)
        return original_connect_ex(sock, address)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", guarded_connect_ex)
    yield
    if violations:
        pytest.fail(f"测试尝试连接回环地址以外的目标：{violations!r}")
