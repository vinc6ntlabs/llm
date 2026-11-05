# GPT-OSS 20B startup tuning

Date: 2026-11-05 (Asia/Shanghai).

## Goal and machine

Run `openai/gpt-oss-20b` on the local RTX 5070 Ti with 16,303 MiB VRAM.
Use a 4,096-token context and at most two active sequences.
The host has 62 GiB RAM. Installed packages: vLLM 0.32.0, PyTorch 2.15.0
(CUDA 13.2), FlashInfer 0.7.0.post1. The system `nvcc` is CUDA 12.0.

## Diagnosis and verified baseline

The supplied log fails during weight allocation, before KV cache allocation.
The checkpoint uses MXFP4. AWQ is not the checkpoint format.
A lower GPU memory utilization does not reduce model weight size.
The original error has 11.75 GiB of tensors and about 3.5 GiB of other
process memory already in use.

A utilization of 0.90 fails the startup memory check: only 11.84 of 15.47 GiB
is free after device initialization. A utilization of 0.73 passes.
TRITON_ATTN avoids the selected FlashInfer attention path. FlashInfer still
reports a sampling fallback because system CUDA 12.0 cannot compile SM120
kernels. No dependency or system CUDA changes were made.

Baseline arguments:

```text
--quantization mxfp4 --tensor-parallel-size 1 --gpu-memory-utilization 0.73 --max-model-len 4096 --max-num-seqs 2 --max-num-batched-tokens 256 --attention-backend TRITON_ATTN --cpu-offload-gb 3 --enforce-eager
```

The loader reports 3.2 GiB offloaded to CPU and 10.58 GiB model memory.
KV cache memory is 0.55 GiB, with capacity for 20,604 tokens.
The service reaches Ready. The saved regression script verifies model listing,
non-streaming output, a complete SSE stream, two concurrent requests, and
chunked prefill with a 1,887-token prompt. All return the expected answer, 4.
Eager baseline times: first single request 10.029 s; warm stream 6.716 s;
two concurrent requests 6.871 s each; long prompt 23.489 s.
These are short functional checks, not representative throughput benchmarks.

## Repeat checks

Start `./start.sh`, wait for Ready, then run:

```bash
python3 tests/manual/verify_gpt_oss.py
```

This script needs the real GPU service and bypasses HTTP proxies for localhost.
It does not read or print the Hugging Face token.
The original `.env` is backed up in the ignored file
`.venv/.llm-framework/env-before-gpt-oss-tuning.bak` (mode 0600).

## Final configuration and verification

The local `.env` keeps the model, token, host, and port. Its BACKEND_ARGS is:

```text
--quantization mxfp4 --tensor-parallel-size 1 --gpu-memory-utilization 0.73 --max-model-len 4096 --max-num-seqs 2 --max-num-batched-tokens 256 --attention-backend TRITON_ATTN --cpu-offload-gb 3 -cc.mode=0 -cc.cudagraph_mode=FULL_DECODE_ONLY -cc.cudagraph_capture_sizes='[1,2]' -cc.max_cudagraph_capture_size=2
```

Torch compilation is disabled. Full decode CUDA graphs are captured only for
batch sizes 1 and 2. Final graph capture consumes 0.02 GiB. The engine reports
0.50 GiB KV cache and 18,880-token capacity, sufficient for the configured
4,096-token context and two active sequences. The maximum context is shared
by input, reasoning, and output tokens.

All saved real-service checks pass with the final configuration:

| Check | Eager baseline | Final decode graphs |
| --- | ---: | ---: |
| First single response | 10.029 s | 8.216 s |
| Warm streamed response | 6.716 s | 6.584 s |
| Two concurrent responses, each | 6.871 s | 5.900 / 5.899 s |
| 1,887-token input response | 23.489 s | 23.503 s |

The concurrent check is about 14% faster in this small sample. The long input
check is unchanged. Tests use 16 generated tokens, including reasoning.
Observed VRAM after the short graph checks was 15,280 MiB out of 16,303 MiB.
These checks establish a working profile, not a global performance optimum
or a sustained load guarantee. CPU offloading adds PCIe transfer costs.

Configuration, backend argument, adapter, and backend environment unit tests:
46 passed, none skipped. Command:

```bash
.venv-test/bin/python -m pytest tests/test_config.py tests/test_backend_args.py tests/test_adapters.py tests/test_backend_env.py -q
```

`git diff --check` passes. The unrelated existing worktree changes were left
untouched. No application code or launch script was changed. Only this report
and the manual verification script are committed; `.env` remains ignored.
The final service is left running on port 8000.

Nonfatal dependency warnings remain: FlashInfer sampling falls back because
of system CUDA 12.0; optional DeepGEMM cannot load due to an undefined PyTorch
symbol. The tested path uses Marlin MoE and Triton attention and returns valid
responses. Dependency upgrades are outside this configuration change.

References: [vLLM engine arguments](https://docs.vllm.ai/en/latest/configuration/engine_args/)
and [vLLM GPT-OSS recipe](https://github.com/vllm-project/recipes/blob/main/OpenAI/GPT-OSS.md).
