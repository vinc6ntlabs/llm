"""Framework 的端到端测试（需求 7.4，以及 1.10、1.11、1.14、1.15、1.18、1.19、2.1、2.9、2.10、2.14、
3.3 至 3.5、3.7 至 3.10、3.14、4.1、4.4 至 4.11、6.12、6.14）。

每个测试在子进程中运行 tests/support/run_framework.py：它登记 Fake 适配器（fake、fake-alt），
再调用生产代码的 app.main()，停止流程的时间缩短为 stop_grace_s=1、exit_deadline_s=3。
HF_Hub 用本进程线程中的替身（tests/support/fake_hub.py）。Env_File 是临时文件，
Config_Item 用子进程的环境变量设置（child_env），端口用 free_port() 取得，从不使用 8000（7.10）。
等待一律用轮询和超时，不用固定的长 sleep（7.3）。
"""

import errno
import importlib.util
import inspect
import json
import os
import re
import shlex
import signal
import socket
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import openai
import pytest

from llm_framework import app
from llm_framework.config import PROJECT_ROOT
from llm_framework.downloader import write_complete_copy
from llm_framework.process_tree import live_descendants
from llm_framework.supervisor import Timeouts
from tests.conftest import PROXY_VARS, child_env, closed_port_url, free_port, kill_process_tree
from tests.support.fake_backend import ALT_REPLY
from tests.support.fake_backend_server import REPLY
from tests.support.fake_hub import FakeHub

RUNNER = PROJECT_ROOT / "tests" / "support" / "run_framework.py"
# 与 run_framework.py 传给 app.main() 的值相同。
STOP_GRACE_S = 1.0
EXIT_DEADLINE_S = 3.0
# 等待某一行输出或进程退出的最长时间。只在测试失败时才会等这么久。
WAIT_S = 15.0
# Framework 退出后等待剩余输出的最长时间。遗留的进程仍持有输出管道时，读取线程不会结束。
DRAIN_S = 2.0

MODEL_ID = "Org/Tiny-Model"
SHA = "a" * 40
# Download_Set 的顺序与替身返回的文件列表相同：先 config.json，后 model.safetensors。
FILES = {"config.json": b'{"model_type": "fake"}', "model.safetensors": b"W" * 32}
# 符合 1.15 的 token：长度不少于 20，只含英文字母、数字和下划线。
TOKEN = "hf_" + "ZyXwVuTsRqPoNmLkJiHg0123456789"
MESSAGES = [{"role": "user", "content": "hello"}]
READY_RE = r"Service 已就绪：API_Base_URL=(\S+?)，模型名称=(.*)$"


