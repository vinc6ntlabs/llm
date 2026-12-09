"""Supervisor：启动 Backend_Process、检测 Ready、停止进程树（需求 3.4、3.14、4.5、4.6、4.8 至 4.11）。

主线程每 0.1 秒轮询：信号标志、Backend_Process 是否退出、Ready 标志，并回收被收养的进程。
Ready 检测在一个线程中运行，所以网络等待不会推迟信号处理。
"""

import errno
import http.client
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from typing import Mapping

from llm_framework.backends.base import LaunchSpec
from llm_framework.config import PROJECT_ROOT
from llm_framework.process_tree import live_descendants, reap_zombie_children, signal_pids
from llm_framework.service import Service

_PREFIX = "[llm-framework] "
_POLL_S = 0.1
_HEALTH_INTERVAL_S = 0.5
_HEALTH_TIMEOUT_S = 2.0


@dataclass(frozen=True)
class Timeouts:
    stop_grace_s: float = 20.0      # 4.9、4.10
    exit_deadline_s: float = 30.0   # 4.8、4.9


class StopFlag:
    """记录收到的第一个停止信号。

    handle() 是信号处理函数：只记录信号编号和 time.monotonic()，不用锁，
    所以不会在处理函数中死锁。停止流程的时间从 received_at 开始计算（4.9）。
    """

    def __init__(self):
        self.signum: int | None = None
        self.received_at: float | None = None

    def handle(self, signum, frame) -> None:
        if self.signum is None:
            # 先写时间：读到 signum 的线程一定也能读到 received_at。
            self.received_at = time.monotonic()
            self.signum = signum

    def is_set(self) -> bool:
        return self.signum is not None


