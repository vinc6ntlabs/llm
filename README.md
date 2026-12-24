# llm-execution-framework

本项目是一个 Python LLM 执行框架（下文称 Framework）。Framework 从 `.env` 读取配置，从 Hugging Face Hub 自动下载模型和权重，启动你选择的推理后端（Backend），并在本机提供 OpenAI 兼容的 HTTP 接口。

第一版支持两个 Backend：`vllm`（vLLM）和 `transformers`（Hugging Face Transformers）。

## 运行前提

- 操作系统：Linux x86_64。不支持 Windows 和 macOS。
- Python：3.11 至 3.14（包括 3.11 和 3.14）。`start.sh` 使用 `PATH` 中的 `python3`。
- `vllm` 后端需要 NVIDIA GPU。启动时要有约 70% 的显存空闲：`BACKEND_ARGS` 中没有显存比例参数时，Framework 向 vLLM 传入 `--gpu-memory-utilization 0.7`。你可以用 `BACKEND_ARGS` 改变这个比例。显存比例参数的写法见"常见错误"中的"GPU 显存不足"。
- `transformers` 后端可以在没有 NVIDIA GPU 的机器上用 CPU 运行。
- 第一次运行时要能访问网络：`start.sh` 用 pip 安装依赖（`vllm` 后端要下载数 GB 的包），Framework 从 Hugging Face Hub 下载模型（默认模型约 1 GB）。

原生 llama.cpp / GGUF 可使用 `BACKEND=llama`；安装和参数见 [llama.cpp 后端](docs/spec/llama.md)。
原生 `stort0/muse`（Muse-Glimmer-1.5-30B NVFP4 + IQ3_S 混合量化、262K 上下文，需 RTX 50 系列 `sm_120` 16GB 显卡）可使用 `BACKEND=muse`；安装和参数见 [muse 后端](docs/spec/muse.md)。
原生 `jesdga95/basalt`（Muse-Glimmer-1.5-30B-Unbound STQ `3.00bpw / Attn3.50` + Pinned RAM 词嵌入卸载 + NVFP4 KV + DFlash-2 + 动态视觉 + 320K 上下文，需 RTX 50 系列 `sm_120` 16GB 显卡）可使用 `BACKEND=basalt`；安装和参数见 [basalt 后端](docs/spec/basalt.md)。

## 环境与依赖

本仓库按职责使用三个独立的 Python 虚拟环境（详见根目录 [`requirements.txt`](requirements.txt)）：

- **本地推理框架（`.venv/`）**：无需手动 `pip install`。运行 `./start.sh` 会自动创建 `.venv/`，并根据 `.env` 中的 `BACKEND` 安装 `huggingface_hub==2.3.0` 与所选后端依赖（`vllm` 或 `transformers`）；原生 `llama.cpp` 后端见 [`docs/spec/llama.md`](docs/spec/llama.md)。
- **统一 LLM 代理（`proxy/venv/`）**：依赖声明在 [`proxy/requirements.txt`](proxy/requirements.txt)（并被根目录 [`requirements.txt`](requirements.txt) 引用），在 `proxy/` 目录运行 `./install.sh` 自动安装并配置 `systemd --user` 服务，避免与本地 `vllm` 的 PyTorch/CUDA 依赖冲突。
- **测试套件（`.venv-test/`）**：依赖声明在 [`requirements-test.txt`](requirements-test.txt)，按下方「测试」一节安装。

## 模型配置模板

`configs/` 保存可复制的配置，所有 `HF_TOKEN` 均为空。所有可选模板必须遵循 [RFC-0001 模型配置命名规范](docs/spec/rfc-0001-model-naming.md)（`<推理服务>-<参数量>-<推测解码>`，例如 `llama-9b-no`、`llama-27b-mtp`、`basalt-30b-dflash2`）。运行时仍读取项目根目录的 `.env`。
切换模型前请备份当前 `.env`，再复制所需模板（或直接使用下方 `./model.sh`），例如：

```bash
cp configs/.env.llama-9b-no .env
```

