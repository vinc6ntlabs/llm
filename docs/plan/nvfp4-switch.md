# NVFP4 switch — 2026-11-06

## Requested behavior

Use the NVFP4 author's parameters, keep image/video processing available, and validate speed/stability only. The selected profile is native llama.cpp b11869 with -ngl 99, one slot, the previously requested 32768 context, and an external matching F16 projector. The author's minimal example uses context 8192; preserving 32K is an explicit project adaptation. Do not claim 142/200 tokens/s until measured locally.

## Preparation verified

- Native llama-server compiled for sm_120a, including mmq-instance-nvfp4.cu. Version reports commit d327bf1.
- Fix FindCUDAToolkit overrides so runtime, cuBLAS and cuBLASLt resolve to .venv/nvidia/cu13. ldd now confirms all three CUDA 13 libraries from .venv. The host libcuda driver remains system-provided.
- Native CLI accepts the new profile. pip check passes. Bash/Python syntax checks pass. Config/native adapter/install-info tests: 35 passed, no skips.
- Add pinned, digest-checked FFmpeg tooling for native video decoding. ffmpeg installed; ffprobe download is still running at this checkpoint.
- Add scripts/prepare_nvfp4.py to cache and verify the NVFP4 weights and pinned F16 projector from the same distilled base model. The shared config contains no token.

## In progress — not yet switched

The active root .env and Pi default still select the working FP8 vLLM service. Framework PID 3404146 remains on port 8000; it must only be stopped once replacement files are ready and its running/waiting request metrics are idle.

The 5.33 GB NVFP4 file has not completed downloading. Xet stalled, sequential HTTP was slow, and a resumable range helper is now active under the ignored .venv/.llm-framework/download_nvfp4_ranges.py. It stores verified Content-Range parts in nvfp4-parts and will check the author's whole-file SHA256 before installing the Hugging Face snapshot. Published SHA256: d5a4bd9f9434d368a5d538d6d3b2c223ccee3ab74f9640e98af7c1efe7fce807. Revision: 6e0a3e0c14e721985eaab14919846558c7d89f55. Snapshot repo: DNR-AI/Qwen3.8-9B-Distill-NVFP4-GGUF.

The external projector still needs downloading after the main snapshot is cached. Run prepare_nvfp4.py again then; it can reuse the verified model snapshot. Projector revision: 5051cb0633dede303fe5b7db2394c17e9c67b344. Projector repo: superisaac1262/Qwen3.8-9B-Distill-GGUF.

Logs: /tmp/llm-nvfp4-parts.log, /tmp/llm-media-install.log, /tmp/llm-llama-cuda-install-final.log. No failed candidate service is running. The existing FP8 service has not been interrupted.

The user was asked asynchronously whether to continue full downloading/testing (possibly over one hour at observed ~1 MB/s) or only finish config for later user-run downloads. No answer yet at this checkpoint. Continue downloads unless steered otherwise; never report a completed switch or measured NVFP4 speed before verification.

## Remaining

1. Complete weight checksum, projector and media tools, or honor user preference for config-only delivery.
2. Backup private active .env, preserve its HF_TOKEN and connection values while selecting the shared NVFP4 model/backend/args.
3. When idle, stop only the identified old framework, start replacement via start.sh, validate GPU offload, projector load and context. Roll back to FP8 if it fails.
4. Update Pi registration/default to the matching llama provider/model ID, preserving old entries and credentials and keeping text/image inputs.
5. Run reproducible benchmark and bounded text stability probes. Existing stress_local.py currently hardcodes the old model via its helper and needs adapting to discovery; do not send old-model requests to the new server.
6. Record measured results, verify/commit final changes, and report service state explicitly.

## Preparation checkpoint update

FFmpeg and ffprobe are both installed and execute successfully (7.0.2-static). The new llama-cpp model is registered in Pi with text/image input; its default still selects FP8. Runtime/BLAS linkage is verified against .venv CUDA 13. Downloads remain active (weights above 3 GB, projector around 0.3 GB), with no service interruption. Projector range helper: .venv/.llm-framework/download_projector_ranges.py; both range helpers verify whole-file SHA256 before installing snapshots.

## Complete

Both snapshots and their full SHA256 values are verified. Native runtime is active; model props reports NVFP4 with vision/video enabled and one 32K slot. Pi default is updated. The active private .env was changed while preserving credentials and connection settings. Median short decode is 121.88 tokens/s versus the prior 79.92, a 52.5% increase. Context 8192 and one-thread probes did not improve it; retain 32K/default threads. The final restored service passed the 31K, paired-request and thinking stability probes. Full default regression: 211 passed, 2 deselected.

Final framework PID 3514842, native PID 3514907, port 8000. Old FP8 and temporary trial services are stopped. Full result and tradeoffs: docs/test/qwen-nvfp4-runtime.md. This install/download investigation exceeded the AGENTS.md per-task token budget; work was checkpointed in stage commits rather than hiding the overrun.

## Follow-up: use the author's published server defaults

At the user's request, change the active .env and shared profile to `-ngl 99 -c 8192`, remove the explicit -np 1 and temperature/top-p/top-k/repetition overrides, and leave native defaults in control. Keep Jinja and the local projector for existing tool/image/video support. Host, public port and model alias remain framework-owned. The installed b11869 server defaults to automatic parallelism (4 slots with unified KV); do not describe this configuration as an explicitly single-slot profile.

Pi's model context is now 8192 with a 2048 output budget; credentials, old models and image input are preserved. Private backups were saved. The prior 32K measurements remain historical, not a validation of the newly prepared defaults. Native CLI accepts the arguments and 23 static checks pass. No service was started, stopped or restarted: a user-run framework was detected on port 8000 (PID 184537), so the edits take effect when the user restarts it. Published 142 tokens/s is not a guaranteed local result; the model card provides a startup example rather than a full reproducible benchmark command.
