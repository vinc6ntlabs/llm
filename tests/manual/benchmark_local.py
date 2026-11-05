"""Measure a running local OpenAI API; never start or stop a service."""
import argparse
import json
from pathlib import Path
import time
import urllib.request


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-url', default='http://127.0.0.1:8000/v1')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with client.open(args.base_url + '/models', timeout=5) as response:
        model = json.load(response)['data'][0]['id']
    results = []
    for run in range(3):
        body = {'model': model, 'messages': [{'role': 'user', 'content':
                f'Run {run}: Write a detailed numbered checklist for reviewing a Python HTTP server.'}],
                'max_tokens': 128, 'temperature': 0.6, 'top_p': 0.95, 'top_k': 20,
                'chat_template_kwargs': {'enable_thinking': False},
                'stream': True, 'stream_options': {'include_usage': True}}
        request = urllib.request.Request(args.base_url + '/chat/completions',
                    data=json.dumps(body).encode(), headers={'Content-Type': 'application/json'})
        start = time.monotonic()
        first = last = None
        usage = None
        with client.open(request, timeout=60) as response:
            for line in response:
                if not line.startswith(b'data: ') or line.strip() == b'data: [DONE]':
                    continue
                event = json.loads(line[6:])
                if event.get('usage'):
                    usage = event['usage']
                for choice in event.get('choices', []):
                    delta = choice.get('delta', {})
                    if delta.get('content') or delta.get('reasoning_content') or delta.get('reasoning'):
                        last = time.monotonic()
                        first = first or last
        assert first is not None and last is not None and usage, 'Missing streamed tokens or usage'
        tokens = usage['completion_tokens']
        results.append({'run': run, 'ttft_s': round(first-start, 4),
                        'completion_tokens': tokens,
                        'decode_tokens_per_s': round((tokens-1)/(last-first), 2) if last>first else None,
                        'elapsed_s': round(time.monotonic()-start, 4)})
    report = {'model': model, 'thinking': False, 'note': 'Run 0 may include warmup; no engine comparison performed.', 'results': results}
    args.output.write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
