# Qwen3.8-9B NVFP4 with external DFlash

Date: 2026-11-06 (Asia/Shanghai).

The user requested the Qwen3.5-9B draft compatibility experiment, then selected
32K context and default unquantized KV caches. The target remains
DNR-AI/Qwen3.8-9B-Distill-NVFP4-GGUF; vision and video remain enabled.

## Preparation and comparison

The pinned Anbeeld Q4_K_M draft passed SHA-256 verification:
`56bf9df07d6f8b140c818d387d4758530bee1ba18f10d54982dba602471035e7`.
It has block size 16 and uses eight extracted target layers. No target weights
were edited. Tests use the existing b11869 CUDA server on RTX 5070 Ti 16 GB.

All comparison trials use 32768 context, F16 KV, one slot, Flash Attention,
temperature 0.6, top-p 0.95 and top-k 20. Each uses one warmup and three fixed
short prompts, with 512 generated tokens per request. Rows below exclude warmup.

| Trial | HTTP server code | Test-strategy prose | JSON parser code | Mean |
| --- | ---: | ---: | ---: | ---: |
| Baseline | 123.4 | 125.6 | 125.9 | 125.0 |
| DFlash, 7 draft tokens | 206.9 | 132.6 | 223.7 | 187.8 |
| DFlash, 15 draft tokens | 163.8 | 86.5 | 148.1 | 132.8 |

Units are server-reported decode tokens/second. The seven-token trial's mean
is about 50% higher; summed generation time falls about 30%. Workload effects
are large. This is not a broad benchmark or proof of output-quality equality.
The seven-token trial accepts 1111 of 2930 proposed draft tokens across the
three measured requests, proving speculation is active. The earlier mixed
traffic 15-token timing run was discarded; the saved run is isolated.

Initial GPU usage is about 7304 MiB for baseline and 9583 MiB with DFlash.
These are observed allocations, not peak measurements. Earlier 256K/F16 and
256K/Q8 trials used about 14894/11840 MiB as reported by nvidia-smi; they
were superseded by the user's 32K/F16 choice. Q8 KV flags are absent from the
final configuration.

Raw reports: [baseline](qwen-dflash32/dflash-baseline-32k-f16.json),
[DFlash 7](qwen-dflash32/dflash7-32k.json),
[DFlash 15](qwen-dflash32/dflash15-32k.json).

## Reproduce

Run `tests/manual/benchmark_llama_dflash.py --port <native-port> --output <report>`
against the baseline, and add `--expect-dflash` against the DFlash profile.
The latter asserts nonzero proposed and accepted draft counts. Do not run
other API requests concurrently with a timing trial. Run the preparer before
starting the DFlash profile on a new machine.

During the optional memory-fitting probe, b11869 can report that DFlash needs
ctx_other; the message explicitly identifies this as normal during fitting.
Actual draft-context creation, Ready state and accepted-token counters follow.

## Final activation checks

The active env selects DFlash7 with a relative project-local draft path. The
same options are saved in `configs/.env.qwen3.8-9b-nvfp4-dflash`; the ordinary
llama profile remains a baseline/rollback. Both profiles and private Pi settings
use 32768 context. Existing sampling options are preserved. The private env
backup is `.venv/.llm-framework/env-before-qwen-dflash-32k.bak` with mode 0600.

- Focused native/static checks: 28 passed.
- [Stability](qwen-dflash32/stability.json): a 31028-token input, six waves of
  paired requests queued through the single slot, and thinking mode all pass.
- [Tool check](qwen-dflash32/write.json): 9320 input tokens, complete write
  arguments, finish_reason=tool_calls. The returned tool is never executed.
- Pi budget/runtime verifier: env, Pi and live backend agree at 32768; a normal
  API completion passes. An existing Pi process still needs a restart to reload.
- [Runtime properties](qwen-dflash32/runtime.json): speculation, vision and
  video enabled; 9714 MiB observed GPU usage after checks, not a peak claim.
- The final backend stays running on port 8000. No target weight edits or
  screenshot accuracy checks were performed.
- Final full local suite: 219 passed, 2 deselected in 56.14 seconds. The two
  external model/network tests remain excluded by the default pytest settings.
- git diff --check passes. Shared profiles have empty HF_TOKEN fields; private
  env and Pi credentials/backups are not committed.
