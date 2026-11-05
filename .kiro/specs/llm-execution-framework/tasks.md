# Implementation Plan: LLM 执行框架（llm-execution-framework）

## Overview

用 Python 按设计文档实现 Framework：Config_Loader → 输出脱敏 → Backend_Adapter 与 Adapter_Registry → install_info → Model_Downloader → Service 代理 → 进程管理 → `app.main` → `start.sh` → README → 测试覆盖检查 → 集成测试。每一步都基于前一步，并在同一步写测试。每个阶段之后有检查点：运行测试、在 `docs/plan/progress.md` 记录、提交。

全部任务遵守以下约定：

- 测试是必需的，没有可选任务。测试用 pytest，属性测试用 hypothesis。
- 每个测试的 docstring 写出它验证的全部验收标准编号（格式 `需求号.条号`，例如 `1.10`），并说明被测行为为什么重要（需求 7.6；AGENTS.md 第 9 节）。
- 每个属性测试用 `@settings(max_examples=100)`，测试前写注释 `# Feature: llm-execution-framework, Property <编号>: <属性标题>`。
- 用 `.venv-test/bin/pytest` 运行测试（任务 1.1 创建 `.venv-test`）。
- 只实现需求和设计中的内容（AGENTS.md 第 2 节）。设计没有写明的接口细节，按本文档的说明实现，并在 `docs/plan/progress.md` 记录决定。
- 检查点的步骤：运行 `.venv-test/bin/pytest`，确认全部通过；在 `docs/plan/progress.md` 记录本阶段改了什么、验证了什么（测试数量、耗时、遗留问题）；提交代码，提交信息写清楚改动（AGENTS.md 第 13、17 节）。
- 测试计划和验证报告放在 `docs/test/`。spec 文件留在 `.kiro/specs/`，不移动。

与参考顺序和设计的差异：

- `.env.example` 与 Config_Loader 一起创建（任务 2.9）。原因：1.16 要求 Config_Loader 只读取 Env_Example 列出的 Config_Item，测试要比较 `CONFIG_KEYS` 与 `.env.example`；`start.sh` 的测试也要复制 `.env.example`。README 仍在 `start.sh` 之后编写。
- 增加三个设计没有列出的测试文件：`tests/test_install_info.py`、`tests/test_process_tree.py` 和 `tests/support/check_suite.py`。前两个使 install_info 和进程树在端到端测试之前得到验证；第三个把 7.2、7.3、7.10、7.11、7.12 的检查保存为可以重复运行的脚本（AGENTS.md 第 13 节）。

本轮更新（2026-11-01，任务 22 至 25）：

任务 1 至 21 已完成。requirements.md 和 design.md 更新了以下内容：3.12、3.13（显存比例参数的识别，假设 12）；3.14（关闭 vLLM 的使用统计）；6.9、6.12、6.13、6.14（README）；7.10、7.14（代理变量）。design.md 还记录了一个不符合 4.7 的代码缺陷，以及"未核实的内容"第 1 至 7 项的验证方法。任务 22 整理仓库并提交 spec 文档，任务 23 修改代码，任务 24 逐项验证"未核实的内容"，任务 25 是最终检查点。约定：

- 上面的约定继续适用（docstring 写验收标准编号、属性测试的设置、用 `.venv-test/bin/pytest`、检查点的步骤）。设计章节的名称按更新后的 design.md。
- 除了 22.1 和 22.2，任务 22 至 25 严格按编号顺序执行，每个 wave 只有一个任务。原因：它们修改相同的文件（tasks.md、`docs/plan/progress.md`、`docs/test/` 中的报告、测试文件），并且使用同一个 GPU、8000 端口和 docker。
- 任务 22.1 是唯一允许使用 `git commit --amend` 的任务（用户已同意），必须在任何新的提交之前执行。其他任务都创建新的提交。
- 从任务 22.3 起，`tasks.meta.json`（任务工具的状态文件）由 git 跟踪。之后的每次提交都同时提交 tasks.md 和 `tasks.meta.json` 的当前内容。
- requirements.md 已有 3.14，所以在任务 23.2 完成之前，`tests/test_meta.py` 因为没有测试覆盖 3.14 而失败。这是预期的结果；任务 23.6 要求全部测试通过。
- 长时间运行的命令（`check_suite.py`、`./start.sh`、`pytest -m integration`、验证脚本）在后台运行，日志写到仓库之外，然后轮询日志和进程状态。

验证任务的公共要求（任务 24.1 至 24.7）：

- 脚本保存在 `tests/manual/`。文件名不以 `test_` 开头，也不以 `_test.py` 结尾，所以 pytest 不收集它们。结果写进 `docs/test/verification-report.md`（任务 24.1 创建）。
- 开始前和结束后检查并记录：没有 `start.sh`、`llm_framework`、vLLM（包括 `EngineCore`）或 `transformers serve` 进程；8000 端口空闲；`nvidia-smi` 报告的已用显存和计算进程；`.env`、`.env.example` 的 SHA-256 没有变化。使用 docker 的任务另外确认没有名称以 `llmfw-verify-` 开头的容器。
- 使用 GPU 的任务（24.4 至 24.7）开始前确认空闲显存约占总显存的 70% 以上。不足时停下来报告，不要结束不是本任务启动的进程。
- 临时文件放在 `mktemp -d` 创建的目录中，任务结束时删除，报告写明删除了什么。验证脚本不创建、修改或删除用户的缓存和配置（`~/.cache`、`~/.config/vllm`、`~/.triton`、`~/.nv`、`/tmp/torchinductor_<用户名>` 等）。任务 24.6、24.7 按 design.md 把这些缓存改到临时目录。任务 24.4、24.5 按 design.md 在真实环境中运行 Backend（与集成测试相同），Backend 可能读写自己的缓存：开始前和结束后记录这些目录的修改时间，报告写明有没有变化。
- "不符合预期"的结果也是有效的结果：记录事实，不要为此修改产品代码、requirements.md 或 design.md（design.md 由任务 24.8 统一更新），在任务的返回信息中写明，由用户决定。例如：`hf_xet` 的网络错误被分为 `OTHER`；vLLM 的 `get_ip()` 对 UDP socket 调用 `connect`；FlashInfer 因系统 `nvcc` 12.0 失败。只有修复验证脚本自己的错误时才修改代码。
- 验证方法在本机不能执行时（例如不能拉取镜像、权限不足、网络不通），除了 design.md 写明的备用方法，不要改用其他方法：记录原因，停下来询问用户。
- 不运行 `vllm download-kernels`，不修改系统设置，不使用 sudo。
- 每个验证任务提交自己的脚本、报告内容、tasks.md 和 `tasks.meta.json`。

## Tasks

- [x] 1. 初始化仓库、项目骨架和测试基础
  - [x] 1.1 初始化 git 仓库和项目骨架
    - 先运行 `git config user.name` 和 `git config user.email`。任何一个没有值时，停下来询问用户；不要修改 git 配置。
    - 运行 `git init`。
    - 创建空的包文件：`llm_framework/__init__.py`、`llm_framework/backends/__init__.py`、`tests/__init__.py`、`tests/support/__init__.py`。
    - 创建 `pyproject.toml`，只写 `[tool.pytest.ini_options]`：`testpaths = ["tests"]`、`pythonpath = ["."]`、`markers = ["integration: 需要 NVIDIA GPU、网络和真实模型"]`、`addopts = "-m 'not integration'"`。
    - 创建 `requirements-test.txt`：`pytest==9.2.0`、`hypothesis==6.170.13`、`openai==3.41.0`、`huggingface_hub==2.3.0`。
    - 创建 `.gitignore`：`.env`、`.venv/`、`.venv-test/`、`__pycache__/`、`.pytest_cache/`、`.hypothesis/`。不要写会匹配 `.env.example` 的模式（例如 `.env*`）。
    - 运行 `python3 -m venv .venv-test` 和 `.venv-test/bin/pip install -r requirements-test.txt`。安装失败（例如某个版本不存在）时，停下来询问用户，不要自行改版本。
    - _Requirements: 1.7, 7.1, 7.8_
    - 设计：Architecture「文件结构」；Components and Interfaces 第 10 节

  - [x] 1.2 编写 `tests/conftest.py` 的隔离部分
    - 模块被导入时（早于任何测试模块导入 `huggingface_hub`）：先保存一份原始环境变量的副本（任务 20.1 的集成测试使用）；再删除 8 个 Config_Item 和全部 `HF_*`、`HUGGING_FACE_*` 环境变量；把 `HF_HOME` 设为会话临时目录。
    - 公用函数：`free_port()` 绑定 `("127.0.0.1", 0)` 取得端口，从不使用 8000；一个返回已关闭端口地址的函数；`child_env(**overrides)` 从净化后的环境构造子进程环境变量，总是显式设置全部 8 个 Config_Item，`HF_ENDPOINT` 默认指向已关闭的端口。
    - autouse fixture：替换 `socket.socket.connect` 和 `connect_ex`，拒绝回环地址（`127.0.0.0/8`、`::1`）和 Unix socket 以外的目标。带 `integration` 标记的测试不启用这个守卫。
    - 会话开始和结束时比较 `.env`、`.env.example` 的存在状态和 SHA-256，不一致时使会话失败。
    - _Requirements: 7.2, 7.10, 7.11_
    - 设计：Testing Strategy「隔离」

  - [x] 1.3 为 7.8 编写测试（`tests/test_static_files.py`）
    - 在临时目录中放入项目的 `pyproject.toml`、一个普通测试和一个 `@pytest.mark.integration` 测试。用子进程运行不带参数的 `pytest`，检查只执行了普通测试；运行 `pytest -m integration`，检查只执行了 integration 测试。
    - docstring 说明原因：Integration_Test 需要 GPU 和网络，默认执行会使没有 GPU 的机器上的 `pytest` 失败。
    - _Requirements: 7.8_
    - 设计：Components and Interfaces 第 10 节「`pyproject.toml`」

- [x] 2. Config_Loader 与 `.env.example`
  - [x] 2.1 实现 `llm_framework/config.py`
    - 实现 `PROJECT_ROOT`（`llm_framework` 包的上一级目录，`install_info` 和 `app` 共用）、`CONFIG_KEYS`、`DEFAULTS`、`Config`（`values`、`port_number` 和辅助属性）、`EnvSyntaxError`、`ConfigError`、`parse_env_text`、`is_valid_host`、`resolve`、`load_config`、`format_effective_config`。
    - 只导入标准库。按设计第 1 节逐条实现解析、生效值和校验规则。IPv4 用自己的检查；IPv6 先排除含 `%` 的值，再用 `ipaddress.IPv6Address`。
    - 错误信息按设计中的示例格式（`[llm-framework] 配置错误：...`），一次报告全部值错误；错误信息不含无效行的内容，也不含 `HF_TOKEN` 的值。
    - _Requirements: 1.8, 1.9, 1.10, 1.11, 1.12, 1.13, 1.14, 1.16, 1.17, 1.18, 1.19_
    - 设计：Components and Interfaces 第 1 节；Data Models「Config」

  - [x] 2.2 编写 Property 1 的属性测试（`tests/test_config.py`）
    - **Property 1: Env_File 解析往返**
    - **Validates: Requirements 1.8, 1.16**
    - 设计：Correctness Properties「Property 1」

  - [x] 2.3 编写 Property 2 的属性测试（`tests/test_config.py`）
    - **Property 2: 无效行被拒绝且不输出内容**
    - **Validates: Requirements 1.18**
    - 设计：Correctness Properties「Property 2」

  - [x] 2.4 编写 Property 3 的属性测试（`tests/test_config.py`）
    - **Property 3: 生效值解析**
    - **Validates: Requirements 1.9, 1.10, 1.12, 1.13, 1.17**
    - 设计：Correctness Properties「Property 3」

  - [x] 2.5 编写 Property 4 的属性测试（`tests/test_config.py`）
    - **Property 4: PORT 校验**
    - **Validates: Requirements 1.11**
    - 设计：Correctness Properties「Property 4」

  - [x] 2.6 编写 Property 5 的属性测试（`tests/test_config.py`）
    - **Property 5: 生效配置输出**
    - **Validates: Requirements 1.14**
    - 设计：Correctness Properties「Property 5」

  - [x] 2.7 编写 Property 14 的属性测试（`tests/test_config.py`）
    - **Property 14: HOST 校验**
    - **Validates: Requirements 1.19**
    - 包括设计中列出的特例：`127.0.0.1`、`0.0.0.0`、`::1`、`::`、`0:0:0:0:0:0:0:0` 为真；`010.0.0.1`、`127.0.0`、`localhost`、`fe80::1%eth0` 为假。
    - 设计：Correctness Properties「Property 14」

  - [x] 2.8 编写 Config_Loader 的示例测试（`tests/test_config.py`）
    - 只覆盖属性测试覆盖不到的情况：Env_File 不是有效的 UTF-8 时报告行号、不输出内容（1.8）；行尾 `\r` 按空白处理（1.8）；Env_File 不存在时只用环境变量；`HOST` 无效时错误信息含 `HOST` 的值（1.19）；多个值错误一次报告（1.10、1.11）。
    - _Requirements: 1.8, 1.10, 1.11, 1.19_
    - 设计：Components and Interfaces 第 1 节

  - [x] 2.9 创建 `.env.example`
    - 内容按设计第 10 节：8 个 Config_Item 按 `CONFIG_KEYS` 的顺序排列，每个 Config_Item 的上一行是简体中文注释；`MODEL_ID=Qwen/Qwen2.5-0.5B-Instruct`、`BACKEND=vllm`、`HOST=127.0.0.1`、`PORT=8000`。
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6_
    - 设计：Components and Interfaces 第 10 节「`.env.example`」；关键设计决定 8

  - [x] 2.10 为 Env_Example 和 `.gitignore` 编写测试（`tests/test_static_files.py`）
    - 1.1：文件存在。1.2：恰好 8 个 KEY，每个写成一行、只出现一次，顺序和名称与 `config.CONFIG_KEYS` 相同（同时验证 1.16）。1.3：每个 KEY 的上一行以 `#` 开头并含中文字符。1.4：四个 KEY 写成 `KEY=`。1.6：`BACKEND`、`HOST`、`PORT` 的值。
    - 1.7：用 `git check-ignore` 确认 `.env` 被忽略、`.env.example` 不被忽略。测试不创建 `.env`（7.11）。
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.6, 1.7, 1.16_
    - 设计：Testing Strategy「覆盖矩阵」

