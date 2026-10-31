"""集成测试（需求 1.5、3.7、4.4、4.13、6.11、7.9、7.13）：真实 Backend、真实模型和真实的 HF_Hub。

只在 `pytest -m integration` 时运行（7.8）。前提：NVIDIA GPU，启动时约 70% 的显存空闲，
网络连接，项目根目录有 Env_File（设计 Testing Strategy「集成测试」）。

start.sh 的环境变量是 conftest 净化之前保存的原始环境变量（ORIGINAL_ENVIRON），
不含 conftest 设置的临时 HF_HOME，所以使用用户真实的 Model_Cache；只用环境变量设置
BACKEND、MODEL_ID 和 BACKEND_ARGS，不修改 Env_File（7.9）。conftest 对带 integration
标记的测试不启用网络守卫。
"""
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time

import openai
import pytest

from llm_framework.process_tree import live_descendants, reap_zombie_children, signal_pids
from tests.conftest import ORIGINAL_ENVIRON, PROJECT_ROOT

pytestmark = pytest.mark.integration

ENV_EXAMPLE = PROJECT_ROOT / ".env.example"
README = PROJECT_ROOT / "README.md"
# 7.9：从启动 start.sh 到完成检查的时限。
RUN_LIMIT_S = 1800.0
# 等待 start.sh 在 SIGTERM 之后退出的上限：4.9 的 30 秒，另加 5 秒余量。这里只发现不退出的情况，
# 4.9 的时限由 test_framework_e2e.py 检查。
STOP_LIMIT_S = 35.0
# nvidia-smi 的时限。nvidia-smi 不响应时，测试不会一直等待。
GPU_QUERY_LIMIT_S = 30.0
READY_RE = re.compile(r"\[llm-framework\] Service 已就绪：API_Base_URL=(\S+?)，模型名称=(.*)$")
README_URL = "http://127.0.0.1:8000/v1"
# 只匹配顶格的代码块，与 tests/test_static_files.py 相同。
_FENCE = re.compile(r"^```(\w*)\n(.*?)^```", re.MULTILINE | re.DOTALL)
# 原样执行 README 的 Python 示例（第一个命令行参数），然后在最后一行输出示例中
# reply.choices[0].message.content 的 JSON。只检查示例的输出不够：content 为 None 时，
# 示例输出的 "None" 也是非空的一行。
_PYTHON_EXAMPLE_RUNNER = """\
import json, sys
namespace = {"__name__": "__main__"}
exec(compile(sys.argv[1], "README.md", "exec"), namespace)
print(json.dumps(namespace["reply"].choices[0].message.content))
"""


def _env_example_value(key: str) -> str:
    for line in ENV_EXAMPLE.read_text(encoding="utf-8").split("\n"):
        if line.startswith(key + "="):
            return line.split("=", 1)[1]
    raise AssertionError(f".env.example 中没有 {key}")


def _readme_examples() -> tuple[str, str]:
    """返回 README 中的 curl 示例（bash 代码块）和 Python 示例（python 代码块）。"""
    blocks = _FENCE.findall(README.read_text(encoding="utf-8"))
    curl = [body for lang, body in blocks if lang == "bash" and "curl " in body]
    python = [body for lang, body in blocks if lang == "python"]
    assert len(curl) == 1 and len(python) == 1
    return curl[0], python[0]


def test_default_model_requirements():
    """验证 1.5：Env_Example 中 MODEL_ID 指定的模型可以匿名下载（不是受限模型，也不是私有模型），
    HF_Hub 显示的参数量不超过 1,000,000,000。

    用户复制 `.env.example` 后不填写 HF_TOKEN 就运行 `./start.sh`。默认模型需要申请访问权限时，
    第一次使用就会以 401 或 403 失败；参数量太大时，16 GB 显存的机器无法用 vllm 启动它。
    1.5 的第三个条件（两个 Backend 都返回非空回复）由 test_both_backends 检查。
    """
    from huggingface_hub import model_info

    model_id = _env_example_value("MODEL_ID")
    info = model_info(model_id, token=False)
    print(f"{model_id}：gated={info.gated!r}，private={info.private!r}，"
          f"safetensors={info.safetensors!r}", flush=True)
    assert info.gated is False
    assert info.private is False
    assert info.safetensors is not None
    assert info.safetensors.total <= 1_000_000_000


