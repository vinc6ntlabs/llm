# Runtime environment and client disconnect fixes

Date: 2026-11-05 (Asia/Shanghai).

## Plan

1. Set the project runtime environment in start.sh. Verify installation and reuse.
2. Handle client disconnects during HTTP responses. Verify expected disconnects
   and preserve reporting of unrelated errors.
3. Run the local test suite after both changes. Do not restart the user's GPU service.

## Stage 1: complete

start.sh now exports VIRTUAL_ENV and puts its bin directory first on PATH after
venv creation. It clears PYTHONHOME, as normal venv activation does. After pip
installation or dependency reuse, it locates nvidia/cu13 through the project
Python's sysconfig purelib path. If nvcc is executable and cuda_runtime.h exists,
it exports CUDA_HOME and CUDA_PATH and adds the compiler bin directory to PATH.
Otherwise it preserves external CUDA settings. No library paths or system
packages are changed. README documents this behavior.

The new saved regression test checks both installation and reuse, with complete,
missing, and incomplete CUDA toolkits. It checks the environment passed through
backend_env and Python command lookup. Before the fix all three cases failed;
after the fix all 21 start script tests pass (17.10 s). bash -n and git diff
--check pass. No real model service was launched or stopped.
