# 统一本地 LLM 代理（`proxy/`）

基于 [LiteLLM Proxy](https://docs.litellm.ai/) 的本机多模型路由代理。将本地模型（本仓库 `llm_framework`）和各云端大模型（Gemini、OpenAI、Anthropic、DeepSeek 及任意 OpenAI 兼容接口）聚合到同一个本机端点 `http://127.0.0.1:4000`。

**Claude Code**（Anthropic `/v1/messages`）、**Pi**（OpenAI `/v1/chat/completions`）、**Codex** 或任意 OpenAI/Anthropic 客户端只需一次性接入本代理；之后通过配置文件或 `./switch.sh` 即可随时切换底层 LLM，**无需修改任何 harness 配置**。

```text
Claude Code (/v1/messages)    ──┐
Pi          (/v1/chat/...)    ──┼──▶ http://127.0.0.1:4000 (proxy / LiteLLM)
Codex / SDK (/v1/...)         ──┘      ├── local-llm     -> http://127.0.0.1:8000/v1 (根目录 llm_framework)
                                       ├── gemini-*      -> Google AI Studio
                                       ├── openai-*      -> OpenAI API
                                       ├── claude-*      -> Anthropic API
                                       ├── deepseek-*    -> DeepSeek API
                                       └── custom-*      -> 任意 OpenAI 兼容服务 (OpenRouter / Ollama / vLLM ...)
```

## 运行前提与系统环境

- **操作系统**：Linux（支持 `systemd --user`）
- **Python**：Python 3.11 – 3.14，且系统已安装 `python3-venv` 与 `curl`
  ```bash
  # Ubuntu / Debian 如缺少 python3-venv 或 curl：
  sudo apt-get update && sudo apt-get install -y python3-venv curl
  ```
- **至少具备一个可用上游 LLM**：
  - 使用本仓库根目录的本地推理服务（`./start.sh`，无需云端 API Key），**或者**
  - 在 `proxy/.env` 中填入至少一个云端厂商的 API Key（如 `GEMINI_API_KEY`）。

## 依赖说明（`requirements.txt`）

代理依赖声明在 [`proxy/requirements.txt`](requirements.txt)（并被仓库根目录 [`../requirements.txt`](../requirements.txt) 引用）：

- `litellm[proxy]==1.114.2`（支持 Anthropic `/v1/messages` ↔ OpenAI/Gemini/hosted_vllm 协议互转、工具调用、`reasoning_effort`/`thought_signature` 透传与 `/v1/models` 动态发现）
- `PyYAML>=6.0,<7.0`（用于合并与渲染多文件配置）

> **环境隔离说明**：`proxy/install.sh` 会把依赖安装到独立的 `proxy/venv/`，不与根目录 `llm_framework` 的 `.venv/`（含 `torch`/`vllm`/CUDA 工具链）混用，避免 `pip check` 依赖冲突。

## 安装与配置环境

### 方式一：一键脚本安装（推荐）

```bash
cd ~/workspace/llm/proxy

# 1. 创建独立 proxy/venv、按 requirements.txt 安装依赖、生成随机 LITELLM_MASTER_KEY、
#    安装 systemd 用户服务 llm-proxy.service，并一次性同步 Claude Code 与 Pi 配置
./install.sh

# 2. （可选）交互式录入云端 API Key、选择默认模型与端口，并启用/启动服务
./setup.sh

# 若仅使用本仓库根目录已运行的本地模型（:8000），可跳过 setup.sh 直接启动：
./start.sh
```

> 若不希望脚本自动修改 `~/.claude/settings.json` 与 `~/.pi/agent/`，安装时加 `--no-sync`：`./install.sh --no-sync`。

### 方式二：手动准备虚拟环境

```bash
cd ~/workspace/llm/proxy
python3 -m venv venv
./venv/bin/pip install --upgrade pip
./venv/bin/pip install -r requirements.txt
cp .env.example .env && chmod 600 .env
# 编辑 .env，至少填写随机 LITELLM_MASTER_KEY（以及所需的云端 API Key）
./start.sh --foreground
```

## 多 LLM 配置文件结构

代理通过 **`config.yaml`（路由别名与全局设置）+ `providers/*.yaml`（各厂商模型定义）** 解耦配置；启动前由 `render_config.py` 自动合并为 `.runtime/litellm.yaml` 与 `.runtime/models-meta.json`（均不入库，且绝不写入明文密钥）。

| 路径 | 入库 | 作用 |
| --- | --- | --- |
| `requirements.txt` | 是 | 代理 Python 依赖锁定清单 |
| `config.yaml` | 是 | 逻辑别名映射（`default`/`opus`/`sonnet`/`haiku`）、`fallback_order` 与 LiteLLM 全局参数 |
| `providers/local.yaml` | 是 | 本仓库本地 `llm_framework` 接入（自动读取根目录 `.env` 的 `MODEL_ID`、`PORT` 与上下文长度） |
| `providers/gemini.yaml` | 是 | Google AI Studio（`gemini-4-neon`、`gemini-helium`） |
| `providers/*.yaml.example` | 是 | OpenAI、Anthropic、DeepSeek、通用 OpenAI 兼容端点配置模板 |
| `render_config.py` | 是 | 合并多文件配置、自动跳过未填 Key 的云端模型、处理别名回退并导出 Pi 元数据 |
| `pi-extension/llm-proxy.js` | 是 | Pi 轻量扩展模板（安装至 `~/.pi/agent/extensions/llm-proxy.js`） |
| `.env` | 否 | 真实 API Keys、随机 `LITELLM_MASTER_KEY` 与端口（权限 `600`） |
| `.runtime/` | 否 | 自动渲染的 `litellm.yaml` 与 `models-meta.json` |
| `venv/` | 否 | 代理独立 Python 虚拟环境 |

### 添加新 LLM（以 DeepSeek 或自定义端点为例）

1. 复制模板为 `.yaml`（或新建任意 `providers/<名称>.yaml`，个人未入库文件可用 `*.local.yaml`）：
   ```bash
   cd ~/workspace/llm/proxy
   cp providers/deepseek.yaml.example providers/deepseek.yaml
   ```
2. 在 `proxy/.env` 中填入对应密钥（如 `DEEPSEEK_API_KEY=...`），或运行 `./setup.sh` 隐藏输入。
3. 切换默认模型或重启服务：
   ```bash
   ./switch.sh deepseek-chat
   ```
   - 缺少对应 API Key 的云端模型会被**自动跳过**，不会导致代理启动失败。
   - 若某别名指向未就绪的云端模型，将按 `config.yaml` 中的 `fallback_order` 自动回退并在 `./status.sh` 中明确提示。

### 本地模型自动联动

`providers/local.yaml` 默认自动读取仓库根目录 `.env` 的 `MODEL_ID`、`PORT`、`BACKEND` 和 `BACKEND_ARGS` 中的上下文长度（`-c` / `--ctx` / `--ctx-size` / `--max-model-len` / `--max-context`），并自动适配多模态能力、单轮最大输出上限（`basalt`/`llama` 最高 `256K` 跟随上下文，其余本地后端默认 `min(ctx, 64K)`）及思考档位映射（`llama` / Qwen3.8 与 `basalt` / Muse-Glimmer 均将 Pi 的 `high`/`xhigh`/`max` 统一映射为最高档 `xhigh`，其中 `basalt` 还会自动剔除仅适用于 Qwen 的 `top_k=20`）。推荐使用仓库根目录的 `./model.sh list`、`./model.sh show`、`./model.sh switch <模型名>` 与 `./model.sh test`（详见 [`../docs/spec/model-cli.md`](../docs/spec/model-cli.md)），切换本地模型后会自动刷新并重启代理；若手动修改 `.env` 并重启 `./start.sh`，只需执行 `./proxy/switch.sh` 刷新即可。如需指向另一台机器或固定模型，可在 `proxy/.env` 中设置 `LOCAL_LLM_BASE_URL`、`LOCAL_LLM_MODEL` 或 `LOCAL_LLM_MAX_TOKENS` 覆盖。

## 不改 Harness 自由切换 LLM

### 1. 代理侧一键切换（所有 Harness 即时生效）

```bash
cd ~/workspace/llm/proxy

./switch.sh                                         # 查看当前路由与模型就绪状态
./switch.sh local-llm                               # 将 default 切到本地模型
./switch.sh gemini-helium                           # 将 default 切到 Gemini Helium
./switch.sh --all gemini-4-neon                     # 将 default/opus/sonnet/haiku 全切到 Neon
./switch.sh --opus gemini-4-neon --sonnet local-llm --haiku local-llm  # 分档位混用
```

### 2. 各 Harness 一次性接入说明

#### Claude Code（`~/.claude/settings.json`）

`./install.sh` / `./setup.sh` 会自动备份原配置（保留 `theme`、`hooks` 等自有配置），并将代理绑定到逻辑别名；此后每次 `./switch.sh` 或 `./model.sh switch` 切换模型时会自动同步最新上下文窗口与本地优化参数：

- **固定路由别名**：`ANTHROPIC_BASE_URL`（`http://127.0.0.1:4000`）、`ANTHROPIC_AUTH_TOKEN`（随机 `LITELLM_MASTER_KEY`）、`CLAUDE_CODE_ENABLE_GATEWAY_MODEL_DISCOVERY="1"`、`ANTHROPIC_MODEL="default"`、`opus`/`sonnet`/`haiku`。
- **自动联动上下文与本地优化**：
  - `CLAUDE_CODE_MAX_CONTEXT_TOKENS` / `CLAUDE_CODE_MAX_OUTPUT_TOKENS`：自动同步当前 `default` 模型的真实上下文与最大输出（如 `basalt` 256K / `llama-27b` 128K / 云端 1M），避免 Claude Code 误按 `1M` 估算导致压缩过晚；
  - `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE="80"`（80% 提前压缩）、`API_TIMEOUT_MS="600000"`（10 分钟长 Prefill 防断连）、`CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1"`、`CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS="1"`、`CLAUDE_CODE_EFFORT_LEVEL="high"`（代理侧映射为 `xhigh`）；
  - 当 `default` 指向单槽 `local-llm` 时自动设置 `CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS="1"` 防止并发子代理反复换出主会话 KV（切回云端模型时自动解除限制）。

以后既可用 `./proxy/switch.sh` 全局切换，也可以在 Claude Code 中直接输入 `/model` 选择任意已启用模型。

#### Pi（`~/.pi/agent/models.json` + `~/.pi/agent/extensions/llm-proxy.js`）

`./install.sh` / `./setup.sh` 会自动备份并执行两步（**保留你原有的 `llama-cpp`、`vllm` 配置和默认模型不变**）：

1. 在 `~/.pi/agent/models.json` 中新增 `proxy` provider，暴露固定别名 `default` / `opus` / `sonnet` / `haiku`（即使使用 `pi -ne` 禁用扩展也能用）。
2. 安装轻量扩展 `~/.pi/agent/extensions/llm-proxy.js`（基于 Pi 官方 `pi.registerProvider("proxy", ...)`）：
   - 自动同步 `proxy/.runtime/models-meta.json` 和实时 `/v1/models` 中的全部模型及准确上下文窗口。
   - 代理未启动时自动降级到缓存元数据，绝不阻塞 Pi 启动。
   - 在 Pi 中输入 `/model` 选择 `proxy/default`（或任意 `proxy/<模型名>`），或按需在 `~/.pi/agent/settings.json` 将默认 provider 设为 `proxy`、默认模型设为 `default`。

#### Codex（可选，手动按需配置）

`install.sh` 不会改动 `~/.codex/config.toml`。如需让 Codex 通过本代理调用任意 LLM，可在 `~/.codex/config.toml` 追加：

```toml
[model_providers.llm_proxy]
name = "Local LLM Proxy"
base_url = "http://127.0.0.1:4000/v1"
env_key = "LITELLM_MASTER_KEY"
wire_api = "chat"
```

然后在调用时使用 `LITELLM_MASTER_KEY=<proxy/.env 中的密钥> codex -c model_provider=llm_proxy -c model=default`。

## 常用运维命令

| 命令 | 说明 |
| --- | --- |
| `./install.sh` | 幂等安装：创建 `proxy/venv`、按 `requirements.txt` 安装依赖、安装 `llm-proxy.service` 并同步 Claude Code / Pi |
| `./install.sh --upgrade` | 按 `requirements.txt` 升级 `proxy/venv` 中的依赖 |
| `./setup.sh` | 交互式配置云端 API Key、端口与默认模型 |
| `./switch.sh ...` | 一行切换 `default`/`opus`/`sonnet`/`haiku` 目标模型并自动重启代理 |
| `./start.sh` | 渲染配置并通过 `systemd --user` 启动 `llm-proxy.service` |
| `./start.sh --foreground` | 前台启动 LiteLLM（供 systemd `ExecStart` 调用） |
| `./stop.sh` | 停止服务并检查端口释放（加 `--disable` 同时关闭开机自启） |
| `./status.sh` | 查看别名路由、已启用/跳过模型、systemd 状态、健康检查与实时 `/v1/models` |
| `./status.sh --logs` | 查看最近 50 行 systemd 日志 |
| `./uninstall.sh` | 停用并删除 `llm-proxy.service`，清理 Claude Code 与 Pi 中的代理配置（保留 `.env` 与 `venv/`；加 `--purge` 彻底清除） |

## 常见问题与安全说明

- **高负载下启动/重启较慢**：`./start.sh --foreground` 默认启用 `LITELLM_LOCAL_MODEL_COST_MAP=True`、`DO_NOT_TRACK=1`、`SCARF_NO_ANALYTICS=True`（跳过启动阶段外网成本表拉取与遥测）；`./start.sh` 与 `./switch.sh` 的就绪等待上限默认 `120` 秒（可通过环境变量 `PROXY_READY_TIMEOUT` 自定义），服务进程异常退出时仍会秒级快速失败。
- **启动退出码 `78`**：没有任何可用模型（根目录 `.env` 无 `MODEL_ID` 且 `proxy/.env` 也未填任何云端 Key），或缺少 `LITELLM_MASTER_KEY`。请先运行 `./install.sh` 或 `./setup.sh`。
- **端口冲突**：运行 `./setup.sh` 修改 `PROXY_PORT`（如 `4001`），会自动同步 Claude Code 与 Pi 配置。
- **从旧 `claude-gemini-proxy` 升级**：`./install.sh` 与 `./start.sh` 会自动停用并清理旧的 `claude-gemini-proxy.service`，无缝迁移到 `llm-proxy.service`。
- **安全约束**：默认仅监听 `127.0.0.1`，且强制校验随机生成的 `LITELLM_MASTER_KEY`；不要将 `PROXY_HOST` 暴露到公网；`.env` 权限为 `600` 并已被 `.gitignore` 忽略。
