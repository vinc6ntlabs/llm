# Qwen3.8-27B GSQ-RCO IQ3_S Built-in MTP Optimization Report

Date: 2026-12-09 (Asia/Shanghai).
Hardware: NVIDIA GeForce RTX 5070 Ti (16,303 MiB VRAM, 896 GB/s GDDR7), Intel Core i9-12900KF, 62 GiB RAM.
Runtime: Project-local `llama-server` (`llama.cpp` `b11869`, CUDA 13.0, native `sm_120a`).
Model: `ISTA-DASLab/Qwen3.8-27B-GSQ-RCO-GGUF` (`Qwen3.8-27B-GSQ-RCO-IQ3_S-mtp.gguf`, 11.29 GiB / 11,548 MiB, 64 main layers + 1 built-in MTP layer).

## Root Cause of Original ~7 t/s Speed

The previous `.env` configuration used `-c 262144` without `-np 1` (defaulting `llama-server` to 4 parallel slots) and `-ngl 37`.
- On a 16 GiB GPU (~15.4 GiB free with desktop), 256K `q4_0` KV cache (~4.8 GiB) plus 4 slots of 48-layer SSM states exceeded VRAM alongside the 11.29 GiB weights.
- `-ngl 37` left layers 37–63 (27 main layers), layer 64 (MTP head), and `output.weight` on CPU, capping decode at **6.97 t/s** and prompt eval at **15.6 t/s**.

## Measured Tradeoffs (RTX 5070 Ti 16 GiB)

| Configuration | Context `-c` | Speculative Mode | Idle / Peak VRAM (MiB) | Short Code (t/s) | 3-Prompt Mean (t/s) | Notes |
| --- | ---: | --- | ---: | ---: | ---: | --- |
| Original `.env` (`-ngl 37`, 4 slots) | 262,144 | MTP `n_max=2` | 15,055 / — | 6.97 | ~7.0 | 28+ layers on CPU |
| 256K `-fit on` (`-np 1`) | 262,144 | MTP `n_max=3` | 13,916 / — | 6.82 | — | Still offloads layers to CPU |
| 256K `-ngl 99 -nkvo` (`-np 1`) | 262,144 | MTP `n_max=4` | 14,970 / — | 6.05 | — | KV/SSM on CPU causes GPU↔CPU sync |
| Full GPU, no spec (`-ngl 99 -np 1`) | 65,536 | None | 13,390 / — | 48.20 | 48.55 | Pure GPU decode baseline |
| Full GPU + MTP `n_max=2` | 65,536 | MTP greedy | 14,494 / — | 77.51 | 72.90 | — |
| Full GPU + MTP `n_max=3` | 65,536 | MTP greedy | 14,644 / — | 82.79 | 76.40 | — |
| Full GPU + MTP `n_max=4` | 65,536 | MTP greedy | 14,794 / — | 92.02 | 78.17 | — |
| Full GPU + MTP `n_max=4, prob, p_min=0.3` | 65,536 | MTP probabilistic | 14,668 / 14,916 | 96.07 | 84.54 | Near-limit 57.7K prompt passed (78.73 t/s) |
| **Selected: Full GPU + MTP `n_max=4, prob, p_min=0.3`** | **98,304** | **MTP probabilistic** | **15,462 / 15,700** | **95.55** | **84.84** | **Near-limit 86.5K prompt passed (64.43 t/s); 11.2K Pi code 96.63 t/s** |
| Optional alt: DFlash2 Q4_K_M (1.06 GiB) | 65,536 | DFlash2 `n_max=5, p_min=0.2` | 15,184 / — | 113.13 | 94.99 | Requires external draft; user selected built-in MTP |

## Draft KV / RAM Cache Notes

- In `llama.cpp b11869`, built-in `draft-mtp` does not expose an independent `--ctx-size-draft`; its 1-layer KV context follows target `-c` (using `-ctkd q4_0 -ctvd q4_0`, ~108 MiB at 96K) and `--spec-draft-n-ubatch 32` shrinks its compute scratch buffer.
- `--cache-ram 16384` allocates up to 16 GiB of host RAM (0 MiB VRAM) for KV/SSM prompt prefix checkpoints across turns.

