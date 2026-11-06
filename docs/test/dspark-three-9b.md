# Three DSpark drafts with the unchanged 9B target

Date: 2026-11-06 (Asia/Shanghai). The user selected Lithos NVFP4, Anbeeld Q2_K
and Anbeeld Q4_K_M, explicitly retaining the 9B NVFP4 target. Tests use actual
pinned files, not fabricated tensors or a second concurrent target engine.
The active env is not edited. Each probe stops the idle framework, starts one
native trial, captures the result and restores the original DFlash service.

## Q2_K: completed

The 682,687,168-byte GGUF passes SHA-256
`5e3baf04207a673367e15bb49bc59d5b313d9979d5e909f4ef88704ba4b84b2e`.
It declares width 5120, five draft layers and target layers [6,20,34,48,62]
in GGUF numbering. No token embedding tensor is present. Its first draft
normalization vector is 5120 wide, while the shared target embedding is 4096.

The [original trial](dspark-three-9b/q2-k.json) exits with SIGABRT (-6):
`GGML_ASSERT(ggml_can_repeat(b, a)) failed`. The stack reaches build_norm from
the draft decoder graph. It never reaches Ready or inference. This is not an
out-of-memory error or a performance measurement.

## Crash handling fix: verified

Add a native precondition before decoder graph construction. A mismatched
embedding now raises an ordinary exception with both observed dimensions.
The [same-file regression](dspark-three-9b/q2-k-guard.json) exits 1, not SIGABRT,
with `embeddings provide 4096, draft expects 5120`; no GGML assertion appears.
The original DFlash service restarts and its normal API check passes at 32K.

The patch is saved under scripts/patches and applied by install_llama.sh. It
applies to a clean pinned source and is detected when already applied. The
CUDA rebuild passes. Focused native/static checks: 28 passed. The patch does
not reshape weights, add an untrained projection or make these drafts usable
with the 9B target. General speculative decoding does not require identical
draft and target widths; this graph shares embeddings without a width adapter.

## Q4_K_M: completed

The 1,104,595,648-byte GGUF passes SHA-256
`02307a130d58ad478996c640753f2fe5f813f548c48e1881b7df56506ca7d545`.
The [actual startup regression](dspark-three-9b/q4-k-m.json) exits 1 with
`embeddings provide 4096, draft expects 5120`, without a GGML assertion.
It never reaches Ready or inference. The original DFlash service is restored.
This confirms the same embedding-width failure for Q2_K and Q4_K_M.

## Lithos trial cancelled; files removed

The user requested cleanup on 2026-11-06 before the Lithos download finished.
The downloader was stopped and the dspark-trials directory was removed.
There is no complete-file Lithos startup result.
Native Safetensors loading and any future converted Lithos model
are separate tests; no converted-weight compatibility is claimed.

Reproduce: run scripts/prepare_dspark_trials.py using the project Python, then
tests/manual/probe_dspark_draft.py with --draft and --output. For the Q2_K
regression, add --expect-width-error. The preparer pins revisions, sizes and
hashes. Core dumps are disabled for deliberate failing startup trials.