- [x] 3. 输出脱敏
  - [x] 3.1 实现 `llm_framework/redact.py`
    - 实现 `redact`、`RedactingStream`、`install`。只导入标准库。`HF_TOKEN` 不为空时就启用脱敏，不论长度；受保护值是其他 7 个 Config_Item 的生效值；排除优先于保护。
    - _Requirements: 1.15_
    - 设计：Components and Interfaces 第 2 节；关键设计决定 7

  - [x] 3.2 编写 Property 6 的属性测试（`tests/test_redact.py`）
    - **Property 6: token 脱敏**
    - **Validates: Requirements 1.15**
    - 生成的 token 要包括有自重叠的 token。
    - 设计：Correctness Properties「Property 6」

  - [x] 3.3 编写 `RedactingStream` 和 `install` 的示例测试（`tests/test_redact.py`）
    - `install` 之后，写到 `sys.stdout`、`sys.stderr` 的内容和之后新建的 `logging.StreamHandler` 的输出都不含 token（第三方库的日志就是这样写出的）；`flush`、`isatty`、`fileno`、`encoding` 转发给原来的流；`HF_TOKEN` 为空时输出不变。
    - 测试用 `monkeypatch` 替换 `sys.stdout`、`sys.stderr`，结束后恢复。
    - _Requirements: 1.15_
    - 设计：Components and Interfaces 第 2 节

- [x] 4. 检查点：配置与脱敏
  - 确认全部测试通过；有问题时询问用户。
  - 按 Overview 中检查点的步骤记录和提交。这是第一次提交，包括 `AGENTS.md` 和 `.kiro/specs/llm-execution-framework/`（任务 18.1 的测试读取其中的 `requirements.md`）。

- [x] 5. Backend_Adapter 与 Adapter_Registry
  - [x] 5.1 实现 `llm_framework/backends/base.py`
    - 实现 `LaunchSpec`、`BackendAdapter` 协议、`BackendArgsError`、`split_backend_args`。`split_backend_args` 对为空的值（1.17 的定义）返回空列表，否则调用 `shlex.split(value, comments=False, posix=True)`；`ValueError` 转换为 `BackendArgsError`，信息含 `BACKEND_ARGS` 的值和原因。
    - _Requirements: 3.5, 3.6, 3.10_
    - 设计：Components and Interfaces 第 3 节

  - [x] 5.2 实现 `vllm_adapter.py` 和 `transformers_adapter.py`（`llm_framework/backends/`）
    - 按设计第 3 节的表格实现 `name`、`requirements` 和 `launch_spec()`。可执行文件位于 `Path(sys.executable).parent`；`backend_args` 放在模型路径之后、Framework 自己的参数之前；Backend 只监听 `127.0.0.1`。
    - vllm 适配器实现 `gmu_default`：`backend_args` 中没有等于 `--gpu-memory-utilization` 或以 `--gpu-memory-utilization=` 开头的元素时，在模型路径之后、`backend_args` 之前加入 `--gpu-memory-utilization`、`0.7`。
    - 不导入 `vllm`、`transformers`、`torch`。
    - _Requirements: 3.1, 3.4, 3.5, 3.9, 3.12, 3.13_
    - 设计：Components and Interfaces 第 3 节；关键设计决定 8

  - [x] 5.3 编写 Property 11 的属性测试（`tests/test_backend_args.py`）
    - **Property 11: BACKEND_ARGS 往返**
    - **Validates: Requirements 3.5, 3.6**
    - 注意：Property 11 写于 3.12 之前。对 vllm 适配器，L 段紧跟在模型路径和 `gmu_default`（L 中没有显存参数时是 `--gpu-memory-utilization`、`0.7`）之后，不是紧跟在模型路径之后。测试按 3.12 检查，并在 `docs/plan/progress.md` 记录这个差异。
    - 设计：Correctness Properties「Property 11」「Property 15」

  - [x] 5.4 编写 Property 15 的属性测试（`tests/test_backend_args.py`）
    - **Property 15: vllm 默认显存参数与 BACKEND_ARGS 顺序**
    - **Validates: Requirements 3.12, 3.13**
    - 生成的 L 要包括含 `--gpu-memory-utilization` 和 `--gpu-memory-utilization=<值>` 的列表。
    - 设计：Correctness Properties「Property 15」

  - [x] 5.5 编写 `split_backend_args` 和显存参数的示例测试（`tests/test_backend_args.py`）
    - 引号没有闭合、末尾是单个反斜杠时，错误含 `BACKEND_ARGS` 的值和原因（3.10）；只含空白时返回空列表；`$HOME`、`*`、`$(date)` 原样保留（3.5）。
    - `--gpu-memory-utilization=0.5` 不产生默认参数（3.13）；下划线写法 `--gpu_memory_utilization 0.5` 仍产生默认参数，并且用户的参数排在默认参数之后（3.12；设计"发现的需求问题"第 12 条）。
    - _Requirements: 3.5, 3.10, 3.12, 3.13_
    - 设计：Components and Interfaces 第 3 节

  - [x] 5.6 实现 `llm_framework/registry.py`
    - 实现 `AdapterRegistry`（`register`、`get`、`names`）、`DuplicateAdapterError`、`UnknownBackendError` 和 `DEFAULT_REGISTRY`。`DEFAULT_REGISTRY` 只登记 vllm 和 transformers 两个适配器。只导入标准库。
    - _Requirements: 3.1, 3.2, 3.3, 3.8, 3.11_
    - 设计：Components and Interfaces 第 3 节

  - [x] 5.7 编写 Property 10 的属性测试（`tests/test_registry.py`）
    - **Property 10: 登记表行为与字典模型一致**
    - **Validates: Requirements 3.2, 3.3, 3.8, 3.11**
    - 设计：Correctness Properties「Property 10」

  - [x] 5.8 编写 Adapter_Registry 的示例测试（`tests/test_registry.py`）
    - `DEFAULT_REGISTRY.names()` 恰好是 `["transformers", "vllm"]`，两个名称分别对应 vllm 和 transformers 适配器（3.1）。
    - _Requirements: 3.1_
    - 设计：Components and Interfaces 第 3 节

  - [x] 5.9 编写两个生产适配器的示例测试（`tests/test_adapters.py`）
    - 3.4：`argv` 使用传入的本地模型目录；vllm 带 `--served-model-name <MODEL_ID>`，`upstream_model` 等于 `MODEL_ID`；transformers 的 `upstream_model` 等于 `str(model_dir)`；两者都带 `--host 127.0.0.1` 和内部端口，并且这些参数排在 `backend_args` 之后。
    - 3.9：在子进程中导入 `llm_framework.registry` 并调用两个适配器的 `launch_spec()`，然后检查 `sys.modules` 中没有 `vllm`、`transformers`、`torch`。
    - _Requirements: 3.4, 3.9_
    - 设计：Components and Interfaces 第 3 节

- [x] 6. install_info
  - [x] 6.1 实现 `llm_framework/install_info.py`
    - 实现 `CORE_REQUIREMENTS = ("huggingface_hub==2.3.0",)` 和 `main(env_file, registry)`，并支持 `python -m llm_framework.install_info`。
    - 成功时向 stdout 输出：第 1 行是 `BACKEND` 的生效值，之后每行一个依赖（先 `CORE_REQUIREMENTS`，后适配器的 `requirements`），退出码 0。失败时向 stderr 输出与 Framework 相同的错误，退出码 1。
    - 只导入标准库；不输出 `HF_TOKEN`；不访问网络。
    - _Requirements: 1.9, 3.3, 5.2, 5.6_
    - 设计：Components and Interfaces 第 4 节

  - [x] 6.2 编写 install_info 的测试（`tests/test_install_info.py`）
    - 输出格式正确；进程环境变量中的 `BACKEND` 覆盖 Env_File 的值（1.9）；`BACKEND` 为空或未登记时退出码为 1，stderr 含名称、值和全部已登记名称（1.10、3.3）；输出不含 `HF_TOKEN` 的值。
    - 在子进程中导入 `llm_framework.install_info` 后，`sys.modules` 中只有标准库模块（`sys.stdlib_module_names`）和 `llm_framework` 的模块。原因：`start.sh` 第 (4) 步在安装依赖之前运行它（5.2、3.9）。
    - 测试只用临时 Env_File（`main(env_file=...)`），不读取项目根目录的 `.env`（7.10）。
    - _Requirements: 1.9, 1.10, 3.3, 3.9, 5.2, 5.6_
    - 设计：Components and Interfaces 第 4 节

- [x] 7. 检查点：适配层与 install_info
  - 确认全部测试通过；有问题时询问用户。
  - 按 Overview 中检查点的步骤记录和提交。

