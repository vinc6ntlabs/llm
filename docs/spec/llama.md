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

The CUDA option requires `.venv`'s CUDA 13 toolkit, including runtime headers and cuBLAS. It sets CUDA_HOME, CUDA_PATH and CUDACXX from `.venv`, and does not use the system nvcc. The current vLLM environment supplies this toolkit; a fresh environment needs a complete CUDA toolkit before using this option. Driver compatibility remains required. C/C++ compilers are host tools.

## Configure

Set the repository in `MODEL_ID`, and the exact repository-relative GGUF filename in `BACKEND_ARGS`. Example (replace the repository and filename):

```text
MODEL_ID=Owner/Model-GGUF
BACKEND=llama
BACKEND_ARGS=--model Model-Q4_K_M.gguf --ctx-size 32768 --n-gpu-layers 99 --parallel 1 --jinja
```

Keep these values in the root `.env`, then run `./start.sh`. Keep HF_TOKEN private. The root `.env` remains unchanged by this feature.

The downloader selects just the specified GGUF. It automatically includes all shards of a split GGUF and starts from the first shard. With exactly one language-model GGUF in the repository, `--model` can be omitted. Multiple quantizations require explicit selection. Vision projectors are excluded; this first implementation supports text inference.

`--model`, `--alias`, `--host` and `--port` use the downloaded local weights and framework address. Other native server arguments pass through. Do not use vLLM-specific flags in this profile. Context and GPU layer counts depend on available memory. Missing server installations and ambiguous GGUF selections produce an error.

References: [server parameters](https://github.com/ggml-org/llama.cpp/blob/b11869/tools/server/README.md), [build instructions](https://github.com/ggml-org/llama.cpp/blob/b11869/docs/build.md).
