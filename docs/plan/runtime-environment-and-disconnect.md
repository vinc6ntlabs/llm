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
was not disabled to hide the warning. Package repair was completed in Stage 3 below.

## Verification correction

The first full local suite had 197 passed and one failure: the two new test
functions lacked the acceptance-criteria prefix required by test_meta.py.
The docstrings now name the relevant existing criteria. The metadata test
passes. The full suite will be rerun after dependency repair.

## Stage 3: dependency repair (complete)

The user explicitly requested that the dependency conflicts also be repaired.
A pip dry run successfully resolves vLLM 0.32.0 with torch 2.13.0,
torchaudio 2.11.0, torchvision 0.28.0, and CUDA 13.0 runtime dependencies.
The project CUDA compiler must be kept on the same toolkit minor version.


The project environment was repaired with pip's normal resolver, without
--no-deps. Installed versions are torch 2.13.0+cu130, torchaudio 2.11.0,
torchvision 0.28.0, CUDA runtime 13.0.96, and nvcc/CRT/NVVM 13.0.88.
The earlier package list is saved under the ignored
.venv/.llm-framework/packages-before-runtime-repair.txt.

VllmAdapter now declares the matching nvcc/CRT/NVVM versions so first-time
installation and future starts use the same toolchain. start.sh runs pip check
before reusing an install record. Broken dependencies trigger normal dependency
installation; pip check must pass before a new record is written. pip check's
PIP_LOG is directed to /dev/null so it does not create an installation log.
A saved test removes an installed transitive dependency and confirms that the
next start repairs it despite the existing install record. README describes
these checks. Startup and install-info tests plus metadata validation: 31 passed
in 25.46 s.

Saved real-GPU verification: tests/manual/verify_runtime.py. Run it with the
project Python. It checks pip metadata, compiles an SM120f kernel, imports the
actual vLLM stable-libtorch and MoE extensions and vendored DeepGEMM, checks
FlashInfer architecture detection, runs GPU tensor operations, and runs an
actual FlashInfer sampling kernel. It passes with torch 2.13.0+cu130, runtime
CUDA 13.0, and nvcc 13.0. The DeepGEMM undefined-symbol warning is resolved;
no warning filter or optional-backend disable flag was used. This verification
does not start a model service.

## Final verification: complete

After all planned changes, the full local suite passes: 199 passed, 2 deselected
in 56.13 s. The two deselected tests require real network/model integration and
are excluded by the repository's default pytest configuration. No tests failed
or were skipped. The separate saved real-GPU runtime check passed as described
above; a full GPT-OSS model/API startup was not repeated.

Final pip check: No broken requirements found. bash -n start.sh and git diff
--check pass. Port 8000 is free and VRAM is back to 180 MiB. No resident service
was started. The user's .env and unrelated worktree changes were not modified.
The earlier missing test-criteria failure and dependency conflicts are closed.
