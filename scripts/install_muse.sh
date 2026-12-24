#!/usr/bin/env bash
# Build the native stort0/muse server inside the existing project environment.
set -euo pipefail
cd "$(dirname "$0")/.."
export VIRTUAL_ENV="$PWD/.venv"
export PATH="$VIRTUAL_ENV/bin:$PATH"

if [ ! -x "$VIRTUAL_ENV/bin/python" ]; then
    echo 'Create .venv with python3 -m venv .venv first.' >&2
    exit 1
fi
if [ "${1-}" = '-h' ] || [ "${1-}" = '--help' ]; then
    echo 'Usage: scripts/install_muse.sh'
    echo 'Environment overrides: MUSE_CUDA_ARCH (default 120a), MUSE_BUILD_JOBS (default 4)'
    exit 0
fi
if [ "$#" -gt 0 ]; then
    echo "Unknown argument: $1" >&2
    echo 'Usage: scripts/install_muse.sh' >&2
    exit 1
fi

cuda_root=$("$VIRTUAL_ENV/bin/python" -c 'import sysconfig; print(sysconfig.get_path("purelib") + "/nvidia/cu13")')
if [ ! -x "$cuda_root/bin/nvcc" ] || [ ! -f "$cuda_root/lib/libcudart.so.13" ]; then
    echo 'stort0/muse requires the project CUDA 13 toolkit under .venv (see docs/spec/muse.md).' >&2
    exit 1
fi

export CUDA_HOME="$cuda_root" CUDA_PATH="$cuda_root" CUDACXX="$cuda_root/bin/nvcc"
export PATH="$cuda_root/bin:$PATH"

"$VIRTUAL_ENV/bin/python" -m pip install --no-input cmake ninja

muse_commit="9be3a836d6a3df722c59a47a205c8e7ac4eaba13"
source_dir="$VIRTUAL_ENV/.llm-framework/muse-${muse_commit:0:10}"
if [ ! -d "$source_dir/.git" ]; then
    git clone https://github.com/stort0/muse.git "$source_dir"
fi
git -C "$source_dir" fetch --depth 1 origin "$muse_commit" >/dev/null 2>&1 || true
git -C "$source_dir" checkout --force "$muse_commit"
# Only the 3 CMake build submodules are needed; third_party/llama.cpp is only for offline weight packing.
git -C "$source_dir" submodule update --init third_party/basalt third_party/glaze third_party/asio

cuda_arch="${MUSE_CUDA_ARCH:-120a}"
jobs="${MUSE_BUILD_JOBS:-4}"
build_dir="$source_dir/build-${cuda_arch}"

cmake -S "$source_dir" -B "$build_dir" -G Ninja \
    -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_CUDA_COMPILER="$cuda_root/bin/nvcc" \
    -DCMAKE_CUDA_ARCHITECTURES="$cuda_arch" \
    -DCUDAToolkit_ROOT="$cuda_root" \
    -DCUDA_cudart_LIBRARY="$cuda_root/lib/libcudart.so.13" \
    -DCUDA_cublas_LIBRARY="$cuda_root/lib/libcublas.so.13" \
    -DCUDA_cublasLt_LIBRARY="$cuda_root/lib/libcublasLt.so.13" \
    -DCMAKE_EXE_LINKER_FLAGS="-Wl,--enable-new-dtags,-rpath,$cuda_root/lib"

cmake --build "$build_dir" --target muse --parallel "$jobs"
ln -sfn "$build_dir/muse" "$VIRTUAL_ENV/bin/muse"
"$VIRTUAL_ENV/bin/muse" --help >/dev/null
echo "[install_muse] Installed: $VIRTUAL_ENV/bin/muse (commit ${muse_commit:0:10}, arch ${cuda_arch})"
