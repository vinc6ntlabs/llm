# 集成测试报告（Integration_Test）

spec：`.kiro/specs/llm-execution-framework/`。本报告记录 tasks.md 任务 20.2 的结果：先手动运行一次 `./start.sh`，然后运行 `pytest -m integration`。日期：2026-11-01。代码版本：`219b667`（任务 20.1 的提交）。本任务没有修改代码。

## 结论

- `pytest -m integration`：2 个测试全部通过（`test_default_model_requirements`、`test_both_backends`），166 个 deselected，pytest 报告 49.30 秒，退出码 0。
- `vllm` 和 `transformers` 都在 Ready 后对 README 的 curl 示例、Python 示例和流式请求返回了正确的回复。从启动 `start.sh` 到完成检查分别用 31.3 秒和 14.6 秒，远少于 7.9 的 1800 秒。两次的 API_Base_URL 都是 `http://127.0.0.1:8000/v1`。
- 两次运行都在 SIGTERM 后 0.6 秒以退出码 0 结束，没有存活的后代进程。
- 没有失败，所以没有修复代码，也没有加入 `vllm download-kernels`。
- 完整的单元测试（`.venv-test/bin/pytest -q`）：166 个通过，2 个 deselected，0 个跳过，44.42 秒。

## 运行环境

| 项目 | 值 |
|---|---|
| 操作系统 | Ubuntu 24.04.5 LTS，内核 7.0.0-38-generic，x86_64 |
| GPU | NVIDIA GeForce RTX 5070 Ti，显存 16,303 MiB（nvidia-smi） |
| 驱动 | 580.178.04（nvidia-smi 报告 CUDA Version 13.0） |
| 系统 `nvcc` | 12.0（V12.0.140） |
| Python | 3.12.3（`/usr/bin/python3`；`.venv` 由它创建） |
| `.venv` 中的包 | `vllm` 0.32.0，`transformers` 5.19.0，`torch` 2.13.0+cu130（`torch.version.cuda` 为 13.0），`huggingface_hub` 2.3.0，`flashinfer-python` 0.7.0.post1，`cuda-toolkit` 13.0.3.0，`accelerate` 1.15.0（本任务中由 `transformers` 那次运行安装，见下文） |
| `.venv-test` 中的包 | `pytest` 9.2.0，`hypothesis` 6.170.13，`openai` 3.41.0，`huggingface_hub` 2.3.0 |
| 环境变量 | 没有设置代理变量，也没有设置 `HF_*` 变量 |

## 运行方法

两个长时间运行的命令都由 `/tmp` 中的一个辅助脚本在后台运行（这个脚本不在仓库中）。它先把 SIGINT 恢复为默认处理方式（后台 shell 启动的命令会忽略 SIGINT），然后在新会话中启动命令，把合并的 stdout 和 stderr 逐行写到 `/tmp` 下的日志文件，每行前面加上从启动起的秒数，并记录 PID 和退出码。下文的"日志时间"指这个秒数。

开始前和每一步之后都检查了：没有 `start.sh`、`llm_framework`、vLLM 或 `transformers serve` 进程；8000 端口没有进程监听；nvidia-smi 报告已用 180 MiB、空闲 15,657 MiB，没有计算进程。

## 预先运行 `./start.sh`

在项目根目录运行 `./start.sh`。它使用已有的 `.env`（本任务没有读取或修改 `.env`）。所选 Backend 是 `vllm`。

| 检查项 | 结果 |
|---|---|
| 是否安装了依赖 | 没有。第 1 至 5 步在日志时间 0.0 秒内完成。Install_Record 中的 `BACKEND` 和 Dependency_Spec 与本次相同，所以第 5 步没有运行 pip（5.5） |
| 是否下载了模型 | 没有。Framework 输出"下载计划：Qwen/Qwen2.5-0.5B-Instruct（版本 7ae557604adf67be50417f59c2c2f167def9a775），需要下载 0 个文件，共 0 B。" |
| 到 Ready 的用时 | 27.4 秒 |
| 显存 | 启动前已用 180 MiB、空闲 15,657 MiB。Ready 后已用 11,436 MiB、空闲 4,401 MiB，其中 `VLLM::EngineCore` 占用 11,248 MiB |
| SIGINT 后 | Framework 输出"收到 SIGINT，正在停止 Backend_Process。"，约 1.2 秒后以退出码 0 结束（从发送 SIGINT 到辅助脚本写出退出码；每 0.1 秒检查一次） |
| 结束后 | 没有遗留进程，8000 端口空闲，已用显存回到 180 MiB |

本任务开始前，依赖和模型已经在本机上。所以本次没有测量第一次安装依赖和下载模型的用时（见"仍未验证的内容"）。

## `pytest -m integration`

命令：`.venv-test/bin/pytest -m integration -s -v --durations=0`。`-s` 使测试输出的每一行立即写到日志。开始时间：2026-11-01 01:15:38。

### `test_default_model_requirements`（1.5）

通过，用时 1.82 秒。匿名查询 `Qwen/Qwen2.5-0.5B-Instruct` 的结果：`gated=False`，`private=False`，`safetensors.total` 为 494,032,768（BF16），不超过 1,000,000,000。本机可以直接连接 `https://huggingface.co`。

### `test_both_backends`（7.9、7.13、3.7、4.4、4.13、6.11、1.5）

通过，用时 47.11 秒。表中的用时由测试测量，从启动 `start.sh` 开始计算。

| 项目 | `vllm` | `transformers` |
|---|---|---|
| 第 5 步（安装依赖） | 没有运行 pip（Install_Record 与本次相同） | 运行了 pip，用时 7.0 秒：安装 `accelerate` 1.15.0（从 PyPI 下载 394 kB），其他依赖已满足 |
| 模型下载 | 0 个文件 | 0 个文件 |
| 到 Ready 的用时 | 30.6 秒 | 13.0 秒（包括 7.0 秒的 pip） |
| 从启动到完成检查 | 31.3 秒 | 14.6 秒 |
| 1800 秒时限（7.9） | 通过 | 通过 |
| curl 示例（6.11、4.4） | 通过。`content` 为"我叫通义千问，是由阿里云研发的预训练模型，主要用于文字生成和问答任务。" | 通过。`content` 为"我叫通义千问，是由阿里云开发的AI助手，旨在通过对话理解自然语言并提供相应的回答和帮助。" |
| Python 示例（6.11、4.4） | 通过。`content` 为"我是Qwen，由阿里云自主研发的超大规模语言模型，……"（非空字符串） | 通过。`content` 为"我是来自阿里云的超大规模语言模型，我叫通义千问。" |
| 流式请求（4.13） | 通过。读到 39 个数据块，直到流结束 | 通过。读到 31 个数据块，直到流结束 |
| API_Base_URL | `http://127.0.0.1:8000/v1` | `http://127.0.0.1:8000/v1` |
| SIGTERM 后 | 0.6 秒后退出，退出码 0，没有存活的后代进程 | 0.6 秒后退出，退出码 0，没有存活的后代进程 |
| 启动前的显存（已用 / 空闲 / 总量） | 180 / 15,657 / 16,303 MiB | 180 / 15,657 / 16,303 MiB |
| Ready 后的显存（已用 / 空闲 / 总量） | 11,436 / 4,401 / 16,303 MiB | 1,364 / 14,473 / 16,303 MiB |
| 失败原因 | 无 | 无 |

- 两次的 API_Base_URL 相同（3.7）。它等于 README 中的地址，所以测试没有替换示例中的地址，6.11 的前提成立。
- `transformers` 那次运行在 `vllm` 那次的全部进程结束后才开始（7.9）：测试先确认 `start.sh` 已退出、没有存活的后代进程。`transformers` 启动前的已用显存也已回到 180 MiB。
- `transformers serve` 也使用 GPU：Ready 后的已用显存比启动前多 1,184 MiB。
- `.env` 和 `.env.example` 没有改变。conftest 在会话结束时比较这两个文件的 SHA-256，改变时退出码为 1；本次退出码为 0。`.env` 的修改时间仍是 2026-10-31 18:40:39。
- pytest 结束后没有遗留进程，8000 端口空闲，已用显存回到 180 MiB。

### vLLM 启动的细节（来自 vLLM 的日志）

- 加载权重用时 2.25 秒，占用 0.93 GiB 显存。`init engine (profile, create kv cache, warmup model)` 用时 14.29 秒。torch.compile 用时 0.12 秒：vLLM 读取了 `~/.cache/vllm/torch_compile_cache` 中已有的编译结果。
- 显存：vLLM 报告启动时空闲 15.07 GiB、总量 15.47 GiB，按比例 0.7 得到的目标是 10.83 GiB。权重和非 torch 显存 1.29 GiB，激活峰值 0.36 GiB，CUDA graph 0.09 GiB，KV cache 9.18 GiB（801,904 个 token；每个请求 32,768 个 token 时最多 24.47 个并发请求）。
- 注意力后端是 `FLASH_ATTN`。

## 完整的单元测试

集成测试之后运行 `.venv-test/bin/pytest -q -rs`：166 个通过，2 个 deselected（集成测试，7.8），0 个跳过，pytest 报告 44.42 秒，墙钟 44.76 秒，少于 7.3 的 60 秒。

## 设计"未核实的内容"的状态

