"""Tests for RFC-0001 model configuration naming validation and generation."""

from __future__ import annotations

import pytest

from llm_framework.model_naming import (
    detect_spec_from_args,
    normalize_params,
    parse_profile_name,
    suggest_profile_name,
    validate_profile_name,
)


def test_parse_and_validate_rfc0001_valid_names():
    """验证 1.8、3.10：合法三段式及冲突变体名通过 RFC-0001 语法与后端/推测解码一致性校验。"""
    p = parse_profile_name("llama-9b-no")
    assert (p.backend, p.params, p.spec, p.variant) == ("llama", "9b", "no", None)

    p_moe = parse_profile_name("vllm-35ba3b-mtp-fp8")
    assert (p_moe.backend, p_moe.params, p_moe.spec, p_moe.variant) == ("vllm", "35ba3b", "mtp", "fp8")

    validate_profile_name("llama-9b-no", "llama", "--model m.gguf -c 32768")
    validate_profile_name("llama-27b-mtp", "llama", "--model m.gguf --spec-type draft-mtp")
    validate_profile_name("basalt-30b-dflash2", "basalt", "--model m.basalt --spec 16 --kv nvfp4")
    validate_profile_name("basalt-30b-no", "basalt", "--model m.basalt --spec 0")
    validate_profile_name(
        "vllm-20b-dflash",
        "vllm",
        '--speculative-config \'{"method":"dflash","num_speculative_tokens":7}\'',
    )
    validate_profile_name("vllm-180b-no", "vllm", "--quantization modelopt")


def test_validate_rfc0001_rejects_bad_syntax_or_mismatch():
    """验证 1.8、3.10：非 RFC-0001 规范命名、后端不匹配或推测解码段与参数矛盾时明确报错阻断。"""
    for bad in ("qwen3.8-9b-nvfp4-llama", "LLAMA-9B-NO", "llama-big-no", "unknown-9b-no", "llama-9b-magic"):
        with pytest.raises(ValueError, match="RFC-0001"):
            parse_profile_name(bad)

    with pytest.raises(ValueError, match="不一致"):
        validate_profile_name("vllm-9b-no", "llama", "--model a.gguf")

    with pytest.raises(ValueError, match="推测解码段"):
        validate_profile_name("llama-27b-no", "llama", "--model a.gguf --spec-type draft-mtp")

    with pytest.raises(ValueError, match="推测解码段"):
        validate_profile_name("basalt-30b-dflash2", "basalt", "--model a.basalt --spec 0")


def test_normalize_params_and_suggest_profile_name_collision_handling():
    """验证 1.8：参数量规范化与无冲突三段生成、有冲突自动追加短变体后缀（RFC-0001）。"""
    assert normalize_params("Muse-Glimmer-1.5-30B-Unbound") == "30b"
    assert normalize_params("Qwen4-35B-A3B-Instruct") == "35ba3b"
    assert normalize_params("Qwen2.5-0.5B") == "0.5b"

    assert detect_spec_from_args("vllm", "") == {"no"}
    assert suggest_profile_name("llama", "9B", "no") == "llama-9b-no"
    assert (
        suggest_profile_name("basalt", "30B", "dflash2", existing_names=["basalt-30b-dflash2"], variant_hint="nokeepai")
        == "basalt-30b-dflash2-nokeepai"
    )
    assert (
        suggest_profile_name(
            "basalt",
            "30B",
            "dflash2",
            existing_names=["basalt-30b-dflash2", "basalt-30b-dflash2-nokeepai"],
            variant_hint="nokeepai",
        )
        == "basalt-30b-dflash2-v2"
    )
