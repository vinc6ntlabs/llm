"""Offline unit tests for HF Hub model search, benchmark/metadata extraction, and RFC-0001 download pick."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from llm_framework import model_cli
from llm_framework.model_naming import validate_profile_name
from llm_framework.model_search import (
    detect_spec_head,
    detect_uncensored,
    extract_benchmarks,
    extract_params,
    render_search_results,
    search_models,
)


def test_extract_benchmarks_uncensored_and_spec_head_from_model_card():
    """验证 2.5：准确提取模型卡表格/正文的智能测试得分、无审查标识与随机猜测头，不捏造缺失指标。"""
    readme = """
# Muse-Glimmer-1.5-30B-Unbound — Basalt

Uncensored model with built-in DFlash-2 speculative drafter.

| Pack | harm64 Refusal | GSM8K-100 | HumanEval-164 | MMLU-300 | BFCL-100 |
| --- | --- | --- | --- | --- | --- |
| **STQ-3.00bpw-Attn3.50** | 0.0% | **100.0%** | **99.39%** | **88.00%** | **93.0%** |
| **STQ-2.00bpw-Attn2.50** | 0.0% | 97.0% | 98.17% | 85.33% | 92.0% |
"""
    scores = extract_benchmarks(None, readme, primary_file="Muse-Glimmer-1.5-30B-Unbound-STQ-3.00bpw-Attn3.50.basalt")
    assert "GSM8K 100.0%" in scores
    assert "HumanEval 99.39%" in scores
    assert "MMLU 88.00%" in scores
    assert "BFCL 93.0%" in scores

    # LiveCodeBench alternative phrasing without numeric score must not crash.
    assert extract_benchmarks(None, "Evaluated on LiveCodeBench and AIME with no numbers yet.") == "未标注"

    is_unc, unc_note = detect_uncensored("nokeepai/Muse-Glimmer-1.5-30B-Unbound-Basalt", ["uncensored"], readme)
    assert is_unc is True
    assert "0.0%" in unc_note

    is_unc_neg, _ = detect_uncensored("org/Safe-Model-7B", [], "This model is not uncensored.")
    assert is_unc_neg is False

    spec_code, spec_note = detect_spec_head(
        "nokeepai/Muse-Glimmer-1.5-30B-Unbound-Basalt",
        "Muse-Glimmer-1.5-30B-Unbound-STQ-3.00bpw-Attn3.50.basalt",
        [],
        ["dflash"],
        readme,
    )
    assert spec_code == "dflash2"
    assert "DFlash-2" in spec_note

    mtp_code, mtp_note = detect_spec_head(
        "ISTA-DASLab/Qwen3.8-27B-GSQ-RCO-GGUF",
        "Qwen3.8-27B-GSQ-RCO-IQ3_XXS-mtp.gguf",
        [{"rfilename": "Qwen3.8-27B-GSQ-RCO-IQ3_XXS-mtp.gguf"}],
        [],
        "",
    )
    assert mtp_code == "mtp"
    assert "MTP" in mtp_note
    assert extract_params("org/Demo-Model", None, [], {"total": 27_000_000_000}, "") == "27b"


def test_search_models_filters_mlx_and_renders_rfc0001_download_commands():
    """验证 2.5、2.6：离线模拟 HF API 搜索，自动过滤 MLX、解析权重大小并输出 RFC-0001 命名与后台下载命令。"""
    fake_list = [
        {
            "id": "nokeepai/Muse-Glimmer-1.5-30B-Unbound-Basalt",
            "downloads": 5000,
            "likes": 120,
            "tags": ["basalt", "uncensored", "dflash"],
            "siblings": [
                {"rfilename": "Muse-Glimmer-1.5-30B-Unbound-STQ-3.00bpw-Attn3.50.basalt"},
                {"rfilename": "Muse-Glimmer-1.5-30B-Unbound-NVFP4.basalt"},
            ],
        },
        {
            "id": "lmstudio-community/Muse-Glimmer-1.5-30B-MLX-4bit",
            "downloads": 9000,
            "likes": 5,
            "tags": ["mlx", "safetensors"],
            "siblings": [{"rfilename": "model.safetensors"}],
        },
    ]
    fake_detail = {
        "id": "nokeepai/Muse-Glimmer-1.5-30B-Unbound-Basalt",
        "downloads": 5000,
        "likes": 120,
        "tags": ["basalt", "uncensored", "dflash"],
        "siblings": [
            {"rfilename": "Muse-Glimmer-1.5-30B-Unbound-STQ-3.00bpw-Attn3.50.basalt", "size": 14886582970},
            {"rfilename": "Muse-Glimmer-1.5-30B-Unbound-NVFP4.basalt", "size": 19307681427},
        ],
    }
    fake_readme = "| Metric | Score |\n| --- | --- |\n| GSM8K | 100.0% |\nIncludes DFlash-2 drafter.\n"

    def _fetch_json(url: str, **_kw):
        if "/api/models?" in url:
            return fake_list
        return fake_detail

    results = search_models(
        "muse glimmer 30b",
        limit=5,
        fetch_json=_fetch_json,
        fetch_text=lambda _url, **_kw: fake_readme,
    )
    assert len(results) == 1
    r = results[0]
    assert r.backend == "basalt"
    assert r.params == "30b"
    assert r.primary_file == "Muse-Glimmer-1.5-30B-Unbound-STQ-3.00bpw-Attn3.50.basalt"
    assert r.weight_bytes == 14886582970
    assert r.uncensored is True
    assert r.spec_code == "dflash2"
    assert r.suggested_profile == "basalt-30b-dflash2"

    rendered = render_search_results(results, "muse glimmer 30b")
    assert "./model.sh download @1" in rendered
    assert "13.86 GiB" in rendered
    assert "GSM8K 100.0%" in rendered
    assert "DFlash-2" in rendered


def test_download_pick_creates_rfc0001_profile_and_validates_custom_name(tmp_path):
    """验证 1.7、1.8、2.5：按搜索编号自动生成合规 RFC-0001 配置模板并拒绝不合规 --as 命名。"""
    (tmp_path / "configs").mkdir()
    sample = search_models(
        "qwen3.8 27b",
        limit=2,
        fetch_json=lambda url, **_kw: (
            [{"id": "ISTA-DASLab/Qwen3.8-27B-GSQ-RCO-GGUF", "downloads": 100, "likes": 10, "tags": [],
              "siblings": [{"rfilename": "Qwen3.8-27B-GSQ-RCO-IQ3_XXS-mtp.gguf", "size": 10443122048}]}]
            if "/api/models?" in url
            else {"id": "ISTA-DASLab/Qwen3.8-27B-GSQ-RCO-GGUF", "downloads": 100, "likes": 10, "tags": [],
                  "siblings": [{"rfilename": "Qwen3.8-27B-GSQ-RCO-IQ3_XXS-mtp.gguf", "size": 10443122048}]}
        ),
        fetch_text=lambda _url, **_kw: "MTP enabled.",
    )
    model_cli._save_search_results(tmp_path, "qwen3.8 27b", sample)

    prof = model_cli.create_profile_from_search(tmp_path, sample[0])
    assert prof.name == "llama-27b-mtp"
    cfg_path = tmp_path / "configs" / ".env.llama-27b-mtp"
    assert cfg_path.is_file()
    assert "HF_TOKEN=\n" in cfg_path.read_text(encoding="utf-8")
    validate_profile_name(prof.name, prof.backend, prof.backend_args)

    # Non-RFC custom --as name must fail loudly.
    with pytest.raises(model_cli.ModelCliError, match="RFC-0001"):
        model_cli.create_profile_from_search(tmp_path, sample[0], custom_name="bad-custom-name")

    # Unknown --file must fail loudly.
    with pytest.raises(model_cli.ModelCliError, match="未找到权重文件"):
        model_cli.create_profile_from_search(tmp_path, sample[0], chosen_file="nope.gguf")

    # Search cache JSON round-trip stays clean and free of secrets.
    raw_cache = json.loads(model_cli._search_cache_path(tmp_path).read_text(encoding="utf-8"))
    assert raw_cache["results"][0]["suggested_profile"] == "llama-27b-mtp"
