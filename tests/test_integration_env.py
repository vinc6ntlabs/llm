"""集成测试的环境变量和 README 示例的代理设置（需求 7.14、6.13、6.11）。

普通测试，不需要 GPU、外网和真实模型。它们检查 tests/test_integration.py 中的 _start_script_env、
_example_env 和 _check_service。集成测试只在 `pytest -m integration` 时运行，所以这些函数的错误
要在普通的 `pytest` 中发现（设计 Testing Strategy「代理变量」）。
"""

import os
from types import SimpleNamespace

from tests import test_integration
from tests.conftest import PROXY_VARS, closed_port_url
from tests.support import fake_backend_server

# 运行 README 示例和流式请求的时限（秒）。只在测试失败时才会等这么久。
LIMIT_S = 30.0


def test_integration_environments_keep_proxy_settings():
    """验证 7.14：输入设置了部分代理变量的环境（no_proxy=corp.example、HTTPS_PROXY，没有 NO_PROXY）时，
    _start_script_env 的结果中每个代理变量的有无和值都与输入相同；_example_env 的结果中
    no_proxy 为 corp.example,127.0.0.1,::1,localhost，NO_PROXY 为 127.0.0.1,::1,localhost，
    其他变量与输入相同。两个函数都不改变输入。

    start.sh 安装依赖、Framework 下载模型时要使用用户的代理：改动或追加代理变量会使需要代理的
    机器上的集成测试失败，或者使集成测试不能发现 Framework 在这些机器上的问题。README 示例的请求
    发往本机，要绕过代理，并且不能丢掉用户原有的 no_proxy 设置。
    """
    environ = {"PATH": "/usr/bin:/bin", "no_proxy": "corp.example",
               "HTTPS_PROXY": "http://proxy.example:3128"}
    before = dict(environ)

    assert test_integration._start_script_env(environ, "vllm") == {
        **environ, "BACKEND": "vllm",
        "MODEL_ID": test_integration._env_example_value("MODEL_ID"),
        "BACKEND_ARGS": test_integration._env_example_value("BACKEND_ARGS")}
    assert test_integration._example_env(environ) == {
        **environ, "no_proxy": "corp.example,127.0.0.1,::1,localhost",
        "NO_PROXY": "127.0.0.1,::1,localhost"}
    assert environ == before


def test_readme_examples_bypass_proxy(monkeypatch):
    """验证 7.14、6.13、6.11：除 no_proxy、NO_PROXY 以外的 6 个代理变量都指向已关闭的本机端口时，
    _check_service 对 Fake_Backend 运行 README 的 curl 示例和 Python 示例，并发送流式请求，
    三种请求都得到回复，没有经过代理。

    这是集成测试中发送这三种请求的同一段代码。如果去掉 _example_env 或流式请求的 trust_env=False，
    在设置了代理变量的机器上集成测试会因为连接代理失败；集成测试要 GPU 和真实模型，这个测试在
    普通的 `pytest` 中就能发现这种错误。它也确认 README 要求用户做的事（把 127.0.0.1、::1 和
    localhost 加进 no_proxy 和 NO_PROXY）能使两个示例不经过代理。测试进程和示例子进程的环境中都有
    这 6 个变量，所以三种请求都要绕过代理才能成功。
    """
    server = fake_backend_server.start_in_thread()
    try:
        proxy = closed_port_url()
        for name in PROXY_VARS:
            if name.lower() != "no_proxy":
                monkeypatch.setenv(name, proxy)
        monkeypatch.setattr(test_integration, "ORIGINAL_ENVIRON", dict(os.environ))
        run = SimpleNamespace(backend="fake", remaining=lambda: LIMIT_S)
        test_integration._check_service(run, f"http://127.0.0.1:{server.server_address[1]}/v1")
    finally:
        server.shutdown()
        server.server_close()
