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
