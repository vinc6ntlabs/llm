# Pi truncation diagnosis — 2026-11-06

## Evidence

The latest Pi session reports stopReason=length, input=3721 and output=1; its only assistant block has two thinking characters. There is no transport error. Pi's UI shows "Response was truncated before completion." whenever stopReason is length.

Installed Pi 1.5.0 pi-ai/api/simple-options.js has a fixed CONTEXT_SAFETY_TOKENS=4096. clampMaxTokensToContext computes min(configured output limit, max(1, model context - estimated input - 4096)). With 8192 context and a first-turn prompt estimate over 4095 tokens, the request is capped at one output token. The first-turn estimate is based on system/tool/message characters and can exceed the server's measured input. The saved reproduction exercises that installed function with a synthetic 4200-token estimate: 8K produces 1; 32K preserves the 8192 output cap. It does not claim to reconstruct the private user prompt byte-for-byte.

## Fix

Restore 32768 context in the active .env and shared NVFP4 profile, and set Pi contextWindow=32768/maxTokens=8192. Keep GPU offload, native parallel/sampling defaults, tools and image/video settings. Do not patch installed Pi code, bypass its guard, misrepresent engine capacity or disable reasoning. The author's larger-context allowance and prior similar 8K/32K decode measurements support this adaptation.

Private configuration backups were saved. The user-owned process (framework PID 200235 at diagnosis) was not restarted. It still uses 8192 until the user restarts start.sh. Pi must also restart or open a fresh session to reload its model declaration. This is a verified configuration correction, not a verified restart of the new runtime.

## Checks

- `node tests/manual/verify_pi_token_budget.mjs --api-test`: verifies the old/new installed Pi budget calculation, registered model limits and a normal completion from the running API.
- Direct backend probe with max_tokens=128 and thinking disabled completed with finish_reason=stop, 17 input and 2 output tokens. The backend does not have a global one-token generation limit.
- Static/config tests: 23 passed.
- git diff --check: passed.

A genuine output/context limit can still produce length on very long future requests. This fix removes the initial one-token clamp; it does not guarantee unlimited thinking or conversation length.

## Follow-up: truncated write arguments

The next session's responses all ended at totalTokens=8192, with remaining output shrinking through 332, 234, 135 and 37 tokens. Pi already declared 32768, but the running native command still contained -c 8192. This was a live backend/config mismatch, not a defective write tool. Keeping Pi's refusal to execute incomplete arguments is required to avoid corrupt writes.

The user authorized a restart. During inspection the old PID 200235 disappeared and a new user-started framework was already running with -c 32768 (framework PID 1157452, native PID 1157504, internal port 57519). No second restart or signal was needed. Native props confirms the live 32768 context and matches Pi's registration.

Extend the saved budget verifier with --backend-url to compare actual native props against Pi, so a small successful greeting cannot mask a context mismatch. The negative check detected the old 8192/32768 mismatch; the positive check passes against the new service. Add verify_pi_write.py: a 9320-token input returns finish_reason=tool_calls, 40 output tokens and complete JSON arguments for write. The test does not execute the write or create the requested target file. Static tests: 23 passed. Pi itself must be restarted and a fresh session opened to reload its model object and discard truncated history.

Reproduce: node tests/manual/verify_pi_token_budget.mjs --backend-url http://127.0.0.1:<internal-port> --api-test, then python3 tests/manual/verify_pi_write.py. Find the current internal port in the native process startup arguments. The public API remains on port 8000.

## Follow-up: compaction retained too much history

A later session still reached stopReason=length with one output token after automatic compaction. The live backend now has 32768 context; this occurrence is independent of the earlier backend mismatch. Installed Pi defaults keepRecentTokens to 20000. In the saved session, the post-compaction character estimate is 28853 tokens. Subtracting Pi's fixed 4096 safety allowance from 32768 leaves no output room, so the SDK clamps output to one token.

Set the private user settings compaction.modelOverrides entry for llama-cpp/DNR-AI/Qwen3.8-9B-Distill-NVFP4-GGUF to reserveTokens=16384 and keepRecentTokens=8192. This retains the existing compaction trigger and reduces the unsummarized recent history for this model. Other model settings and session files remain unchanged. A private settings backup was saved before the edit.

The saved verifier tests the installed Pi projection, compaction cut point and SDK budget functions against the affected session. It reproduces estimatedInput=28853/maxTokens=1. Applying the new cut point in memory gives estimatedInput=14011/maxTokens=8192. This is a budget replay using the recorded summary, not a newly generated summary or an end-to-end Pi compaction. It neither writes the session nor calls the model. A real new summary can have a different size.

Run with Pi's managed Node (the system Node 18 cannot load these installed modules):

```sh
~/.local/share/pi-node/current/bin/node tests/manual/verify_pi_compaction.mjs /path/to/affected-session.jsonl
```

Validation: the replay passes; the running native backend (PID 1166816, port 33111 at verification) reports 32768 context; the normal API completion passes; all 23 static/config tests pass. No backend restart was required or performed for this setting.

To apply this to the existing conversation, exit and restart Pi, resume the session, then run /compact before retrying. A new session is another option. Restarting alone does not shrink existing history. The original session has not been rewritten.

## Follow-up: real output ceiling and streaming

The 2026-11-06T06:22:23Z labs session ends at stopReason=length, output=8192
and input-plus-cache=5977. Its text ends at platform_strftime, matching the
screenshot. This is a real output cap, not the earlier one-token context clamp.

Installed Pi 1.5.0 defaults custom-model maxTokens to 16384. The private model
entry explicitly set 8192. After saving a private backup, only that model's
maxTokens was raised to 16384; context remains 32768. Backend, compaction and
session settings are unchanged. Restart Pi to refresh its model declaration;
no backend restart was performed. The installed SDK budget and normal API
checks pass. The historical compaction replay now permits 14661 tokens after
the corrected cut point, versus one token before it.

This is only a mitigation. A read-only replay of the user input, without Pi's
tools or system prompt, also hits length at 16384 output and 2308 input tokens.
The [result](pi-output16k-replay.json) proves the larger budget is accepted;
it does not prove the long artifact is complete. The initial completion
assertion failed. The saved probe, tests/manual/probe_pi_long_reply.py,
reports completion status. Long artifacts still need separate files or requests.
The replay executes no tools and does not modify the original session.

The active env has no stream switch. Installed Pi already sends stream=true
and max_tokens. The framework reads the full Content-Length JSON body before
forwarding it; incremental prompt input that starts inference during upload
is not supported. Output SSE is forwarded with read1/write/flush per chunk.
Streaming does not reset the accumulated output-token cap.

The saved tests/manual/verify_pi_streaming.py passes: 69 content events,
first content at 0.945 s, total 1.145 s, finish_reason=stop and final [DONE].
See [streaming result](pi-streaming.json). No env edits are needed for streaming.
The budget/API checks, historical compaction replay, script syntax and diff
checks pass. The long-reply replay remains incomplete; no full-fix claim is made.