- [x] 8. Model_Downloader
  - [x] 8.1 实现 `llm_framework/downloader.py` 的纯函数
    - 实现 `DEFAULT_ENDPOINT`、`HUB_TIMEOUT_S`、`WEIGHT_EXTENSIONS`、`hub_address`、`select_download_set`、`FailureKind`、`classify_failure`、`uses_complete_copy`、`failure_message`。
    - `classify_failure` 只看异常类型和 HTTP 状态码，不看错误信息文本（AGENTS.md 第 5 节）。`huggingface_hub` 只在函数内导入。
    - _Requirements: 2.4, 2.5, 2.6, 2.8, 2.9, 2.10, 2.11, 2.12_
    - 设计：Components and Interfaces 第 5 节「`select_download_set`」「`classify_failure`」；关键设计决定 6

  - [x] 8.2 编写 Property 7 的属性测试（`tests/test_download_set.py`）
    - **Property 7: Download_Set 选择规则**
    - **Validates: Requirements 2.5, 2.6**
    - 设计：Correctness Properties「Property 7」

  - [x] 8.3 编写 Property 8 的属性测试（`tests/test_downloader.py`）
    - **Property 8: 按状态码分类，HTTP 错误不回退**
    - **Validates: Requirements 2.8, 2.9, 2.12**
    - 设计：Correctness Properties「Property 8」

  - [x] 8.4 实现 Complete_Copy 记录（`llm_framework/downloader.py`）
    - 实现 `CompleteCopy`、`write_complete_copy`（先写临时文件，再 `os.replace`）和 `find_complete_copy`。记录路径和格式按 Data Models「Complete_Copy 记录」；无法解析的记录被忽略。
    - _Requirements: 2.10, 2.15_
    - 设计：Components and Interfaces 第 5 节「Complete_Copy 记录」；Data Models

  - [x] 8.5 编写 Property 9 的属性测试（`tests/test_downloader.py`）
    - **Property 9: Complete_Copy 选择**
    - **Validates: Requirements 2.10, 2.15**
    - 设计：Correctness Properties「Property 9」

  - [x] 8.6 实现 `ensure_model`（`llm_framework/downloader.py`）
    - 导入 `huggingface_hub` 之前设置 `HF_HOME` 和 `HF_ENDPOINT` 环境变量；`HF_TOKEN` 不为空时传入该字符串，为空时传入 `token=False`；所有调用显式传入 `endpoint=` 和 `cache_dir=`；Model_Cache 路径是绝对路径。
    - 流程按设计中的流程图：`model_info(files_metadata=True, timeout=timeout_s)` → `select_download_set` → 输出要下载的文件数和总大小 → 逐个 `hf_hub_download(revision=<commit 哈希>)` 并输出累计进度 → 检查每个文件存在且大小正确 → 写 Complete_Copy 记录 → 返回 snapshot 目录。
    - 无法连接时用 `find_complete_copy` 回退并输出警告；其他失败抛出带错误信息的异常，由 `app.main`（任务 13.1）输出并以 1 退出。失败时不删除任何文件。
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.7, 2.8, 2.9, 2.10, 2.11, 2.12, 2.13, 2.14, 2.15_
    - 设计：Components and Interfaces 第 5 节「准备环境」「`ensure_model` 的流程」；Error Handling

  - [x] 8.7 实现 HF_Hub 测试替身（`tests/support/fake_hub.py`）
    - 按设计「测试替身」实现：在测试进程的线程中运行，监听 `127.0.0.1:<随机端口>`；提供 `GET /api/models/{repo_id}` 和 `HEAD`、`GET /{repo_id}/resolve/{revision}/{path}`（支持 `Range`）；支持错误状态码模式（可以在 `X-Error-Message` 中回显 `authorization` 头）、单个文件出错模式和接受连接但不响应的模式；记录每个请求的方法、路径和请求头。
    - 先阅读 `.venv-test` 中 `huggingface_hub` 2.3.0 的源代码，确认替身返回的响应头满足普通 HTTP 下载的要求，不返回 Xet 相关的响应头。
    - _Requirements: 7.5_
    - 设计：Testing Strategy「测试替身」

  - [x] 8.8 编写 7.5 列出的 7 个下载场景的测试（`tests/test_downloader.py`）
    - 每个场景一个测试：下载成功（2.1）；Model_Cache 中已有部分文件，包括 `.incomplete` 残留和内容已变化的文件，只请求缺少的文件（2.2）；401（2.8）；403（2.8）；404（2.9）；无法连接且有 Complete_Copy（2.10）；无法连接且没有 Complete_Copy（2.11）。
    - 401、403、404 的测试预先放入 Complete_Copy，检查仍然失败。无法连接用已关闭的端口；警告和错误信息含替身地址。
    - _Requirements: 2.1, 2.2, 2.8, 2.9, 2.10, 2.11, 7.5_
    - 设计：Testing Strategy「覆盖矩阵」

  - [x] 8.9 编写其他下载行为的示例测试（`tests/test_downloader.py`）
    - 2.3：`HF_TOKEN` 不为空时，替身收到的每个请求都带 `authorization` 头。2.13：`HF_TOKEN` 为空时不带 `authorization` 头，即使 `HF_HOME` 下保存了 token 文件。2.4：全部请求发往 `HF_ENDPOINT`。2.7：输出含已下载量和总量。
    - 2.12：替身返回 500 时失败并输出错误原文；Model_Cache 没有写权限时失败。2.14：某个文件出错时，已完整下载的文件仍在 Model_Cache 中。
    - 2.10：替身接受连接但不响应时，用较短的 `timeout_s`（例如 0.5 秒）判定为无法连接。2.11：`HF_ENDPOINT` 为空时 `hub_address()` 返回 `https://huggingface.co`（只测函数，不访问外网）。
    - _Requirements: 2.3, 2.4, 2.7, 2.10, 2.11, 2.12, 2.13, 2.14_
    - 设计：Testing Strategy「覆盖矩阵」；Error Handling「补充说明」

- [x] 9. 检查点：Model_Downloader
  - 确认全部测试通过；有问题时询问用户。
  - 按 Overview 中检查点的步骤记录和提交。

- [x] 10. Service 代理
  - [x] 10.1 实现 `llm_framework/service.py` 的纯函数
    - 实现 `BindPlan`、`resolve_bind`、`format_api_base_url`、`models_payload`、`ErrorReply`（OpenAI 格式的错误回复）和 `prepare_chat_request`。
    - `resolve_bind` 由 HOST 字面量决定地址族，不调用 `getaddrinfo`；`::` 及其等价写法得到 `v6only = 0`，其他 IPv6 地址得到 `v6only = 1`。
    - _Requirements: 4.1, 4.3, 4.5, 4.12, 4.14, 4.15_
    - 设计：Components and Interfaces 第 6 节；Data Models「Service 绑定计划」「Service 的请求和回复」

  - [x] 10.2 编写 Property 12 的属性测试（`tests/test_service.py`）
    - **Property 12: 模型列表只含 MODEL_ID**
    - **Validates: Requirements 4.3**
    - 设计：Correctness Properties「Property 12」

  - [x] 10.3 编写 Property 13 的属性测试（`tests/test_service.py`）
    - **Property 13: 请求模型名检查**
    - **Validates: Requirements 4.12**
    - 设计：Correctness Properties「Property 13」

  - [x] 10.4 编写 Property 16 的属性测试（`tests/test_service.py`）
    - **Property 16: API_Base_URL 格式**
    - **Validates: Requirements 4.5**
    - 设计：Correctness Properties「Property 16」

  - [x] 10.5 实现 `Service` 的绑定和停止（`llm_framework/service.py`）
    - `ThreadingHTTPServer` 子类按 `BindPlan` 设置 `address_family`，用 `bind_and_activate=False` 构造；绑定前设置 `IPV6_V6ONLY` 并用 `getsockopt` 读回；`::` 读回非 0 时按 4.7 失败；`Service.__init__` 中完成绑定和监听，Ready 之前不调用 `serve_forever()`。
    - 绑定失败时抛出的错误含 `HOST`、`PORT` 的值和原因（`strerror`）。实现 `stop()`。
    - _Requirements: 4.1, 4.7, 4.14, 4.15_
    - 设计：Components and Interfaces 第 6 节「绑定」「4.7 的检测」

  - [x] 10.6 实现 `Service.start()` 和请求处理（`llm_framework/service.py`）
    - `protocol_version = "HTTP/1.1"`。`GET /v1/models` 返回 `models_payload()`。`POST /v1/chat/completions` 按设计的 6 个步骤处理：411、400、404，转发到 `127.0.0.1:<upstream_port>`；`text/event-stream` 用 `read1()` 逐块写出并 `flush()`，带 `Connection: close`；上游无法连接或在发送响应头前断开时返回 502；客户端断开时关闭上游连接。其他路径返回 404。
    - _Requirements: 4.2, 4.3, 4.4, 4.12, 4.13_
    - 设计：Components and Interfaces 第 6 节「协议」「`POST /v1/chat/completions`」

  - [x] 10.7 实现 Fake_Backend 服务进程的 HTTP 部分（`tests/support/fake_backend_server.py`）
    - 只用标准库。`/health` 返回 200；`/v1/chat/completions` 返回固定回复 `fake-backend-reply` 的 ChatCompletion JSON，`stream` 为真时返回多个 SSE 数据块；`--no-done` 时流末尾不发 `data: [DONE]`（模拟 transformers serve）；启动时向 stdout 和 stderr 各写一行带时间戳的日志。
    - 用 `parse_known_args` 解析参数（未知参数不报错）。提供一个可以在测试线程中启动服务的函数，供任务 10.8 使用；作为脚本运行时监听 `--port` 指定的端口。
    - _Requirements: 4.4, 4.13, 7.4_
    - 设计：Testing Strategy「测试替身」「Fake_Backend」

  - [x] 10.8 编写 Service 请求处理的示例测试（`tests/test_service.py`）
    - 在测试线程中启动 Fake_Backend 服务作为上游，用 `openai` 客户端访问 Service：`models.list()` 只有 `MODEL_ID`（4.2、4.3）；非流式请求读到 `fake-backend-reply`（4.4）；流式请求读完全部数据块，包括没有 `[DONE]` 的情况（4.13）；模型名不匹配时得到 `NotFoundError`，信息含请求的模型名（4.12）。
    - 400、411、502 和其他路径的 404 回复使用 OpenAI 错误格式。
    - _Requirements: 4.2, 4.3, 4.4, 4.12, 4.13_
    - 设计：Data Models「Service 的请求和回复」

  - [x] 10.9 编写 Service 绑定的示例测试（`tests/test_service.py`）
    - 用临时端口：`127.0.0.1` 拒绝发往 `::1` 的连接，`::1` 拒绝发往 `127.0.0.1` 的连接（4.1）；`0.0.0.0` 接受 `127.0.0.1`、拒绝 `::1`（4.14）；`::` 和 `0:0:0:0:0:0:0:0` 同时接受 `::1` 和 `127.0.0.1`（4.15）。
    - 4.7：端口已被占用（`EADDRINUSE`）、本机没有该地址（例如 `192.0.2.1`，`EADDRNOTAVAIL`）时失败，错误含 `HOST`、`PORT` 的值和原因；用 `monkeypatch` 模拟 `IPV6_V6ONLY` 读回非 0，检查 `::` 失败。
    - 测试环境需要 IPv6 回环地址 `::1`；没有时测试失败，不跳过（7.2）。
    - _Requirements: 4.1, 4.7, 4.14, 4.15_
    - 设计：Testing Strategy「IPv6 测试前提」；Data Models「Service 绑定计划」

- [x] 11. 检查点：Service
  - 确认全部测试通过；有问题时询问用户。
  - 按 Overview 中检查点的步骤记录和提交。

- [x] 12. 进程管理
  - [x] 12.1 实现 `llm_framework/process_tree.py`
    - 实现 `set_child_subreaper`（`ctypes` 调用 `prctl(36, 1)`）、`live_descendants`（读取 `/proc/*/stat`，不计僵尸进程）、`signal_pids`（忽略 `ProcessLookupError`）和 `reap_zombie_children`。
    - _Requirements: 4.10, 4.11_
    - 设计：Components and Interfaces 第 7 节；Architecture「进程模型」

  - [x] 12.2 在 `tests/conftest.py` 中加入进程清理
    - 会话开始时调用 `set_child_subreaper()`；提供一个在 fixture 结束时结束整个进程树的辅助函数；会话结束钩子结束剩余的后代进程，在仍有存活进程时使会话失败。
    - _Requirements: 7.12_
    - 设计：Testing Strategy「隔离」

  - [x] 12.3 编写进程树的测试（`tests/test_process_tree.py`）
    - 在一个子进程中运行检查（避免 `waitpid` 影响 pytest 进程的其他子进程）：成为子进程收养者后，双重 fork 加 `setsid` 产生的孤儿进程能被 `live_descendants` 找到；`signal_pids` 结束它们；`reap_zombie_children` 回收僵尸；之后 `live_descendants` 为空。
    - docstring 说明原因：Backend 的子进程脱离进程组后，Framework 仍要找到并结束它们，否则遗留进程会继续占用 GPU 显存和端口。
    - _Requirements: 4.10, 4.11_
    - 设计：Architecture「进程模型」

  - [x] 12.4 实现 `llm_framework/supervisor.py` 的启动和 Ready 检测
    - 实现 `Timeouts`（默认 20 秒和 30 秒）和 `StopFlag`（信号处理函数只记录信号编号和 `time.monotonic()`，不用锁）。
    - 实现取得内部端口的辅助函数（绑定 `("127.0.0.1", 0)` 后关闭）。设计中的 `Supervisor.__init__` 没有内部端口参数：`app.main` 把同一个端口传给 `launch_spec()` 和 `Supervisor`，实现时增加这个参数，并在 `docs/plan/progress.md` 记录。
    - Backend 的环境变量按 Data Models「Backend_Process 的环境变量」；`Popen(..., stdin=DEVNULL, start_new_session=True)`，不重定向 stdout 和 stderr；可执行文件不存在时输出路径并提示运行 `./start.sh`，返回 1。
    - Ready 检测线程每 0.5 秒请求一次 `health_path`（单次超时 2 秒）；主线程每 0.1 秒轮询，看到 Ready 后调用 `service.start()` 并输出 Ready 行（API_Base_URL 和 `MODEL_ID`）。
    - _Requirements: 3.4, 4.5, 4.6_
    - 设计：Components and Interfaces 第 7 节；Data Models「Backend_Process 的环境变量」「Timeouts」

  - [x] 12.5 实现 `Supervisor` 的退出检测和停止流程（`llm_framework/supervisor.py`）
    - Backend_Process 提前退出时输出退出状态（`退出码 N` 或信号名称），按停止流程结束剩余进程，在 `exit_deadline_s` 内返回 1。
    - 停止流程按设计的 5 个步骤：SIGTERM → 每 0.1 秒检查 `live_descendants` 直到 `stop_grace_s` → 对剩余进程发 SIGKILL → 等到 `exit_deadline_s` 并回收僵尸 → 停止 Service。收到信号时返回 0；到 `exit_deadline_s` 仍有进程时输出警告和 PID（设计"发现的需求问题"第 10 条）。
    - _Requirements: 4.8, 4.9, 4.10, 4.11_
    - 设计：Components and Interfaces 第 7 节「停止流程」；Architecture「运行状态」

  - [x] 12.6 实现 Fake_Backend 适配器和行为参数
    - `tests/support/fake_backend.py`：`name = "fake"`，`requirements = ()`，`argv = [sys.executable, <fake_backend_server.py 路径>, model_dir, *backend_args, "--port", port]`，`upstream_model = model_id`。
    - 在 `tests/support/fake_backend_server.py` 中加入行为参数：`--ready-delay S`、`--exit-after S --exit-code N`、`--kill-self SIG`、`--ignore-sigterm`、`--spawn-child`、`--spawn-orphan`、`--record PATH`（写入 argv、部分环境变量、PID、子进程 PID 和变为健康的时间）。
    - _Requirements: 7.4_
    - 设计：Testing Strategy「测试替身」「Fake_Backend」

