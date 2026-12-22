# Claude Code → Gemini (`gemini-4-neon` / `gemini-helium`) 本地转接

基于 [LiteLLM Proxy](https://docs.litellm.ai/) 的本机转接工具，将 Claude Code 的 Anthropic Messages API（`/v1/messages`）转换为 Google AI Studio Gemini API 请求，让你在原生 Claude Code 界面中直接使用 `gemini-helium` 和 `gemini-4-neon`。

```text
Claude Code (Anthropic /v1/messages)
  -> http://127.0.0.1:4000 (LiteLLM Proxy + 本地 master_key 鉴权)
    -> Google AI Studio Gemini API (gemini/gemini-helium, gemini/gemini-4-neon)
```

选择官方 API Key + LiteLLM 的原因：

- Google AI Studio 原生仅提供 Gemini API 与 OpenAI 兼容接口，不直接提供 Anthropic `/v1/messages`。
- 使用 `GEMINI_API_KEY` 走官方接口，避免使用抓取/转发 OAuth Token 的第三方代理。
- `litellm[proxy] >= 1.112.2`（本机当前验证版本 `1.114.2`）支持多轮工具调用时的 Gemini `thought_signature` 透传与 `thinking_level` 参数。

## 运行前提

- Linux 环境，`systemd --user` 可用
- `python3` 与 `python3-venv`
- 已安装 Claude Code（`claude`）
- 有效的 Google AI Studio `GEMINI_API_KEY`

## 快速开始

```bash
cd ~/workspace/llm/claude-gemini-proxy

# 1. 安装独立 venv、LiteLLM Proxy、systemd 用户服务，并同步 ~/.claude/settings.json
./install.sh

# 2. 隐藏输入 GEMINI_API_KEY，选择默认模型（helium / neon）与端口，启用并启动服务
./setup.sh

# 3. 启动 Claude Code 验证
claude
```

进入 Claude Code 后：

- 输入 `/status` 查看 `ANTHROPIC_BASE_URL` 与当前生效模型
- 输入 `/model` 在 `gemini-helium`、`gemini-4-neon` 及别名间切换

## 目录说明

| 文件 | 入库 | 说明 |
| --- | --- | --- |
| `config.yaml` | 是 | LiteLLM 模型映射、`opus`/`sonnet`/`haiku` 别名、`drop_params: true` 与 `master_key` 配置 |
| `.env.example` | 是 | 环境变量模板（无真实密钥） |
| `.gitignore` | 是 | 忽略 `.env`、`venv/`、`*.log`、`*.bak*` |
| `_common.sh` | 是 | 公共路径、环境变量读取、原子写入 `.env`、同步 Claude 配置与健康检查函数 |
| `install.sh` | 是 | 安装或升级独立 `venv`、部署 `systemd --user` 服务并同步 `~/.claude/settings.json` |
| `setup.sh` | 是 | 交互式隐藏输入 Key、选择默认模型与端口、启用自启并启动服务 |
| `start.sh` | 是 | 通过 systemd 启动服务并等待就绪（`--foreground` 供 systemd `ExecStart` 使用） |
| `stop.sh` | 是 | 停止服务并检查端口释放 |
| `status.sh` | 是 | 查看 Key 配置状态、LiteLLM 版本、systemd 状态、健康检查与已暴露模型 |
| `uninstall.sh` | 是 | 卸载服务并仅清理本工具写入 `~/.claude/settings.json` 的 7 个环境变量 |
| `.env` | 否 | 真实 `GEMINI_API_KEY`、随机 `LITELLM_MASTER_KEY` 与端口（权限 `600`） |
| `venv/` | 否 | 独立 Python 虚拟环境（不与仓库根目录 `.venv/` 混用） |

## 常用命令

| 命令 | 说明 |
| --- | --- |
| `./install.sh` | 幂等安装；已存在 `venv` 和 `.env` 时不会覆盖 |
| `./install.sh --upgrade` | 升级 `venv/` 内的 `litellm[proxy]` |
| `./setup.sh` | 重新设置 `GEMINI_API_KEY`（已配置时直接回车保留）、默认模型与端口 |
| `./start.sh` | 启动 `claude-gemini-proxy.service` 并等待 `/health/liveliness` 就绪 |
| `./start.sh --foreground` | 前台启动 LiteLLM（供 systemd 调用） |
| `./stop.sh` | 停止服务并检查端口是否释放 |
| `./stop.sh --disable` | 停止服务并关闭开机自启 |
| `./status.sh` | 查看配置状态、systemd 状态、健康检查与 `/v1/models` 列表 |
| `./status.sh --logs` | 查看最近 50 行 systemd 日志 |
| `./uninstall.sh` | 停用并删除服务、移除 `~/.claude/settings.json` 中的 7 个代理变量（保留 `.env` 与 `venv/`） |
| `./uninstall.sh --purge` | 卸载同时删除本目录的 `.env` 与 `venv/` |
| `./uninstall.sh --yes` | 跳过交互确认（可与 `--purge` 组合） |

## 模型映射

`config.yaml` 默认暴露以下模型与别名：

| 模型 / 别名 | 上游目标 | 说明 |
| --- | --- | --- |
| `gemini-helium` | `gemini/gemini-helium` | 默认主模型，速度更快、成本更低 |
| `gemini-4-neon` | `gemini/gemini-4-neon` | 更高阶推理模型 |
| `opus` | `gemini/gemini-4-neon` | 映射到 Neon |
| `sonnet` | `gemini/gemini-helium` | 映射到 Helium |
| `haiku` | `gemini/gemini-helium` | 映射到 Helium（后台/轻量任务） |

在 `~/.claude/settings.json` 的 `env` 字段中仅管理以下 7 个键，修改前会自动生成 `~/.claude/settings.json.bak.<时间戳>` 备份，且不会覆盖 `theme` 等其他设置：

- `ANTHROPIC_BASE_URL`（默认 `http://127.0.0.1:4000`）
- `ANTHROPIC_AUTH_TOKEN`（自动生成的本地 `LITELLM_MASTER_KEY`）
- `CLAUDE_CODE_ENABLE_GATEWAY_MODEL_DISCOVERY`（设为 `"1"`，启用 `/model` 动态发现）
- `ANTHROPIC_MODEL`（可在 `./setup.sh` 选择 `gemini-helium` 或 `gemini-4-neon`）
- `ANTHROPIC_DEFAULT_OPUS_MODEL`（`gemini-4-neon`）
- `ANTHROPIC_DEFAULT_SONNET_MODEL`（`gemini-helium`）
- `ANTHROPIC_DEFAULT_HAIKU_MODEL`（`gemini-helium`）

## 升级与已知说明

- 升级 LiteLLM：执行 `./install.sh --upgrade` 后再执行 `systemctl --user restart claude-gemini-proxy.service`（或 `./stop.sh && ./start.sh`）。
- 在 `litellm 1.114.2` 中：
  - `gemini/gemini-4-neon` 已收录在内置 `model_cost` 表中（1M 上下文、工具调用、推理、`xhigh`）。
  - `gemini/gemini-helium` 暂未收录进内置 `model_cost`（仅影响内置费用统计），但其 `is_gemini_3_or_newer` 判断为 `True`（自动启用 `thinking_level` 与 `thought_signature`），且 `get_supported_openai_params` 与 `gemini-4-neon` 一致（包含 `tools`、`tool_choice`、`parallel_tool_calls`、`reasoning_effort`、`thinking`）。

## 常见问题

### 启动退出码 `78`

`.env` 中的 `GEMINI_API_KEY` 仍是占位符或缺失。运行 `./setup.sh` 填入真实 Key 即可。systemd 已配置 `RestartPreventExitStatus=78`，不会死循环重启。

### 端口被占用

运行 `./setup.sh` 将端口改为其他空闲值（如 `4001`），脚本会同步更新 `.env`、`PROXY_PORT` 与 `~/.claude/settings.json` 中的 `ANTHROPIC_BASE_URL`。

### 服务未响应或上游报错

```bash
./status.sh --logs
# 或持续跟踪日志
journalctl --user -u claude-gemini-proxy.service -f
```

### 回滚或卸载

```bash
./uninstall.sh
```

脚本会停用并删除 `~/.config/systemd/user/claude-gemini-proxy.service`，并仅从 `~/.claude/settings.json` 删除上述 7 个环境变量（同时先创建 `.bak.uninstall.<时间戳>` 备份）。若要彻底删除 `.env` 和 `venv/`，使用 `./uninstall.sh --purge`。

## 安全说明

- `GEMINI_API_KEY` 通过 `./setup.sh` 隐藏输入（`read -rsp`）并原子写入 `.env`（权限 `600`），不会进入 `~/.bash_history`。
- 代理默认仅监听 `127.0.0.1`，并强制校验随机生成的 `LITELLM_MASTER_KEY`；不要将 `PROXY_HOST` 改为 `0.0.0.0` 暴露到公网或不可信局域网。
- 本目录 `.gitignore` 已忽略 `.env`、`venv/`、`*.log` 与 `*.bak*`，提交前请确认 `git status` 中未包含任何密钥文件。
