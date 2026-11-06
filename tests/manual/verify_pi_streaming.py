"""Verify the live public API flushes SSE events and completes normally."""
import json
from pathlib import Path
import time
import urllib.request


def main():
    with urllib.request.urlopen('http://127.0.0.1:8000/v1/models', timeout=5) as response:
        model = json.load(response)['data'][0]['id']
    body = dict(model=model, messages=[dict(role='user', content='Reply with the numbers 1 through 20 separated by commas.')],
                max_tokens=128, stream=True, stream_options=dict(include_usage=True),
                temperature=0, chat_template_kwargs=dict(enable_thinking=False))
    request = urllib.request.Request('http://127.0.0.1:8000/v1/chat/completions',
              data=json.dumps(body).encode(), headers={'Content-Type':'application/json'})
    began = time.monotonic()
    events = 0
    first = None
    done = False
    finish = None
    with urllib.request.urlopen(request, timeout=60) as response:
        assert response.headers['Content-Type'].startswith('text/event-stream')
        for line in response:
            if not line.startswith(b'data: '):
                continue
            if line.strip() == b'data: [DONE]':
                done = True
                continue
            data = json.loads(line[6:])
            for choice in data.get('choices', []):
                if choice.get('delta', {}).get('content'):
                    first = first or time.monotonic()-began
                    events += 1
                finish = choice.get('finish_reason') or finish
    result = dict(content_events=events, first_content_s=first,
                  elapsed_s=time.monotonic()-began, done=done, finish_reason=finish)
    assert events > 1 and done and finish == 'stop', result
    Path('docs/test/pi-streaming.json').write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps(result))


if __name__ == '__main__':
    main()
