# DFlash for GPT-OSS 20B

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
--gpu-memory-utilization from 0.75 to 0.85: the draft adds about 1.46 GiB of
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
