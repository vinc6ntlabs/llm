# `basalt-30b-dflash2` 实机性能与稳定性验证报告

- **测试时间**：`2026-12-24`
- **硬件环境**：NVIDIA GeForce RTX 5070 Ti 16 GB（`sm_120`，无桌面 `gdm3` 停止，可用显存 `15,804 MiB`）、62 GiB RAM（`ulimit -l` 7.82 GiB）、Linux x86_64
- **模型与配置**：[`configs/.env.basalt-30b-dflash2`](../../configs/.env.basalt-30b-dflash2)
  - 仓库：`nokeepai/Muse-Glimmer-1.5-30B-Unbound-Basalt`
  - 权重：`Muse-Glimmer-1.5-30B-Unbound-STQ-3.00bpw-Attn3.50.basalt`（`13.86 GiB`）
  - 引擎：`jesdga95/basalt` `8fbd145edc` + [`basalt-museglimmer-pin-embed.patch`](../../scripts/patches/basalt-museglimmer-pin-embed.patch)
  - 核心参数：`--max-running 1 --max-context 327680 --kv nvfp4 --spec 16 --vision dynamic --media-cache --fit-max-tokens --vram-reserve-mib 384 --reasoning-effort high`
- **可复用验证脚本**：[`tests/manual/verify_basalt_30b_dflash2.py`](../../tests/manual/verify_basalt_30b_dflash2.py)
- **原始测量数据**：[`docs/test/basalt-30b-dflash2-verify.json`](basalt-30b-dflash2-verify.json)

---

## 1. 冷启动与显存分配核验

摘自 `engine.log` 与 `service.log`：

```text
basalt museglimmer: weights: 11.50 GiB STQ_PAIR1 + NVFP4 on card + 0.70 GiB in pinned RAM (token_embd mapped); context 327680 x 1 sessions, nvfp4 KV
basalt museglimmer: KV pool: 1.40 GiB for the running slots' logits (106 MiB each at least), rings and cells, 327680 positions in all (3.7 KiB each)
loaded 12.2GiB 14.8s  cuda0=11.5GiB ram=0.7GiB
```

- **冷加载耗时**：`14.8 s`
- **词嵌入 Pinned RAM 补丁生效**：`token_embd.weight`（`0.70 GiB`）成功映射至锁页内存，卡上权重仅 `11.50 GiB`
- **显存占用与回收**：
  - 启动空闲：`13,218 MiB` 已用 / **`2,620 MiB` 空闲**（`48°C`）
  - 跑完动态视觉图片推理后：`13,304 MiB` 已用 / **`2,534 MiB` 空闲**（无显存泄漏）
  - 80K（`80,602` tokens）长上下文峰值：`13,746 MiB` 已用 / **`2,092 MiB` 空闲**（`74°C`）
  - 全部 11 轮测试结束后：`13,310 MiB` 已用 / **`2,528 MiB` 空闲**（`68°C`）

---

## 2. 性能与正确性实测结果（9 / 9 全部通过）

| 测试项 | 结果 | 输入 / 输出 tokens | Prefill 速度 | Decode 速度（服务端） | DFlash-2 接受率 / 窗口产出 | 备注 |
| --- | :---: | --- | ---: | ---: | --- | --- |
| 模型发现 (`/v1/models`) | PASS | — | — | — | — | 返回 `MODEL_ID` 一致 |
| 结构化代码生成 (`LRUCache` + pytest) | PASS | `193 / 1200` | `833.3 t/s` | **`237.2 t/s`** | `33%` / `5.9 tok/win` | 无复读循环 |
| 数学推理 (`reasoning_effort=medium`) | PASS | `192 / 349` | `946.7 t/s` | **`215.8 t/s`** | `29%` / `5.2 tok/win` | 精确输出 `15`，思考/正文分离正常 |
| OpenAI Tool Calling (`read_file`) | PASS | `672 / 78` | `2,641.5 t/s` | **`409.2 t/s`** | `67%` / `9.8 tok/win` | JSON 工具调用参数完全合法 |
| 动态视觉图片 (`--vision dynamic`) | PASS | `191 / 74` | `387.3 t/s` | **`223.8 t/s`** | `29%` / `5.3 tok/win` | 准确识别红底蓝方块，`media_ms=1178.7 ms`，显存无泄漏 |
| 长上下文 40K 捞针 (`NVFP4 KV`) | PASS | `40,373 / 70` | **`3,163.3 t/s`** (`12.8s`) | **`206.3 t/s`** | `35%` / `5.8 tok/win` | 精确召回 `AMBER-9472-QUARTZ` |
| 长上下文 80K 捞针 (`NVFP4 KV`) | PASS | `80,602 / 52` | **`2,761.6 t/s`** (`29.2s`) | **`150.5 t/s`** | `26%` / `4.7 tok/win` | 精确召回 `BASALT-3819-COBALT` |
| 连续 5 轮稳定性突发测试 | PASS (5/5) | `162–169 / 59–256` | — | **`166.6–269.5 t/s`** (均 `219.5`) | `21%–41%` | 0 报错、0 超时、0 卡死 |
| 统一代理端到端 (`:4000 default`) | PASS | `159 / 22` | `351.1 t/s` | **`225.6 t/s`** | `28%` / `5.5 tok/win` | `proxy` 自动同步 `ctx=327680 / maxTokens=262144` |

---

## 3. 已知边界说明

- **动态视频输入**：当前系统未安装 FFmpeg 共享库（`libavformat.so.60`–`63`），图片多模态开箱即用，如需视频输入可执行 `sudo apt install ffmpeg` 后重启服务。
- **单轮思考预算**：配置默认开启 `--reasoning-effort high`，即使请求传 `reasoning_effort="none"`，模型仍可能输出少量简短思考（如 `10` tokens），对正确性与速度无负面影响。
- **无桌面依赖**：320K 实测基于停用 `gdm3` 的 16 GB 显卡（80K 时剩余 `2,092 MiB`）；若需同时运行桌面环境，可将 `--max-context` 降至 `262144`。
