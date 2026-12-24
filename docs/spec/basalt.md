# Basalt backend (`Muse-Glimmer-1.5-30B-Unbound` STQ + Pinned-RAM Embedding Offload)

Use `BACKEND=basalt` for the native [`jesdga95/basalt`](https://github.com/jesdga95/basalt) inference engine and `.basalt` model packs — configured for **`nokeepai/Muse-Glimmer-1.5-30B-Unbound-Basalt`** (`3.00bpw / Attn3.50`) on 16 GB NVIDIA Blackwell GPUs with **Pinned-RAM `token_embd` offload**, **256K context** (`256K` `maxTokens`), **INT8 KV cache** (`--kv int8`, officially recommended to preserve STQ fidelity), **DFlash-2**, **dynamic vision**, and **`xhigh` (512) reasoning effort**.

The framework reuses the same Hugging Face downloader, OpenAI-compatible proxy (`Service`), `/health` readiness check (`--health-loading 503`), and `stop.sh` process cleanup.

## Hardware and toolchain requirements

- **GPU**: NVIDIA RTX 50 series Blackwell (`sm_120`, e.g., RTX 5080 / 5070 Ti / 5060 Ti 16 GB), R580+ driver.
- **CPU & RAM**: Linux x86_64 with AVX2; ≥ 1 GiB pinnable host RAM (`ulimit -l` ≥ 750 MiB, verified 7.8 GiB on this host) for `token_embd.weight` (`721.65 MiB`).
- **Compiler & CUDA**: Host GCC 13+ and `.venv`'s CUDA 13 toolkit (`nvidia/cu13`, already provided by the `vllm` profile).

## Build the native server (with Pinned-RAM `token_embd` patch)

```bash
python3 -m venv .venv   # Only if .venv does not exist.
scripts/install_basalt.sh
```

The installer:
1. Pins `jesdga95/basalt` `main` commit `8fbd145edc` (includes merged PR #3521 `mat_host_mapped`, PR #3520 drafter accounting, and PR #3637 Dense STQ `PAIR1` + NVFP4 KV + DFlash-2 + dynamic vision) under `.venv/.llm-framework/basalt-8fbd145edc`.
2. Applies [`scripts/patches/basalt-museglimmer-pin-embed.patch`](../../scripts/patches/basalt-museglimmer-pin-embed.patch):
   - Always places `token_embd.weight` (`721.65 MiB`, `NVFP4_PLANES`) into page-locked mapped host RAM (`cudaHostAllocMapped` + `cudaHostGetDevicePointer`) on single-card non-MXFP8 loads whenever pinnable host memory allows (matching PR #3879 and `gemma4`/`mistral5`/`qwen35`), instead of waiting until VRAM already overflows.
   - Falls back cleanly to VRAM with a warning log if `cudaHostAlloc` or device mapping ever fails at runtime.
3. Builds `-DBASALT_MODELS=museglimmer` with `.venv`'s CUDA 13 toolkit (embedding a transitive `DT_RPATH` to `.venv`'s CUDA 13 library directory so both `libcublas.so.13` and `libcublasLt.so.13` load without `LD_LIBRARY_PATH`) and Basalt's isolated server Python environment (managed automatically via pinned SHA256-verified `uv`), then links `.venv/bin/basalt` and verifies `basalt doctor`.

> Note: Images and text work out of the box with `--vision dynamic`. Video input additionally requires system FFmpeg shared libraries (`libavformat.so.60`–`63`, e.g., `sudo apt install ffmpeg`).

Optional environment overrides:
- `BASALT_CUDA_ARCH` (default `120`)
- `BASALT_BUILD_JOBS` (default `4`)
- `BASALT_MODELS` (default `museglimmer`)

## Configure, background-download, switch, and benchmark (256K context / 256K maxTokens / INT8 KV / xhigh)

Profile: [configs/.env.basalt-30b-dflash2](../../configs/.env.basalt-30b-dflash2)（遵循 [RFC-0001](rfc-0001-model-naming.md)）

- **Model pack**: `nokeepai/Muse-Glimmer-1.5-30B-Unbound-Basalt` → `Muse-Glimmer-1.5-30B-Unbound-STQ-3.00bpw-Attn3.50.basalt` (`13.86 GiB` single file, SHA256 prefix `027bad91`: natively Unbound BF16-abliterated weights quantized directly to Dense STQ `PAIR1` `3.00bpw / Attn3.50`, bundling the 50-layer ViT-G/14 vision tower and Meta's NVFP4 DFlash-2 drafter).
- **Recommended sampling** (per model card): `temperature=1.0`, `top_p=0.95`, `top_k=64` (Basalt defaults; `proxy/render_config.py` strips Qwen's `top_k=20` automatically).
- **Reasoning effort**: Muse-Glimmer uses nonlinear reasoning strengths (`low=8`, `medium=32`, `high=256`, `xhigh=512`, with `xhigh` as the maximum tier). The server defaults to `--reasoning-effort xhigh` (512), and `proxy/providers/local.yaml` maps Pi's default `high`/`xhigh`/`max` directly to `xhigh` (512).
- **Key runtime flags**:
  - `--max-context 262144` (256K context; proxy & Pi expose `maxTokens = 262144` / 256K)
  - `--kv int8` (8-bit KV cache: `6.9 KiB/token` across 13 global layers → ~1.73 GiB cells / ~1.91 GiB pool at 256K; Basalt docs recommend `--kv int8` over `--kv nvfp4` to preserve STQ fidelity with only `+0.0002` KLD vs `fp16`)
  - `--spec 16` (DFlash-2 speculative decoding)
  - `--vision dynamic --media-cache` (vision tower staged in pinned RAM; full image/video HTTP support)
  - `--vram-reserve-mib 384 --fit-max-tokens --reasoning-effort xhigh`

### Measured VRAM budget on 16 GB RTX 5070 Ti (256K, `--kv int8`, Pinned-RAM `token_embd`, headless)

| Component | Est. / Measured VRAM | Host Pinned RAM |
| --- | ---: | ---: |
| STQ `3.00bpw / Attn3.50` text weights + DFlash-2 drafter (`token_embd` offloaded) | ~11.50 GiB | — |
| `token_embd.weight` (`NVFP4_PLANES`, mapped zero-copy) | **0 GiB (-722 MiB)** | ~0.70 GiB |
| ViT-G/14 vision tower (`--vision dynamic`, staged in RAM, aliases prompt workspace) | ~0–0.20 GiB | ~1.61 GiB |
| Runtime workspace + CUDA + elastic 256K KV Cache (`--kv int8`, ~1.91 GiB pool ceiling) | ~1.6–3.5 GiB | — |
| **Total GPU usage** | **~13.1 GiB idle / ~15.0 GiB at full 256K** (~0.8 GiB headroom on headless 16 GB card; lower `--max-context` to `196608` if desktop `gdm3` is running) | ~2.31 GiB |

### Background download, parameter inspection, zero-edit Pi switching, and benchmarking

```bash
./model.sh list                         # List all supported local/proxy models, ctx, maxTokens & cache status
./model.sh show basalt                  # Inspect full basalt-30b-dflash2 params (ctx, maxTokens, KV, dynamic vision/video)
./model.sh download basalt-30b-dflash2  # Background download (13.86 GiB, resumes automatically)
./model.sh status basalt-30b-dflash2    # Check progress on disk
./model.sh pi-bind                      # One-time: bind Pi default to proxy/default
./model.sh switch basalt-30b-dflash2    # Switch root .env, start basalt, and auto-refresh proxy (256K + INT8 KV + xhigh + multimodal)
./model.sh show                         # Verify active .env parameters, live service status, and proxy routing
./model.sh test                         # Run stability & performance benchmark (supports --mode quick|standard|stress)
```

See [model-cli.md](model-cli.md) for the complete `./model.sh` command reference (including `./model.sh search` and `./model.sh test`).
