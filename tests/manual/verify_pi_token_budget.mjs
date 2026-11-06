/** Reproduce Pi's 8K false-positive output clamp without making API calls. */
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
const root=path.join(os.homedir(),'.pi/agent');
const version=fs.readFileSync(path.join(root,'install/current-version'),'utf8').trim();
const modulePath=path.join(root,'install/releases',version,'node_modules/@earendil-works/pi-ai/dist/api/simple-options.js');
const {buildBaseOptions}=await import(pathToFileURL(modulePath).href);
// Pi reserves 4096 safety tokens in addition to estimating the system/tools.
// A 4200-token estimate can fit the real model with 2K output, yet 8K is clamped.
const context={messages:[{role:'system',content:'x'.repeat(4200*3.5),timestamp:1},
    {role:'user',content:'用户',timestamp:2}]};
const old={id:'local',contextWindow:8192,maxTokens:2048,reasoning:true};
assert.equal(buildBaseOptions(old,context,{}).maxTokens,1);
const current={...old,contextWindow:32768,maxTokens:8192};
assert.equal(buildBaseOptions(current,context,{}).maxTokens,8192);
const models=JSON.parse(fs.readFileSync(path.join(root,'models.json'),'utf8'));
const registered=models.providers['llama-cpp'].models.find(m=>m.id==='DNR-AI/Qwen3.8-9B-Distill-NVFP4-GGUF');
assert.equal(registered.contextWindow,32768);
assert.equal(registered.maxTokens,16384);
for(const name of ['.env','configs/.env.qwen3.8-9b-nvfp4-llama']) {
    const env=fs.readFileSync(new URL('../../'+name,import.meta.url),'utf8');
    const args=env.match(/^BACKEND_ARGS=(.*)$/m)?.[1];
    assert.equal(Number(args?.match(/(?:^|\s)-c\s+(\d+)(?:\s|$)/)?.[1]),registered.contextWindow,
        `${name} must match Pi's context window`);
}
assert.equal(buildBaseOptions(registered,context,{}).maxTokens,16384);
console.log('PASS: installed Pi reproduces maxTokens=1 at 8K; corrected profile permits 16384 output tokens.');
console.log('PASS: active env, shared profile and Pi declare 32768 context tokens.');

const backendIndex=process.argv.indexOf('--backend-url');
if(backendIndex>=0) {
    const response=await fetch(process.argv[backendIndex+1].replace(/\/$/,'')+'/props');
    assert.equal(response.status,200);
    const props=await response.json();
    assert.equal(props.model_alias,registered.id);
    const runtimeContext=props.default_generation_settings.n_ctx;
    assert.ok(runtimeContext>=registered.contextWindow,
        `Running backend context=${runtimeContext}, Pi context=${registered.contextWindow}; restart the backend before retrying tools.`);
    console.log(`PASS: running backend context=${runtimeContext} matches Pi's model budget.`);
}

if(process.argv.includes('--api-test')) {
    const response=await fetch('http://127.0.0.1:8000/v1/chat/completions',{
        method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({model:registered.id,messages:[{role:'user',content:'Only reply with OK.'}],
            max_tokens:128,temperature:0,chat_template_kwargs:{enable_thinking:false}})
    });
    assert.equal(response.status,200);
    const result=await response.json();
    assert.equal(result.choices[0].finish_reason,'stop');
    console.log('PASS: running backend completes a normal request without truncation.');
}
