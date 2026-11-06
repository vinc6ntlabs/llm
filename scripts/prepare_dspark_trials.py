"""Download only the three selected DSpark drafts and verify pinned checksums."""
import hashlib
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from llm_framework.config import load_config

GGUF_REPO = 'Anbeeld/Qwen3.8-27B-DSpark-GGUF'
LITHOS_REPO = 'LithosAI/Qwen3.8-27B-DSpark-NVFP4'
FILES = [
    (GGUF_REPO, '77843de41a67edb1c6294d641ea38fa78f9c8124',
     'Qwen3.8-27B-DSpark-Q2_K.gguf', 682687168,
     '5e3baf04207a673367e15bb49bc59d5b313d9979d5e909f4ef88704ba4b84b2e'),
    (GGUF_REPO, '77843de41a67edb1c6294d641ea38fa78f9c8124',
     'Qwen3.8-27B-DSpark-Q4_K_M.gguf', 1104595648,
     '02307a130d58ad478996c640753f2fe5f813f548c48e1881b7df56506ca7d545'),
    (LITHOS_REPO, 'b169bc4c8dc805a9e6178fa82f6a7b84b169a457',
     'model-00001.safetensors', 533870726,
     'e99ca354a8e212e71b2ba39f2f4e5a956b3c0824cc7cec6a357dcd92a1b7aaae'),
    (LITHOS_REPO, 'b169bc4c8dc805a9e6178fa82f6a7b84b169a457',
     'model-00002.safetensors', 439479068,
     '03a43dd42f462d707fbf72d0128d01710da5a5c4a7ec6d1a417ac87c636c5a86'),
    (LITHOS_REPO, 'b169bc4c8dc805a9e6178fa82f6a7b84b169a457',
     'model-00003.safetensors', 162908708,
     'dc310c2cfeb640a10ebe821d8aaf7ed00ccb405efd268bd6d4e7722869e4a642'),
]


def main():
    from huggingface_hub import hf_hub_download

    cfg = load_config(ROOT/'.env', {})
    for repo, revision, name, size, digest in FILES:
        directory = ROOT/'.venv/.llm-framework/models/dspark-trials'/repo.split('/')[0]
        target = Path(hf_hub_download(repo, name, revision=revision,
                      token=cfg.hf_token or False, endpoint=cfg.hf_endpoint or None,
                      local_dir=directory))
        assert target.stat().st_size == size
        with target.open('rb') as stream:
            assert hashlib.file_digest(stream, 'sha256').hexdigest() == digest
        print('Verified', repo, name, flush=True)
    for name in ['config.json', 'conversion.json', 'model.safetensors.index.json']:
        hf_hub_download(LITHOS_REPO, name, revision=FILES[-1][1],
                        token=cfg.hf_token or False, endpoint=cfg.hf_endpoint or None,
                        local_dir=ROOT/'.venv/.llm-framework/models/dspark-trials/LithosAI')


if __name__ == '__main__':
    main()
