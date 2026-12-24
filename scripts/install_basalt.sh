#!/usr/bin/env bash
# Build jesdga95/basalt (main + Pinned-RAM token_embd offload patch) inside .venv.
set -euo pipefail
cd "$(dirname "$0")/.."
export VIRTUAL_ENV="$PWD/.venv"
export PATH="$VIRTUAL_ENV/bin:$PATH"

if [ ! -x "$VIRTUAL_ENV/bin/python" ]; then
    echo 'Create .venv with python3 -m venv .venv first.' >&2
    exit 1
fi
if [ "${1-}" = '-h' ] || [ "${1-}" = '--help' ]; then
    echo 'Usage: scripts/install_basalt.sh'
    echo 'Environment overrides: BASALT_CUDA_ARCH (default 120), BASALT_BUILD_JOBS (default 4), BASALT_MODELS (default museglimmer)'
    exit 0
fi
if [ "$#" -gt 0 ]; then
    echo "Unknown argument: $1" >&2
    echo 'Usage: scripts/install_basalt.sh' >&2
    exit 1
fi

cuda_root=$("$VIRTUAL_ENV/bin/python" -c 'import sysconfig; print(sysconfig.get_path("purelib") + "/nvidia/cu13")')
if [ ! -x "$cuda_root/bin/nvcc" ] || [ ! -f "$cuda_root/lib/libcublas.so.13" ]; then
    echo 'Basalt requires the project CUDA 13 toolkit under .venv (see docs/spec/basalt.md).' >&2
    exit 1
fi

export CUDA_HOME="$cuda_root" CUDA_PATH="$cuda_root" CUDACXX="$cuda_root/bin/nvcc"
export PATH="$cuda_root/bin:$PATH"

"$VIRTUAL_ENV/bin/python" -m pip install --no-input cmake ninja

# Pinned jesdga95/basalt main (includes merged PR #3521 Pinned-RAM mat_host_mapped + PR #3520 + PR #3637 STQ PAIR1).
basalt_commit="8fbd145edc7aa8ead18e76ef8fa227f9d781557a"
source_dir="$VIRTUAL_ENV/.llm-framework/basalt-${basalt_commit:0:10}"
if [ ! -d "$source_dir/.git" ]; then
    git init -q "$source_dir"
    git -C "$source_dir" remote add origin https://github.com/jesdga95/basalt.git
fi
if ! git -C "$source_dir" cat-file -e "${basalt_commit}^{commit}" 2>/dev/null; then
    git -C "$source_dir" fetch --depth 1 origin "$basalt_commit"
fi
git -C "$source_dir" checkout -q --detach "$basalt_commit"

patch_file="$PWD/scripts/patches/basalt-museglimmer-pin-embed.patch"
if git -C "$source_dir" apply --check "$patch_file" 2>/dev/null; then
    git -C "$source_dir" apply "$patch_file"
elif ! git -C "$source_dir" apply --reverse --check "$patch_file" 2>/dev/null; then
    echo 'Cannot apply the Muse-Glimmer Pinned-RAM token_embd patch to the pinned basalt source.' >&2
    exit 1
fi

cuda_arch="${BASALT_CUDA_ARCH:-120}"
jobs="${BASALT_BUILD_JOBS:-4}"
models="${BASALT_MODELS:-museglimmer}"
build_dir="$source_dir/build-${cuda_arch}"

cmake -S "$source_dir" -B "$build_dir" -G Ninja \
    -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_CUDA_COMPILER="$cuda_root/bin/nvcc" \
    -DCMAKE_CUDA_ARCHITECTURES="$cuda_arch" \
    -DCUDAToolkit_ROOT="$cuda_root" \
    -DBASALT_MODELS="$models" \
    -DBUILD_TESTING=OFF \
    -DBASALT_CUDA_RUNPATH=OFF \
    -DCMAKE_EXE_LINKER_FLAGS="-Wl,--disable-new-dtags,-rpath,$cuda_root/lib"

cmake --build "$build_dir" --parallel "$jobs"
ln -sfn "$source_dir/bin/basalt" "$VIRTUAL_ENV/bin/basalt"

"$VIRTUAL_ENV/bin/basalt" doctor
echo "[install_basalt] Installed: $VIRTUAL_ENV/bin/basalt (commit ${basalt_commit:0:10} + pin-embed patch, models=${models}, arch=${cuda_arch})"
