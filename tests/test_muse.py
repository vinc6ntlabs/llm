"""Native stort0/muse adapter and .muse model pack selection regressions."""
import sys
from pathlib import Path

import pytest

from llm_framework.backends.base import BackendArgsError
from llm_framework.backends.muse_adapter import MuseAdapter, select_muse


def test_select_muse_pack_explicit_and_single():
    """验证 2.5、2.6：只下载选中的 .muse 模型包，单包仓库可省略 --model，多包仓库必须明确指定。"""
    paths = ['README.md', '.gitattributes', 'Muse-Glimmer-1.5-30B.muse']
    assert select_muse(paths, []) == ['Muse-Glimmer-1.5-30B.muse']
    assert select_muse(paths, ['--model', 'Muse-Glimmer-1.5-30B.muse']) == ['Muse-Glimmer-1.5-30B.muse']
    assert select_muse(paths, ['--model=Muse-Glimmer-1.5-30B.muse']) == ['Muse-Glimmer-1.5-30B.muse']

    multi = ['a.muse', 'b.muse', 'README.md']
    assert select_muse(multi, ['--model', 'b.muse']) == ['b.muse']
    with pytest.raises(BackendArgsError):
        select_muse(multi, [])
    with pytest.raises(BackendArgsError):
        select_muse(multi, ['--model', 'missing.muse'])
    with pytest.raises(BackendArgsError):
        select_muse(multi, ['--model', 'a.muse', '--model', 'b.muse'])
    with pytest.raises(BackendArgsError):
        select_muse(multi, ['--model'])


def test_muse_launch_spec_uses_snapshot_and_262k_args(tmp_path, monkeypatch):
    """验证 3.4、3.5：替换仓库内 .muse 文件名为本地路径，透传 262K 上下文和 DFlash 参数，并固定内部监听地址。"""
    monkeypatch.setattr(sys, 'executable', str(tmp_path / 'python'))
    (tmp_path / 'muse').touch()
    model = tmp_path / 'snapshot'
    model.mkdir()
    (model / 'Muse-Glimmer-1.5-30B.muse').touch()

    args = ['--model=Muse-Glimmer-1.5-30B.muse', '--ctx', '262144', '--spec', '15', '--port', '1']
    assert MuseAdapter().select_download_set(
        ['README.md', 'Muse-Glimmer-1.5-30B.muse'], args
    ) == ['Muse-Glimmer-1.5-30B.muse']

    spec = MuseAdapter().launch_spec(model, 'stort0/Muse-Glimmer-1.5-30B-Muse', 43210, args)
    assert spec.argv == [
        str(tmp_path / 'muse'),
        '--ctx', '262144', '--spec', '15', '--port', '1',
        '--model', str(model / 'Muse-Glimmer-1.5-30B.muse'),
        '--serve', '--served-model-name', 'stort0/Muse-Glimmer-1.5-30B-Muse',
        '--host', '127.0.0.1', '--port', '43210',
    ]
    assert spec.upstream_model == 'stort0/Muse-Glimmer-1.5-30B-Muse'
    assert spec.health_path == '/health'


def test_muse_missing_binary_reports_install_command(tmp_path, monkeypatch):
    """验证 3.10：原生 muse 程序缺失时给出 scripts/install_muse.sh 安装命令，避免晦涩启动失败。"""
    monkeypatch.setattr(sys, 'executable', str(tmp_path / 'python'))
    with pytest.raises(BackendArgsError, match='install_muse.sh'):
        MuseAdapter().launch_spec(tmp_path, 'stort0/Muse-Glimmer-1.5-30B-Muse', 1234, [])


def test_stop_recognizes_orphaned_muse_server(tmp_path, monkeypatch):
    """验证 4.9、4.11：Framework 异常退出后，stop 仍能识别本项目遗留的 .venv/bin/muse --serve 进程，不误判普通命令。"""
    from llm_framework import stop

    root = tmp_path / 'project'
    muse_bin = root / '.venv' / 'bin' / 'muse'
    monkeypatch.setattr(stop, '_read_environ_entries', lambda _p: set())
    monkeypatch.setattr(stop, '_read_cwd', lambda _p: root)

    monkeypatch.setattr(stop, '_read_argv', lambda _p: [str(muse_bin), '--model', 'a.muse', '--serve', '--port', '8000'])
    assert stop._is_project_backend(Path('/proc/999999'), root) is True

    # Interactive CLI chat without --serve must not be misidentified as a server.
    monkeypatch.setattr(stop, '_read_argv', lambda _p: [str(muse_bin), 'a.muse'])
    assert stop._is_project_backend(Path('/proc/999999'), root) is False
