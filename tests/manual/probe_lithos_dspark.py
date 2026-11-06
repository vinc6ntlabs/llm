"""Attempt native DSpark startup with the published Lithos repo and a 9B target.

Runs a CPU-only loading probe on an unused loopback port. Does not edit env,
stop a service, or fetch weights. It does not test inference compatibility.
"""
import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from llm_framework.config import load_config
from llm_framework.backends.base import split_backend_args
from llm_framework.backends.llama_adapter import LlamaAdapter

REPO = 'LithosAI/Qwen3.8-27B-DSpark-NVFP4'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    cfg = load_config(ROOT/'.env', {})
    assert cfg.model_id == 'DNR-AI/Qwen3.8-9B-Distill-NVFP4-GGUF'
    with urllib.request.urlopen('https://huggingface.co/api/models/'+REPO, timeout=20) as response:
        metadata = json.load(response)
    # This probe covers the current published format, not hypothetical conversions.
    assert not any(f['rfilename'].endswith('.gguf') for f in metadata['siblings'])
    argv = split_backend_args(cfg.backend_args)
    index = argv.index('--model-draft')
    del argv[index:index+2]
    argv[argv.index('--spec-type')+1] = 'draft-dspark'
    index = argv.index('--mmproj')
    del argv[index:index+2]
    argv[argv.index('-ngl')+1] = '0'
    argv[argv.index('--spec-draft-ngl')+1] = '0'
    argv[argv.index('-c')+1] = '512'
    argv += ['--spec-draft-hf', REPO, '--device', 'none',
             '--spec-draft-device', 'none', '--no-warmup']
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    spec = LlamaAdapter().launch_spec(args.model.absolute().parent, cfg.model_id, port, argv)
    env = dict(os.environ)
    if cfg.hf_token:
        env['HF_TOKEN'] = cfg.hf_token
    result = subprocess.run(spec.argv, cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60, text=True)
    output = result.stdout.replace(cfg.hf_token, '***') if cfg.hf_token else result.stdout
    report = dict(repo=REPO, revision=metadata['sha'], target=cfg.model_id,
                  requested_spec_type='draft-dspark', exit_code=result.returncode,
                  output=output, cpu_loading_probe=True, inference_compatibility_tested=False,
                  active_env_modified=False, existing_service_stopped=False)
    args.output.write_text(json.dumps(report, indent=2)+'\n')
    print(output, end='')
    print('Exit code:', result.returncode)
    assert result.returncode != 0, 'The current direct repository loading path has changed'


if __name__ == '__main__':
    main()
