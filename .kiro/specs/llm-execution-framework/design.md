# 设计文档：LLM 执行框架（llm-execution-framework）

## Overview

Framework 是一个 Python 薄层。它从 `.env` 读取配置，用 `huggingface_hub` 把模型下载到 Model_Cache，通过 Backend_Adapter 启动 `vllm serve` 或 `transformers serve`，并在 `HOST:PORT` 上用一个很薄的代理提供 OpenAI 兼容接口。`start.sh` 检查环境、准备 `.venv`、安装所选 Backend 的依赖，然后用 `exec` 把自己替换为 Framework 进程。

本文档只设计需求文档中规定的内容。每一节都标出对应的需求编号（格式为 `需求号.条号`）。

### 关键设计决定

#### 决定 1：不 fork，把成熟组件作为依赖使用

- 选择：不 fork 任何仓库。`vllm`、`transformers`、`huggingface_hub` 作为 pip 依赖安装。Framework 不复制它们的代码，所以不需要随项目分发它们的许可证文本。
- 理由：
  - 需求中最特殊的部分是 Download_Set 选择规则（2.5、2.6）、Complete_Copy 判定（2.10、2.15）、按状态码区分错误（2.8、2.9、2.12）和 `.env` 规则（1.8 至 1.18）。Xinference、OpenLLM、GPUStack 都没有这些规则。fork 后要删除大部分代码，再重写这些部分。
  - 两个 Backend 都自带 OpenAI 兼容服务（`vllm serve`、`transformers serve`），`huggingface_hub` 提供下载。Framework 只需要配置、下载、适配器、代理、进程管理和启动脚本。
  - 2026-10-29 用 GitHub API 复核：xorbitsai/inference、bentoml/OpenLLM、gpustack/gpustack 都是 Apache-2.0 且仍在活跃推送；jdf-prog/LLM-Engines 最后推送是 2025-06-07。结论与需求文档的调研表一致。
- 因为不 fork，"创建 fork 前先得到用户确认"的约束不会触发。如果以后改为 fork，仍然要先得到用户确认，并保留上游许可证和版权声明。

#### 决定 2：Service 是一个很薄的代理，两个 Backend 用同一种结构

- 选择：Framework 自己在 `HOST:PORT` 上监听（标准库 `http.server.ThreadingHTTPServer`）。Backend_Process 只监听 `127.0.0.1:<内部端口>`。代理自己回答 `GET /v1/models`，检查 `POST /v1/chat/completions` 的 `model` 字段，然后把请求转发给 Backend，并把回复（包括 SSE 数据块）原样转发给客户端。其他路径返回 404。
- 逐条对照：

| 需求 | vLLM 直接监听时 | transformers serve 直接监听时 | 代理方案 |
|---|---|---|---|
| 4.1 只监听 `HOST` | 可以（`--host`） | 可以（`--host`） | 代理绑定 `(HOST, PORT)`；Backend 只绑定 `127.0.0.1` |
| 4.3 `/v1/models` 只列出 `MODEL_ID` | 可以（`--served-model-name`） | 不满足：该接口扫描本机 Hugging Face 缓存，列出全部已下载模型 | 代理自己返回只含 `MODEL_ID` 的列表 |
| 4.12 模型名不匹配返回错误 | 返回 404，信息含请求的模型名 | 固定模型时返回 400，信息含请求的模型名和本地路径 | 代理统一返回 404，信息含请求的模型名 |
| 4.13 流式输出 | 支持 | 支持（流末尾没有 `data: [DONE]`，客户端在连接结束时停止读取） | 代理逐块转发 |
| 4.5 Ready 后 2 秒内输出地址 | 需要轮询 | 需要轮询 | 每 0.5 秒请求 Backend 的 `/health`，返回 200 即为 Ready |
| 4.6 1 秒内显示 Backend 日志 | — | — | Backend_Process 继承 Framework 的 stdout、stderr 文件描述符，并设置 `PYTHONUNBUFFERED=1` |
| 3.4 只从本地文件加载 | — | — | 传入 snapshot 本地目录，设置 `HF_HUB_OFFLINE=1`，不传 `HF_TOKEN` |
| 4.7 启动前确认能监听 | 只能"先试绑定再释放"，释放后有被抢占的窗口 | 同左 | 代理在下载前绑定并一直持有这个监听 socket |

- 理由：transformers serve 不能直接满足 4.3。混合方案（vLLM 直接监听、transformers 走代理）有两条代码路径，3.7 要求两种 Backend 对外行为一致，统一的代理更简单。代理还避免把 Backend 的其他接口（例如 vLLM 的 `/invocations`、transformers 的 `/reset`）暴露在 `HOST:PORT` 上。
- 代价：多一次本机回环转发。需要说明的一点见"发现的需求问题"第 2 条：Backend 的内部端口不属于 Service，但本机其他进程可以访问它。

#### 决定 3：Start_Script 与 Python 代码的分工

- 已登记的 Backend_Adapter 名称和每个 Backend 的依赖只写在 Python 代码中：每个适配器模块声明 `name` 和 `requirements`，`registry.py` 登记适配器。增加 Backend 时不修改 `start.sh`（3.8、6.7）。
- `start.sh` 第 (4) 步运行 `.venv/bin/python -m llm_framework.install_info`。这个模块和它导入的 `config.py`、`registry.py`、`backends/` 只使用标准库，所以在安装依赖之前就能运行。它用与 Framework 相同的 Config_Loader 得到 `BACKEND` 的生效值（1.8、1.9），并输出 `BACKEND` 和要安装的依赖列表。
- Project_Venv 位于项目根目录的 `.venv/`，列入 `.gitignore`。
- 状态记录放在 Project_Venv 内的 `.venv/.llm-framework/` 目录（见 Data Models）：`venv-ready` 标记 Project_Venv 是否创建完成；Install_Record 记录最近一次成功安装时的 `BACKEND` 生效值和所选 Backend 的 Dependency_Spec（需求 8）。重新创建 `.venv` 时这些记录一起被清除，状态与 venv 不会不一致。
- 第 (6) 步用 `exec` 启动 Framework。Framework 与 Start_Script 是同一个进程（同一个 PID），所以 Start_Script 收到的信号就是 Framework 收到的信号（5.8），退出码也相同（5.9）。

#### 决定 4：测试怎样登记 Fake_Backend

- `AdapterRegistry.register()` 是公开接口（3.8、3.11 需要它）。生产代码只登记 `vllm` 和 `transformers`（3.1），没有插件发现、环境变量或新的 Config_Item。
- 测试 Framework 时，测试启动 `tests/support/run_framework.py`。这个脚本先调用 `register()` 登记 Fake_Backend，再调用生产代码的 `app.main()`，并传入测试用的 Env_File 路径和较短的时间参数。
- 测试 `start.sh` 时，`start.sh` 自己启动 Python。测试在 `PYTHONPATH` 中加入 `tests/support/site/`，其中的 `sitecustomize.py` 在解释器启动时调用 `register()` 登记测试适配器。生产文件不改动。
- Fake_Backend 和它启动的进程只使用标准库，不依赖 vLLM 或 Transformers（7.2）。

#### 决定 5：可测试的时间参数

- 停止流程的两个时间放在 `Timeouts` 数据类中，默认值是 20 秒和 30 秒（4.9、4.10）。`app.main(timeouts=...)` 接受这个参数；`python -m llm_framework` 总是使用默认值。
- 测试入口脚本传入较短的值（例如 1 秒和 3 秒）。一个单元测试检查默认值仍是 20 秒和 30 秒。
- 下载的 10 秒超时（2.10）是 `ensure_model(timeout_s=10.0)` 的参数默认值。只在进程内测试中传入较短的值。

#### 决定 6：模型下载方式

- 第一步，Framework 自己调用 `HfApi.model_info(MODEL_ID, files_metadata=True, timeout=10)`，得到默认分支最新版本的 commit 哈希和文件列表。这一步的异常不经过 `huggingface_hub` 的缓存回退逻辑，所以 401、403、404 一定会报出来。
- 第二步，用纯函数 `select_download_set()` 计算 Download_Set（2.5、2.6）。
- 第三步，对 Download_Set 中的每个文件调用 `hf_hub_download(..., revision=<commit 哈希>)`。`revision` 是 commit 哈希时，`huggingface_hub` 对已在 Model_Cache 中的文件直接返回，不发请求（2.2）。
- 不使用 `snapshot_download`。原因：它在收到 HTTP 错误或无法连接时，会自动改用本地已有的 snapshot；它内部的 `list_repo_tree` 请求没有超时。这两点与 2.8、2.9、2.12 和 2.10 的 10 秒规则冲突（见调研结论）。
- 所有错误按 HTTP 状态码或异常类型由代码判断（AGENTS.md 第 5 节），不按错误信息文本判断。
- 下载成功后，Framework 自己检查 Download_Set 中每个文件都存在且大小正确，再写 Complete_Copy 记录。

#### 决定 7：token 脱敏

- Config_Loader 读完配置后，Framework 先把 `sys.stdout` 和 `sys.stderr` 换成脱敏包装流，然后才导入 `huggingface_hub`。这样第三方库创建的日志处理器和进度条也写入包装流。
- 包装流对每次 `write()` 的文本调用纯函数 `redact()`：把 `HF_TOKEN` 的每一处出现换成 `***`，但位于其他 Config_Item 生效值之内的出现保持原样（1.15）。
- 不把 `HF_TOKEN` 传给 Backend_Process。Backend 只读本地文件，不需要联网。Framework 从 Backend 的环境变量中删除 `HF_TOKEN` 和 `HUGGING_FACE_HUB_TOKEN`。

#### 决定 8：默认 `MODEL_ID` 为 `Qwen/Qwen2.5-0.5B-Instruct`

- 满足 1.5：Hub API 显示 `gated: false`、`private: false`，许可证为 Apache-2.0；safetensors 参数量为 494,032,768（不超过 1,000,000,000）；有聊天模板，Transformers 文档用它做 `transformers serve` 的示例，vLLM 支持 Qwen2 架构。
- 下载量约 1.0 GB（一个 988 MB 的 `model.safetensors` 和 9 个小文件，没有 `.bin`）。
- 不选 vLLM 的默认模型 `Qwen/Qwen3-0.6B`：它是推理模型。transformers serve 会把思考内容放到 `reasoning_content`，如果生成在思考阶段结束，`content` 可能为空，不满足 1.5 和 6.11。
- 16 GB 显存是否需要 `BACKEND_ARGS`：从容量看不需要。权重约 0.92 GiB；按模型配置（24 层、2 个 KV 头、头维度 64）和 32768 的上下文长度，单个序列的 KV cache 约 0.375 GiB。但是 vLLM 0.32.0 启动时要求空闲显存不少于总显存的 92%（`--gpu-memory-utilization` 默认 0.92）。本机总显存约 15.92 GiB，所以空闲显存低于约 14.65 GiB 时 vLLM 拒绝启动；vLLM 自身的 CUDA 上下文也计入已用显存。调研时本机空闲显存约 13.93 GiB（另有一个进程占用约 1.4 GiB），这时 vLLM 的默认 0.92 会失败。按用户决定（见"发现的需求问题"第 3 条）和新需求 3.12、3.13，vllm 适配器在 `BACKEND_ARGS` 没有 `--gpu-memory-utilization` 时默认传入 `0.7`：0.7 × 15.92 ≈ 11.14 GiB，调研时的空闲显存足够，所以 Env_Example 的默认配置（`BACKEND_ARGS` 为空）也能启动。构造方式见 Components and Interfaces 的 Backend_Adapter 一节。

#### 决定 9：版本约束

