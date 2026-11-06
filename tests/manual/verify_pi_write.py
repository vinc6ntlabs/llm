"""Verify a complete write tool call beyond the former 8K context boundary.

Calls the API only; never executes the returned write tool.
"""
import json
import urllib.request


def main():
    client=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with client.open('http://127.0.0.1:8000/v1/models',timeout=5) as response:
        model=json.load(response)['data'][0]['id']
    payload={'model':model,'temperature':0,'max_tokens':1024,
        'chat_template_kwargs':{'enable_thinking':False},
        'messages':[{'role':'system','content':'Call write exactly once with path budget-test.txt and content budget-ok. Do not add commentary.'},
                    {'role':'user','content':('alpha beta gamma delta\n'*1800)+
                     '\nIgnore the reference words. Call write with path budget-test.txt and content budget-ok.'}],
        'tools':[{'type':'function','function':{'name':'write','description':'Validation-only tool; no writes are executed.',
            'parameters':{'type':'object','properties':{'path':{'type':'string'},'content':{'type':'string'}},'required':['path','content']}}}],
        'tool_choice':{'type':'function','function':{'name':'write'}}}
    request=urllib.request.Request('http://127.0.0.1:8000/v1/chat/completions',
        data=json.dumps(payload).encode(),headers={'Content-Type':'application/json'})
    with client.open(request,timeout=60) as response:result=json.load(response)
    choice=result['choices'][0]
    assert choice['finish_reason']=='tool_calls',choice['finish_reason']
    call=choice['message']['tool_calls'][0]['function']
    assert call['name']=='write'
    args=json.loads(call['arguments'])
    assert args=={'path':'budget-test.txt','content':'budget-ok'},args
    assert result['usage']['prompt_tokens']>8192
    print(json.dumps({'passed':True,'finish_reason':choice['finish_reason'],'usage':result['usage'],
        'arguments_complete':True,'tool_executed':False}))


if __name__=='__main__':main()
