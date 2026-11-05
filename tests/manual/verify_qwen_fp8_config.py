"""Check the 16GB FP8 profile against installed vLLM without starting an engine.

Run .venv/bin/python tests/manual/verify_qwen_fp8_config.py.
"""
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from llm_framework.config import load_config
from llm_framework.backends.base import split_backend_args
from vllm.engine.arg_utils import EngineArgs
from vllm.entrypoints.launchers.cli_args import make_arg_parser
from vllm.utils.argparse_utils import FlexibleArgumentParser
from vllm.v1.worker.gpu.cudagraph_utils import _init_minimal_kv_cache_for_profiling
from vllm.v1.core.kv_cache_utils import _check_enough_kv_cache_memory


def main():
    cfg = load_config(ROOT / 'configs/.env.qwen3.8-9b-distill-fp8', {})
    cli = make_arg_parser(FlexibleArgumentParser()).parse_args(split_backend_args(cfg.backend_args))
    engine = EngineArgs.from_cli_args(cli)
    assert engine.max_model_len == 32768
    assert engine.gpu_memory_utilization == 0.94
    # Replay startup measurements; this is not a new GPU measurement.
    gib = 2**30
    needed, available = int(1.11 * gib), int(1.04 * gib)
    try:
        _check_enough_kv_cache_memory(available, lambda: needed, 32768, lambda _: 30624)
    except ValueError:
        pass
    else:
        raise AssertionError('The recorded 92% budget must fail the 32K guard')
    additional = int((engine.gpu_memory_utilization - 0.92) * 15.47 * gib)
    _check_enough_kv_cache_memory(available + additional, lambda: needed, 32768, lambda _: 30624)
    assert available + additional - needed > int(0.2 * gib)
    assert engine.max_num_seqs == 2
    assert engine.max_num_batched_tokens == 2048
    assert engine.compilation_config.cudagraph_capture_sizes == [1, 2]
    assert engine.compilation_config.max_cudagraph_capture_size == 2
    assert engine.enforce_eager is False
    assert not engine.language_model_only
    assert engine.performance_mode == 'interactivity'
    assert engine.override_generation_config == {
        'temperature': 0.6, 'top_p': 0.95, 'top_k': 20,
        'min_p': 0.0, 'presence_penalty': 0.0, 'repetition_penalty': 1.0}
    assert cli.enable_auto_tool_choice and cli.tool_call_parser == 'qwen3_coder'
    assert cli.reasoning_parser == 'qwen3'
    # Exercise the failing vLLM path with a fake allocator: validate its block
    # count without loading model weights or allocating GPU memory.
    def blocks_for(sequences, capture):
        allocated = []
        runner = SimpleNamespace(
            max_num_reqs=sequences,
            compilation_config=SimpleNamespace(max_cudagraph_capture_size=capture),
            cache_config=SimpleNamespace(num_gpu_blocks_override=None),
            vllm_config=None, get_kv_cache_spec=lambda: {},
            initialize_kv_cache=lambda config, **kw: allocated.append(config.num_blocks))
        def config(*args, **kwargs):
            return SimpleNamespace(num_blocks=runner.cache_config.num_gpu_blocks_override)
        with patch('vllm.v1.core.kv_cache_utils.get_kv_cache_groups', return_value=[]), \
             patch('vllm.v1.core.kv_cache_utils.get_kv_cache_config_from_groups', side_effect=config):
            _init_minimal_kv_cache_for_profiling(runner)
        assert runner.cache_config.num_gpu_blocks_override is None
        return allocated[0]
    assert blocks_for(256, 512) == 256
    assert blocks_for(engine.max_num_seqs, engine.compilation_config.max_cudagraph_capture_size) == 2
    active = load_config(ROOT / '.env', {})
    if active.model_id == cfg.model_id and active.backend == cfg.backend:
        assert active.backend_args == cfg.backend_args
    assert not cfg.hf_token
    print('PASS: installed CLI accepts profile; profiling cache blocks 256 -> 2; log-based KV budget guard passes; no engine started')


if __name__ == '__main__':
    main()
