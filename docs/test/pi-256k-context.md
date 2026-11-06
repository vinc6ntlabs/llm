# 256K context configuration

Historical configuration: the user subsequently requested 32K and default F16
KV caches for DFlash testing. Active env, both current Qwen profiles and Pi now
declare 32768 context. See [DFlash verification](qwen-dflash32.md).

Set `-c 262144` in the active `.env` and the shared
`configs/.env.qwen3.8-9b-nvfp4-llama` profile. Set the matching llama-cpp model's
`contextWindow` to `262144` in private `~/.pi/agent/models.json`, after saving
a private backup. Preserve all other settings, including the active sampling
arguments, visual projector, output limit of 8192 and compaction policy.

The budget verifier checks that both env files match Pi at 262144. The saved
compaction reproduction retains the original incident's 32768-token context
so later configuration changes do not alter that historical test.

Validation: configuration/budget checks and the historical compaction replay
pass; 23 static tests pass. No service was started or restarted. This verifies
the configured limits, not GPU memory capacity, speed or generation quality
at 256K. Restart the backend with `start.sh` and restart Pi to apply both sides.
The existing compaction trigger can still summarize before the full limit.
