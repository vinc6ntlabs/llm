# Draft cleanup and built-in MTP test

Date: 2026-11-06 (Asia/Shanghai).

The user requested removal of other drafts and a built-in MTP trial, retaining
qwen35-9b-dflash-Q4_K_M.gguf. The DSpark downloader was stopped before removal
of models/dspark-trials, including complete and partial files. This removed
2,767,158,835 bytes. The retained draft is 765,959,872 bytes. Main-model and
vision weights were retained. The unfinished Lithos trial was cancelled.

The active Qwen3.8-9B-Distill-NVFP4 GGUF has 823 tensors, 32 target layers,
and no MTP/nextn tensors. The saved manual probe replaces draft-dflash with
draft-mtp, removes the separate draft path and sets n-max to 3. It keeps the
32K context, default F16 cache and vision settings. The active env is not edited.

The [actual startup](llama-mtp.json) fails before Ready with backend exit 1:
`context type MTP requested but model doesn't contain MTP layers`, followed
by `failed to create MTP context`. There is no MTP throughput measurement.
Enabling the flag cannot supply missing trained prediction weights.

The original DFlash service was restored. Its API reports 32768 context and
both vision and video enabled. A normal chat request succeeds. The default
test suite passes: 219 passed, 2 integration tests deselected. Those external
integration tests were not run. Reproduce the startup trial with the project
Python and tests/manual/probe_llama_mtp.py while the service is idle.
