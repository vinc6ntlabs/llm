"""Compare vLLM text throughput while keeping vision and video enabled.

Run .venv/bin/python tests/manual/tune_multimodal_performance.py. Starts/stops only its own
framework subprocesses. Leaves no service running. Results contain no credentials.
"""
import argparse
import json
import os
import re
from pathlib import Path
import signal
import subprocess
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from llm_framework.config import load_config

CLIENT = urllib.request.build_opener(urllib.request.ProxyHandler({}))
OUTPUT = ROOT / 'docs/test/qwen-multimodal-performance-trials.json'
STATE = ROOT / '.venv/.llm-framework'
MODEL = 'Sohailhosseini/Qwen3.8-9B-Distill-FP8'


def request(body):
    body = {'model': MODEL, 'temperature': 0.6, 'top_p': 0.95, 'top_k': 20,
            'chat_template_kwargs': {'enable_thinking': False}, **body}
    req = urllib.request.Request('http://127.0.0.1:8000/v1/chat/completions',
            data=json.dumps(body).encode(), headers={'Content-Type': 'application/json'})
    start = time.monotonic()
    with CLIENT.open(req, timeout=120) as response:
        if not body.get('stream'):
            return json.load(response)
        first = last = None
        usage = None
        for line in response:
            if not line.startswith(b'data: ') or line.strip() == b'data: [DONE]':
                continue
            event = json.loads(line[6:])
            usage = event.get('usage') or usage
            for choice in event.get('choices', []):
                delta = choice.get('delta', {})
                if delta.get('content') or delta.get('reasoning_content') or delta.get('reasoning'):
                    last = time.monotonic()
                    first = first or last
    assert first and last and usage
    return {'ttft_s': round(first-start, 4), 'prompt_tokens': usage['prompt_tokens'],
            'completion_tokens': usage['completion_tokens'],
            'decode_tps': round((usage['completion_tokens']-1)/(last-first), 2)}


def stop(proc):
    if proc.poll() is None:
        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=40)


def run_trial(batch, base):
    args = re.sub(r'--max-num-batched-tokens \d+', f'--max-num-batched-tokens {batch}', base)
    env = dict(os.environ, BACKEND_ARGS=args)
    log = STATE / f'vision-trial-{batch}.log'
    result = {'prefill': batch, 'args': args}
    with log.open('w') as out:
        proc = subprocess.Popen(['./start.sh'], cwd=ROOT, env=env, stdout=out,
                    stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
        try:
            deadline = time.monotonic()+240
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    raise RuntimeError(f'Startup exited {proc.returncode}; see {log.name}')
                if 'Service 已就绪' in log.read_text(errors='replace'):
                    break
                time.sleep(1)
            else:
                raise TimeoutError('Startup exceeded 240s')
            result['short'] = [request({'max_tokens': 128, 'stream': True,
                'stream_options': {'include_usage': True}, 'messages': [{'role': 'user',
                'content': f'Run {i}: Write a detailed checklist for Python HTTP server review.'}]}) for i in range(3)]
            result['long'] = [request({'max_tokens': 128, 'stream': True,
                'stream_options': {'include_usage': True}, 'messages': [{'role': 'user',
                'content': f'Review {i}: '+('alpha beta gamma delta\n'*4000)+
                '\nWrite a detailed checklist for testing this input parser.'}]}) for i in range(2)]
            result['gpu'] = subprocess.check_output(['nvidia-smi',
                '--query-gpu=memory.used,memory.free,temperature.gpu', '--format=csv,noheader'], text=True).strip()
            result['passed'] = True
        except Exception as exc:
            result.update(passed=False, error=f'{type(exc).__name__}: {exc}')
        finally:
            stop(proc)
    return result


def main():
    try:
        CLIENT.open('http://127.0.0.1:8000/v1/models', timeout=2).close()
    except OSError:
        pass
    else:
        raise RuntimeError('Port 8000 already serves requests; stop it before this owned-process experiment')
    base = load_config(ROOT/'.env', {}).backend_args
    assert '--language-model-only' not in base
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--batches', type=int, nargs='+', default=[1024, 2048, 512])
    batches = parser.parse_args().batches
    results = json.loads(OUTPUT.read_text()) if OUTPUT.exists() else []
    for batch in batches:
        print(f'START prefill={batch}', flush=True)
        result = run_trial(batch, base)
        results.append(result)
        OUTPUT.write_text(json.dumps(results, indent=2)+'\n')
        print(json.dumps(result), flush=True)
    assert any(result['passed'] for result in results), 'No configuration passed'


if __name__ == '__main__':
    main()