- `configs/.env.llama-9b-no`：Qwen3.8-9B NVFP4（`llama.cpp`，无推测解码、保留图片和视频能力，须先按 [llama.cpp 安装步骤](docs/spec/llama.md) 准备原生程序与视觉投影；实测生成约 122 tokens/s，见 [完整实测与限制](docs/test/qwen-nvfp4-runtime.md)）。
- `configs/.env.llama-27b-mtp`：Qwen3.8-27B GSQ-RCO IQ3_XXS + MTP 推测解码 + 128K 上下文 / 128K `maxTokens` + `q8_0/q5_1` KV + `xhigh` 思考强度（`llama.cpp`）。
- `configs/.env.basalt-30b-dflash2`：Muse-Glimmer-1.5-30B-Unbound（Basalt STQ `3.00bpw / Attn3.50` + Pinned RAM 词嵌入卸载 + `--kv int8` + DFlash-2 + 动态视觉 + 256K 上下文 / 256K `maxTokens` + `xhigh` 思考强度），须先运行 `scripts/install_basalt.sh` 编译打补丁后的原生 `basalt` 后端，详见 [basalt 后端](docs/spec/basalt.md)。
- `configs/.env.muse-30b-dflash2`：Muse-Glimmer-1.5-30B（`stort0/muse` NVFP4 + IQ3_S 混合量化、262K 上下文 + DFlash-2），须先运行 `scripts/install_muse.sh`，详见 [muse 后端](docs/spec/muse.md)。
- 其他历史配置模板与 `.bak` 备份文件保留为参考，须按硬件条件选择。

在线搜索模型、查看已支持列表与当前配置参数、后台下载与一键切换请使用根目录 `./model.sh`（支持唯一关键字简写，如 `9b`、`27b`、`basalt`；完整命令与参数说明见 [模型管理 CLI 使用说明](docs/spec/model-cli.md)）：

```bash
./model.sh list                       # 列出所有已支持的本地/代理模型、上下文、最大输出、推测解码与缓存状态
./model.sh show                       # 查看当前激活配置（.env）的完整参数（上下文/最大单次输出/动态视觉视频/KV/采样/代理路由）
./model.sh show basalt                # 查看指定模型模板的完整配置参数
./model.sh search "muse glimmer 30b"  # 搜索 HF 模型，展示得分/权重大小/是否无审查/随机猜测头与下载命令
./model.sh download @1                # 按搜索结果编号自动生成 RFC-0001 模板并后台下载
./model.sh download basalt-30b-dflash2 # 后台静默下载已有模板（不中断当前服务，支持断点续传）
./model.sh delete muse-30b-dflash2 --dry-run # 预览/安全删除模型本地缓存与模板（支持 --cache-only / --config-only / -y）
./model.sh status                     # 查看下载落盘进度与服务状态
./model.sh switch llama-27b-mtp       # 保留私有 HF_TOKEN、停旧启新并自动刷新 proxy
./model.sh test                       # 测试当前运行模型的稳定性与性能（支持 --mode quick|standard|stress）
./model.sh use gemini-helium          # 不改本地服务，直接切换 proxy 路由到云端或 local-llm
./model.sh pi-bind                    # 一次性把 Pi 默认模型绑定到 proxy/default，后续切换无需改 Pi 配置
./model.sh completion --install       # 安装 Bash Tab 自动补全（补全子命令、模型名、选项与 @N）
```

## 第一次使用

1. 在项目根目录运行 `cp configs/.env.example .env`，把 `configs/.env.example` 拷贝为 `.env`。
2. 编辑 `.env`。没有 NVIDIA GPU 时，把 `BACKEND` 改为 `transformers`。`MODEL_ID` 指定的模型需要申请访问权限时，填写 `HF_TOKEN`。全部配置项见下面的"配置项"。
3. 在项目根目录运行 `./start.sh`。Backend 进入 Ready 状态（已加载模型，可以处理请求）时，终端输出 API_Base_URL 和模型名称，例如：

   ```text
   [llm-framework] Service 已就绪：API_Base_URL=http://127.0.0.1:8000/v1，模型名称=Qwen/Qwen2.5-0.5B-Instruct
   ```

`start.sh` 不要求你输入任何内容。它按顺序执行 6 个步骤，每个步骤开始时输出一行 `[start.sh] 第 N 步：<名称>`：

