"""Tests for model_inspect (`./model.sh list` and `./model.sh show`)."""

from __future__ import annotations

import json
from pathlib import Path

from llm_framework import model_cli
from llm_framework.model_inspect import inspect_model_params, render_model_show


def test_inspect_basalt_params_with_and_without_ffmpeg():
    """验证 1.8、3.4：准确解析 Basalt 的上下文、最大单次输出、DFlash-2、NVFP4 KV 以及动态视觉/动态视频（区分 FFmpeg 可用性）。"""
    args = (
        "--model Muse-Glimmer-1.5-30B-Unbound-STQ-3.00bpw-Attn3.50.basalt "
        "--max-running 1 --max-context 327680 --kv nvfp4 --spec 16 "
        "--vision dynamic --media-cache --fit-max-tokens --vram-reserve-mib 384 --reasoning-effort high"
    )
    no_ff = inspect_model_params(
        profile="basalt-30b-dflash2",
        model_id="nokeepai/Muse-Glimmer-1.5-30B-Unbound-Basalt",
        backend="basalt",
        backend_args=args,
        has_ffmpeg=lambda: False,
    )
    assert no_ff.context_window == 327680
    assert no_ff.max_tokens == 262144
    assert "DFlash-2" in no_ff.speculative
    assert no_ff.kv_short == "nvfp4"
    assert "dynamic" in no_ff.vision
    assert "FFmpeg" in no_ff.dynamic_video
    assert no_ff.fit_max_tokens is True
    assert "Pinned RAM" in no_ff.memory_and_batch

    with_ff = inspect_model_params(
        profile="basalt-30b-dflash2",
        model_id="nokeepai/Muse-Glimmer-1.5-30B-Unbound-Basalt",
        backend="basalt",
        backend_args=args + " --video-max-tokens 4096",
        has_ffmpeg=lambda: True,
    )
    assert "已开启" in with_ff.dynamic_video
    assert "4096" in with_ff.dynamic_video
    assert with_ff.video_short == "动态图+视频"


def test_inspect_llama_and_muse_params():
    """验证 1.8、3.4：准确解析 llama.cpp 的 MTP/KV/mmproj 视觉参数与 muse 的纯文本 HTTP 限制。"""
    llama = inspect_model_params(
        profile="llama-27b-mtp",
        model_id="ISTA-DASLab/Qwen3.8-27B-GSQ-RCO-GGUF",
        backend="llama",
        backend_args=(
            "--model Qwen3.8-27B-GSQ-RCO-IQ3_XXS-mtp.gguf -c 196608 -np 1 -ngl 99 "
            "--mmproj-url https://example.com/mmproj-Qwen3.8-27B-BF16.gguf --no-mmproj-offload "
            "-fa on -ctk q4_0 -ctv q4_0 --spec-type draft-mtp --spec-draft-n-max 3 "
            "--temp 0.6 --top-p 0.95 --top-k 20 --reasoning on --reasoning-effort low --no-reasoning-preserve --reasoning-budget 2048"
        ),
    )
    assert llama.context_window == 196608
    assert llama.max_tokens == 196608
    assert "draft-mtp" in llama.speculative
    assert llama.kv_short == "q4_0"
    assert "CPU 驻留" in llama.vision
    assert "不支持动态视频" in llama.dynamic_video
    assert "temp=0.6" in llama.sampling
    assert "reasoning=on" in llama.reasoning
    assert "preserve=off" in llama.reasoning
    assert "budget=2048" in llama.reasoning

    muse = inspect_model_params(
        profile="muse-30b-dflash2",
        model_id="stort0/Muse-Glimmer-1.5-30B-Muse",
        backend="muse",
        backend_args="--model Muse-Glimmer-1.5-30B.muse --ctx 262144 --spec 15",
    )
    assert muse.context_window == 262144
    assert muse.max_tokens == 65536
    assert muse.video_short == "关"
    assert "仅文本" in muse.vision


def test_cli_list_and_show_json_and_text(tmp_path: Path, capsys):
    """验证 1.8：./model.sh list 与 ./model.sh show 支持展示全部本地/代理模型及当前配置参数（含 --json 输出）。"""
    configs = tmp_path / "configs"
    configs.mkdir()
    (configs / ".env.basalt-30b-dflash2").write_text(
        "HF_TOKEN=\nHF_ENDPOINT=\nHF_HOME=\n"
        "MODEL_ID=nokeepai/Muse-Glimmer-1.5-30B-Unbound-Basalt\n"
        "BACKEND=basalt\n"
        "BACKEND_ARGS=--model pack.basalt --max-context 327680 --kv nvfp4 --spec 16 --vision dynamic\n"
        "HOST=0.0.0.0\nPORT=8000\n",
        encoding="utf-8",
    )
    (tmp_path / ".env").write_text(
        (configs / ".env.basalt-30b-dflash2").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    runtime = tmp_path / "proxy" / ".runtime"
    runtime.mkdir(parents=True)
    (runtime / "models-meta.json").write_text(
        json.dumps({
            "aliases": [{"alias": "default", "effective": "local-llm", "fallback": False, "reason": ""}],
            "models": [
                {"id": "local-llm", "name": "Local", "contextWindow": 327680, "maxTokens": 262144, "input": ["text", "image"]},
                {"id": "gemini-helium", "name": "Gemini Helium", "contextWindow": 1048576, "maxTokens": 65536, "input": ["text", "image"]},
            ],
        }),
        encoding="utf-8",
    )

    assert model_cli.main(["list"], root=tmp_path) == 0
    out_list = capsys.readouterr().out
    assert "basalt-30b-dflash2" in out_list
    assert "320K" in out_list
    assert "256K" in out_list
    assert "gemini-helium" in out_list

    assert model_cli.main(["list", "--json"], root=tmp_path) == 0
    list_doc = json.loads(capsys.readouterr().out)
    assert list_doc["local_models"][0]["active"] is True
    assert list_doc["local_models"][0]["max_tokens"] == 262144
    assert len(list_doc["proxy_models"]) == 2

    assert model_cli.main(["show"], root=tmp_path) == 0
    out_show = capsys.readouterr().out
    assert "上下文长度" in out_show
    assert "最大单次输出" in out_show
    assert "动态视频支持" in out_show
    assert "default  -> local-llm" in out_show

    assert model_cli.main(["show", "basalt", "--json"], root=tmp_path) == 0
    show_doc = json.loads(capsys.readouterr().out)
    assert show_doc["profile"] == "basalt-30b-dflash2"
    assert show_doc["context_window"] == 327680
    assert show_doc["max_tokens"] == 262144

    rendered = render_model_show(
        inspect_model_params(profile="basalt-30b-dflash2", model_id="m", backend="basalt", backend_args="--max-context 327680"),
        is_active_env=False,
        cache_state="cached",
    )
    assert "configs/.env.basalt-30b-dflash2" in rendered
