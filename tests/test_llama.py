"""Native llama.cpp and GGUF selection regressions."""
import sys
from pathlib import Path

import pytest

from llm_framework.backends.base import BackendArgsError
from llm_framework.backends.llama_adapter import LlamaAdapter, select_gguf


def test_select_quantization_and_all_shards():
    """验证 2.5、2.6：只下载指定量化，分片必须完整，避免下载整个 GGUF 仓库。"""
    shards = ['q/model-00001-of-00002.gguf', 'q/model-00002-of-00002.gguf']
    paths = ['config.json', 'other.gguf', *shards, 'mmproj.gguf', 'model.safetensors']
    assert select_gguf(paths, ['--model', shards[1]]) == shards
    with pytest.raises(BackendArgsError):
        select_gguf(paths, [])
    with pytest.raises(BackendArgsError):
        select_gguf(paths[:-3], ['--model', shards[0]])
    assert select_gguf(['only.gguf', 'mmproj.gguf'], []) == ['only.gguf']


def test_native_server_uses_snapshot_and_framework_address(tmp_path, monkeypatch):
    """验证 3.4、3.5：替换仓库文件名，固定内部地址和模型别名，保留原生参数。"""
    monkeypatch.setattr(sys, 'executable', str(tmp_path / 'python'))
    (tmp_path / 'llama-server').touch()
    model = tmp_path / 'snapshot'
    model.mkdir()
    (model / 'q.gguf').touch()
    args = ['--model=q.gguf', '-ngl', '99', '--port', '1']
    spec = LlamaAdapter().launch_spec(model, 'Org/Model', 1234, args)
    assert spec.argv == [str(tmp_path / 'llama-server'), '-ngl', '99', '--port', '1',
                         '--model', str(model / 'q.gguf'), '--alias', 'Org/Model',
                         '--host', '127.0.0.1', '--port', '1234']
    assert spec.upstream_model == 'Org/Model'
    assert spec.health_path == '/health'


def test_missing_native_binary_reports_install_command(tmp_path, monkeypatch):
    """验证 3.10：原生程序缺失时给出安装命令，避免不可理解的启动异常。"""
    monkeypatch.setattr(sys, 'executable', str(tmp_path / 'python'))
    with pytest.raises(BackendArgsError, match='install_llama.sh'):
        LlamaAdapter().launch_spec(tmp_path, 'Org/Model', 1234, [])


def test_dflash_keeps_draft_separate_from_target_and_preserves_vision(tmp_path, monkeypatch):
    """A DFlash draft must not replace the target GGUF or remove vision/context options."""
    monkeypatch.setattr(sys, 'executable', str(tmp_path / 'python'))
    (tmp_path / 'llama-server').touch()
    model = tmp_path / 'snapshot'
    model.mkdir()
    (model / 'target.gguf').touch()
    draft = str(tmp_path / 'draft model.gguf')
    args = ['--model', 'target.gguf', '--spec-type', 'draft-dflash',
            '--model-draft', draft, '--spec-draft-n-max', '15',
            '-fa', 'on', '-c', '262144', '--mmproj', 'vision.gguf']
    assert LlamaAdapter().select_download_set(['target.gguf'], args) == ['target.gguf']
    spec = LlamaAdapter().launch_spec(model, 'Org/Model', 1234, args)
    assert spec.argv == [str(tmp_path / 'llama-server'), *args[2:],
                         '--model', str(model / 'target.gguf'), '--alias', 'Org/Model',
                         '--host', '127.0.0.1', '--port', '1234']
