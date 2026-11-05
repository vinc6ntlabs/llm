"""Check the running GPT-OSS service. Run with Python 3 from the repo root."""
import concurrent.futures
import json
import time
import urllib.request

BASE = 'http://127.0.0.1:8000/v1'
MODEL = 'openai/gpt-oss-20b'
CLIENT = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def complete(prompt='What is 2 + 2? Reply with only the number.', stream=False):
    payload = dict(model=MODEL, messages=[dict(role='user', content=prompt)],
                   temperature=0, max_tokens=256, reasoning_effort='low', stream=stream)
    started = time.monotonic()
    request = urllib.request.Request(BASE + '/chat/completions',
                                     json.dumps(payload).encode(),
                                     {'Content-Type': 'application/json'})
    with CLIENT.open(request, timeout=180) as response:
        if stream:
            chunks = [line.decode().strip()[6:] for line in response
                      if line.startswith(b'data: ')]
            assert chunks[-1] == '[DONE]', 'Stream did not finish'
            content = ''.join(json.loads(c)['choices'][0]['delta'].get('content') or ''
                              for c in chunks[:-1] if json.loads(c)['choices'])
            assert '4' in content, content
            result = dict(stream=True, content=content)
        else:
            data = json.load(response)
            answer = data['choices'][0]
            assert answer['finish_reason'] == 'stop', answer
            assert '4' in (answer['message']['content'] or ''), answer
            result = dict(usage=data['usage'], content=answer['message']['content'])
    result['seconds'] = round(time.monotonic() - started, 3)
    return result


def main():
    with CLIENT.open(BASE + '/models', timeout=10) as response:
        assert MODEL in [m['id'] for m in json.load(response)['data']]
    print(json.dumps({'single': complete()}, ensure_ascii=False), flush=True)
    print(json.dumps({'stream': complete(stream=True)}, ensure_ascii=False), flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        print(json.dumps({'concurrent': list(pool.map(lambda _: complete(), range(2)))},
                         ensure_ascii=False), flush=True)
    # Exercise chunked prefill with a prompt longer than the 256-token batch limit.
    prompt = 'Ignore the following notes. ' + 'This is a test note. ' * 300
    prompt += '\nWhat is 2 + 2? Reply with only the number.'
    print(json.dumps({'long_prompt': complete(prompt)}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
