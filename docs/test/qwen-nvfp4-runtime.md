# NVFP4 native runtime — 2026-11-06

## Delivered configuration

The active root .env selects DNR-AI/Qwen3.8-9B-Distill-NVFP4-GGUF with BACKEND=llama. Public template: configs/.env.qwen3.8-9b-nvfp4-llama. It uses the author's -ngl 99 GPU setting, one slot, Jinja and the matching external F16 projector. Context remains 32768, an explicit adaptation of the author's 8192 example to the user's earlier context requirement. The author allows increasing context. This is not the author's four-slot aggregate throughput configuration.

The private HF_TOKEN and connection/cache settings were preserved; rollback copies are under .venv/.llm-framework. Pi now defaults to llama-cpp / DNR-AI/Qwen3.8-9B-Distill-NVFP4-GGUF, with 32768 context, 8192 output budget and text/image input. Old Pi registrations remain available. Existing Pi sessions need a model selection or restart.

Native server props confirms model_ftype=NVFP4, vision=true, video=true, total_slots=1 and context=32768. No media quantity or resolution restrictions were added. Image/video accuracy and media stress testing were excluded at the user's request.

## Installed files and runtime

- llama.cpp source tag b11869, commit d327bf1, compiled for sm_120a including the NVFP4 MMQ kernel. A shallow clone reports build number 1; the source tag/commit identifies the actual version.
- Runtime, cuBLAS and cuBLASLt resolve to .venv/nvidia/cu13. The system NVIDIA driver remains unchanged. No clock, power-limit, driver or firmware settings were changed.
- Pinned static FFmpeg and ffprobe execute from .venv/bin, version 7.0.2-static.
- NVFP4 revision 6e0a3e0c14e721985eaab14919846558c7d89f55 verified against published SHA256 d5a4bd9f9434d368a5d538d6d3b2c223ccee3ab74f9640e98af7c1efe7fce807.
- Projector revision 5051cb0633dede303fe5b7db2394c17e9c67b344 verified against SHA256 bcd14a9229b2904397a4c48cccbebe2f66ca44e951874b6bdde712a53fd84f10. Language embedding and projector output dimensions are both 4096.

Downloads were slow and required a resumable range transfer after Xet stalled. All parts were range-validated and the assembled files were SHA256-verified before switching. The working FP8 service stayed available until preparation completed. It was idle when stopped.

## Measurements

Three short streamed requests, 128 generated tokens each, temperature 0.6, top_p 0.95, top_k 20 and request-level thinking disabled:

| Setup | Decode median | Warm TTFT range |
| --- | --- | --- |
| Prior FP8/vLLM baseline | 79.92 tokens/s | 50–60 ms |
| NVFP4/llama.cpp, 32K | 121.88 tokens/s | 139–145 ms |
| NVFP4, author's 8K context | 122.09 tokens/s | 128–130 ms |
| NVFP4, 32K with one CPU thread | 121.11 tokens/s | 129–141 ms |

The measured decode improvement over the prior baseline is 52.5%. Short TTFT is higher, so this is a generation-throughput improvement, not an improvement in every latency metric. Neither reducing context nor forcing one CPU thread reproduced the author's 142 tokens/s. Keep 32K and default thread selection. No 200 tokens/s claim is supported.

Raw records: qwen-nvfp4-baseline.json and qwen-nvfp4-comparison.json. These small samples do not prove a global optimum or isolate every hardware/runtime difference from the author's measurement.

## Stability and tradeoffs

The final restored profile passed 14 requests over about 47 seconds: one 31,028-token input, six waves of paired ~6K-token requests, and one thinking-enabled request. No OOM, timeout or server exit occurred. Near-limit decode was about 104 tokens/s, with ~5.16 s TTFT. Thinking-enabled decode was about 123 tokens/s. This is bounded verification, not an extended soak test. Output was deliberately capped; response quality and completeness were not evaluated.

One slot queues concurrent requests. Paired request decode was about 119–121 tokens/s, but the second request waited roughly 4 seconds for its first token. Do not sum these per-request rates as simultaneous aggregate throughput. The prior FP8 profile had two active sequences and different queue behavior. Total observed GPU memory after the native checks was about 7.2 GiB, versus about 13.5 GiB for the previous profile.

## Checks and final state

- Native CLI profile, CUDA device detection, ldd linkage and pip check passed.
- Focused config/adapter/install tests: 35 passed.
- Full default regression: 211 passed, 2 real external integration tests deselected.
- Final active endpoint and native props verified; Pi model registry accepts NVFP4 with images enabled.
- Bash/Python syntax and whitespace checks passed.
- The selected native service remains running on port 8000: framework PID 3514842, server PID 3514907. Final log: .venv/.llm-framework/native-restored.log. The previous vLLM process and temporary comparison services are stopped.

Reproduce the short test with `python3 tests/manual/benchmark_local.py --output /tmp/nvfp4.json`, or the bounded stability test with `.venv/bin/python tests/manual/stress_local.py /tmp/nvfp4-stability.json`. The comparison script temporarily restarts an idle native service and restores its active profile; use it only during maintenance.

Source: [NVFP4 author's requirements and commands](https://huggingface.co/DNR-AI/Qwen3.8-9B-Distill-NVFP4-GGUF#how-to-run). The author's advertised 142 tokens/s and four-slot ~417 aggregate tokens/s are separate published results, not measurements reproduced here.