## Applied Configuration & Verification

Active `.env` and `configs/.env.qwen3.8-27b-gso-rco-iq3_s-mtp` (empty `HF_TOKEN`) use:

```text
--model Qwen3.8-27B-GSQ-RCO-IQ3_S-mtp.gguf -c 98304 -np 1 -ngl 99 -fit off -ub 256 --jinja --mmproj-url https://huggingface.co/ISTA-DASLab/Qwen3.8-27B-GSQ-RCO-GGUF/resolve/main/mmproj-Qwen3.8-27B-BF16.gguf --no-mmproj-offload --temp 0.6 --top-p 0.95 --top-k 20 --min-p 0.0 --presence-penalty 0.0 --repeat-penalty 1.0 --dry-multiplier 0.8 --dry-base 1.75 --dry-allowed-length 6 --dry-penalty-last-n 4096 --reasoning-effort low --reasoning-budget 2048 --reasoning-budget-message " Thinking budget reached. Stop deliberating and emit the concrete tool call or final answer now." -fa on -ctk q4_0 -ctv q4_0 -ctkd q4_0 -ctvd q4_0 --spec-type draft-mtp --spec-draft-n-max 4 --spec-draft-sampling probabilistic --spec-draft-p-min 0.3 --spec-draft-n-ubatch 32 --cache-ram 16384
```

## Anti-Loop Fixes (File Rewrite Loops & Thinking Loops)

Root causes diagnosed from real Pi session logs (`~/.pi/agent/sessions/`):
1. **Silent `xhigh` thinking bug**: Pi's `openai-completions.js` only emits `chat_template_kwargs` when `model.reasoning === true`. With `reasoning: false`, Qwen3.8-27B's GGUF template defaulted to `enable_thinking=true` and `reasoning_effort='xhigh'` with unbounded `--reasoning-budget -1` (producing up to 11K-char `<think>` loops).
2. **`repeat_penalty > 1.0` syntax & MTP degradation**: `--repeat-penalty 1.08` / `1.1` penalized repeated C/Python syntax tokens, causing `edit` `oldText` mismatches, duplicate lines, and lowered MTP acceptance. Switching to `--repeat-penalty 1.0` + DRY (`--dry-multiplier 0.8 --dry-allowed-length 6 --dry-penalty-last-n 4096`) also raised MTP acceptance from ~73% to **83.4%**, pushing real 11K coding decode past **105 t/s**.
3. **Missing hard circuit-breaker for rewrite oscillation**: Added standalone Pi extension `~/.pi/agent/extensions/loop-guard.js` (tested by `tests/manual/test_pi_loop_guard.mjs`) to deterministically block no-op writes, A→B→A content-hash flip-flops without build/test, 3rd+ full-file rewrites without build/test, repeated `edit` mismatches without `read`, and 4-strike blocked-target retries via `turn_end` abort.

Private `~/.pi/agent/models.json` and `~/.pi/agent/settings.json` were updated with `reasoning: true`, `thinkingFormat: "chat-template"`, `thinkingLevelMap`, `samplingParamsByThinkingLevel` (Qwen official `off` vs thinking params + per-level `reasoning_budget_tokens`), and `defaultThinkingLevel: "low"`.

Live checks against `http://127.0.0.1:8000/v1` (saved in `docs/test/qwen27b-mtp-verify.json`):
- `tests/manual/verify_qwen27b_mtp.py`:
  - Short code warmup / measured (512 tok): **99.69 / 88.25 t/s** (VRAM 15,696 MiB)
  - 11.2K Pi coding prompt (cold): prefill **1,437.2 t/s**, decode **104.44 t/s** (draft acceptance 195/236 = 82.6%)
  - 11.2K Pi coding prompt (cached prefix): **10,976 / 11,235 tokens cache hit**, decode **105.51 t/s** (draft acceptance 196/235 = 83.4%, VRAM flat at 15,712 MiB)
  - Thinking mode (`low`, 256 tok): **80.14 t/s** (draft acceptance 52.3%, up from 54.45 t/s)