- [x] 13. `app.main` 启动编排与端到端测试
  - [x] 13.1 实现 `llm_framework/app.py` 和 `llm_framework/__main__.py`
    - `main(env_file, timeouts, registry)` 按设计第 8 节的 8 个步骤执行：信号处理和子进程收养者 → `load_config` → `redact.install` 并输出 8 行生效配置 → `registry.get` → `split_backend_args` → `Service(HOST, PORT, MODEL_ID)` → 在线程中运行 `ensure_model`，主线程每 0.1 秒检查信号（收到信号时刷新输出流后 `os._exit(0)`）→ `launch_spec` 和 `Supervisor.run`。
    - 第 2 至 6 步不访问网络；每一步之后检查信号标志，收到信号时返回 0。错误输出后返回 1。Framework 自身的每条消息写出后立即 `flush()`。
    - `__main__.py` 只有 `sys.exit(main())`。
    - _Requirements: 1.10, 1.11, 1.14, 1.15, 1.18, 1.19, 2.1, 3.2, 3.3, 3.4, 3.10, 4.5, 4.7, 4.9_
    - 设计：Components and Interfaces 第 8 节；Architecture「启动顺序」

  - [x] 13.2 实现测试入口 `tests/support/run_framework.py`
    - 把项目根目录加入 `sys.path`，在 `DEFAULT_REGISTRY` 中登记 `fake` 和第二个 Fake 适配器（例如 `fake-alt`，固定回复不同，供 3.7 使用），然后 `sys.exit(app.main(env_file=<参数>, timeouts=Timeouts(stop_grace_s=1.0, exit_deadline_s=3.0)))`。
    - _Requirements: 3.7, 3.8, 7.4_
    - 设计：关键设计决定 4、5；Testing Strategy「测试入口」

  - [x] 13.3 编写 7.4 的主流程端到端测试（`tests/test_framework_e2e.py`）
    - 用 HF_Hub 替身提供一个小模型仓库，`BACKEND=fake` 启动 `run_framework.py`：等到 Ready 行；`GET /v1/models` 含 `MODEL_ID`；`POST /v1/chat/completions` 的 `choices[0].message.content` 等于 `fake-backend-reply`；发送 SIGTERM 后 Framework 以 0 退出，Fake_Backend 启动的全部进程都已结束。
    - _Requirements: 7.4, 2.1, 3.2, 3.8, 4.1, 4.2, 4.3, 4.4, 4.9, 4.11_
    - 设计：Testing Strategy「测试替身」

  - [x] 13.4 编写启动前检查和输出的端到端测试（`tests/test_framework_e2e.py`）
    - 退出码 1 和输出：`MODEL_ID`、`BACKEND` 为空时输出每个名称（1.10）；`PORT` 无效（1.11）；Env_File 有无效行时只输出行号（1.18）；`HOST` 无效（1.19）。
    - 3.3、3.10、4.7（端口被占用、本机没有该地址）：退出码 1，输出规定的值，替身收到的请求数为 0。
    - 1.14：8 行生效配置在替身收到第一个请求之前已经输出，`HF_TOKEN` 显示为 `***`。1.15：替身用 500 模式回显 `authorization` 头时，Framework 的 stdout 和 stderr 中没有 token。
    - 下载失败时 Framework 以 1 退出（以 404 为例，2.9）。
    - _Requirements: 1.10, 1.11, 1.14, 1.15, 1.18, 1.19, 2.9, 3.3, 3.10, 4.7_
    - 设计：Error Handling；Testing Strategy「覆盖矩阵」

  - [x] 13.5 编写 Backend 启动和运行的端到端测试（`tests/test_framework_e2e.py`）
    - 3.4：`--record` 记录的 argv 含本地 snapshot 目录，环境变量有 `HF_HUB_OFFLINE=1`，没有 `HF_TOKEN` 和 `HUGGING_FACE_HUB_TOKEN`。3.5：`BACKEND_ARGS` 中的 `$HOME`、`*`、`$(date)` 原样到达 Fake_Backend 进程。
    - 3.7：只把 `BACKEND` 从 `fake` 改为第二个 Fake 适配器，API_Base_URL 相同，两个请求都能处理。3.8、3.9：测试环境没有安装 vLLM 和 Transformers，新登记的适配器仍可选择和启动。
    - 4.1：Ready 后 API_Base_URL 可以访问；`HOST=127.0.0.1` 时发往 `::1` 的连接被拒绝。`HOST=::1` 时 Ready 行中的地址为 `http://[::1]:<PORT>/v1`。
    - 4.5：用 `--ready-delay`，Ready 行在 Fake_Backend 变为健康后 2 秒内出现。4.6：Fake_Backend 写到 stdout 和 stderr 的行在 1 秒内出现在 Framework 的输出中。
    - _Requirements: 3.4, 3.5, 3.7, 3.8, 3.9, 4.1, 4.5, 4.6_
    - 设计：Testing Strategy「测试替身」「覆盖矩阵」

  - [x] 13.6 编写停止和失败的端到端测试（`tests/test_framework_e2e.py`）
    - 4.8：Fake_Backend 在 Ready 之前和之后用 `--exit-after`、`--kill-self` 退出时，Framework 在 `exit_deadline_s` 内以非零退出码结束，输出退出码或信号名称。
    - 4.9：SIGTERM 和 SIGINT 各一次，Fake_Backend 收到停止请求，Framework 在 `exit_deadline_s` 内以 0 退出。4.10：`--ignore-sigterm` 时，`stop_grace_s` 后进程被 SIGKILL 结束。4.11：`--spawn-child`、`--spawn-orphan` 产生的进程在 Framework 退出前都已结束。
    - 下载期间收到 SIGTERM（替身不响应模式）时以 0 退出，已完整下载的文件保留（2.14）。`Timeouts()` 的默认值是 20 秒和 30 秒（4.9、4.10）。
    - _Requirements: 2.14, 4.8, 4.9, 4.10, 4.11_
    - 设计：Components and Interfaces 第 7 节「停止流程」；关键设计决定 5

- [x] 14. 检查点：Framework 端到端
  - 确认全部测试通过；有问题时询问用户。
  - 确认不带参数的 `pytest` 在 60 秒内结束（7.3）；超出时改用轮询和更短的等待，不使用固定的长 `sleep`。
  - 按 Overview 中检查点的步骤记录和提交。

- [x] 15. Start_Script
  - [x] 15.1 实现 `start.sh` 的第 (1) 至 (4) 步和第 (6) 步
    - 开头按设计：`#!/usr/bin/env bash`、`set -u`、`cd "$(dirname "$0")"`、`VENV`、`STATE`、`PY`。每一步开始时输出 `[start.sh] 第 N 步：<名称>`；失败时向 stderr 输出 `[start.sh] 第 N 步（<名称>）失败：<原因>`，以 1 退出，不执行后续步骤。所有命令都不读取标准输入。
    - 各步骤的动作和失败条件按设计第 9 节的表格；第 (3) 步只在 `$STATE/venv-ready` 不存在时运行 `python3 -m venv --clear .venv`；第 (6) 步用 `exec "$PY" -m llm_framework`。
    - 运行 `chmod +x start.sh` 和 `git add start.sh`，使 git 记录为 `100755`。
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.7, 5.8, 5.9_
    - 设计：Components and Interfaces 第 9 节；关键设计决定 3

  - [x] 15.2 实现 `start.sh` 的第 (5) 步（安装依赖和 Install_Record）
    - 按设计「安装依赖（第 (5) 步）」：读取 `$STATE/install-record`；`BACKEND` 相同且两边的 Dependency_Spec 按 `sort -u` 后相同时复用，不运行 pip；否则先删除 Install_Record 并检查 `rm` 的退出码，确认文件已不存在后运行 `"$PY" -m pip install --no-input <Dependency_Spec>`（不带 `--upgrade`），成功后先写 `install-record.tmp` 再 `mv -f` 为 `install-record`。
    - 任何失败都不删除 `.venv`，也不留下 Install_Record。
    - _Requirements: 5.5, 5.6, 5.10, 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 8.7_
    - 设计：Components and Interfaces 第 9 节「安装依赖（第 (5) 步）」；Data Models「Start_Script 状态记录」

  - [x] 15.3 实现 `start.sh` 测试的支持代码
    - `tests/support/project_copy.py`：把 `start.sh`、`.env.example`、`llm_framework/` 复制到 `tmp_path`，写入测试用 `.env`；构造环境变量：`PYTHONPATH` 依次为临时项目、`tests/support/site`、仓库根目录，`PIP_NO_INDEX=1`、`PIP_FIND_LINKS=<本地 wheel 目录>`、`PIP_CACHE_DIR=<临时目录>`。
    - `tests/support/wheels.py`：用 `zipfile` 生成只含元数据的 dummy wheel，支持版本号和 `Requires-Dist`（用于 8.2 的间接依赖和 8.3 的版本保持）。
    - `tests/support/site/sitecustomize.py`：登记 `fake-a`（`dummy-a==1.0`）、`fake-b`（`dummy-b==1.0`）、`fake-c`（`dummy-missing==1.0`），它们启动的进程与 Fake_Backend 相同。测试可以通过一个只供测试使用的环境变量改变 `fake-a` 的依赖条目，模拟升级 Framework 后 Dependency_Spec 变化。
    - 在 `project_copy.py` 中提供预先创建 `.venv` 的函数：在 `site-packages` 中写一个指向 `.venv-test` 的 `site-packages` 的 `.pth` 文件，再写入 `venv-ready` 标记。先验证 pip 会把这样加入的 `huggingface_hub==2.3.0` 视为已安装（设计"未核实的内容"第 5 条）；不成立时停下来，向用户说明并询问替代方案。
    - _Requirements: 7.10, 7.11_
    - 设计：Testing Strategy「start.sh 测试的环境」

  - [x] 15.4 编写 `start.sh` 步骤和失败处理的测试（`tests/test_start_script.py`）
    - 5.2：步骤按 (1) 至 (6) 的顺序执行，标准输入关闭时也能完成；`.venv` 存在但没有 `venv-ready` 时重新创建。5.3：没有 `.env` 时以非零退出码结束并输出 `cp .env.example .env`。
    - 5.4：用 `PATH` 中的 `python3` 替身检查 3.10、3.11、3.14、3.15 和"没有 `python3`"，输出支持范围和检测结果。
    - 5.7：第 (1) 至 (5) 步任何一步失败时输出步骤名称和原因，不执行后续步骤（包括第 (4) 步 `BACKEND` 为空或未登记）。5.10：离线时第 (5) 步因缺少 `huggingface_hub` 失败，`.venv` 和已安装的包保留。
    - _Requirements: 5.2, 5.3, 5.4, 5.7, 5.10_
    - 设计：Testing Strategy「start.sh 测试的环境」「覆盖矩阵」

  - [x] 15.5 编写 Install_Record 和需求 8 的测试（`tests/test_start_script.py`）
    - 按设计「需求 8 的测试」逐条实现：8.1（条目顺序不同或有重复时复用；条目或 `BACKEND` 不同时重新安装）；8.2（条目和间接依赖都已安装且版本满足约束，用 `importlib.metadata` 检查）；8.3（已满足约束的包不被重新安装，版本不变，`PIP_NO_INDEX=1` 下不下载）；8.4（记录内容正确，没有残留的 `install-record.tmp`）。
    - 8.5、8.6：安装失败（`fake-c`）后没有 Install_Record，下一次运行即使 `BACKEND` 和 Dependency_Spec 与上次成功时相同也重新安装；用一个不响应的本机 HTTP 服务作为 `PIP_FIND_LINKS`，在 pip 等待时用 SIGKILL 结束 `start.sh` 的进程组，之后也没有 Install_Record。8.7：`$STATE` 目录只读、Install_Record 删除失败时，第 (5) 步失败，已安装的包不变。
    - 5.5：`BACKEND` 和 Dependency_Spec 都与记录相同时不运行 pip（例如 Install_Record 的 inode 和修改时间不变）。5.6：不同时重新安装，并且不安装另一个 Fake 适配器的依赖。
    - _Requirements: 5.5, 5.6, 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 8.7_
    - 设计：Testing Strategy「需求 8 的测试」

  - [x] 15.6 编写第 (6) 步的测试（`tests/test_start_script.py`）
    - 用预先创建的 `.venv` 和 HF_Hub 替身，`BACKEND=fake-a` 运行 `start.sh` 到 Ready：Framework 进程的 PID 等于 `start.sh` 的 PID；向该 PID 发送 SIGTERM 和 SIGINT（各一次）后以 0 退出（5.8、5.9）；Fake_Backend 提前退出时 `start.sh` 以 Framework 的退出码 1 结束（5.9）。
    - 这也说明不修改 `start.sh` 就能使用新登记的适配器（3.8）。
    - _Requirements: 3.8, 5.8, 5.9_
    - 设计：关键设计决定 3；Components and Interfaces 第 9 节

  - [x] 15.7 为 5.1 编写测试（`tests/test_static_files.py`）
    - `git ls-files -s start.sh` 显示 `100755`；第一行是 `#!/usr/bin/env bash`。docstring 说明原因：用户克隆后不执行 `chmod` 就要能运行 `./start.sh`。
    - _Requirements: 5.1_
    - 设计：Components and Interfaces 第 9 节

