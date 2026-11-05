"""Cache the author's NVFP4 weights and a matching Qwen3.8-9B projector.

Run with .venv/bin/python. Does not change .env or start a service.
"""
import hashlib
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from llm_framework.config import load_config, resolve
from llm_framework.downloader import ensure_model

MODEL = 'DNR-AI/Qwen3.8-9B-Distill-NVFP4-GGUF'
FILENAME = 'Qwen3.8-9B-NVFP4.gguf'
PROJECTOR_REPO = 'superisaac1262/Qwen3.8-9B-Distill-GGUF'
PROJECTOR_REVISION = '5051cb0633dede303fe5b7db2394c17e9c67b344'
PROJECTOR_FILE = 'Qwen3.8-9B-Distill-mmproj-F16.gguf'


def main():
    cfg = load_config(ROOT/'.env', {})
    values = dict(cfg.values, MODEL_ID=MODEL, BACKEND='llama', BACKEND_ARGS='--model '+FILENAME)
    snapshot = ensure_model(resolve(values, {}))
    with (snapshot/FILENAME).open('rb') as source:
        digest = hashlib.file_digest(source, 'sha256').hexdigest()
    assert digest == 'd5a4bd9f9434d368a5d538d6d3b2c223ccee3ab74f9640e98af7c1efe7fce807'
    from huggingface_hub import hf_hub_download
    projector = hf_hub_download(PROJECTOR_REPO, PROJECTOR_FILE,
        revision=PROJECTOR_REVISION, token=cfg.hf_token or False,
        endpoint=cfg.hf_endpoint or None)
    link = ROOT/'.venv/.llm-framework/models'/PROJECTOR_FILE
    link.parent.mkdir(parents=True, exist_ok=True)
    link.unlink(missing_ok=True)
    link.symlink_to(Path(projector).resolve())
    print('PASS: verified NVFP4 checksum; projector cached:', link)


if __name__ == '__main__':
    main()
