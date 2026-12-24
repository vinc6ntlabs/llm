"""Tests for llm_framework.model_cli (background download, safe model switch, Pi binding)."""

from __future__ import annotations

import json
import stat
from pathlib import Path

import pytest

from llm_framework.model_cli import (
    ModelCliError,
    bind_pi_default_to_proxy,
    cmd_switch,
    list_profiles,
    resolve_profile,
    write_switched_env,
)


def _setup_project(tmp_path: Path) -> Path:
    configs = tmp_path / "configs"
    configs.mkdir()
    (configs / ".env.example").write_text(
        "HF_TOKEN=\nHF_ENDPOINT=\nHF_HOME=\nMODEL_ID=Qwen/Example\nBACKEND=vllm\nBACKEND_ARGS=\nHOST=127.0.0.1\nPORT=8000\n",
        encoding="utf-8",
    )
    (configs / ".env.old.bak").write_text(
        "HF_TOKEN=\nMODEL_ID=Old/Bak\nBACKEND=llama\n", encoding="utf-8"
    )
    (configs / ".env.muse-30b-dflash2").write_text(
        "HF_TOKEN=\nHF_ENDPOINT=\nHF_HOME=\nMODEL_ID=stort0/Muse-Glimmer-1.5-30B-Muse\n"
        "BACKEND=muse\nBACKEND_ARGS=--model Muse-Glimmer-1.5-30B.muse --ctx 262144 --spec 15\n"
        "HOST=0.0.0.0\nPORT=8000\n",
        encoding="utf-8",
    )
    (configs / ".env.llama-9b-no").write_text(
        "HF_TOKEN=\nHF_ENDPOINT=\nHF_HOME=\nMODEL_ID=DNR-AI/Qwen3.8-9B-Distill-NVFP4-GGUF\n"
        "BACKEND=llama\nBACKEND_ARGS=--model Qwen3.8-9B-NVFP4.gguf -c 32768\n"
        "HOST=0.0.0.0\nPORT=8000\n",
        encoding="utf-8",
    )
    (configs / ".env.llama-27b-mtp").write_text(
        "HF_TOKEN=\nHF_ENDPOINT=\nHF_HOME=\nMODEL_ID=ISTA-DASLab/Qwen3.8-27B-GSQ-RCO-GGUF\n"
        "BACKEND=llama\nBACKEND_ARGS=--model Qwen3.8-27B-GSQ-RCO-IQ3_XXS-mtp.gguf -c 196608 --spec-type draft-mtp\n"
        "HOST=0.0.0.0\nPORT=8000\n",
        encoding="utf-8",
    )
    return tmp_path


def test_list_and_resolve_profiles_shorthand_and_ambiguity(tmp_path):
    """验证 1.7、1.8：列出 configs/ 可选模型模板并忽略 .env.example 与 .bak，支持唯一关键字匹配并对歧义报错。"""
    root = _setup_project(tmp_path)
    profiles = list_profiles(root)
    assert [p.name for p in profiles] == [
        "llama-27b-mtp",
        "llama-9b-no",
        "muse-30b-dflash2",
    ]
    muse = resolve_profile(root, "muse")
    assert muse.backend == "muse"
    assert muse.context_window == 262144

    # Ambiguous substring must fail loudly instead of silently picking one.
    with pytest.raises(ModelCliError, match="匹配多个模板"):
        resolve_profile(root, "llama")
    with pytest.raises(ModelCliError, match="未找到模型模板"):
        resolve_profile(root, "nonexistent")


def test_write_switched_env_preserves_private_keys_and_backups(tmp_path):
    """验证 1.7、1.8、1.14：切换模型模板时自动备份原 .env 并保留私有 HF_TOKEN/HF_ENDPOINT/HF_HOME 且设 600 权限。"""
    root = _setup_project(tmp_path)
    token = "hf_" + "A1b2C3d4E5f6G7h8I9j0"
    (root / ".env").write_text(
        f"HF_TOKEN={token}\nHF_ENDPOINT=https://hf-mirror.com\nHF_HOME=/data/hf\n"
        "MODEL_ID=Old/Model\nBACKEND=llama\nBACKEND_ARGS=\nHOST=0.0.0.0\nPORT=8000\n",
        encoding="utf-8",
    )
    prof = resolve_profile(root, "muse")
    backup = write_switched_env(root, prof)
    assert backup is not None and backup.is_file()
    assert stat.S_IMODE(backup.stat().st_mode) == 0o600

    new_env = (root / ".env").read_text(encoding="utf-8")
    assert f"HF_TOKEN={token}" in new_env
    assert "HF_ENDPOINT=https://hf-mirror.com" in new_env
    assert "HF_HOME=/data/hf" in new_env
    assert "MODEL_ID=stort0/Muse-Glimmer-1.5-30B-Muse" in new_env
    assert "BACKEND=muse" in new_env
    assert stat.S_IMODE((root / ".env").stat().st_mode) == 0o600


def test_switch_guards_missing_binary_and_uncached_model(tmp_path):
    """验证 2.10、3.10：缺少原生二进制或目标模型未完成缓存时，switch 拒绝中断当前服务并给出明确提示。"""
    root = _setup_project(tmp_path)
    (root / ".env").write_text(
        f"HF_TOKEN=\nHF_HOME={tmp_path / 'hf'}\nMODEL_ID=Old/Model\nBACKEND=vllm\n",
        encoding="utf-8",
    )
    # Missing .venv/bin/muse must fail before modifying .env.
    with pytest.raises(ModelCliError, match="install_muse.sh"):
        cmd_switch(root, "muse")
    assert "Old/Model" in (root / ".env").read_text(encoding="utf-8")

    # Binary present, but model not yet downloaded -> refuse without --allow-download.
    muse_bin = root / ".venv" / "bin" / "muse"
    muse_bin.parent.mkdir(parents=True)
    muse_bin.touch()
    with pytest.raises(ModelCliError, match="尚未完成本地缓存"):
        cmd_switch(root, "muse")
    assert "Old/Model" in (root / ".env").read_text(encoding="utf-8")


def test_bind_pi_default_to_proxy_idempotent_with_backup(tmp_path):
    """验证 1.8：pi-bind 将 Pi 默认配置绑定到 proxy/default，保留原有其他字段并生成备份且幂等。"""
    settings = tmp_path / "settings.json"
    settings.write_text(
        json.dumps(
            {
                "defaultProvider": "llama-cpp",
                "defaultModel": "ISTA-DASLab/Qwen3.8-27B-GSQ-RCO-GGUF",
                "defaultThinkingLevel": "high",
            }
        ),
        encoding="utf-8",
    )
    changed, backup = bind_pi_default_to_proxy(settings)
    assert changed is True
    assert backup is not None and backup.is_file()
    updated = json.loads(settings.read_text(encoding="utf-8"))
    assert updated["defaultProvider"] == "proxy"
    assert updated["defaultModel"] == "default"
    assert updated["defaultThinkingLevel"] == "high"
    assert stat.S_IMODE(settings.stat().st_mode) == 0o600

    # Second call is a clean no-op without extra backup.
    changed2, backup2 = bind_pi_default_to_proxy(settings)
    assert changed2 is False
    assert backup2 is None
