"""Download the selected, pinned Q8_0 MTP head and verify its checksum."""
import hashlib
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from llm_framework.config import load_config


def main():
    from huggingface_hub import hf_hub_download

    cfg = load_config(ROOT/'.env', {})
    path = Path(hf_hub_download(
        'srmiles/Qwen3.8-9B-Distill-MTP-GGUF',
        'mtp-Qwen3.8-9B-Distill-head-Q8_0.gguf',
        revision='294989f9554b9b916c0daa6256de7b34e46727ae',
        token=cfg.hf_token or False, endpoint=cfg.hf_endpoint or None,
        local_dir=ROOT/'.venv/.llm-framework/models/mtp'))
    assert path.stat().st_size == 2430895552
    with path.open('rb') as stream:
        assert hashlib.file_digest(stream, 'sha256').hexdigest() == \
            'cdc47bb91e8e149c43b3ff86bddd522491f6ef990aeaf9ffecbf9df15db22f80'
    print('Verified:', path.name, path.stat().st_size, flush=True)


if __name__ == '__main__':
    main()
