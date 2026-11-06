# External Q8_0 MTP head versus the current DFlash draft

Date: 2026-11-06 (Asia/Shanghai).

## Result

The same-source external MTP head loads and works with the unchanged
DNR-AI/Qwen3.8-9B-Distill-NVFP4-GGUF target. This resolves the earlier missing
MTP-layer startup failure without changing the target file. On the measured
short tasks, MTP at n-max 3 is slower than the current DFlash at n-max 7.
Keep the current DFlash profile active. Both selected draft files are retained.

## Artifact and method

Source: srmiles/Qwen3.8-9B-Distill-MTP-GGUF, revision
294989f9554b9b916c0daa6256de7b34e46727ae. File:
mtp-Qwen3.8-9B-Distill-head-Q8_0.gguf, 2,430,895,552 bytes. Verified SHA-256:
cdc47bb91e8e149c43b3ff86bddd522491f6ef990aeaf9ffecbf9df15db22f80.
The GGUF declares qwen35, hidden size 4096, block_count 33 and one nextn layer;
the 18 tensors include embeddings and output weights, not just the MTP block.

Use the same RTX 5070 Ti, target weights, 32768 context, default F16 KV,
one slot, vision projector, temperature 0.6, top-p 0.95, top-k 20 and seed 42.
Three fixed prompts generate 512 tokens each after one excluded warmup.
Download completes and passes its checksum before the idle service is stopped.
The MTP trial changes the draft path, method and n-max only. No active env
values are changed. Run scripts/prepare_qwen_mtp.py, then
tests/manual/probe_llama_mtp.py with --draft and --output to repeat the test.

## Measurements

| Short prompt | DFlash, n-max 7 (tokens/s) | MTP, n-max 3 (tokens/s) |
| --- | ---: | ---: |
| Python HTTP server | 197.92 | 154.52 |
| Concurrent file cache | 124.12 | 131.44 |
| Python JSON parser | 212.97 | 155.26 |
| Arithmetic mean of the three rates | 178.33 | 147.07 |

DFlash accepts 1111/2930 proposed tokens (37.92%); MTP accepts 973/1671
(58.23%). A higher acceptance fraction does not guarantee higher throughput:
the methods propose different block lengths and have different proposal costs.
These are short, text-only measurements, not a general workload guarantee.
Other MTP n-max values were not tested. Generation may differ across methods
despite a fixed seed; this is not a token-by-token equivalence test.

Sources: [fresh DFlash baseline](mtp-compare-dflash.json),
[MTP benchmark](mtp-head3-benchmark.json), [startup result](mtp-head3.json).

## Stability and restoration

The [MTP stress test](mtp-head3-stress.json) succeeds with a 31,028-token
prompt, six waves of paired requests (12 queued requests on one slot), and
one thinking-enabled request. No crash or OOM is observed. This is a short
stability test, not a long soak or a general model-quality evaluation.

The original DFlash service is restored. Its API reports 32768 context and
vision/video enabled. After restoration, the saved write-tool check passes
with a 9,320-token prompt and complete JSON arguments; no tool is executed.
That check validates the restored DFlash service, not MTP tool-call behavior.
Screenshots and video accuracy were not tested.

Final default regression suite: 219 passed, 2 external integration tests
deselected (not run). Script syntax checks and git diff --check pass.