- [x] 16. 检查点：Start_Script
  - 确认全部测试通过；有问题时询问用户。
  - 确认不带参数的 `pytest` 仍在 60 秒内结束（7.3）。
  - 按 Overview 中检查点的步骤记录和提交。

- [x] 17. README
  - [x] 17.1 编写 `README.md`
    - 按设计「README 大纲」的章节编写；说明文字用简体中文，命令、Config_Item 名称、文件名和代码用英文。
    - `curl` 示例放在 `bash` 代码块中，Python 示例放在 `python` 代码块中，Python 示例之前给出 `pip install openai`；两个示例都用 `http://127.0.0.1:8000/v1` 和 `Qwen/Qwen2.5-0.5B-Instruct`。集成测试会原样运行这两个示例（6.11）。
    - 6.9 中各错误的终端输出要与实现的真实输出相同（从代码和测试中取原文）。写完后逐条对照 6.1 至 6.10 检查。
    - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5, 6.6, 6.7, 6.8, 6.9, 6.10_
    - 设计：Components and Interfaces 第 10 节「README 大纲」

  - [x] 17.2 编写 README 的测试（`tests/test_static_files.py`）
    - 6.3：编号列表中 `cp .env.example .env`、编辑 `.env`、`./start.sh` 的顺序。6.5：`curl` 和 Python 示例含 `http://127.0.0.1:8000/v1` 和 Env_Example 中 `MODEL_ID` 的值，`pip install openai` 在 Python 示例之前。6.8：含 `pip install -r requirements-test.txt`、`pytest`、`pytest -m integration`。7.7：从 `.env.example` 读取全部 Config_Item 名称，每个名称都原样出现在 README 中。
    - _Requirements: 6.3, 6.5, 6.8, 7.7_
    - 设计：Testing Strategy「覆盖矩阵」

- [x] 18. 测试覆盖检查
  - [x] 18.1 编写 `tests/test_meta.py`
    - 从 `.kiro/specs/llm-execution-framework/requirements.md` 读取需求 1 至 5 和需求 8 的全部验收标准编号；用 `ast` 读取 `tests/test_*.py` 中全部测试函数的 docstring。
    - 检查：每个测试函数都有 docstring，并且 docstring 至少含一个 `需求号.条号` 编号；全部编号的并集包含需求 1 至 5 和需求 8 的每一条。失败信息列出缺少的编号。
    - _Requirements: 7.6_
    - 设计：Testing Strategy「方法」「测试文件」

  - [x] 18.2 补齐测试覆盖
    - 运行 `tests/test_meta.py`，为缺少的验收标准补写测试。只有需要 NVIDIA GPU、`127.0.0.1` 以外的网络或真实模型才能验证的标准（1.5），才留给集成测试。
    - 逐个阅读测试的 docstring，缺少"为什么重要"的说明时补上（AGENTS.md 第 9 节）。
    - _Requirements: 7.6_
    - 设计：Testing Strategy「覆盖矩阵」

  - [x] 18.3 编写并运行测试套件条件检查脚本（`tests/support/check_suite.py`）
    - 脚本把工作区复制到临时目录（`git ls-files -co --exclude-standard` 列出的文件，保留可执行位），在副本中 `git init` 和 `git add`，用 `.venv-test` 的 Python 运行不带参数的 `pytest --junitxml=<文件>`。脚本先调用 `set_child_subreaper()`。
    - 运行条件：(a) 没有 `.env`；(b) `.env` 含任意内容（包括无效行和错误的值）；(c) 进程环境变量为 8 个 Config_Item 设置任意值，`HF_HOME` 指向放有哨兵文件的目录；(d) 脚本占用 `127.0.0.1:8000`；(e) 用 `unshare -rn` 在只有回环接口的网络命名空间中运行，系统不允许时在报告中写明"没有在断网环境中验证"；(f) 在副本中加一个临时测试，它启动一个长时间运行的子进程后失败。
    - 检查：(a) 至 (e) 退出码为 0、跳过数为 0（7.2），每次少于 60 秒（7.3），每个测试的结果相同（7.10）；`.env`、`.env.example` 和哨兵文件不变（7.11）；每次 pytest 退出后，包括 (f)，脚本没有存活的后代进程（7.12）；`.venv-test` 中找不到 `vllm` 和 `transformers`（7.2）。
    - 运行脚本，修复发现的问题，把每个条件的结果和任务 18.2 的覆盖结果写进 `docs/test/unit-test-report.md`。
    - _Requirements: 7.2, 7.3, 7.10, 7.11, 7.12_
    - 设计：Testing Strategy「隔离」「时间预算」

- [x] 19. 检查点：文档与测试覆盖
  - 确认全部测试通过；有问题时询问用户。
  - 按 Overview 中检查点的步骤记录和提交。

- [x] 20. 集成测试（所有计划步骤完成后才运行）
  - [x] 20.1 编写 `tests/test_integration.py`
    - 全部测试带 `@pytest.mark.integration`。
    - `test_default_model_requirements`：匿名调用 `model_info(<Env_Example 的 MODEL_ID>, token=False)`，检查 `gated` 和 `private` 为假，`safetensors.total` 不超过 1,000,000,000（1.5）。
    - `test_both_backends`：先 `vllm`、后 `transformers` 各运行一次 `./start.sh`。子进程环境用 conftest 净化之前保存的原始环境变量（不含 conftest 设置的临时 `HF_HOME`），加上 `BACKEND=<名称>`，`MODEL_ID` 和 `BACKEND_ARGS` 取 Env_Example 中的值；不修改 `.env`。用 `start_new_session=True` 启动，读输出直到 Ready 行，取得 API_Base_URL。
    - 每次运行：从 README 取出 `curl` 和 Python 示例原样运行，检查 `choices[0].message.content` 是非空字符串（6.11、4.4）；API_Base_URL 不是 `http://127.0.0.1:8000/v1` 时，按 README 6.5 的说明换成 Ready 行中的地址；再用 `openai` 客户端发送一次流式请求并读到结束（4.13）。之后向 `start.sh` 的 PID 发送 SIGTERM，确认进程退出且没有存活的后代进程，才开始下一次运行。
    - 从启动到检查完成超过 1800 秒或任何检查失败时，结束这次运行的全部进程，测试失败，不运行 `transformers`（7.13）。两次运行的 API_Base_URL 相同（3.7）。
    - _Requirements: 1.5, 3.7, 4.4, 4.13, 6.11, 7.9, 7.13_
    - 设计：Testing Strategy「集成测试」

  - [x] 20.2 运行集成测试并记录结果
    - 前提：本机有 NVIDIA GPU，启动时约 70% 的显存空闲；第一次运行会下载数 GB 的依赖（vLLM、torch、CUDA 库）和约 1 GB 的模型。
    - `.env` 不存在时运行 `cp .env.example .env`；不要修改已有的 `.env`。
    - 按 README 的建议，先在项目根目录运行一次 `./start.sh`，完成依赖安装和模型下载（7.9 的 1800 秒时限包括这两步）。它是长时间运行的命令：用后台进程运行，看到 Ready 行后发送 SIGINT，确认以退出码 0 结束。
    - 运行 `.venv-test/bin/pytest -m integration`。把结果写进 `docs/test/integration-test-report.md`：每个 Backend 的耗时、检查结果、显存情况和失败原因。
    - 失败时修复代码，重新运行 `pytest` 和 `pytest -m integration`，记录修复，提交，然后通知用户（AGENTS.md 第 13 节）。
    - 不要默认加入 `vllm download-kernels` 安装后命令。只有集成测试因 FlashInfer kernel 失败，并得到用户同意后才加（设计"未核实的内容"第 2 条）。
    - _Requirements: 7.9, 7.13_
    - 设计：Testing Strategy「集成测试」；未核实的内容第 1、2、7 条

- [x] 21. 最终检查点
  - 确认 `pytest` 和 `pytest -m integration` 全部通过；有问题时询问用户。
  - 在 `docs/plan/progress.md` 记录最终结果和遗留问题，提交代码，并通知用户。

- [x] 22. 仓库整理（必须最先执行）
  - [x] 22.1 改正提交 `901003e` 的提交信息（标题行后缺少空行）
    - 先确认：`git remote` 没有输出；`git rev-parse --short HEAD` 是 `901003e`；暂存区为空（`git diff --cached --quiet` 的退出码为 0）。任何一项不成立时，停下来询问用户。
    - 用 `git log -1 --format=%B 901003e` 取得原文。在 `mktemp -d` 创建的目录中写信息文件：第 1 行是原来的标题行，第 2 行是空行，第 3 行起是原来第 2 行起的正文，内容不变。
    - 运行 `git commit --amend --only -F <信息文件>`。`--only` 不带路径时只改提交信息，不带入暂存或未暂存的改动。
    - 之后确认：`git diff 901003e HEAD` 为空；新提交信息的第 2 行为空，第 1 行和第 3 行起与原文相同；`git log -1 --format=%s` 只有标题行；暂存区仍为空。删除信息文件和它的临时目录。
    - 本任务不修改仓库中的文件（22.2 同时修改 `docs/plan/progress.md`）。旧哈希、新哈希和检查结果写进本任务的返回信息，任务 22.3 把它们记入 `docs/plan/progress.md`。
    - _Requirements: 无（用户本轮的仓库整理要求，不对应验收标准）_
    - 设计：不涉及

  - [x] 22.2 删除 `/tmp` 中遗留的 `llm-framework-test-hf-home-*` 目录
    - 这些目录是 `tests/conftest.py` 的会话临时目录，由以前被中断的测试会话留下（2026-10-29 至 2026-10-31 创建）。要删除的 7 个目录是 `/tmp/llm-framework-test-hf-home-` 加以下后缀：`5l8vfptg`、`5lu81eeh`、`ag97q6ar`、`irh93pfu`、`ry1z22sa`、`y97x3a4b`、`yrm09r_6`。
    - 先确认：每个目录属于当前用户；没有进程使用它们，即没有进程的环境变量含这些路径（`/proc/<PID>/environ`），没有进程的工作目录在其中（`/proc/<PID>/cwd`），没有进程打开其中的文件（`/proc/<PID>/fd`）。
    - 匹配 `/tmp/llm-framework-test-hf-home-*` 的目录与上面的 7 个不同，或有目录不属于当前用户、正被进程使用时，停下来询问用户。
    - 逐个写出完整路径删除（`rm -rf -- <完整路径>`，不使用通配符）。之后确认 `/tmp` 中没有匹配这个前缀的目录。
    - 在 `docs/plan/progress.md` 记录删除的目录名和检查结果。
    - _Requirements: 无（用户本轮的清理要求，不对应验收标准）_
    - 设计：Testing Strategy「隔离」（会话临时目录 `HF_HOME`）

  - [x] 22.3 提交 spec 文档和 `tasks.meta.json`
    - 在 `docs/plan/progress.md` 记录任务 22.1：旧哈希 `901003e`、新哈希，以及重新运行 22.1"之后确认"中各项检查的结果。
    - design.md 第 9 行写的是"本文档按实现（提交 `901003e`）同步"。amend 之后 `901003e` 只在 reflog 中，新提交的内容与它相同。把这一处改为 22.1 得到的新哈希，并在 progress.md 记录这个改动。先用 `git grep -n 901003e` 确认 design.md 中只有这一处。design.md 的其他内容和 requirements.md 不变。
    - 提交前确认 `git status --short` 中只有以下文件的改动，有其他改动时停下来询问用户。逐个写出文件名提交：`.kiro/specs/llm-execution-framework/requirements.md`、`design.md`、`tasks.md`、`tasks.meta.json`（用户要求把它加入 git），以及 `docs/plan/progress.md`（任务 22 的记录）。
    - 提交后确认工作区干净。任务工具在提交之后更新的 `tasks.meta.json` 除外，下一次提交包括它。
    - _Requirements: 3.12, 3.13, 3.14, 6.9, 6.12, 6.13, 6.14, 7.10, 7.14（提交这些需求和对应设计的更新）_
    - 设计：Overview（本次同步的说明）；附录「与实现同步的差异」

- [x] 23. 代码修改（按更新后的 design.md，严格按顺序执行）
  - [x] 23.1 识别显存比例参数（3.12、3.13）
    - `llm_framework/backends/vllm_adapter.py`：增加私有函数 `_is_memory_utilization_arg(arg)`：`arg.startswith("--")`，并且 `arg.split("=", 1)[0].replace("_", "-")` 等于 `--gpu-memory-utilization` 或 `--device-memory-utilization`（区分大小写）。`has_gmu` 改为"`backend_args` 中有元素使这个函数为真"。默认参数仍是 `--gpu-memory-utilization`、`0.7`，位置不变。
    - `tests/test_backend_args.py` 的判断函数 `_is_gmu` 按 design.md 独立写成 `arg.startswith("--") and arg.split("=", 1)[0].replace("_", "-") in GMU_NAMES`，不导入产品代码中的私有函数。Property 11 的测试也使用它，所以按更新后的 Property 11 检查 L 段的位置；把它 docstring 中"Property 11 写于 3.12 之前"的说明改为引用更新后的 Property 11。
    - 按更新后的 Property 15 重写属性测试的 (a)、(b) 和 docstring。生成器按 design.md 以较高的概率产生：两个选项名中任意位置的 `-` 换成 `_` 的写法；带 `=` 和值的写法；相近但不是显存比例参数的写法（`--gpu-memory-util`、`--config`、`--config=cfg.yaml`、`--GPU-memory-utilization`、`-gpu-memory-utilization`、`---gpu-memory-utilization`、`--gpu-memory-utilizationx`）。
    - 示例测试一（3.13）：`--gpu-memory-utilization 0.5`、`--gpu-memory-utilization=0.5`、`--gpu_memory_utilization 0.5`、`--device-memory-utilization=0.5`、`--gpu_memory-utilization=0.5`、`--device_memory_utilization 0.5`。对每一个，`argv[3:]` 等于拆分结果加 Framework 的 6 个参数，`argv` 中没有加入的 `0.7`。
    - 示例测试二（3.12、假设 12）：`--gpu-memory-util 0.5`（缩写）、`--config cfg.yaml`、`--GPU-memory-utilization 0.5`（大小写不同）。对每一个，`argv[3:]` 等于 `["--gpu-memory-utilization", "0.7"]` 加拆分结果加 Framework 的 6 个参数。docstring 写明理由：缩写排在默认参数之后，用户的值生效；`--config` 文件中的值排在默认参数之前，不生效。
    - 删除 `test_vllm_underscore_spelling_keeps_default_before_user_value`（新的 3.12 改变了它检查的行为）和 `test_vllm_user_gpu_memory_utilization_with_equals_sign_suppresses_default`（示例测试一包含它）。
    - 运行 `.venv-test/bin/pytest tests/test_backend_args.py tests/test_adapters.py`，确认全部通过。
    - _Requirements: 3.5, 3.6, 3.12, 3.13_
    - 设计：Components and Interfaces 第 3 节（显存比例参数、`gmu_default`）；Correctness Properties「Property 11」「Property 15」；Testing Strategy「3.12、3.13 的测试」；发现的需求问题第 12 条

  - [x] 23.2 关闭 vLLM 的使用统计（3.14）
    - `llm_framework/supervisor.py` 的 `backend_env`：设置 `VLLM_NO_USAGE_STATS=1` 和 `DO_NOT_TRACK=1`，覆盖复制来的同名变量。docstring 写出 3.14 和原因。不修改 `VLLM_DO_NOT_TRACK`（design.md 说明 `VLLM_NO_USAGE_STATS=1` 已足够）。
    - 新文件 `tests/test_backend_env.py`（示例测试，不写属性测试，理由见 design.md）：对以下每一种输入，`backend_env(environ, "")` 的结果中两个变量都是 `"1"`：都没有设置；都为空字符串；都为 `0`；都为 `false`；都为 `1`；只有 `VLLM_DO_NOT_TRACK=0`。docstring 写出 3.14 和 design.md 中的理由。
    - `tests/support/fake_backend_server.py` 的 `RECORDED_ENV` 增加 `VLLM_NO_USAGE_STATS`、`DO_NOT_TRACK` 和 `HF_HUB_DISABLE_TELEMETRY`。
    - `tests/test_framework_e2e.py::test_backend_gets_local_files_and_raw_args`：在 Framework 的进程环境变量中把这三个变量都设为 `0`，检查 `--record` 记录的三个值都是 `"1"`。docstring 加上 3.14、6.14 和理由：只测 `backend_env` 发现不了 `app.main` 没有把它的结果交给 Supervisor 的错误。
    - 运行 `.venv-test/bin/pytest tests/test_backend_env.py tests/test_framework_e2e.py tests/test_meta.py`，确认全部通过（`test_meta.py` 现在能找到 3.14）。
    - _Requirements: 3.4, 3.14, 6.14_
    - 设计：Components and Interfaces 第 7 节；Data Models「Backend_Process 的环境变量」；Testing Strategy「3.14、6.14 的测试」；发现的需求问题第 13 条

  - [x] 23.3 修复创建 socket 失败时的错误处理（4.7）
    - 缺陷：`Service.__init__` 在 `try` 之外构造 `_Server(...)`，`_Server` 在构造时创建 socket。内核没有 IPv6 时 `socket(AF_INET6)` 返回 `EAFNOSUPPORT`，这时抛出普通的 `OSError`；`app.main` 只捕获 `ServiceBindError`，所以 Python 输出 traceback，输出中没有 `HOST`、`PORT`。
    - 先在 `tests/test_service.py` 中写示例测试，确认它在修复前失败：用 `monkeypatch` 替换测试进程中的 `socket.socket`，使 `AF_INET6` 的 socket 以 `EAFNOSUPPORT` 失败；`Service("::1", <端口>, MODEL_ID)` 和 `Service("::", <端口>, MODEL_ID)` 都抛出 `ServiceBindError`，信息含 `HOST=`、`PORT=` 和 `Address family not supported by protocol`。docstring 写出 4.7 和理由：内核没有 IPv6 的机器上，用户要看到哪个配置项不可用，而不是 traceback（AGENTS.md 第 4 节：先写能重现缺陷的测试）。
    - 修复 `llm_framework/service.py`：构造 `_Server(...)` 时也捕获 `OSError`，转换为 `ServiceBindError(host, port, strerror)`。这时还没有 `self._server`，不调用 `server_close()`。
    - 运行 `.venv-test/bin/pytest tests/test_service.py tests/test_framework_e2e.py`，确认全部通过。
    - _Requirements: 4.7_
    - 设计：Components and Interfaces 第 6 节（4.7 的检测、修复）；Error Handling；Testing Strategy「覆盖矩阵」（4.7，创建 socket 失败）

  - [x] 23.4 代理变量（7.10、7.14）
    - `tests/conftest.py`：导入时删除名称转为小写后是 `http_proxy`、`https_proxy`、`all_proxy` 或 `no_proxy` 的环境变量，与删除 `HF_*` 在同一个循环中进行。`ORIGINAL_ENVIRON` 在删除之前保存，保留这些变量。定义 `PROXY_VARS`（7.10 列出的 8 个名称），供测试导入。
    - `tests/test_integration.py`：
      - 增加两个构造环境变量的纯函数：`_start_script_env(environ, backend)`（`environ` 的副本加 `BACKEND` 和 Env_Example 中的 `MODEL_ID`、`BACKEND_ARGS`；代理变量不改动、不追加）；`_example_env(environ)`（`no_proxy` 和 `NO_PROXY` 各自改为"原值 + `,127.0.0.1,::1,localhost`"，原值为空或不存在时只有这 3 个地址）。`StartScript` 用 `_start_script_env(ORIGINAL_ENVIRON, <名称>)` 启动 start.sh。
      - `_check_service` 用 `_example_env(ORIGINAL_ENVIRON)` 运行 README 的 curl 示例和 Python 示例；流式请求的 `openai` 客户端用 `DefaultHttpx2Client(trust_env=False)` 和 `max_retries=0`。`_check_service` 在调用时读取模块变量 `ORIGINAL_ENVIRON`，因为下面的 `test_readme_examples_bypass_proxy` 用 monkeypatch 替换它。
      - `test_default_model_requirements` 按 design.md 改为在子进程中运行：环境变量为 `_start_script_env(ORIGINAL_ENVIRON, "vllm")`；用 `load_config` 和 `hub_address()` 得到 HF_Hub 的地址；先设置 `HF_ENDPOINT` 和 `HF_HUB_DISABLE_TELEMETRY=1`，再导入 `huggingface_hub`；调用 `HfApi(endpoint=<地址>).model_info(<MODEL_ID>, token=False, timeout=10)`。子进程失败时测试失败，信息含子进程的错误输出。
    - 新文件 `tests/test_integration_env.py`（普通测试，不需要 GPU）：按 design.md「代理变量」实现 `test_integration_environments_keep_proxy_settings`（7.14）和 `test_readme_examples_bypass_proxy`（7.14、6.13、6.11）。
    - `tests/test_framework_e2e.py` 增加 `test_local_requests_ignore_proxy_variables`（4.4、4.5、2.10）：Framework 子进程环境中 `PROXY_VARS` 的 8 个变量都指向一个已关闭的本机端口，`HF_ENDPOINT` 也指向已关闭的端口，Model_Cache 中有 Complete_Copy（用 `write_complete_copy` 写记录并放入文件）。检查：输出 2.10 的警告；进入 Ready；经 Service 的 `POST /v1/chat/completions` 得到 Fake_Backend 的固定回复；SIGTERM 后退出码为 0。
    - `tests/support/check_suite.py` 增加条件 (g)：绑定 `("127.0.0.1", 0)` 但不调用 `listen()`；8 个代理变量都设为 `http://127.0.0.1:<端口>`，其他环境变量与 (a) 相同；脚本自己定义这 8 个名称，不导入 conftest。检查与 (a) 至 (d) 相同。完整运行在任务 23.6。
    - 验证：运行 `.venv-test/bin/pytest`；再在 8 个代理变量都指向一个已关闭的本机端口的环境中运行一次 `.venv-test/bin/pytest`。确认两次都全部通过。design.md 记录修复前第二种运行有 31 个测试失败。
    - 不运行 `pytest -m integration`（AGENTS.md 第 13 节：所有计划步骤完成后才运行，见任务 25）。
    - _Requirements: 1.5, 2.10, 4.4, 4.5, 6.11, 6.13, 7.10, 7.14_
    - 设计：Testing Strategy「隔离」「集成测试」「代理变量」「条件检查脚本」「测试环境前提」；Components and Interfaces 第 6 节（转发不读取代理变量）

  - [x] 23.5 README 和 README 的测试（6.9、6.12、6.13、6.14）
    - 按 design.md「README 大纲」修改 `README.md`：
      - "运行前提"（6.2）：改为"`BACKEND_ARGS` 中没有显存比例参数时适配器传 `--gpu-memory-utilization 0.7`"。
      - 新的二级标题"停止 Framework"（6.12）：原来在"第一次使用"末尾的停止说明移到这里。内容按大纲：整行停止信息、30 秒内以退出码 0 结束、vLLM 停止时可能出现的三种输出、这些输出不是 Framework 的输出。
      - "调用示例"（6.13）：代理变量的说明，以及一个含 `export no_proxy=...` 和 `export NO_PROXY=...` 两行的 bash 代码块（不含 `curl `）。
      - "测试"（6.8）：说明单元测试需要 IPv6 回环地址 `::1` 和 `curl` 命令。
      - "常见错误"中的"GPU 显存不足"（6.9）：显存比例参数还包括 `--device-memory-utilization`，以及把选项名中的 `-` 写成 `_` 的写法；用 `--config` 文件设置显存比例不会生效，要在 `BACKEND_ARGS` 中写显存比例参数。
      - 新的二级标题"使用统计"（6.14），放在"安全与局域网访问"之后。
    - 引用的终端输出从代码和测试中取原文（例如停止信息与 `supervisor.py` 相同）。写完后逐条对照 6.2、6.8、6.9、6.12、6.13、6.14 检查。
    - `tests/test_static_files.py`：按 design.md「README 6.12、6.13 的测试」和「3.14、6.14 的测试」增加测试。6.12 检查各项字符串；6.13 检查变量名和地址，并运行 README 中唯一含 `no_proxy` 的 bash 代码块（两种初始环境，检查 `$no_proxy`、`$NO_PROXY` 的结果）；6.14 检查三个 `变量=1`。确认 6.5 的测试仍只找到一个 curl 示例。
    - `tests/test_framework_e2e.py::test_signal_stops_backend_and_exits_0`：检查 Framework 输出的整行等于 `[llm-framework] 收到 <信号名>，正在停止 Backend_Process。`（原来只检查包含 `收到 <信号名>`）。
    - _Requirements: 4.9, 6.2, 6.5, 6.8, 6.9, 6.12, 6.13, 6.14_
    - 设计：Components and Interfaces 第 10 节「README 大纲」；Components and Interfaces 第 7 节（停止信息）；Testing Strategy「README 6.12、6.13 的测试」「3.14、6.14 的测试」「覆盖矩阵」

  - [x] 23.6 检查点：运行测试、更新报告、提交
    - 运行 `.venv-test/bin/pytest`：全部通过、0 个跳过、60 秒以内（7.2、7.3）。记录测试数量和耗时。
    - 在后台运行 `.venv-test/bin/python tests/support/check_suite.py`，记录 (a) 至 (g) 每个条件的结果。(e) 如果仍不能运行，按现状记录原因，由任务 24.1 处理。其他条件不通过时修复并重新运行。
    - 确认 `/tmp` 中没有 `llm-framework-test-hf-home-*` 目录（每个 pytest 会话结束时删除自己的目录，任务 22.2 已删除遗留的目录）。
    - 更新 `docs/test/unit-test-report.md`：本次的测试数量、耗时、覆盖检查（`tests/test_meta.py`）和条件检查的结果。
    - 在 `docs/plan/progress.md` 记录任务 23 改了什么、验证了什么、遗留问题，以及设计没有写明的实现决定。
    - 提交任务 23 的全部改动（代码、测试、README、报告、progress.md、tasks.md、`tasks.meta.json`），提交信息写清楚改动。不运行 `pytest -m integration`（任务 25 运行）。
    - _Requirements: 7.2, 7.3, 7.6, 7.10, 7.11, 7.12_
    - 设计：Testing Strategy「时间预算」「条件检查脚本」

- [ ] 24. 验证"未核实的内容"（每项一个任务，严格按顺序执行）
  - 按 design.md「未核实的内容」第 1 至 7 项的方法验证，遵守 Overview 中"验证任务的公共要求"。
  - 顺序和理由：
    - 24.1（第 6 项）最先：它拉取 `ubuntu:24.04` 镜像并确认公用 docker 设置可以使用，24.2 和 24.3 的备用方法都依赖这两点；任务 25 的 `check_suite.py` 也需要 (e) 能运行。
    - 24.2（第 3 项）：需要任务 23.3 的修复（23.6 已提交）和 24.1 的镜像。不使用 GPU。
    - 24.3（第 2 项）：不使用 GPU；备用方法使用 24.1 的镜像。
    - 24.4（第 1 项）：需要已提交的 3.14（任务 23.6）。使用 GPU。
    - 24.5（第 4 项）、24.6（第 7 项）：使用 GPU，所以与 24.4 依次运行。24.6 创建 24.7 也使用的 `timed_run.py`。
    - 24.7（第 5 项）最后：它克隆仓库，需要之前的改动都已提交；它的下载量、磁盘占用和用时都最大。
    - 24.8：汇总全部结果。

  - [x] 24.1 第 6 项：`check_suite.py` 的断网条件 (e)
    - 创建 `docs/test/verification-report.md`：写明目的、本机环境（GPU、驱动版本、内核版本、docker 版本、vLLM 0.32.0），以及第 1 至 7 项各一节（之后的任务填写）。
    - 运行 `docker pull ubuntu:24.04`（design.md 的公用 docker 设置）。镜像保留，供 `check_suite.py` 的 (e) 和之后的任务使用；报告记录镜像 ID 和大小。
    - 按 design.md 第 6 项修改 `tests/support/check_suite.py`：
      - `_unshare_wrapper()` 改为 `_isolation_wrapper()`：先试 `unshare -rn true`；失败时试 docker（镜像存在，并且探测容器只输出 `lo` 和 `0`）；都不能用时报告"没有在断网环境中验证"和原因。
      - docker 方法的命令按 design.md：环境变量只写名称，值不出现在命令行上；挂载的临时目录是 check_suite 的工作目录。
      - (e) 的 7.12 检查改为 `docker run` 返回后 `docker ps -aq --filter name=<容器名>` 为空；超时时运行 `docker kill <容器名>`。
      - (e) 的说明、脚本开头 docstring 中的条件列表和报告写明使用了哪种方法。
    - 在后台运行 `.venv-test/bin/python tests/support/check_suite.py`。判定：(e) 与 (a) 至 (d) 相同（退出码 0、不跳过、少于 60 秒（包括启动容器的时间）、每个测试的结果与 (a) 相同）；其他条件仍然通过。
    - 把结果写进 `verification-report.md` 第 6 项，并更新 `docs/test/unit-test-report.md` 中条件检查的结果。
    - 提交 `check_suite.py`、两份报告、tasks.md 和 `tasks.meta.json`。
    - _Requirements: 7.2, 7.3, 7.10, 7.11, 7.12_
    - 设计：未核实的内容（公用规则、公用 docker 设置、第 6 项）；Testing Strategy「条件检查脚本」

  - [x] 24.2 第 3 项：`::` 双栈的 A 至 D 四种情况
    - 前提：任务 23.3 的修复已提交（任务 23.6）；`ubuntu:24.04` 镜像存在（任务 24.1）。不使用 GPU。
    - 创建空文件 `tests/manual/__init__.py`（design.md：使第 4 项的 pytest 插件可以用模块名加载）和 `tests/manual/verify_dual_stack.py`。脚本在宿主机上于临时目录中准备 A、C 的 seccomp 配置和 B 的 LD_PRELOAD 库（用 gcc 编译），然后启动容器；在容器内用 `--inner <情况>` 运行自己，按 design.md 运行真实的 Framework 进程（`tests/support/run_framework.py`，Fake_Backend），输出退出码、输出、是否 Ready，以及经 `127.0.0.1:<PORT>` 和 `[::1]:<PORT>` 的连接结果。
    - 运行 design.md 表中的每种情况和每个 `HOST`：A 用 `::`；B 用 `::`；C 用 `::` 和 `::1`；D 用 `::1` 和 `::`。把实际结果与预期逐项对照写进报告第 3 项，并写明 design.md 列出的 3 种本机不能验证的情况。
    - 实际结果与预期不同时，按公共要求记录，不修改 `service.py`。
    - 提交脚本、报告、tasks.md 和 `tasks.meta.json`。
    - _Requirements: 4.7, 4.15_
    - 设计：未核实的内容第 3 项；Components and Interfaces 第 6 节（4.7 的检测）

  - [ ] 24.3 第 2 项：`hf_xet` 传输层出错时的异常类型和分类
    - 创建 `tests/manual/verify_xet_errors.py` 和故障代理 `tests/manual/fault_proxy.py`，按 design.md 第 2 项的 4 个步骤运行。用 `.venv/bin/python`（hf_xet 1.8.0），`HF_HOME` 是空的临时目录。不使用 GPU。
    - 第 1 步：确认默认模型的 `model.safetensors` 使用 Xet；不使用时换一个用 Xet 存储的公开仓库，并在报告中写明。
    - 第 3 步：`reset`、`stall` 两种模式各运行两次（没有 Complete_Copy；有另一个版本的 Complete_Copy）。每次运行最多等待 600 秒，因为 hf_xet 的超时和重试时间未知；到时还没有结束时，记录"600 秒内没有失败"，然后结束子进程。
    - 第 4 步：代理日志中没有 Xet 主机的 `CONNECT` 时，改用 design.md 的 docker 方法。
    - 报告第 2 项记录每种情况的异常链（类型名、MRO、信息）、`classify_failure` 的结果、用时和下载量，以及是否符合 2.10、2.11、2.12 的预期。网络错误被分为 `OTHER` 时，按公共要求记录，不修改 `downloader.py`；design.md"发现的需求问题"第 5 条由任务 24.8 更新。
    - 提交脚本、报告、tasks.md 和 `tasks.meta.json`。
    - _Requirements: 2.10, 2.11, 2.12_
    - 设计：未核实的内容第 2 项；Components and Interfaces 第 5 节「`classify_failure`」；发现的需求问题第 5 条

  - [ ] 24.4 第 1 项：Backend 运行期间访问的网络地址
    - 前提：3.14 已提交（任务 23.6）；Model_Cache 中已有模型。使用 GPU，按公共要求先检查显存。
    - 创建 `tests/manual/verify_backend_network.py <vllm|transformers>`。对每个 Backend：先用同一个 `BACKEND` 运行一次 `./start.sh`（Ready 后 SIGINT），使 Install_Record 一致、第 5 步不运行 pip；然后按 design.md 第 1 项的步骤在 strace 下运行（vllm 在 Ready 后再运行 660 秒，transformers 再运行 60 秒）。`BACKEND` 用环境变量设置，不修改 `.env`。SIGINT 只发给 Framework 进程（`start.sh` exec 之后的进程），不发给 strace 和整个进程组；检查退出码为 0。
    - 分析 trace：以 `execve` 执行 `.venv/bin/vllm` 或 `.venv/bin/transformers` 的时刻为界，列出之后全部非回环的 `connect` 目标，以及发往 `127.0.0.53:53` 的查询中的主机名。对每个非回环的 UDP `connect`（例如 vLLM `get_ip()` 的 `connect(("8.8.8.8", 80))`），记录同一个 fd 之后有没有 `sendto`、`sendmsg`、`sendmmsg`，即是否真的发送了数据。跟踪的系统调用不包括 `write`，报告写明这个限制。
    - 另外记录运行前后 `~/.config/vllm/usage_stats.json` 的修改时间（3.14 生效时，vLLM 不更新它）。
    - 判定按 design.md：没有任何非回环连接和 DNS 查询时通过（3.4 也满足）；有时不通过，逐个写出目标和时刻。`get_ip()` 的 UDP `connect` 也使这一项不通过；按公共要求记录，不修改产品代码（例如不设置 `VLLM_HOST_IP`）。
    - 提交脚本、报告、tasks.md 和 `tasks.meta.json`。
    - _Requirements: 3.4, 3.14_
    - 设计：未核实的内容第 1 项；Data Models「Backend_Process 的环境变量」

  - [ ] 24.5 第 4 项：7.13 的失败分支在真实 Backend 上的行为
    - 不修改 `tests/test_integration.py`。创建 `tests/manual/hold_gpu_memory.py <GiB>` 和 pytest 插件 `tests/manual/shorten_run_limit.py`（按 design.md）。使用 GPU，按公共要求先检查显存。
    - (a) 真实失败：在后台运行 `hold_gpu_memory.py 6`，确认显存已被占用，然后运行 `.venv-test/bin/pytest -m integration -k test_both_backends -s`。检查 design.md 列出的预期：pytest 退出码 1；失败信息；vLLM 的 `Free memory on device` 错误；Framework 的 `Backend_Process 已退出` 行；没有以 `[transformers]` 开头的行。pytest 退出后做 design.md 列出的进程、端口和显存检查，然后结束 `hold_gpu_memory.py`，确认显存回到运行前的值。
    - (b) 真实超时：不运行 `hold_gpu_memory.py`。先确认 Install_Record 记录的是 `vllm`（(a) 的第 5 步已写入），所以 (b) 的第 5 步不运行 pip。运行 `LLMFW_RUN_LIMIT_S=15 .venv-test/bin/python -m pytest -p tests.manual.shorten_run_limit -m integration -k test_both_backends -s`。检查失败信息为 `BACKEND=vllm：超过 15 秒（7.9）`，没有以 `[transformers]` 开头的行；从输出的最后几行记录超时发生时处于哪一步。pytest 退出后做同样的检查（这时没有任何计算进程）。
    - 实际结果与预期不同时，按公共要求记录。
    - 提交脚本、报告、tasks.md 和 `tasks.meta.json`。
    - _Requirements: 7.9, 7.13_
    - 设计：未核实的内容第 4 项；Testing Strategy「集成测试」

  - [ ] 24.6 第 7 项：vLLM 选择 FlashInfer 时的行为
    - 创建 `tests/manual/verify_flashinfer.sh` 和 `tests/manual/timed_run.py`。`timed_run.py` 是 design.md 第 5 项描述的启动程序：在新会话中运行命令，每行前加从启动起的秒数，记录 PID 和退出码；任务 24.7 也使用它。使用 GPU，按公共要求先检查显存。不运行 `vllm download-kernels`。
    - 按 design.md 第 7 项设置环境变量：缓存目录都在 `$T` 中；`BACKEND=vllm`、`BACKEND_ARGS=--attention-backend FLASHINFER`（环境变量覆盖 Env_File，不修改 `.env`）。运行第 1 至 3 步；第 3 步是设置 `CUDA_HOME` 的对照运行，它的结果不作为结论。
    - 报告第 7 项记录 design.md 第 2 步列出的每一项和判定结果。系统 `nvcc` 12.0 使编译失败时，按公共要求记录；是否处理（例如声明 `vllm download-kernels` 或设置 `CUDA_HOME`）由用户决定。
    - 清理按 design.md：`rm -rf "$T"`，比较运行前后 `~/.cache/flashinfer`、`~/.cache/vllm` 的修改时间。
    - 提交脚本、报告、tasks.md 和 `tasks.meta.json`。
    - _Requirements: 3.4, 3.5_
    - 设计：未核实的内容第 7 项（`timed_run.py` 见第 5 项）

  - [ ] 24.7 第 5 项：第一次安装依赖和下载模型的用时
    - 前提：任务 23 至 24.6 的改动都已提交，工作区中没有未提交的代码改动（脚本克隆已提交的代码）。`/home` 所在分区的空闲空间不少于 20 GB（design.md 估计需要约 14 GB，另留余量），不足时停下来询问用户。使用 GPU，按公共要求先检查显存。
    - 创建 `tests/manual/verify_first_install.sh`，使用任务 24.6 的 `timed_run.py`。按 design.md 第 5 项的 5 个步骤运行：临时目录用 `mktemp -d /home/liwenchen/llmfw-first-install.XXXXXX` 创建；用环境变量把缓存改到临时目录；保留用户的 pip 配置和代理变量。每次运行最多等待 3600 秒（7.9 时限的两倍）；超过时结束这次运行的全部进程，记录到当时为止的结果。
    - 报告第 5 项记录：第 5 步的用时；下载的用时；vllm 到 Ready 的用时；切换到 transformers 时增量安装的用时；`du -sb` 得到的各项大小；判定结果（vllm 到 Ready 的用时加约 1 秒是否少于 1800 秒，7.9）。超过 1800 秒时按公共要求记录；design.md"发现的需求问题"第 7 条由任务 24.8 更新。
    - 清理按 design.md：先把报告需要的日志内容（各步骤开始行、下载计划行、最后一个下载进度行、Ready 行、错误）复制到报告，再 `rm -rf "$T"`；比较运行前后 design.md 列出的 6 个缓存目录的修改时间。
    - 提交脚本、报告、tasks.md 和 `tasks.meta.json`。
    - _Requirements: 7.9_
    - 设计：未核实的内容第 5 项；发现的需求问题第 7 条

  - [ ] 24.8 汇总验证结果
    - 在 design.md「未核实的内容」中为第 1 至 7 项写入状态（符合预期、不符合预期、本机不能验证）和结果摘要，并引用 `docs/test/verification-report.md`。design.md 要求写入结果的地方也一起更新："发现的需求问题"第 5 条（第 2 项的结果）和第 7 条（第 5 项的结果）。design.md 的其他部分、requirements.md 和产品代码不变。
    - 完成 `docs/test/verification-report.md` 的结论：每一项一行，写出状态、关键数据、是否需要用户决定，以及 design.md 给出的处理方式。
    - 在 `docs/plan/progress.md` 记录任务 24：每一项的结果、删除的临时目录、保留的 `ubuntu:24.04` 镜像、缓存目录修改时间的变化，以及需要用户决定的结果。
    - 提交 design.md、两份文档、tasks.md 和 `tasks.meta.json`。
    - _Requirements: 2.10, 2.11, 2.12, 3.4, 3.5, 3.14, 4.7, 4.15, 7.2, 7.9, 7.13_
    - 设计：未核实的内容；发现的需求问题第 5、7 条

- [ ] 25. 最终检查点
  - 运行 `.venv-test/bin/pytest`：全部通过、0 个跳过、60 秒以内。在后台运行 `.venv-test/bin/python tests/support/check_suite.py`，记录 (a) 至 (g) 每个条件的结果。
  - 按"验证任务的公共要求"检查进程、8000 端口、显存（空闲显存约 70% 以上）和 `.env`、`.env.example`。然后在后台运行 `.venv-test/bin/pytest -m integration -s -v`（包括 7.14 的改动），日志写到仓库之外，轮询，确认全部通过。结束后再做同样的检查，并确认 `/tmp` 中没有 `llm-framework-test-hf-home-*` 目录。
  - 失败时查明原因。原因在本轮修改的代码或测试中时：修复，重新运行 `pytest`、`check_suite.py` 和 `pytest -m integration`，记录并提交，然后通知用户（AGENTS.md 第 13 节）。原因是任务 24 记录的、需要用户决定的问题时：不修改，记录并询问用户。
  - 把结果写进 `docs/test/unit-test-report.md` 和 `docs/test/integration-test-report.md`。在 `docs/plan/progress.md` 记录最终结果和遗留问题，包括需要用户决定的验证结果和保留的 `ubuntu:24.04` 镜像。
  - 与以前的检查点相同：提交前把 tasks.md 中第 25 项标为 `[x]`，提交 tasks.md、`tasks.meta.json` 和本任务的文档改动。

## Notes

- 没有可选任务：用户要求全部测试都必须完成。
- 每个子任务都注明了需求编号和设计章节；属性测试注明了属性编号和它验证的需求编号。
- 实现时要处理的设计差异（在 `docs/plan/progress.md` 记录；design.md 已在 2026-11-01 同步以下三项，见它的附录第 1 至 3 项）：
  - Property 11 要求 L 段"紧跟模型路径"，这与 3.12 和 Property 15 中 vllm 的默认显存参数冲突。任务 5.3 按 3.12 检查。
  - 设计中 `Supervisor.__init__` 没有内部端口参数。任务 12.4 增加这个参数。
  - 设计的集成测试使用"当前环境"，但 conftest 已删除 `HF_*` 环境变量并改了 `HF_HOME`，socket 守卫也会拦截外网连接。任务 1.2 保存原始环境变量，并对集成测试关闭守卫；任务 20.1 使用原始环境变量。
- 需要停下来询问用户的情况：git 没有配置用户名或邮箱（1.1）；测试依赖安装失败（1.1）；pip 不把 `.pth` 加入的包视为已安装（15.3）；集成测试需要 `vllm download-kernels`（20.2）。
- 本轮（任务 22 至 25）需要停下来询问用户的情况：
  - 22.1：有 remote；HEAD 不是 `901003e`；暂存区不为空；amend 之后 `git diff 901003e HEAD` 不为空，或提交信息的格式不对。
  - 22.2：匹配前缀的目录与列出的 7 个不同；有目录不属于当前用户，或正被进程使用。
  - 22.3：`git status --short` 中有任务列出的文件以外的改动。
  - 24.4 至 24.7 和 25：空闲显存低于总显存的约 70%。不要结束不是自己启动的进程。
  - 24.1 至 24.7：验证方法在本机不能执行（design.md 写明的备用方法除外）。
  - 24.7：`/home` 所在分区的空闲空间少于 20 GB。
  - 25：集成测试失败的原因是任务 24 记录的、需要用户决定的问题。
- 本轮不需要停下来、但要在任务的返回信息中写明并由用户决定的情况：验证结果不符合预期（Overview 中"验证任务的公共要求"）；23.6 中 `check_suite.py` 的 (e) 仍不能运行（任务 24.1 处理）。
- 本轮在 tasks.md 中做的决定（用户可以在执行前修改）：
  - 22.1 不修改仓库中的文件，这样它可以与修改 `docs/plan/progress.md` 的 22.2 同时执行；22.3 把 22.1 的结果记入 progress.md，并把这条记录与 spec 文档一起提交。
  - amend 之后 design.md 第 9 行引用的 `901003e` 只在 reflog 中。22.3 把它改为新哈希，design.md 的其他内容不变。
  - 24.1 拉取的 `ubuntu:24.04` 镜像保留：之后每次运行 `check_suite.py` 的 (e) 都使用它。是否删除由用户决定；删除后 (e) 报告"没有在断网环境中验证"。
  - 24.4、24.5 按 design.md 在真实环境中运行 Backend，Backend 可能更新自己的缓存；任务记录缓存目录修改时间的变化，不把缓存改到临时目录（改到临时目录时缓存是空的，Backend 可能为下载 kernel 等访问网络，24.4 的结果就不能代表真实环境）。
  - 等待上限：24.3 每次运行 600 秒；24.7 每次运行 3600 秒。design.md 没有规定这两个上限。

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2", "1.3"] },
    { "id": 2, "tasks": ["2.1", "2.9", "3.1"] },
    { "id": 3, "tasks": ["2.2", "2.10", "3.2"] },
    { "id": 4, "tasks": ["2.3", "3.3"] },
    { "id": 5, "tasks": ["2.4"] },
    { "id": 6, "tasks": ["2.5"] },
    { "id": 7, "tasks": ["2.6"] },
    { "id": 8, "tasks": ["2.7"] },
    { "id": 9, "tasks": ["2.8"] },
    { "id": 10, "tasks": ["5.1"] },
    { "id": 11, "tasks": ["5.2"] },
    { "id": 12, "tasks": ["5.3", "5.6"] },
    { "id": 13, "tasks": ["5.4", "5.7", "5.9", "6.1"] },
    { "id": 14, "tasks": ["5.5", "5.8", "6.2"] },
    { "id": 15, "tasks": ["8.1", "8.7"] },
    { "id": 16, "tasks": ["8.2", "8.3", "8.4"] },
    { "id": 17, "tasks": ["8.5", "8.6"] },
    { "id": 18, "tasks": ["8.8"] },
    { "id": 19, "tasks": ["8.9"] },
    { "id": 20, "tasks": ["10.1", "10.7"] },
    { "id": 21, "tasks": ["10.2", "10.5"] },
    { "id": 22, "tasks": ["10.3", "10.6"] },
    { "id": 23, "tasks": ["10.4"] },
    { "id": 24, "tasks": ["10.8"] },
    { "id": 25, "tasks": ["10.9"] },
    { "id": 26, "tasks": ["12.1", "12.6"] },
    { "id": 27, "tasks": ["12.2", "12.3", "12.4"] },
    { "id": 28, "tasks": ["12.5"] },
    { "id": 29, "tasks": ["13.1"] },
    { "id": 30, "tasks": ["13.2"] },
    { "id": 31, "tasks": ["13.3"] },
    { "id": 32, "tasks": ["13.4"] },
    { "id": 33, "tasks": ["13.5"] },
    { "id": 34, "tasks": ["13.6"] },
    { "id": 35, "tasks": ["15.1", "15.3"] },
    { "id": 36, "tasks": ["15.2", "15.7"] },
    { "id": 37, "tasks": ["15.4"] },
    { "id": 38, "tasks": ["15.5"] },
    { "id": 39, "tasks": ["15.6"] },
    { "id": 40, "tasks": ["17.1", "18.1"] },
    { "id": 41, "tasks": ["17.2"] },
    { "id": 42, "tasks": ["18.2"] },
    { "id": 43, "tasks": ["18.3"] },
    { "id": 44, "tasks": ["20.1"] },
    { "id": 45, "tasks": ["20.2"] },
    { "id": 46, "tasks": ["22.1", "22.2"] },
    { "id": 47, "tasks": ["22.3"] },
    { "id": 48, "tasks": ["23.1"] },
    { "id": 49, "tasks": ["23.2"] },
    { "id": 50, "tasks": ["23.3"] },
    { "id": 51, "tasks": ["23.4"] },
    { "id": 52, "tasks": ["23.5"] },
    { "id": 53, "tasks": ["23.6"] },
    { "id": 54, "tasks": ["24.1"] },
    { "id": 55, "tasks": ["24.2"] },
    { "id": 56, "tasks": ["24.3"] },
    { "id": 57, "tasks": ["24.4"] },
    { "id": 58, "tasks": ["24.5"] },
    { "id": 59, "tasks": ["24.6"] },
    { "id": 60, "tasks": ["24.7"] },
    { "id": 61, "tasks": ["24.8"] }
  ]
}
```
