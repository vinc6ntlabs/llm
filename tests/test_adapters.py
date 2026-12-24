"""两个生产 Backend_Adapter 的测试（需求 3.4、3.9）。"""

import json
import subprocess
import sys
from pathlib import Path

from llm_framework.backends.transformers_adapter import TransformersAdapter
from llm_framework.backends.vllm_adapter import VllmAdapter
from llm_framework.config import PROJECT_ROOT
from tests.conftest import child_env

MODEL_DIR = Path("/cache/models--Org--Name/snapshots/0123456789abcdef")
MODEL_ID = "Org/Name"
PORT = 43210
USER_ARGS = ["--max-model-len", "4096", "--port", "1"]
FRAMEWORK_TAIL = ["--host", "127.0.0.1", "--port", str(PORT)]


def test_vllm_launch_spec_uses_local_dir_and_internal_address():
    """验证 3.4：vllm 适配器用本地 snapshot 目录启动 `vllm serve`，用 --served-model-name
    使 API 中的模型名等于 MODEL_ID，只监听 127.0.0.1 的内部端口，且这些参数排在 BACKEND_ARGS 之后。

    传入仓库名而不是本地目录时，vLLM 会自己访问 HF_Hub；不加 --host 时 vLLM 监听全部地址，
    绕过 Service；Framework 的参数在后，用户在 BACKEND_ARGS 中写的 --port 不能改掉内部端口。
    """
    spec = VllmAdapter().launch_spec(MODEL_DIR, MODEL_ID, PORT, USER_ARGS)
    assert spec.argv[0] == str(Path(sys.executable).parent / "vllm")
    assert spec.argv[1:3] == ["serve", str(MODEL_DIR)]
    assert spec.argv[3:] == (["--gpu-memory-utilization", "0.7"] + USER_ARGS
                             + ["--served-model-name", MODEL_ID] + FRAMEWORK_TAIL)
    assert spec.upstream_model == MODEL_ID
    assert spec.health_path == "/health"


def test_transformers_launch_spec_uses_local_dir_and_internal_address():
    """验证 3.4：transformers 适配器用本地 snapshot 目录启动 `transformers serve`，
    转发时的模型名是这个本地路径，只监听 127.0.0.1 的内部端口，且这些参数排在 BACKEND_ARGS 之后。

    transformers serve 固定模型后，请求中的 model 必须等于启动时的路径，否则返回 400；
    不加 --host 时它监听 localhost 而不是只监听回环的 IPv4 地址。
    """
    spec = TransformersAdapter().launch_spec(MODEL_DIR, MODEL_ID, PORT, USER_ARGS)
    assert spec.argv[0] == str(Path(sys.executable).parent / "transformers")
    assert spec.argv[1:] == ["serve", str(MODEL_DIR)] + USER_ARGS + FRAMEWORK_TAIL
    assert spec.upstream_model == str(MODEL_DIR)
    assert spec.health_path == "/health"


_CHECK_IMPORTS = """
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from llm_framework.registry import DEFAULT_REGISTRY
for name in DEFAULT_REGISTRY.names():
    adapter = DEFAULT_REGISTRY.get(name)
    if name not in ("basalt", "llama", "muse"):
        adapter.launch_spec(Path("/m"), "Org/Name", 1234, ["--x"])
print(json.dumps(sorted(m for m in ("vllm", "transformers", "torch") if m in sys.modules)))
"""


def test_adapters_do_not_import_backend_packages():
    """验证 3.9：导入 Adapter_Registry 并调用两个适配器的 launch_spec() 时，
    不导入 vllm、transformers、torch。

    两个 Backend 共用一个 Project_Venv，但只安装所选 Backend 的依赖；start.sh 第 (4) 步
    还在安装任何依赖之前运行 install_info。导入其中任何一个包都会使这些情况失败。
    在子进程中检查，避免测试进程中已经导入的模块影响结果。
    """
    result = subprocess.run(
        [sys.executable, "-I", "-c", _CHECK_IMPORTS, str(PROJECT_ROOT)],
        env=child_env(), capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == []
