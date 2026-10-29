"""BACKEND_ARGS 拆分和 vllm 默认显存参数的测试（需求 3.5、3.6、3.10、3.12、3.13）。"""

import shlex
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from llm_framework.backends.base import BackendArgsError, split_backend_args
from llm_framework.backends.transformers_adapter import TransformersAdapter
from llm_framework.backends.vllm_adapter import VllmAdapter

GMU = "--gpu-memory-utilization"
MODEL_DIR = Path("/cache/models--Org--Name/snapshots/0123456789abcdef")
MODEL_ID = "Org/Name"
PORT = 43210
# vllm 的 argv 在 backend_args 之后固定有这 6 个元素。
VLLM_TAIL = ["--served-model-name", MODEL_ID, "--host", "127.0.0.1", "--port", str(PORT)]

_ARG = st.text(st.characters(blacklist_characters="\x00"), max_size=12)
# 含显存参数的各种写法，以及容易误判的相近写法。
_GMU_LIKE = st.sampled_from([
    GMU, f"{GMU}=0.5", f"{GMU}=", "0.7", "--gpu_memory_utilization",
    "--gpu_memory_utilization=0.5", f"{GMU}x", f"x{GMU}", "--gpu-memory"])
_ARG_LISTS = st.lists(st.one_of(_ARG, _GMU_LIKE), max_size=8)


def _is_gmu(arg: str) -> bool:
    return arg == GMU or arg.startswith(GMU + "=")


def _argv(adapter, backend_args):
    return adapter.launch_spec(MODEL_DIR, MODEL_ID, PORT, backend_args).argv


# Feature: llm-execution-framework, Property 11: BACKEND_ARGS 往返
@settings(max_examples=100)
@given(args=st.lists(_ARG, max_size=8))
def test_property_11_backend_args_round_trip(args):
    """验证 3.5、3.6：把 L 的每个元素用 shlex.quote 加引号、用空格连接后拆分，得到的列表等于 L；
    两个生产适配器把这些参数连续、按原顺序放在模型路径（vllm 另有默认显存参数）之后。

    用户按 shell 的写法在 BACKEND_ARGS 中给出参数。拆分或顺序出错时，Backend 收到的参数
    与用户写的不同，可能静默地用错误的设置运行，或因参数错位而无法启动。
    vllm 的 L 段前面另有 3.12 的默认显存参数（Property 11 写于 3.12 之前，这里按 3.12 检查）。
    """
    value = " ".join(shlex.quote(arg) for arg in args)
    split = split_backend_args(value)
    assert split == args

    argv = _argv(TransformersAdapter(), split)
    assert argv[2] == str(MODEL_DIR)
    assert argv[3:3 + len(args)] == args

    argv = _argv(VllmAdapter(), split)
    assert argv[2] == str(MODEL_DIR)
    start = 3 if any(_is_gmu(arg) for arg in args) else 5
    assert argv[start:start + len(args)] == args


# Feature: llm-execution-framework, Property 15: vllm 默认显存参数与 BACKEND_ARGS 顺序
@settings(max_examples=100)
@given(args=_ARG_LISTS)
def test_property_15_vllm_default_gpu_memory_utilization(args):
    """验证 3.12、3.13：用户没有用连字符写法指定 --gpu-memory-utilization 时，vllm 适配器在
    BACKEND_ARGS 之前加入 `--gpu-memory-utilization 0.7`；用户指定时只用用户的参数。

    vLLM 自己的默认比例 0.92 要求几乎全部显存空闲，默认配置在显存被占用时无法启动；
    用户指定了比例时，再传默认值会造成重复参数，可能覆盖用户的选择。
    """
    argv = _argv(VllmAdapter(), args)
    assert argv[2] == str(MODEL_DIR)
    assert argv[-len(VLLM_TAIL):] == VLLM_TAIL
    if any(_is_gmu(arg) for arg in args):
        # (b) 没有额外的默认参数：L 段紧跟模型路径，之后就是固定的尾部。
        assert argv[3:] == args + VLLM_TAIL
        assert [arg for arg in argv if _is_gmu(arg)] == [arg for arg in args if _is_gmu(arg)]
    else:
        # (a) 两个默认参数相邻，位于模型路径和 L 段之间，且只有这一处显存参数。
        assert argv[3:] == [GMU, "0.7"] + args + VLLM_TAIL
        assert argv.count(GMU) == 1


@pytest.mark.parametrize("value, reason", [
    ('--max-model-len "4096', "No closing quotation"),
    ("--max-model-len 4096 \\", "No escaped character"),
])
def test_split_backend_args_reports_value_and_reason(value, reason):
    """验证 3.10：BACKEND_ARGS 不能拆分时，错误信息含 BACKEND_ARGS 的值和失败原因。

    用户需要知道是哪个值、为什么不能拆分，才能改正 `.env`；
    只说"参数错误"时，用户要自己猜是引号还是反斜杠的问题。
    """
    with pytest.raises(BackendArgsError) as info:
        split_backend_args(value)
    message = str(info.value)
    assert "BACKEND_ARGS" in message
    assert value in message
    assert reason in message


@pytest.mark.parametrize("value", ["", " ", " \t \r "])
def test_split_backend_args_blank_value_gives_no_args(value):
    """验证 3.5、1.17：BACKEND_ARGS 只含空白时算为空，不向 Backend 传任何额外参数。

    Env_Example 中 BACKEND_ARGS 为空；空白不能变成一个空字符串参数，否则 Backend 会把它
    当作多余的位置参数而拒绝启动。
    """
    assert split_backend_args(value) == []


def test_split_backend_args_does_not_expand():
    """验证 3.5：`$HOME`、`*`、`$(date)` 原样保留，不展开变量、通配符和命令替换。

    展开会使 Backend 收到与用户所写不同的参数；命令替换还会执行 `.env` 中的任意命令。
    """
    assert split_backend_args("$HOME * $(date) '$HOME'") == ["$HOME", "*", "$(date)", "$HOME"]


def test_vllm_user_gpu_memory_utilization_with_equals_sign_suppresses_default():
    """验证 3.13：`--gpu-memory-utilization=0.5` 也算用户已指定，不再加入默认的 0.7。

    这是用户最常用的两种写法之一；不识别时，argv 中会同时有 0.7 和 0.5 两个值。
    """
    argv = _argv(VllmAdapter(), split_backend_args(f"{GMU}=0.5"))
    assert argv[3:] == [f"{GMU}=0.5"] + VLLM_TAIL
    assert "0.7" not in argv


def test_vllm_underscore_spelling_keeps_default_before_user_value():
    """验证 3.12：下划线写法 `--gpu_memory_utilization 0.5` 不算 3.12、3.13 中的参数，
    仍会加入默认参数，并且用户的参数排在默认参数之后。

    vLLM 把两种写法当作同一参数、后出现的值生效。默认参数在前，所以最终生效的是用户的 0.5
    （设计"发现的需求问题"第 12 条）。顺序反过来时用户的值会被默认值覆盖。
    """
    argv = _argv(VllmAdapter(), split_backend_args("--gpu_memory_utilization 0.5"))
    assert argv[3:] == [GMU, "0.7", "--gpu_memory_utilization", "0.5"] + VLLM_TAIL
