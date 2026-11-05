# Qwen FP8 performance audit — 2026-11-06

## Measured baseline

The user's service was running normally. Read-only metrics showed no queued requests when the benchmark began. Three sequential 128-token streamed requests through the public framework API, with thinking disabled only in those requests, measured:

| Run | TTFT | Approximate decode rate |
| --- | --- | --- |
| 0 | 140 ms | 79.22 tokens/s |
| 1 | 60 ms | 79.92 tokens/s |
| 2 | 50 ms | 80.07 tokens/s |

Raw results: `qwen-fp8-performance-baseline.json`. Reproduce after restarting with the new configuration:

```bash
python3 tests/manual/benchmark_local.py --output /tmp/qwen-after.json
```

This is a short-prompt decode baseline, not a long-context or concurrent workload benchmark. The first request can include warmup. The benchmark caps output at 128 tokens to measure decoding; it does not measure answer quality. Thinking remains available for ordinary requests. Unused VRAM is not a measure of missing compute throughput; peak activations and KV capacity need headroom.

## Unlock compatibility

The user's reference is the GPU tensor unlock used on RTX 3090/4090. [gpu-unlock's support table](https://github.com/Zagitta/gpu-unlock#supported-gpus) explicitly excludes RTX 50 / Blackwell. The [UEFI unlocker's Blackwell status](https://github.com/physicsdolphin/nv-uefi-unlocker) also does not claim a working RTX 5070 Ti unlock. No firmware, driver, kernel module, power limit or clock setting was changed. Adding a fictitious engine flag would not provide this hardware feature.

## Configuration prepared for the next start

- Assume the existing Pi text/coding workflow. Add `--language-model-only` to skip the unused vision encoder. Image/video inputs are no longer supported by this profile. This releases vision-model memory; it is not evidence of faster text decoding.
- Add `--performance-mode interactivity`, supported by the installed vLLM 0.32.0, for the low-concurrency workload. Existing capture sizes [1,2] already overlap its fine-grained graph policy, so this flag alone may have little effect.
- Use Qwen's precise coding sampling defaults: temperature 0.6, top_p 0.95, top_k 20, min_p 0, presence_penalty 0, repetition_penalty 1. These are generation behavior settings, not a measured kernel speedup. Request values can override engine defaults.
- Keep 32768 context, GPU budget 0.94, two active sequences, prefill 1024, compilation, CUDA graphs and Qwen parsers. Do not raise memory utilization just to fill VRAM.
- Do not enable MTP blindly: the cached checkpoint config has mtp_num_hidden_layers=1, but its safetensors header contains no tensor names with mtp/nextn. MTP requires usable draft weights, not only that config field.

References: [quantizer's minimal vLLM example](https://huggingface.co/Sohailhosseini/Qwen3.8-9B-Distill-FP8#usage), [Qwen coding sampling and thinking guidance](https://huggingface.co/Qwen/Qwen3.5-9B#best-practices), [vLLM text-only configuration](https://docs.vllm.ai/projects/recipes/en/latest/Qwen/Qwen3.5.html), and the installed `vllm/config/vllm.py` performance-mode definition.

## Verification and limits

Installed vLLM parses the prepared configuration; the saved profile check verifies modality, mode, sampling defaults and previous memory fixes. Forty static/config argument tests pass. Whitespace checks pass. No service was started, stopped or restarted. The original service continued running during configuration edits. A private .env backup is saved under .venv/.llm-framework.

There is no measured comparison for the new startup settings yet. No claim of optimal performance or increased tokens/s is supported until the user restarts and repeats the same benchmark, including representative Pi context lengths. Existing baseline results confirm successful startup and generation of the earlier memory-fixed profile.
