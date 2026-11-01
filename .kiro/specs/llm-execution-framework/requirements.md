# Requirements Document

## Introduction

本功能用 Python 实现一个 LLM 执行框架（Framework）。Framework 从 `.env` 读取配置，自动从 Hugging Face Hub 下载模型和权重，通过适配层启动用户选择的推理后端，并对外提供 OpenAI 兼容的 HTTP 接口。用户第一次使用时，把 `.env.example` 拷贝为 `.env` 并填写配置，然后用一条命令启动。项目提供中文 README 和 pytest 单元测试。

### 假设（需要用户确认）

用户原始需求没有说明以下内容。本文档采用下列假设。用户可以修改其中任何一条。

1. 形态：Framework 是一个本地 HTTP 服务，提供 OpenAI 兼容接口。用户用 `curl` 或任意 OpenAI 兼容客户端调用。第一版不提供单独的 Python SDK，也不提供交互式对话命令。
2. 首批后端：vLLM 和 Hugging Face Transformers。两者使用相同的 Hugging Face 模型格式，同一个 `MODEL_ID` 可以在两者之间切换。Transformers 可以在 CPU 上运行。SGLang、llama.cpp 等后端以后通过适配层增加，不在第一版内。
3. 目标硬件：Linux x86_64。vLLM 后端需要 NVIDIA GPU。当前机器有一块 NVIDIA GeForce RTX 5070 Ti（16 GB 显存）。单元测试不需要 GPU、网络和真实模型。
4. 一键启动：项目根目录的 bash 脚本 `start.sh`。脚本依次检查 `.env`、检查 Python 版本、准备 Python 虚拟环境并安装所选后端的依赖、下载模型、启动服务。第一版不提供 Docker。
5. README 用简体中文书写。命令、配置项名称和代码用英文。
6. 支持的 Python 版本为 3.11 至 3.14。依据：PyPI 上 vLLM 0.32.0 声明 `>=3.11,<3.15`，transformers 5.21.0 声明 `>=3.11`。
7. 用户没有明确要求以下两个可选配置项：`HF_ENDPOINT`（Hugging Face 镜像地址）和 `BACKEND_ARGS`（传给后端的额外参数）。保留原因：国内网络环境下载模型常需要镜像；在 16 GB 显存上运行模型常需要调整后端参数（例如 vLLM 的 `--max-model-len`）。用户不需要时可以删除这两项。
8. OpenAI 兼容接口同时支持非流式和流式（`stream` 为 `true`）的 `POST /v1/chat/completions`（需求 4 第 13 条）。用户没有明确要求流式输出。不需要时可以删除需求 4 第 13 条。
9. vLLM 的默认显存比例为 `0.7`：`BACKEND` 为 `vllm`，并且 `BACKEND_ARGS` 中没有显存比例参数时，Framework 向 vLLM 传入 `--gpu-memory-utilization 0.7`（需求 3 第 12 条；哪些写法算显存比例参数见假设 12）。理由：vLLM 0.32.0 启动时要求空闲显存不少于"总显存 × 这个比例"，vLLM 自己的默认比例是 0.92。本机总显存约 15.92 GiB；调研时另有一个进程占用约 1.4 GiB，空闲显存约 13.93 GiB。vLLM 自身的 CUDA 上下文也计入已用显存，本文档按不超过 1 GiB 估计（没有在本机测量）。比例为 0.92 时需要约 14.65 GiB 空闲显存，无法启动；为 0.8 时需要约 12.74 GiB，扣除 CUDA 上下文后余量可能不到 0.2 GiB；为 0.7 时需要约 11.14 GiB，扣除 CUDA 上下文后仍有约 1.8 GiB 余量，其他进程的显存占用比调研时多约 1.8 GiB 时仍能启动。11.14 GiB 对默认模型足够：权重约 0.92 GiB，上下文长度为 32768 个 token 时一个序列的 KV cache 约 0.375 GiB。
10. `HOST` 必须是 IP 地址：IPv4 地址（例如 `127.0.0.1`、`0.0.0.0`、本机某个网卡的 IPv4 地址）或 IPv6 地址（例如 `::1`、`::`、本机某个网卡的 IPv6 地址）。`HOST` 不为空且不是 IP 地址时（例如主机名 `localhost`），Config_Loader 报错并结束（需求 1 第 19 条）。带区域标识的 IPv6 地址（例如 `fe80::1%eth0`）不算 IP 地址，所以 `HOST` 不能指定需要区域标识的 IPv6 链路本地地址。
11. `HOST` 为 `::` 时，Service 同时接受 IPv6 连接和 IPv4 连接（双栈，需求 4 第 15 条）。`HOST` 为 `0.0.0.0` 时，Service 只接受 IPv4 连接（需求 4 第 14 条）。
12. 需求 3 第 12、13 条按 vLLM 0.32.0 识别选项的规则判断 `BACKEND_ARGS` 中有没有显存比例参数。vLLM 的 `FlexibleArgumentParser.parse_args`（`vllm/utils/argparse_utils.py`）在解析之前，把以 `--` 开头的参数中第一个 `=` 之前的部分里的 `_` 换成 `-`（只换第一个 `.` 之前的 `_`），所以 `--gpu_memory_utilization`、`--gpu_memory-utilization` 和 `--gpu-memory-utilization` 是同一个选项。`EngineArgs.add_cli_args`（`vllm/engine/arg_utils.py`）为这个选项登记了两个名称：`--gpu-memory-utilization` 和 `--device-memory-utilization`。vLLM 还接受以下两种设置显存比例的方式。它们不是显存比例参数，不会关掉默认参数，Framework 仍按需求 3 第 12 条传入 `--gpu-memory-utilization 0.7`：
   - 选项名的缩写，例如 `--gpu-memory-util 0.5`。vLLM 没有关闭 argparse 的缩写功能（`allow_abbrev` 是默认值 `True`），所以接受没有歧义的缩写。用户的参数排在默认参数之后，vLLM 对同一个选项使用最后一次出现的值，所以用户的值生效。
   - 在 `BACKEND_ARGS` 中写 `--config <文件>`，并在这个 YAML 文件中设置显存比例。vLLM 把配置文件中的选项插到模型路径之后、其他全部命令行参数之前，也就是默认参数之前，所以默认的 `0.7` 生效，配置文件中的值不生效。要使用其他显存比例，用户要在 `BACKEND_ARGS` 中写显存比例参数。
13. Framework 关闭 vLLM 的使用统计（需求 3 第 14 条）。vLLM 0.32.0 默认在启动后向 `https://stats.vllm.ai` 发送一次使用统计，之后每 600 秒发送一次；`HF_HUB_OFFLINE=1` 不关闭它。理由：需求 3 第 4 条要求 Backend 只从本地文件加载模型、运行期间不访问 HF_Hub，意图是 Backend 离线运行；向统计服务发送数据与这个意图不一致。这与 Framework 已经设置的 `HF_HUB_DISABLE_TELEMETRY=1`（关闭 huggingface_hub 的统计功能，见需求 6 第 14 条）一致。

### 范围外

- Docker 镜像、Web 界面、同时运行多个模型、多机部署。
- Service 的身份认证。Service 默认只监听 `127.0.0.1`。
- 限制本机其他进程访问 Backend_Process 在 `127.0.0.1` 上的监听端口：远程机器不能访问这个端口，本机其他进程可以直接访问；需求 4 第 1 条只约束 Service 的监听地址。
- 卸载 Project_Venv 中已不在 Dependency_Spec 中的包（需求 8 只要求安装 Dependency_Spec 中的依赖，以及这些依赖直接或间接要求的包）。
- Windows 和 macOS。
- ModelScope 等其他模型源，以及 GGUF 格式的模型。
- 模型微调和量化。

