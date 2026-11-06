"""GGUF download and launch selection must use the same local weight file."""
import pytest

from llm_framework.backends.base import BackendArgsError
from llm_framework.backends.vllm_adapter import VllmAdapter


def test_downloads_only_requested_quantization():
    paths = ['chosen.gguf', 'other.gguf', 'mmproj.gguf', 'model.safetensors']
    adapter = VllmAdapter()
    assert adapter.select_download_set(paths, ['--model-weights', 'chosen.gguf']) == ['chosen.gguf']
    assert adapter.select_download_set(paths, []) == ['model.safetensors']
    with pytest.raises(BackendArgsError, match='--model-weights'):
        adapter.select_download_set(['chosen.gguf', 'other.gguf'], [])


@pytest.mark.parametrize('equals', [False, True])
def test_gguf_file_replaces_snapshot_directory_but_preserves_multimodal_options(tmp_path, equals):
    weights = tmp_path / 'chosen model.gguf'
    weights.touch()
    option = ['--model-weights='+weights.name] if equals else ['--model-weights', weights.name]
    media = ['--model-loader-extra-config', '{"mm_proj":"/cache/vision.gguf"}',
             '--hf-config-path', '/cache/config', '--tokenizer', '/cache/tokenizer',
             '--max-model-len', '262144']
    spec = VllmAdapter().launch_spec(tmp_path, 'Org/Model', 1234, option+media)
    assert spec.argv[2] == str(weights)
    assert str(tmp_path) != spec.argv[2]
    assert spec.argv[-len(media)-6:-6] == media
    if equals:
        assert '--model-weights='+str(weights) in spec.argv
    else:
        assert spec.argv[spec.argv.index('--model-weights')+1] == str(weights)
    assert spec.upstream_model == 'Org/Model'


def test_missing_gguf_does_not_launch_an_empty_snapshot(tmp_path):
    with pytest.raises(BackendArgsError, match='Select a GGUF'):
        VllmAdapter().launch_spec(tmp_path, 'Org/Model', 1234,
                                 ['--model-weights', 'missing.gguf'])


def test_split_gguf_downloads_all_shards_and_starts_at_first(tmp_path):
    shards = ['model-00001-of-00002.gguf', 'model-00002-of-00002.gguf']
    for name in shards:
        (tmp_path/name).touch()
    args = ['--model-weights', shards[1]]
    adapter = VllmAdapter()
    assert adapter.select_download_set(shards+['other.gguf'], args) == shards
    assert adapter.launch_spec(tmp_path, 'Org/Model', 1234, args).argv[2] == str(tmp_path/shards[0])
