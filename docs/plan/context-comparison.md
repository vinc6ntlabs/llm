# DFlash 32K, 64K and 128K comparison

Date: 2026-11-06 (Asia/Shanghai).

The user requests context performance and GPU-memory measurements. Keep the
active 9B NVFP4 target, Q4_K_M DFlash draft, n-max 7, one slot, default F16 KV,
sampling and vision/video configuration. Change only -c for each trial. Leave
the native runtime's default fitting behavior enabled and record failures.
Do not change the active env; restore its 32K service in a finally block.

Preparation is complete: the saved manual runner tests 32768, 65536 and
131072 sequentially. It reuses the short benchmark (one excluded warmup and
three measured prompts), then tests fixed 8K and near-limit input. GPU 0 total
memory is sampled every 200 ms across startup, short, fixed-8K and near-limit
phases. The idle value is queried after readiness. Desktop use is included;
the sample maximum is not an exact allocator peak. Script syntax and diff
checks pass.

Runtime measurements are complete. All three contexts pass, including their
near-limit requests, without OOM. Peak GPU use is 9718, 10902 and 13270 MiB.
The active env is unchanged. The restored 32K DFlash service passes a normal
API request and reports vision/video enabled. See the
[measurement report](../test/context-comparison.md) and saved JSON results.
