# DFlash

## Native llama.cpp backend

The installed b11869 server supports `draft-dflash`. The framework passes its
native options through `BACKEND_ARGS`; no separate engine switch is required.
After preparing a matching GGUF draft, append these options to the target's
existing arguments (replace the example path):

```text
--spec-type draft-dflash --model-draft '/path/to/matching draft.gguf' --spec-draft-n-max 15 -fa on
```

Keep the target `--model`, context and `--mmproj` options. The draft path must
exist locally; the framework target downloader does not fetch a separate draft
repository. The engine caps the draft length to its trained block size.

DFlash drafts use target hidden states and must match the target model.
The current target is DNR-AI/Qwen3.8-9B-Distill-NVFP4-GGUF. No specifically
matching public DFlash checkpoint was found in the checked Hub searches.
`z-lab/Qwen3.5-9B-DFlash` is trained for Qwen/Qwen3.5-9B; using it with the
distilled target requires an explicit compatibility and performance experiment.
The user authorized this experiment. The tested 32K profile now enables the
Qwen3.5 draft with the distilled target; see the local verification below.
The target's removed MTP layer concerns its built-in MTP path; that is separate
from an external DFlash draft. Do not reuse the GPT-OSS draft below.

The saved `tests/test_llama.py` regression checks that draft arguments, including
a path containing spaces, survive launch preparation independently of the target,
while preserving 256K context and the visual projector. This is an argument test,
not evidence of runtime draft acceptance or a speedup.

Sources: [llama.cpp speculative decoding](https://github.com/ggml-org/llama.cpp/blob/b11869/docs/speculative.md),
[Qwen3.5 draft card](https://huggingface.co/z-lab/Qwen3.5-9B-DFlash),
[current target card](https://huggingface.co/DNR-AI/Qwen3.8-9B-Distill-NVFP4-GGUF).

### Tested Qwen3.8-9B NVFP4 profile

Use `configs/.env.qwen3.8-9b-nvfp4-dflash`. Prepare its pinned Q4_K_M draft with:

```sh
HF_HUB_DISABLE_XET=1 .venv/bin/python scripts/prepare_qwen_dflash.py
```

The helper downloads revision `9bb5f9196eee5804fb7dd5c597726543989ee09f` from
Anbeeld/Qwen3.5-9B-DFlash-GGUF and checks size and SHA-256. This draft weighs
765,959,872 bytes; it is not a Qwen3.8-27B DFlash2 checkpoint.

The active profile uses 32768 context, one slot, Flash Attention, 7 draft tokens,
and GPU offload for target and draft. KV caches retain the native F16 defaults;
the main NVFP4 weights and external vision projector remain unchanged. The
baseline llama profile is available for rollback. Pi declares 32768 context
and 8192 output tokens; restart Pi to reload an already running client.

Saved benchmark and stability procedures/results are in
[the local verification report](../test/qwen-dflash32.md). These small local
samples establish a benefit for the tested workload, not universal speed or
output-quality equivalence. No screenshot accuracy tests were requested.

## GPT-OSS 20B on vLLM

DFlash uses a separate draft model to propose tokens. GPT-OSS verifies the
proposals. The local vLLM 0.32.0 supports the native --speculative-config option.
The framework already passes this option through BACKEND_ARGS; no new engine
switch or weight changes are needed.

Add the following option to the existing BACKEND_ARGS line in .env:

```text
--speculative-config '{"method":"dflash","model":"z-lab/gpt-oss-20b-DFlash","revision":"d53f6551543204c859e8bbaaddbd15d11b447af9","num_speculative_tokens":7,"attention_backend":"TRITON_ATTN"}'
```

Keep the JSON inside single quotes so it reaches vLLM as one argument. The
base model remains openai/gpt-oss-20b. The draft uses BF16 and adds memory usage;
the target continues to use MXFP4. The local profile raises
--gpu-memory-utilization from 0.75 to 0.88: the draft adds about 1.46 GiB of
BF16 weights plus KV/activation memory. This budget must be checked at startup;
it is not a general recommendation for GPUs shared with other processes. The draft uses Triton attention because it
supports non-causal attention on this GPU. With 7 speculative tokens, a decode
step verifies 8 tokens per request. Set -cc.cudagraph_capture_sizes='[8,16]'
and -cc.max_cudagraph_capture_size=16 to cover one and two active requests;
the previous [1,2] token capture sizes do not cover this verification shape.

The backend runs offline. Download the pinned draft snapshot before enabling
it. This command uses the framework's token, endpoint, and cache settings and
does not print credentials:

```bash
.venv/bin/python - <<'PY'
import os
from llm_framework.config import Config, PROJECT_ROOT, load_config
from llm_framework.downloader import ensure_model
cfg = load_config(PROJECT_ROOT / '.env', os.environ)
values = dict(cfg.values)
values['MODEL_ID'] = 'z-lab/gpt-oss-20b-DFlash'
print(ensure_model(Config(values)))
PY
```

The downloader fetches the current revision. Confirm it matches the pinned
revision above before use; if upstream changes, keep the tested pin and use
Hugging Face's snapshot_download with that explicit revision instead.

After restarting ./start.sh, verify both model loading and real speculative
activity. Existing functional checks:

```bash
python3 tests/manual/verify_gpt_oss.py
```

A successful ordinary response alone does not prove speculation was used.
Check the backend log for DFlash loading and nonzero draft/accepted-token
metrics. The saved runtime check also verifies that counters increase while
running the API checks (use the internal port shown in vLLM startup arguments):

```bash
python3 tests/manual/verify_dflash.py --backend-port <internal-port>
```

 Performance must be measured on the actual workload; no speedup is
assumed. To disable DFlash, remove --speculative-config and its JSON value.
The local pre-change .env backup is stored in the ignored file
.venv/.llm-framework/env-before-dflash.bak.

Sources: [draft model card](https://huggingface.co/z-lab/gpt-oss-20b-DFlash)
and [vLLM speculative decoding](https://docs.vllm.ai/en/latest/features/speculative_decoding/).


## Local verification result

On 2026-11-05, the RTX 5070 Ti profile reaches Ready with DFlash, 7 speculative
tokens, 16,384-token context, utilization 0.88, and graph sizes [8,16]. Model
loading uses 12.16 GiB. KV cache is 1.01 GiB (21,576-token capacity); graph
memory is 0.11 GiB. This supports one full-length 16K request; max-num-seqs=16
is a scheduling limit, not a guarantee of 16 simultaneous full-length requests.

The saved real-service check passes ordinary, streaming, two-concurrent, and
1,887-token-input requests. Counters increase by 17 drafts, 119 proposed tokens,
and 58 accepted tokens, proving real speculation. Observed VRAM after the checks
is 14,390 MiB. The service is left running on port 8000.
