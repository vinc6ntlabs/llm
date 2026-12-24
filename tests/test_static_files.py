"""项目根目录静态文件的测试。"""

import os
import re
import shutil
import subprocess
import sys

import pytest

from llm_framework.config import CONFIG_KEYS, load_config
from llm_framework.backends.base import split_backend_args
from llm_framework.model_naming import validate_profile_name
from tests.conftest import PROJECT_ROOT, child_env

ENV_EXAMPLE = PROJECT_ROOT / "configs/.env.example"
README = PROJECT_ROOT / "README.md"
_CHINESE = re.compile(r"[\u4e00-\u9fff]")
# 只匹配顶格的代码块。列表项内缩进的代码块（例如 Ready 行的示例）不算调用示例。
_FENCE = re.compile(r"^```(\w*)\n(.*?)^```", re.MULTILINE | re.DOTALL)
_EXAMPLE_URL = "http://127.0.0.1:8000/v1"
# 用 Ctrl+C（SIGINT）停止时 Framework 输出的整行停止信息（llm_framework/supervisor.py）。
_STOP_LINE = "[llm-framework] 收到 SIGINT，正在停止 Backend_Process。"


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
    """验证 1.1：configs 目录有 `.env.example`。

    用户第一次使用时运行 `cp configs/.env.example .env`；没有这个文件，第一步就会失败。
    """
    assert ENV_EXAMPLE.is_file()


def test_env_example_lists_exactly_the_config_items():
    """验证 1.2、1.16：`configs/.env.example` 恰好有 8 个 Config_Item，每个写成一行 `KEY=VALUE`、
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
    """验证 1.7：git 忽略 `.env`，不忽略 `configs/.env.example`。

    `.env` 保存 HF_TOKEN，提交到仓库会泄露 token；`configs/.env.example` 必须提交，用户克隆后才能拷贝它。
    """
    assert _git_ignored(".env")
    assert not _git_ignored("configs/.env.example")


def _readme_text():
    return README.read_text(encoding="utf-8")


def _readme_section(title):
    """返回 README 中二级标题为 title 的一节（到下一个二级标题为止）。"""
    match = re.search(rf"^## {re.escape(title)}\n(.*?)(?=^## |\Z)", _readme_text(),
                      re.MULTILINE | re.DOTALL)
    assert match, f"README 中没有「{title}」一节"
    return match.group(1)


def _readme_code_blocks():
    """返回 [(在 README 中的位置, 语言, 内容)]，只含顶格的代码块。"""
    return [(m.start(), m.group(1), m.group(2)) for m in _FENCE.finditer(_readme_text())]


def _env_example_value(key):
    for _, item_key, line in _item_lines():
        if item_key == key:
            return line.split("=", 1)[1]
    raise AssertionError(f"configs/.env.example 中没有 {key}")


def test_readme_first_use_steps_in_order():
    """验证 6.3：「第一次使用」的编号列表按顺序写出 `cp configs/.env.example .env`、编辑 `.env`、`./start.sh`。

    第一次使用的人按列表一步一步操作。顺序错了（例如先运行 `./start.sh`），第 1 步检查就会失败；
    第 2 步要提醒没有 GPU 时改用 transformers、受限模型要填写 HF_TOKEN，否则用户在下载或启动时才看到错误。
    """
    items = []
    for line in _readme_section("第一次使用").split("\n"):
        match = re.match(r"(\d+)\. (.*)", line)
        if match:
            items.append((int(match.group(1)), match.group(2)))
        elif items and line and not line.startswith(" "):
            break  # 第一个编号列表到此结束
    assert [number for number, _ in items] == [1, 2, 3]
    first, second, third = (text for _, text in items)
    assert "`cp configs/.env.example .env`" in first
    assert "编辑 `.env`" in second
    assert "`BACKEND`" in second and "`transformers`" in second and "`HF_TOKEN`" in second
    assert "`./start.sh`" in third
    assert "API_Base_URL" in third and "模型名称" in third


def test_readme_explains_stop_output():
    """验证 6.12：「停止 Framework」一节写出 `Ctrl+C` 和 `SIGTERM` 两种停止方法、单独一行的停止信息
    `[llm-framework] 收到 SIGINT，正在停止 Backend_Process。`、退出码 0，以及 vLLM 停止时可能出现的
    三种输出（WARNING 级别的 `force killing remaining process EngineCore`、`resource_tracker` 关于泄漏的
    semaphore 的警告、ERROR 级别的 `EngineDeadError` traceback），并说明它们不是 Framework 的输出。

    用户停止 vLLM 后看到 WARNING、ERROR 和 traceback，可能以为停止失败，再去手动结束进程。
    README 要让用户用 Framework 的停止信息和退出码判断结果。停止信息要与 Framework 的输出逐字相同，
    用户才能在终端中找到这一行。Framework 输出的确实是这一整行，由 test_framework_e2e.py 的
    test_signal_stops_backend_and_exits_0 检查。
    """
    section = _readme_section("停止 Framework")
    assert _STOP_LINE in section.split("\n")
    for text in ("Ctrl+C", "SIGTERM", "退出码 0", "WARNING",
                 "force killing remaining process EngineCore", "resource_tracker", "semaphore",
                 "ERROR", "EngineDeadError", "不是 Framework 的输出"):
        assert text in section, text


def test_readme_call_examples_use_default_address_and_model():
    """验证 6.5：`curl` 示例和 Python 示例都使用 `http://127.0.0.1:8000/v1` 和 `configs/.env.example`
    中 MODEL_ID 的值，`pip install openai` 在 Python 示例之前。

    用户用默认配置启动后会直接复制这两个示例。地址或模型名称与默认配置不同时，请求会失败；
    没有先安装 openai 包，Python 示例会因 ImportError 失败。集成测试也原样运行这两个示例（6.11）。
    """
    model_id = _env_example_value("MODEL_ID")
    blocks = _readme_code_blocks()
    curl = [(pos, body) for pos, lang, body in blocks if lang == "bash" and "curl " in body]
    python = [(pos, body) for pos, lang, body in blocks if lang == "python"]
    assert len(curl) == 1 and len(python) == 1
    for _, body in (curl[0], python[0]):
        assert _EXAMPLE_URL in body
        assert model_id in body
    assert "/v1/chat/completions" in curl[0][1]
    install = [pos for pos, lang, body in blocks
               if lang == "bash" and "pip install openai" in body.split("\n")]
    assert install and install[0] < python[0][0]


def test_readme_call_examples_explain_proxy_variables():
    """验证 6.13：「调用示例」一节的说明文字写出 6 个代理变量（`http_proxy`、`https_proxy`、`all_proxy`
    和它们的大写形式）、要修改的 `no_proxy` 和 `NO_PROXY`，以及要加进去的 `127.0.0.1`、`::1` 和 `localhost`。

    设置了代理变量的用户直接运行示例时，curl 和 openai 客户端可能把发往本机 Service 的请求发给代理，
    用户得到代理的错误，而不是模型的回复。README 要写明哪些变量造成这个问题、要把哪些地址加进哪两个变量。
    检查带反引号的写法：示例的 API_Base_URL 和下面的命令中也有这些地址和名称，不带反引号检查时，
    说明文字漏写它们也不会使这个测试失败。
    """
    section = _readme_section("调用示例")
    for name in ("http_proxy", "https_proxy", "all_proxy", "HTTP_PROXY", "HTTPS_PROXY",
                 "ALL_PROXY", "no_proxy", "NO_PROXY", "127.0.0.1", "::1", "localhost"):
        assert f"`{name}`" in section, name


@pytest.mark.parametrize("initial, expected", [
    ({}, "127.0.0.1,::1,localhost"),
    ({"no_proxy": "corp.example", "NO_PROXY": "corp.example"},
     "corp.example,127.0.0.1,::1,localhost"),
], ids=["unset", "corp.example"])
def test_readme_no_proxy_commands_keep_existing_value(initial, expected):
    """验证 6.13：用 bash 运行 README 中唯一含 `no_proxy` 的 bash 代码块之后，`no_proxy` 和 `NO_PROXY`
    都是"原值,127.0.0.1,::1,localhost"；原来没有设置这两个变量时，只有这 3 个地址。

    用户照着 README 运行这两行命令，再运行示例。命令不能丢掉用户原有的 no_proxy 设置，否则原来
    不经过代理的地址会改走代理。结果用子进程 printenv 读取，因为 curl 和 Python 示例也是子进程：
    命令没有 export 时，示例读不到新的值，"原来没有设置"的用例失败。
    """
    blocks = [body for _, lang, body in _readme_code_blocks()
              if lang == "bash" and "no_proxy" in body]
    assert len(blocks) == 1
    # 只用测试给定的环境变量：开发者环境中的代理变量和 BASH_ENV 不影响结果，测试进程的环境也不变。
    env = {"PATH": os.environ["PATH"], **initial}
    result = subprocess.run(["bash", "-c", blocks[0] + "\nprintenv no_proxy NO_PROXY"],
                            env=env, stdin=subprocess.DEVNULL, capture_output=True,
                            text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"{expected}\n{expected}\n"


def test_readme_gives_test_commands():
    """验证 6.8：README 给出安装测试依赖、运行 `pytest` 和 `pytest -m integration` 的命令。

    开发者按 README 运行测试来发现回归问题。没有安装命令，pytest 不能运行；
    没有 `pytest -m integration`，开发者不知道怎样运行默认不执行的集成测试。
    """
    commands = {line.strip() for _, lang, body in _readme_code_blocks() if lang == "bash"
                for line in body.split("\n")}
    assert "pip install -r requirements-test.txt" in commands
    assert "pytest" in commands
    assert "pytest -m integration" in commands


def test_readme_names_usage_stats_settings():
    """验证 6.14：「使用统计」一节写出 Framework 设置的 `VLLM_NO_USAGE_STATS=1`、`DO_NOT_TRACK=1` 和
    `HF_HUB_DISABLE_TELEMETRY=1`。

    用户从这一节知道 Framework 关闭了哪些统计功能。用户可以按这些变量名和值核对 Backend_Process 的
    环境变量；名称或值写错时，用户会得到错误的结论。Backend_Process 实际得到这三个值，由
    test_framework_e2e.py 的 test_backend_gets_local_files_and_raw_args 检查。检查带反引号的写法，
    所以 `VLLM_DO_NOT_TRACK=1` 这样的写法不能代替 `DO_NOT_TRACK=1`。
    """
    section = _readme_section("使用统计")
    for text in ("VLLM_NO_USAGE_STATS=1", "DO_NOT_TRACK=1", "HF_HUB_DISABLE_TELEMETRY=1"):
        assert f"`{text}`" in section, text


def test_readme_mentions_every_config_item():
    """验证 7.7：`configs/.env.example` 中的每个 Config_Item 名称都原样（区分大小写）出现在 README 中。

    用户在 `.env` 中看到的每一项都要能在 README 中查到含义和默认值；
    增加或改名配置项时，这个测试提醒同时更新 README。
    """
    text = _readme_text()
    names = [key for _, key, _ in _item_lines()]
    assert names
    missing = [name for name in names
               if not re.search(rf"(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])", text)]
    assert missing == []


@pytest.mark.parametrize("path", sorted((PROJECT_ROOT / "configs").glob(".env*")),
                         ids=lambda path: path.name)
def test_config_profiles_have_no_token_and_valid_arguments(path):
    """验证 1.7、1.8、3.10：共享配置不含令牌、参数可正确拆分，且非豁免模板严格遵守 RFC-0001 命名规范。"""
    cfg = load_config(path, {})
    if cfg.hf_token:
        raise AssertionError(f"{path.name} contains HF_TOKEN")
    split_backend_args(cfg.backend_args)
    if path.name != ".env.example" and ".bak" not in path.name:
        validate_profile_name(path.name[len(".env."):], cfg.backend, cfg.backend_args)
