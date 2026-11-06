"""Measure a saved long reply's output cap without executing tools."""
import argparse
import json
from pathlib import Path
import time
import urllib.request


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('session', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    entries = [json.loads(line) for line in args.session.read_text().splitlines()]
    failed = next(row for row in reversed(entries)
                  if row.get('message', {}).get('role') == 'assistant'
                  and row['message'].get('stopReason') == 'length')
    assert failed['message']['usage']['output'] == 8192
    by_id = {row['id']: row for row in entries if 'id' in row}
    parent = by_id[failed['parentId']]
    assert parent['message']['role'] == 'user'
    prompt = '\n'.join(part['text'] for part in parent['message']['content'] if part['type'] == 'text')
    settings = json.loads((Path.home()/'.pi/agent/models.json').read_text())
    provider = settings['providers']['llama-cpp']
    model = next(x for x in provider['models'] if x['id'] == failed['message']['model'])
    assert model['maxTokens'] == 16384 and model['contextWindow'] == 32768
    # No tools or code execution: replay the document-generation input only.
    payload = dict(model=model['id'], messages=[dict(role='user', content=prompt)],
                   max_tokens=model['maxTokens'], temperature=0.6, top_p=0.95, top_k=20,
                   seed=42, chat_template_kwargs=dict(enable_thinking=True))
    request = urllib.request.Request(provider['baseUrl']+'/chat/completions',
              data=json.dumps(payload).encode(), headers={'Content-Type':'application/json'})
    began = time.monotonic()
    with urllib.request.urlopen(request, timeout=360) as response:
        result = json.load(response)
    choice = result['choices'][0]
    report = dict(original_stop='length', original_output=8192, max_tokens=16384,
                  stop=choice['finish_reason'], complete=choice['finish_reason'] == 'stop', usage=result['usage'],
                  elapsed_s=time.monotonic()-began, tools_executed=False)
    args.output.write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps(report), flush=True)
    assert choice['finish_reason'] in ('stop', 'length')
    assert result['usage']['completion_tokens'] > 8192, 'Replay did not exercise the old limit'
    if choice['finish_reason'] == 'length':
        assert result['usage']['completion_tokens'] == model['maxTokens']


if __name__ == '__main__':
    main()