1. 检查 Env_File（`.env` 是否存在）。
2. 检查 Python 版本。
3. 准备 Project_Venv（项目根目录的 `.venv/`）。
4. 确定所选 Backend（按 `BACKEND` 的值）。
5. 安装依赖。`BACKEND` 和依赖声明都与上一次成功安装时相同，且 `pip check` 通过时，复用依赖，不访问网络。依赖损坏时重新安装并检查，通过后才写入安装记录。
6. 启动 Framework。Framework 下载模型，启动 Backend 和 Service。

第 1 至 5 步中任何一步失败时，`start.sh` 输出 `[start.sh] 第 N 步（<名称>）失败：<原因>`，以退出码 1 结束，不执行后续步骤。

### 项目运行环境

`start.sh` 在准备 `.venv` 后设置 `VIRTUAL_ENV`，并把 `.venv/bin` 放在 `PATH` 首位。
Framework、Backend 和它们启动的工具继承这些设置，不需要手动激活虚拟环境。
依赖安装完成后，如果 `.venv` 的 `site-packages/nvidia/cu13` 同时包含可执行的
`bin/nvcc` 和 `include/cuda_runtime.h`，脚本把 `CUDA_HOME`、`CUDA_PATH` 指向该目录，
并把其 `bin` 加入 `PATH`。这会覆盖外部 CUDA 路径，避免 FlashInfer 误用旧的系统编译器。
vLLM 的依赖声明固定安装配套的 CUDA 13.0 编译器、CRT 和 NVVM。
没有完整的项目 CUDA 工具链时，保留外部 CUDA 设置。脚本不安装或升级系统 CUDA、驱动，
也不修改 `LD_LIBRARY_PATH`。

## 停止 Framework

在项目根目录运行 `./stop.sh`。也可以在新终端用停止脚本的完整路径执行。脚本调用 Framework 的 `python3 -m llm_framework stop` 命令。该命令先停止本项目正在运行的 `start.sh` 和 Framework，并等待它清理后端进程并退出；若在等待上限内未退出，会自动升级发送 `SIGKILL`。随后，命令检查并清理残留的项目后端进程（如 `vllm`、`VLLM::EngineCore`、`transformers` 或后代进程）以及当前用户在本机运行的 `llama-server`（不限工作目录和可执行文件路径），超时同样升级 `SIGKILL`。Framework 主进程已退出时也可以执行此操作。停服无需 `.env` 或模型依赖。

没有运行实例时，脚本以退出码 0 结束。Framework 等待上限为 35 秒，后端残留和 `llama-server` 的 `SIGTERM` 等待上限为 10 秒，超时后升级 `SIGKILL` 并再等待 5 秒；若 `SIGKILL` 后仍有进程存活，则报告剩余 PID 并以退出码 1 结束。停止脚本需要支持 pidfd 的 Linux 内核（5.3 或更新版本）。

也可以在启动终端按 `Ctrl+C`。普通终端挂断并发送 `SIGHUP` 时，Framework 会运行同样的停止流程。用 `nohup` 启动的服务可以在终端关闭后继续运行，之后用 `./stop.sh` 停止。

Framework 先输出一行停止信息，然后停止 Backend_Process（Framework 启动的 Backend 进程）和它的全部子进程。按 `Ctrl+C` 时，停止信息是：

```text
[llm-framework] 收到 SIGINT，正在停止 Backend_Process。
```

发送 `SIGTERM` 时，这一行中的 `SIGINT` 是 `SIGTERM`。Framework 在收到信号后 30 秒内以退出码 0 结束。`start.sh` 结束后，你可以运行 `echo $?` 查看退出码。

`BACKEND` 为 `vllm` 时，终端中还可能出现以下内容：

- WARNING 级别的一行，其中有 `force killing remaining process EngineCore`。
- Python `resource_tracker` 关于泄漏的 semaphore 的警告。
- 用 SIGINT（`Ctrl+C`）停止时，有时还有 ERROR 级别的 `EngineDeadError` traceback。

这些内容是 Backend_Process 和它的子进程输出的，不是 Framework 的输出。Framework 输出停止信息并以退出码 0 结束时，这些内容不表示停止失败。

## 配置项

