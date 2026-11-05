"""Check an existing service with near-limit input and paired requests.

No image accuracy checks, service restarts or hardware changes.
"""
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import json
from pathlib import Path
import sys
import time

spec = importlib.util.spec_from_file_location('tuning', Path(__file__).with_name('tune_multimodal_performance.py'))
tuning = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tuning)


def measured(i, repeats=1200, tokens=256, thinking=False):
    return tuning.request({'max_tokens': tokens, 'stream': True,
        'stream_options': {'include_usage': True},
        'chat_template_kwargs': {'enable_thinking': thinking},
        'messages': [{'role': 'user', 'content': f'Case {i}: '+
            ('alpha beta gamma delta\n'*repeats)+
            '\nWrite a detailed Python test strategy for this parser.'}]})


def main():
    deadline = time.monotonic()+180
    while True:
        try:
            with tuning.CLIENT.open('http://127.0.0.1:8000/v1/models', timeout=2) as response:
                tuning.MODEL = json.load(response)['data'][0]['id']
            break
        except OSError:
            if time.monotonic() >= deadline:
                raise TimeoutError('Selected configuration did not become ready')
            time.sleep(1)
    start = time.monotonic()
    results = [{'near_context_limit': measured(100, 6200, 128)}]
    assert 30000 < results[0]['near_context_limit']['prompt_tokens'] < 32768
    with ThreadPoolExecutor(max_workers=2) as pool:
        for wave in range(6):
            rows = list(pool.map(measured, [wave*2, wave*2+1]))
            results.append({'wave': wave, 'requests': rows})
            print(f'PASS wave={wave}', flush=True)
    results.append({'thinking_enabled': measured(200, 10, 128, True)})
    report = {'model': tuning.MODEL, 'elapsed_s': time.monotonic()-start, 'all_requests_succeeded': True,
              'vision_accuracy_tested': False, 'results': results}
    target = Path(sys.argv[1])
    target.write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps(report), flush=True)


if __name__ == '__main__':
    main()
