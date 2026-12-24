"""Tests for safe `./model.sh delete` (cache/config cleanup, shared blob safety, active-model guard)."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest

from llm_framework import model_cli
from llm_framework.downloader import _repo_dir


def _make_cached_repo(hub: Path, model_id: str, blob_hex: str, size: int = 1024) -> tuple[Path, Path]:
    """Create a repo dir with a symlink pointing into HF shared hub/blobs/<xx>/<hash>."""
    shared_dir = hub / "blobs" / blob_hex[:2]
    shared_dir.mkdir(parents=True, exist_ok=True)
    shared_blob = shared_dir / blob_hex
    if not shared_blob.exists():
        shared_blob.write_bytes(b"x" * size)
    shared_blob.with_name(blob_hex + ".lock").touch()
    shared_blob.with_name(blob_hex + ".refs").touch()

    repo = _repo_dir(hub, model_id)
    (repo / "blobs").mkdir(parents=True, exist_ok=True)
    (repo / "snapshots" / "rev1").mkdir(parents=True, exist_ok=True)
    rel = os.path.relpath(shared_blob, repo / "blobs")
    link = repo / "blobs" / blob_hex
    if not link.exists():
        link.symlink_to(rel)
    (hub / ".locks" / repo.name).mkdir(parents=True, exist_ok=True)
    return repo, shared_blob


def _write_profile(root: Path, name: str, model_id: str, hf_home: Path,
                   backend: str = "llama", extra_args: str = "--model a.gguf") -> Path:
    configs = root / "configs"
    configs.mkdir(parents=True, exist_ok=True)
    p = configs / f".env.{name}"
    p.write_text(
        f"HF_TOKEN=\nHF_ENDPOINT=\nHF_HOME={hf_home}\n"
        f"MODEL_ID={model_id}\nBACKEND={backend}\nBACKEND_ARGS={extra_args}\nHOST=0.0.0.0\nPORT=8000\n",
        encoding="utf-8",
    )
    return p


def test_delete_removes_exclusive_blobs_and_protects_shared_blobs(tmp_path: Path, monkeypatch):
    """验证 2.5：删除模型时清理本仓库缓存及独占共享 blob，绝不误删被其他模型共用的共享 blob。"""
    hf_home = tmp_path / "hf"
    monkeypatch.setenv("HF_HOME", str(hf_home))
    hub = hf_home / "hub"
    _write_profile(tmp_path, "llama-9b-no", "org/model-a", hf_home)
    _write_profile(tmp_path, "llama-27b-mtp", "org/model-b", hf_home)

    repo_a, excl_blob = _make_cached_repo(hub, "org/model-a", "aa" * 32, size=2048)
    repo_b, other_blob = _make_cached_repo(hub, "org/model-b", "bb" * 32, size=4096)
    # Add one blob shared by BOTH model-a and model-b.
    _, shared_blob = _make_cached_repo(hub, "org/model-a", "cc" * 32, size=1024)
    _make_cached_repo(hub, "org/model-b", "cc" * 32, size=1024)

    # Dry run deletes nothing.
    assert model_cli.cmd_delete(tmp_path, "llama-9b-no", dry_run=True) == 0
    assert repo_a.is_dir() and excl_blob.is_file() and shared_blob.is_file()
    assert (tmp_path / "configs" / ".env.llama-9b-no").is_file()

    # Non-TTY without --yes must refuse loudly.
    with pytest.raises(model_cli.ModelCliError, match="--yes"):
        model_cli.cmd_delete(tmp_path, "llama-9b-no")

    # Confirmed delete removes repo_a, its exclusive blob, and its config, while keeping repo_b & shared_blob intact.
    assert model_cli.cmd_delete(tmp_path, "llama-9b-no", yes=True) == 0
    assert not repo_a.exists()
    assert not excl_blob.exists()
    assert not (tmp_path / "configs" / ".env.llama-9b-no").exists()
    assert repo_b.is_dir()
    assert other_blob.is_file()
    assert shared_blob.is_file()


def test_delete_cache_only_config_only_and_guards(tmp_path: Path, monkeypatch):
    """验证 1.8、2.5：支持 --cache-only 与 --config-only，拒绝误删当前激活/运行中的模型并保护同 MODEL_ID 共享缓存。"""
    hf_home = tmp_path / "hf"
    monkeypatch.setenv("HF_HOME", str(hf_home))
    hub = hf_home / "hub"
    p1 = _write_profile(tmp_path, "llama-9b-no", "org/shared-model", hf_home, extra_args="--model a.gguf -c 32768")
    p2 = _write_profile(tmp_path, "llama-9b-no-alt", "org/shared-model", hf_home, extra_args="--model a.gguf -c 65536")
    repo, blob = _make_cached_repo(hub, "org/shared-model", "dd" * 32, size=1024)

    # Make p1 active in root .env and simulate stopped service.
    (tmp_path / ".env").write_text(p1.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(model_cli, "_probe_local_models", lambda _port: None)

    with pytest.raises(model_cli.ModelCliError, match="激活配置"):
        model_cli.cmd_delete(tmp_path, "llama-9b-no", yes=True)

    # Simulate running service -> even --force refuses until stopped.
    monkeypatch.setattr(model_cli, "_probe_local_models", lambda _port: ["org/shared-model"])
    with pytest.raises(model_cli.ModelCliError, match="正在运行中"):
        model_cli.cmd_delete(tmp_path, "llama-9b-no", yes=True, force=True)

    # Deleting p2 (non-active) while p1 shares the same MODEL_ID preserves the cache directory!
    monkeypatch.setattr(model_cli, "_probe_local_models", lambda _port: None)
    assert model_cli.cmd_delete(tmp_path, "llama-9b-no-alt", yes=True) == 0
    assert not p2.exists()
    assert repo.is_dir() and blob.is_file()

    # Now only p1 uses org/shared-model -> --cache-only with --force clears cache while keeping config template.
    assert model_cli.cmd_delete(tmp_path, "llama-9b-no", cache_only=True, yes=True, force=True) == 0
    assert not repo.exists() and not blob.exists()
    assert p1.is_file()

    # --config-only deletes the config template.
    assert model_cli.cmd_delete(tmp_path, "llama-9b-no", config_only=True, yes=True, force=True) == 0
    assert not p1.exists()


def test_delete_reverts_companion_files_and_pi_entry(tmp_path: Path, monkeypatch):
    """验证 1.8、2.5：删除模型时一并清理独占伴随文件（mmproj/draft/日志）与 ~/.pi/agent/models.json 直连条目，还原至下载前状态。"""
    hf_home = tmp_path / "hf"
    monkeypatch.setenv("HF_HOME", str(hf_home))
    hub = hf_home / "hub"
    configs = tmp_path / "configs"
    configs.mkdir()
    comp_dir = tmp_path / ".venv" / ".llm-framework" / "models"
    comp_dir.mkdir(parents=True)
    mmproj = comp_dir / "demo-mmproj.gguf"
    mmproj.write_bytes(b"m" * 512)

    (configs / ".env.llama-9b-no").write_text(
        f"HF_TOKEN=\nHF_ENDPOINT=\nHF_HOME={hf_home}\n"
        "MODEL_ID=org/demo-9b\nBACKEND=llama\n"
        "BACKEND_ARGS=--model demo.gguf --mmproj .venv/.llm-framework/models/demo-mmproj.gguf\n"
        "HOST=0.0.0.0\nPORT=8000\n",
        encoding="utf-8",
    )
    repo, blob = _make_cached_repo(hub, "org/demo-9b", "ee" * 32, size=1024)
    dl_dir = tmp_path / ".venv" / ".llm-framework" / "downloads"
    dl_dir.mkdir(parents=True)
    (dl_dir / "llama-9b-no.json").write_text('{"state": "done"}\n', encoding="utf-8")
    (dl_dir / "llama-9b-no.log").write_text("done\n", encoding="utf-8")

    pi_models = tmp_path / "models.json"
    pi_models.write_text(
        json.dumps({
            "providers": {
                "llama-cpp": {"models": [{"id": "org/demo-9b"}, {"id": "org/keep-27b"}]},
                "basalt": {"models": [{"id": "org/demo-9b"}]},
                "proxy": {"models": [{"id": "default"}]},
            }
        }),
        encoding="utf-8",
    )

    assert model_cli.cmd_delete(tmp_path, "llama-9b-no", yes=True, pi_models_path=pi_models) == 0
    assert not repo.exists() and not blob.exists()
    assert not mmproj.exists()
    assert not (configs / ".env.llama-9b-no").exists()
    assert not (dl_dir / "llama-9b-no.json").exists()
    assert not (dl_dir / "llama-9b-no.log").exists()

    updated = json.loads(pi_models.read_text(encoding="utf-8"))
    assert [m["id"] for m in updated["providers"]["llama-cpp"]["models"]] == ["org/keep-27b"]
    assert "basalt" not in updated["providers"]
    assert "proxy" in updated["providers"]
    assert stat.S_IMODE(pi_models.stat().st_mode) == 0o600