全部配置写在项目根目录的 `.env` 中，每行一个 `KEY=VALUE`。进程环境变量中有同名的 KEY 时（包括值为空字符串），Framework 使用环境变量的值。值去掉两端空白后是空字符串时，这个配置项"为空"。

| 配置项 | 含义 | 是否必填 | 为空时 |
|---|---|---|---|
| `HF_TOKEN` | Hugging Face 访问令牌（token），用于下载需要申请访问权限的模型。Framework 不输出它的值：终端中用 `***` 代替。 | 选填 | 以匿名方式访问 Hugging Face Hub，不使用本机上以其他方式保存的 token |
| `HF_ENDPOINT` | Hugging Face Hub 的镜像地址，例如 `https://hf-mirror.com`。 | 选填 | 使用 `https://huggingface.co` |
| `HF_HOME` | 模型缓存目录（Model_Cache 位于这个目录下）。路径中不能有 `@`（`transformers` 后端不支持）。 | 选填 | 使用 Hugging Face 的默认缓存目录（通常是 `~/.cache/huggingface`） |
| `MODEL_ID` | 要下载和运行的 Hugging Face 模型仓库名称，例如 `Qwen/Qwen2.5-0.5B-Instruct`。它也是 API 中的模型名称。 | 必填 | Framework 输出 `MODEL_ID 为空`，以非零退出码结束 |
| `BACKEND` | Backend 名称：`vllm` 或 `transformers`。区分大小写。 | 必填 | Framework 输出 `BACKEND 为空`，以非零退出码结束 |
| `BACKEND_ARGS` | 直接传给 Backend 的额外命令行参数，例如 `--max-model-len 4096`。按 POSIX shell 的引号和转义规则拆分，不展开变量、通配符和命令替换。 | 选填 | 不传额外参数（`vllm` 后端仍传入 `--gpu-memory-utilization 0.7`） |
| `HOST` | Service 监听的网络地址。必须是 IPv4 地址（例如 `127.0.0.1`、`0.0.0.0`）或 IPv6 地址（例如 `::1`、`::`）。不能是主机名（例如 `localhost`），也不能带区域标识（例如 `fe80::1%eth0`）。 | 选填 | 使用 `127.0.0.1` |
| `PORT` | Service 监听的端口，1 至 65535 的整数。 | 选填 | 使用 `8000` |

Framework 启动后先在终端输出全部配置项的生效值（每行一个 `KEY=VALUE`），然后才下载模型。

### DFlash 推测解码

vLLM 后端可通过 `BACKEND_ARGS` 中的 `--speculative-config` 启用 DFlash。
需要先下载与目标模型匹配的草稿权重，并为草稿预留显存。
GPT-OSS-20B 的参数、离线缓存准备和验证命令见 [DFlash 使用说明](docs/spec/dflash.md)。

### vLLM GGUF

通过 `BACKEND_ARGS=--model-weights <仓库内文件名.gguf>` 选择 GGUF 权重。
安装依赖包含官方 GGUF 插件；需另行准备本地 tokenizer/config。
支持范围、视觉参数和当前 NVFP4 文件的限制见 [vLLM GGUF 说明](docs/spec/vllm-gguf.md)。

## 调用示例

下面的示例使用 `configs/.env.example` 中的值：API_Base_URL 为 `http://127.0.0.1:8000/v1`，模型名称为 `Qwen/Qwen2.5-0.5B-Instruct`。如果你改了 `HOST`、`PORT` 或 `MODEL_ID`，请把示例中的地址和模型名称换成 Framework 在终端输出的 API_Base_URL 和模型名称（Ready 行中的值）。

用 `curl` 调用：

```bash
curl http://127.0.0.1:8000/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"model": "Qwen/Qwen2.5-0.5B-Instruct", "messages": [{"role": "user", "content": "你好，请用一句话介绍你自己。"}]}'
```

用 Python `openai` 客户端调用。先安装 `openai` 包：

```bash
pip install openai
```

```python
from openai import OpenAI

# Service 没有身份认证，api_key 可以是任意字符串。
client = OpenAI(base_url="http://127.0.0.1:8000/v1", api_key="unused")
reply = client.chat.completions.create(
    model="Qwen/Qwen2.5-0.5B-Instruct",
    messages=[{"role": "user", "content": "你好，请用一句话介绍你自己。"}],
)
print(reply.choices[0].message.content)
```