def free_internal_port() -> int:
    """绑定 ("127.0.0.1", 0) 取得一个空闲端口后关闭，作为 Backend 的内部端口。

    端口在关闭之后被其他进程占用时，Backend 启动失败，由 4.8 的流程报告。
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def backend_env(environ: Mapping[str, str], hf_home: str) -> dict[str, str]:
    """Backend_Process 的环境变量（Data Models「Backend_Process 的环境变量」）。

    HF_HUB_OFFLINE=1：Backend 运行期间不访问 HF_Hub（3.4）。PYTHONUNBUFFERED=1：
    输出写到管道时也逐行出现（4.6）。不传 token：Backend 只读本地文件（决定 7）。
    VLLM_NO_USAGE_STATS=1、DO_NOT_TRACK=1：关闭 vLLM 的使用统计（3.14）。vLLM 默认向
    https://stats.vllm.ai 发送使用统计，HF_HUB_OFFLINE=1 不能关闭它；Backend 要离线运行。
    这两个值总是覆盖 environ 中的同名变量（包括没有设置、为空和为 0 的情况）。
    不修改 VLLM_DO_NOT_TRACK：它为 0 时 vLLM 不读取 DO_NOT_TRACK，但 VLLM_NO_USAGE_STATS=1
    仍关闭统计。
    """
    env = dict(environ)
    env.pop("HF_TOKEN", None)
    env.pop("HUGGING_FACE_HUB_TOKEN", None)
    env["HF_HUB_OFFLINE"] = "1"
    env["PYTHONUNBUFFERED"] = "1"
    env["VLLM_NO_USAGE_STATS"] = "1"
    env["DO_NOT_TRACK"] = "1"
    env["LLM_FRAMEWORK_PROJECT_ROOT"] = str(PROJECT_ROOT)
    # 与 downloader.ensure_model 相同：去掉两端空白；为空时删除，避免 Backend 得到相对路径。
    if hf_home.strip():
        env["HF_HOME"] = hf_home.strip()
    else:
        env.pop("HF_HOME", None)
    return env


def _emit(stream, message: str) -> None:
    # 一条消息作为一个字符串写出并立即 flush（脱敏按每次 write 处理，1.15）。
    try:
        stream.write(message + "\n")
        stream.flush()
    except OSError as exc:
        if exc.errno not in (errno.EIO, errno.EPIPE):
            return
        # 终端挂断后，防止 Python 退出时再次向已关闭的终端刷新日志。
        with open(os.devnull, "wb") as sink:
            os.dup2(sink.fileno(), stream.fileno())


def _exit_status(returncode: int) -> str:
    if returncode >= 0:
        return f"退出码 {returncode}"
    try:
        return signal.Signals(-returncode).name
    except ValueError:
        return f"信号 {-returncode}"


class Supervisor:
    def __init__(self, spec: LaunchSpec, env: Mapping[str, str], timeouts: Timeouts,
                 internal_port: int):
        """internal_port 是传给 adapter.launch_spec() 的同一个端口（设计的签名没有这个参数）。

        env 是 Backend_Process 的完整环境变量（见 backend_env）。
        """
        self.spec = spec
        self.env = dict(env)
        self.timeouts = timeouts
        self.internal_port = internal_port
        self._ready = threading.Event()
        self._finished = threading.Event()
        self._proc: subprocess.Popen | None = None

    def run(self, service: Service, stop: StopFlag, model_id: str, api_base_url: str) -> int:
        """启动 Backend_Process 并运行到它退出或收到信号。返回 Framework 的退出码。"""
        try:
            # 新会话：终端的 Ctrl+C 只发给 Framework，由 Framework 按 4.9 的顺序停止 Backend。
            # 不重定向 stdout、stderr：Backend 直接继承 Framework 的文件描述符（4.6）。
            self._proc = subprocess.Popen(self.spec.argv, env=self.env,
                                          stdin=subprocess.DEVNULL, start_new_session=True)
        except FileNotFoundError:
            _emit(sys.stderr, f"{_PREFIX}错误：找不到 Backend 的可执行文件：{self.spec.argv[0]}。"
                              "请运行 ./start.sh 安装所选 Backend 的依赖。")
            service.stop()
            return 1
        threading.Thread(target=self._check_ready, daemon=True).start()
        started = False
        while True:
            if stop.is_set():
                _emit(sys.stdout, f"{_PREFIX}收到 {signal.Signals(stop.signum).name}，"
                                  "正在停止 Backend_Process。")
                return self._shutdown(service, stop.received_at, 0)
            returncode = self._proc.poll()
            if returncode is not None:
                found_at = time.monotonic()
                _emit(sys.stderr, f"{_PREFIX}错误：Backend_Process 已退出"
                                  f"（{_exit_status(returncode)}）。")
                return self._shutdown(service, found_at, 1)
            if not started and self._ready.is_set():
                service.start(self.internal_port, self.spec.upstream_model)
                _emit(sys.stdout, f"{_PREFIX}Service 已就绪：API_Base_URL={api_base_url}，"
                                  f"模型名称={model_id}")
                started = True
            reap_zombie_children(exclude=self._proc.pid)
            time.sleep(_POLL_S)

    def _check_ready(self) -> None:
        """每 0.5 秒请求一次 health_path，单次超时 2 秒；返回 200 时设置 Ready 标志（4.5）。"""
        while not self._finished.is_set():
            conn = http.client.HTTPConnection("127.0.0.1", self.internal_port,
                                              timeout=_HEALTH_TIMEOUT_S)
            try:
                conn.request("GET", self.spec.health_path)
                response = conn.getresponse()
                # 读完回复体再关闭连接。否则内核发送 RST，Backend 会记录连接被重置的错误。
                response.read()
                if response.status == 200:
                    self._ready.set()
                    return
            except (OSError, http.client.HTTPException):
                pass
            finally:
                conn.close()
            self._finished.wait(_HEALTH_INTERVAL_S)

    def _shutdown(self, service: Service, started_at: float, code: int) -> int:
        """停止流程（4.9 至 4.11）。时间从收到信号或发现 Backend_Process 退出时开始计算。"""
        self._finished.set()
        me = os.getpid()
        grace_end = started_at + self.timeouts.stop_grace_s
        deadline = started_at + self.timeouts.exit_deadline_s
        # 1. 停止请求：Backend_Process 还在运行时向它发送 SIGTERM。Backend_Process
        #    已经退出时，向被收养的剩余进程发送 SIGTERM（它们的父进程已不能停止它们）。
        if self._proc.poll() is None:
            self._proc.send_signal(signal.SIGTERM)
        else:
            signal_pids(live_descendants(me), signal.SIGTERM)
        # 2. 等待进程树自行结束，最长到 stop_grace_s。
        while self._remaining() and time.monotonic() < grace_end:
            time.sleep(_POLL_S)
        # 3、4. 对剩余进程发送 SIGKILL，等待它们结束，最长到 exit_deadline_s。
        remaining = self._remaining()
        if remaining:
            _emit(sys.stderr, f"{_PREFIX}警告：进程在 {self.timeouts.stop_grace_s:g} 秒内"
                              "没有结束，发送 SIGKILL：PID "
                              + ", ".join(map(str, sorted(remaining))))
        while remaining and time.monotonic() < deadline:
            signal_pids(remaining, signal.SIGKILL)
            time.sleep(_POLL_S)
            remaining = self._remaining()
        if remaining:
            # D 状态的进程在 SIGKILL 之后也可能不会及时结束（设计"发现的需求问题"第 10 条）。
            _emit(sys.stderr, f"{_PREFIX}警告：以下进程在 SIGKILL 之后仍在运行：PID "
                              + ", ".join(map(str, sorted(remaining))))
        # 5. 停止 Service。
        service.stop()
        return code

    def _remaining(self) -> set[int]:
        """回收已结束的进程，返回仍在运行的后代进程。"""
        self._proc.poll()
        reap_zombie_children(exclude=self._proc.pid)
        return live_descendants(os.getpid())
