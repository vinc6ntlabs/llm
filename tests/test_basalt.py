"""Native jesdga95/basalt adapter, .basalt pack selection, and control-vector path resolution regressions."""
import sys
from pathlib import Path

import pytest

from llm_framework.backends import basalt_adapter
from llm_framework.backends.basalt_adapter import BasaltAdapter, select_basalt
from llm_framework.backends.base import BackendArgsError


def test_select_basalt_pack_explicit_and_single():
    """验证 2.5、2.6：只下载选中的 .basalt 量化包（不下载同仓其他档位），单包仓库可省略 --model。"""
    single = ['README.md', 'Muse-Glimmer-1.5-30B-STQ-3.00bpw-Attn3.50.basalt']
    assert select_basalt(single, []) == ['Muse-Glimmer-1.5-30B-STQ-3.00bpw-Attn3.50.basalt']

    multi = [
        'README.md',
        'Muse-Glimmer-1.5-30B-STQ-2.00bpw-Attn2.50.basalt',
        'Muse-Glimmer-1.5-30B-STQ-2.50bpw-Attn3.00.basalt',
        'Muse-Glimmer-1.5-30B-STQ-3.00bpw-Attn3.50.basalt',
        'Muse-Glimmer-1.5-30B-STQ-3.50bpw-Attn4.00.basalt',
    ]
    assert select_basalt(
        multi, ['--model', 'Muse-Glimmer-1.5-30B-STQ-3.00bpw-Attn3.50.basalt']
    ) == ['Muse-Glimmer-1.5-30B-STQ-3.00bpw-Attn3.50.basalt']
    assert select_basalt(
        multi, ['--model=Muse-Glimmer-1.5-30B-STQ-3.00bpw-Attn3.50.basalt']
    ) == ['Muse-Glimmer-1.5-30B-STQ-3.00bpw-Attn3.50.basalt']
    with pytest.raises(BackendArgsError):
        select_basalt(multi, [])
    with pytest.raises(BackendArgsError):
        select_basalt(multi, ['--model', 'missing.basalt'])
    with pytest.raises(BackendArgsError):
        select_basalt(multi, ['--model', multi[1], '--model', multi[2]])


def test_basalt_launch_spec_for_unbound_192k_and_optional_cvec(tmp_path, monkeypatch):
    """验证 3.4、3.5：正确拼装 Unbound STQ 192K/NVFP4/DFlash-2/动态视觉启动命令并固定内部地址，且保留可选 Control Vector 绝对路径解析。"""
    monkeypatch.setattr(sys, 'executable', str(tmp_path / 'python'))
    monkeypatch.setattr(basalt_adapter, 'PROJECT_ROOT', tmp_path)
    (tmp_path / 'basalt').touch()

    model = tmp_path / 'snapshot'
    model.mkdir()
    pack = 'Muse-Glimmer-1.5-30B-Unbound-STQ-3.00bpw-Attn3.50.basalt'
    (model / pack).touch()

    args = [
        '--model', pack,
        '--max-running', '1',
        '--max-context', '327680',
        '--kv', 'nvfp4',
        '--spec', '16',
        '--vision', 'dynamic',
        '--media-cache',
        '--fit-max-tokens',
        '--vram-reserve-mib', '384',
        '--reasoning-effort', 'high',
    ]
    spec = BasaltAdapter().launch_spec(model, 'nokeepai/Muse-Glimmer-1.5-30B-Unbound-Basalt', 43210, args)
    assert spec.argv == [
        str(tmp_path / 'basalt'), 'serve', str(model / pack),
        '--max-running', '1',
        '--max-context', '327680',
        '--kv', 'nvfp4',
        '--spec', '16',
        '--vision', 'dynamic',
        '--media-cache',
        '--fit-max-tokens',
        '--vram-reserve-mib', '384',
        '--reasoning-effort', 'high',
        '--health-loading', '503',
        '--alias', 'nokeepai/Muse-Glimmer-1.5-30B-Unbound-Basalt',
        '--host', '127.0.0.1',
        '--port', '43210',
    ]
    assert spec.upstream_model == 'nokeepai/Muse-Glimmer-1.5-30B-Unbound-Basalt'
    assert spec.health_path == '/health'

    cvec_rel = '.venv/.llm-framework/models/custom.gguf'
    cvec_abs = tmp_path / cvec_rel
    cvec_abs.parent.mkdir(parents=True)
    cvec_abs.touch()
    cvec_spec = BasaltAdapter().launch_spec(
        model, 'Org/Model', 43210,
        ['--model', pack, '--control-vector-scaled', f'{cvec_rel}:1.0'],
    )
    assert '--control-vector-scaled' in cvec_spec.argv
    assert f'{cvec_abs.resolve()}:1.0' in cvec_spec.argv


def test_basalt_missing_binary_and_cvec_report_install_command(tmp_path, monkeypatch):
    """验证 3.10：缺失 basalt 二进制或 Control Vector 文件时明确提示运行 scripts/install_basalt.sh。"""
    monkeypatch.setattr(sys, 'executable', str(tmp_path / 'python'))
    monkeypatch.setattr(basalt_adapter, 'PROJECT_ROOT', tmp_path)
    with pytest.raises(BackendArgsError, match='install_basalt.sh'):
        BasaltAdapter().launch_spec(tmp_path, 'Org/Model', 1234, [])

    (tmp_path / 'basalt').touch()
    model = tmp_path / 'snapshot'
    model.mkdir()
    (model / 'a.basalt').touch()
    with pytest.raises(BackendArgsError, match='install_basalt.sh'):
        BasaltAdapter().launch_spec(
            model, 'Org/Model', 1234,
            ['--model', 'a.basalt', '--control-vector-scaled', 'missing.gguf:1.0'],
        )


def test_stop_recognizes_orphaned_basalt_server(tmp_path, monkeypatch):
    """验证 4.9、4.11：Framework 异常退出后，stop 能识别本项目遗留的 basalt serve 与引擎进程。"""
    from llm_framework import stop

    root = tmp_path / 'project'
    basalt_bin = root / '.venv' / 'bin' / 'basalt'
    basalt_inner = root / '.venv' / '.llm-framework' / 'basalt-8fbd145edc' / 'bin' / 'basalt'
    monkeypatch.setattr(stop, '_read_environ_entries', lambda _p: set())
    monkeypatch.setattr(stop, '_read_cwd', lambda _p: root)

    monkeypatch.setattr(stop, '_read_argv', lambda _p: [str(basalt_bin), 'serve', 'a.basalt'])
    assert stop._is_project_backend(Path('/proc/999999'), root) is True

    monkeypatch.setattr(stop, '_read_argv', lambda _p: [str(basalt_inner), '--serve', '--model', 'a.basalt'])
    assert stop._is_project_backend(Path('/proc/999999'), root) is True

    monkeypatch.setattr(stop, '_read_argv', lambda _p: [str(basalt_bin), 'doctor'])
    assert stop._is_project_backend(Path('/proc/999999'), root) is False
