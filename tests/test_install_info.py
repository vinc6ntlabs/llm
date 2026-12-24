"""install_info 的测试（需求 1.9、1.10、3.3、3.9、5.2、5.6）。

全部测试通过 main(env_file=...) 使用临时 Env_File，不读取项目根目录的 `.env`（7.10）。
"""

import json
import subprocess
import sys

import pytest

from llm_framework.config import PROJECT_ROOT
from llm_framework.install_info import CORE_REQUIREMENTS, main
from llm_framework.registry import AdapterRegistry
from tests.conftest import child_env

TOKEN = "hf_" + "Z9y8X7w6V5u4T3s2R1q0P"


def _env_file(tmp_path, text):
    path = tmp_path / ".env"
    path.write_text(text, encoding="utf-8")
    return path


@pytest.mark.parametrize("backend, requirements", [
    ("vllm", ["vllm==0.32.0", "nvidia-cuda-nvcc==13.0.88",
              "nvidia-cuda-crt==13.0.88", "nvidia-nvvm==13.0.88",
              "vllm-gguf-plugin==0.0.5"]),
    ("transformers", ["transformers[serving]==5.19.0"]),
    ("llama", []),
    ("muse", []),
    ("basalt", []),
])
def test_outputs_backend_then_dependency_spec(tmp_path, capsys, backend, requirements):
    """验证 5.2、5.6：成功时第 1 行是 BACKEND 的生效值，之后每行一个依赖：
    先是 Framework 自身的依赖，后是所选适配器的依赖，不含另一个 Backend 的依赖；退出码为 0。

    start.sh 第 (5) 步按这个输出安装依赖并写 Install_Record。格式错了，start.sh 会安装
    错误的包；混入另一个 Backend 的依赖时，会多下载数 GB 并可能引起版本冲突。
    """
    env_file = _env_file(tmp_path, f"MODEL_ID=Org/Name\nBACKEND={backend}\nHF_TOKEN={TOKEN}\n")
    assert main(env_file=env_file) == 0
    captured = capsys.readouterr()
    assert captured.out == "\n".join([backend, *CORE_REQUIREMENTS, *requirements]) + "\n"
    assert CORE_REQUIREMENTS == ("huggingface_hub==2.3.0",)
    assert captured.err == ""
    assert TOKEN not in captured.out


def test_environment_backend_overrides_env_file(tmp_path, capsys, monkeypatch):
    """验证 1.9、5.2：进程环境变量中的 BACKEND 覆盖 Env_File 中的值。

    start.sh 和 Framework 必须得到同一个 BACKEND；否则 start.sh 为一个 Backend 安装依赖，
    Framework 却启动另一个 Backend，因缺少依赖而失败。
    """
    env_file = _env_file(tmp_path, "MODEL_ID=Org/Name\nBACKEND=vllm\n")
    monkeypatch.setenv("BACKEND", "transformers")
    assert main(env_file=env_file) == 0
    assert capsys.readouterr().out.splitlines()[0] == "transformers"


def test_uses_given_registry(tmp_path, capsys):
    """验证 3.8、5.6：新登记的适配器也能被选择，输出的是它自己的依赖。

    增加 Backend 时只登记适配器，不修改 start.sh；install_info 必须从登记表得到依赖。
    """
    class _Fake:
        name = "fake"
        requirements = ("dummy-a==1.0",)

    registry = AdapterRegistry()
    registry.register(_Fake())
    env_file = _env_file(tmp_path, "MODEL_ID=Org/Name\nBACKEND=fake\n")
    assert main(env_file=env_file, registry=registry) == 0
    assert capsys.readouterr().out == "fake\nhuggingface_hub==2.3.0\ndummy-a==1.0\n"


def test_empty_backend_fails_with_name(tmp_path, capsys, monkeypatch):
    """验证 1.10、5.2：BACKEND 为空（包括环境变量只含空白）时退出码为 1，stderr 中有 BACKEND 这个名称，
    stdout 没有输出。

    start.sh 第 (4) 步要在这里失败并告诉用户缺少哪一项；stdout 有内容时，start.sh 可能把
    不完整的结果当作依赖列表。
    """
    env_file = _env_file(tmp_path, f"MODEL_ID=Org/Name\nBACKEND=vllm\nHF_TOKEN={TOKEN}\n")
    monkeypatch.setenv("BACKEND", "  ")
    assert main(env_file=env_file) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "BACKEND" in captured.err
    assert TOKEN not in captured.err


def test_unknown_backend_fails_with_value_and_registered_names(tmp_path, capsys):
    """验证 3.3、5.2：BACKEND 未登记（例如大小写不同）时退出码为 1，stderr 中有 BACKEND 的值和
    全部已登记的名称。

    用户看到可以填写的名称，才能改正 `.env`；只说"未知后端"时，用户不知道名称区分大小写。
    """
    env_file = _env_file(tmp_path, f"MODEL_ID=Org/Name\nBACKEND=VLLM\nHF_TOKEN={TOKEN}\n")
    assert main(env_file=env_file) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    for text in ("BACKEND", "VLLM", "transformers", "vllm"):
        assert text in captured.err
    assert TOKEN not in captured.err


def test_invalid_env_file_fails_like_framework(tmp_path, capsys):
    """验证 1.10、5.2：Config_Loader 的错误（例如 MODEL_ID 为空、无效行）也使退出码为 1，
    stderr 是与 Framework 相同的配置错误，且不含 HF_TOKEN。

    start.sh 第 (4) 步先于 Framework 读取配置；这里的错误信息与 Framework 不同或泄露 token，
    用户就会在终端看到 token，或看到两种不同的报错。
    """
    env_file = _env_file(tmp_path, f"BACKEND=vllm\nHF_TOKEN={TOKEN}\n")
    assert main(env_file=env_file) == 1
    captured = capsys.readouterr()
    assert captured.err == "[llm-framework] 配置错误：MODEL_ID 为空。\n"

    env_file = _env_file(tmp_path, f"MODEL_ID=Org/Name\nBACKEND=vllm\n{TOKEN}\n")
    assert main(env_file=env_file) == 1
    captured = capsys.readouterr()
    assert "第 3 行" in captured.err
    assert TOKEN not in captured.err + captured.out


_CHECK_MODULES = """
import json, sys
sys.path.insert(0, sys.argv[1])
import llm_framework.install_info
other = sorted(name for name in sys.modules
               if name.split(".")[0] not in sys.stdlib_module_names
               and name.split(".")[0] != "llm_framework" and name != "__main__")
print(json.dumps(other))
"""


def test_import_uses_only_standard_library():
    """验证 3.9、5.2：导入 llm_framework.install_info 后，sys.modules 中只有标准库模块和
    llm_framework 的模块。

    start.sh 第 (4) 步在安装任何依赖之前运行这个模块；它导入任何第三方包（例如 huggingface_hub、
    vllm）都会使第一次运行 start.sh 失败。用 -I -S 启动子进程，排除 site-packages 中 .pth 文件
    预先导入的模块。
    """
    result = subprocess.run(
        [sys.executable, "-I", "-S", "-c", _CHECK_MODULES, str(PROJECT_ROOT)],
        env=child_env(), capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == []
