# 模型管理命令行使用说明（`./model.sh`）

根目录 `./model.sh`（实现位于 `llm_framework/model_cli.py`）提供统一的命令行入口，覆盖**模型列表与参数检视、在线模型搜索、后台下载、无感切换本地模型与代理路由、一次性绑定 Pi** 等全部日常运维操作。

所有可选模型模板均遵循 [RFC-0001 模型配置命名规范](rfc-0001-model-naming.md)（`configs/.env.<推理服务>-<参数量>-<推测解码>`）。

---

## 命令速查表

| 命令 | 作用 |
| --- | --- |
| `./model.sh list [--json]` | 列出全部已支持的本地模型模板（`configs/`）与代理模型（`proxy/`），含上下文、最大单次输出、推测解码、KV 量化、视觉/动态视频状态与本地缓存状态 |
| `./model.sh show [名称] [--json]` | 留空查看当前激活根 `.env` 的完整参数、服务实时状态、代理路由与 Pi 默认模型；指定 `<名称>` 时查看对应 `configs/.env.<名称>` 模板参数 |
| `./model.sh search <关键词> [选项]` | 在线搜索 Hugging Face Hub 模型，列出智能测试得分、参数量与权重大小、是否无审查、是否带随机猜测头、RFC-0001 命名及一键后台下载命令 |
| `./model.sh download <名称\|@编号> [选项]` | 在后台静默下载指定模板或搜索结果（不中断当前运行的服务，支持断点续传） |
| `./model.sh delete <名称> [选项]` | 彻底删除模型已下载文件、独占共享 blob、伴随视觉/草稿缓存、下载日志、配置模板与 Pi 直连条目（还原到下载前状态；支持 `--dry-run`、`--cache-only`、`--config-only`、`-y`） |
| `./model.sh status [名称]` | 查看后台下载落盘进度、最近日志与当前本地推理服务运行状态 |
| `./model.sh logs <名称> [-n 行数] [-f]` | 查看或实时跟踪指定模型的后台下载日志 |
| `./model.sh cancel <名称>` | 取消运行中的后台下载任务（保留已下载分片，后续可断点续传） |
| `./model.sh switch <名称> [选项]` | 备份 `.env` 并保留私有 `HF_TOKEN`/`HF_ENDPOINT`/`HF_HOME`，停止旧服务、启动新模型并自动刷新 `proxy/` 元数据 |
| `./model.sh test [名称] [选项]` | 对当前运行或指定本地模型执行稳定性与性能基准测试（支持 `--mode quick\|standard\|stress`、`--target-tokens`、`--switch`、`--output`、`--json`） |
| `./model.sh use <proxy参数...>` | 透传给 `./proxy/switch.sh` 切换逻辑别名（如 `local-llm`、`gemini-helium`、`--all gemini-4-neon`） |
| `./model.sh pi-bind` | 一次性将 `~/.pi/agent/settings.json` 的默认模型绑定到 `proxy/default`，后续切模型与改上下文均无需修改 Pi 配置 |
| `./model.sh completion [bash\|zsh] [--install]` | 输出或安装 `./model.sh` 的 Shell Tab 自动补全脚本（补全子命令、RFC-0001 模型名、选项、`@N` 搜索编号与代理模型） |

> **简写规则**：所有 `<名称>` 参数均支持唯一关键字匹配（例如 `basalt` 匹配 `basalt-30b-dflash2`、`27b` 匹配 `llama-27b-mtp`、`9b` 匹配 `llama-9b-no`）；若匹配多个模板会明确列出候选并报错，不会静默猜测。

---

## 常用场景示例

### 1. 列出已支持的模型与核心参数

```bash
./model.sh list          # 表格展示所有本地模板与 proxy 已启用模型
./model.sh list --json   # 机器可读 JSON 输出
```

表格字段说明：
- `*` 标记：当前根目录 `.env` 激活的模型配置。
- `上下文` / `最大输出`：提取自 `BACKEND_ARGS` 与 `proxy` 推导规则（`basalt`/`llama` 最高 `256K` 跟随上下文，其余本地后端默认 `min(ctx, 64K)`，也可在 `proxy/.env` 用 `LOCAL_LLM_MAX_TOKENS` 覆盖）。
- `视觉/视频`：区分 `动态图+视频`（Basalt `--vision dynamic` 且系统已装 FFmpeg）、`动态图(缺FFmpeg)`（图片可用、视频需装 FFmpeg）、`仅图片`（`llama.cpp --mmproj`）、`关`（`muse --serve` 或未开视觉）。

### 2. 查看当前配置或指定模板的完整运行参数

```bash
./model.sh show                 # 查看当前激活 .env + 实时服务状态 + proxy 路由 + Pi 默认模型
./model.sh show basalt          # 切换前预览 basalt-30b-dflash2 的全部参数
./model.sh show llama-9b-no     # 预览 llama-9b-no 的全部参数
./model.sh show --json          # 导出当前激活配置与路由的 JSON 摘要
```

展示内容包括：模型仓库、推理服务、权重文件、监听地址与服务运行状态、本地缓存状态、上下文长度、最大单次输出及推导来源、推测解码（猜测头）、KV Cache 量化、视觉/图片输入、**动态视频支持（自动检测系统 FFmpeg `libavformat.so.60`–`63`）**、显存与并发参数、思考/推理控制、采样参数及原始 `BACKEND_ARGS`。

### 3. 搜索新模型并按编号后台下载

```bash
# 搜索 Hugging Face 模型（按后端/排序过滤）
./model.sh search "muse glimmer 30b" --backend basalt -n 5
./model.sh search "qwen3.8 27b" --backend llama --sort likes -n 5

# 根据搜索结果编号 @1 自动按 RFC-0001 生成 configs/.env.<规范名> 并启动后台下载
./model.sh download @1

# 若同一仓库包含多档量化权重，可用 --file 指定具体文件，用 --as 指定合规 RFC-0001 变体名
./model.sh download @1 --file Muse-Glimmer-1.5-30B-Unbound-STQ-2.50bpw-Attn3.00.basalt \
  --as basalt-30b-dflash2-stq25

# 也可以搜索并直接触发后台下载
./model.sh search "muse glimmer 30b" --backend basalt --download 3
```

说明：
- 智能测试得分直接解析自模型卡 `model-index` 与 `README.md` 评测表，未公布的指标如实显示 `未标注`，绝不捏造。
- 自动过滤 Linux/NVIDIA 不可用的 Apple MLX 仓库（除非搜索词显式包含 `mlx`）。
- 搜索结果缓存在 `.venv/.llm-framework/search-results.json`（不含任何密钥）；使用 `@1` 避免 bash/zsh 把 `#1` 当作注释。

### 4. 后台下载管理与零配置切换

```bash
./model.sh download basalt-30b-dflash2   # 后台下载已有模板（不中断当前服务）
./model.sh status                        # 查看全部下载进度与当前服务状态
./model.sh logs basalt-30b-dflash2 -f    # 实时跟踪下载日志
./model.sh cancel basalt-30b-dflash2     # 取消下载（保留已落盘分片）
./model.sh delete muse-30b-dflash2 --dry-run      # 预览删除将清理的文件与可释放空间
./model.sh delete muse-30b-dflash2 --cache-only   # 仅清理本地权重缓存，保留配置模板
./model.sh delete muse-30b-dflash2 -y             # 删除本地缓存与配置模板（跳过确认）

./model.sh pi-bind                       # 一次性将 Pi 默认模型绑定到 proxy/default
./model.sh switch basalt-30b-dflash2     # 停旧启新并自动刷新 proxy（Pi 无需改配置）
./model.sh switch llama-27b-mtp --no-start  # 仅切 .env 与 proxy，稍后手动 ./start.sh
./model.sh use gemini-helium             # 保留本地服务，仅把代理 default 路由切到云端
```

### 5. 模型稳定性与性能基准测试（`./model.sh test`）

```bash
./model.sh test                              # 默认 standard 模式：代码吞吐/推理数学/工具调用/多模态视觉/按配置上下文自动生成 2 的指数幂长上下文召回（16K/32K/64K/128K/256K/512K/1M…，最小 16K、不封顶）/最大上下文 5 轮连续稳定性测试/代理端到端
./model.sh test --mode quick                 # 快速烟测（约 15-30 秒：接口+代码+推理+工具+代理）
./model.sh test --mode stress                # 高上下文持续多轮 KV 压测（自动按配置上下文 80% 标定，测 5%/50%/95% 深度召回+长输出+工具+显存回收）
./model.sh test basalt-30b-dflash2 --switch  # 若目标模型未运行则自动切换启动后再测试
./model.sh test --mode stress --target-tokens 245760 --output docs/test/custom-stress.json
```

### 6. 开启 Tab 自动补全（Bash / Zsh）

```bash
# 一次性安装到当前用户的 bash-completion 目录（幂等）
./model.sh completion --install

# 在当前已打开的终端立即生效（新开终端会自动加载）
source ~/.local/share/bash-completion/completions/model.sh
```

开启后支持：
- `./model.sh <Tab>`：补全全部公开子命令（`list`/`show`/`search`/`download`/`delete`/`status`/`logs`/`cancel`/`switch`/`test`/`use`/`pi-bind`/`completion`）。
- `./model.sh switch <Tab>` / `show <Tab>` / `test <Tab>` / `delete <Tab>`：自动补全 `configs/` 下全部 RFC-0001 模型名（跳过 `.env.example` 与 `*.bak`）。
- `./model.sh test --mode <Tab>`：自动补全 `quick`、`standard`、`stress`。
- `./model.sh download <Tab>`：同时补全模型名与最近搜索结果 `@1`、`@2`…。
- `./model.sh search --backend <Tab>` / `./model.sh use <Tab>`：补全后端名与 `proxy/` 已启用模型名。
- Zsh 用户可执行 `./model.sh completion zsh --install` 并在 `~/.zshrc` 中 `source ~/.zsh/completions/model.sh.zsh`。