class StartScript:
    """一次 `./start.sh` 运行。一个线程逐行读取合并后的 stdout 和 stderr，
    同时把每一行写到测试的输出中（失败时 pytest 显示这些行）。"""

    def __init__(self, backend: str):
        self.backend = backend
        self.baseline = live_descendants(os.getpid())
        env = dict(ORIGINAL_ENVIRON)
        env.update(BACKEND=backend, MODEL_ID=_env_example_value("MODEL_ID"),
                   BACKEND_ARGS=_env_example_value("BACKEND_ARGS"))
        self.started = time.monotonic()
        self.deadline = self.started + RUN_LIMIT_S
        self.proc = subprocess.Popen(
            ["./start.sh"], cwd=PROJECT_ROOT, env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            encoding="utf-8", errors="replace", start_new_session=True)
        self.lines: list[str] = []
        self._cond = threading.Condition()
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    def _read(self) -> None:
        for line in iter(self.proc.stdout.readline, ""):
            line = line.rstrip("\n")
            print(f"[{self.backend}] {line}", flush=True)
            with self._cond:
                self.lines.append(line)
                self._cond.notify_all()

    def remaining(self) -> float:
        left = self.deadline - time.monotonic()
        if left <= 0:
            pytest.fail(f"BACKEND={self.backend}：超过 {RUN_LIMIT_S:.0f} 秒（7.9）")
        return left

    def wait_ready(self) -> str:
        """等到 Ready 行，返回其中的 API_Base_URL。每一行只检查一次。"""
        scanned = 0
        with self._cond:
            while True:
                for line in self.lines[scanned:]:
                    match = READY_RE.search(line)
                    if match:
                        assert match.group(2) == _env_example_value("MODEL_ID")
                        return match.group(1)
                scanned = len(self.lines)
                if not self._reader.is_alive():
                    pytest.fail(f"BACKEND={self.backend}：start.sh 在 Ready 之前结束，"
                                f"退出码 {self.proc.poll()}")
                self._cond.wait(min(self.remaining(), 1.0))

    def run_tree(self) -> set[int]:
        """这次运行启动的、仍在运行的进程。pytest 是子进程收养者（conftest），
        所以脱离父进程的后代进程仍是 pytest 的后代。"""
        pids = live_descendants(os.getpid()) - self.baseline
        if self.proc.poll() is None:
            pids.add(self.proc.pid)
        return pids

    def stop(self) -> int:
        """向 start.sh 的 PID 发送 SIGTERM，返回退出码。确认 start.sh 已退出、没有存活的
        后代进程，然后才能开始下一次运行（7.9）。"""
        self.proc.send_signal(signal.SIGTERM)
        code = self.proc.wait(STOP_LIMIT_S)
        assert self.run_tree() == set()
        self._reader.join(STOP_LIMIT_S)
        return code

    def kill(self) -> None:
        """用 SIGKILL 结束这次运行的全部进程（7.13）。"""
        end = time.monotonic() + 10.0
        while self.run_tree() and time.monotonic() < end:
            signal_pids(self.run_tree(), signal.SIGKILL)
            time.sleep(0.1)
        if self.proc.poll() is None:
            self.proc.wait(5.0)
        reap_zombie_children(exclude=0)
        self._reader.join(5.0)


def _gpu_memory() -> str:
    """nvidia-smi 报告的显存使用情况。只用于测试输出，不作为检查。"""
    result = subprocess.run(
        ["nvidia-smi", "--query-gpu=memory.used,memory.free,memory.total",
         "--format=csv,noheader"], capture_output=True, text=True, timeout=GPU_QUERY_LIMIT_S)
    return result.stdout.strip() or result.stderr.strip()


