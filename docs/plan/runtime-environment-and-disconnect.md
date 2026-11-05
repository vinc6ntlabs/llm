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

## Stage 2: complete

The attached log reaches Ready before a GET response raises BrokenPipeError.
Handler.handle now catches only BrokenPipeError and ConnectionResetError and
closes that client connection. This also covers response headers, JSON error
responses, and connection reads. Other exceptions retain the server's traceback.
Six saved tests inject failures during headers and body writes and verify that
later requests still succeed. Before the fix four disconnect cases failed; the
two unrelated-error cases passed. After the fix all 48 service tests pass
(4.71 s). No model service was restarted.

The separate optional DeepGEMM loading warning is not fixed by this HTTP change.
Read-only pip check reports three existing dependency conflicts: vLLM 0.32.0
requires torch 2.13.0, torchaudio 2.11.0, and torchvision 0.28.0; installed versions
are 2.15.0, 2.11.1, and 0.29.2. These conflicts can cause binary extension loading
failures. No dependencies were upgraded or downgraded, and the optional extension
was not disabled to hide the warning. Package repair remains open.

## Verification correction

The first full local suite had 197 passed and one failure: the two new test
functions lacked the acceptance-criteria prefix required by test_meta.py.
The docstrings now name the relevant existing criteria. The metadata test
passes. The full suite will be rerun after dependency repair.

## Stage 3: dependency repair (in progress)

The user explicitly requested that the dependency conflicts also be repaired.
A pip dry run successfully resolves vLLM 0.32.0 with torch 2.13.0,
torchaudio 2.11.0, torchvision 0.28.0, and CUDA 13.0 runtime dependencies.
The project CUDA compiler must be kept on the same toolkit minor version.
