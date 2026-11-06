# DFlash context capacity, performance and GPU memory

Date: 2026-11-06 (Asia/Shanghai).

## Configuration and method

RTX 5070 Ti 16 GB; DNR-AI/Qwen3.8-9B-Distill-NVFP4-GGUF target;
qwen35-9b-dflash-Q4_K_M.gguf draft; n-max 7; one slot; default F16 target
and draft KV; vision projector enabled. Only -c changes between 32768,
65536 and 131072. Default native memory fitting remains enabled. Every trial
reports the requested context and succeeds with a near-limit request.

The short benchmark uses three fixed 512-token generation tasks, after one
excluded warmup, at temperature 0.6, top-p 0.95, top-k 20 and seed 42.
Each trial also processes the same 8031-token input and a near-limit input,
then generates 128 tokens. Prompt caching is disabled. Input consists of
synthetic reference notes followed by a code-generation request.

GPU memory is total GPU 0 use, including desktop processes, sampled every
200 ms across startup and inference. Idle use is queried after readiness.
The sample maximum can miss shorter allocation spikes. GiB = MiB / 1024.
There is one pass per profile; small speed differences are not statistically
established. Long synthetic input is a capacity/performance check, not a
long-context retrieval or model-quality evaluation. No image/video accuracy
or concurrent multimodal workload is tested.

## Equal-input comparisons

| Context limit | Ready idle MiB (GiB) | Sampled peak MiB (GiB) | Short decode mean tokens/s | Same 8031-token input: prefill s / decode tokens/s |
| --- | ---: | ---: | ---: | ---: |
| 32K | 9582 (9.36) | 9718 (9.49) | 181.60 | 3.43 / 122.69 |
| 64K | 10766 (10.51) | 10902 (10.65) | 176.88 | 3.28 / 122.17 |
| 128K | 13134 (12.83) | 13270 (12.96) | 176.15 | 3.37 / 122.09 |

The larger configured limit reserves more memory. The peak increase over
32K is 1184 MiB (1.16 GiB) for 64K, and 3552 MiB (3.47 GiB) for 128K.
The same 8K workload has similar throughput at all three limits.

## Near-limit input comparisons

| Context limit | Actual input tokens | Prefill seconds | Prefill tokens/s | Decode tokens/s | Request wall seconds |
| --- | ---: | ---: | ---: | ---: | ---: |
| 32K | 31771 | 13.28 | 2392.85 | 109.94 | 14.47 |
| 64K | 64541 | 30.77 | 2097.47 | 91.65 | 32.22 |
| 128K | 130076 | 77.03 | 1688.61 | 74.81 | 79.34 |

These rows process different input lengths. They show the cost of consuming
more history, not just changing the maximum capacity. All requests return
128 tokens with real DFlash proposal and acceptance activity. No OOM occurs.

## Evidence and restoration

The saved [runner](../../tests/manual/compare_contexts.py) can repeat the test.
The [complete result](context-comparison.json) contains phase memory peaks,
native timing counters, startup diagnostics and the restored process ID.
Short benchmark detail: [32K](context-32768-short.json),
[64K](context-65536-short.json), [128K](context-131072-short.json).

The original 32K DFlash service is restored. A normal API request passes,
the effective context is 32768, vision/video remain enabled, and active env
arguments match the saved baseline. Reports contain no configured HF token.

Final default regression suite: 219 passed; 2 external integration tests were
deselected and not run. Saved manual GPU trials above were run separately.
Script syntax checks and git diff --check pass.
