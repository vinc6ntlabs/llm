/** Replay a saved compaction without modifying its session or making API calls. */
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import {pathToFileURL} from 'node:url';
const root=path.join(os.homedir(),'.pi/agent');
const version=fs.readFileSync(path.join(root,'install/current-version'),'utf8').trim();
const packages=path.join(root,'install/releases',version,'node_modules/@earendil-works');
const load=async p=>import(pathToFileURL(path.join(packages,p)).href);
const {buildSessionProjection}=await load('pi-coding-agent/dist/core/session-manager.js');
const {convertToLlm}=await load('pi-coding-agent/dist/core/messages.js');
const {prepareCompaction}=await load('pi-coding-agent/dist/core/compaction/compaction.js');
const {buildBaseOptions}=await load('pi-ai/dist/api/simple-options.js');
const {estimateContextTokens}=await load('pi-ai/dist/utils/estimate.js');
const entries=fs.readFileSync(process.argv[2],'utf8').trim().split('\n').map(JSON.parse).filter(x=>x.id);
const index=entries.findLastIndex(x=>x.type==='compaction');
if(index<0)throw Error('No compaction in session');
const checkpoint=entries[index];
const models=JSON.parse(fs.readFileSync(path.join(root,'models.json'),'utf8'));
// Reproduce the recorded incident at its original 32K context.
const model={...models.providers['llama-cpp'].models.find(x=>x.id==='DNR-AI/Qwen3.8-9B-Distill-NVFP4-GGUF'),contextWindow:32768};
const budget=all=>{
 const context={messages:convertToLlm(buildSessionProjection(all,checkpoint.id).messages)};
 return {estimatedInput:estimateContextTokens(context).tokens,maxTokens:buildBaseOptions(model,context,{}).maxTokens};
};
const before=budget(entries);
const configured=JSON.parse(fs.readFileSync(path.join(root,'settings.json'),'utf8'));
const override=configured.compaction.modelOverrides['llama-cpp/'+model.id];
const settings={enabled:true,...override};
if(settings.reserveTokens!==16384 || settings.keepRecentTokens!==8192)throw Error('Unexpected model compaction profile');
const prep=prepareCompaction(entries.slice(0,index),settings);
if(!prep)throw Error('No smaller compaction can be prepared');
const corrected=entries.map((x,i)=>i===index?{...x,firstKeptEntryId:prep.firstKeptEntryId}:x);
const after=budget(corrected);
console.log(JSON.stringify({before,after,sessionModified:false}));
if(before.maxTokens!==1)throw Error('The saved session no longer reproduces the initial clamp');
if(after.maxTokens!==8192)throw Error('Corrected compaction still lacks output room');