如果进程环境变量中设置了 `http_proxy`、`https_proxy`、`all_proxy`、`HTTP_PROXY`、`HTTPS_PROXY` 或 `ALL_PROXY`，上面的 `curl` 示例和 Python 示例可能把发往 Service 的请求发给代理。所以运行示例之前，要把 `127.0.0.1`、`::1` 和 `localhost` 加进 `no_proxy` 和 `NO_PROXY`。在运行示例的终端中运行以下命令。这两行命令保留 `no_proxy` 和 `NO_PROXY` 原有的值：

```bash
export no_proxy="${no_proxy:+$no_proxy,}127.0.0.1,::1,localhost"
export NO_PROXY="${NO_PROXY:+$NO_PROXY,}127.0.0.1,::1,localhost"
```

Service 提供以下接口：

- `GET /v1/models`：返回只有一个模型（名称等于 `MODEL_ID`）的模型列表。
- `POST /v1/chat/completions`：支持非流式和流式（`"stream": true`）。请求中的 `model` 必须等于 `MODEL_ID`，否则 Service 返回 404 错误。

## 切换 Backend

1. 把 `.env` 中 `BACKEND` 的值改为另一个已登记的名称（第一版为 `vllm` 或 `transformers`）。
2. `BACKEND_ARGS` 中的参数会直接传给 Backend。请把 `BACKEND_ARGS` 改为新 Backend 接受的参数，或者清空它。例如 `--max-model-len` 是 vLLM 的参数，`transformers serve` 不接受。
3. 重新运行 `./start.sh`。`start.sh` 在 `.venv/` 中安装新 Backend 的依赖，然后启动 Framework。`HOST` 和 `PORT` 不变时，API_Base_URL 也不变。

两个 Backend 的回复内容可以不同。另外，`transformers` 后端有以下差异：请求中有 `n`、`max_completion_tokens`、`stream_options`、`response_format`、`user` 等字段时返回错误；回复中的 `model` 字段是本地模型目录的路径。

## 增加新的 Backend_Adapter

Backend_Adapter 是适配层中对应一个 Backend 的适配器。增加一个新的 Backend 时，不需要修改 `start.sh`、`llm_framework/config.py` 和 `llm_framework/downloader.py`。

1. 实现新的 Backend_Adapter，并为它指定唯一名称。新建文件 `llm_framework/backends/<名称>_adapter.py`，参考 `llm_framework/backends/vllm_adapter.py` 写一个类：
   - 类属性 `name` 是唯一名称，例如 `name = "mybackend"`。
   - 方法 `launch_spec(model_dir, model_id, port, backend_args)` 返回 `llm_framework/backends/base.py` 中的 `LaunchSpec`：`argv` 是启动 Backend 的命令行；`upstream_model` 是转发请求时 `model` 字段使用的值；`health_path` 是 Backend 就绪时返回 200 的路径（默认 `/health`）。
   - Backend 只能监听 `127.0.0.1:<port>`，并提供 OpenAI 兼容的 `POST /v1/chat/completions`。它只从 `model_dir` 加载模型。
   - 这个文件只导入 Python 标准库，不导入 Backend 的包：`start.sh` 在安装依赖之前就要导入它。
2. 在 Adapter_Registry 中登记新的 Backend_Adapter。修改 `llm_framework/registry.py`，加入 `DEFAULT_REGISTRY.register(<新的类>())`。`tests/test_registry.py` 检查默认只登记了 `vllm` 和 `transformers`，所以也要修改这个测试。
3. 声明新 Backend 的依赖。在第 1 步的 `llm_framework/backends/<名称>_adapter.py` 中设置类属性 `requirements`，例如 `requirements = ("mybackend==1.2.3",)`。`BACKEND` 等于新名称时，`start.sh` 安装 `huggingface_hub==2.3.0` 和这些依赖。
4. 在 `.env` 中把 `BACKEND` 设为新名称，然后运行 `./start.sh`。

## 测试

在项目根目录运行以下命令，安装 Test_Suite 所需的依赖（包括 pytest）：

```bash
python3 -m venv .venv-test
source .venv-test/bin/activate
pip install -r requirements-test.txt
```

