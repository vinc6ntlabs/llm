# GGUF files with vLLM

The vLLM adapter installs the official `vllm-gguf-plugin==0.0.5` alongside
vLLM 0.32.0. Use the native `--model-weights` option to select an exact
repository-relative GGUF filename. The downloader fetches that quantization
and its shards, and the adapter resolves both the model argument and weight
option to the cached local file. Safetensors selection is unchanged.

Example for a compatible GGUF (replace all example names and local paths):

```text
MODEL_ID=Owner/Compatible-GGUF
BACKEND=vllm
BACKEND_ARGS=--model-weights Model-Q4_K_M.gguf --tokenizer /cache/base-tokenizer --hf-config-path /cache/base-config --max-model-len 262144
```

The framework runs offline. Prepare the base configuration, tokenizer and any
required processor files locally. For a supported vision model, pass a matching
local projector using `--model-loader-extra-config '{"mm_proj":"/cache/vision.gguf"}'`.
The adapter preserves this argument; the target downloader does not fetch an
external projector. Context and feature compatibility require runtime testing.

## Current NVFP4 model limitation

The requested DNR-AI/Qwen3.8-9B-Distill-NVFP4-GGUF contains 199 NVFP4/type-40
tensors, 573 F32, 46 BF16, 2 Q5_K, 2 Q8_0 and 1 Q6_K tensor. The official
plugin's supported dequantization and matrix multiplication sets omit NVFP4.
Its linear implementation rejects unsupported types. Supporting GGUF storage
does not add a computation kernel for every quantization type.

Consequently the active `.env` remains on the working llama backend, including
its configured 256K context and vision projector. Merely setting BACKEND=vllm
would not produce a runnable service for this file. A compatible NVFP4 GGUF
kernel/loader implementation or a different vLLM-compatible checkpoint is needed.
No conversion, model replacement or text-only restriction was applied.

Check a local file with:

```sh
.venv/bin/python tests/manual/verify_vllm_gguf_types.py /cache/model.gguf
```

Exit code 2 means the installed plugin lacks at least one tensor type. A zero
exit code checks types only; it does not prove architecture, vision, capacity
or inference correctness.

Sources: [vLLM GGUF guide](https://docs.vllm.ai/en/latest/features/quantization/gguf/),
[official plugin](https://github.com/vllm-project/vllm-gguf-plugin),
[target model](https://huggingface.co/DNR-AI/Qwen3.8-9B-Distill-NVFP4-GGUF).

## Verification

The 58 focused adapter, dependency and downloader tests pass. Installed the
published 0.0.5 plugin wheel and gguf 0.19.0 in the project venv, preserving
vLLM and PyTorch versions. The saved type probe against the actual cached
target exits 2 and reports `unsupported: ["NVFP4"]`. No target vLLM engine was
started and no service was stopped. This is a verified compatibility blocker,
not a successful model launch or a throughput benchmark.

The full suite initially found missing acceptance-criteria prefixes in the new
test docstrings (including the earlier native DFlash regression). Added the
required prefixes. Plugin registration independently resolves `GGUFConfig`
and `GGUFModelLoader` in the project environment.
