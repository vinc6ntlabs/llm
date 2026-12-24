"""Tests for ./model.sh Tab completion script generation, live bash COMPREPLY, and idempotent install."""

from __future__ import annotations

import subprocess
from pathlib import Path

from llm_framework.model_cli import (
    PUBLIC_SUBCOMMANDS,
    generate_completion_script,
    install_completion,
)


def _bash_complete(script: str, cwd: Path, words: list[str]) -> list[str]:
    quoted_words = " ".join(f"'{w}'" for w in words)
    cword = len(words) - 1
    cmd = (
        f"{script}\n"
        f"COMP_WORDS=({quoted_words})\n"
        f"COMP_CWORD={cword}\n"
        "_model_sh_complete\n"
        'printf "%s\\n" "${COMPREPLY[@]}"\n'
    )
    res = subprocess.run(
        ["bash", "-c", cmd],
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    return sorted(line for line in res.stdout.splitlines() if line)


def test_completion_script_lists_public_subcommands_only():
    """验证 1.8：生成的 bash/zsh 补全脚本覆盖全部公开子命令且不包含隐藏内部命令 _download-worker 或已删别名 info。"""
    bash = generate_completion_script("bash")
    zsh = generate_completion_script("zsh")
    for name in PUBLIC_SUBCOMMANDS:
        assert name in bash
        assert name in zsh
    assert "_download-worker" not in bash
    assert "info" not in bash.split('subcommands="', 1)[1].split('"', 1)[0].split()
    assert "bashcompinit" in zsh


def test_bash_completion_live_subcommands_profiles_flags_and_picks(tmp_path: Path):
    """验证 1.8：真实 bash 环境下 ./model.sh 可正确 Tab 补全子命令、RFC-0001 模型名、选项、搜索编号 @N 与代理模型。"""
    configs = tmp_path / "configs"
    configs.mkdir()
    (configs / ".env.example").write_text("MODEL_ID=x\n", encoding="utf-8")
    (configs / ".env.old.bak").write_text("MODEL_ID=x\n", encoding="utf-8")
    (configs / ".env.llama-9b-no").write_text("MODEL_ID=a\n", encoding="utf-8")
    (configs / ".env.basalt-30b-dflash2").write_text("MODEL_ID=b\n", encoding="utf-8")

    cache = tmp_path / ".venv" / ".llm-framework" / "search-results.json"
    cache.parent.mkdir(parents=True)
    cache.write_text('{"results": [{"index": 1}, {"index": 2}]}\n', encoding="utf-8")

    meta = tmp_path / "proxy" / ".runtime" / "models-meta.json"
    meta.parent.mkdir(parents=True)
    meta.write_text('{"models": [{"id": "local-llm"}, {"id": "gemini-helium"}]}\n', encoding="utf-8")

    script = generate_completion_script("bash")

    # 1. Subcommands at position 1
    assert _bash_complete(script, tmp_path, ["./model.sh", ""]) == sorted(PUBLIC_SUBCOMMANDS)
    assert _bash_complete(script, tmp_path, ["./model.sh", "sh"]) == ["show"]

    # 2. Profiles for switch/show (excluding .env.example & .bak)
    assert _bash_complete(script, tmp_path, ["./model.sh", "switch", ""]) == [
        "basalt-30b-dflash2",
        "llama-9b-no",
    ]
    assert _bash_complete(script, tmp_path, ["./model.sh", "show", "ba"]) == ["basalt-30b-dflash2"]

    # 3. Download completes both profiles and @N search picks
    assert _bash_complete(script, tmp_path, ["./model.sh", "download", ""]) == [
        "@1",
        "@2",
        "basalt-30b-dflash2",
        "llama-9b-no",
    ]

    # 4. Option & option-value completion
    assert _bash_complete(script, tmp_path, ["./model.sh", "search", "--backend", ""]) == [
        "all",
        "basalt",
        "llama",
        "muse",
        "vllm",
    ]
    assert _bash_complete(script, tmp_path, ["./model.sh", "use", ""]) == [
        "gemini-helium",
        "local-llm",
    ]
    assert _bash_complete(script, tmp_path, ["./model.sh", "delete", ""]) == [
        "basalt-30b-dflash2",
        "llama-9b-no",
    ]
    assert _bash_complete(script, tmp_path, ["./model.sh", "delete", "--"]) == [
        "--cache-only",
        "--config-only",
        "--dry-run",
        "--force",
        "--yes",
    ]
    assert _bash_complete(script, tmp_path, ["./model.sh", "test", ""]) == [
        "basalt-30b-dflash2",
        "llama-9b-no",
    ]
    assert _bash_complete(script, tmp_path, ["./model.sh", "test", "--mode", ""]) == [
        "quick",
        "standard",
        "stress",
    ]
    assert _bash_complete(script, tmp_path, ["./model.sh", "test", "--"]) == [
        "--json",
        "--mode",
        "--output",
        "--skip-proxy",
        "--skip-vision",
        "--switch",
        "--target-tokens",
    ]


def test_install_completion_is_idempotent(tmp_path: Path):
    """验证 1.8：./model.sh completion --install 幂等写入用户补全目录与 ~/.bash_completion，不重复追加加载行。"""
    comp1, loader1 = install_completion("bash", home=tmp_path)
    assert comp1.is_file()
    assert loader1 is not None and loader1.is_file()
    first_loader_text = loader1.read_text(encoding="utf-8")
    assert str(comp1) in first_loader_text

    comp2, loader2 = install_completion("bash", home=tmp_path)
    assert comp2 == comp1 and loader2 == loader1
    assert loader2.read_text(encoding="utf-8") == first_loader_text