运行 Test_Suite（单元测试）：

```bash
pytest
```

运行 Test_Suite 不需要 NVIDIA GPU、网络连接和模型文件，也不读写 `.env`。运行 Test_Suite 的机器要满足以下前提，否则相关的测试失败（不会跳过）：

- 本机启用了 IPv6 回环地址 `::1`（Linux 默认启用）。测试只使用回环地址，其中一些测试使用 `::1`。
- `PATH` 中有 `curl` 命令。一个测试运行"调用示例"中的 `curl` 示例。

运行 Integration_Test（使用真实 Backend 和真实模型的测试）：

```bash
pytest -m integration
```

运行 Integration_Test 需要 NVIDIA GPU、网络连接和项目根目录的 `.env`。它通过 `start.sh` 先后以 `vllm` 和 `transformers` 启动 Framework，下载和加载真实模型。

建议在第一次运行 `pytest -m integration` 之前，先在项目根目录手动运行一次 `./start.sh`，等它完成依赖安装和模型下载（看到 Ready 行）后按 `Ctrl+C` 停止。原因：Integration_Test 要求每次运行在 1800 秒内完成，这个时限包括依赖安装和模型下载的时间。第一次安装 `vllm` 后端的依赖要下载数 GB 的包，网络慢时可能超过这个时限。

## 常见错误

### `.env` 不存在

终端输出：

```text
[start.sh] 第 1 步：检查 Env_File
[start.sh] 第 1 步（检查 Env_File）失败：没有找到 .env。请在项目根目录运行 cp configs/.env.example .env，编辑 .env 后重新运行 ./start.sh。
```

处理步骤：

1. 在项目根目录运行 `cp configs/.env.example .env`。
2. 编辑 `.env`。
3. 重新运行 `./start.sh`。

### Hugging Face Hub 返回 401 或 403

终端输出（`401` 也可能是 `403`）：

```text
[llm-framework] 下载失败：HF_Hub 拒绝访问模型 Qwen/Qwen2.5-0.5B-Instruct（HTTP 401）。请检查：
  1. HF_TOKEN 是否已填写且有效；
  2. HF_TOKEN 对应的账号是否已获得该模型的访问权限；
  3. MODEL_ID 是否拼写正确。
```

处理步骤：

1. 确认 `.env` 中的 `HF_TOKEN` 已填写且有效。
2. 如果模型需要申请访问权限，用 `HF_TOKEN` 所属的 Hugging Face 账号登录，在该模型的页面申请访问权限。
3. 获得批准后，重新运行 `./start.sh`。

### 端口被占用

终端输出（`8000` 是 `PORT` 的值）：

```text
[llm-framework] 无法监听：HOST=127.0.0.1，PORT=8000（原因：Address already in use）。
```

处理步骤（任选一种）：

- 把 `.env` 中的 `PORT` 改为没有被占用的端口，然后重新运行 `./start.sh`。
- 结束占用该端口的进程，然后重新运行 `./start.sh`。用 `ss -ltnp 'sport = :8000'` 查看占用 8000 端口的进程。

### GPU 显存不足

