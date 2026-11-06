"""Cache and verify a pinned Qwen3.5-9B DFlash GGUF for a compatibility trial."""
import hashlib
from pathlib import Path
import sys

REPO = 'Anbeeld/Qwen3.5-9B-DFlash-GGUF'
REVISION = '9bb5f9196eee5804fb7dd5c597726543989ee09f'
NAME = 'qwen35-9b-dflash-Q4_K_M.gguf'
SIZE = 765959872
SHA256 = '56bf9df07d6f8b140c818d387d4758530bee1ba18f10d54982dba602471035e7'
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from llm_framework.config import load_config


def main():
    from huggingface_hub import hf_hub_download

    cfg = load_config(ROOT/'.env', {})
    target = Path(hf_hub_download(REPO, NAME, revision=REVISION,
                  token=cfg.hf_token or False, endpoint=cfg.hf_endpoint or None,
                  local_dir=ROOT/'.venv/.llm-framework/models/dflash'))
    assert target.stat().st_size == SIZE
    with target.open('rb') as stream:
        assert hashlib.file_digest(stream, 'sha256').hexdigest() == SHA256
    print('Verified pinned DFlash draft:', target, flush=True)


if __name__ == '__main__':
    main()
