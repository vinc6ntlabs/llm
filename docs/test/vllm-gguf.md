# vLLM GGUF verification — 2026-11-06

- Focused adapter, dependency and downloader checks: 58 passed.
- Final local suite: 218 passed, 2 deselected in 55.04 seconds. The two external
  model/network integration tests are excluded by the default pytest settings.
- Project venv: vLLM 0.32.0, official vllm-gguf-plugin 0.0.5 and gguf 0.19.0.
- Plugin registration resolves GGUFConfig and GGUFModelLoader. The published
  plugin CUDA extension loads successfully.
- The saved actual-weight type probe exits 2 with unsupported=[NVFP4]. The
  requested cached DNR model contains 199 NVFP4 tensors. This excludes running
  this file through the current official plugin; no GPU model launch was attempted.
- Native llama service and active env were preserved. The active env still
  selects llama, configured for 262144 context and the vision projector.
- The preceding experimental DFlash download was stopped when the user changed
  the task to vLLM; only task-created incomplete draft downloads were removed.
- git diff --check passes. User changes in the existing llama config and other
  untracked files are outside this commit.

Reproduce the type check using tests/manual/verify_vllm_gguf_types.py as described
in docs/spec/vllm-gguf.md. Adapter/download tests do not constitute runtime
generation, visual accuracy or speed validation of a compatible GGUF model.