vLLM 启动时检查空闲显存。显存不足时，vLLM 在终端输出错误并退出，然后 Framework 输出 Backend 的退出状态。vLLM 的错误信息来自 vLLM 自身，不同版本的文字可能不同。下面是 vLLM 0.32.0 的两种常见输出（[vLLM 源代码](https://github.com/vllm-project/vllm/blob/v0.32.0/vllm/v1/worker/utils.py)），`<...>` 是会变化的内容：

```text
ValueError: Free memory on device <设备> (<空闲>/<总量> GiB) on startup is less than desired GPU memory utilization (0.7, <需要> GiB). Decrease GPU memory utilization or reduce GPU memory used by other processes.
torch.OutOfMemoryError: CUDA out of memory. <...>
[llm-framework] 错误：Backend_Process 已退出（退出码 <N>）。
```

第一行表示启动时的空闲显存少于"总显存 × 显存比例"。第二行表示加载模型或分配缓存时显存不够。

处理步骤（任选一种或组合使用）：

- 把 `MODEL_ID` 改为参数量更少的模型。
- 在 `BACKEND_ARGS` 中加入减少显存占用的参数，例如 vLLM 的 `--max-model-len 4096`。
- 在 `BACKEND_ARGS` 中用 `--gpu-memory-utilization` 调整 vLLM 使用的显存比例，例如 `BACKEND_ARGS=--gpu-memory-utilization 0.5`。第一行错误出现时，减小这个比例，或结束其他占用显存的进程（用 `nvidia-smi` 查看）。

`BACKEND_ARGS` 中没有显存比例参数时，Framework 向 vLLM 传入 `--gpu-memory-utilization 0.7`。显存比例参数指以下选项：

- `--gpu-memory-utilization` 和 `--device-memory-utilization`。vLLM 把这两个名称当作同一个选项。
- 把选项名中的 `-` 写成 `_` 的写法（开头的 `--` 除外），例如 `--gpu_memory_utilization`、`--device_memory-utilization`。

选项和值之间可以用空格或 `=` 分开，例如 `--gpu-memory-utilization 0.5` 或 `--gpu-memory-utilization=0.5`。

用 `--config` 文件设置显存比例不会生效。`--config` 不是显存比例参数，所以 Framework 仍传入 `0.7`。vLLM 把配置文件中的选项放在命令行参数之前，`0.7` 在后面，所以 `0.7` 生效。要使用其他显存比例，请在 `BACKEND_ARGS` 中写显存比例参数。

修改 `.env` 后，重新运行 `./start.sh`。

## 安全与局域网访问

- Service 没有身份认证。任何能连接到 Service 的程序都可以调用它。
- `HOST` 为 `127.0.0.1` 或 `::1` 时，只有本机可以访问 Service。`configs/.env.example` 的默认值是 `127.0.0.1`。
- `HOST` 设为 `0.0.0.0` 后，任何能通过 IPv4 网络连接到本机 `PORT` 端口的机器都可以不经认证调用 Service。
- `HOST` 设为 `::` 后，任何能通过 IPv4 或 IPv6 网络连接到本机 `PORT` 端口的机器都可以不经认证调用 Service。
- 只在你信任的网络中把 `HOST` 设为 `0.0.0.0` 或 `::`。

`HOST` 为 `0.0.0.0` 或 `::` 时，局域网内的其他机器用 `http://<本机局域网 IP>:<PORT>/v1` 访问 Service。`HOST` 为 `::` 并且使用本机的 IPv6 地址时，写成 `http://[<本机局域网 IP>]:<PORT>/v1`。

查看本机局域网 IP 的命令：

```bash
hostname -I
```

## 使用统计

Framework 关闭以下统计功能：

- vLLM 的使用统计。vLLM 默认向 `https://stats.vllm.ai` 发送使用统计。Framework 为 Backend_Process 设置 `VLLM_NO_USAGE_STATS=1` 和 `DO_NOT_TRACK=1`，关闭这个功能。启动 Framework 时，进程环境变量中这两个变量的值（例如没有设置、为空字符串或为 `0`）不改变这个设置。
- `huggingface_hub` 的统计功能。Framework 在访问 Hugging Face Hub 之前，在自己的进程中设置环境变量 `HF_HUB_DISABLE_TELEMETRY=1`，关闭这个功能。启动 Framework 时，进程环境变量中这个变量的值也不改变这个设置。Backend_Process 从 Framework 进程继承这个值。

## 附：统一多 LLM 代理（`proxy/`）

子目录 [`proxy/`](proxy/) 提供基于 LiteLLM Proxy 的本机统一网关（同时支持 OpenAI `/v1/chat/completions`、`/v1/responses` 与 Anthropic `/v1/messages`），通过 `proxy/config.yaml` 与 `proxy/providers/*.yaml` 配置文件接入本仓库本地模型及 Gemini、OpenAI、Anthropic、DeepSeek 等云端模型。

Claude Code、Pi 等 harness 只需一次性接入 `http://127.0.0.1:4000`，后续通过 `./proxy/switch.sh` 或编辑配置文件即可自由切换底层 LLM，无需再修改 harness 配置。完整的依赖安装（[`proxy/requirements.txt`](proxy/requirements.txt)）、环境配置、模型切换与卸载步骤见 [`proxy/README.md`](proxy/README.md)。
