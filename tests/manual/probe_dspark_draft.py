"""Load one real local DSpark file against the unchanged 9B target; restore service."""
import argparse
import json
from pathlib import Path
import resource
import socket
import subprocess
import sys
import time
import urllib.request

from compare_native import ROOT, start, stop
from llm_framework.config import load_config
from llm_framework.backends.base import split_backend_args
from llm_framework.backends.llama_adapter import LlamaAdapter


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--draft', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--expect-width-error', action='store_true')
    args = parser.parse_args()
    assert args.draft.is_file()
    cfg = load_config(ROOT/'.env', {})
    assert cfg.model_id == 'DNR-AI/Qwen3.8-9B-Distill-NVFP4-GGUF'
    processes = []
    for p in Path('/proc').glob('[0-9]*'):
        try:
            a = (p/'cmdline').read_bytes().decode().strip('\0').split('\0')
            if a[0] == str(ROOT/'.venv/bin/llama-server') and a[a.index('--alias')+1] == cfg.model_id:
                processes.append((p, a))
        except (OSError, ValueError, IndexError):
            pass
    assert len(processes) == 1, 'Need exactly one running project backend for safe restoration'
    native, live = processes[0]
    parent = int(next(line.split()[1] for line in (native/'status').read_text().splitlines() if line.startswith('PPid:')))
    url = 'http://127.0.0.1:'+live[live.index('--port')+1]
    deadline = time.monotonic()+180
    while True:
        with urllib.request.urlopen(url+'/slots', timeout=5) as response:
            busy = any(s['is_processing'] for s in json.load(response))
        if not busy:
            break
        if time.monotonic() >= deadline:
            raise TimeoutError('Existing service is busy; no process stopped')
        time.sleep(1)
    argv = split_backend_args(cfg.backend_args)
    argv[argv.index('--spec-type')+1] = 'draft-dspark'
    argv[argv.index('--model-draft')+1] = str(args.draft.absolute())
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    model_dir = Path(live[live.index('--model')+1]).parent
    spec = LlamaAdapter().launch_spec(model_dir, cfg.model_id, port, argv)
    log = ROOT/'.venv/.llm-framework'/('dspark-'+args.draft.stem+'.log')
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    proc = None
    report = dict(target=cfg.model_id, draft=args.draft.name, ready=False,
                  inference_attempted=False, active_env_modified=False)
    stop(parent)
    try:
        with log.open('w') as output:
            proc = subprocess.Popen(spec.argv, cwd=ROOT, stdout=output,
                                    stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        deadline = time.monotonic()+90
        while proc.poll() is None and time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(f'http://127.0.0.1:{port}/health', timeout=1) as response:
                    report['ready'] = response.status == 200
                if report['ready']:
                    report['inference_attempted'] = True
                    payload = dict(model=cfg.model_id, messages=[dict(role='user', content='Reply OK.')],
                                   max_tokens=16, chat_template_kwargs=dict(enable_thinking=False))
                    request = urllib.request.Request(f'http://127.0.0.1:{port}/v1/chat/completions',
                              data=json.dumps(payload).encode(), headers={'Content-Type':'application/json'})
                    with urllib.request.urlopen(request, timeout=30) as response:
                        result = json.load(response)
                    report['completion'] = result
                    break
            except OSError as error:
                if report['inference_attempted']:
                    report['request_error'] = str(error)
                    break
            time.sleep(0.5)
    finally:
        if proc is not None:
            if proc.poll() is None:
                proc.terminate()
            report['exit_code'] = proc.wait(timeout=30)
        report['log'] = log.read_text(errors='replace') if log.exists() else ''
        restored = start(load_config(ROOT/'.env', {}).backend_args, 'restored-after-dspark-draft')
        report['restored_framework_pid'] = restored.pid
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2)+'\n')
        print(json.dumps({k:v for k,v in report.items() if k != 'log'}), flush=True)
    if args.expect_width_error:
        assert report['exit_code'] == 1 and not report['ready']
        assert 'embeddings provide 4096, draft expects 5120' in report['log']
        assert 'GGML_ASSERT' not in report['log'], 'Mismatched drafts must fail without aborting the process'


if __name__ == '__main__':
    main()