def _check_service(run: StartScript, api_base_url: str) -> None:
    """原样运行 README 的两个示例，检查回复；再发送一次流式请求，读到流结束。"""
    curl, python = _readme_examples()
    if api_base_url != README_URL:
        # 6.5：HOST 或 PORT 与 Env_Example 不同时，示例中的地址换成 Ready 行中的地址。
        # 这时 6.11 的前提（使用 Env_Example 的 HOST 和 PORT）不成立。
        print(f"[{run.backend}] API_Base_URL 不是 {README_URL}，示例中的地址换成 "
              f"{api_base_url}", flush=True)
        curl = curl.replace(README_URL, api_base_url)
        python = python.replace(README_URL, api_base_url)

    result = subprocess.run(["bash", "-c", curl], env=ORIGINAL_ENVIRON, capture_output=True,
                            text=True, encoding="utf-8", errors="replace",
                            timeout=run.remaining())
    print(f"[{run.backend}] curl 示例的输出：{result.stdout}", flush=True)
    assert result.returncode == 0, result.stderr
    content = json.loads(result.stdout)["choices"][0]["message"]["content"]
    assert isinstance(content, str) and content != ""

    result = subprocess.run([sys.executable, "-c", _PYTHON_EXAMPLE_RUNNER, python],
                            env=ORIGINAL_ENVIRON, capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=run.remaining())
    print(f"[{run.backend}] Python 示例的输出：{result.stdout}", flush=True)
    assert result.returncode == 0, result.stderr
    content = json.loads(result.stdout.splitlines()[-1])
    assert isinstance(content, str) and content != ""

    with openai.OpenAI(base_url=api_base_url, api_key="unused",
                       timeout=run.remaining(), max_retries=0) as client:
        stream = client.chat.completions.create(
            model=_env_example_value("MODEL_ID"), stream=True,
            messages=[{"role": "user", "content": "你好，请用一句话介绍你自己。"}])
        chunks = list(stream)
    assert chunks
    print(f"[{run.backend}] 流式请求读到 {len(chunks)} 个数据块", flush=True)


def test_both_backends():
    """验证 7.9、7.13、3.7、4.4、4.13、6.11、1.5：先 vllm、后 transformers 各运行一次 `./start.sh`。
    每次在 Ready 后原样运行 README 的 curl 和 Python 示例，两个回复的 `choices[0].message.content`
    都是非空字符串；用 `openai` 客户端发送一次流式请求，读到流结束；向 start.sh 的 PID 发送 SIGTERM，
    start.sh 以退出码 0 退出，没有存活的后代进程，然后才开始下一次运行。两次运行的 API_Base_URL 相同。

    这是唯一用真实 Backend 和真实模型验证 Framework 的测试：单元测试中的 Fake_Backend 不能发现
    vLLM 或 transformers serve 的启动参数、回复格式和停止行为的问题，也不能证明 README 的示例
    对默认配置真的可用（6.11），或默认模型在两个 Backend 上都能回复（1.5 的第三个条件）。
    两次运行的 API_Base_URL 相同，说明只改 BACKEND 就能换 Backend，调用方不用改地址（3.7；
    GET /v1/models 由 Service 自己回答，不经过 Backend，由 test_framework_e2e.py 检查）。
    vllm 运行失败或超过 1800 秒时，结束它的全部进程，不运行 transformers：遗留的 vLLM 进程
    会继续占用显存和端口，使后面的运行得到误导性的结果（7.13）。
    """
    urls = []
    for backend in ("vllm", "transformers"):
        print(f"[{backend}] 启动前的显存（已用, 空闲, 总量）：{_gpu_memory()}", flush=True)
        run = StartScript(backend)
        try:
            api_base_url = run.wait_ready()
            print(f"[{backend}] Ready 用时 {time.monotonic() - run.started:.1f} 秒；"
                  f"显存（已用, 空闲, 总量）：{_gpu_memory()}", flush=True)
            _check_service(run, api_base_url)
            checked_s = time.monotonic() - run.started
            print(f"[{backend}] 从启动到完成检查用时 {checked_s:.1f} 秒", flush=True)
            assert checked_s <= RUN_LIMIT_S, f"超过 {RUN_LIMIT_S:.0f} 秒（7.9）"
            stopping = time.monotonic()
            code = run.stop()
            print(f"[{backend}] SIGTERM 后 {time.monotonic() - stopping:.1f} 秒退出，"
                  f"退出码 {code}，没有存活的后代进程", flush=True)
            assert code == 0
        except BaseException:
            run.kill()
            raise
        urls.append(api_base_url)
    assert urls[0] == urls[1]