- Pi `off` mode live check: **98.62 t/s**, `reasoning_len=0` (thinking truly disabled).
- Thinking budget cap live check (`reasoning_budget_tokens=128`): `has_budget_msg=True`, concrete answer emitted (`content_chars=671`, `finish=stop`, **85.32 t/s**).
- `tests/manual/verify_pi_streaming.py`: passed (69 SSE chunks, first content 0.481 s, total 1.049 s, `finish_reason=stop`).
- `tests/manual/verify_pi_write.py`: passed (9,320 prompt tokens, `finish_reason=tool_calls`, complete JSON arguments, no write executed).
- `tests/manual/test_pi_loop_guard.mjs`: all 6 loop-guard & Pi 1.7.0 `ModelConfig` schema/sampling checks passed.
- Unit tests (`test_llama.py`, `test_config.py`, `test_backend_args.py`, `test_static_files.py`): 67 passed.

## Update: Headless 192K Context with `IQ3_XXS-mtp` + Lossless F16 Draft KV

After encountering `CUDA error: the launch timed out and was terminated` (`CU_DEVICE_ATTRIBUTE_KERNEL_EXEC_TIMEOUT=1`) while sharing the sole RTX 5070 Ti with `gdm3`/Xorg:
1. Stopped `gdm3` and switched systemd default target to `multi-user.target` (reversible via `sudo systemctl start gdm3`), setting `CU_DEVICE_ATTRIBUTE_KERNEL_EXEC_TIMEOUT=0` and freeing ~500 MiB of desktop VRAM (leaving ~34 MiB baseline GPU usage).
2. Switched weights from `IQ3_S-mtp.gguf` (11.29 GiB, deleted after verification) to `Qwen3.8-27B-GSQ-RCO-IQ3_XXS-mtp.gguf` (9.73 GiB; LCB v6 84.57 vs 85.71, AIME25 100.00) and renamed the shared config profile to `configs/.env.qwen3.8-27b-gsq-rco-iq3_xxs-mtp`.
3. **Key VRAM discovery for 192K (`-c 196608`)**: Because `fattn-mma-f16` prefill dequantizes `q4_0` KV into an F16 scratch buffer (`196,608 * 1024 * 2 * 2 = 768 MiB`), setting `-ctkd q4_0 -ctvd q4_0` on the 1-layer MTP draft cost `216 + 776.8 = 992.8 MiB`. Switching draft KV to **`-ctkd f16 -ctvd f16`** eliminated the dequant scratch (`768 + 16.25 = 784.25 MiB`), saving **208.5 MiB** while upgrading draft KV to lossless FP16.
4. Active config (`-c 196608 -b 1024 -ub 128 -ctk q4_0 -ctv q4_0 -ctkd f16 -ctvd f16 --spec-type draft-mtp --spec-draft-n-max 3 --spec-draft-sampling probabilistic --spec-draft-p-min 0.3 --spec-draft-n-ubatch 32 --cache-ram 16384`, DRY disabled) and Pi `models.json` (`contextWindow: 196608`, `maxTokens: 196608`) verified live:
   - Idle VRAM: **15,542 MiB** (296 MiB free); peak VRAM after CUDA Graph capture and 175K stress: **15,788 MiB** (50 MiB free, zero growth).
   - `tests/manual/verify_qwen27b_mtp.py`: short code **94.83 / 87.58 t/s**; 11.2K cold prefill **1,195.4 t/s**, decode **92.65 t/s** (MTP 82.6%); 11.2K cached (`11,104/11,235` hit) decode **98.91 t/s** (MTP 88.9%); thinking (`low`) **74.01 t/s**.
   - Near-limit stress test (**174,928 prompt tokens**, 89% of 192K, 328.6 s continuous prefill): **passed** (`pp=532.7 t/s`, `finish=stop`, `reply='OK'`, VRAM flat at `15,788 MiB`, GPU temp 67°C, zero CUDA watchdog timeouts).
