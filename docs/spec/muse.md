# stort0/muse backend (`Muse-Glimmer-1.5-30B`)

Use `BACKEND=muse` for the native [`stort0/muse`](https://github.com/stort0/muse) inference engine and `.muse` model packs (such as `stort0/Muse-Glimmer-1.5-30B-Muse`, NVFP4 + IQ3_S/IQ3_XXS/IQ4_XS mixed quantization with built-in NVFP4 DFlash speculative decoding and 262K native context).

The framework reuses the same Hugging Face downloader, OpenAI-compatible proxy (`Service`), `/health` readiness check, and `stop.sh` process cleanup.

## Hardware and toolchain requirements

- **GPU**: NVIDIA RTX 50 series Blackwell (`sm_120a`, e.g., RTX 5080 / 5070 Ti / 5060 Ti 16 GB).
- **CPU**: Linux x86_64 with AVX2 and FMA.
- **Compiler & CUDA**: Host GCC 13+ (C++23 support) and `.venv`'s CUDA 13 toolkit (`nvidia/cu13`, already installed by the `vllm` profile).

## Build the native server

The native binary is built separately from Python dependencies into `.venv/bin/muse`:

```bash
python3 -m venv .venv   # Only if .venv does not exist.
scripts/install_muse.sh
```

The installer:
1. Pins `stort0/muse` commit `9be3a836d6` under `.venv/.llm-framework/muse-9be3a836d6`.
2. Initializes only the three CMake build submodules (`third_party/basalt`, `third_party/glaze`, `third_party/asio`), skipping `third_party/llama.cpp` which is only used for offline weight packing.
3. Compiles with `.venv`'s CUDA 13 toolkit (`sm_120a`), sets RUNPATH to `.venv`'s CUDA library directory so `libcudart.so.13` and `libcublas.so.13` resolve cleanly, and links `.venv/bin/muse`.

Optional environment overrides:
- `MUSE_CUDA_ARCH` (default `120a`)
- `MUSE_BUILD_JOBS` (default `4`)

## Configure and run (262K context)

Use the prepared profile [configs/.env.muse-30b-dflash2](../../configs/.env.muse-30b-dflash2) (following [RFC-0001](rfc-0001-model-naming.md)):

```bash
./stop.sh
cp configs/.env.muse-30b-dflash2 .env
# Restore HF_TOKEN in .env if needed, then start:
./start.sh
```

Key profile settings:
- `MODEL_ID=stort0/Muse-Glimmer-1.5-30B-Muse` (~15.59 GiB single `.muse` pack)
- `BACKEND=muse`
- `BACKEND_ARGS=--model Muse-Glimmer-1.5-30B.muse --ctx 262144 --spec 15`

### VRAM budget on 16 GB GPU (upstream measured on 16,217 MiB available)

| Mode | Weights | KV (262K) | Draft + Scratch | Estimated Free VRAM |
| --- | ---: | ---: | ---: | ---: |
| `--ctx 262144 --spec 15` (DFlash on) | ~13,577 MiB | ~1,049 MiB | ~491 MiB | ~400–500 MiB (recommended headless / `gdm3` stopped) |
| `--ctx 262144 --spec 0` (DFlash off) | ~11,795 MiB | ~1,049 MiB | ~387 MiB | ~2,290 MiB |

If a desktop compositor uses VRAM and `--ctx 262144 --spec 15` fails with OOM, either stop `gdm3` or switch `--spec 15` to `--spec 0`.

## Framework, proxy, and harness notes

- **Download selection**: `MuseAdapter` downloads only the selected `.muse` file (auto-selected when the repository contains a single `.muse` file, or chosen via `--model <filename.muse>`).
- **Managed flags**: `--model`, `--serve`, `--served-model-name`, `--host 127.0.0.1`, and `--port <internal_port>` are managed by the framework; other flags (`--ctx`, `--spec`, `--prompt-chunk`, `--max-tokens`, `--temp`, `--top-p`, `--top-k`) pass through.
- **Unified proxy (`proxy/`)**: `proxy/render_config.py` recognizes `--ctx` and `BACKEND=muse` in root `.env`, so switching via `./model.sh switch muse` (or restarting `./proxy/start.sh`) automatically propagates `262144` context window, `input: ["text"]`, and `samplingParams: {"temperature": 0}` to `local-llm` and Pi `proxy/default`.
- **DFlash-2 speculative decoding (`--spec 15`)**: `Muse-Glimmer-1.5-30B.muse` includes the NVFP4 DFlash-2 drafter (`basalt::spec::dflash2`), enabled by `--spec 15`. Note that `stort0/muse` activates DFlash-2 only during greedy decoding (`temperature <= 0` or omitted in the request); sending `temperature > 0` silently falls back to `spec = 0`. Both the proxy metadata and Pi `muse` profile default to `temperature: 0` to keep DFlash-2 active.
- **Reasoning & tools**: `muse --serve` supports OpenAI `/v1/chat/completions` streaming, `reasoning_content`, `reasoning_effort` (`none`/`low`/`medium`/`high`/`xhigh`), and `tools`/`tool_choice`/`tool_calls`.
- **Vision limitation in HTTP server mode**: Although `Muse-Glimmer-1.5-30B.muse` packs the vision tower (supported by CLI `--image`), `muse --serve` currently rejects `image_url` / `input_image` content parts in `/v1/chat/completions`. Configure direct Pi entries for `muse` with `"input": ["text"]`.
