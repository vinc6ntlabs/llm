# DFlash activation

Date: 2026-11-05 (Asia/Shanghai).

## Plan

1. Confirm engine support and prepare the matching draft checkpoint.
2. Add the native speculative configuration and verify argument transmission.
3. Restart the existing service, verify real speculation and functional requests,
   record memory and observed latency, then run the local suite.

## Preparation

Installed vLLM 0.32.0 supports dflash. The matching draft is
z-lab/gpt-oss-20b-DFlash, revision d53f6551543204c859e8bbaaddbd15d11b447af9.
It has 8 layers, BF16 weights, block size 8, and target layer IDs 1/6/11/16/21.
The native config uses 7 speculative tokens and TRITON_ATTN for the draft.
The latter supports non-causal attention. Download uses the existing framework
helper and cache; the backend remains offline.

.env was backed up with mode 0600 under .venv/.llm-framework, then extended
with --speculative-config. The target model, context, batch size, and concurrency settings were preserved.
GPU memory utilization was increased from 0.75 to 0.85 to budget for the draft's
approximately 1.46 GiB BF16 weights and extra KV/activation memory. This remains
subject to actual runtime validation.
CUDA graph token sizes were changed from [1,2] to [8,16], with a maximum of 16,
because 7 draft tokens plus one sampled token require 8 verification queries
per request. This is established by VllmConfig.uniform_decode_query_len.
The framework already supports native JSON options, so no duplicate config
mechanism or engine source patch was added. The saved regression test proves
that .env parsing and shell splitting preserve the JSON and paths with spaces.
Backend argument and metadata tests: 19 passed in 0.26 s.

Draft download is complete. The 1,569,547,192-byte model.safetensors SHA-256
matches Hugging Face metadata:
66ae3e6e93575ff93f1ba9af4a940cc7bd1f8dde3f288fc01b5d30374b02ceb5.
The Xet transfer stalled; HTTP range downloads resumed into separate temporary
parts, with Content-Range and size checks, then a full SHA-256 check before
publishing the file into the cache. No API token was sent to a mirror.
The existing framework downloader validates the snapshot files and writes its
Complete_Copy record. Runtime verification follows this preparation stage.


Preflight using the installed vLLM EngineArgs parser and create_engine_config
passes offline: method=dflash, num_speculative_tokens=7. The draft context is
clamped to the target's 16,384 tokens. The existing 256-token batch budget is
accepted, with a performance warning; it was not increased without measurement.
The pre-change API checks passed: single 8.454 s, stream 6.513 s, two concurrent
requests 6.245/6.246 s, and a 1,887-token input 23.320 s. These are small
functional samples, not a general speed benchmark.


The updated offline preflight also verifies the draft is unquantized (BF16),
uniform_decode_query_len=8, cudagraph_capture_sizes=[8,16], and memory budget
0.85. The saved native-JSON regression and metadata tests pass again: 19 passed
in 0.23 s. No engine source patch or new framework configuration key is needed.
