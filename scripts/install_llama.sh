#!/usr/bin/env bash
# Build the native server inside the existing project environment.
set -euo pipefail
cd "$(dirname "$0")/.."
export VIRTUAL_ENV="$PWD/.venv"
export PATH="$VIRTUAL_ENV/bin:$PATH"
if [ ! -x "$VIRTUAL_ENV/bin/python" ]; then
    echo 'Create .venv with python3 -m venv .venv first.' >&2
    exit 1
fi
cuda=OFF
cuda_flags=()
case "${1-}" in
    '') ;;
    --cuda) cuda=ON ;;
    *) echo 'Usage: scripts/install_llama.sh [--cuda]' >&2; exit 1 ;;
esac
if [ "$cuda" = ON ]; then
    cuda_root=$("$VIRTUAL_ENV/bin/python" -c 'import sysconfig; print(sysconfig.get_path("purelib") + "/nvidia/cu13")')
    if [ ! -x "$cuda_root/bin/nvcc" ]; then
        echo 'CUDA build requires the project CUDA toolkit under .venv (see docs/spec/llama.md).' >&2
        exit 1
    fi
    export CUDA_HOME="$cuda_root" CUDA_PATH="$cuda_root" CUDACXX="$cuda_root/bin/nvcc"
    export PATH="$cuda_root/bin:$PATH"
    # FindCUDAToolkit otherwise finds an older system CUDA library first.
    cuda_flags=("-DCUDAToolkit_ROOT=$cuda_root"
        "-DCUDA_cudart_LIBRARY=$cuda_root/lib/libcudart.so.13"
        "-DCUDA_cublas_LIBRARY=$cuda_root/lib/libcublas.so.13"
        "-DCUDA_cublasLt_LIBRARY=$cuda_root/lib/libcublasLt.so.13"
        "-DCMAKE_BUILD_RPATH=$cuda_root/lib")
fi
"$VIRTUAL_ENV/bin/python" -m pip install --no-input cmake ninja
source_dir="$VIRTUAL_ENV/.llm-framework/llama.cpp-b11869"
if [ ! -d "$source_dir/.git" ]; then
    git clone --depth 1 --branch b11869 https://github.com/ggml-org/llama.cpp.git "$source_dir"
fi
patch_file="$PWD/scripts/patches/llama-draft-embedding-width.patch"
if git -C "$source_dir" apply --check "$patch_file" 2>/dev/null; then
    git -C "$source_dir" apply "$patch_file"
elif ! git -C "$source_dir" apply --reverse --check "$patch_file" 2>/dev/null; then
    echo 'Cannot apply the draft embedding-width check to the pinned llama.cpp source.' >&2
    exit 1
fi
cmake -S "$source_dir" -B "$source_dir/build-$cuda" -G Ninja \
    -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF -DGGML_CUDA="$cuda" \
    -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF -DLLAMA_BUILD_SERVER=ON "${cuda_flags[@]}"
cmake --build "$source_dir/build-$cuda" --target llama-server --parallel 4
ln -sfn "$source_dir/build-$cuda/bin/llama-server" "$VIRTUAL_ENV/bin/llama-server"
"$VIRTUAL_ENV/bin/llama-server" --version
