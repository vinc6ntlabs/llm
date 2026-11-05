# Multimodal performance tuning — 2026-11-06

## Result

Keep the vision encoder, image input and video input enabled. Do not add media-count or resolution restrictions. Pi's local model registration now accepts text and images. The selected running profile retains 32768 context, GPU utilization budget 0.94, two active sequences, CUDA graph sizes [1,2], compilation, interactivity mode and the Qwen coding sampling defaults. Change the prefill budget from 1024 to 2048.

This is the best long-input result among the three tested budgets, not a claim of a global optimum. Image/video accuracy and media stress testing are outside the user's final requested scope.

## Comparison

All measurements below use the same local model and hardware, with vision enabled. Each budget has three short requests and two ~20K-token requests. Thinking is disabled for those request bodies only.

| Prefill budget | Short median TTFT | Short median decode | 20,026-token input mean TTFT |
| --- | --- | --- | --- |
| 512 | 35.6 ms | 80.25 tokens/s | 2.8794 s |
| 1024 | 47.3 ms | 79.99 tokens/s | 2.82695 s |
| 2048 | 45.8 ms | 79.97 tokens/s | 2.24065 s |

The selected budget reduces the measured long-input TTFT about 20.7% against 1024, with similar decode speed. These are small samples, not statistical performance guarantees. The 512 setting has lower short-request TTFT in this run but substantially slower long-input prefill. Pi's large coding prompts motivated selecting 2048.

Raw data: `qwen-multimodal-performance-trials.json`. Its first two records retain earlier failed synthetic screenshot-accuracy assertions. Those assertions occurred before the user excluded accuracy from the task; they are not startup or text-speed failures. `rate_stability_passed` records that distinction. The initial 512 run was interrupted when scope changed, and then rerun without media requests. No further screenshots were tested.

## Selected-profile stability

The actual framework reports 1.35 GiB KV capacity and 39,416 cached tokens, about 1.20 full 32768-token requests. Two active sequence slots do not mean two simultaneous full 32K contexts can reside in the cache.

`stress_local.py` completes 14 requests: one 31,028-token input, six waves of two concurrent ~6K-token inputs, and one thinking-enabled request. All succeed. Near-limit decode is 73.4 tokens/s and TTFT 3.79 s. Paired request decode rates are about 68–75 tokens/s each. Thinking-enabled decode is 80.06 tokens/s with 45 ms TTFT. The 35-second run has no timeouts, OOMs or process exits. This is a bounded stability check, not a long-duration soak test. Synthetic responses are deliberately capped for measurement; response completeness and quality are not tested.

The streamer now counts vLLM's `reasoning` delta field as well as `reasoning_content` and `content`. Omitting it had inflated an initial thinking-mode result; the saved stability data is from the corrected rerun.

## Verification and service state

- Actual startup, three prefill budgets and the selected-profile stability run completed.
- Installed-vLLM profile verification passes; multimodal mode remains enabled.
- Final default regression: 210 passed, 2 real external integration tests deselected. An earlier regression invocation was invalidated by editing the protected .env during its run; the final invocation completed after config edits, with exit code 0.
- Pi model listing shows images=yes. Its private configuration and backups are not committed.
- The selected service remains running on port 8000. Framework PID at delivery: 3404146; engine PID: 3404970. Logs: `.venv/.llm-framework/multimodal-final.log`. Trial servers were stopped.

## Reproduction

Run trials only when port 8000 is free; the runner manages only the processes it starts and leaves no server running:

```bash
.venv/bin/python tests/manual/tune_multimodal_performance.py --batches 512 1024 2048
```

To check an already-running selected service without restarting it:

```bash
.venv/bin/python tests/manual/stress_local.py /tmp/mm-stability.json
.venv/bin/python tests/manual/verify_qwen_fp8_config.py
```

The current [FP8 model author's example](https://huggingface.co/Sohailhosseini/Qwen3.8-9B-Distill-FP8#usage) specifies 32768 context but no 200 tokens/s benchmark. The related [NVFP4 GGUF author](https://huggingface.co/DNR-AI/Qwen3.8-9B-Distill-NVFP4-GGUF) reports 142 tokens/s on a 5070 Ti with llama.cpp b11869 and -ngl 99, and about 417 aggregate tokens/s at four concurrent requests. These are a different quantization and runtime; they do not establish a 200 tokens/s target for this FP8/vLLM profile.
