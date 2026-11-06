# Same-source Q8_0 MTP trial

Date: 2026-11-06 (Asia/Shanghai).

The user selected srmiles/Qwen3.8-9B-Distill-MTP-GGUF, Q8_0 only.
Keep the current 9B target, 32K context, default F16 KV, vision/video support
and the existing Q4_K_M DFlash draft. Compare the two methods on the same
local prompts and sampling settings. Restore DFlash after each MTP trial.

## Preparation: verified

The preparer pins revision 294989f9554b9b916c0daa6256de7b34e46727ae,
file size 2,430,895,552 bytes and SHA-256
cdc47bb91e8e149c43b3ff86bddd522491f6ef990aeaf9ffecbf9df15db22f80.
The manual MTP probe accepts an external head and output path. It runs the
existing generation benchmark and stress script, then restores the active env.
Syntax checks pass. No active env values were changed.

The fresh [DFlash baseline](../test/mtp-compare-dflash.json) measures approximately
198, 124 and 213 decode tokens/s after warmup. This is three short prompts,
not a general performance guarantee. Xet made no file progress for several
minutes; download was restarted with HF_HUB_DISABLE_XET=1.

## Download and MTP measurement: complete

The file size and SHA-256 match. External MTP loads and proposes accepted
tokens at n-max 3. The generation benchmark and stress test pass. On the
three short prompts, mean decode speed is 147.07 tokens/s for MTP versus
178.33 for DFlash. The active env remains unchanged and DFlash is restored.
The selected MTP head and original DFlash draft remain available locally.
See the [measurement report](../test/mtp-head-comparison.md).
