# Qwen3.8-9B FP8 startup OOM — 2026-11-06

## Root cause

The supplied log shows successful weight loading: 11.15 GiB. The first fatal error is CUDA OOM in `profile_cudagraph_memory` → `_init_minimal_kv_cache_for_profiling` → `allocate_kv_cache`. The temporary allocation needs 4.12 GiB while only 3.47 GiB is free. PyTorch reserved-but-unallocated memory is only 23.52 MiB. This is capacity pressure, not evidence of a fragmentation problem. The final EngineCore and NCCL errors follow this failure.

Installed vLLM 0.32.0 uses `min(max_num_reqs, max_cudagraph_capture_size)` cache blocks for this profiling phase. The server defaults on this GPU give 256 sequences, and the log shows a capture limit of 512. That produces 256 temporary blocks before the final memory budget is established. Increasing memory utilization does not reduce this temporary requirement.

## Change

Keep the author's 32768 context, FP8 auto-detection, 0.92 memory utilization, Qwen reasoning parser and tool calling. Set max_num_seqs=2, max_num_batched_tokens=1024, cudagraph_capture_sizes=[1,2] and max_cudagraph_capture_size=2. This reduces the profiling cache to 2 blocks and bounds prefill size. Compilation remains enabled. No offload or modality changes are introduced.

The active root .env and configs/.env.qwen3.8-9b-distill-fp8 are updated together. The private .env backup remains under the ignored .venv/.llm-framework directory. The shared profile contains no HF_TOKEN.

## Verification

- `.venv/bin/python tests/manual/verify_qwen_fp8_config.py`: passed. Installed vLLM CLI accepts the settings. Its actual profiling helper is exercised with a fake allocator: 256 blocks before, 2 after. This verifies the allocation policy, not actual GPU memory consumption.
- `.venv-test/bin/pytest tests/test_static_files.py tests/test_backend_args.py -q`: 40 passed, no skips.
- `git diff --check`: passed.
- No model service started or stopped. Actual loading, 32K requests and CUDA graph capture remain to be verified on the next user-run start.sh.

Reference: [vLLM Qwen configuration tips](https://docs.vllm.ai/projects/recipes/en/latest/Qwen/Qwen3.5.html#configuration-tips). The installed source and supplied traceback identify the exact failing path for this version.

## Follow-up: final KV cache capacity

The next user-run startup confirms the graph-profiling fix: CUDA graph capture completed and used 0.04 GiB. A later guard now fails: a 32768-token request needs 1.11 GiB of KV memory, but only 1.04 GiB is available to that check (the earlier worker log reports 1.06 GiB before cache accounting).

Increase gpu_memory_utilization from 0.92 to 0.94 in the active .env and shared profile. On the 15.47 GiB GPU this adds about 0.31 GiB to the engine budget. Assuming the same profiled costs, that leaves about 1.35 GiB for the check, about 0.24 GiB above its recorded requirement. Keep context=32768, max_num_seqs=2, prefill=1024 and graph captures=[1,2]. No model, precision or modality changes are made.

At inspection time the active .env had diverged from the submitted log: utilization=0.75 and max_num_seqs=16. Preserve a private backup, then align those two values with the corrected shared profile. Other active values remain intact.

The saved verifier now invokes the installed vLLM KV capacity guard against the recorded budget: the old capacity fails, and the increased estimated capacity passes. This is a replay of measurements, not an engine startup or a new GPU measurement. Configuration/argument tests: 40 passed; whitespace checks passed. No service started or stopped. Real startup must still confirm the new memory profile.