### GitHub 调研结论

调研日期为 2026-10-29。许可证和维护情况来自 GitHub API。

| 项目 | 许可证 | 维护情况 | 与需求的匹配度 | fork 后的改动范围 |
|---|---|---|---|---|
| [xorbitsai/inference](https://github.com/xorbitsai/inference)（Xinference） | Apache-2.0 | 活跃（最后提交 2026-10-28） | 高：支持 transformers、vLLM、SGLang、llama.cpp 等后端，一条命令部署内置模型 | 大：包含分布式推理和大量内置模型定义；需要增加 `.env` 和一键启动，并删除大部分不需要的功能 |
| [bentoml/OpenLLM](https://github.com/bentoml/OpenLLM) | Apache-2.0 | 活跃（最后提交 2026-10-22） | 中：一条命令启动 OpenAI 兼容服务，用 `HF_TOKEN` 下载受限模型，后端为 vLLM | 大：依赖 `bentoml==1.4.23`，模型按 BentoML 的 Bento 格式定义，替换后端要修改这套机制 |
| [gpustack/gpustack](https://github.com/gpustack/gpustack) | Apache-2.0 | 活跃（最近推送 2026-10-28） | 中：可插拔推理引擎（vLLM、SGLang、TensorRT-LLM） | 很大：定位是多集群 GPU 管理平台 |
| [lm-sys/FastChat](https://github.com/lm-sys/FastChat) | Apache-2.0 | 停滞（最后提交 2025-06-02） | 中：HF、vLLM、SGLang worker 加 OpenAI 兼容服务 | 大：controller/worker 架构较重，适配的后端版本已过时 |
| [jdf-prog/LLM-Engines](https://github.com/jdf-prog/LLM-Engines) | MIT | 停滞（最后提交 2025-06-07） | 中：用统一的 Python 接口调用 vLLM、SGLang 和商用 API | 中：代码少，但没有 `.env`、一键启动和 Transformers 后端 |
| [oobabooga/textgen](https://github.com/oobabooga/textgen) | AGPL-3.0 | 最近推送 2026-08-17 | 低 | 不建议：AGPL-3.0 要求修改后的版本也按 AGPL-3.0 开源 |
| [daviden1013/llm-inference-engine](https://github.com/daviden1013/llm-inference-engine) | 无 | 最近推送 2026-09-22 | 中：统一接口，可切换后端 | 不可用：没有许可证，不能合法 fork 和修改 |
| [BerriAI/litellm](https://github.com/BerriAI/litellm) | MIT（`enterprise/` 目录除外） | 活跃 | 低：只代理已经在运行的服务，不启动推理后端，不下载权重 | 不适用 |

初步建议：不 fork，自己实现一个薄层。原因如下：

- 匹配度高的项目（Xinference、OpenLLM、GPUStack）体量大，包含很多本需求不需要的功能。fork 后要删除大部分代码，并长期维护一个与上游分叉的版本。
- 体量小的 LLM-Engines 和 FastChat 已经超过 16 个月没有提交。
- 部分项目的许可证不允许或限制修改后的使用（无许可证、AGPL-3.0）。

可以把成熟组件作为依赖复用，不需要 fork：[vLLM](https://github.com/vllm-project/vllm) 自带 OpenAI 兼容服务（`vllm serve`），Transformers 自带 [`transformers serve`](https://huggingface.co/docs/transformers/v5.5.1/serving)，`huggingface_hub` 提供模型下载。这样 Framework 只需要实现配置读取、模型下载、适配层和启动脚本。是否 fork 在设计阶段正式决定。

### 约束

- 如果设计阶段决定 fork 某个仓库，在用户的 GitHub 账号下创建 fork 之前，必须先得到用户确认。fork 后保留上游的许可证和版权声明。
- 工作区目前不是 git 仓库。按 AGENTS.md 分阶段提交之前，要先初始化 git 仓库。
- 遵守 AGENTS.md：简单优先，不增加未被要求的功能；测试保存为可重复运行的测试文件，每个测试说明被测行为为什么重要；每个阶段验证通过后再提交。

## Glossary

- **Framework**: 本项目实现的 Python LLM 执行框架，包括 Config_Loader、Model_Downloader、Adapter_Registry、全部 Backend_Adapter 和 Start_Script。
- **Env_Example**: 项目根目录的 `.env.example` 文件。Env_Example 是配置文件的示例，提交到代码仓库。
- **Env_File**: 项目根目录的 `.env` 文件。用户第一次使用时从 Env_Example 拷贝得到，保存真实配置（包括 `HF_TOKEN`）。
- **Config_Item**: Env_File 中的一个配置项，格式为 `KEY=VALUE`。
- **Config_Loader**: Framework 中读取并校验 Config_Item 的组件。
- **HF_Hub**: Hugging Face Hub 模型仓库服务，或 `HF_ENDPOINT` 指定的镜像服务。
- **Model_Cache**: 本机保存已下载模型文件的目录。`HF_HOME` 不为空时，Model_Cache 位于 `HF_HOME` 下；`HF_HOME` 为空时，Model_Cache 是 Hugging Face 的默认缓存目录。
- **Model_Downloader**: Framework 中从 HF_Hub 下载模型文件到 Model_Cache 的组件。
- **Weight_File**: 模型权重文件，即扩展名为 `.safetensors`、`.bin`、`.pth`、`.pt`、`.gguf`、`.h5`、`.msgpack` 或 `.onnx` 的文件。
- **Download_Set**: Model_Downloader 从模型仓库最新版本的文件列表中选出、要保存到 Model_Cache 的文件集合。选择规则见需求 2 第 5、6 条。
- **Complete_Copy**: Model_Cache 中某一个模型版本的副本，满足以下两个条件：Model_Downloader 此前下载该版本时成功结束；该版本 Download_Set 中的全部文件都完整保存在 Model_Cache 中。用其他工具下载到 Model_Cache 的文件不算 Complete_Copy。
- **Backend**: 推理后端（推理框架），例如 vLLM、Hugging Face Transformers。
- **Backend_Adapter**: 适配层中对应一个 Backend 的适配器。每个 Backend_Adapter 有一个唯一名称，例如 `vllm`、`transformers`。
- **Backend_Process**: Backend_Adapter 为运行 Backend 而启动的进程。Backend_Process 的子进程指 Backend_Process 直接或间接创建的全部进程。
- **Adapter_Registry**: 按名称查找 Backend_Adapter 的登记表。
- **Fake_Backend**: 只用于测试的 Backend_Adapter。Fake_Backend 返回固定的回复，不需要 GPU、网络和模型文件。
- **Service**: Framework 启动后在 API_Base_URL 提供 OpenAI 兼容 HTTP 接口的服务。
- **API_Base_URL**: Service 的接口地址。`HOST` 是 IPv4 地址时，格式为 `http://<HOST>:<PORT>/v1`（例如 `http://127.0.0.1:8000/v1`）；`HOST` 是 IPv6 地址时，格式为 `http://[<HOST>]:<PORT>/v1`（例如 `http://[::1]:8000/v1`）。
- **Ready**: Backend 已加载模型、Service 可以处理请求的状态。
- **Start_Script**: 项目根目录的一键启动脚本 `start.sh`。
- **Project_Venv**: Start_Script 创建和复用的 Python 虚拟环境。
- **Dependency_Spec**: Framework 为一个 Backend 声明的全部依赖条目，包括 Framework 自身的依赖和该 Backend 的依赖，不包括其他 Backend 的依赖。每个条目是一个 Python 包的名称加版本约束，例如 `vllm==0.32.0`。Dependency_Spec 保存在项目的代码仓库中，升级 Framework 时可能改变。
- **Install_Record**: Start_Script 保存在当前 Project_Venv 中的安装记录，内容是最近一次成功完成的安装依赖步骤（需求 5 第 2 条第 (5) 步）所用的 `BACKEND` 生效值和所选 Backend 的 Dependency_Spec。Start_Script 按需求 5 第 6 条安装依赖时，在改变 Project_Venv 中的任何包之前删除 Install_Record，并且只在这次安装成功完成后创建新的 Install_Record（需求 8 第 4 至 6 条）。所以，从安装依赖开始（Install_Record 已被删除）到安装成功完成之前，Install_Record 不存在。按需求 8 第 5 条删除 Install_Record 之后，如果安装失败或被中断，Install_Record 一直不存在，直到之后某一次安装成功完成。Install_Record 只属于保存它的 Project_Venv：Project_Venv 被删除或重新创建后，Install_Record 不存在。
- **README**: 项目根目录的 `README.md` 文件。
- **Test_Suite**: 保存在项目根目录 `tests/` 目录中、用 pytest 运行的测试集合。
- **Integration_Test**: Test_Suite 中使用真实 Backend 和真实模型的测试。

## Requirements

### Requirement 1: 配置文件

**User Story:** 作为使用者，我想把全部配置（包括 Hugging Face 的 API token）写在一个 `.env` 文件中，以便不修改代码就能运行和调整 Framework。

#### Acceptance Criteria

1. THE Framework SHALL 在项目根目录提供 Env_Example。
2. THE Env_Example SHALL 恰好包含以下 8 个 Config_Item，每个 Config_Item 写成一行 `KEY=VALUE`，并且只出现一次：`HF_TOKEN`、`HF_ENDPOINT`、`HF_HOME`、`MODEL_ID`、`BACKEND`、`BACKEND_ARGS`、`HOST`、`PORT`。
3. THE Env_Example SHALL 在每个 Config_Item 所在行的上一行提供一行注释，该注释行以 `#` 开头，并用简体中文说明该 Config_Item 的用途。
4. THE Env_Example SHALL 把 `HF_TOKEN`、`HF_ENDPOINT`、`HF_HOME` 和 `BACKEND_ARGS` 写成 `KEY=` 的形式，等号后没有任何字符。
5. THE Env_Example SHALL 把 `MODEL_ID` 的值设为同时满足以下条件的模型：`HF_TOKEN` 为空时可以从 HF_Hub 下载该模型的全部文件；HF_Hub 模型页面显示的参数量不超过 1,000,000,000；`BACKEND` 为 `vllm` 或 `transformers` 时，Service 都能用该模型对 `POST /v1/chat/completions` 请求返回 `choices[0].message.content` 为非空字符串的回复。
6. THE Env_Example SHALL 把 `BACKEND`、`HOST` 和 `PORT` 的值分别设为 `vllm`、`127.0.0.1` 和 `8000`。
7. THE Framework SHALL 在项目根目录的 `.gitignore` 中列出 `.env`，使 git 忽略 Env_File，并且不忽略 Env_Example。
8. WHEN Framework 启动, THE Config_Loader SHALL 按 UTF-8 编码读取项目根目录的 Env_File，并按以下规则得到 Config_Item：跳过空行（只包含空白字符的行）和注释行（第一个非空白字符是 `#` 的行）；把其他每一行在第一个 `=` 处分成 KEY 和值，KEY 和值都去掉两端的空白；如果值以 `"` 或 `'` 开头、以同一种引号结尾，并且中间没有这种引号，就去掉两端的这对引号；同一个 KEY 出现多次时，使用最后一次出现的值。
9. IF 进程环境变量中有某个 Config_Item 的 KEY（包括值为空字符串的情况）, THEN THE Config_Loader SHALL 使用进程环境变量中的值，不使用 Env_File 中同一个 KEY 的值。
10. IF `MODEL_ID` 或 `BACKEND` 为空, THEN THE Config_Loader SHALL 以非零退出码结束，并输出每一个为空的 Config_Item 的名称。
11. IF `PORT` 不为空，并且 `PORT` 的值不是只由数字 `0` 至 `9` 组成、数值在 1 至 65535 之间（包括 1 和 65535）的整数, THEN THE Config_Loader SHALL 以非零退出码结束，并输出 `PORT` 的无效值。
12. IF `HOST` 为空, THEN THE Config_Loader SHALL 使用 `127.0.0.1` 作为 `HOST` 的值。
13. IF `PORT` 为空, THEN THE Config_Loader SHALL 使用 `8000` 作为 `PORT` 的值。
14. WHEN Config_Loader 读取并校验 Config_Item 且没有发现错误, THE Framework SHALL 在 Model_Downloader 开始下载之前，按 `KEY=VALUE` 格式在终端为 Env_Example 列出的每个 Config_Item 输出一行生效值（生效值是按第 9 条得到的值；`HOST` 或 `PORT` 为空时，生效值是第 12、13 条的默认值）；`HF_TOKEN` 不为空时用 `***` 代替它的值，为空时输出空值。
15. FOR ALL 长度不少于 20 个字符、只由英文字母、数字和下划线组成的 `HF_TOKEN` 值 T, THE Framework SHALL 在自身写到标准输出和标准错误的全部内容中按以下规则处理 T 的每一处出现：T 位于其他 Config_Item 的生效值之内、并随该生效值一起输出时，这一处原样输出；T 在其他任何位置的出现都要排除。Framework 自身写到标准输出和标准错误的内容包括第 14 条的输出、错误信息、警告和下载进度，不包括 Backend_Process 和它的子进程产生的日志输出。
16. THE Config_Loader SHALL 读取 Env_Example 中列出的每一个 Config_Item，并且只读取这些 Config_Item；KEY 区分大小写；Env_File 中的其他 KEY 不改变任何 Config_Item 的生效值，也不让 Config_Loader 报错。
17. THE Config_Loader SHALL 在以下任一情况下把一个 Config_Item 视为为空：进程环境变量和 Env_File 中都没有这个 KEY；Config_Loader 读到的值去掉两端的空白后是空字符串。
18. IF Env_File 中某一行不是空行或注释行，并且没有 `=`、KEY 为空、KEY 包含英文字母、数字和下划线以外的字符，或者值以 `"` 或 `'` 开头但不符合第 8 条的引号规则, THEN THE Config_Loader SHALL 以非零退出码结束，输出该行的行号（第一行为 1），并且不输出该行的内容。
19. IF `HOST` 不为空，并且 `HOST` 的值既不是 IPv4 地址，也不是 IPv6 地址, THEN THE Config_Loader SHALL 以非零退出码结束，并输出 `HOST` 的值。IPv4 地址指用 `.` 分隔的 4 个十进制数，每个数在 0 至 255 之间，并且不以 `0` 开头（`0` 本身除外），例如 `127.0.0.1`、`0.0.0.0`；IPv6 地址指 RFC 4291 第 2.2 节规定的文本格式，不带区域标识（例如 `%eth0`），例如 `::1`、`::`。

### Requirement 2: 自动下载模型和权重

**User Story:** 作为使用者，我想在启动时自动下载 `MODEL_ID` 指定的模型和权重，以便不用手动下载模型文件。

#### Acceptance Criteria

1. WHEN Config_Loader 完成 Config_Item 校验、Adapter_Registry 选定 Backend_Adapter、`BACKEND_ARGS` 为空或已按需求 3 第 5 条成功拆分，且 Framework 确认可以在 `HOST` 指定的网络地址上监听 `PORT` 指定的端口, THE Model_Downloader SHALL 在 Backend 启动之前，把 Download_Set 中的文件从 HF_Hub 下载到 Model_Cache。Download_Set 取自 HF_Hub 上 `MODEL_ID` 对应的模型仓库默认分支的最新版本（下文称"最新版本"）。
2. THE Model_Downloader SHALL 只下载 Download_Set 中 Model_Cache 缺少的文件。缺少的文件是指：Model_Cache 中没有该文件；Model_Cache 中只有该文件下载中断后留下的不完整部分；或 Model_Cache 中该文件的内容与最新版本中的内容不同。
3. IF `HF_TOKEN` 不为空, THEN THE Model_Downloader SHALL 在发往 HF_Hub（包括 `HF_ENDPOINT` 指定的镜像服务）的每一个请求中用 `HF_TOKEN` 认证。
4. IF `HF_ENDPOINT` 不为空, THEN THE Model_Downloader SHALL 用 `HF_ENDPOINT` 指定的地址代替 Hugging Face Hub 的默认地址，从该地址获取模型仓库的文件列表，并从该地址下载 Download_Set 中的文件。
5. FOR ALL 模型仓库文件列表 L, THE Model_Downloader SHALL 只把 L 中一种扩展名的 Weight_File 放入 Download_Set，并放入 L 中这种扩展名的全部 Weight_File。L 包含扩展名为 `.safetensors` 的 Weight_File 时，这种扩展名是 `.safetensors`；否则，这种扩展名是 `.bin`。
6. FOR ALL 模型仓库文件列表 L, THE Model_Downloader SHALL 把 L 中每一个不是 Weight_File 的文件放入 Download_Set，并且 Download_Set 中的每一个文件都在 L 中。
7. WHILE Model_Downloader 正在下载文件, THE Model_Downloader SHALL 在终端显示下载进度。下载进度包括已下载的数据量和要下载的总数据量。
8. IF HF_Hub 返回 HTTP 401 或 403, THEN THE Model_Downloader SHALL 以非零退出码结束（即使 Model_Cache 中有 Complete_Copy），并输出一条错误信息。错误信息包含 `MODEL_ID` 的值，并提示用户检查以下内容：`HF_TOKEN` 是否已填写且有效；`HF_TOKEN` 对应的账号是否已获得该模型的访问权限；`MODEL_ID` 是否拼写正确。
9. IF HF_Hub 返回 HTTP 404, THEN THE Model_Downloader SHALL 以非零退出码结束（即使 Model_Cache 中有 Complete_Copy），并输出一条错误信息。错误信息说明 HF_Hub 上找不到 `MODEL_ID` 对应的模型仓库，并包含 `MODEL_ID` 的值。
10. IF HF_Hub 无法连接（Model_Downloader 的请求没有得到 HF_Hub 的 HTTP 响应，包括域名解析失败、连接被拒绝或被重置、等待 10 秒仍没有收到响应），且 Model_Cache 中有 `MODEL_ID` 对应模型的 Complete_Copy, THEN THE Model_Downloader SHALL 使用最近一次下载完成的 Complete_Copy，并在终端输出一条警告。警告包含无法连接的 HF_Hub 地址，并说明 Framework 使用 Model_Cache 中已有的副本。
11. IF HF_Hub 无法连接（判定方法同第 10 条），且 Model_Cache 中没有 `MODEL_ID` 对应模型的 Complete_Copy, THEN THE Model_Downloader SHALL 以非零退出码结束，并输出无法连接的 HF_Hub 地址。`HF_ENDPOINT` 不为空时，这个地址是 `HF_ENDPOINT` 的值；`HF_ENDPOINT` 为空时，这个地址是 Hugging Face Hub 的默认地址。
12. IF 下载因第 8 至第 11 条以外的原因失败（例如磁盘空间不足、Model_Cache 没有写权限、HF_Hub 返回第 8、9 条以外的错误状态码）, THEN THE Model_Downloader SHALL 以非零退出码结束（即使 Model_Cache 中有 Complete_Copy），并输出导致失败的错误信息原文。
13. IF `HF_TOKEN` 为空, THEN THE Model_Downloader SHALL 以匿名方式访问 HF_Hub，并且不使用本机上以其他方式保存的 Hugging Face token。
14. IF 下载失败或被中断, THEN THE Model_Downloader SHALL 在 Model_Cache 中保留已经完整下载的文件。
15. IF HF_Hub 无法连接（判定方法同第 10 条）, THEN THE Model_Downloader SHALL 只把同时满足以下两个条件的副本当作第 10 条和第 11 条中 `MODEL_ID` 对应模型的 Complete_Copy：(1) 该副本对应的模型仓库名称与 `MODEL_ID` 的值完全相同（区分大小写）；(2) Model_Downloader 检查该副本时，该副本仍然满足 Glossary 中 Complete_Copy 的定义，即该副本对应版本的 Download_Set 中的每一个文件都还在 Model_Cache 中。没有副本同时满足这两个条件时，Model_Downloader 视为 Model_Cache 中没有 `MODEL_ID` 对应模型的 Complete_Copy，并按第 11 条处理。

### Requirement 3: 推理后端适配层

**User Story:** 作为使用者，我想只修改 `BACKEND` 就能更换推理后端，以便不修改代码就能在 vLLM 和其他推理框架之间切换。

#### Acceptance Criteria

1. THE Framework SHALL 在 Adapter_Registry 中只预先登记两个 Backend_Adapter（不包括 Fake_Backend）：名称为 `vllm` 的 Backend_Adapter 启动 vLLM，名称为 `transformers` 的 Backend_Adapter 启动 Hugging Face Transformers。
2. WHEN Framework 启动, THE Adapter_Registry SHALL 选择名称与 `BACKEND` 的值完全相同（区分大小写）的 Backend_Adapter。
3. IF `BACKEND` 的值与所有已登记的 Backend_Adapter 名称都不完全相同, THEN THE Framework SHALL 在 Model_Downloader 访问 HF_Hub 之前以非零退出码结束，并输出 `BACKEND` 的值和全部已登记的 Backend_Adapter 名称。
4. WHEN Model_Downloader 成功完成（包括按需求 2 第 10 条改用 Complete_Copy 的情况）, THE Backend_Adapter SHALL 启动 Backend，并让 Backend 只从 Model_Cache 中的本地文件加载模型，在运行期间不访问 HF_Hub。
5. WHEN `BACKEND_ARGS` 不为空, THE Backend_Adapter SHALL 按 POSIX shell 的引号和转义规则把 `BACKEND_ARGS` 拆分为参数，并按原顺序把这些参数作为命令行参数传给 Backend 进程；拆分时不展开变量（例如 `$HOME`）、通配符（例如 `*`）和命令替换（例如 `$(date)`）。
6. FOR ALL 参数列表 L（L 可以为空；元素是不含 NUL 字符的任意字符串，可以是空字符串）, THE Backend_Adapter SHALL 在 `BACKEND_ARGS` 等于"把 L 的每个元素按 POSIX shell 引号规则加引号、再用一个空格连接"得到的字符串时，把与 L 元素相同、顺序相同的参数列表传给 Backend 进程（往返属性）。
7. WHILE `BACKEND_ARGS` 为空，且当前机器满足修改前后两个 Backend 的硬件要求（vLLM 需要 NVIDIA GPU）, WHEN 用户只把 `BACKEND` 的值改为另一个已登记的 Backend_Adapter 名称并重新运行 Start_Script, THE Service SHALL 在与修改前相同的 API_Base_URL 上，按需求 4 第 3 条和第 4 条处理与修改前相同的请求：`GET /v1/models`，以及 `model` 字段等于 `MODEL_ID` 值的 `POST /v1/chat/completions`。修改前后两个 Backend 返回的回复内容（例如 `choices[0].message.content` 的文本）可以不同。
8. WHEN 开发者在不修改 Config_Loader、Model_Downloader 和 Start_Script 代码的情况下，用一个未被使用的名称登记新的 Backend_Adapter（例如 Test_Suite 登记 Fake_Backend）, THE Adapter_Registry SHALL 把新 Backend_Adapter 当作已登记的 Backend_Adapter：第 2 条可以选择它，第 3 条输出的名称列表包含它的名称。
9. WHILE Project_Venv 中没有安装未被选择的 Backend 的依赖（例如 `BACKEND` 为 `transformers` 时没有安装 vLLM）, THE Framework SHALL 完成第 2 条的选择和第 4 条的启动，且不因缺少这些依赖而失败。
10. IF `BACKEND_ARGS` 不能按第 5 条的规则拆分（例如引号没有闭合）, THEN THE Framework SHALL 在 Model_Downloader 访问 HF_Hub 之前以非零退出码结束，并输出 `BACKEND_ARGS` 的值和拆分失败的原因。
11. IF 开发者用已登记的名称登记另一个 Backend_Adapter, THEN THE Adapter_Registry SHALL 拒绝这次登记，保留原来登记的 Backend_Adapter，并产生包含该名称的错误。
12. WHEN 名称为 `vllm` 的 Backend_Adapter 按第 4 条启动 Backend，并且 `BACKEND_ARGS` 为空，或按第 5 条拆分 `BACKEND_ARGS` 得到的参数中没有显存比例参数, THE Backend_Adapter SHALL 在传给 Backend 进程的命令行参数中另外加入两个相邻的参数 `--gpu-memory-utilization` 和 `0.7`，并把这两个参数放在 `BACKEND_ARGS` 拆分得到的全部参数之前；`BACKEND_ARGS` 拆分得到的参数仍按第 5、6 条连续、按原顺序传入。显存比例参数指同时满足以下两个条件的参数：以 `--` 开头；第一个 `=` 之前的部分（参数中没有 `=` 时为整个参数）把其中每一个 `_` 换成 `-` 后，等于 `--gpu-memory-utilization` 或 `--device-memory-utilization`（区分大小写）。例如 `--gpu_memory_utilization`、`--gpu_memory-utilization=0.5` 和 `--device-memory-utilization` 是显存比例参数；缩写 `--gpu-memory-util` 和 `--config` 不是（见假设 12）。
13. WHEN 名称为 `vllm` 的 Backend_Adapter 按第 4 条启动 Backend，并且按第 5 条拆分 `BACKEND_ARGS` 得到的参数中有显存比例参数（定义见第 12 条；例如 `BACKEND_ARGS` 为 `--gpu-memory-utilization 0.5`、`--gpu-memory-utilization=0.5`、`--gpu_memory_utilization 0.5` 或 `--device-memory-utilization=0.5`）, THE Backend_Adapter SHALL 使传给 Backend 进程的命令行参数中的显存比例参数只有 `BACKEND_ARGS` 拆分得到的那些参数。
14. WHEN 任一 Backend_Adapter 按第 4 条启动 Backend, THE Framework SHALL 使 Backend_Process 启动时的进程环境变量中 `VLLM_NO_USAGE_STATS` 和 `DO_NOT_TRACK` 的值都是 `1`，不论 Framework 启动时的进程环境变量中有没有这两个变量、值是什么（例如没有设置、为空字符串或为 `0`）。

### Requirement 4: OpenAI 兼容服务

**User Story:** 作为调用方开发者，我想通过 OpenAI 兼容接口调用模型，以便直接使用现有的 OpenAI 客户端和工具。

#### Acceptance Criteria

1. WHEN Backend 进入 Ready 状态, THE Service SHALL 在 API_Base_URL 接收 HTTP 请求，并且只在 `HOST` 指定的网络地址上监听 `PORT` 指定的端口。`HOST` 为 `0.0.0.0` 或 `::` 时，`HOST` 指定的网络地址见第 14、15 条；`HOST` 为其他 IP 地址时，`HOST` 指定的网络地址只有这一个地址（例如 `HOST` 为 `127.0.0.1` 时，Service 不接受发往 `::1` 或本机其他网络地址的连接）。
2. THE Service SHALL 提供 `GET /v1/models` 接口。
3. WHEN 客户端请求 `GET /v1/models`, THE Service SHALL 返回 OpenAI 格式的模型列表，列表中只有一个模型，这个模型的名称等于 `MODEL_ID` 的值。
4. WHEN 客户端向 `POST /v1/chat/completions` 发送请求，请求指定的模型名称等于 `MODEL_ID` 的值，消息列表包含至少一条 `user` 角色的文本消息，并且没有把 `stream` 参数设为 `true`, THE Service SHALL 返回符合 OpenAI Chat Completions 格式的回复：Python `openai` 客户端读取这个回复时不报错，读取到的 `choices[0].message.content` 是字符串。
5. WHEN Backend 进入 Ready 状态, THE Framework SHALL 在之后 2 秒内在终端输出一次 API_Base_URL 和模型名称（`MODEL_ID` 的值）。
6. WHILE Backend_Process 正在运行, THE Framework SHALL 在 Backend_Process 或它的子进程向 stdout 或 stderr 写出一行内容后 1 秒内，在终端显示这一行。
7. IF Framework 无法在 `HOST` 指定的网络地址（见第 1 条）上监听 `PORT` 指定的端口（例如该端口已被其他进程占用，本机没有 `HOST` 指定的地址，或 `HOST` 为 `::` 时不能按第 15 条同时接受 IPv4 连接）, THEN THE Framework SHALL 在 Model_Downloader 访问 HF_Hub 之前以非零退出码结束，并输出 `HOST` 的值、`PORT` 的值和无法监听的原因。
8. IF Backend_Process 在 Framework 收到 SIGINT 或 SIGTERM 之前退出（无论 Backend 是否已进入 Ready 状态）, THEN THE Framework SHALL 在 Backend_Process 退出后 30 秒内以非零退出码结束，并输出 Backend_Process 的退出状态（正常退出时为退出码，被信号结束时为信号名称）。
9. WHEN Framework 收到 SIGINT 或 SIGTERM, THE Framework SHALL 向 Backend_Process 发送停止请求，最多等待 20 秒让 Backend_Process 和它的全部子进程自行结束，并在收到信号后 30 秒内以退出码 0 退出。
10. IF Backend_Process 或它的任何子进程在 Framework 收到 SIGINT 或 SIGTERM 20 秒后仍在运行, THEN THE Framework SHALL 用 SIGKILL 强制结束这些进程。
11. THE Framework SHALL 在自身退出之前结束 Backend_Process 和它的全部子进程（Framework 被 SIGKILL 结束的情况除外）。
12. IF `POST /v1/chat/completions` 请求指定的模型名称不等于 `MODEL_ID` 的值, THEN THE Service SHALL 返回错误响应，错误信息包含请求指定的模型名称。
13. WHEN 客户端向 `POST /v1/chat/completions` 发送满足第 4 条中模型名称和消息列表条件的请求，并且把 `stream` 参数设为 `true`, THE Service SHALL 按 OpenAI Chat Completions 的流式格式分块返回回复：Python `openai` 客户端以 `stream=True` 调用时不报错，并能读取全部数据块直到流结束。
14. WHERE `HOST` 为 `0.0.0.0`, THE Service SHALL 在本机的全部 IPv4 地址上监听 `PORT` 指定的端口，接受发往其中任何一个地址的 IPv4 连接，并且只接受 IPv4 连接（例如发往 `::1` 的连接不被 Service 接受）。
15. WHERE `HOST` 为 `::`（包括 `0:0:0:0:0:0:0:0` 等表示同一个 IPv6 地址的写法）, THE Service SHALL 在本机的全部 IPv6 地址和全部 IPv4 地址上监听 `PORT` 指定的端口，接受发往其中任何一个地址的 IPv6 连接和 IPv4 连接（双栈，例如发往 `::1` 和发往 `127.0.0.1` 的连接都被 Service 接受）。

### Requirement 5: 一键启动

**User Story:** 作为使用者，我想用一条命令完成环境准备、模型下载和服务启动，以便第一次使用时不需要记住多个步骤。

#### Acceptance Criteria

1. THE Framework SHALL 在项目根目录提供 bash 脚本 Start_Script，并在 git 仓库中把 Start_Script 记录为可执行文件，使用户克隆仓库后不执行 `chmod` 就能运行 `./start.sh`。
2. WHEN 用户在项目根目录运行 `./start.sh`, THE Start_Script SHALL 不要求用户输入，按以下顺序执行步骤：(1) 检查 Env_File：检查 Env_File 是否存在；(2) 检查 Python 版本：检查 `PATH` 中的 `python3` 命令；(3) 准备 Project_Venv：Project_Venv 不存在或上一次创建没有成功完成时，用第 (2) 步检查的 `python3` 创建 Project_Venv；(4) 确定所选 Backend：所选 Backend 是名称等于 `BACKEND` 生效值（按需求 1 第 9 条确定）的 Backend_Adapter 对应的 Backend，生效值为空或不等于任何已登记的 Backend_Adapter 名称时本步骤失败；(5) 安装依赖：在 Project_Venv 中安装所选 Backend 的依赖（见第 5、6 条）；(6) 启动 Framework：用 Project_Venv 中的 Python 启动 Framework，Framework 下载模型并启动 Service。
3. IF Env_File 不存在, THEN THE Start_Script SHALL 以非零退出码结束，并输出命令 `cp .env.example .env`。
4. IF `PATH` 中没有 `python3` 命令，或 `python3` 的主次版本号不在 3.11 至 3.14 范围内（包括 3.11 和 3.14）, THEN THE Start_Script SHALL 以非零退出码结束，并输出支持的版本范围 3.11 至 3.14 和检测结果（检测到的版本号，或没有找到 `python3`）。
5. WHEN 用户再次运行 Start_Script，且 Install_Record 存在，`BACKEND` 的生效值等于 Install_Record 中的 `BACKEND` 值，并且所选 Backend 的 Dependency_Spec 与 Install_Record 中的 Dependency_Spec 相同（按需求 8 第 1 条比较）, THE Start_Script SHALL 复用已有的 Project_Venv 和 Project_Venv 中已安装的依赖，不重新创建 Project_Venv，也不从网络下载依赖包。
6. WHEN 用户运行 Start_Script，且没有 Install_Record，或 `BACKEND` 的生效值不等于 Install_Record 中的 `BACKEND` 值，或所选 Backend 的 Dependency_Spec 与 Install_Record 中的 Dependency_Spec 不同（按需求 8 第 1 条比较；例如用户修改了 `BACKEND`，升级 Framework 后 Dependency_Spec 中的版本变了，或用户在安装依赖步骤失败后用相同的 `BACKEND` 值和 Dependency_Spec 再次运行）, THE Start_Script SHALL 按需求 8 在 Project_Venv 中安装所选 Backend 的 Dependency_Spec，本次不安装其他 Backend 的依赖（需求 8 第 2 条要求的包除外；例如 `BACKEND` 为 `transformers` 时不安装 vLLM），然后启动 Framework。
7. IF 第 2 条中第 (1) 至第 (5) 步的任何一步失败, THEN THE Start_Script SHALL 不执行后续步骤，以非零退出码结束，并输出失败步骤的名称和失败原因（失败的检查结果，或失败命令的错误输出）。
8. WHILE Framework 正在运行, WHEN Start_Script 收到 SIGINT 或 SIGTERM, THE Start_Script SHALL 使 Framework 收到同一个信号。
9. WHEN Framework 退出, THE Start_Script SHALL 以与 Framework 相同的退出码结束。
10. IF 第 2 条中第 (5) 步（安装依赖）失败, THEN THE Start_Script SHALL 保留 Project_Venv 和 Project_Venv 中已经安装的包，不删除 Project_Venv。

### Requirement 6: README

**User Story:** 作为第一次使用的人，我想阅读 README 后就能完成配置、启动和调用，以便不阅读源代码也能使用 Framework。

#### Acceptance Criteria

1. THE Framework SHALL 在项目根目录提供 README，README 的说明文字使用简体中文，命令、Config_Item 名称、文件名和代码使用英文。
2. THE README SHALL 说明以下运行前提：操作系统为 Linux x86_64，不支持 Windows 和 macOS；Python 版本为 3.11 至 3.14；vLLM 后端需要 NVIDIA GPU；Transformers 后端可以在没有 NVIDIA GPU 的机器上用 CPU 运行。
3. THE README SHALL 用编号列表按以下顺序说明第一次使用的步骤：第 1 步，在项目根目录运行 `cp .env.example .env`，把 Env_Example 拷贝为 Env_File；第 2 步，编辑 Env_File，并说明没有 NVIDIA GPU 时把 `BACKEND` 改为 `transformers`，`MODEL_ID` 指定的模型需要申请访问权限时填写 `HF_TOKEN`；第 3 步，在项目根目录运行 `./start.sh`，并说明 Backend 进入 Ready 状态时终端会输出 API_Base_URL 和模型名称。
4. THE README SHALL 为 Env_Example 中的每个 Config_Item 说明含义、是否必填和默认值，内容与 Glossary 和需求 1 至需求 3 的规定一致：`MODEL_ID` 和 `BACKEND` 是必填项，其余 Config_Item 是选填项；默认值指该 Config_Item 为空时 Framework 使用的值或行为（例如 `PORT` 为空时使用 `8000`，`MODEL_ID` 为空时 Framework 以非零退出码结束）。
5. THE README SHALL 提供调用 `POST /v1/chat/completions` 的 `curl` 示例和 Python `openai` 客户端示例，两个示例都使用 API_Base_URL `http://127.0.0.1:8000/v1`，并用 Env_Example 中 `MODEL_ID` 的值作为模型名称；README 在 Python 示例之前给出安装 `openai` 包的命令，并说明 `HOST`、`PORT` 或 `MODEL_ID` 不是 Env_Example 中的值时，要把示例中的地址和模型名称换成 Framework 在终端输出的 API_Base_URL 和模型名称。
6. THE README SHALL 说明切换 Backend 的步骤：把 Env_File 中 `BACKEND` 的值改为另一个已登记的 Backend_Adapter 名称（第一版为 `vllm` 或 `transformers`），然后重新运行 `./start.sh`；并说明 `BACKEND_ARGS` 中的参数会直接传给 Backend，切换 Backend 时要把 `BACKEND_ARGS` 改为新 Backend 接受的参数或清空。
7. THE README SHALL 用编号列表说明增加新 Backend_Adapter 的以下步骤，并在每一步列出需要新建或修改的文件：实现新的 Backend_Adapter 并为它指定唯一名称；在 Adapter_Registry 中登记新的 Backend_Adapter；声明新 Backend 的依赖，使 Start_Script 在 `BACKEND` 等于新名称时安装这些依赖；把 `BACKEND` 设为新名称后运行 `./start.sh`。
8. THE README SHALL 给出在项目根目录执行的以下命令：安装 Test_Suite 所需依赖（包括 pytest）的命令、运行 Test_Suite 的命令 `pytest`、运行 Integration_Test 的命令 `pytest -m integration`；并说明运行 Test_Suite 不需要 NVIDIA GPU、网络连接和模型文件，运行 Integration_Test 需要 NVIDIA GPU 和 Env_File，并会通过 Start_Script 下载和加载真实模型；README 还要建议在第一次运行 `pytest -m integration` 之前，先在项目根目录手动运行一次 `./start.sh`，完成依赖安装和模型下载，并说明原因：需求 7 第 9 条的 1800 秒时限包括依赖安装和模型下载的时间。
9. THE README SHALL 为以下每种错误说明终端中出现的输出和处理步骤：Env_File 不存在时，运行 `cp .env.example .env`，编辑 Env_File 后重新运行 `./start.sh`；HF_Hub 返回 401 或 403 时，确认 `HF_TOKEN` 已填写且有效，如果模型需要申请访问权限，用 `HF_TOKEN` 所属的 Hugging Face 账号在该模型的页面申请，获得批准后重新运行 `./start.sh`；端口被占用时，把 `PORT` 改为没有被占用的端口，或结束占用该端口的进程；GPU 显存不足时，把 `MODEL_ID` 改为参数量更少的模型，或在 `BACKEND_ARGS` 中加入减少显存占用的参数（例如 vLLM 的 `--max-model-len`），或在 `BACKEND_ARGS` 中用 `--gpu-memory-utilization` 调整 vLLM 使用的显存比例（`BACKEND_ARGS` 中没有显存比例参数（定义见需求 3 第 12 条）时，Framework 按需求 3 第 12 条传入 `0.7`），并说明用 `--config` 文件设置显存比例不会生效，要在 `BACKEND_ARGS` 中写显存比例参数（见假设 12）。
10. THE README SHALL 说明以下安全事项和局域网访问方法：Service 没有身份认证；`HOST` 为 `127.0.0.1` 或 `::1` 时只有本机可以访问 Service；`HOST` 设为 `0.0.0.0` 后，任何能通过 IPv4 网络连接到本机 `PORT` 端口的机器都可以不经认证调用 Service；`HOST` 设为 `::` 后，任何能通过 IPv4 或 IPv6 网络连接到本机 `PORT` 端口的机器都可以不经认证调用 Service；`HOST` 为 `0.0.0.0` 或 `::` 时，局域网内的其他机器用 `http://<本机局域网 IP>:<PORT>/v1` 访问 Service（`HOST` 为 `::` 并且使用本机的 IPv6 地址时，写成 `http://[<本机局域网 IP>]:<PORT>/v1`）；查看本机局域网 IP 的命令（例如 `hostname -I`）。
11. WHILE Framework 使用 Env_Example 中的 `HOST`、`PORT` 和 `MODEL_ID` 值运行且 Backend 处于 Ready 状态, WHEN 用户按 README 运行 `curl` 示例或 Python `openai` 客户端示例且不修改示例内容, THE Service SHALL 返回 `choices[0].message.content` 为非空字符串的回复。
12. THE README SHALL 说明：`BACKEND` 为 `vllm` 时，用户按 Ctrl+C 或发送 SIGTERM 停止 Framework 后，终端中可能出现以下由 Backend_Process 和它的子进程输出的内容：WARNING 级别的 `force killing remaining process EngineCore`；Python `resource_tracker` 关于泄漏的 semaphore 的警告；用 SIGINT（Ctrl+C）停止时，有时还有 ERROR 级别的 `EngineDeadError` traceback。README 还要说明：这些内容不是 Framework 的输出；Framework 输出停止信息并以退出码 0 结束时，这些内容不表示停止失败。
13. THE README SHALL 说明：进程环境变量中设置了 `http_proxy`、`https_proxy`、`all_proxy`、`HTTP_PROXY`、`HTTPS_PROXY` 或 `ALL_PROXY` 时，第 5 条的 `curl` 示例和 Python `openai` 客户端示例可能把发往 Service 的请求发给代理，所以运行示例之前要把 `127.0.0.1`、`::1` 和 `localhost` 加进 `no_proxy` 和 `NO_PROXY`。
14. THE README SHALL 说明 Framework 关闭的统计功能：Framework 为 Backend_Process 设置 `VLLM_NO_USAGE_STATS=1` 和 `DO_NOT_TRACK=1`，关闭 vLLM 的使用统计，Framework 启动时的进程环境变量中这两个变量的值不改变这个设置（需求 3 第 14 条）；Framework 在 Model_Downloader 访问 HF_Hub 之前把 Framework 进程的环境变量 `HF_HUB_DISABLE_TELEMETRY` 设为 `1`，关闭 huggingface_hub 的统计功能，Framework 启动时这个变量的值也不改变这个设置，Backend_Process 从 Framework 进程继承这个值。

### Requirement 7: 单元测试

**User Story:** 作为开发者，我想用 pytest 运行可重复的测试，以便每次修改后发现回归问题。

#### Acceptance Criteria

1. THE Test_Suite SHALL 使用 pytest 框架，并把测试文件保存在项目根目录的 `tests/` 目录中。
2. WHILE 运行环境没有 NVIDIA GPU、无法访问 `127.0.0.1` 以外的网络地址、Model_Cache 中没有模型文件，并且没有安装 vLLM 和 Transformers 的 Python 包, WHEN 开发者在项目根目录运行不带参数的 `pytest`, THE Test_Suite SHALL 使 pytest 以退出码 0 结束，并且除 Integration_Test 以外不跳过任何测试。
3. WHEN 开发者在当前开发机器的项目根目录运行不带参数的 `pytest`, THE Test_Suite SHALL 在 60 秒内运行结束（从命令开始执行到 pytest 进程退出）。
4. THE Test_Suite SHALL 包含一个测试：把 `BACKEND` 设为 Fake_Backend 的名称后启动 Framework，然后依次检查：Service 进入 Ready 状态；`GET /v1/models` 返回的模型列表包含名称等于 `MODEL_ID` 值的模型；`POST /v1/chat/completions` 的回复中 `choices[0].message.content` 等于 Fake_Backend 的固定回复；向 Framework 发送 SIGTERM 后，Framework 退出，并且 Fake_Backend 启动的全部进程都已结束。
5. THE Test_Suite SHALL 用 HF_Hub 的测试替身代替 HF_Hub，分别测试 Model_Downloader 在以下每种情况下的行为，并检查行为符合需求 2 中括号内编号的验收标准：下载成功（第 1 条）；Model_Cache 中已有部分模型文件（第 2 条）；HF_Hub 返回 HTTP 401（第 8 条）；HF_Hub 返回 HTTP 403（第 8 条）；HF_Hub 返回 HTTP 404（第 9 条）；HF_Hub 无法连接，且 Model_Cache 中有 Complete_Copy（第 10 条）；HF_Hub 无法连接，且 Model_Cache 中没有 Complete_Copy（第 11 条）。
6. THE Test_Suite SHALL 为需求 1 至需求 5 和需求 8 中的每一条验收标准提供至少一个测试，并在每个测试的 docstring 中写出它验证的全部验收标准编号（格式为 `需求号.条号`，例如 `1.10`）；只有需要 NVIDIA GPU、`127.0.0.1` 以外的网络或真实模型才能验证的验收标准，才由 Integration_Test 覆盖。
7. THE Test_Suite SHALL 从 Env_Example 读取全部 Config_Item 的名称，并检查每个名称都原样（区分大小写）出现在 README 中。
8. WHEN 开发者在项目根目录运行不带参数的 `pytest`, THE Test_Suite SHALL 不执行任何 Integration_Test。
9. WHEN 开发者在项目根目录运行 `pytest -m integration`, THE Test_Suite SHALL 先以 `vllm`、后以 `transformers` 作为 `BACKEND` 各运行一次 Start_Script，每次运行都：用进程环境变量设置 `BACKEND`，并把 `MODEL_ID` 和 `BACKEND_ARGS` 设为 Env_Example 中的值，不修改 Env_File；在 Service 进入 Ready 状态后发送一次 `POST /v1/chat/completions` 请求，并检查回复中的 `choices[0].message.content` 是非空字符串；在 1800 秒内完成从启动 Start_Script 到完成检查的全部步骤，超过 1800 秒时判定这次运行失败。第一次运行的检查通过后，在这次运行启动的全部进程结束后才开始第二次运行。
10. WHEN 开发者在项目根目录运行不带参数的 `pytest`, THE Test_Suite SHALL 在以下条件的任意组合下得到相同的结果（每个测试的通过、失败或跳过状态都相同）：Env_File 不存在或包含任意内容；进程环境变量中设置了任意 Config_Item 的任意值；进程环境变量中设置了任意代理变量（`http_proxy`、`https_proxy`、`all_proxy`、`no_proxy` 和它们的大写形式 `HTTP_PROXY`、`HTTPS_PROXY`、`ALL_PROXY`、`NO_PROXY`）的任意值；`127.0.0.1:8000` 已被其他进程占用。
11. WHEN 开发者在项目根目录运行不带参数的 `pytest`, THE Test_Suite SHALL 不创建、修改或删除 Env_File 和 Env_Example，也不创建、修改或删除运行 pytest 之前按 `HF_HOME` 确定的 Model_Cache 中的任何文件。
12. WHEN pytest 进程退出（包括有测试失败或报错时）, THE Test_Suite SHALL 不遗留任何由 Test_Suite 启动且仍在运行的进程。
13. IF 第 9 条中以 `vllm` 作为 `BACKEND` 的那次运行超过 1800 秒，或没有通过第 9 条的检查, THEN THE Test_Suite SHALL 判定 Integration_Test 失败，结束这次运行启动的全部进程，并且不以 `transformers` 作为 `BACKEND` 运行 Start_Script。
14. WHILE 开发者启动 pytest 时的进程环境变量中设置了第 10 条所列的任意代理变量, WHEN 开发者在项目根目录运行 `pytest -m integration`, THE Test_Suite SHALL 使自己发往 API_Base_URL 的每一个请求都不经过代理（包括第 9 条的检查请求，以及运行 README 中 `curl` 示例和 Python `openai` 客户端示例时发出的请求），并使 Start_Script 的进程环境变量中每个代理变量的值都与开发者启动 pytest 时的值相同（开发者启动 pytest 时没有设置的代理变量，Start_Script 的进程环境变量中也没有），从而 Start_Script 安装依赖时，以及 Start_Script 启动的 Framework 中的 Model_Downloader 访问 HF_Hub 时，仍然使用这些代理变量。

### Requirement 8: 依赖声明变化时自动同步依赖

**User Story:** 作为使用者，我想在项目中固定的依赖版本变化后（例如升级 Framework 后 `vllm` 的版本从 `0.32.0` 变为 `0.33.0`）直接运行 `./start.sh` 就使用变化后的依赖，并在依赖声明没有变化时不联网、直接复用已安装的依赖，以便升级 Framework 后不用手动删除 Project_Venv 或手动安装依赖。

#### Acceptance Criteria

1. THE Start_Script SHALL 按以下规则比较所选 Backend 的 Dependency_Spec 和 Install_Record 中的 Dependency_Spec：两者包含的条目集合相同时视为相同，否则视为不同；两个条目的文字逐字符相同（区分大小写）时才是同一个条目；条目的排列顺序和同一个条目出现的次数不影响比较结果。
2. WHEN Start_Script 按需求 5 第 6 条在 Project_Venv 中安装依赖, THE Start_Script SHALL 只在以下两个条件都成立时让需求 5 第 2 条第 (5) 步（安装依赖，下文称第 (5) 步）成功完成：(1) 所选 Backend 的 Dependency_Spec 中每个条目指定的包都已安装在 Project_Venv 中，并且已安装的版本满足该条目的版本约束（例如条目从 `vllm==0.32.0` 变为 `vllm==0.33.0` 后，Project_Venv 中 `vllm` 的版本为 `0.33.0`）；(2) 这些条目直接或间接要求的其他每个包也都已安装在 Project_Venv 中，并且已安装的版本满足提出要求的条目或包声明的版本约束。
3. WHILE Project_Venv 中已经安装了第 2 条要求的某个包（Dependency_Spec 中条目指定的包，或这些条目直接或间接要求的包），并且这个包已安装的版本满足第 2 条对它要求的全部版本约束（按本次安装完成后 Project_Venv 中的条目和包确定）, WHEN Start_Script 按需求 5 第 6 条安装依赖, THE Start_Script SHALL 复用这个包：不重新安装它，它的已安装版本保持不变，也不从网络下载它的任何版本。
4. WHEN Start_Script 按需求 5 第 6 条安装依赖，并且第 2 条的两个条件都已成立, THE Start_Script SHALL 在需求 5 第 2 条第 (6) 步启动 Framework 之前创建 Install_Record，内容为本次运行中 `BACKEND` 的生效值和所选 Backend 的 Dependency_Spec；Install_Record 创建成功之前，第 (5) 步不算成功完成。
5. WHEN Start_Script 按需求 5 第 6 条开始安装依赖, THE Start_Script SHALL 先删除 Install_Record（没有 Install_Record 时跳过删除），并且只在 Install_Record 已不存在之后，才开始改变 Project_Venv 中的包（安装新的包，或替换已安装的包）。
6. IF Start_Script 按第 5 条使 Install_Record 不存在之后，第 (5) 步没有成功完成（包括安装依赖失败、创建 Install_Record 失败，以及 Start_Script 在 Install_Record 创建成功之前被 SIGINT、SIGTERM 或 SIGKILL 结束）, THEN THE Start_Script SHALL 不在 Project_Venv 中留下 Install_Record（包括内容不完整的 Install_Record），所以下一次运行 Start_Script 执行到第 (5) 步时，无论 `BACKEND` 的生效值和所选 Backend 的 Dependency_Spec 是什么（包括两者都与失败之前最近一次成功安装时相同的情况），Start_Script 都按需求 5 第 6 条重新安装依赖。
7. IF Start_Script 按第 5 条删除 Install_Record 失败, THEN THE Start_Script SHALL 不改变 Project_Venv 中的任何包，并让第 (5) 步失败（按需求 5 第 7 条输出失败原因）。