class Framework:
    """一个 run_framework.py 子进程。另有两个线程逐行读取它的 stdout 和 stderr，
    并记录每一行到达的 time.monotonic()（4.5、4.6、1.14 的时间检查）。"""

    def __init__(self, env_file: Path, config: dict[str, str]):
        self.config = config
        self.proc = subprocess.Popen(
            [sys.executable, str(RUNNER), str(env_file)], env=child_env(**config),
            cwd=env_file.parent, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
        self.lines: list[tuple[float, str, str]] = []
        self._cond = threading.Condition()
        self._readers = [threading.Thread(target=self._read, args=(stream, name), daemon=True)
                         for stream, name in ((self.proc.stdout, "stdout"),
                                              (self.proc.stderr, "stderr"))]
        for reader in self._readers:
            reader.start()

    @property
    def port(self) -> int:
        return int(self.config["PORT"])

    def _read(self, stream, name: str) -> None:
        for line in iter(stream.readline, ""):
            with self._cond:
                self.lines.append((time.monotonic(), name, line.rstrip("\n")))
                self._cond.notify_all()

    def text(self, name: str | None = None) -> str:
        with self._cond:
            return "\n".join(line for _, stream, line in self.lines
                             if name is None or stream == name)

    def wait_line(self, pattern: str, name: str | None = None):
        """等到某一行匹配 pattern，返回 (到达时间, re.Match)。"""
        regex = re.compile(pattern)
        deadline = time.monotonic() + WAIT_S
        with self._cond:
            while True:
                for arrived, stream, line in self.lines:
                    match = regex.search(line)
                    if match and (name is None or stream == name):
                        return arrived, match
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not any(r.is_alive() for r in self._readers):
                    pytest.fail(f"没有等到匹配 {pattern!r} 的输出。输出：\n"
                                + "\n".join(line for _, _, line in self.lines))
                self._cond.wait(min(remaining, 0.1))

    def wait_ready(self) -> tuple[float, str]:
        """等到 Ready 行，返回 (到达时间, API_Base_URL)。"""
        arrived, match = self.wait_line(READY_RE, "stdout")
        assert match.group(2) == self.config["MODEL_ID"]
        return arrived, match.group(1)

    def send(self, sig: int) -> float:
        sent = time.monotonic()
        self.proc.send_signal(sig)
        return sent

    def wait_exit(self) -> tuple[int, float]:
        """等到进程退出，返回 (退出码, 退出时间)，然后读完剩余输出。"""
        code = self.proc.wait(WAIT_S)
        exited = time.monotonic()
        for reader in self._readers:
            reader.join(DRAIN_S)
        return code, exited

    def close(self) -> None:
        kill_process_tree(self.proc)
        for reader in self._readers:
            reader.join(DRAIN_S)
        # 读取线程还在读时关闭管道会阻塞（文件对象的锁）。这时有遗留的进程持有管道，
        # 它们由 conftest 的会话结束钩子结束（7.12），测试已经因为别的检查失败。
        if not any(reader.is_alive() for reader in self._readers):
            self.proc.stdout.close()
            self.proc.stderr.close()


@pytest.fixture(scope="module")
def hub_server():
    server = FakeHub().start()
    yield server
    server.stop()


@pytest.fixture
def hub(hub_server):
    hub_server.reset()
    hub_server.add_repo(MODEL_ID, SHA, FILES)
    yield hub_server
    hub_server.reset()


@pytest.fixture
def start_framework(tmp_path, hub):
    """启动 Framework 的函数。关键字参数覆盖 Config_Item 或其他环境变量；
    env_text 不为 None 时写入临时 Env_File。测试结束时结束每个 Framework 的整个进程树（7.12）。"""
    started: list[Framework] = []

    def start(env_text: str | None = None, **config: str) -> Framework:
        env_file = tmp_path / f"run{len(started)}.env"
        if env_text is not None:
            env_file.write_text(env_text, encoding="utf-8")
        values = {"HF_ENDPOINT": hub.url, "HF_HOME": str(tmp_path / "hf"),
                  "MODEL_ID": MODEL_ID, "BACKEND": "fake", "HOST": "127.0.0.1",
                  "PORT": str(free_port())}
        values.update(config)
        framework = Framework(env_file, values)
        started.append(framework)
        return framework

    yield start
    for framework in started:
        framework.close()


def _snapshot(tmp_path: Path) -> Path:
    return (tmp_path / "hf").resolve() / "hub" / "models--Org--Tiny-Model" / "snapshots" / SHA


def _record_args(path: Path) -> str:
    return f"--record {shlex.quote(str(path))}"


def _read_record(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _backend_pids(record: dict) -> set[int]:
    """Fake_Backend 进程和它启动的全部进程的 PID。"""
    return {record["pid"], *record["child_pids"]}


def _assert_all_ended(pids: set[int]) -> None:
    # pytest 是子进程收养者：Framework 没有结束的进程会成为 pytest 的后代，仍能被找到。
    assert not pids & live_descendants(os.getpid())


@contextmanager
def openai_client(base_url: str):
    # trust_env=False：用户环境中的代理设置不能把回环请求转到别的主机（7.10）。
    client = openai.OpenAI(base_url=base_url, api_key="unused", max_retries=0, timeout=10,
                           http_client=openai.DefaultHttpx2Client(trust_env=False))
    with client:
        yield client


def _chat(client) -> str:
    reply = client.chat.completions.create(model=MODEL_ID, messages=MESSAGES)
    return reply.choices[0].message.content


def _assert_refused(host: str, port: int) -> None:
    with pytest.raises(ConnectionRefusedError):
        socket.create_connection((host, port), timeout=5).close()


def _assert_failed_before_download(framework: Framework, hub, *expected: str) -> str:
    """Framework 以 1 退出，输出含 expected 中的每一项，替身没有收到任何请求。"""
    code, _ = framework.wait_exit()
    output = framework.text()
    assert code == 1, output
    for text in expected:
        assert text in output
    assert hub.requests == []
    assert "Service 已就绪" not in output
    return output


# ---------------------------------------------------------------- 7.4 主流程


def test_main_flow_with_fake_backend(start_framework, hub, tmp_path):
    """验证 7.4、2.1、3.2、3.8、4.1、4.2、4.3、4.4、4.9、4.11：BACKEND=fake 时 Framework 下载模型、
    启动 Fake_Backend 并进入 Ready；GET /v1/models 含 MODEL_ID；POST /v1/chat/completions 得到
    Fake_Backend 的固定回复；HOST=127.0.0.1 时发往 ::1 的连接被拒绝；SIGTERM 后以 0 退出，
    Fake_Backend 启动的进程都已结束。

    这是用户每天走的完整路径：只有各组件连在一起时都正确，./start.sh 之后才能用 OpenAI
    客户端调用模型，停止时也不会遗留占用 GPU 显存和端口的进程。
    """
    record = tmp_path / "record.json"
    framework = start_framework(BACKEND_ARGS=_record_args(record))
    _, base_url = framework.wait_ready()
    assert base_url == f"http://127.0.0.1:{framework.port}/v1"
    for name, content in FILES.items():
        assert (_snapshot(tmp_path) / name).read_bytes() == content
    with openai_client(base_url) as client:
        assert [model.id for model in client.models.list()] == [MODEL_ID]
        assert _chat(client) == REPLY
    _assert_refused("::1", framework.port)
    pids = _backend_pids(_read_record(record))
    assert pids <= live_descendants(framework.proc.pid)

    framework.send(signal.SIGTERM)
    code, _ = framework.wait_exit()
    assert code == 0, framework.text()
    _assert_all_ended(pids)


# ---------------------------------------------------------------- 启动前检查和输出


@pytest.mark.parametrize("config, expected", [
    ({"MODEL_ID": "", "BACKEND": "  "}, ["MODEL_ID 为空", "BACKEND 为空"]),
    ({"PORT": "70000"}, ["PORT 的值无效：70000"]),
    ({"HOST": "localhost"}, ["HOST 的值无效：localhost"]),
], ids=["empty-names", "invalid-port", "invalid-host"])
def test_invalid_config_exits_before_download(start_framework, hub, config, expected):
    """验证 1.10、1.11、1.19：MODEL_ID、BACKEND 为空，PORT 或 HOST 无效时，Framework 以退出码 1
    结束，输出每个为空的名称或无效的值，并且不访问 HF_Hub。

    这些错误要在下载之前报告，并指出是哪一项，用户才能直接改 .env，不用等下载或读源代码。
    """
    _assert_failed_before_download(start_framework(**config), hub, *expected)


def test_invalid_env_line_reports_line_number_only(start_framework, hub):
    """验证 1.18：Env_File 中有无效行时，Framework 以退出码 1 结束，输出行号，不输出该行的内容。

    无效行可能是写错格式的 HF_TOKEN；输出行内容会把 token 留在终端和日志中。
    """
    framework = start_framework(env_text="# 注释\nMODEL_ID=x\nsecret-content-123 no equals\n")
    output = _assert_failed_before_download(framework, hub, "第 3 行")
    assert "secret-content-123" not in output


def test_unknown_backend_lists_registered_names(start_framework, hub):
    """验证 3.3、3.8：BACKEND 未登记时 Framework 以退出码 1 结束，输出 BACKEND 的值和全部已登记的
    名称（包括测试登记的 fake、fake-alt），并且替身没有收到任何请求。

    用户拼错 BACKEND 时，名称列表告诉他可以填什么；在下载之前失败，不浪费下载时间和流量。
    """
    _assert_failed_before_download(start_framework(BACKEND="vLLM"), hub, "vLLM",
                                   "basalt, fake, fake-alt, llama, muse, transformers, vllm")


def test_unsplittable_backend_args_exits_before_download(start_framework, hub):
    """验证 3.10：BACKEND_ARGS 的引号没有闭合时，Framework 以退出码 1 结束，输出 BACKEND_ARGS 的值
    和原因，并且替身没有收到任何请求。

    参数错误要在下载之前报告；否则用户要等下载完成后才看到 Backend 启动失败。
    """
    _assert_failed_before_download(start_framework(BACKEND_ARGS='--max-model-len "4096'), hub,
                                   '--max-model-len "4096', "No closing quotation")


def test_port_in_use_exits_before_download(start_framework, hub):
    """验证 4.7：PORT 已被其他进程占用时，Framework 以退出码 1 结束，输出 HOST、PORT 的值和原因，
    并且替身没有收到任何请求。

    端口被占用是最常见的启动错误；在下载之前报告，用户能立即改 PORT 或结束占用端口的进程。
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as occupier:
        occupier.bind(("127.0.0.1", 0))
        occupier.listen()
        port = occupier.getsockname()[1]
        framework = start_framework(PORT=str(port))
        _assert_failed_before_download(framework, hub, "HOST=127.0.0.1", f"PORT={port}",
                                       os.strerror(errno.EADDRINUSE))


def test_address_not_on_host_exits_before_download(start_framework, hub):
    """验证 4.7：本机没有 HOST 指定的地址（192.0.2.1 是文档专用地址）时，Framework 以退出码 1
    结束，输出 HOST、PORT 的值和原因，并且替身没有收到任何请求。

    HOST 写成另一台机器的地址时，用户要看到"地址不可用"，而不是在下载之后才失败。
    """
    framework = start_framework(HOST="192.0.2.1")
    _assert_failed_before_download(framework, hub, "HOST=192.0.2.1", f"PORT={framework.port}",
                                   os.strerror(errno.EADDRNOTAVAIL))


def test_effective_config_printed_before_first_hub_request(start_framework, hub, tmp_path):
    """验证 1.14：8 行 KEY=VALUE 生效配置在替身收到第一个请求之前已经输出；HF_TOKEN 显示为 ***，
    HOST 为空时显示默认值 127.0.0.1。

    用户在下载开始前就能确认 Framework 实际使用的配置（例如环境变量覆盖了 .env 的值），
    下载很久之后才发现用错了模型或端口代价很大。
    """
    hub.status = 404   # 第一个请求之后就结束
    framework = start_framework(HF_TOKEN=TOKEN, HOST="", BACKEND_ARGS="--max-model-len 64")
    code, _ = framework.wait_exit()
    assert code == 1
    expected = ["HF_TOKEN=***", f"HF_ENDPOINT={hub.url}", f"HF_HOME={tmp_path / 'hf'}",
                f"MODEL_ID={MODEL_ID}", "BACKEND=fake", "BACKEND_ARGS=--max-model-len 64",
                "HOST=127.0.0.1", f"PORT={framework.port}"]
    stdout = [(arrived, line) for arrived, stream, line in framework.lines if stream == "stdout"]
    texts = [line for _, line in stdout]
    start = texts.index(expected[0])
    assert texts[start:start + 8] == expected
    assert hub.request_times
    assert stdout[start + 7][0] < hub.request_times[0]


def test_token_never_printed(start_framework, hub):
    """验证 1.15：替身在 500 错误中回显请求的 authorization 头时，Framework 的 stdout 和 stderr
    中没有 HF_TOKEN，回显的位置被换成 ***。

    第三方库的错误信息会带上服务器返回的内容；终端输出常被复制到 issue 或日志中，
    token 泄露后别人可以用它访问用户的 Hugging Face 账号。
    """
    hub.status = 500
    hub.echo_authorization = True
    framework = start_framework(HF_TOKEN=TOKEN)
    code, _ = framework.wait_exit()
    output = framework.text()
    assert code == 1
    assert "authorization=Bearer ***" in output
    assert TOKEN not in output


def test_download_not_found_exits_with_1(start_framework, hub):
    """验证 2.9：HF_Hub 上没有 MODEL_ID 对应的仓库（404）时，Framework 以退出码 1 结束，
    输出找不到模型仓库和 MODEL_ID，不启动 Backend。

    下载失败时继续启动 Backend 只会得到另一条更难懂的错误；退出码 1 让脚本和用户都知道启动失败。
    """
    framework = start_framework(MODEL_ID="Org/Missing-Model")
    code, _ = framework.wait_exit()
    output = framework.text()
    assert code == 1
    assert "找不到模型仓库：Org/Missing-Model" in output
    assert "Service 已就绪" not in output


# ---------------------------------------------------------------- Backend 启动和运行


def test_backend_gets_local_files_and_raw_args(start_framework, hub, tmp_path):
    """验证 3.4、3.5、3.14、4.6、6.14：Fake_Backend 的 argv 含本地 snapshot 目录和原样的 BACKEND_ARGS
    （$HOME、*、$(date) 不展开）；环境变量有 HF_HUB_OFFLINE=1，没有 HF_TOKEN 和
    HUGGING_FACE_HUB_TOKEN；Framework 启动时 VLLM_NO_USAGE_STATS、DO_NOT_TRACK 和
    HF_HUB_DISABLE_TELEMETRY 都为 0，Fake_Backend 得到的这三个值都是 1；Ready 之后不再访问 HF_Hub；
    Fake_Backend 写到 stdout、stderr 的行在 1 秒内出现在 Framework 的同一个输出流中。

    Backend 只读本地文件，断网时才能用 Complete_Copy 启动；token 不交给 Backend，Backend 的日志
    就不会泄露它。参数被 shell 展开会改变用户写的值。Backend 的日志要及时显示，用户才能看到
    加载进度和错误。只测 backend_env 发现不了 app.main 没有把它的结果交给 Supervisor 的错误，
    所以这里检查 Backend_Process 实际得到的值。HF_HUB_DISABLE_TELEMETRY 的检查确认 README 按 6.14
    写的内容成立：用户环境中的值不改变这个设置，Backend_Process 继承这个值。conftest 不删除
    VLLM_* 和 DO_NOT_TRACK，所以这里显式设置这三个变量，结果不受开发者环境的影响。
    """
    record = tmp_path / "record.json"
    framework = start_framework(
        HF_TOKEN=TOKEN, HUGGING_FACE_HUB_TOKEN=TOKEN,
        BACKEND_ARGS=f"{_record_args(record)} $HOME * $(date)",
        VLLM_NO_USAGE_STATS="0", DO_NOT_TRACK="0", HF_HUB_DISABLE_TELEMETRY="0")
    _, base_url = framework.wait_ready()
    requests_at_ready = len(hub.requests)
    with openai_client(base_url) as client:
        assert _chat(client) == REPLY
    assert len(hub.requests) == requests_at_ready

    data = _read_record(record)
    assert data["argv"][1:-2] == [str(_snapshot(tmp_path)), "--record", str(record),
                                  "$HOME", "*", "$(date)"]
    assert data["argv"][-2] == "--port"
    assert data["env"]["HF_HUB_OFFLINE"] == "1"
    assert data["env"]["HF_TOKEN"] is None
    assert data["env"]["HUGGING_FACE_HUB_TOKEN"] is None
    for key in ("VLLM_NO_USAGE_STATS", "DO_NOT_TRACK", "HF_HUB_DISABLE_TELEMETRY"):
        assert data["env"][key] == "1", key
    # healthy_at 在 Fake_Backend 写这两行之前取得，所以是写出时间的下界。
    out_at, _ = framework.wait_line("fake-backend stdout: listening", "stdout")
    err_at, _ = framework.wait_line("fake-backend stderr: model_dir=", "stderr")
    assert out_at - data["healthy_at"] < 1.0
    assert err_at - data["healthy_at"] < 1.0


def test_switching_backend_keeps_api_base_url(start_framework, hub):
    """验证 3.7、3.8、3.9：只把 BACKEND 从 fake 改为 fake-alt，API_Base_URL 相同，
    GET /v1/models 和 POST /v1/chat/completions 都能处理（回复内容可以不同）；测试环境没有安装
    vLLM 和 Transformers，新登记的两个适配器仍能被选择和启动。

    用户换 Backend 时不应该修改调用方的代码和地址；缺少未选择的 Backend 的依赖也不能使启动失败。
    """
    for package in ("vllm", "transformers", "torch"):
        assert importlib.util.find_spec(package) is None
    port = str(free_port())
    urls, replies = [], []
    for backend in ("fake", "fake-alt"):
        framework = start_framework(BACKEND=backend, PORT=port)
        _, base_url = framework.wait_ready()
        with openai_client(base_url) as client:
            assert [model.id for model in client.models.list()] == [MODEL_ID]
            replies.append(_chat(client))
        urls.append(base_url)
        framework.send(signal.SIGTERM)
        assert framework.wait_exit()[0] == 0
    assert urls[0] == urls[1]
    assert replies == [REPLY, ALT_REPLY]


def test_ipv6_host(start_framework, hub):
    """验证 4.1、4.5：HOST=::1 时 Ready 行中的地址为 http://[::1]:<PORT>/v1，这个地址可以访问，
    发往 127.0.0.1 的连接被拒绝。

    IPv6 地址不加方括号就不是有效的 URL，用户复制后无法使用；只监听 ::1 是用户选择的访问范围。
    """
    framework = start_framework(HOST="::1")
    _, base_url = framework.wait_ready()
    assert base_url == f"http://[::1]:{framework.port}/v1"
    with openai_client(base_url) as client:
        assert [model.id for model in client.models.list()] == [MODEL_ID]
    _assert_refused("127.0.0.1", framework.port)
    framework.send(signal.SIGTERM)
    assert framework.wait_exit()[0] == 0


def test_ready_line_within_2_seconds(start_framework, hub, tmp_path):
    """验证 4.5：Fake_Backend 在启动 1 秒后才变为健康时，Ready 行在它变为健康之后、2 秒之内出现。

    Ready 行是用户知道可以开始调用的唯一信号；太早出现时请求会失败，太晚出现时用户白白等待。
    """
    record = tmp_path / "record.json"
    framework = start_framework(BACKEND_ARGS=f"--ready-delay 1.0 {_record_args(record)}")
    ready_at, _ = framework.wait_ready()
    healthy_at = _read_record(record)["healthy_at"]
    assert 0 <= ready_at - healthy_at < 2.0


def test_local_requests_ignore_proxy_variables(start_framework, hub, tmp_path):
    """验证 4.4、4.5、2.10：Framework 的进程环境中 7.10 列出的 8 个代理变量都指向已关闭的本机端口，
    HF_ENDPOINT 也指向已关闭的端口，Model_Cache 中有 Complete_Copy 时，Framework 输出 2.10 的警告，
    进入 Ready；经 Service 的 POST /v1/chat/completions 得到 Fake_Backend 的固定回复；SIGTERM 后以 0 退出。

    设置了代理变量的用户很多。Ready 检测和转发是发往 127.0.0.1 的请求，不能发给代理：如果以后它们
    改用读取代理变量的 HTTP 客户端，Framework 在这些用户的机器上不能进入 Ready，或者每个请求都失败。
    conftest 删除了测试进程中的代理变量，其他测试不再接触代理，所以这个测试在 Framework 的
    进程环境中显式设置它们。
    """
    snapshot = _snapshot(tmp_path)
    snapshot.mkdir(parents=True)
    for name, content in FILES.items():
        (snapshot / name).write_bytes(content)
    write_complete_copy((tmp_path / "hf").resolve() / "hub", MODEL_ID, SHA,
                        {name: len(content) for name, content in FILES.items()})
    address = closed_port_url()
    framework = start_framework(HF_ENDPOINT=address,
                                **dict.fromkeys(PROXY_VARS, closed_port_url()))
    framework.wait_line(rf"警告：无法连接 HF_Hub：{re.escape(address)}。"
                        "使用 Model_Cache 中已有的副本", "stderr")
    _, base_url = framework.wait_ready()
    with openai_client(base_url) as client:
        assert _chat(client) == REPLY
    framework.send(signal.SIGTERM)
    code, _ = framework.wait_exit()
    assert code == 0, framework.text()


# ---------------------------------------------------------------- 停止和失败


@pytest.mark.parametrize("ready_delay, exit_after, action, after_ready, status", [
    (30.0, 0.3, "--exit-code 3", False, "退出码 3"),
    (30.0, 0.3, "--kill-self SIGKILL", False, "SIGKILL"),
    (0.0, 1.5, "--exit-code 0", True, "退出码 0"),
    (0.0, 1.5, "--kill-self SIGKILL", True, "SIGKILL"),
], ids=["before-ready-exit-code", "before-ready-signal", "after-ready-exit-code",
        "after-ready-signal"])
def test_backend_exit_is_reported(start_framework, hub, tmp_path, ready_delay, exit_after,
                                  action, after_ready, status):
    """验证 4.8、4.11：Fake_Backend 在 Ready 之前或之后自己退出（退出码或信号）时，Framework 在
    exit_deadline_s 内以非零退出码结束，输出退出码或信号名称，Fake_Backend 的进程都已结束。

    Backend 崩溃（例如显存不足）时 Framework 不能挂着一个不能用的 Service；非零退出码和退出状态
    告诉用户和 start.sh 启动失败的原因。
    """
    record = tmp_path / "record.json"
    framework = start_framework(
        BACKEND_ARGS=f"--ready-delay {ready_delay} --exit-after {exit_after} {action} "
                     f"{_record_args(record)}")
    if after_ready:
        framework.wait_ready()
    code, exited_at = framework.wait_exit()
    output = framework.text()
    assert code == 1, output
    assert f"Backend_Process 已退出（{status}）" in output
    assert ("Service 已就绪" in output) == after_ready
    data = _read_record(record)
    # 计时起点早于 Fake_Backend 真正退出的时间，所以这个检查比 4.8 更严格。
    backend_exit_at = data["healthy_at"] - ready_delay + exit_after
    assert exited_at - backend_exit_at < EXIT_DEADLINE_S
    _assert_all_ended(_backend_pids(data))


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGINT], ids=["SIGTERM", "SIGINT"])
def test_signal_stops_backend_and_exits_0(start_framework, hub, tmp_path, sig):
    """验证 4.9、4.11、6.12：收到 SIGTERM 或 SIGINT 时，Framework 向 Fake_Backend 发送停止请求，
    Fake_Backend 自行结束（不需要 SIGKILL），Framework 在 exit_deadline_s 内以 0 退出；stdout 中有一整行
    `[llm-framework] 收到 <信号名>，正在停止 Backend_Process。`。

    Ctrl+C（SIGINT）和 systemd、docker 的停止（SIGTERM）是正常的结束方式，退出码 0 表示正常；
    先请求 Backend 自行结束，它才能释放 GPU 显存等资源。README 的「停止 Framework」一节（6.12）
    引用这一整行，用户用它和退出码判断停止是否正常。supervisor.py 的文字改变时这个测试失败，
    提醒同时修改 README 和 test_static_files.py 中 6.12 的测试。
    """
    record = tmp_path / "record.json"
    framework = start_framework(BACKEND_ARGS=_record_args(record))
    framework.wait_ready()
    pids = _backend_pids(_read_record(record))
    sent_at = framework.send(sig)
    code, exited_at = framework.wait_exit()
    assert code == 0, framework.text()
    assert exited_at - sent_at < EXIT_DEADLINE_S
    stop_line = f"[llm-framework] 收到 {sig.name}，正在停止 Backend_Process。"
    assert stop_line in framework.text("stdout").split("\n")
    assert "SIGKILL" not in framework.text()
    _assert_all_ended(pids)


def test_sigkill_after_stop_grace(start_framework, hub, tmp_path):
    """验证 4.10、4.9：Fake_Backend 忽略 SIGTERM 时，stop_grace_s 之后 Framework 用 SIGKILL
    结束它，并在 exit_deadline_s 内以 0 退出。

    卡住的 Backend 不能让 Framework 永远停不下来；否则用户只能手动找到并结束进程。
    """
    record = tmp_path / "record.json"
    framework = start_framework(BACKEND_ARGS=f"--ignore-sigterm {_record_args(record)}")
    framework.wait_ready()
    data = _read_record(record)
    sent_at = framework.send(signal.SIGTERM)
    killed_at, _ = framework.wait_line(rf"发送 SIGKILL：PID .*\b{data['pid']}\b", "stderr")
    code, exited_at = framework.wait_exit()
    assert code == 0, framework.text()
    assert killed_at - sent_at >= STOP_GRACE_S
    assert exited_at - sent_at < EXIT_DEADLINE_S
    _assert_all_ended(_backend_pids(data))


def test_spawned_processes_end_before_exit(start_framework, hub, tmp_path):
    """验证 4.11、4.10：Fake_Backend 启动的子进程和用双重 fork 加 setsid 脱离进程组的孤儿进程，
    在 Framework 退出前都已结束。

    vLLM 等 Backend 会启动工作进程；遗留的进程会继续占用 GPU 显存和端口，下一次启动就会失败。
    """
    record = tmp_path / "record.json"
    framework = start_framework(
        BACKEND_ARGS=f"--spawn-child --spawn-orphan {_record_args(record)}")
    framework.wait_ready()
    data = _read_record(record)
    pids = _backend_pids(data)
    assert len(data["child_pids"]) == 2
    assert pids <= live_descendants(framework.proc.pid)
    framework.send(signal.SIGTERM)
    code, _ = framework.wait_exit()
    assert code == 0, framework.text()
    _assert_all_ended(pids)


def test_signal_during_download_exits_0_and_keeps_files(start_framework, hub, tmp_path):
    """验证 2.14、4.9：下载期间（替身不响应 model.safetensors 的下载）收到 SIGTERM 时，
    Framework 在 exit_deadline_s 内以 0 退出，已完整下载的 config.json 保留在 Model_Cache 中。

    下载大模型时用户常按 Ctrl+C；Framework 要立即退出，不能等网络超时；保留已完成的文件，
    下一次启动只需下载剩余的文件。
    """
    hub.hang_files.add("model.safetensors")
    framework = start_framework()
    deadline = time.monotonic() + WAIT_S
    while "model.safetensors" not in hub.resolve_gets():
        assert time.monotonic() < deadline and framework.proc.poll() is None, framework.text()
        time.sleep(0.02)
    config_file = _snapshot(tmp_path) / "config.json"
    assert config_file.read_bytes() == FILES["config.json"]
    sent_at = framework.send(signal.SIGTERM)
    code, exited_at = framework.wait_exit()
    assert code == 0, framework.text()
    assert exited_at - sent_at < EXIT_DEADLINE_S
    assert config_file.read_bytes() == FILES["config.json"]
    assert "Service 已就绪" not in framework.text()


def test_production_timeouts():
    """验证 4.9、4.10：Timeouts() 的默认值是 20 秒和 30 秒，app.main() 默认使用它。

    端到端测试用缩短的时间；这个测试保证 python -m llm_framework 仍按需求等待 20 秒再 SIGKILL，
    并在 30 秒内退出。
    """
    assert (Timeouts().stop_grace_s, Timeouts().exit_deadline_s) == (20.0, 30.0)
    assert inspect.signature(app.main).parameters["timeouts"].default == Timeouts()
