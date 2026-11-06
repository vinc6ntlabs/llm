"""Measure DFlash context capacity, throughput and sampled GPU memory; restore env."""
import json
from pathlib import Path
import shlex
import subprocess
import threading
import time
import urllib.request

from compare_native import ROOT, start, stop
from llm_framework.config import load_config

OUTPUT = ROOT/'docs/test/context-comparison.json'
CLIENT = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def native(parent):
    found = []
    for path in Path('/proc').glob('[0-9]*'):
        try:
            args = (path/'cmdline').read_bytes().decode().strip('\0').split('\0')
            if args[0] == str(ROOT/'.venv/bin/llama-server'):
                ppid = int(next(x.split()[1] for x in (path/'status').read_text().splitlines()
                                if x.startswith('PPid:')))
                if parent is None or parent == ppid:
                    found.append((ppid, args))
        except (OSError, UnicodeDecodeError):
            pass
    assert len(found) == 1, 'Need exactly one project backend'
    ppid, args = found[0]
    return ppid, 'http://127.0.0.1:'+args[args.index('--port')+1]


def api(url, path, body=None):
    req = urllib.request.Request(url+path, data=json.dumps(body).encode() if body else None,
                                 headers={'Content-Type': 'application/json'})
    with CLIENT.open(req, timeout=360) as response:
        return json.load(response)


def memory():
    return int(subprocess.check_output(['nvidia-smi', '--id=0', '--query-gpu=memory.used',
                '--format=csv,noheader,nounits'], text=True).strip())


def long_request(url, model, repeats):
    prompt = 'Reference notes:\n'+'alpha beta gamma delta\n'*repeats
    prompt += '\nIgnore the notes. Write a complete Python HTTP server with logging and tests.'
    began = time.monotonic()
    result = api(url, '/v1/chat/completions', dict(model=model,
                 messages=[dict(role='user', content=prompt)], max_tokens=128,
                 temperature=0.6, top_p=0.95, top_k=20, seed=42, cache_prompt=False,
                 chat_template_kwargs=dict(enable_thinking=False)))
    assert result['choices'][0]['message']['content']
    assert result['usage']['completion_tokens'] >= 100
    assert result['timings']['draft_n_accepted'] > 0
    return dict(elapsed_s=time.monotonic()-began, usage=result['usage'], timings=result['timings'])


def main():
    cfg = load_config(ROOT/'.env', {})
    base = cfg.backend_args
    assert cfg.backend == 'llama' and cfg.model_id == 'DNR-AI/Qwen3.8-9B-Distill-NVFP4-GGUF'
    assert '-c 32768' in base and '--spec-type draft-dflash' in base
    parent, url = native(None)
    assert not any(s['is_processing'] for s in api(url, '/slots')), 'Service is busy'
    report = dict(model=cfg.model_id, base_args=base, memory_scope='GPU 0 total, including desktop',
                  sample_interval_ms=200, active_env_modified=False, trials=[])
    stop(parent)
    proc = None
    try:
        for context in [32768, 65536, 131072]:
            row = dict(context=context, passed=False, memory_peaks_mib={})
            phase = ['startup']
            sampler = subprocess.Popen(['nvidia-smi', '--id=0', '--query-gpu=memory.used',
                       '--format=csv,noheader,nounits', '--loop-ms=200'],
                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)

            def sample():
                for line in sampler.stdout:
                    value = int(line.strip())
                    key = phase[0]
                    row['memory_peaks_mib'][key] = max(value, row['memory_peaks_mib'].get(key, 0))

            thread = threading.Thread(target=sample)
            thread.start()
            print('START', context, flush=True)
            label = f'context-{context}'
            try:
                args = shlex.split(base)
                args[args.index('-c')+1] = str(context)
                proc = start(shlex.join(args), label)
                _, url = native(proc.pid)
                props = api(url, '/props')
                assert props['default_generation_settings']['n_ctx'] == context
                assert props['modalities']['vision'] and props['modalities']['video']
                row['gpu_idle_mib'] = memory()
                phase[0] = 'short'
                target = OUTPUT.with_name(f'context-{context}-short.json')
                subprocess.run([str(ROOT/'.venv/bin/python'), 'tests/manual/benchmark_llama_dflash.py',
                                '--port', url.rsplit(':', 1)[1], '--context', str(context),
                                '--output', str(target), '--expect-dflash'],
                               cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
                row['short_results'] = json.loads(target.read_text())
                for name, repeats in [('fixed_8k', 1600), ('near_limit', (context-1024)//5)]:
                    phase[0] = name
                    print('REQUEST', context, name, flush=True)
                    row[name] = long_request(url, cfg.model_id, repeats)
                assert 0.9*context < row['near_limit']['usage']['prompt_tokens'] < context-128
                row['passed'] = True
            except Exception as error:
                row['error'] = f'{type(error).__name__}: {error}'
            finally:
                if proc is not None:
                    stop(proc.pid)
                    proc = None
                sampler.terminate()
                sampler.wait(timeout=5)
                thread.join(timeout=5)
                log = ROOT/'.venv/.llm-framework'/f'native-{label}.log'
                # Capture native diagnostics only; framework startup may contain credentials.
                row['native_log_tail'] = '\n'.join(x for x in log.read_text(errors='replace').splitlines()
                                                   if x.startswith('0.'))[-16000:]
                report['trials'].append(row)
                OUTPUT.write_text(json.dumps(report, indent=2)+'\n')
                print('RESULT', context, row['passed'], row.get('error'), row['memory_peaks_mib'], flush=True)
    finally:
        if proc is not None:
            stop(proc.pid)
        restored = start(base, 'restored-after-contexts')
        report['restored_framework_pid'] = restored.pid
        report['restored_props'] = {k:v for k,v in api(native(restored.pid)[1], '/props').items()
                                   if k in ['modalities', 'model_alias']}
        OUTPUT.write_text(json.dumps(report, indent=2)+'\n')
        print('RESTORED', restored.pid, flush=True)


if __name__ == '__main__':
    main()
