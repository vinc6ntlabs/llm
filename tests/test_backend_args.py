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
# 3.12：显存比例选项的两个名称。
GMU_NAMES = (GMU, "--device-memory-utilization")
MODEL_DIR = Path("/cache/models--Org--Name/snapshots/0123456789abcdef")
MODEL_ID = "Org/Name"
PORT = 43210
# vllm 的 argv 在 backend_args 之后固定有这 6 个元素。
VLLM_TAIL = ["--served-model-name", MODEL_ID, "--host", "127.0.0.1", "--port", str(PORT)]

_ARG = st.text(st.characters(blacklist_characters="\x00"), max_size=12)


@st.composite
def _gmu_spellings(draw):
    """GMU_NAMES 之一，任意位置的 `-` 都可能换成 `_`，之后可能带 `=` 和值。

    开头的两个 `-` 只在一半的样本中参与替换。它们被换掉时参数不以 `--` 开头，不是显存比例参数；
    只替换名称中间的 `-` 的样本仍是显存比例参数，所以 Property 15 的 (b) 也经常被检查。
    值 `0.5=x` 含 `=`，用于检查只看第一个 `=` 之前的部分。
    """
    name = draw(st.sampled_from(GMU_NAMES))
    prefix = draw(st.sampled_from(["--", "-_", "_-", "__"])) if draw(st.booleans()) else "--"
    body = "".join("_" if char == "-" and draw(st.booleans()) else char for char in name[2:])
    return prefix + body + draw(st.sampled_from(["", "=", "=0.5", "=0.5=x"]))


# 相近但不是显存比例参数的写法（假设 12）：缩写、--config、大小写不同、`-` 的个数不同、多一个字符。
_NEAR_GMU = st.sampled_from([
    "--gpu-memory-util", "--config", "--config=cfg.yaml", "--GPU-memory-utilization",
    "-gpu-memory-utilization", "---gpu-memory-utilization", "--gpu-memory-utilizationx"])
_ARG_LISTS = st.lists(st.one_of(_ARG, _gmu_spellings(), _NEAR_GMU), max_size=8)


def _is_gmu(arg: str) -> bool:
    """3.12 的显存比例参数。与产品代码分开编写，不导入 vllm_adapter 的私有函数。"""
    return arg.startswith("--") and arg.split("=", 1)[0].replace("_", "-") in GMU_NAMES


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
    L 段的位置按 Property 11：transformers 紧跟模型路径；vllm 在 L 中有显存比例参数（3.12 的定义，
    见 _is_gmu）时紧跟模型路径，没有时从模型路径之后的第 3 个元素开始，前面是 3.12 的两个默认参数。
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
    """验证 3.12、3.13：L 中没有显存比例参数（3.12 的定义，见 _is_gmu）时，vllm 适配器在模型路径
    之后依次放入 `--gpu-memory-utilization`、`0.7` 和 L，argv 中只有这一个显存比例参数；L 中有
    显存比例参数时，L 紧跟模型路径，argv 中的显存比例参数恰好是 L 中的那些。末尾总是 Framework 的 6 个参数。

    vLLM 自己的默认比例 0.92 要求几乎全部显存空闲，默认配置在显存被占用时无法启动。
    下划线写法和 --device-memory-utilization 是 vLLM 的同一个选项：不识别它们时，命令行中有两个
    显存比例值，vLLM 的日志与用户写的不一致。缩写、--config、大小写不同和 `-` 的个数不同的写法
    不是显存比例参数（假设 12），把它们当作显存比例参数时会丢掉默认的 0.7。
    """
    argv = _argv(VllmAdapter(), args)
    assert argv[2] == str(MODEL_DIR)
    assert argv[-len(VLLM_TAIL):] == VLLM_TAIL
    gmu_args = [arg for arg in args if _is_gmu(arg)]
    if gmu_args:
        # (b) 没有默认参数：L 紧跟模型路径；argv 中的显存比例参数与 L 中的相同，顺序相同。
        assert argv[3:] == args + VLLM_TAIL
        assert [arg for arg in argv if _is_gmu(arg)] == gmu_args
    else:
        # (a) 两个默认参数相邻，位于模型路径和 L 之间；argv 中只有这一个显存比例参数。
        assert argv[3:] == [GMU, "0.7"] + args + VLLM_TAIL
        assert [arg for arg in argv if _is_gmu(arg)] == [GMU]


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


@pytest.mark.parametrize("value", [
    "--gpu-memory-utilization 0.5",
    "--gpu-memory-utilization=0.5",
    "--gpu_memory_utilization 0.5",
    "--device-memory-utilization=0.5",
    "--gpu_memory-utilization=0.5",
    "--device_memory_utilization 0.5",
])
def test_vllm_user_memory_utilization_arg_suppresses_default(value):
    """验证 3.13：BACKEND_ARGS 中有显存比例参数（两个名称、下划线写法、带 `=` 的写法）时，
    传给 vLLM 的参数在模型路径之后只有拆分结果和 Framework 的 6 个参数，没有加入默认的 0.7。

    这些写法都是 vLLM 的同一个选项，3.13 要求这时只传用户的参数。再加入默认参数时，命令行中有
    两个显存比例值，vLLM 的日志与用户写的不一致；下划线写法还会使 vLLM 输出 `Found duplicate keys` 警告。
    """
    split = split_backend_args(value)
    argv = _argv(VllmAdapter(), split)
    assert argv[3:] == split + VLLM_TAIL
    assert "0.7" not in argv


@pytest.mark.parametrize("value", [
    "--gpu-memory-util 0.5",
    "--config cfg.yaml",
    "--GPU-memory-utilization 0.5",
])
def test_vllm_non_memory_utilization_args_keep_default_first(value):
    """验证 3.12：缩写 `--gpu-memory-util`、`--config` 和大小写不同的 `--GPU-memory-utilization`
    不是显存比例参数（假设 12；3.12 与 vLLM 识别选项的规则一样区分大小写），vllm 适配器仍在
    拆分结果之前加入 `--gpu-memory-utilization 0.7`。

    默认参数必须在用户的参数之前。缩写排在默认参数之后，vLLM 对同一个选项使用最后一次的值，
    所以用户的值生效。`--config` 文件中的选项被 vLLM 插到默认参数之前，文件中的显存比例不生效，
    所以 README 要求用户在 BACKEND_ARGS 中写显存比例参数。把 `--config` 当作显存比例参数时，
    默认的 0.7 被丢掉，文件中没有显存比例的用户会使用 vLLM 的 0.92，在显存被占用时无法启动。
    """
    split = split_backend_args(value)
    argv = _argv(VllmAdapter(), split)
    assert argv[3:] == [GMU, "0.7"] + split + VLLM_TAIL


def test_dflash_json_survives_env_and_backend_argument_parsing():
    """验证 3.5、3.6：DFlash JSON must reach vLLM as one argument.

    Splitting JSON or a draft path containing spaces prevents the engine from
    loading the intended draft model and enabling speculative decoding.
    """
    import json
    from llm_framework.config import parse_env_text

    config = {"method": "dflash", "model": "/cache/draft model",
              "num_speculative_tokens": 7, "attention_backend": "TRITON_ATTN"}
    value = "--speculative-config " + shlex.quote(json.dumps(config))
    values = parse_env_text("BACKEND_ARGS=" + value)
    argv = _argv(VllmAdapter(), split_backend_args(values["BACKEND_ARGS"]))
    position = argv.index("--speculative-config")
    assert json.loads(argv[position + 1]) == config
    assert argv[position + 2:] == VLLM_TAIL