| 条目 | 状态 | 结果 |
|---|---|---|
| 1. vLLM 0.32.0 在本机 RTX 5070 Ti 上的实际启动 | 已验证 | 两次启动都到达 Ready（27.4 秒、30.6 秒），并正确回复了请求 |
| 2. 不运行 `vllm download-kernels` 时，是否要在启动时下载或编译 FlashInfer kernel；系统 `nvcc` 12.0 是否使编译失败 | 已验证（只对本机的默认配置） | 不需要。见下文 |
| 3. `HF_HUB_OFFLINE=1` 时 vLLM 是否访问其他网络服务（例如使用统计） | 未验证 | 集成测试不监视 Backend 的网络连接 |
| 4. `hf_xet` 传输层出错时的异常类型 | 未验证 | 本次没有下载文件，也没有下载错误 |
| 5. pip 是否把 `.pth` 文件加入的包视为已安装 | 已在任务 15、16 验证 | pip 输出 "Requirement already satisfied"（见 `docs/plan/progress.md`） |
| 6. 其他机器上 `::` 的双栈行为 | 未验证 | 需要一台不允许关闭 `IPV6_V6ONLY` 的机器 |
| 7. `--gpu-memory-utilization 0.7` 的实际显存占用 | 已验证 | 见下文 |

第 2 条：

- vLLM 每次启动都输出一条 WARNING：FlashInfer 的预编译 kernel 缺失（没有安装 `flashinfer-cubin` 和 `flashinfer-jit-cache`），FlashInfer 会在启动时下载并编译 kernel，这可能需要几分钟，也可能因为导入不匹配的 kernel 而失败；建议运行 `vllm download-kernels`。
- 实际上启动没有失败，也没有变慢。注意力后端是 `FLASH_ATTN`，不是 FlashInfer。FlashInfer 的 top-p/top-k 采样不可用（vLLM 输出 "SM 12.x requires CUDA >= 12.9; falling back"），vLLM 改用其他实现。FlashInfer autotune 使用已有的缓存文件，约 0.01 秒结束。
- `~/.cache/flashinfer/0.7.0.post1/flashinfer_jit.log` 只有 autotune 开始和结束的记录，没有编译记录。最早一条是 2026-10-31 19:54；`~/.cache/vllm` 和 `~/.cache/flashinfer` 都在 2026-10-31 19:53 创建。`~/.cache/flashinfer` 中没有编译出的 kernel 文件（`.so`）。由此判断：本机启动 vLLM 时没有在运行时编译 FlashInfer kernel，也没有使用系统 `nvcc`。
- 结论：本机使用默认配置（Env_Example 的模型，`BACKEND_ARGS` 为空）时不需要 `vllm download-kernels`，所以没有加入这个命令。其他模型或参数使 vLLM 选择 FlashInfer 时，结果可能不同。这种情况没有测试。

第 7 条：

- nvidia-smi：已用显存从 180 MiB 增加到 11,436 MiB（增加 11,256 MiB，约 10.99 GiB），空闲 4,401 MiB。`VLLM::EngineCore` 占用 11,248 MiB。
- 设计按 0.7 × 15.92 GiB 估算为 11.14 GiB。vLLM 用 torch 报告的总量 15.47 GiB 计算，目标是 10.83 GiB。所以 vLLM 启动时要求至少 10.83 GiB 空闲显存，约为 nvidia-smi 总量的 68%。这与 README 中"约 70% 的显存空闲"相符。

## 其他观察（没有修改代码）

- 停止 vLLM 时，vLLM 自己的日志中有 WARNING "force killing remaining process EngineCore"。预先运行的那一次还有一个 ERROR 级别的 `EngineDeadError` traceback。两次都有 Python `resource_tracker` 关于 1 个泄漏的 semaphore 的警告。原因：vLLM 的 API server 收到 SIGTERM 后以 `mode=abort timeout=0s` 停止，立即结束 EngineCore。这些行来自 Backend_Process，不是 Framework 的输出。Framework 没有发送 SIGKILL（没有输出 4.10 的警告），退出码为 0。用户按 Ctrl+C 时也会看到这些行。
- 集成测试之后，Install_Record 记录的是 `transformers`（最后一次运行）。下一次以 `BACKEND=vllm` 运行 `./start.sh` 时，第 5 步会运行一次 pip（5.6）。
- `transformers` 那次运行在 `.venv` 中安装了 `accelerate` 1.15.0：`transformers[serving]` 需要它，`vllm` 不需要。安装时要连接 PyPI。
- 测试输出 Python 示例的结果时，第二行（运行程序输出的 JSON）前面没有 `[<Backend 名称>]` 前缀。这只影响日志的可读性，没有修改。

