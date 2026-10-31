"""项目根目录静态文件的测试。"""

import re
import shutil
import subprocess
import sys

from llm_framework.config import CONFIG_KEYS
from tests.conftest import PROJECT_ROOT, child_env

ENV_EXAMPLE = PROJECT_ROOT / ".env.example"
_CHINESE = re.compile(r"[\u4e00-\u9fff]")


def _env_example_lines():
    return ENV_EXAMPLE.read_text(encoding="utf-8").split("\n")


def _item_lines():
    """返回 [(行号下标, KEY, 整行)]，只含不是空行和注释行的行。"""
    items = []
    for index, line in enumerate(_env_example_lines()):
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            items.append((index, line.split("=", 1)[0], line))
    return items

_MARKER_TESTS = '''
import pathlib

import pytest

RAN = pathlib.Path(__file__).parent.parent / "ran.txt"


def _record(name):
    with RAN.open("a", encoding="utf-8") as f:
        f.write(name + "\\n")


def test_unit():
    _record("unit")


@pytest.mark.integration
def test_needs_gpu():
    _record("integration")
'''


def _run_pytest(project, *args):
    ran = project / "ran.txt"
    ran.unlink(missing_ok=True)
    subprocess.run([sys.executable, "-m", "pytest", *args],
                   cwd=project, env=child_env(), stdin=subprocess.DEVNULL,
                   capture_output=True, text=True, timeout=60)
    return ran.read_text(encoding="utf-8").split() if ran.exists() else []


def test_default_run_skips_integration(tmp_path):
    """验证 7.8：不带参数的 pytest 只执行普通测试，pytest -m integration 只执行 Integration_Test。

    Integration_Test 需要 NVIDIA GPU 和网络。如果默认执行它们，没有 GPU 的机器上
    不带参数的 pytest 会失败，开发者就不能用它发现回归问题。
    """
    shutil.copy(PROJECT_ROOT / "pyproject.toml", tmp_path / "pyproject.toml")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_sample.py").write_text(_MARKER_TESTS, encoding="utf-8")

    assert _run_pytest(tmp_path) == ["unit"]
    assert _run_pytest(tmp_path, "-m", "integration") == ["integration"]


def test_env_example_exists():
    """验证 1.1：项目根目录有 `.env.example`。

    用户第一次使用时运行 `cp .env.example .env`；没有这个文件，第一步就会失败。
    """
    assert ENV_EXAMPLE.is_file()


def test_env_example_lists_exactly_the_config_items():
    """验证 1.2、1.16：`.env.example` 恰好有 8 个 Config_Item，每个写成一行 `KEY=VALUE`、
    只出现一次，名称和顺序与 Config_Loader 读取的 CONFIG_KEYS 相同。

    Config_Loader 只读取 Env_Example 列出的 Config_Item。两者不一致时，
    用户填写的某一项会被忽略，或者 Framework 读取用户看不到的配置项。
    """
    items = _item_lines()
    assert [key for _, key, _ in items] == list(CONFIG_KEYS)
    for _, key, line in items:
        assert line.startswith(key + "=")


def test_env_example_comment_above_each_item():
    """验证 1.3：每个 Config_Item 的上一行是以 `#` 开头的简体中文注释。

    用户只看 `.env` 就要知道每一项的用途；注释不在紧邻的上一行时，用户可能把说明对应到错误的项。
    """
    lines = _env_example_lines()
    for index, key, _ in _item_lines():
        assert index > 0, key
        comment = lines[index - 1]
        assert comment.startswith("#"), key
        assert _CHINESE.search(comment), key


def test_env_example_optional_items_are_empty():
    """验证 1.4：HF_TOKEN、HF_ENDPOINT、HF_HOME 和 BACKEND_ARGS 写成 `KEY=`，等号后没有字符。

    示例文件不能带有 token 或用户环境特有的值；这些项为空时 Framework 使用默认行为。
    """
    lines = set(_env_example_lines())
    for key in ("HF_TOKEN", "HF_ENDPOINT", "HF_HOME", "BACKEND_ARGS"):
        assert key + "=" in lines


def test_env_example_default_backend_host_port():
    """验证 1.6：BACKEND、HOST、PORT 的值分别是 vllm、127.0.0.1、8000。

    默认配置决定第一次运行的行为：只监听本机地址，避免没有认证的接口暴露到网络上；
    README 示例中的地址 http://127.0.0.1:8000/v1 也依赖这两个值。
    """
    lines = set(_env_example_lines())
    assert "BACKEND=vllm" in lines
    assert "HOST=127.0.0.1" in lines
    assert "PORT=8000" in lines


def _git_ignored(path):
    # --no-index：只按忽略规则判断，不论文件是否已被 git 跟踪。
    result = subprocess.run(["git", "check-ignore", "--no-index", "-q", path],
                            cwd=PROJECT_ROOT, stdin=subprocess.DEVNULL,
                            capture_output=True, text=True, timeout=30)
    assert result.returncode in (0, 1), result.stderr
    return result.returncode == 0


def test_start_script_is_executable_in_git():
    """验证 5.1：git 把 `start.sh` 记录为可执行文件（`100755`），第一行是 `#!/usr/bin/env bash`。

    用户克隆后不执行 `chmod` 就要能运行 `./start.sh`。git 只按记录的模式设置权限；
    文件在本机可执行而记录为 `100644` 时，克隆得到的 `start.sh` 不能直接运行。
    """
    result = subprocess.run(["git", "ls-files", "-s", "start.sh"], cwd=PROJECT_ROOT,
                            stdin=subprocess.DEVNULL, capture_output=True, text=True,
                            check=True, timeout=30)
    assert result.stdout.startswith("100755 "), result.stdout
    first_line = (PROJECT_ROOT / "start.sh").read_text(encoding="utf-8").split("\n", 1)[0]
    assert first_line == "#!/usr/bin/env bash"


def test_gitignore_ignores_env_but_not_example():
    """验证 1.7：git 忽略 `.env`，不忽略 `.env.example`。

    `.env` 保存 HF_TOKEN，提交到仓库会泄露 token；`.env.example` 必须提交，用户克隆后才能拷贝它。
    """
    assert _git_ignored(".env")
    assert not _git_ignored(".env.example")
