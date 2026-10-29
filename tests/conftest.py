"""Test_Suite 的公用设置：环境净化、网络守卫、Env_File 保护和公用函数。

本模块在被导入时净化环境变量。pytest 在导入任何测试模块之前导入 conftest，
所以这一步早于任何测试模块导入 huggingface_hub（7.2、7.10、7.11）。
"""

import errno
import hashlib
import ipaddress
import os
import shutil
import socket
import sys
import tempfile
from pathlib import Path

import pytest

# config.py 只导入标准库，在这里导入它不会提前导入 huggingface_hub。
from llm_framework.config import CONFIG_KEYS, PROJECT_ROOT

# 净化之前的原始环境变量。任务 20.1 的集成测试用它启动真实的 start.sh。
ORIGINAL_ENVIRON = dict(os.environ)

for _key in list(os.environ):
    if (_key in CONFIG_KEYS or _key.startswith("HF_")
            or _key.startswith("HUGGING_FACE_")):
        del os.environ[_key]

# 会话临时目录作为 HF_HOME。测试不读写用户真实的 Model_Cache（7.11）。
SESSION_HF_HOME = tempfile.mkdtemp(prefix="llm-framework-test-hf-home-")
os.environ["HF_HOME"] = SESSION_HF_HOME
# 与 downloader.ensure_model 在导入 huggingface_hub 之前设置的值相同。不设置时，
# 测试进程中的 huggingface_hub 会请求 https://huggingface.co/api/agent-harnesses（7.2）。
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"

# 净化之后的环境变量。child_env() 从它构造子进程的环境变量。
SANITIZED_ENVIRON = dict(os.environ)

PROTECTED_FILES = (PROJECT_ROOT / ".env", PROJECT_ROOT / ".env.example")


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


def pytest_sessionstart(session):
    session.config._llm_protected_state = {
        path: _file_state(path) for path in PROTECTED_FILES}


def pytest_sessionfinish(session, exitstatus):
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
