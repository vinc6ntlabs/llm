# llama.cpp backend

Use `BACKEND=llama` for native llama.cpp and GGUF weights. Existing vLLM and Transformers profiles remain available. The framework uses the same API proxy, health checks and process cleanup.

## Install the native server

The native server is separate from Python dependencies. First create `.venv` if it does not exist. You need Git, a C/C++ compiler and a working build toolchain. The installer installs CMake and Ninja into `.venv`, clones the fixed llama.cpp tag `b11869`, builds the server, and links `.venv/bin/llama-server` to the build output. It does not start a service.

```bash
python3 -m venv .venv  # Only if .venv does not exist.
scripts/install_llama.sh          # CPU build
# Or, with the project CUDA toolkit already installed:
scripts/install_llama.sh --cuda
```

The CUDA option requires `.venv`'s CUDA 13 toolkit, including runtime headers and cuBLAS. It sets CUDA_HOME, CUDA_PATH and CUDACXX from `.venv`, and does not use the system nvcc. The current vLLM environment supplies this toolkit; a fresh environment needs a complete CUDA toolkit before using this option. The installer pins runtime and cuBLAS lookup to this project toolkit; the host driver library remains system-provided. Driver compatibility remains required. C/C++ compilers are host tools.

The installer also applies the saved draft embedding-width check. DFlash/DSpark
drafts that use embeddings of the wrong width fail with a descriptive context
initialization error instead of a GGML assertion. This does not convert or
adapt a draft trained for another target. Verification is recorded in
[the DSpark trial report](../test/dspark-three-9b.md).

## Configure

Set the repository in `MODEL_ID`, and the exact repository-relative GGUF filename in `BACKEND_ARGS`. Example (replace the repository and filename):

```text
MODEL_ID=Owner/Model-GGUF
BACKEND=llama
BACKEND_ARGS=--model Model-Q4_K_M.gguf --ctx-size 32768 --n-gpu-layers 99 --parallel 1 --jinja
```

Keep these values in the root `.env`, then run `./start.sh`. Keep HF_TOKEN private. The installation and preparation scripts do not edit the root `.env`; it selects the active runtime.

The downloader selects just the specified GGUF. It automatically includes all shards of a split GGUF and starts from the first shard. With exactly one language-model GGUF in the repository, `--model` can be omitted. Multiple quantizations require explicit selection. The model downloader does not fetch external vision projectors. To retain image/video input, cache a matching projector and pass its local path with `--mmproj`. The native server offloads the projector to the GPU by default. Video decoding also requires ffmpeg and ffprobe in PATH.

`--model`, `--alias`, `--host` and `--port` use the downloaded local weights and framework address. Other native server arguments pass through. Do not use vLLM-specific flags in this profile. Context and GPU layer counts depend on available memory. Missing server installations and ambiguous GGUF selections produce an error.

References: [server parameters](https://github.com/ggml-org/llama.cpp/blob/b11869/tools/server/README.md), [build instructions](https://github.com/ggml-org/llama.cpp/blob/b11869/docs/build.md).


## Qwen3.8 NVFP4 profile

The profile `configs/.env.qwen3.8-9b-nvfp4-llama` uses the NVFP4 author's `-ngl 99` and native sampling/parallel defaults, with Jinja and the external projector retained for tool/media support. Context is 32768 and Pi's output budget is 8192: the author's 8192 context example caused Pi to clamp output to one token because of its 4096-token safety reserve plus prompt estimation. Earlier local 8K/32K benchmarks showed similar decode rates. Published throughput is not a guaranteed local result.

Prepare the native tools and files before switching the root .env:

```bash
scripts/install_llama.sh --cuda
.venv/bin/python scripts/install_media.py
HF_HUB_DISABLE_XET=1 .venv/bin/python scripts/prepare_nvfp4.py
```

The preparation script verifies the model against the author's published SHA256 and caches a pinned same-model F16 projector from `superisaac1262/Qwen3.8-9B-Distill-GGUF`. Its project-local symlink is used by `--mmproj`. The media installer verifies pinned archive digests and keeps ffmpeg/ffprobe under .venv. It supports Linux x86_64.

After stopping an old service, copy the profile to .env and restore your private HF_TOKEN if needed. Keep the previous profile as a rollback. Do not apply vLLM's FP8 performance claims to this different runtime. Actual speed depends on workload and must be measured after loading.
