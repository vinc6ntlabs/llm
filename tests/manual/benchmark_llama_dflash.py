"""Measure an existing native server; record real DFlash proposal/accept counts."""
import argparse
import json
from pathlib import Path
import time
import urllib.request


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--expect-dflash', action='store_true')
    parser.add_argument('--context', type=int, default=32768)
    args = parser.parse_args()
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    url = f'http://127.0.0.1:{args.port}'
    with client.open(url+'/props', timeout=5) as response:
        props = json.load(response)
    assert props['default_generation_settings']['n_ctx'] == args.context
    assert props['modalities']['vision'] and props['modalities']['video']
    prompts = ['Write a complete Python HTTP server with logging and graceful shutdown.',
               'Explain a detailed test strategy for a concurrent file cache.',
               'Write a Python JSON parser with clear error messages and examples.']
    rows = []
    for index, prompt in enumerate([prompts[0], *prompts]):
        body = dict(model=props['model_alias'], messages=[dict(role='user', content=prompt)],
                    max_tokens=512, temperature=0.6, top_p=0.95, top_k=20, seed=42,
                    cache_prompt=False, chat_template_kwargs=dict(enable_thinking=False))
        request = urllib.request.Request(url+'/v1/chat/completions',
                  data=json.dumps(body).encode(), headers={'Content-Type':'application/json'})
        began = time.monotonic()
        with client.open(request, timeout=180) as response:
            result = json.load(response)
        assert result['choices'][0]['message']['content']
        assert result['usage']['completion_tokens'] >= 100
        timings = result['timings']
        if args.expect_dflash:
            assert timings.get('draft_n', 0) > 0 and timings.get('draft_n_accepted', 0) > 0
        rows.append(dict(warmup=index == 0, elapsed_s=time.monotonic()-began,
                         usage=result['usage'], timings=timings))
        print(json.dumps(rows[-1]), flush=True)
    args.output.write_text(json.dumps(dict(context=args.context, results=rows), indent=2)+'\n')


if __name__ == '__main__':
    main()
