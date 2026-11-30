"""Framework 入口：启动编排和信号处理（设计 Components and Interfaces 第 8 节）。

第 2 至 6 步不访问网络，所以配置、适配器、BACKEND_ARGS 和监听地址的错误一定出现在
Model_Downloader 访问 HF_Hub 之前（3.3、3.10、4.7）。
"""

import os
import signal
import sys
import threading
from pathlib import Path

from llm_framework import redact
from llm_framework.backends.base import BackendArgsError, split_backend_args
from llm_framework.config import (CONFIG_KEYS, PROJECT_ROOT, ConfigError,
                                  format_effective_config, load_config)
from llm_framework.downloader import DownloadError, ensure_model
from llm_framework.process_tree import set_child_subreaper
from llm_framework.registry import DEFAULT_REGISTRY, AdapterRegistry, UnknownBackendError
from llm_framework.service import Service, ServiceBindError, format_api_base_url
from llm_framework.supervisor import (StopFlag, Supervisor, Timeouts, backend_env,
                                      free_internal_port)

_PREFIX = "[llm-framework] "
_POLL_S = 0.1


def _emit(stream, message: str) -> None:
    # 一条消息作为一个字符串写出并立即 flush（脱敏按每次 write 处理，1.15）。
    stream.write(message + "\n")
    stream.flush()


def _download(cfg, stop: StopFlag):
    """在线程中运行 ensure_model，主线程每 0.1 秒检查信号。

    收到信号时刷新输出流后 os._exit(0)：下载线程可能正阻塞在网络或 Rust 代码中，
    不能等它结束（2.14、4.9）。已完整下载的文件在 Model_Cache 中保留。
    """
    outcome = {}

    def target():
        try:
            outcome["model_dir"] = ensure_model(cfg)
        except BaseException as exc:
            outcome["error"] = exc

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    while thread.is_alive():
        if stop.is_set():
            sys.stdout.flush()
            sys.stderr.flush()
            os._exit(0)
        thread.join(_POLL_S)
    if "error" in outcome:
        raise outcome["error"]
    return outcome["model_dir"]


def main(env_file: Path = PROJECT_ROOT / ".env",
         timeouts: Timeouts = Timeouts(),
         registry: AdapterRegistry = DEFAULT_REGISTRY) -> int:
    """运行 Framework，返回退出码：出错时为 1，因 SIGINT 或 SIGTERM 结束时为 0。"""
    # 1. 信号处理函数只记录信号；成为子进程收养者，Backend 的子进程脱离进程组后仍能被找到（4.11）。
    stop = StopFlag()
    signal.signal(signal.SIGINT, stop.handle)
    signal.signal(signal.SIGTERM, stop.handle)
    if signal.getsignal(signal.SIGHUP) != signal.SIG_IGN:
        signal.signal(signal.SIGHUP, stop.handle)
    set_child_subreaper()

    # 2. 读取并校验配置（1.8 至 1.19）。错误信息不含 HF_TOKEN 的值。
    try:
        cfg = load_config(env_file, os.environ)
    except ConfigError as exc:
        _emit(sys.stderr, str(exc))
        return 1
    if stop.is_set():
        return 0

    # 3. 先安装脱敏包装流，再输出生效配置（1.14、1.15）。
    redact.install(cfg.hf_token, [cfg.values[key] for key in CONFIG_KEYS if key != "HF_TOKEN"])
    _emit(sys.stdout, f"{_PREFIX}生效配置：")
    for line in format_effective_config(cfg):
        _emit(sys.stdout, line)
    if stop.is_set():
        return 0

    # 4. 选择 Backend_Adapter（3.2、3.3）。
    try:
        adapter = registry.get(cfg.backend)
    except UnknownBackendError as exc:
        _emit(sys.stderr, str(exc))
        return 1
    if stop.is_set():
        return 0

    # 5. 拆分 BACKEND_ARGS（3.5、3.10）。
    try:
        backend_args = split_backend_args(cfg.backend_args)
    except BackendArgsError as exc:
        _emit(sys.stderr, str(exc))
        return 1
    if stop.is_set():
        return 0

    # 6. 绑定 HOST:PORT 并一直持有监听 socket（4.7）。
    try:
        service = Service(cfg.host, cfg.port_number, cfg.model_id)
    except ServiceBindError as exc:
        _emit(sys.stderr, str(exc))
        return 1
    if stop.is_set():
        service.stop()
        return 0

    # 7. 下载模型（2.1 至 2.15）。
    try:
        model_dir = _download(cfg, stop)
    except DownloadError as exc:
        _emit(sys.stderr, str(exc))
        service.stop()
        return 1

    # 8. 启动 Backend_Process，Ready 后开始接收请求，运行到 Backend 退出或收到信号。
    internal_port = free_internal_port()
    try:
        spec = adapter.launch_spec(model_dir, cfg.model_id, internal_port, backend_args)
    except BackendArgsError as exc:
        _emit(sys.stderr, str(exc))
        service.stop()
        return 1
    api_base_url = format_api_base_url(cfg.host, cfg.port_number)
    supervisor = Supervisor(spec, backend_env(os.environ, cfg.hf_home), timeouts, internal_port)
    return supervisor.run(service, stop, cfg.model_id, api_base_url)
