# Native llama.cpp backend

## Stage 1: implementation

- Register `BACKEND=llama`. Launch `.venv/bin/llama-server` with a local GGUF path, API model alias and framework-owned loopback port.
- Select one GGUF quantization and all its shards. Keep existing Safetensors/BIN behavior for other backends. No projector download or vision support is added.
- Allow download selection through an optional adapter method. Existing adapters and test backends keep the default selection rules.
- Report native installation and argument errors through the framework, closing the service socket.
- Add a separate native installer pinned to llama.cpp b11869. CPU and CUDA builds live under `.venv`. CUDA builds require the existing complete project CUDA toolkit. The installer never starts a model server.
- Add installation and configuration instructions. Leave the active `.env` unchanged.

## Verification

Targeted tests: 60 passed, including GGUF download through the local fake Hub, shard selection, native launch arguments, missing binary diagnostics, existing adapters, registry, metadata and static checks. Installer shell syntax and git diff whitespace checks passed.

Native compilation, CUDA linking, real model loading and inference performance remain unverified. No model service was started. The native binary must be installed before using the new backend.

## Stage 2: full regression

The first default run found two tests with hardcoded backend names: 208 passed, 2 failed, 2 real integration tests deselected. Add llama to those expected name lists. The repeated default run passed: **210 passed, 2 deselected**, 55.60 seconds. The two deselected tests need real GPU/network models and were not run. No model server was started.

The existing project environment contains nvcc, cuda_runtime.h, cublas_v2.h, libcudart.so.13 and libcublas.so.13 under nvidia/cu13. This is a file-presence check only; native compilation and CUDA linking remain unverified.