## 仍未验证的内容

- 7.13 的失败分支（`vllm` 那次失败或超过 1800 秒时结束它的全部进程、不运行 `transformers`）没有在真实 Backend 上出现，因为 `vllm` 那次通过了。任务 20.1 用替身验证过这个分支。
- 第一次安装依赖和下载模型的用时（设计"发现的需求问题"第 7 条）：本任务开始前，本机已经安装了依赖并下载了模型，所以没有测量。
- 设计"未核实的内容"第 3、4、6 条（见上表）。

## 最终检查点的确认运行

tasks.md 任务 21 在当前代码上重新运行了两个命令。日期：2026-11-01。代码版本：`cc633d1`。`cc633d1` 只改了文档，代码与 `219b667` 相同。本任务没有修改代码。

运行前：没有 `start.sh`、`llm_framework`、vLLM 或 `transformers serve` 进程；8000 端口没有进程监听；nvidia-smi 报告已用 180 MiB、空闲 15,657 MiB（总量 16,303 MiB）；没有设置代理变量和 `HF_*` 变量。Install_Record 记录的是 `transformers`（任务 20.2 的最后一次运行）。

| 命令 | 结果 | 用时 |
|---|---|---|
| `.venv-test/bin/pytest -q -rs` | 166 个通过，2 个 deselected，0 个跳过，退出码 0 | pytest 报告 42.53 秒，墙钟 42.81 秒（7.3 的时限是 60 秒） |
| `.venv-test/bin/pytest -m integration -s -v` | 2 个通过，166 个 deselected，0 个跳过，退出码 0 | pytest 报告 37.20 秒 |

第二个命令由 `/tmp/llmfw-21/run.py`（不在仓库中）在新会话中后台运行。这个脚本与任务 20.2 的辅助脚本做相同的事：把 SIGINT 恢复为默认处理方式，把合并的 stdout 和 stderr 逐行写到日志，每行前面加上从启动起的秒数（下文的"日志时间"）。

`test_default_model_requirements`（1.5）的结果与任务 20.2 相同：`gated=False`，`private=False`，`safetensors.total` 为 494,032,768。

`test_both_backends` 的关键数据。表中的用时由测试测量，从启动 `start.sh` 开始计算；第 5 步的用时按日志时间计算。

| 项目 | `vllm` | `transformers` |
|---|---|---|
| 第 5 步（安装依赖） | 运行了 pip（Install_Record 记录的是 `transformers`）。全部依赖已满足，没有安装包，约 2.9 秒 | 运行了 pip（Install_Record 已改为 `vllm`）。没有安装包，约 1.5 秒 |
| 模型下载 | 0 个文件 | 0 个文件 |
| 到 Ready 的用时 | 25.0 秒 | 7.4 秒 |
| 从启动到完成检查（7.9 的时限是 1800 秒） | 25.6 秒 | 8.9 秒 |
| curl 示例、Python 示例、流式请求 | 都通过。流式请求读到 39 个数据块 | 都通过。流式请求读到 19 个数据块 |
| API_Base_URL | `http://127.0.0.1:8000/v1` | `http://127.0.0.1:8000/v1` |
| SIGTERM 后 | 0.5 秒后退出，退出码 0，没有存活的后代进程 | 0.6 秒后退出，退出码 0，没有存活的后代进程 |
| Ready 后的显存（已用 / 空闲 / 总量） | 11,436 / 4,401 / 16,303 MiB | 1,364 / 14,473 / 16,303 MiB |

- 两次运行开始前，已用显存都是 180 MiB。两次的 API_Base_URL 相同（3.7），并等于 README 中的地址，所以测试没有替换示例中的地址。
- vLLM 的日志：`non-default args` 中有 `'gpu_memory_utilization': 0.7`（vllm 适配器的默认参数，3.12）。目标显存 10.83 GiB，KV cache 9.18 GiB。注意力后端是 `FLASH_ATTN`。FlashInfer 预编译 kernel 缺失的 WARNING 仍然出现。`init engine` 用时 6.10 秒（任务 20.2 是 14.29 秒）。
- 停止 vLLM 时，vLLM 仍输出 WARNING "force killing remaining process EngineCore" 和 `resource_tracker` 关于 1 个泄漏的 semaphore 的警告。本次没有 `EngineDeadError` traceback。
- 运行后：没有遗留进程，8000 端口空闲，已用显存回到 180 MiB，没有计算进程。`/tmp` 中 `llm-framework-test-hf-home-*` 目录仍是 7 个。`.env` 和 `.env.example` 没有改变（conftest 的 SHA-256 检查，退出码为 0）。Install_Record 现在记录 `transformers`。
- 没有失败，所以没有修改代码。