| 组件 | 约束 | 依据 |
|---|---|---|
| Python | 3.11 至 3.14 | vLLM 0.32.0 声明 `>=3.11,<3.15`；transformers 5.19.0、huggingface_hub 2.3.0、torch 2.13.0 都支持该范围 |
| `vllm`（vllm 适配器） | `vllm==0.32.0` | 当前最新版本（2026-10-18）。它固定 `torch==2.13.0`，并要求 `transformers>=5.16.1,<5.20.0` |
| `transformers`（transformers 适配器） | `transformers[serving]==5.19.0` | 在 vLLM 允许的范围内取最新版本。两个 Backend 共用一个 Project_Venv，切换 Backend 时不会把 transformers 升级到 vLLM 不接受的版本 |
| `huggingface_hub`（Framework 自身） | `huggingface_hub==2.3.0` | 当前最新版本；vLLM 要求 `>=1.31.0`，transformers 5.19.0 要求 `>=1.31.0,<3.0` |
| 测试 | `pytest==9.2.0`、`hypothesis==6.170.13`、`openai==3.41.0`、`huggingface_hub==2.3.0` | 当前最新版本。openai 3.0.0 的破坏性变化是把 HTTP 库换成 httpx2，`chat.completions.create` 的用法不变（[changelog](https://github.com/openai/openai-python/blob/main/CHANGELOG.md)） |

- RTX 5070 Ti（Blackwell，计算能力 12.0）：vLLM v0.32.0 的 Dockerfile 用 CUDA 13.0.3 构建，`TORCH_CUDA_ARCH_LIST` 包含 `12.0`；PyPI 上的 torch 2.13.0 依赖 `cuda-toolkit==13.0.3`；本机驱动 580.178.04 支持 CUDA 13.0。RTX 50 系列使用预编译 wheel 失败的问题（vllm#35432）已在 2026-05-15 关闭。结论：按依赖关系可以运行；在本机实际运行未核实，由 Integration_Test 验证。

### 调研结论（2026-10-29 核实）

以下内容来自官方文档、PyPI 元数据和对应版本的源代码。内容已转述（Content was rephrased for compliance with licensing restrictions）。

**vLLM 0.32.0**

- PyPI 元数据：`requires_python` 为 `<3.15,>=3.11`，依赖 `torch==2.13.0`、`transformers<5.20.0,>=5.16.1`、`huggingface_hub>=1.31.0`（[PyPI](https://pypi.org/project/vllm/0.32.0/)）。
- `vllm serve` 接受位置参数模型路径和 `--host`、`--port`、`--served-model-name`。`--served-model-name` 决定 API 中的模型名；不指定时等于模型参数（[CLI 文档](https://docs.vllm.ai/en/latest/cli/serve/)）。`--host` 不指定时监听全部地址（[launcher.py](https://github.com/vllm-project/vllm/blob/v0.32.0/vllm/entrypoints/launchers/launcher.py) 用空字符串作为绑定地址），所以适配器总是传 `--host 127.0.0.1`。
- 请求的模型名不存在时返回 404，信息为 ``The model `<名称>` does not exist.``（[serving.py](https://github.com/vllm-project/vllm/blob/v0.32.0/vllm/entrypoints/serve/engine/serving.py)）。
- `/health` 在引擎健康时返回 200，引擎死亡时返回 503（[health.py](https://github.com/vllm-project/vllm/blob/v0.32.0/vllm/entrypoints/serve/instrumentator/health.py)）。
- 启动时如果空闲显存小于 `总显存 × gpu_memory_utilization`，抛出错误并退出；默认值为 0.92（[utils.py](https://github.com/vllm-project/vllm/blob/v0.32.0/vllm/v1/worker/utils.py)、[cache.py](https://github.com/vllm-project/vllm/blob/v0.32.0/vllm/config/cache.py)）。
- 官方安装步骤建议安装后运行 `vllm download-kernels`，它为 FlashInfer 安装预编译 kernel；不运行时，vLLM 在 Hopper 及更新的 GPU 上启动时会给出警告，并在启动时下载或编译这些 kernel（[Quickstart](https://docs.vllm.ai/en/latest/getting_started/quickstart/)、[download_kernels.py](https://github.com/vllm-project/vllm/blob/v0.32.0/vllm/entrypoints/cli/download_kernels.py)）。本设计不运行它（见"未核实的内容"）。
- 离线运行时设置 `HF_HUB_OFFLINE=1` 并传入完整的 snapshot 路径（[vLLM 论坛](https://discuss.vllm.ai/t/setting-up-vllm-in-an-airgapped-environment/916/2)）。

**Transformers 5.19.0 的 `transformers serve`**

- 来源：[serve.py](https://github.com/huggingface/transformers/blob/v5.19.0/src/transformers/cli/serve.py)、[model_manager.py](https://github.com/huggingface/transformers/blob/v5.19.0/src/transformers/cli/serving/model_manager.py)、[utils.py](https://github.com/huggingface/transformers/blob/v5.19.0/src/transformers/cli/serving/utils.py)、[chat_completion.py](https://github.com/huggingface/transformers/blob/v5.19.0/src/transformers/cli/serving/chat_completion.py)、[server.py](https://github.com/huggingface/transformers/blob/v5.19.0/src/transformers/cli/serving/server.py)、[Serve CLI 文档](https://huggingface.co/docs/transformers/main/en/serving)。
- 位置参数 `force_model` 指定一个模型。服务在开始监听之前加载这个模型，空闲时不卸载（`--model-timeout` 对它无效）。
- 固定模型后，请求中的 `model` 与该参数不同时返回 400；请求不带 `model` 时使用固定模型。
- `--host` 默认 `localhost`，`--port` 默认 8000。
- `/v1/chat/completions` 支持流式（SSE）和非流式（JSON），支持 `max_tokens`。请求中出现 `n`、`max_completion_tokens`、`stream_options`、`response_format`、`user` 等字段时返回错误。
- `/v1/models` 扫描本机 Hugging Face 缓存，列出全部已下载模型。`/health` 返回 200。服务还提供 `/reset`、`/load_model` 等接口。
- 模型名按 `<路径>@<revision>` 处理：路径中含 `@` 时会被截断。所以 Model_Cache 的路径中不能含 `@`。

**huggingface_hub 2.3.0**

- 来源：[_snapshot_download.py](https://github.com/huggingface/huggingface_hub/blob/v2.3.0/src/huggingface_hub/_snapshot_download.py)、[file_download.py](https://github.com/huggingface/huggingface_hub/blob/v2.3.0/src/huggingface_hub/file_download.py)、[_headers.py](https://github.com/huggingface/huggingface_hub/blob/v2.3.0/src/huggingface_hub/utils/_headers.py)、[_http.py](https://github.com/huggingface/huggingface_hub/blob/v2.3.0/src/huggingface_hub/utils/_http.py)、[hf_api.py](https://github.com/huggingface/huggingface_hub/blob/v2.3.0/src/huggingface_hub/hf_api.py)、[v2 迁移说明](https://huggingface.co/docs/huggingface_hub/main/concepts/migration_v2)。
- 2.0 把 HTTP 库换成 `httpx2`。网络异常类型来自 `httpx2`，可以通过 `huggingface_hub.utils.httpx` 访问。
- `token=False` 时不发送 `authorization` 头，也不读取本机保存的 token；`token` 为字符串时使用该字符串。
- `snapshot_download`：收到 `HfHubHTTPError`（包括 401、403、404、5xx）或连接错误、超时时，如果本地有对应 snapshot，就改用本地文件。
- `hf_hub_download`：`revision` 为 commit 哈希且文件已在缓存中时，直接返回本地路径，不发请求。元数据请求的默认超时为 10 秒；超时或网络错误且本地没有文件时，再用 60 秒超时重试一次。文件下载的默认超时为 10 秒（`HF_HUB_DOWNLOAD_TIMEOUT`）。
- `HfApi.model_info()` 接受 `timeout` 参数，不重试。默认的 HTTP 客户端没有超时，所以必须显式传入超时。
- 未认证请求访问不存在、私有或受限的仓库时，Hub 返回 401（源代码注释说明了这一点），库把它转换为 `RepositoryNotFoundError`。所以 Framework 按状态码判断，不按异常类名判断。
- `HfHubHTTPError` 带有 `response` 属性，可以读取 `status_code`。

**本机环境**：Ubuntu 24.04.5，x86_64，Python 3.12.3（带 `ensurepip`），git 2.55.0，没有 `uv`。GPU 为 RTX 5070 Ti，显存 16303 MiB，计算能力 12.0，驱动 580.178.04（CUDA 13.0）。系统 `nvcc` 为 CUDA 12.0（不支持计算能力 12.0）。`python3 -m venv` 约 1.5 秒。

### 本次更新的调研（2026-10-29 核实）

为需求 1.19、3.12、3.13 和需求 8 补充核实。内容已转述（Content was rephrased for compliance with licensing restrictions）。

**Python `ipaddress`（本机 3.12.3 实测）**

- `ipaddress.IPv4Address` 拒绝带前导零的八位组（`010.0.0.1`、`1.000.0.0` 都抛错），要求正好 4 段、每段 0 至 255（`127.0.0`、`0` 都抛错）。这与 1.19 的 IPv4 定义一致。该行为是 CVE-2021-29921 的修复，自 Python 3.9.5 起生效（[Python Security](https://python-security.readthedocs.io/vuln/ipaddress-ipv4-leading-zeros.html)、[bpo-36384](https://bugs.python.org/issue36384)）。历史上这条检查改过两次（[cpython#12577](https://github.com/python/cpython/pull/12577) 在 2019 年一度移除，2021 年因 CVE 重新加入），所以设计对 IPv4 用自己的检查、不依赖 `ipaddress`，以免受具体 Python 版本策略影响。
- `ipaddress.IPv6Address` 接受带区域标识的写法（`fe80::1%1`、`::1%lo` 都能解析），所以 `is_valid_host` 先排除含 `%` 的值（1.19 不接受区域标识）。`::`、`::1`、`0:0:0:0:0:0:0:0`、`::ffff:1.2.3.4` 都能解析。
- `socket.getaddrinfo("::", AI_PASSIVE)` 只返回 `AF_INET6`，`getaddrinfo("0.0.0.0", ...)` 只返回 `AF_INET`，所以地址族可由 HOST 字面量直接决定，不必解析。

**socket 双栈与 `http.server`（本机实测）**

- 本机 `net.ipv6.bindv6only` 为 0；新建的 `AF_INET6` socket 默认 `IPV6_V6ONLY` 为 0；`setsockopt(IPV6_V6ONLY, 0)` 后 `bind(("::", 0))` 成功。`socket` 模块有 `IPV6_V6ONLY` 常量。
- `http.server.HTTPServer` 把 `address_family` 设为 `socket.AF_INET6` 后，`bind(("::1", 0))` 成功，`server_address` 为 4 元组。

**pip 复用已满足的依赖（本机实测）**

- 在新建的 venv 中运行 `pip install --no-input --no-index pip`（pip 已满足约束）输出 "Requirement already satisfied"、退出码 0，不访问网络。说明已满足约束的固定版本依赖不会被重新下载（8.3），复用场景（5.5）也不需要联网。pip 的解析器在 `pip install` 成功结束时保证被请求条目及其传递依赖相互兼容（支持 8.2）。参考：pip 按已安装版本号判断需求是否满足，满足即不重装（[pip 行为讨论](https://stackoverflow.com/questions/30104748/pip-unexpectedly-not-installing-latest-version-of-git-package-with-branch-commit/68432209)）。

**vLLM 的 `--gpu-memory-utilization` 参数名**

- vLLM 用 `FlexibleArgumentParser`，官方 API 文档说明它同时接受下划线和连字符写法（[argparse_utils](https://docs.vllm.ai/en/v0.16.0/api/vllm/utils/argparse_utils/)）。所以 `--gpu_memory_utilization` 与 `--gpu-memory-utilization` 等价，重复出现时后出现的值覆盖先出现的值。见"发现的需求问题"第 12 条。

### 未核实的内容

1. vLLM 0.32.0 在本机 RTX 5070 Ti 上的实际启动。依据只来自构建配置和依赖版本。
2. 不运行 `vllm download-kernels` 时，vLLM 第一次启动是否需要在运行时下载或编译 FlashInfer kernel，以及系统 `nvcc` 12.0 是否会导致编译失败。如果 Integration_Test 失败，可以让 vllm 适配器声明一个安装后命令（运行 `vllm download-kernels`），由 `install_info` 在第 (5) 步执行。这需要用户同意后再加。
3. vLLM 在 `HF_HUB_OFFLINE=1` 时是否还会访问其他网络服务（例如使用统计）。3.4 只禁止访问 HF_Hub。
4. `hf_xet` 传输层出错时抛出的异常类型。本设计把这类异常按 2.12 处理（见 Error Handling）。
5. pip 是否把通过 `.pth` 文件加入 `sys.path` 的包视为已安装。`start.sh` 的测试依赖这一点（见 Testing Strategy），实现时验证。
6. 其他机器上 `::` 的双栈行为。本机 `net.ipv6.bindv6only` 为 0、`setsockopt(IPV6_V6ONLY, 0)` 后绑定 `::` 成功；在内核不允许用户关闭 `IPV6_V6ONLY` 的机器上，设计按 4.7 读回 `IPV6_V6ONLY` 检测并报告失败，这一分支未在这种机器上实测。
7. vLLM 0.32.0 在本机 RTX 5070 Ti 上对 `--gpu-memory-utilization 0.7` 的实际显存占用。11.14 GiB 的估算只来自权重和 KV cache 的计算，实际启动由 Integration_Test 验证。

### 发现的需求问题

以下问题没有修改需求。设计按每条中写明的方式处理，需要用户确认或决定。

1. **1.15 在重叠情况下自相矛盾。** 如果 `HF_TOKEN` 有自重叠（前缀等于后缀），一处必须排除的出现可能与一处必须原样输出的出现共用字符，两条规则不能同时满足。设计让排除优先。另外，"位于其他 Config_Item 的生效值之内"只能按子串判断：如果用户把 token 也写进了其他 Config_Item（例如 `BACKEND_ARGS`），输出中与那个值相同的文字都会原样输出。这种情况下 1.14 本来就要输出那个值。
2. **4.1 与 Backend 的内部端口。（已由用户决定：接受这一限制，已写入需求文档"范围外"。）** Backend_Process 继续只监听 `127.0.0.1:<随机端口>`。它不是 Service，远程机器不能访问它；本机其他进程可以直接访问这个端口。4.1 只约束 Service 的监听地址，不要求本机上只有一个监听端口，所以代理方案满足需求。
3. **默认配置在显存被占用时无法用 vLLM 启动。（已由用户决定：采用方案 (b)，新增需求 3.12、3.13。）** `BACKEND_ARGS` 没有 `--gpu-memory-utilization`（含 `--gpu-memory-utilization=` 写法）时，vllm 适配器默认传入 `--gpu-memory-utilization 0.7`，放在 `BACKEND_ARGS` 拆分得到的参数之前；用户指定时只用用户的值。0.7 × 15.92 ≈ 11.14 GiB，调研时的空闲显存足够，所以 Env_Example 的 `BACKEND_ARGS` 仍为空（满足 1.4）也能启动。构造见 Components and Interfaces 的 Backend_Adapter 一节；README 6.9 说明可用 `--gpu-memory-utilization` 覆盖。
4. **5.5 只比较 `BACKEND`。（已由用户决定：新增需求 8，复用条件改为 `BACKEND` 和 Dependency_Spec 都相同。）** Install_Record 记录 `BACKEND` 生效值和所选 Backend 的 Dependency_Spec。5.5、5.6 已改：两者都与记录相同（8.1 的集合比较）时才复用，否则按需求 8 重新安装。升级 Framework 使 Dependency_Spec 变化后，直接运行 `./start.sh` 就安装新版本依赖，不需要手动删除状态文件。实现见 Components and Interfaces 的 Start_Script 一节。
5. **2.10 的"无法连接"在下载中途只能近似判断。** 文件传输已经开始后连接中断或停滞，`httpx2` 抛出的异常与"没有得到响应"是同一类型，设计按"无法连接"处理（会改用 Complete_Copy）。`hf_xet` 传输层的错误类型未核实，设计按 2.12 处理（退出）。
6. **2.9 的措辞。** 2.9 按状态码 404 规定信息为"找不到模型仓库"。单个文件或分支不存在时 Hub 也返回 404，这时信息会说找不到仓库。设计按 2.9 原文实现。
7. **7.9 的 1800 秒可能不够第一次安装用。** 第一次以 `vllm` 运行时，Start_Script 要下载 vLLM、torch 和 CUDA 库（数 GB）和模型。网络慢时可能超过 1800 秒。建议在运行 `pytest -m integration` 之前先手动运行一次 `./start.sh`。
8. **`HOST` 只支持 IPv4。（已由用户决定：改为同时支持 IPv6，新增需求 1.19、4.14、4.15，修改 4.1、4.7。）** Config_Loader 用 `is_valid_host` 接受 IPv4 和 IPv6 字面量、拒绝主机名和区域标识（1.19）。Service 按 HOST 选择地址族：`0.0.0.0` 只接受 IPv4（4.14），`::` 设 `IPV6_V6ONLY=0` 实现双栈（4.15），其他地址只监听该地址（4.1）。API_Base_URL 对 IPv6 地址加方括号（Glossary）。实现见 Config_Loader 和 Service 两节。
9. **transformers 后端的差异。** Model_Cache 的路径中不能含 `@`；客户端发送 `n`、`max_completion_tokens`、`stream_options` 等字段时 transformers serve 返回错误；回复中的 `model` 字段是本地 snapshot 路径。3.7 只要求两个 Backend 处理相同的基本请求，这些差异不违反需求，但用户切换 Backend 时会看到。
10. **4.9 与 4.11 在极端情况下不能同时满足。** 处于不可中断睡眠（D 状态）的进程在 SIGKILL 后也可能不会及时结束。设计在 30 秒时退出（退出码 0），并输出仍在运行的 PID。
11. **2.3 的"每一个请求"。** Hub 把大文件重定向到 CDN 主机时，`huggingface_hub` 有意不把 token 发给 CDN（CDN 地址自带签名）。设计把 2.3 理解为"发往 `HF_ENDPOINT` 主机的每一个请求"，不改变库的这个行为。
12. **3.12、3.13 只按连字符写法判断 `--gpu-memory-utilization`。** 用户若在 `BACKEND_ARGS` 用下划线写法 `--gpu_memory_utilization`，按 3.12、3.13 的文字，适配器判断"用户没有指定"，会再传入默认的 `--gpu-memory-utilization 0.7`。核实到 vLLM 的 `FlexibleArgumentParser` 把连字符和下划线当作同一个参数，且后出现的值覆盖先出现的（见调研）；默认参数在前、`BACKEND_ARGS` 在后，所以用户的下划线值最终生效，结果仍符合用户意图。设计按需求文字实现，未改需求。如果要让下划线写法也抑制默认参数，需要修改 3.12、3.13。

## Architecture

### 文件结构

```
start.sh                     # Start_Script（git 中记录为 100755）
.env.example                 # Env_Example
.gitignore                   # .env、.venv/、.venv-test/、缓存目录
README.md                    # 简体中文 README
pyproject.toml               # 只放 pytest 配置
requirements-test.txt        # Test_Suite 依赖
llm_framework/
  __init__.py
  __main__.py                # python -m llm_framework → app.main()
  app.py                     # 启动编排、信号处理
  config.py                  # Config_Loader（只用标准库）
  redact.py                  # 输出脱敏（只用标准库）
  registry.py                # Adapter_Registry 和默认登记（只用标准库）
  install_info.py            # start.sh 第 (4) 步的接口（只用标准库）
  backends/
    __init__.py
    base.py                  # BackendAdapter 协议、LaunchSpec、split_backend_args
    vllm_adapter.py          # name = "vllm"
    transformers_adapter.py  # name = "transformers"
  downloader.py              # Model_Downloader（函数内导入 huggingface_hub）
  service.py                 # Service 代理（http.server、http.client）
  supervisor.py              # 启动 Backend_Process、Ready 检测、停止
  process_tree.py            # 子进程收养者（subreaper）和 /proc 进程树
tests/                       # Test_Suite（见 Testing Strategy）
```

工作区目前不是 git 仓库。1.7 和 5.1 的测试使用 `git`，所以实现的第一步要运行 `git init`。

### 组件关系

```mermaid
flowchart LR
    user["用户"] -->|"./start.sh"| ss["Start_Script"]
    ss -->|"第 4 步"| ii["install_info"]
    ss -->|"第 6 步 exec"| app["app.main"]
    ii --> cfg["Config_Loader"]
    ii --> reg["Adapter_Registry"]
    app --> cfg
    app --> red["redact 脱敏包装流"]
    app --> reg
    reg --> va["vllm 适配器"]
    reg --> ta["transformers 适配器"]
    app --> dl["Model_Downloader"]
    dl -->|"huggingface_hub"| hub[("HF_Hub 或 HF_ENDPOINT")]
    dl --> cache[("Model_Cache")]
    app --> sup["Supervisor"]
    sup -->|"新会话 Popen"| bp["Backend_Process"]
    bp -->|"只读本地文件"| cache
    app --> svc["Service 代理 HOST:PORT"]
    client["OpenAI 客户端"] --> svc
    svc -->|"127.0.0.1 内部端口"| bp
```

依赖规则：

- `config.py`、`redact.py`、`registry.py`、`install_info.py`、`backends/` 只导入标准库。`start.sh` 第 (4) 步在安装依赖之前就要运行它们。
- 生产代码不导入 `vllm`、`transformers`、`torch`。适配器只构造命令行（3.9）。
- `huggingface_hub` 只在 `downloader.py` 的函数内导入。导入发生在脱敏包装流安装之后（决定 7），也发生在 Framework 设置 `HF_HOME`、`HF_ENDPOINT` 环境变量之后（见 Model_Downloader）。

### 启动顺序

```mermaid
sequenceDiagram
    participant S as start.sh
    participant F as Framework
    participant H as HF_Hub
    participant B as Backend_Process
    participant C as 客户端
    S->>S: 第 1 至 5 步
    S->>F: exec .venv/bin/python -m llm_framework
    F->>F: 读取并校验配置（1.8 至 1.18）
    F->>F: 安装脱敏包装流，输出生效配置（1.14、1.15）
    F->>F: 选择适配器（3.2、3.3），拆分 BACKEND_ARGS（3.5、3.10）
    F->>F: 绑定 HOST:PORT 并持有 socket（4.7）
    F->>H: model_info，超时 10 秒
    H-->>F: commit 哈希和文件列表
    F->>H: 逐个下载 Download_Set 中缺少的文件
    F->>F: 检查文件，写 Complete_Copy 记录
    F->>B: 新会话启动，本地 snapshot 路径，HF_HUB_OFFLINE=1
    loop 每 0.5 秒
        F->>B: GET /health
    end
    B-->>F: 200
    F->>F: 开始接收请求，输出 API_Base_URL 和模型名称（4.1、4.5）
    C->>F: POST /v1/chat/completions
    F->>B: 转发请求
    B-->>F: JSON 或 SSE
    F-->>C: 原样转发
```

### 运行状态

```mermaid
stateDiagram-v2
    state "预检查" as Precheck
    state "下载" as Download
    state "启动 Backend" as Starting
    state "运行" as Running
    state "停止" as Stopping
    state "清理后以 1 退出" as Failed
    state "以 1 退出" as Error
    state "以 0 退出" as Done
    [*] --> Precheck
    Precheck --> Error: 配置、适配器、参数或端口检查失败
    Precheck --> Download: 全部通过
    Download --> Error: 2.8、2.9、2.11、2.12
    Download --> Done: 收到 SIGINT 或 SIGTERM
    Download --> Starting: 下载成功或改用 Complete_Copy
    Starting --> Running: /health 返回 200
    Starting --> Failed: Backend_Process 退出（4.8）
    Running --> Failed: Backend_Process 退出（4.8）
    Starting --> Stopping: 收到 SIGINT 或 SIGTERM
    Running --> Stopping: 收到 SIGINT 或 SIGTERM
    Stopping --> Done: 进程树结束，或 20 秒后用 SIGKILL 结束（4.9、4.10）
```

### 进程模型

- `start.sh` 第 (6) 步 `exec` 之后，Start_Script 进程就是 Framework 进程。
- Framework 启动后立即调用 `prctl(PR_SET_CHILD_SUBREAPER, 1)`，成为子进程收养者（[man page](https://man7.org/linux/man-pages/man2/PR_SET_CHILD_SUBREAPER.2const.html)）。Backend_Process 的子进程即使脱离父进程或进程组，也会被 Framework 收养，所以 Framework 能从 `/proc` 找到它们（4.10、4.11）。
- Backend_Process 用 `start_new_session=True` 启动。终端的 Ctrl+C 只发给 Framework，由 Framework 按 4.9 的顺序停止 Backend。
- 主线程只做轮询（每 0.1 秒）：检查信号标志、Backend_Process 是否退出、Ready 标志，并回收已结束的被收养进程。下载、Ready 检测和代理服务各在一个线程中运行。所以下载或网络等待不会推迟信号处理。

## Components and Interfaces

### 1. Config_Loader（`llm_framework/config.py`，需求 1.8 至 1.19）

```python
CONFIG_KEYS = ("HF_TOKEN", "HF_ENDPOINT", "HF_HOME", "MODEL_ID",
               "BACKEND", "BACKEND_ARGS", "HOST", "PORT")   # 与 Env_Example 的顺序相同
DEFAULTS = {"HOST": "127.0.0.1", "PORT": "8000"}

def parse_env_text(text: str) -> dict[str, str]          # 1.8、1.18；失败时抛 EnvSyntaxError
def is_valid_host(value: str) -> bool                     # 1.19，纯函数
def resolve(file_values: Mapping[str, str],
            environ: Mapping[str, str]) -> Config         # 1.9 至 1.13、1.16、1.17、1.19；失败时抛 ConfigError
def load_config(env_file: Path, environ: Mapping[str, str]) -> Config
def format_effective_config(cfg: Config) -> list[str]     # 1.14
```

`parse_env_text` 的规则：

1. 按 `\n` 分行，行号从 1 开始。行尾的 `\r` 作为空白处理。
2. 跳过空行（`line.strip() == ""`）和注释行（第一个非空白字符是 `#`）。
3. 其他行必须含 `=`。在第一个 `=` 处分开，KEY 和值都去掉两端空白。
4. KEY 必须匹配 `[A-Za-z0-9_]+`（只用 ASCII，全匹配）。
5. 值以 `"` 或 `'` 开头时，必须满足：长度至少为 2，以同一种引号结尾，中间部分不含这种引号。满足时去掉这对引号，中间部分不再去空白。不满足时这一行无效。
6. 同一个 KEY 多次出现时，用最后一次的值。KEY 区分大小写。
7. 任何无效行都使解析失败。`EnvSyntaxError` 带有全部无效行的行号和原因类别（缺少 `=`、KEY 为空、KEY 含非法字符、引号不匹配），不带行的内容。

`resolve` 的规则：

- 只处理 `CONFIG_KEYS` 中的 8 个 KEY。其他 KEY 被忽略（1.16）。
- 某个 KEY 在 `environ` 中存在（包括值为空字符串）时，使用 `environ` 的值，不做任何修改；否则使用 Env_File 的值（1.9）。
- 一个 Config_Item 为空的条件：两处都没有这个 KEY，或值去掉两端空白后为空字符串（1.17）。
- `MODEL_ID` 或 `BACKEND` 为空：错误中列出每一个为空的名称（1.10）。
- `PORT` 不为空时，必须全匹配 `[0-9]+`，且整数值在 1 至 65535 之间；否则错误中包含 `PORT` 的值（1.11）。前导零允许（例如 `08000` 的值是 8000）。
- `HOST` 为空时生效值为 `127.0.0.1`，`PORT` 为空时生效值为 `8000`（1.12、1.13）。
- `HOST` 不为空时必须通过 `is_valid_host`（见下），否则错误中包含 `HOST` 的值（1.19）。校验用 `HOST` 的生效值（按 1.9 确定，已去两端空白）。
- 一次收集全部值错误后再报告。

`is_valid_host`（1.19，纯函数）：

1. 值含 `%` 时为假（排除区域标识，例如 `fe80::1%eth0`）。
2. 否则满足以下任一条即为真：
   - 值是 1.19 定义的 IPv4 地址：用 `.` 分成正好 4 段，每段是 `0`，或由 `1` 至 `9` 开头、其余为数字、数值不超过 255 的串（即不含前导零）。
   - `ipaddress.IPv6Address(value)` 不抛异常。
3. 其他为假（例如主机名 `localhost`、前导零 `010.0.0.1`、段数不对 `127.0.0`）。

IPv4 用自己的检查而不用 `ipaddress`，因为 CPython 对 IPv4 前导零的接受与拒绝在历史上改过两次（见调研），自己实现可以精确匹配 1.19、不依赖 Python 版本。IPv6 的文本格式（RFC 4291 2.2）稳定，用 `ipaddress.IPv6Address`；它会接受带区域标识的写法，所以第 1 步先排除 `%`。

`load_config`：用 UTF-8 读取 Env_File（1.8）。Env_File 不存在时当作没有任何行；Start_Script 已在第 (1) 步检查文件是否存在（5.3），直接运行 `python -m llm_framework` 时可以只用环境变量。文件不是有效的 UTF-8 时报告出错位置所在的行号，不输出内容。

`format_effective_config`：按 `CONFIG_KEYS` 的顺序为每个 Config_Item 生成一行 `KEY=生效值`。`HF_TOKEN` 不为空时写 `HF_TOKEN=***`，为空时写 `HF_TOKEN=`（1.14）。

错误输出示例（写到 stderr，退出码 1）：

```
[llm-framework] 配置错误：.env 第 7 行无效（缺少 "="）。
[llm-framework] 配置错误：MODEL_ID 为空。
[llm-framework] 配置错误：BACKEND 为空。
[llm-framework] 配置错误：PORT 的值无效：abc（需要 1 至 65535 之间的整数）。
[llm-framework] 配置错误：HOST 的值无效：localhost（需要 IPv4 或 IPv6 地址）。
```

### 2. 输出脱敏（`llm_framework/redact.py`，需求 1.15）

```python
def redact(text: str, token: str, protected: Iterable[str]) -> str
class RedactingStream(io.TextIOBase):        # 包装一个文本流，write() 先调用 redact()
def install(token: str, protected: Sequence[str]) -> None   # 替换 sys.stdout、sys.stderr
```

`redact` 的算法：

1. `token` 为空，或 `text` 中没有 `token` 时，原样返回。
2. 受保护区间：`protected` 中每个含有 `token` 的值，在 `text` 中的每一处出现（包括重叠的出现）所占的区间。`protected` 是其他 7 个 Config_Item 的生效值。
3. 找出 `text` 中 `token` 的每一处出现（包括重叠的出现）。完全位于某一个受保护区间之内的出现保持原样，其他出现的每个字符都标记为"排除"。
4. 把每一段连续的"排除"字符换成 `***`。

说明：

- `***` 不含 `[A-Za-z0-9_]` 中的字符，所以替换不会产生新的 token 出现。
- `token` 有自重叠（前缀等于后缀）时，一处要排除的出现可能与一处受保护的出现重叠。这时排除优先，受保护的值会被部分替换。见"发现的需求问题"第 1 条。
- `install` 在 `HF_TOKEN` 不为空时启用脱敏，不论 token 长度。这样不满足 1.15 格式的 token 也会被替换。很短的 token 会使无关文字被替换为 `***`，这是有意的选择（Hugging Face 的 token 约 37 个字符）。
- 包装流把 `flush()`、`isatty()`、`fileno()`、`encoding` 等转发给原来的流。每次 `write()` 单独处理。Framework 自身总是把一条消息作为一个字符串写出。
- 范围：Framework 进程中通过 `sys.stdout`、`sys.stderr` 写出的全部内容，包括 1.14 的输出、错误信息、警告、`huggingface_hub` 的日志和进度条、未捕获异常的 traceback。Backend_Process 继承文件描述符，直接写终端，不经过包装流；1.15 不要求处理这部分输出。

### 3. Backend_Adapter 与 Adapter_Registry（需求 3.1 至 3.11）

`llm_framework/backends/base.py`：

```python
@dataclass(frozen=True)
class LaunchSpec:
    argv: list[str]             # Backend_Process 的完整命令行
    upstream_model: str         # 转发请求时 "model" 字段要使用的值
    health_path: str = "/health"

class BackendAdapter(Protocol):
    name: str                   # 唯一名称，例如 "vllm"
    requirements: tuple[str, ...]   # 该 Backend 的 pip 依赖
    def launch_spec(self, model_dir: Path, model_id: str, port: int,
                    backend_args: Sequence[str]) -> LaunchSpec: ...

def split_backend_args(value: str) -> list[str]   # 3.5、3.10；失败时抛 BackendArgsError
```

`split_backend_args`：值为空（1.17 的定义）时返回空列表；否则调用 `shlex.split(value, comments=False, posix=True)`。`shlex` 按 POSIX shell 的引号和反斜杠规则拆分，不展开 `$HOME`、`*`、`$(date)`（[shlex 文档](https://docs.python.org/3/library/shlex.html)）。引号没有闭合时 `shlex` 抛出 `ValueError("No closing quotation")`，末尾是单个反斜杠时抛出 `ValueError("No escaped character")`。Framework 把它转换为 `BackendArgsError`，错误信息包含 `BACKEND_ARGS` 的值和这个原因（3.10）。调研时用 20 万组随机参数列表核对了"加引号再拆分"的往返结果，全部一致。

两个生产适配器（`bin` 是 `Path(sys.executable).parent`，即 Project_Venv 的 `bin/`）：

| 适配器 | `requirements` | `argv` | `upstream_model` |
|---|---|---|---|
| `vllm` | `("vllm==0.32.0",)` | `[bin/"vllm", "serve", model_dir, *gmu_default, *backend_args, "--served-model-name", model_id, "--host", "127.0.0.1", "--port", port]` | `model_id` |
| `transformers` | `("transformers[serving]==5.19.0",)` | `[bin/"transformers", "serve", model_dir, *backend_args, "--host", "127.0.0.1", "--port", port]` | `str(model_dir)` |

- `backend_args` 放在模型路径（vllm 另有 `gmu_default`）之后、Framework 自己的参数之前。原因：vLLM 的 `--served-model-name` 接受多个值，放在模型路径前面会吞掉模型路径；Framework 的参数放在最后，同名参数以最后一次为准，所以用户不能意外改掉内部端口。`BACKEND_ARGS` 的顺序不变（3.5、3.6）。
- 用参数列表启动进程，不经过 shell，所以不会展开任何内容（3.5）。
- `gmu_default`（只有 `vllm` 适配器有，3.12、3.13）：令 `has_gmu` 为"`backend_args` 中有元素等于 `--gpu-memory-utilization`，或有元素以 `--gpu-memory-utilization=` 开头"。`has_gmu` 为假时 `gmu_default = ["--gpu-memory-utilization", "0.7"]`，为真时 `gmu_default = []`。所以这两个默认参数相邻、排在 `backend_args` 之前（3.12），且只在用户没有用连字符写法的 `--gpu-memory-utilization` 时出现；用户指定时，传给进程的 gmu 参数只有 `backend_args` 里的那些（3.13）。`transformers` 适配器没有 `gmu_default`。
- 注意下划线写法：3.12、3.13 只按连字符写法判断。用户用 `--gpu_memory_utilization` 时 `has_gmu` 为假，适配器会同时传入默认的 `--gpu-memory-utilization 0.7`。vLLM 的 `FlexibleArgumentParser` 把两种写法视为同一参数、后值覆盖前值，`gmu_default` 在前、`backend_args` 在后，所以最终生效的是用户的值。见"发现的需求问题"第 12 条。

`llm_framework/registry.py`：

```python
class AdapterRegistry:
    def register(self, adapter: BackendAdapter) -> None   # 名称已登记时抛 DuplicateAdapterError（3.11）
    def get(self, name: str) -> BackendAdapter            # 未登记时抛 UnknownBackendError（3.3）
    def names(self) -> list[str]                          # 按名称排序

DEFAULT_REGISTRY = AdapterRegistry()
DEFAULT_REGISTRY.register(VllmAdapter())
DEFAULT_REGISTRY.register(TransformersAdapter())          # 3.1：只预先登记这两个
```

- `get` 按完全相同的字符串查找（区分大小写，3.2）。
- `DuplicateAdapterError` 的信息包含名称，原来登记的适配器保留（3.11）。
- `UnknownBackendError` 的信息包含 `BACKEND` 的值和 `names()` 的全部名称（3.3）。

### 4. install_info（`llm_framework/install_info.py`，需求 5.2 第 (4) 步、5.6）

```python
CORE_REQUIREMENTS = ("huggingface_hub==2.3.0",)

def main(env_file: Path = PROJECT_ROOT / ".env",
         registry: AdapterRegistry = DEFAULT_REGISTRY) -> int
```

- 调用 `load_config(env_file, os.environ)` 和 `registry.get(cfg.backend)`。
- 成功时向 stdout 输出：第 1 行是 `BACKEND` 的生效值，之后每行一个依赖（`CORE_REQUIREMENTS` 加适配器的 `requirements`），退出码 0。这组依赖就是所选 Backend 的 Dependency_Spec（Glossary）。输出顺序固定（先 `CORE_REQUIREMENTS`、后适配器的 `requirements`，各自按声明顺序），但 Start_Script 按 8.1 以集合方式比较，所以顺序和重复不影响复用判断。
- 失败时向 stderr 输出与 Framework 相同的配置错误或 3.3 的错误，退出码 1。
- 不输出 `HF_TOKEN`，不访问网络。

### 5. Model_Downloader（`llm_framework/downloader.py`，需求 2.1 至 2.15）

```python
DEFAULT_ENDPOINT = "https://huggingface.co"
HUB_TIMEOUT_S = 10.0
WEIGHT_EXTENSIONS = (".safetensors", ".bin", ".pth", ".pt", ".gguf", ".h5", ".msgpack", ".onnx")

def hub_address(cfg: Config) -> str                                        # 2.4、2.11：HF_ENDPOINT 或默认地址，纯函数
def select_download_set(paths: Sequence[str]) -> list[str]                 # 2.5、2.6，纯函数
def classify_failure(exc: BaseException) -> FailureKind                    # 2.8 至 2.12，纯函数
def uses_complete_copy(kind: FailureKind) -> bool                          # 只有 UNREACHABLE 返回 True
def failure_message(kind: FailureKind, exc: BaseException,
                    model_id: str, address: str) -> str
def find_complete_copy(cache_dir: Path, model_id: str) -> CompleteCopy | None   # 2.10、2.15
def write_complete_copy(cache_dir: Path, model_id: str, revision: str,
                        files: Mapping[str, int | None]) -> None
def ensure_model(cfg: Config, *, timeout_s: float = HUB_TIMEOUT_S) -> Path  # 返回 snapshot 目录
```

**准备环境**（导入 `huggingface_hub` 之前，在 Framework 进程内）：

- `HF_HOME` 不为空时设置环境变量 `HF_HOME` 为该值；为空时删除环境变量 `HF_HOME`（避免空字符串使库得到相对路径）。
- 设置环境变量 `HF_ENDPOINT` 为生效地址：`HF_ENDPOINT` 不为空时是它去掉末尾 `/` 后的值，否则是 `https://huggingface.co`。所有调用还会显式传入 `endpoint=`（2.4）。
- `token`：`HF_TOKEN` 不为空时传入该字符串（2.3），为空时传入 `False`（2.13）。说明：Hub 把大文件重定向到其他主机（CDN）时，`huggingface_hub` 不向那个主机发送 token（[file_download.py](https://github.com/huggingface/huggingface_hub/blob/v2.3.0/src/huggingface_hub/file_download.py) 中有意删除 `authorization` 头）。本设计把 2.3 理解为"发往 `HF_ENDPOINT` 主机的每一个请求"，不改变库的这个行为。
- Model_Cache：`HF_HOME` 不为空时为 `Path(HF_HOME) / "hub"`，否则为 `huggingface_hub.constants.HF_HUB_CACHE`（库的默认缓存目录）。路径经过 `expanduser()` 和 `resolve()` 成为绝对路径，所以传给 Backend 的 snapshot 路径不以 `-` 开头，也不依赖当前目录。所有调用显式传入 `cache_dir=`。

**`select_download_set`**：

- 扩展名是文件名（路径最后一段）的 `PurePosixPath(...).suffix`，区分大小写。扩展名在 `WEIGHT_EXTENSIONS` 中的文件是 Weight_File。
- 选定的扩展名：列表中有 `.safetensors` 文件时为 `.safetensors`，否则为 `.bin`。
- 结果：列表中不是 Weight_File 的全部文件，加上扩展名等于选定扩展名的全部 Weight_File，保持原顺序并去重。所以 `*.safetensors.index.json` 这类索引文件总会被下载。

**`ensure_model` 的流程**：

```mermaid
flowchart TD
    A["model_info，超时 10 秒"] -->|"成功"| B["select_download_set"]
    B --> C["输出计划：文件数和总大小"]
    C --> D["逐个 hf_hub_download，revision 为 commit 哈希"]
    D -->|"全部成功"| E["检查每个文件存在且大小正确"]
    E -->|"通过"| F["写 Complete_Copy 记录，返回 snapshot 目录"]
    A -->|"异常"| G["classify_failure"]
    D -->|"异常"| G
    E -->|"不通过"| H["按 2.12 报错"]
    G -->|"无法连接"| I{"find_complete_copy"}
    I -->|"有"| J["输出警告，返回该副本的 snapshot 目录"]
    I -->|"没有"| K["按 2.11 报错"]
    G -->|"401 或 403"| L["按 2.8 报错"]
    G -->|"404"| M["按 2.9 报错"]
    G -->|"其他"| H
```

- 下载进度（2.7）：开始前输出要下载的文件数和总大小（Download_Set 中在该版本 snapshot 目录里还没有的文件，大小来自 `model_info`）。每个文件下载时，`huggingface_hub` 的进度条显示该文件的已下载量和总量。每个文件完成后输出累计量，例如 `[llm-framework] 下载进度：2/3 个文件，0.99 GB / 1.00 GB`。
- 只下载缺少的文件（2.2）：已在该版本 snapshot 中的文件不发请求；内容相同的文件（相同 ETag）只建立链接；`.incomplete` 文件由库续传。
- 失败时不删除任何文件（2.14）。库把每个文件先写成 `.incomplete`，完成后再改名，所以已经完整的文件会保留。
- 无法连接时只把 Complete_Copy 当作回退来源。其他错误（2.8、2.9、2.12）即使有 Complete_Copy 也退出。

**`classify_failure`**（只看类型和状态码）：

| 条件 | 结果 | 需求 |
|---|---|---|
| `HfHubHTTPError` 且 `response.status_code` 为 401 或 403 | `AUTH` | 2.8 |
| `HfHubHTTPError` 且状态码为 404 | `NOT_FOUND` | 2.9 |
| 其他 `HfHubHTTPError` | `OTHER` | 2.12 |
| `httpx2.TransportError`（连接失败、DNS 失败、连接被重置、超时、代理错误）或 `OfflineModeIsEnabled` | `UNREACHABLE` | 2.10、2.11 |
| 其他异常（例如 `OSError` 磁盘已满、没有写权限，`HFValidationError`） | `OTHER` | 2.12 |

**Complete_Copy 记录**：下载并检查通过后，写入 `<Model_Cache>/models--{MODEL_ID 中的 "/" 换成 "--"}/llm-framework/complete/<commit 哈希>.json`（先写临时文件，再 `os.replace`）。`huggingface_hub` 的缓存扫描只读取仓库目录下的 `snapshots`、`refs` 和 blob，忽略其他子目录。

**`find_complete_copy`**（2.15）：读取该目录下的全部记录。只保留同时满足以下条件的记录：记录中的 `repo_id` 与 `MODEL_ID` 完全相同（区分大小写）；记录中的每个文件在 `snapshots/<commit 哈希>/` 下存在，并且大小等于记录的大小（记录中大小为空时只检查存在）。返回 `completed_at_ns` 最大的记录。无法解析的记录文件被忽略。

### 6. Service（`llm_framework/service.py`，需求 4.1 至 4.4、4.7、4.12 至 4.15）

```python
@dataclass(frozen=True)
class BindPlan:
    family: int          # socket.AF_INET 或 socket.AF_INET6
    bind_host: str       # 传给 bind 的地址（等于 HOST）
    v6only: int | None   # AF_INET6 时为 0（:: 双栈）或 1（其他）；AF_INET 时为 None

class Service:
    def __init__(self, host: str, port: int, model_id: str)   # 按 resolve_bind 立即绑定并监听；失败时抛 OSError（4.7）
    def start(self, upstream_port: int, upstream_model: str) -> None   # Ready 后在线程中开始接收请求
    def stop(self) -> None

def resolve_bind(host: str) -> BindPlan                                    # 4.1、4.14、4.15，纯函数
def format_api_base_url(host: str, port: int) -> str                       # Glossary、4.5，纯函数
def models_payload(model_id: str, created: int) -> dict                    # 4.3，纯函数
def prepare_chat_request(body: bytes, model_id: str,
                         upstream_model: str) -> bytes | ErrorReply        # 4.12，纯函数
```

- 绑定：用 `resolve_bind(HOST)` 得到地址族和 `IPV6_V6ONLY`。自定义的 `ThreadingHTTPServer` 子类把 `address_family` 设为 `plan.family`，以 `bind_and_activate=False` 构造（按该地址族创建 socket，但不绑定），在绑定前按 `plan.v6only` 设置 `IPV6_V6ONLY`，然后 `server_bind()`、`server_activate()`。`daemon_threads = True`，`request_queue_size = 128`，`allow_reuse_address = True`。构造时就绑定并监听；Ready 之前不调用 `serve_forever()`，连接在内核队列中等待（4.1）。
- `resolve_bind(HOST)`（HOST 是已通过 1.19 校验的 IP 字面量，所以地址族由 HOST 本身决定，不调用 `getaddrinfo`）：
  - HOST 是 IPv4 字面量：`family = AF_INET`，`v6only = None`。`0.0.0.0` 监听本机全部 IPv4 地址、只接受 IPv4 连接（4.14）；其他 IPv4 只监听该地址（4.1）。
  - HOST 是 IPv6 字面量：`family = AF_INET6`。`ipaddress.IPv6Address(HOST).is_unspecified`（即 `::`、`0:0:0:0:0:0:0:0` 等写法）时 `v6only = 0`，监听全部 IPv6 和全部 IPv4 地址，双栈接受两种连接（4.15）；其他 IPv6（例如 `::1`）时 `v6only = 1`，只接受发往该地址的 IPv6 连接（4.1）。
- 4.7 的检测（都在下载之前、`Service.__init__` 内）：设置 `IPV6_V6ONLY` 之后、绑定之前，用 `getsockopt` 读回它的值；`::` 要求读回为 0，读回非 0（系统不允许双栈）时按 4.7 失败，原因为 "`::` 不能同时接受 IPv4 连接"。`bind()` 抛 `OSError` 时按 4.7 失败：`EADDRINUSE`（端口被占用）、`EADDRNOTAVAIL`（本机没有该地址）、权限不足等，错误输出 `HOST`、`PORT` 的值和原因（`strerror`）。核实：本机 `net.ipv6.bindv6only` 为 0，`setsockopt(IPV6_V6ONLY, 0)` 后绑定 `::` 成功；`http.server` 以 `address_family = AF_INET6` 绑定 `::1` 成功（见调研）。
- `format_api_base_url(HOST, PORT)`：HOST 含 `:`（IPv6 字面量）时返回 `http://[<HOST>]:<PORT>/v1`，否则返回 `http://<HOST>:<PORT>/v1`（Glossary）。
- 协议：`protocol_version = "HTTP/1.1"`。这样 `BaseHTTPRequestHandler` 会自动回应 `Expect: 100-continue`（curl 发送较大的请求体时使用）。JSON 回复带 `Content-Length`。流式回复带 `Connection: close`，用关闭连接表示结束。
- `GET /v1/models`：返回 `models_payload()`，内容为 `{"object": "list", "data": [{"id": MODEL_ID, "object": "model", "created": <启动时间>, "owned_by": "llm-framework"}]}`（4.2、4.3）。
- `POST /v1/chat/completions`：
  1. 没有 `Content-Length` 时返回 411。读取完整请求体。
  2. 请求体不是 JSON 对象时返回 400。`model` 不存在或不是字符串时返回 400。
  3. `model` 不等于 `MODEL_ID` 时返回 404，`error.message` 为 ``The model `<请求的名称>` does not exist.``，`error.code` 为 `model_not_found`（4.12）。
  4. 否则把 `model` 换成 `upstream_model`（两者相同时不改动原始字节），用 `http.client.HTTPConnection("127.0.0.1", upstream_port)` 转发，只带 `Content-Type: application/json`。
  5. 把上游的状态码和 `Content-Type` 转给客户端。上游是 `text/event-stream` 时，用 `read1()` 读到多少就写多少，并立即 `flush()`（4.13）；否则读完后一次写出（4.4）。
  6. 无法连接上游，或在发送响应头之前上游断开时，返回 502。客户端在流式传输中断开时，关闭上游连接，Backend 因此中止生成。
- 其他路径或方法：返回 404。
- 错误回复的格式与 OpenAI 相同：`{"error": {"message": "...", "type": "invalid_request_error", "param": "model", "code": "..."}}`。`openai` 客户端把 404 转换为 `NotFoundError`，异常信息包含 `message`。

### 7. Supervisor 与进程树（`llm_framework/supervisor.py`、`llm_framework/process_tree.py`，需求 3.4、4.5、4.6、4.8 至 4.11）

```python
@dataclass(frozen=True)
class Timeouts:
    stop_grace_s: float = 20.0      # 4.9、4.10
    exit_deadline_s: float = 30.0   # 4.8、4.9

class Supervisor:
    def __init__(self, spec: LaunchSpec, env: Mapping[str, str], timeouts: Timeouts)
    def run(self, service: Service, stop: StopFlag, model_id: str, api_base_url: str) -> int

# process_tree.py（只在 Linux 上使用）
def set_child_subreaper() -> None                 # ctypes 调用 prctl(36, 1)
def live_descendants(root_pid: int) -> set[int]   # 读取 /proc/*/stat，不计僵尸进程
def signal_pids(pids: Iterable[int], sig: int) -> None   # 忽略 ProcessLookupError
def reap_zombie_children(exclude: int) -> None    # waitpid 已结束的被收养子进程
```

- 启动 Backend_Process：`subprocess.Popen(spec.argv, env=backend_env, stdin=DEVNULL, start_new_session=True)`。不重定向 stdout、stderr，所以 Backend_Process 和它的子进程直接继承 Framework 的文件描述符（4.6）。可执行文件不存在时（依赖没有安装）输出错误并以 1 退出。
- Backend 的环境变量（3.4）：复制 Framework 的环境变量；删除 `HF_TOKEN`、`HUGGING_FACE_HUB_TOKEN`；设置 `HF_HUB_OFFLINE=1`、`PYTHONUNBUFFERED=1`；`HF_HOME` 不为空时设置为该值。
- 内部端口：绑定 `("127.0.0.1", 0)` 取得一个空闲端口后关闭，再传给 Backend。端口在这段时间被占用时，Backend 启动失败，由 4.8 的流程报告。
- Ready 检测（4.5）：一个线程每 0.5 秒请求一次 `http://127.0.0.1:<内部端口><health_path>`，单次超时 2 秒。返回 200 时设置 Ready 标志。主线程看到 Ready 标志后调用 `service.start()`，并输出一行 `[llm-framework] Service 已就绪：API_Base_URL=<api_base_url>，模型名称=<MODEL_ID>`，其中 `api_base_url` 由 `format_api_base_url(HOST, PORT)` 得到（IPv6 地址加方括号，例如 `http://[::1]:8000/v1`）。两个 Backend 都在开始监听之前加载模型（vLLM 先初始化引擎；transformers serve 在 `ModelManager` 构造时加载固定模型），所以 `/health` 返回 200 时模型已加载。
- Backend 提前退出（4.8）：主线程发现 `Popen.poll()` 不为空时，输出退出状态（`returncode >= 0` 时为 `退出码 N`，小于 0 时为信号名称，例如 `SIGKILL`），然后按下面的停止流程结束剩余进程，以 1 退出。从发现退出到 Framework 退出不超过 `exit_deadline_s`。
- 停止流程（4.9 至 4.11），时间从收到信号（或发现 Backend 退出）时开始计算：
  1. Backend_Process 还在运行时，向它发送 SIGTERM（停止请求）。
  2. 每 0.1 秒检查 `live_descendants(本进程 PID)`，直到为空或到达 `stop_grace_s`。
  3. 仍有进程时，向全部剩余进程发送 SIGKILL。
  4. 继续等待它们结束，最长到 `exit_deadline_s`；同时回收僵尸进程。
  5. 停止 Service，退出。收到信号时退出码为 0。
- 信号处理：`SIGINT` 和 `SIGTERM` 的处理函数只记录信号编号和 `time.monotonic()`，不调用 `threading` 的锁，避免在处理函数中死锁。

### 8. Framework 入口（`llm_framework/app.py`、`llm_framework/__main__.py`）

```python
def main(env_file: Path = PROJECT_ROOT / ".env",
         timeouts: Timeouts = Timeouts(),
         registry: AdapterRegistry = DEFAULT_REGISTRY) -> int
```

`PROJECT_ROOT` 是 `llm_framework` 包所在的目录。`main` 的步骤：

1. 安装信号处理函数，调用 `set_child_subreaper()`。
2. `load_config(env_file, os.environ)`。失败时输出错误，返回 1（1.10、1.11、1.18）。
3. `redact.install(HF_TOKEN, 其他 7 个生效值)`，然后输出 `format_effective_config()` 的 8 行（1.14、1.15）。
4. `registry.get(BACKEND)`。失败时返回 1（3.3）。
5. `split_backend_args(BACKEND_ARGS)`。失败时返回 1（3.10）。
6. `Service(HOST, PORT, MODEL_ID)`。构造中按 `resolve_bind` 选地址族并绑定；`OSError` 或 `::` 不能双栈时输出 `HOST`、`PORT` 的值和原因，返回 1（4.7）。
7. 在线程中运行 `ensure_model(cfg)`，主线程每 0.1 秒检查信号。收到信号时刷新输出流，调用 `os._exit(0)`（下载线程可能正阻塞在网络或 Rust 代码中，不能等它结束）。下载失败时输出错误，返回 1。
8. `adapter.launch_spec(...)`，计算 `api_base_url = format_api_base_url(cfg.host, cfg.port_number)`，然后 `Supervisor(...).run(service, stop, cfg.model_id, api_base_url)`，返回它的退出码。

第 2 至 6 步不访问网络，所以 3.3、3.10、4.7 的错误一定出现在 Model_Downloader 访问 HF_Hub 之前。每一步之后检查信号标志，收到信号时返回 0。`__main__.py` 只有 `sys.exit(main())`。

### 9. Start_Script（`start.sh`，需求 5.1 至 5.10、8.1 至 8.7）

```bash
#!/usr/bin/env bash
set -u
cd "$(dirname "$0")"
VENV=.venv; STATE="$VENV/.llm-framework"; PY="$VENV/bin/python"
```

每一步开始时向 stdout 输出 `[start.sh] 第 N 步：<名称>`。失败时向 stderr 输出 `[start.sh] 第 N 步（<名称>）失败：<原因>`，以 1 退出，不执行后续步骤（5.7）。所有命令都不读取标准输入（5.2）。

| 步骤 | 名称 | 动作 | 失败条件和原因 |
|---|---|---|---|
| (1) | 检查 Env_File | `[ -f .env ]` | 文件不存在；原因中输出命令 `cp .env.example .env`（5.3） |
| (2) | 检查 Python 版本 | `command -v python3`；`python3 -c` 输出主次版本号 | 没有找到 `python3`，或版本不在 3.11 至 3.14；原因中输出支持范围和检测结果（5.4） |
| (3) | 准备 Project_Venv | `$STATE/venv-ready` 不存在时：`python3 -m venv --clear .venv`，然后创建 `$STATE/venv-ready` | `venv` 命令失败；其错误输出已显示在终端，原因中给出退出码 |
| (4) | 确定所选 Backend | `out=$("$PY" -m llm_framework.install_info)`；第 1 行为 `BACKEND`，其余为 Dependency_Spec | `install_info` 退出码不为 0；其错误输出（空值、未登记名称等）已显示在终端 |
| (5) | 安装依赖 | 比较 Install_Record 与本次的 `BACKEND` 和 Dependency_Spec（8.1）：都相同则复用、跳过安装（5.5）；否则按需求 8 安装（见下文"安装依赖（第 (5) 步）"），成功后原子写入 Install_Record（8.4） | 删除 Install_Record 失败（8.7）、pip 失败、或写 Install_Record 失败；其错误输出已显示在终端；不删除 `.venv`（5.10） |
| (6) | 启动 Framework | `exec "$PY" -m llm_framework` | —（之后的信号和退出码由 Framework 决定，5.8、5.9） |

- 第 (3) 步只在上一次创建没有完成时用 `--clear` 重新创建。安装依赖失败时不会走到这里，所以不会删除已安装的包（5.10）。

**安装依赖（第 (5) 步，需求 5.5、5.6、8）**：`out` 的第 1 行是 `BACKEND` 生效值，其余行是 Dependency_Spec。

1. 读取 Install_Record（`$STATE/install-record`）。存在时第 1 行是记录的 `BACKEND`，其余行是记录的 Dependency_Spec。
2. 比较（8.1）：记录存在，且记录的 `BACKEND` 等于本次 `BACKEND`，且两边 Dependency_Spec 作为集合相同（各自取第 2 行起、`sort -u` 后逐行相等）时 → 复用：不运行 pip、不联网，直接进入第 (6) 步（5.5）。
3. 否则按需求 8 安装（5.6）：
   1. 删除 Install_Record（8.5）。文件存在且 `rm` 失败时 → 不改动任何包，第 (5) 步失败并输出原因（8.7）。`start.sh` 没有 `set -e`，所以显式检查 `rm` 的退出码，而不是依赖脚本自动中止。
   2. 确认 Install_Record 已不存在后，运行 `"$PY" -m pip install --no-input <Dependency_Spec 各行>`（8.5：改动包之前记录必须已不存在）。不带 `--upgrade`，所以已满足约束的包被复用、不重新下载（8.3；核实见调研）。
   3. pip 失败时 → 第 (5) 步失败（5.7；保留 `.venv` 和已装的包，5.10），Install_Record 保持不存在（8.6）。
   4. pip 成功时，所选 Dependency_Spec 的直接和间接依赖都已安装且版本满足约束（8.2，理由见下）。原子写入 Install_Record：先写 `install-record.tmp`，再 `mv -f` 成 `install-record`（8.4）。`mv` 在同一目录内是原子替换，不会留下内容不完整的记录。写记录失败时第 (5) 步失败，此时没有完整记录（8.6）。
- 为什么 pip 成功就满足 8.2、而不用 `pip check`：pip 的解析器在 `pip install <Dependency_Spec>` 成功结束时，保证被请求的每个条目及其全部传递依赖都已安装、版本相互兼容（必要时回溯升降级）。这正是 8.2 第 (1)(2) 项的范围。这依赖 pip 2020 年起的回溯解析器；Python 3.11 至 3.14 自带的 pip（本机为 pip 24.0）都有它。`pip check` 检查整个 Project_Venv，切换 Backend 后另一个 Backend 留下、且不在所选闭包内的包可能让 `pip check` 报冲突，但 8.2 不要求这些包满足约束，所以本设计不用 `pip check`。所选闭包内的共享包若版本不符，pip 会在本次安装中改成满足所选闭包的版本。
- 5.6 "需求 8 第 2 条要求的包除外"的含义：`install_info` 只输出 `CORE_REQUIREMENTS` 加所选适配器的 `requirements`，从不输出另一个 Backend 的 `requirements`。如果所选 Backend 的依赖闭包里有一个包恰好也是另一个 Backend 的依赖，pip 仍会安装它（因为 8.2 要求它），这不算"安装其他 Backend 的依赖"。

### 10. 静态文件

**`.env.example`**（1.1 至 1.6）：

```dotenv
# Hugging Face 访问令牌（token）。下载需要申请访问权限的模型时填写，可以留空。
HF_TOKEN=
# Hugging Face 镜像地址，例如 https://hf-mirror.com。留空时使用 https://huggingface.co。
HF_ENDPOINT=
# 模型缓存目录（Hugging Face 的 HF_HOME）。留空时使用 Hugging Face 的默认缓存目录。
HF_HOME=
# 要下载和运行的 Hugging Face 模型仓库名称。必填。
MODEL_ID=Qwen/Qwen2.5-0.5B-Instruct
# 推理后端名称：vllm（需要 NVIDIA GPU）或 transformers。必填。
BACKEND=vllm
# 直接传给推理后端的额外命令行参数，例如 --max-model-len 4096。可以留空。
BACKEND_ARGS=
# Service 监听的网络地址。留空时使用 127.0.0.1。
HOST=127.0.0.1
# Service 监听的端口。留空时使用 8000。
PORT=8000
```

**`.gitignore`**（1.7）：`.env`、`.venv/`、`.venv-test/`、`__pycache__/`、`.pytest_cache/`、`.hypothesis/`。不写会匹配 `.env.example` 的模式（例如不写 `.env*`）。

**`pyproject.toml`**（7.1、7.8）：只有 `[tool.pytest.ini_options]`：`testpaths = ["tests"]`、`pythonpath = ["."]`、`markers = ["integration: 需要 NVIDIA GPU、网络和真实模型"]`、`addopts = "-m 'not integration'"`。`pytest -m integration` 中后出现的 `-m` 覆盖 `addopts` 中的 `-m`。

**`requirements-test.txt`**（6.8）：`pytest==9.2.0`、`hypothesis==6.170.13`、`openai==3.41.0`、`huggingface_hub==2.3.0`。

**README 大纲**（需求 6）：

| 章节 | 内容 | 需求 |
|---|---|---|
| 运行前提 | Linux x86_64；Python 3.11 至 3.14；vLLM 需要 NVIDIA GPU（适配器默认传 `--gpu-memory-utilization 0.7`，需启动时约 70% 显存空闲，可用 `BACKEND_ARGS` 调整）；transformers 可以用 CPU | 6.2 |
| 第一次使用 | 编号列表：`cp .env.example .env`；编辑 `.env`（没有 GPU 时把 `BACKEND` 改为 `transformers`，受限模型填写 `HF_TOKEN`）；`./start.sh`，Ready 时输出 API_Base_URL 和模型名称 | 6.3 |
| 配置项 | 8 个 Config_Item 的含义、是否必填、为空时的值或行为 | 6.4、7.7 |
| 调用示例 | `curl` 示例；`pip install openai`；Python 示例；两者都用 `http://127.0.0.1:8000/v1` 和 `Qwen/Qwen2.5-0.5B-Instruct`；说明配置不同时换成终端输出的地址和模型名称 | 6.5、6.11 |
| 切换 Backend | 修改 `BACKEND` 后重新运行 `./start.sh`；`BACKEND_ARGS` 要改为新 Backend 接受的参数或清空 | 6.6 |
| 增加新 Backend_Adapter | 编号列表：新建 `llm_framework/backends/<名称>_adapter.py` 并设置 `name`；在 `llm_framework/registry.py` 中登记；在同一个适配器文件中设置 `requirements`；设置 `BACKEND` 后运行 `./start.sh` | 6.7 |
| 测试 | `python3 -m venv .venv-test`、`source .venv-test/bin/activate`、`pip install -r requirements-test.txt`、`pytest`、`pytest -m integration`；说明前提；建议第一次运行 `pytest -m integration` 前先手动运行一次 `./start.sh` 完成依赖安装和模型下载（1800 秒时限含这两步） | 6.8 |
| 常见错误 | Env_File 不存在、401/403、端口被占用、显存不足的终端输出和处理步骤；显存不足可改小 `MODEL_ID`、用 `--max-model-len`，或用 `--gpu-memory-utilization` 覆盖默认值（`BACKEND_ARGS` 没有这个参数时 Framework 按 3.12 传入 `0.7`） | 6.9 |
| 安全与局域网访问 | Service 没有身份认证；`127.0.0.1` 或 `::1` 只允许本机访问；`0.0.0.0` 允许任何能通过 IPv4 连接该端口的机器调用，`::` 允许任何能通过 IPv4 或 IPv6 连接的机器调用；局域网用 `http://<本机局域网 IP>:<PORT>/v1`（IPv6 写成 `http://[<IP>]:<PORT>/v1`）；查看本机 IP 用 `hostname -I` | 6.10 |

## Data Models

### Config

| 字段 | 类型 | 说明 |
|---|---|---|
| `values` | `Mapping[str, str]` | 8 个 KEY 的生效值。`HOST`、`PORT` 为空时已换成默认值。其他为空的项是空字符串或只含空白的字符串 |
| `port_number` | `int`（属性） | `int(values["PORT"])` |

辅助属性：`hf_token`、`hf_endpoint`、`hf_home`、`model_id`、`backend`、`backend_args`、`host`。`host` 为空时是默认 `127.0.0.1`，不为空时是通过 1.19 校验的 IPv4 或 IPv6 字面量。1.14 的输出和错误信息使用 `values` 中的字符串；绑定端口和 API_Base_URL 使用 `port_number`。

### 下载计划

| 字段 | 类型 | 说明 |
|---|---|---|
| `revision` | `str` | `model_info().sha`，默认分支最新版本的 commit 哈希 |
| `files` | `list[str]` | Download_Set |
| `sizes` | `dict[str, int \| None]` | 来自 `siblings[].size` |

### Complete_Copy 记录

路径：`<Model_Cache>/models--<org>--<name>/llm-framework/complete/<revision>.json`

```json
{
  "format": 1,
  "repo_id": "Qwen/Qwen2.5-0.5B-Instruct",
  "revision": "7ae557604adf67be50417f59c2c2f167def9a775",
  "completed_at_ns": 1793270400000000000,
  "files": {"config.json": 659, "model.safetensors": 988097824}
}
```

`CompleteCopy`（`find_complete_copy` 的返回值）：`revision`、`snapshot_dir`、`completed_at_ns`。

### LaunchSpec 与 BackendAdapter

见 Components and Interfaces 第 3 节。`LaunchSpec` 是不可变数据类。适配器没有状态。

### Timeouts

| 字段 | 生产默认值 | 测试中的值（示例） |
|---|---|---|
| `stop_grace_s` | 20.0 | 1.0 |
| `exit_deadline_s` | 30.0 | 3.0 |

### Start_Script 状态记录

| 文件 | 写入时机 | 内容 | 用途 |
|---|---|---|---|
| `.venv/.llm-framework/venv-ready` | `python3 -m venv` 成功之后 | 空 | 5.2 第 (3) 步：不存在时重新创建 Project_Venv |
| `.venv/.llm-framework/install-record` | pip 安装成功且 8.2 满足后原子写入；安装开始前删除 | 第 1 行 `BACKEND` 生效值，其余行 Dependency_Spec（每行一个条目） | Install_Record。5.5、5.6、8.1、8.4、8.5：`BACKEND` 和 Dependency_Spec（按集合）都与记录相同时跳过安装 |

### Service 绑定计划（BindPlan，4.1、4.14、4.15）

`resolve_bind(HOST)` 的输出（HOST 已通过 1.19 校验）：

| HOST 例 | `family` | `v6only` | 行为 |
|---|---|---|---|
| `127.0.0.1` | `AF_INET` | — | 只监听该 IPv4 地址（4.1） |
| `0.0.0.0` | `AF_INET` | — | 全部 IPv4，只接受 IPv4（4.14） |
| `::1` | `AF_INET6` | `1` | 只监听该 IPv6 地址（4.1） |
| `::`（及 `0:0:0:0:0:0:0:0` 等） | `AF_INET6` | `0` | 全部 IPv6 和 IPv4，双栈（4.15） |

API_Base_URL 由 `format_api_base_url(HOST, PORT)` 得到：IPv6 加方括号（`http://[::1]:8000/v1`），IPv4 不加（`http://127.0.0.1:8000/v1`）。

### Service 的请求和回复

| 请求 | 回复 |
|---|---|
| `GET /v1/models` | 200，`{"object": "list", "data": [{"id": MODEL_ID, "object": "model", "created": 整数, "owned_by": "llm-framework"}]}` |
| `POST /v1/chat/completions`，`model` 等于 `MODEL_ID` | Backend 的状态码、`Content-Type` 和回复体 |
| `POST /v1/chat/completions`，`model` 不等于 `MODEL_ID` | 404；`error.message` 为 ``The model `<名称>` does not exist.``，`error.type` 为 `invalid_request_error`，`error.param` 为 `model`，`error.code` 为 `model_not_found` |
| 请求体不是 JSON 对象，或缺少字符串 `model` | 400，同样格式的错误 |
| 缺少 `Content-Length` | 411，同样格式的错误 |
| Backend 无法连接 | 502，同样格式的错误 |
| 其他路径 | 404，同样格式的错误 |

### Backend_Process 的环境变量

| 变量 | 值 | 原因 |
|---|---|---|
| `HF_HUB_OFFLINE` | `1` | 3.4：Backend 运行期间不访问 HF_Hub |
| `PYTHONUNBUFFERED` | `1` | 4.6：输出写到管道时也逐行出现 |
| `HF_HOME` | `HF_HOME` 不为空时的值 | Backend 的其他缓存与 Model_Cache 在同一个目录下 |
| `HF_TOKEN`、`HUGGING_FACE_HUB_TOKEN` | 删除 | 决定 7：Backend 不需要 token |
| 其他 | 继承 Framework 的值 | 例如 `CUDA_VISIBLE_DEVICES` |

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system-essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

属性只针对纯逻辑部分：Env_File 解析、生效值、输出格式、脱敏、Download_Set、错误分类、Complete_Copy 选择、登记表、参数拆分、代理的请求检查、HOST 校验、vllm 显存参数构造和 API_Base_URL 格式。进程、网络和文件下载的行为用示例测试和集成测试验证。Install_Record 的集合比较（8.1）在 `start.sh`（bash）中实现，用示例测试覆盖（见 Testing Strategy）。

### Property 1: Env_File 解析往返

*For any* 条目列表（KEY 匹配 `[A-Za-z0-9_]+`；值不含换行；不加引号的值两端没有空白且不以引号开头；加引号的值用一种它不含有的引号包住，两端可以有空白），把每个条目渲染为一行（KEY 和 `=` 两侧加任意空白），并在行之间插入任意空行、注释行和其他 KEY 的有效行：`parse_env_text` 返回的映射中，每个 KEY 的值等于该 KEY 最后一个条目的值（加引号时为引号之间的原文）；`resolve` 得到的 8 个生效值与去掉全部其他 KEY 行后的结果相同。

**Validates: Requirements 1.8, 1.16**

### Property 2: 无效行被拒绝且不输出内容

*For any* 有效的 Env_File 文本、任意一种无效行（没有 `=`；KEY 为空；KEY 含 `[A-Za-z0-9_]` 以外的字符；值以 `"` 或 `'` 开头但不符合引号规则）和任意行号 k，把含有一个随机 12 位标记的无效行插入为第 k 行：`load_config` 失败，错误信息含行号 k，并且 Config_Loader 的全部输出都不含这个标记。

**Validates: Requirements 1.18**

### Property 3: 生效值解析

*For any* Env_File 值映射和任意进程环境变量映射（KEY 取自 8 个 Config_Item 和其他名称；值可以缺失、为空字符串、只含空白或为任意文本；`PORT` 只取有效值或空值）：每个 Config_Item 的生效值，在环境变量中有该 KEY 时等于环境变量的值，否则等于 Env_File 的值；错误中列出的项恰好是 `MODEL_ID`、`BACKEND` 中缺失或去空白后为空的项；`HOST`、`PORT` 为空时生效值分别为 `127.0.0.1`、`8000`。

**Validates: Requirements 1.9, 1.10, 1.12, 1.13, 1.17**

### Property 4: PORT 校验

*For any* 去空白后不为空的字符串 p：`resolve` 接受 `PORT=p`，当且仅当 p 全部由 `0` 至 `9` 组成且 `1 <= int(p) <= 65535`；拒绝时错误信息包含 p。

**Validates: Requirements 1.11**

### Property 5: 生效配置输出

*For any* 通过校验的配置，`format_effective_config` 恰好返回 8 行；第 i 行以 `CONFIG_KEYS[i]` 加 `=` 开头；`HF_TOKEN` 以外的行在 `=` 之后是该项的生效值（`HOST`、`PORT` 为空时是默认值）；`HF_TOKEN` 不为空时该行为 `HF_TOKEN=***`，为空时为 `HF_TOKEN=`。

**Validates: Requirements 1.14**

### Property 6: token 脱敏

*For any* 长度不少于 20、只含英文字母、数字和下划线的 token T（包括有自重叠的 T）：
(a) 对任意文本和任意不含 T 的受保护值集合，`redact(text, T, protected)` 的结果不含 T；text 不含 T 时结果等于 text。
(b) 对任意含有 T 的受保护值 p，以及任意非空分隔串 f1、f2、f3（其中的字符既不在 `[A-Za-z0-9_]` 中，也不在 p 中），`redact(f1 + p + f2 + T + f3, T, [p])` 等于 `f1 + p + f2 + X + f3`；p 不等于 T 时 X 为 `***`，p 等于 T 时 X 为 T。

**Validates: Requirements 1.15**

### Property 7: Download_Set 选择规则

*For any* 文件路径列表 L（含子目录、各种扩展名、`*.index.json` 索引文件和重复项），`select_download_set(L)` 的结果集合等于：L 中全部非 Weight_File，加上 L 中扩展名等于 e 的全部 Weight_File；L 含扩展名为 `.safetensors` 的文件时 e 为 `.safetensors`，否则 e 为 `.bin`。

**Validates: Requirements 2.5, 2.6**

### Property 8: 按状态码分类，HTTP 错误不回退

*For any* HTTP 状态码 s（400 至 599）和任意 MODEL_ID，对状态码为 s 的 `HfHubHTTPError`：`classify_failure` 在 s 为 401 或 403 时返回 `AUTH`，s 为 404 时返回 `NOT_FOUND`，其他时返回 `OTHER`；`AUTH` 的信息含 MODEL_ID 和三条检查提示，`NOT_FOUND` 的信息含 MODEL_ID 并说明找不到模型仓库，`OTHER` 的信息含原始错误文字；三种结果的 `uses_complete_copy` 都为假。

**Validates: Requirements 2.8, 2.9, 2.12**

### Property 9: Complete_Copy 选择

*For any* Model_Cache 中的记录集合（repo_id 与 MODEL_ID 相同、只差大小写或完全不同；完成时间各不相同；每个文件存在、缺失或大小不对），`find_complete_copy(cache_dir, MODEL_ID)` 返回同时满足以下条件的记录中 `completed_at_ns` 最大的一条：repo_id 与 MODEL_ID 完全相同；记录中的每个文件都在对应 snapshot 目录中，并且大小与记录一致。没有这样的记录时返回空。

**Validates: Requirements 2.10, 2.15**

### Property 10: 登记表行为与字典模型一致

*For any* 登记操作序列（名称取自一个含大小写变体的小集合）和任意查询名称：每个名称第一次登记成功；之后的同名登记失败，错误含该名称，原适配器保留；`get(name)` 在名称完全相同的适配器已登记时返回第一次登记的适配器，否则抛出错误，错误含查询的名称和 `names()` 中的全部名称。

**Validates: Requirements 3.2, 3.3, 3.8, 3.11**

### Property 11: BACKEND_ARGS 往返

*For any* 由不含 NUL 的任意字符串组成的列表 L（L 可以为空，元素可以是空字符串），令 s 为 L 的每个元素经 `shlex.quote` 加引号后用一个空格连接的字符串：`split_backend_args(s)` 等于 L；并且对每个生产适配器，`launch_spec(..., backend_args=split_backend_args(s)).argv` 中紧跟模型路径的 `len(L)` 个元素等于 L。

**Validates: Requirements 3.5, 3.6**

### Property 12: 模型列表只含 MODEL_ID

*For any* MODEL_ID 字符串，`models_payload(MODEL_ID, created)` 经 JSON 编码再解码后，`object` 为 `list`，`data` 恰好有一个元素，该元素的 `id` 等于 MODEL_ID，`object` 为 `model`。

**Validates: Requirements 4.3**

### Property 13: 请求模型名检查

*For any* MODEL_ID、upstream_model、请求中的模型名 m 和请求中的其他任意 JSON 字段：m 等于 MODEL_ID 时，`prepare_chat_request` 返回的请求体解码后，除 `model` 等于 upstream_model 外，与原请求相同；m 不等于 MODEL_ID 时返回状态码 404 的错误，错误的 `message` 含 m。

**Validates: Requirements 4.12**

### Property 14: HOST 校验

*For any* 字符串 s，`is_valid_host(s)` 为真，当且仅当 s 不含 `%`，并且 s 是 1.19 定义的 IPv4 地址（用 `.` 分成正好 4 段，每段为 `0` 或无前导零、数值 0 至 255 的十进制数），或 `ipaddress.IPv6Address(s)` 能解析的 IPv6 字面量。特别地：`127.0.0.1`、`0.0.0.0`、`::1`、`::`、`0:0:0:0:0:0:0:0` 为真；带前导零的 IPv4（`010.0.0.1`）、段数不对的 IPv4（`127.0.0`）、主机名（`localhost`）、带区域标识的 IPv6（`fe80::1%eth0`）为假。

**Validates: Requirements 1.19**

### Property 15: vllm 默认显存参数与 BACKEND_ARGS 顺序

*For any* 不含 NUL 的字符串列表 L（作为 `backend_args`），令 `argv = VllmAdapter().launch_spec(model_dir, model_id, port, L).argv`：紧跟模型路径之后的一段恰好按原顺序包含 L 的全部元素（与 Property 11 一致）；并且——
(a) L 中没有等于 `--gpu-memory-utilization` 或以 `--gpu-memory-utilization=` 开头的元素时，`argv` 在模型路径与 L 段之间恰好多出相邻的 `--gpu-memory-utilization`、`0.7` 两个元素，且 `argv` 中等于 `--gpu-memory-utilization` 的元素只有这一处；
(b) L 中有这样的元素时，`argv` 不含额外的 `0.7` 默认参数，`argv` 中等于 `--gpu-memory-utilization` 或以 `--gpu-memory-utilization=` 开头的元素恰好是 L 中的那些。

**Validates: Requirements 3.12, 3.13**

### Property 16: API_Base_URL 格式

*For any* 通过 1.19 校验的 HOST 和 1 至 65535 的端口 PORT：HOST 是 IPv6 字面量（含 `:`）时，`format_api_base_url(HOST, PORT)` 等于 `http://[<HOST>]:<PORT>/v1`；否则等于 `http://<HOST>:<PORT>/v1`。

**Validates: Requirements 4.5**

## Error Handling

所有 Framework 消息以 `[llm-framework]` 开头。错误和警告写到 stderr，其他消息写到 stdout。Config_Loader 成功之后的全部输出经过脱敏包装流（1.15）。Config_Loader 自己的错误信息不含 `HF_TOKEN` 的值：1.18 不输出行内容，1.10 只输出名称，1.11 输出的是 `PORT` 的值。出错时退出码为 1；因 SIGINT 或 SIGTERM 结束时退出码为 0。

| 情况 | 发现位置 | 输出 | 结果 | 需求 |
|---|---|---|---|---|
| Env_File 中有无效行 | `parse_env_text` | 每个无效行的行号和原因类别，不含行内容 | 退出码 1 | 1.18 |
| Env_File 不是有效的 UTF-8 | `load_config` | 出错位置所在的行号 | 退出码 1 | 1.8 |
| `MODEL_ID` 或 `BACKEND` 为空 | `resolve` | 每一个为空的名称 | 退出码 1 | 1.10 |
| `PORT` 无效 | `resolve` | `PORT` 的值 | 退出码 1 | 1.11 |
| `HOST` 不是 IP 字面量 | `resolve`、`is_valid_host` | `HOST` 的值 | 退出码 1 | 1.19 |
| `BACKEND` 未登记 | `registry.get` | `BACKEND` 的值和全部已登记名称 | 退出码 1，不访问 HF_Hub | 3.3 |
| `BACKEND_ARGS` 不能拆分 | `split_backend_args` | `BACKEND_ARGS` 的值和原因（例如 `No closing quotation`） | 退出码 1，不访问 HF_Hub | 3.10 |
| 不能监听 `HOST:PORT`（端口被占用、本机没有该地址、`::` 不能双栈） | `Service.__init__` | `HOST`、`PORT` 的值和原因（`strerror`，或 "`::` 不能同时接受 IPv4 连接"） | 退出码 1，不访问 HF_Hub | 4.7、4.15 |
| HF_Hub 返回 401 或 403 | `classify_failure` | MODEL_ID 和三条检查提示 | 退出码 1，不使用 Complete_Copy | 2.8 |
| HF_Hub 返回 404 | `classify_failure` | 找不到模型仓库，MODEL_ID | 退出码 1，不使用 Complete_Copy | 2.9 |
| 无法连接，有 Complete_Copy | `classify_failure`、`find_complete_copy` | 警告：无法连接的地址，正在使用 Model_Cache 中已有的副本（含版本） | 继续启动 Backend | 2.10、2.15 |
| 无法连接，没有 Complete_Copy | 同上 | 无法连接的地址（`hub_address()`） | 退出码 1 | 2.11 |
| 其他下载错误（5xx、磁盘已满、没有写权限、MODEL_ID 格式无效、下载后文件不完整） | `classify_failure` | 错误原文（`类型名: 信息`） | 退出码 1，不使用 Complete_Copy | 2.12 |
| 下载中收到信号 | `app.main` 主线程 | 无 | 刷新输出后 `os._exit(0)`；已完成的文件保留 | 2.14、4.9 |
| 所选 Backend 的可执行文件不存在（直接运行 `python -m llm_framework` 而没有安装依赖） | `Supervisor` | 文件路径，提示运行 `./start.sh` 安装依赖 | 退出码 1 | — |
| Backend_Process 在收到信号前退出 | `Supervisor` | `退出码 N` 或信号名称 | 结束剩余后代进程，`exit_deadline_s` 内退出码 1 | 4.8、4.11 |
| 收到 SIGINT 或 SIGTERM | `Supervisor` | 停止的进度 | 按停止流程结束，退出码 0 | 4.9、4.10、4.11 |
| SIGKILL 之后到 `exit_deadline_s` 仍有进程（D 状态） | `Supervisor` | 警告：仍在运行的 PID | 退出码 0 | 发现的需求问题第 10 条 |
| 请求体不是 JSON 对象、缺少 `model` | Service | OpenAI 格式错误 | HTTP 400 | — |
| 请求的模型名不等于 MODEL_ID | Service | 含请求的模型名 | HTTP 404 | 4.12 |
| 缺少 `Content-Length` | Service | OpenAI 格式错误 | HTTP 411 | — |
| 无法连接 Backend | Service | OpenAI 格式错误 | HTTP 502 | — |
| 客户端在流式传输中断开 | Service | 无 | 关闭上游连接 | 4.13 |
| Start_Script 第 (1) 至 (5) 步失败 | `start.sh` | 步骤名称和原因 | 退出码 1，不执行后续步骤 | 5.3、5.4、5.7、5.10 |
| 删除 Install_Record 失败 | `start.sh` 第 (5) 步 | 失败原因，不改动任何包 | 退出码 1 | 8.7 |
| pip 失败或写 Install_Record 失败 | `start.sh` 第 (5) 步 | 失败原因 | 退出码 1，保留 `.venv`，不留下 Install_Record | 5.10、8.6 |

补充说明：

- 无法连接的判定：`model_info` 的 10 秒超时由 Framework 直接传入。文件下载阶段的超时和重试由 `huggingface_hub` 决定（元数据请求 10 秒，失败后再用 60 秒重试一次），所以这一阶段从断网到报错可能超过 10 秒。
- `huggingface_hub` 在 `HF_HUB_OFFLINE=1`（用户自己的环境变量）时抛出 `OfflineModeIsEnabled`。设计把它当作无法连接，回退到 Complete_Copy 并输出警告。
- 脱敏的边界：只处理经过 `sys.stdout`、`sys.stderr` 的输出。直接写文件描述符的 C 扩展输出不经过包装流；Framework 自身和 `huggingface_hub` 的 Python 代码不这样写。`hf_xet` 只拿到 Hub 发放的短期传输凭据，拿不到 `HF_TOKEN`。
- Service 不验证消息列表；格式错误的请求由 Backend 返回错误，Service 原样转发。

## Testing Strategy

### 方法

- 双重测试：属性测试检查纯逻辑在大量输入下成立；示例测试检查具体场景、错误条件和组件之间的连接；集成测试检查真实 Backend 和真实模型。
- PBT 适用，因为 Framework 的核心是解析器、选择规则、分类规则和往返转换。进程、网络和下载行为不适合 PBT，用示例测试。
- 属性测试库：`hypothesis==6.170.13`，不自己实现随机生成。每个 Correctness Property 用一个 hypothesis 测试实现，`@settings(max_examples=100)`（至少 100 次）。
- 每个属性测试前写注释：`# Feature: llm-execution-framework, Property <编号>: <属性标题>`。
- 每个测试的 docstring 写出它验证的全部验收标准编号，例如 `"""验证 1.10、1.17：MODEL_ID 只含空白时也算为空，否则用户会在下载阶段才看到含糊的错误。"""`（7.6；AGENTS.md 第 9 节要求说明行为为什么重要）。
- 示例测试只覆盖属性测试覆盖不到的情况，不重复检查纯函数。

### 测试文件

```
tests/
  __init__.py
  conftest.py                 # 环境净化、子进程收养、清理、网络守卫、公用 fixture
  support/
    __init__.py
    fake_hub.py               # HF_Hub 测试替身
    fake_backend.py           # Fake_Backend 适配器（name = "fake"）
    fake_backend_server.py    # Fake_Backend 启动的进程（只用标准库）
    run_framework.py          # 测试入口：登记 Fake_Backend，调用 app.main()
    project_copy.py           # 为 start.sh 测试构造临时项目副本
    wheels.py                 # 生成本地 dummy wheel
    site/sitecustomize.py     # start.sh 测试中登记 fake-a、fake-b、fake-c
  test_static_files.py        # 1.1 至 1.4、1.6、1.7、5.1、6.3、6.5、6.8、7.7、7.8
  test_config.py              # 1.8 至 1.14、1.16 至 1.19（Property 1 至 5、14）
  test_redact.py              # 1.15（Property 6，加端到端示例）
  test_download_set.py        # 2.5、2.6（Property 7）
  test_downloader.py          # 2.1 至 2.4、2.7 至 2.15（Property 8、9，加替身示例）
  test_registry.py            # 3.1 至 3.3、3.8、3.11（Property 10）
  test_backend_args.py        # 3.5、3.6、3.10、3.12、3.13（Property 11、15）
  test_adapters.py            # 3.4、3.9
  test_service.py             # 4.2 至 4.4、4.12 至 4.15（Property 12、13、16），resolve_bind 与 IPv6 绑定示例
  test_framework_e2e.py       # 7.4，以及 1.14、2.1、3.3、3.7、3.10、4.1、4.5 至 4.11 的端到端示例
  test_start_script.py        # 5.2 至 5.10、8.1 至 8.7
  test_meta.py                # 7.6：需求 1 至 5 和需求 8 的每条验收标准都出现在某个测试的 docstring 中
  test_integration.py         # @pytest.mark.integration：1.5、3.7、4.4、4.13、6.11、7.9、7.13
```

### 测试替身

**HF_Hub 替身（`fake_hub.py`，7.5）**：在测试进程的一个线程中运行的 `ThreadingHTTPServer`，监听 `127.0.0.1:<随机端口>`，测试把 `HF_ENDPOINT` 设为它的地址。

- 数据：`{repo_id: {"sha": 40 位十六进制, "files": {路径: 字节内容}}}`，可以在测试中途更换版本。
- 接口：`GET /api/models/{repo_id}`（返回 `id`、`sha`、`siblings[].rfilename`、`siblings[].size`）；`HEAD` 和 `GET /{repo_id}/resolve/{revision}/{path}`（返回 `X-Repo-Commit`、`ETag`、`Content-Length`；`GET` 支持 `Range: bytes=N-` 并返回 206）。只提供 `huggingface_hub` 2.3.0 下载普通文件时使用的接口，不提供 Xet 相关的响应头，所以库使用普通 HTTP 下载。
- 模式：全部请求返回指定状态码（401、403、404、500，可以在 `X-Error-Message` 中回显请求的 `authorization` 头，用于 1.15 的端到端测试）；某个文件返回错误（2.14）；接受连接但不响应（超时）。"连接被拒绝"使用一个已关闭的端口。
- 记录：每个请求的方法、路径和请求头，供 2.2、2.3、2.4、2.13、3.3、3.10、4.7 的断言使用。

**Fake_Backend（`fake_backend.py`、`fake_backend_server.py`，7.4）**：

- 适配器：`name = "fake"`，`requirements = ()`，`argv = [sys.executable, fake_backend_server.py, model_dir, *backend_args, "--port", port]`，`upstream_model = model_id`。
- 进程：标准库 HTTP 服务。`/health` 返回 200；`/v1/chat/completions` 返回固定回复 `fake-backend-reply` 的 ChatCompletion JSON，`stream` 为真时返回多个 SSE 数据块。启动时向 stdout 和 stderr 各写一行带时间戳的日志。
- 行为参数（通过 `BACKEND_ARGS` 传入，用 `parse_known_args` 解析，所以任意额外参数都不会使它失败）：`--ready-delay S`、`--exit-after S --exit-code N`、`--kill-self SIG`、`--ignore-sigterm`、`--spawn-child`、`--spawn-orphan`（双重 fork 加 `setsid`，脱离进程组）、`--no-done`（流末尾不发 `[DONE]`，模拟 transformers serve）、`--record PATH`（写入自己的 argv、部分环境变量、PID 和子进程 PID、变为健康的时间）。

**测试入口（`run_framework.py`）**：把项目根目录加入 `sys.path`，`DEFAULT_REGISTRY.register(FakeBackendAdapter())`，然后 `sys.exit(app.main(env_file=<参数>, timeouts=Timeouts(stop_grace_s=1.0, exit_deadline_s=3.0)))`。

**start.sh 测试的环境（`project_copy.py`、`site/`、`wheels.py`）**：

- 把 `start.sh`、`.env.example`、`llm_framework/` 复制到 `tmp_path`，写入测试用 `.env`。测试运行这个副本，所以不读写真实的 Env_File（7.10、7.11）。
- `PYTHONPATH` 依次为临时项目、`<仓库>/tests/support/site`、仓库根目录。临时项目在最前面，所以导入的 `llm_framework` 是副本；仓库根目录用于导入 `tests.support` 中的 Fake_Backend。`sitecustomize.py` 登记 `fake-a`（依赖 `dummy-a==1.0`）、`fake-b`（依赖 `dummy-b==1.0`）和 `fake-c`（依赖不存在的 `dummy-missing==1.0`），它们启动的进程与 Fake_Backend 相同。
- `PIP_NO_INDEX=1`、`PIP_FIND_LINKS=<本地 wheel 目录>`、`PIP_CACHE_DIR=<临时目录>`。`wheels.py` 用 `zipfile` 生成只含元数据的 dummy wheel，不需要网络和构建工具。
- 需要 `huggingface_hub` 的测试（第 (6) 步真正运行 Framework 时）先由 fixture 创建 `.venv`，在它的 `site-packages` 中写一个 `.pth` 文件指向测试环境的 `site-packages`，再写入 `venv-ready` 标记。这样 pip 认为 `huggingface_hub==2.3.0` 已满足（requirements-test.txt 固定了同一版本），不需要下载。这一点是"未核实的内容"第 5 条，实现时先验证。
- 由 `start.sh` 自己创建 `.venv` 的测试只检查第 (1) 至 (5) 步：离线时第 (5) 步会因缺少 `huggingface_hub` 而失败，这正好用于 5.7 和 5.10 的检查。

### 隔离（7.2、7.10、7.11、7.12）

- `conftest.py` 在被导入时（早于任何测试模块导入 `huggingface_hub`）删除 8 个 Config_Item 和全部 `HF_*`、`HUGGING_FACE_*` 环境变量，并把 `HF_HOME` 设为会话临时目录。
- 子进程的环境变量由一个公用函数从净化后的环境构造，总是显式设置全部 8 个 Config_Item，`HF_ENDPOINT` 总是指向替身或已关闭的端口。
- 端口总是绑定 `("127.0.0.1", 0)` 取得，从不使用 8000。IPv6 绑定测试用 `("::1", 0)` 或 `("::", 0)` 取得临时端口。
- Framework 测试通过 `run_framework.py` 的 `env_file` 参数使用临时 Env_File。
- 一个 autouse fixture 替换测试进程中的 `socket.socket.connect`、`connect_ex`，拒绝回环地址和 Unix socket 以外的目标，提前发现误用外网的测试。回环包括 IPv4 回环（`127.0.0.0/8`）和 IPv6 回环 `::1`，所以 IPv6 绑定测试经 `::1` 连接不被拦截。
- `conftest.py` 在会话开始时调用 `set_child_subreaper()`；每个启动子进程的 fixture 在结束时结束整个进程树；会话结束钩子结束剩余的后代进程，并在仍有存活进程时使会话失败（7.12）。
- 会话开始和结束时比较 `.env`、`.env.example` 的存在状态和 SHA-256，不一致时使会话失败（7.11）。

### 时间预算（7.3）

| 部分 | 预计耗时 |
|---|---|
| 16 个属性测试（各 100 例，纯函数；Property 9 在临时目录中写小文件） | 6 秒 |
| 下载测试（替身，超时测试用 0.5 秒） | 5 秒 |
| Framework 端到端测试（约 12 个子进程，每个 1 至 2 秒） | 15 秒 |
| start.sh 测试（约 5 次创建 venv，每次约 1.5 秒；pip 安装本地 wheel） | 15 秒 |
| 其他 | 5 秒 |
| 合计 | 约 45 秒 |

预算较紧。约束：等待一律用轮询和短超时，不用固定的长 `sleep`；替身服务器用 module 级 fixture；不使用生产的 20 秒和 30 秒。

### 覆盖矩阵（需求 1 至 5，7.6）

| 验收标准 | 测试文件 | 类型 |
|---|---|---|
| 1.1 至 1.4、1.6、1.7 | `test_static_files.py` | 示例 |
| 1.5 | `test_integration.py` | 集成 |
| 1.8、1.16 | `test_config.py` | Property 1 |
| 1.9、1.10、1.12、1.13、1.17 | `test_config.py` | Property 3；1.10 另有退出码示例 |
| 1.11 | `test_config.py` | Property 4 |
| 1.14 | `test_config.py`、`test_framework_e2e.py` | Property 5；输出早于第一个 HF_Hub 请求的示例 |
| 1.15 | `test_redact.py` | Property 6；替身回显 token 的端到端示例 |
| 1.18 | `test_config.py` | Property 2 |
| 1.19 | `test_config.py` | Property 14 |
| 2.1 | `test_framework_e2e.py`、`test_downloader.py` | 示例 |
| 2.2 至 2.4、2.7、2.11 至 2.14 | `test_downloader.py` | 示例 |
| 2.5、2.6 | `test_download_set.py` | Property 7 |
| 2.8、2.9 | `test_downloader.py` | Property 8；401、403、404 替身示例（有 Complete_Copy 时仍失败） |
| 2.10、2.15 | `test_downloader.py` | Property 9；连接被拒绝和超时的替身示例 |
| 3.1、3.8 | `test_registry.py`、`test_framework_e2e.py` | 示例 |
| 3.2、3.3、3.11 | `test_registry.py` | Property 10；3.3 另有"替身请求数为 0"的端到端示例 |
| 3.4、3.9 | `test_adapters.py`、`test_framework_e2e.py` | 示例 |
| 3.5、3.6 | `test_backend_args.py` | Property 11；`$HOME`、`*`、`$(date)` 到达进程的示例 |
| 3.7 | `test_framework_e2e.py`、`test_integration.py` | 两个 Fake 适配器的示例；集成 |
| 3.10 | `test_backend_args.py`、`test_framework_e2e.py` | 边界示例 |
| 3.12、3.13 | `test_backend_args.py` | Property 15；`--gpu-memory-utilization=0.5` 和下划线写法 `--gpu_memory_utilization` 的示例 |
| 4.1、4.5 至 4.11 | `test_framework_e2e.py` | 示例（缩短的时间参数；`Timeouts()` 默认值单独检查） |
| 4.2、4.4、4.13 | `test_service.py`、`test_integration.py` | `openai` 客户端示例；集成 |
| 4.3 | `test_service.py` | Property 12 |
| 4.5（API_Base_URL 格式） | `test_service.py` | Property 16 |
| 4.12 | `test_service.py` | Property 13；`openai` 客户端得到 `NotFoundError` 的示例 |
| 4.14、4.15 | `test_service.py` | `resolve_bind` 示例；绑定 `0.0.0.0`、`::1`、`::` 的示例（`::` 双栈用回环的 IPv4 和 IPv6 各连一次验证） |
| 5.1 | `test_static_files.py` | 示例 |
| 5.2 至 5.10 | `test_start_script.py` | 示例（5.4 为边界版本 3.10、3.11、3.14、3.15 和"没有 python3"）；5.5、5.6 用 Install_Record（见下"需求 8 的测试"） |
| 8.1 至 8.7 | `test_start_script.py` | 示例（见下"需求 8 的测试"） |

2.11 中 `HF_ENDPOINT` 为空的情况用 `hub_address()` 的单元测试覆盖，测试不访问 `https://huggingface.co`。

需求 7 的各条由测试结构本身、`conftest.py` 的会话检查和 `test_meta.py` 满足。需求 6 的 6.3、6.5、6.8、6.4 中的名称（7.7）用字符串检查；其余内容（6.1、6.2、6.4 的说明、6.6、6.7、6.9、6.10）人工评审。

### IPv6 测试前提

单元测试环境要有 IPv6 回环地址 `::1`（Linux 默认启用）。理由：验证 4.1（`::1` 只监听该地址）和 4.15（`::` 双栈接受 IPv4 和 IPv6）需要真正绑定并经回环连接；`::1` 是回环地址，不使用 `127.0.0.1` 以外的外部网络，符合 7.2 "无法访问 `127.0.0.1` 以外的网络地址" 的意图（指没有外部网络）。socket 守卫允许回环（含 `::1`）。1.19 的 HOST 校验和 `format_api_base_url` 是纯函数测试，不绑定 socket，任何环境都能运行。如果某台机器禁用了 IPv6，IPv6 绑定测试会失败而不是跳过（7.2 要求不跳过）；这台机器需要启用 IPv6 回环后再运行单元测试。绑定 `::` 的测试用临时端口、只经回环连接，不影响其他进程。

### 需求 8 的测试（`test_start_script.py`）

用 `project_copy.py` 的临时项目副本和本地 dummy wheel（`wheels.py`）运行 `start.sh`，不触网。所选适配器用 `site/` 中登记的 `fake-a`（依赖 `dummy-a==1.0`）、`fake-b`（依赖 `dummy-b==1.0`）等，Dependency_Spec 小且可控。

- 8.1（集合比较）：Install_Record 与本次的 Dependency_Spec 条目相同但顺序不同、或有重复条目时判为相同（复用、不跑 pip）；条目集合不同（例如把 `dummy-a==1.0` 改为 `dummy-a==2.0`，或改 `BACKEND`）时判为不同（重新安装）。
- 8.2（安装结果）：安装成功后，所选 Dependency_Spec 的条目和其依赖在 `.venv` 中可被 `importlib.metadata` 查到且版本满足约束；不用 `pip check`。
- 8.3（复用不下载）：第二次运行用 `PIP_NO_INDEX=1`，依赖已满足时安装步骤仍成功，证明没有联网下载。
- 8.4（原子写入）：安装成功后 `install-record` 存在，内容为 `BACKEND` 和 Dependency_Spec；临时文件 `install-record.tmp` 不残留。
- 8.5、8.7（先删除、删除失败）：安装开始前 `install-record` 已被删除（用一个会失败的包让安装中断，检查此时没有 `install-record`）；把 `install-record` 设为不可删除（父目录只读）时，第 (5) 步失败、不改动任何已装包。
- 8.6（失败不留记录）：安装失败（`fake-c` 依赖不存在的 `dummy-missing==1.0`）或在写记录前中断后，`install-record` 不存在；下一次运行无论 `BACKEND` 和 Dependency_Spec 是否与上次相同都重新安装。
- 5.5、5.6：`BACKEND` 和 Dependency_Spec 都与记录相同 → 复用（不跑 pip）；任一不同 → 重新安装。

### 集成测试（`pytest -m integration`）

- 前提：NVIDIA GPU，启动时至少约 70% 显存空闲（vllm 适配器默认传入 `--gpu-memory-utilization 0.7`，见需求 3.12 和发现的需求问题第 3 条），网络连接，项目根目录有 Env_File。建议先手动运行一次 `./start.sh` 完成依赖安装（发现的需求问题第 7 条）。
- `test_default_model_requirements`（1.5）：匿名调用 `model_info(Env_Example 的 MODEL_ID, token=False)`，检查 `gated` 为假、`private` 为假、`safetensors.total` 不超过 1,000,000,000。
- `test_both_backends`（7.9、7.13、3.7、4.4、4.13、6.11）：一个测试函数按顺序运行 `vllm` 和 `transformers`。每次：
  1. 环境变量为当前环境加 `BACKEND=<名称>`、`MODEL_ID` 和 `BACKEND_ARGS` 取 Env_Example 中的值；不修改 Env_File。
  2. 启动 `./start.sh`，读取输出，直到出现 Ready 行，从中取得 API_Base_URL。
  3. 用 `openai` 客户端发送与 README 示例相同的非流式请求，检查 `choices[0].message.content` 是非空字符串；再发送一次流式请求并读到结束。
  4. 向 start.sh 的 PID 发送 SIGTERM，等待退出，确认没有存活的后代进程，然后才开始下一次运行。
  5. 从启动到检查完成超过 1800 秒，或任何检查失败时：结束这次运行的全部进程，测试失败，不运行下一个 Backend。
- 两次运行使用 Env_File 中相同的 `HOST` 和 `PORT`，所以 API_Base_URL 相同（3.7）。
