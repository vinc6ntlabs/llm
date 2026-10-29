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

- [ ] 8. Model_Downloader
  - [ ] 8.1 实现 `llm_framework/downloader.py` 的纯函数
    - 实现 `DEFAULT_ENDPOINT`、`HUB_TIMEOUT_S`、`WEIGHT_EXTENSIONS`、`hub_address`、`select_download_set`、`FailureKind`、`classify_failure`、`uses_complete_copy`、`failure_message`。
    - `classify_failure` 只看异常类型和 HTTP 状态码，不看错误信息文本（AGENTS.md 第 5 节）。`huggingface_hub` 只在函数内导入。
    - _Requirements: 2.4, 2.5, 2.6, 2.8, 2.9, 2.10, 2.11, 2.12_
    - 设计：Components and Interfaces 第 5 节「`select_download_set`」「`classify_failure`」；关键设计决定 6

  - [ ] 8.2 编写 Property 7 的属性测试（`tests/test_download_set.py`）
    - **Property 7: Download_Set 选择规则**
    - **Validates: Requirements 2.5, 2.6**
    - 设计：Correctness Properties「Property 7」

  - [ ] 8.3 编写 Property 8 的属性测试（`tests/test_downloader.py`）
    - **Property 8: 按状态码分类，HTTP 错误不回退**
    - **Validates: Requirements 2.8, 2.9, 2.12**
    - 设计：Correctness Properties「Property 8」

  - [ ] 8.4 实现 Complete_Copy 记录（`llm_framework/downloader.py`）
    - 实现 `CompleteCopy`、`write_complete_copy`（先写临时文件，再 `os.replace`）和 `find_complete_copy`。记录路径和格式按 Data Models「Complete_Copy 记录」；无法解析的记录被忽略。
    - _Requirements: 2.10, 2.15_
    - 设计：Components and Interfaces 第 5 节「Complete_Copy 记录」；Data Models

  - [ ] 8.5 编写 Property 9 的属性测试（`tests/test_downloader.py`）
    - **Property 9: Complete_Copy 选择**
    - **Validates: Requirements 2.10, 2.15**
    - 设计：Correctness Properties「Property 9」

  - [ ] 8.6 实现 `ensure_model`（`llm_framework/downloader.py`）
    - 导入 `huggingface_hub` 之前设置 `HF_HOME` 和 `HF_ENDPOINT` 环境变量；`HF_TOKEN` 不为空时传入该字符串，为空时传入 `token=False`；所有调用显式传入 `endpoint=` 和 `cache_dir=`；Model_Cache 路径是绝对路径。
    - 流程按设计中的流程图：`model_info(files_metadata=True, timeout=timeout_s)` → `select_download_set` → 输出要下载的文件数和总大小 → 逐个 `hf_hub_download(revision=<commit 哈希>)` 并输出累计进度 → 检查每个文件存在且大小正确 → 写 Complete_Copy 记录 → 返回 snapshot 目录。
    - 无法连接时用 `find_complete_copy` 回退并输出警告；其他失败抛出带错误信息的异常，由 `app.main`（任务 13.1）输出并以 1 退出。失败时不删除任何文件。
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.7, 2.8, 2.9, 2.10, 2.11, 2.12, 2.13, 2.14, 2.15_
    - 设计：Components and Interfaces 第 5 节「准备环境」「`ensure_model` 的流程」；Error Handling

  - [ ] 8.7 实现 HF_Hub 测试替身（`tests/support/fake_hub.py`）
    - 按设计「测试替身」实现：在测试进程的线程中运行，监听 `127.0.0.1:<随机端口>`；提供 `GET /api/models/{repo_id}` 和 `HEAD`、`GET /{repo_id}/resolve/{revision}/{path}`（支持 `Range`）；支持错误状态码模式（可以在 `X-Error-Message` 中回显 `authorization` 头）、单个文件出错模式和接受连接但不响应的模式；记录每个请求的方法、路径和请求头。
    - 先阅读 `.venv-test` 中 `huggingface_hub` 2.3.0 的源代码，确认替身返回的响应头满足普通 HTTP 下载的要求，不返回 Xet 相关的响应头。
    - _Requirements: 7.5_
    - 设计：Testing Strategy「测试替身」

  - [ ] 8.8 编写 7.5 列出的 7 个下载场景的测试（`tests/test_downloader.py`）
    - 每个场景一个测试：下载成功（2.1）；Model_Cache 中已有部分文件，包括 `.incomplete` 残留和内容已变化的文件，只请求缺少的文件（2.2）；401（2.8）；403（2.8）；404（2.9）；无法连接且有 Complete_Copy（2.10）；无法连接且没有 Complete_Copy（2.11）。
    - 401、403、404 的测试预先放入 Complete_Copy，检查仍然失败。无法连接用已关闭的端口；警告和错误信息含替身地址。
    - _Requirements: 2.1, 2.2, 2.8, 2.9, 2.10, 2.11, 7.5_
    - 设计：Testing Strategy「覆盖矩阵」

  - [ ] 8.9 编写其他下载行为的示例测试（`tests/test_downloader.py`）
    - 2.3：`HF_TOKEN` 不为空时，替身收到的每个请求都带 `authorization` 头。2.13：`HF_TOKEN` 为空时不带 `authorization` 头，即使 `HF_HOME` 下保存了 token 文件。2.4：全部请求发往 `HF_ENDPOINT`。2.7：输出含已下载量和总量。
    - 2.12：替身返回 500 时失败并输出错误原文；Model_Cache 没有写权限时失败。2.14：某个文件出错时，已完整下载的文件仍在 Model_Cache 中。
    - 2.10：替身接受连接但不响应时，用较短的 `timeout_s`（例如 0.5 秒）判定为无法连接。2.11：`HF_ENDPOINT` 为空时 `hub_address()` 返回 `https://huggingface.co`（只测函数，不访问外网）。
    - _Requirements: 2.3, 2.4, 2.7, 2.10, 2.11, 2.12, 2.13, 2.14_
    - 设计：Testing Strategy「覆盖矩阵」；Error Handling「补充说明」

- [ ] 9. 检查点：Model_Downloader
  - 确认全部测试通过；有问题时询问用户。
  - 按 Overview 中检查点的步骤记录和提交。

- [ ] 10. Service 代理
  - [ ] 10.1 实现 `llm_framework/service.py` 的纯函数
    - 实现 `BindPlan`、`resolve_bind`、`format_api_base_url`、`models_payload`、`ErrorReply`（OpenAI 格式的错误回复）和 `prepare_chat_request`。
    - `resolve_bind` 由 HOST 字面量决定地址族，不调用 `getaddrinfo`；`::` 及其等价写法得到 `v6only = 0`，其他 IPv6 地址得到 `v6only = 1`。
    - _Requirements: 4.1, 4.3, 4.5, 4.12, 4.14, 4.15_
    - 设计：Components and Interfaces 第 6 节；Data Models「Service 绑定计划」「Service 的请求和回复」

  - [ ] 10.2 编写 Property 12 的属性测试（`tests/test_service.py`）
    - **Property 12: 模型列表只含 MODEL_ID**
    - **Validates: Requirements 4.3**
    - 设计：Correctness Properties「Property 12」

  - [ ] 10.3 编写 Property 13 的属性测试（`tests/test_service.py`）
    - **Property 13: 请求模型名检查**
    - **Validates: Requirements 4.12**
    - 设计：Correctness Properties「Property 13」

  - [ ] 10.4 编写 Property 16 的属性测试（`tests/test_service.py`）
    - **Property 16: API_Base_URL 格式**
    - **Validates: Requirements 4.5**
    - 设计：Correctness Properties「Property 16」

  - [ ] 10.5 实现 `Service` 的绑定和停止（`llm_framework/service.py`）
    - `ThreadingHTTPServer` 子类按 `BindPlan` 设置 `address_family`，用 `bind_and_activate=False` 构造；绑定前设置 `IPV6_V6ONLY` 并用 `getsockopt` 读回；`::` 读回非 0 时按 4.7 失败；`Service.__init__` 中完成绑定和监听，Ready 之前不调用 `serve_forever()`。
    - 绑定失败时抛出的错误含 `HOST`、`PORT` 的值和原因（`strerror`）。实现 `stop()`。
    - _Requirements: 4.1, 4.7, 4.14, 4.15_
    - 设计：Components and Interfaces 第 6 节「绑定」「4.7 的检测」

  - [ ] 10.6 实现 `Service.start()` 和请求处理（`llm_framework/service.py`）
    - `protocol_version = "HTTP/1.1"`。`GET /v1/models` 返回 `models_payload()`。`POST /v1/chat/completions` 按设计的 6 个步骤处理：411、400、404，转发到 `127.0.0.1:<upstream_port>`；`text/event-stream` 用 `read1()` 逐块写出并 `flush()`，带 `Connection: close`；上游无法连接或在发送响应头前断开时返回 502；客户端断开时关闭上游连接。其他路径返回 404。
    - _Requirements: 4.2, 4.3, 4.4, 4.12, 4.13_
    - 设计：Components and Interfaces 第 6 节「协议」「`POST /v1/chat/completions`」

  - [ ] 10.7 实现 Fake_Backend 服务进程的 HTTP 部分（`tests/support/fake_backend_server.py`）
    - 只用标准库。`/health` 返回 200；`/v1/chat/completions` 返回固定回复 `fake-backend-reply` 的 ChatCompletion JSON，`stream` 为真时返回多个 SSE 数据块；`--no-done` 时流末尾不发 `data: [DONE]`（模拟 transformers serve）；启动时向 stdout 和 stderr 各写一行带时间戳的日志。
    - 用 `parse_known_args` 解析参数（未知参数不报错）。提供一个可以在测试线程中启动服务的函数，供任务 10.8 使用；作为脚本运行时监听 `--port` 指定的端口。
    - _Requirements: 4.4, 4.13, 7.4_
    - 设计：Testing Strategy「测试替身」「Fake_Backend」

  - [ ] 10.8 编写 Service 请求处理的示例测试（`tests/test_service.py`）
    - 在测试线程中启动 Fake_Backend 服务作为上游，用 `openai` 客户端访问 Service：`models.list()` 只有 `MODEL_ID`（4.2、4.3）；非流式请求读到 `fake-backend-reply`（4.4）；流式请求读完全部数据块，包括没有 `[DONE]` 的情况（4.13）；模型名不匹配时得到 `NotFoundError`，信息含请求的模型名（4.12）。
    - 400、411、502 和其他路径的 404 回复使用 OpenAI 错误格式。
    - _Requirements: 4.2, 4.3, 4.4, 4.12, 4.13_
    - 设计：Data Models「Service 的请求和回复」

  - [ ] 10.9 编写 Service 绑定的示例测试（`tests/test_service.py`）
    - 用临时端口：`127.0.0.1` 拒绝发往 `::1` 的连接，`::1` 拒绝发往 `127.0.0.1` 的连接（4.1）；`0.0.0.0` 接受 `127.0.0.1`、拒绝 `::1`（4.14）；`::` 和 `0:0:0:0:0:0:0:0` 同时接受 `::1` 和 `127.0.0.1`（4.15）。
    - 4.7：端口已被占用（`EADDRINUSE`）、本机没有该地址（例如 `192.0.2.1`，`EADDRNOTAVAIL`）时失败，错误含 `HOST`、`PORT` 的值和原因；用 `monkeypatch` 模拟 `IPV6_V6ONLY` 读回非 0，检查 `::` 失败。
    - 测试环境需要 IPv6 回环地址 `::1`；没有时测试失败，不跳过（7.2）。
    - _Requirements: 4.1, 4.7, 4.14, 4.15_
    - 设计：Testing Strategy「IPv6 测试前提」；Data Models「Service 绑定计划」

- [ ] 11. 检查点：Service
  - 确认全部测试通过；有问题时询问用户。
  - 按 Overview 中检查点的步骤记录和提交。

- [ ] 12. 进程管理
  - [ ] 12.1 实现 `llm_framework/process_tree.py`
    - 实现 `set_child_subreaper`（`ctypes` 调用 `prctl(36, 1)`）、`live_descendants`（读取 `/proc/*/stat`，不计僵尸进程）、`signal_pids`（忽略 `ProcessLookupError`）和 `reap_zombie_children`。
    - _Requirements: 4.10, 4.11_
    - 设计：Components and Interfaces 第 7 节；Architecture「进程模型」

  - [ ] 12.2 在 `tests/conftest.py` 中加入进程清理
    - 会话开始时调用 `set_child_subreaper()`；提供一个在 fixture 结束时结束整个进程树的辅助函数；会话结束钩子结束剩余的后代进程，在仍有存活进程时使会话失败。
    - _Requirements: 7.12_
    - 设计：Testing Strategy「隔离」

  - [ ] 12.3 编写进程树的测试（`tests/test_process_tree.py`）
    - 在一个子进程中运行检查（避免 `waitpid` 影响 pytest 进程的其他子进程）：成为子进程收养者后，双重 fork 加 `setsid` 产生的孤儿进程能被 `live_descendants` 找到；`signal_pids` 结束它们；`reap_zombie_children` 回收僵尸；之后 `live_descendants` 为空。
    - docstring 说明原因：Backend 的子进程脱离进程组后，Framework 仍要找到并结束它们，否则遗留进程会继续占用 GPU 显存和端口。
    - _Requirements: 4.10, 4.11_
    - 设计：Architecture「进程模型」

  - [ ] 12.4 实现 `llm_framework/supervisor.py` 的启动和 Ready 检测
    - 实现 `Timeouts`（默认 20 秒和 30 秒）和 `StopFlag`（信号处理函数只记录信号编号和 `time.monotonic()`，不用锁）。
    - 实现取得内部端口的辅助函数（绑定 `("127.0.0.1", 0)` 后关闭）。设计中的 `Supervisor.__init__` 没有内部端口参数：`app.main` 把同一个端口传给 `launch_spec()` 和 `Supervisor`，实现时增加这个参数，并在 `docs/plan/progress.md` 记录。
    - Backend 的环境变量按 Data Models「Backend_Process 的环境变量」；`Popen(..., stdin=DEVNULL, start_new_session=True)`，不重定向 stdout 和 stderr；可执行文件不存在时输出路径并提示运行 `./start.sh`，返回 1。
    - Ready 检测线程每 0.5 秒请求一次 `health_path`（单次超时 2 秒）；主线程每 0.1 秒轮询，看到 Ready 后调用 `service.start()` 并输出 Ready 行（API_Base_URL 和 `MODEL_ID`）。
    - _Requirements: 3.4, 4.5, 4.6_
    - 设计：Components and Interfaces 第 7 节；Data Models「Backend_Process 的环境变量」「Timeouts」

  - [ ] 12.5 实现 `Supervisor` 的退出检测和停止流程（`llm_framework/supervisor.py`）
    - Backend_Process 提前退出时输出退出状态（`退出码 N` 或信号名称），按停止流程结束剩余进程，在 `exit_deadline_s` 内返回 1。
    - 停止流程按设计的 5 个步骤：SIGTERM → 每 0.1 秒检查 `live_descendants` 直到 `stop_grace_s` → 对剩余进程发 SIGKILL → 等到 `exit_deadline_s` 并回收僵尸 → 停止 Service。收到信号时返回 0；到 `exit_deadline_s` 仍有进程时输出警告和 PID（设计"发现的需求问题"第 10 条）。
    - _Requirements: 4.8, 4.9, 4.10, 4.11_
    - 设计：Components and Interfaces 第 7 节「停止流程」；Architecture「运行状态」

  - [ ] 12.6 实现 Fake_Backend 适配器和行为参数
    - `tests/support/fake_backend.py`：`name = "fake"`，`requirements = ()`，`argv = [sys.executable, <fake_backend_server.py 路径>, model_dir, *backend_args, "--port", port]`，`upstream_model = model_id`。
    - 在 `tests/support/fake_backend_server.py` 中加入行为参数：`--ready-delay S`、`--exit-after S --exit-code N`、`--kill-self SIG`、`--ignore-sigterm`、`--spawn-child`、`--spawn-orphan`、`--record PATH`（写入 argv、部分环境变量、PID、子进程 PID 和变为健康的时间）。
    - _Requirements: 7.4_
    - 设计：Testing Strategy「测试替身」「Fake_Backend」

- [ ] 13. `app.main` 启动编排与端到端测试
  - [ ] 13.1 实现 `llm_framework/app.py` 和 `llm_framework/__main__.py`
    - `main(env_file, timeouts, registry)` 按设计第 8 节的 8 个步骤执行：信号处理和子进程收养者 → `load_config` → `redact.install` 并输出 8 行生效配置 → `registry.get` → `split_backend_args` → `Service(HOST, PORT, MODEL_ID)` → 在线程中运行 `ensure_model`，主线程每 0.1 秒检查信号（收到信号时刷新输出流后 `os._exit(0)`）→ `launch_spec` 和 `Supervisor.run`。
    - 第 2 至 6 步不访问网络；每一步之后检查信号标志，收到信号时返回 0。错误输出后返回 1。Framework 自身的每条消息写出后立即 `flush()`。
    - `__main__.py` 只有 `sys.exit(main())`。
    - _Requirements: 1.10, 1.11, 1.14, 1.15, 1.18, 1.19, 2.1, 3.2, 3.3, 3.4, 3.10, 4.5, 4.7, 4.9_
    - 设计：Components and Interfaces 第 8 节；Architecture「启动顺序」

  - [ ] 13.2 实现测试入口 `tests/support/run_framework.py`
    - 把项目根目录加入 `sys.path`，在 `DEFAULT_REGISTRY` 中登记 `fake` 和第二个 Fake 适配器（例如 `fake-alt`，固定回复不同，供 3.7 使用），然后 `sys.exit(app.main(env_file=<参数>, timeouts=Timeouts(stop_grace_s=1.0, exit_deadline_s=3.0)))`。
    - _Requirements: 3.7, 3.8, 7.4_
    - 设计：关键设计决定 4、5；Testing Strategy「测试入口」

  - [ ] 13.3 编写 7.4 的主流程端到端测试（`tests/test_framework_e2e.py`）
    - 用 HF_Hub 替身提供一个小模型仓库，`BACKEND=fake` 启动 `run_framework.py`：等到 Ready 行；`GET /v1/models` 含 `MODEL_ID`；`POST /v1/chat/completions` 的 `choices[0].message.content` 等于 `fake-backend-reply`；发送 SIGTERM 后 Framework 以 0 退出，Fake_Backend 启动的全部进程都已结束。
    - _Requirements: 7.4, 2.1, 3.2, 3.8, 4.1, 4.2, 4.3, 4.4, 4.9, 4.11_
    - 设计：Testing Strategy「测试替身」

  - [ ] 13.4 编写启动前检查和输出的端到端测试（`tests/test_framework_e2e.py`）
    - 退出码 1 和输出：`MODEL_ID`、`BACKEND` 为空时输出每个名称（1.10）；`PORT` 无效（1.11）；Env_File 有无效行时只输出行号（1.18）；`HOST` 无效（1.19）。
    - 3.3、3.10、4.7（端口被占用、本机没有该地址）：退出码 1，输出规定的值，替身收到的请求数为 0。
    - 1.14：8 行生效配置在替身收到第一个请求之前已经输出，`HF_TOKEN` 显示为 `***`。1.15：替身用 500 模式回显 `authorization` 头时，Framework 的 stdout 和 stderr 中没有 token。
    - 下载失败时 Framework 以 1 退出（以 404 为例，2.9）。
    - _Requirements: 1.10, 1.11, 1.14, 1.15, 1.18, 1.19, 2.9, 3.3, 3.10, 4.7_
    - 设计：Error Handling；Testing Strategy「覆盖矩阵」

  - [ ] 13.5 编写 Backend 启动和运行的端到端测试（`tests/test_framework_e2e.py`）
    - 3.4：`--record` 记录的 argv 含本地 snapshot 目录，环境变量有 `HF_HUB_OFFLINE=1`，没有 `HF_TOKEN` 和 `HUGGING_FACE_HUB_TOKEN`。3.5：`BACKEND_ARGS` 中的 `$HOME`、`*`、`$(date)` 原样到达 Fake_Backend 进程。
    - 3.7：只把 `BACKEND` 从 `fake` 改为第二个 Fake 适配器，API_Base_URL 相同，两个请求都能处理。3.8、3.9：测试环境没有安装 vLLM 和 Transformers，新登记的适配器仍可选择和启动。
    - 4.1：Ready 后 API_Base_URL 可以访问；`HOST=127.0.0.1` 时发往 `::1` 的连接被拒绝。`HOST=::1` 时 Ready 行中的地址为 `http://[::1]:<PORT>/v1`。
    - 4.5：用 `--ready-delay`，Ready 行在 Fake_Backend 变为健康后 2 秒内出现。4.6：Fake_Backend 写到 stdout 和 stderr 的行在 1 秒内出现在 Framework 的输出中。
    - _Requirements: 3.4, 3.5, 3.7, 3.8, 3.9, 4.1, 4.5, 4.6_
    - 设计：Testing Strategy「测试替身」「覆盖矩阵」

  - [ ] 13.6 编写停止和失败的端到端测试（`tests/test_framework_e2e.py`）
    - 4.8：Fake_Backend 在 Ready 之前和之后用 `--exit-after`、`--kill-self` 退出时，Framework 在 `exit_deadline_s` 内以非零退出码结束，输出退出码或信号名称。
    - 4.9：SIGTERM 和 SIGINT 各一次，Fake_Backend 收到停止请求，Framework 在 `exit_deadline_s` 内以 0 退出。4.10：`--ignore-sigterm` 时，`stop_grace_s` 后进程被 SIGKILL 结束。4.11：`--spawn-child`、`--spawn-orphan` 产生的进程在 Framework 退出前都已结束。
    - 下载期间收到 SIGTERM（替身不响应模式）时以 0 退出，已完整下载的文件保留（2.14）。`Timeouts()` 的默认值是 20 秒和 30 秒（4.9、4.10）。
    - _Requirements: 2.14, 4.8, 4.9, 4.10, 4.11_
    - 设计：Components and Interfaces 第 7 节「停止流程」；关键设计决定 5

- [ ] 14. 检查点：Framework 端到端
  - 确认全部测试通过；有问题时询问用户。
  - 确认不带参数的 `pytest` 在 60 秒内结束（7.3）；超出时改用轮询和更短的等待，不使用固定的长 `sleep`。
  - 按 Overview 中检查点的步骤记录和提交。

- [ ] 15. Start_Script
  - [ ] 15.1 实现 `start.sh` 的第 (1) 至 (4) 步和第 (6) 步
    - 开头按设计：`#!/usr/bin/env bash`、`set -u`、`cd "$(dirname "$0")"`、`VENV`、`STATE`、`PY`。每一步开始时输出 `[start.sh] 第 N 步：<名称>`；失败时向 stderr 输出 `[start.sh] 第 N 步（<名称>）失败：<原因>`，以 1 退出，不执行后续步骤。所有命令都不读取标准输入。
    - 各步骤的动作和失败条件按设计第 9 节的表格；第 (3) 步只在 `$STATE/venv-ready` 不存在时运行 `python3 -m venv --clear .venv`；第 (6) 步用 `exec "$PY" -m llm_framework`。
    - 运行 `chmod +x start.sh` 和 `git add start.sh`，使 git 记录为 `100755`。
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.7, 5.8, 5.9_
    - 设计：Components and Interfaces 第 9 节；关键设计决定 3

  - [ ] 15.2 实现 `start.sh` 的第 (5) 步（安装依赖和 Install_Record）
    - 按设计「安装依赖（第 (5) 步）」：读取 `$STATE/install-record`；`BACKEND` 相同且两边的 Dependency_Spec 按 `sort -u` 后相同时复用，不运行 pip；否则先删除 Install_Record 并检查 `rm` 的退出码，确认文件已不存在后运行 `"$PY" -m pip install --no-input <Dependency_Spec>`（不带 `--upgrade`），成功后先写 `install-record.tmp` 再 `mv -f` 为 `install-record`。
    - 任何失败都不删除 `.venv`，也不留下 Install_Record。
    - _Requirements: 5.5, 5.6, 5.10, 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 8.7_
    - 设计：Components and Interfaces 第 9 节「安装依赖（第 (5) 步）」；Data Models「Start_Script 状态记录」

  - [ ] 15.3 实现 `start.sh` 测试的支持代码
    - `tests/support/project_copy.py`：把 `start.sh`、`.env.example`、`llm_framework/` 复制到 `tmp_path`，写入测试用 `.env`；构造环境变量：`PYTHONPATH` 依次为临时项目、`tests/support/site`、仓库根目录，`PIP_NO_INDEX=1`、`PIP_FIND_LINKS=<本地 wheel 目录>`、`PIP_CACHE_DIR=<临时目录>`。
    - `tests/support/wheels.py`：用 `zipfile` 生成只含元数据的 dummy wheel，支持版本号和 `Requires-Dist`（用于 8.2 的间接依赖和 8.3 的版本保持）。
    - `tests/support/site/sitecustomize.py`：登记 `fake-a`（`dummy-a==1.0`）、`fake-b`（`dummy-b==1.0`）、`fake-c`（`dummy-missing==1.0`），它们启动的进程与 Fake_Backend 相同。测试可以通过一个只供测试使用的环境变量改变 `fake-a` 的依赖条目，模拟升级 Framework 后 Dependency_Spec 变化。
    - 在 `project_copy.py` 中提供预先创建 `.venv` 的函数：在 `site-packages` 中写一个指向 `.venv-test` 的 `site-packages` 的 `.pth` 文件，再写入 `venv-ready` 标记。先验证 pip 会把这样加入的 `huggingface_hub==2.3.0` 视为已安装（设计"未核实的内容"第 5 条）；不成立时停下来，向用户说明并询问替代方案。
    - _Requirements: 7.10, 7.11_
    - 设计：Testing Strategy「start.sh 测试的环境」

  - [ ] 15.4 编写 `start.sh` 步骤和失败处理的测试（`tests/test_start_script.py`）
    - 5.2：步骤按 (1) 至 (6) 的顺序执行，标准输入关闭时也能完成；`.venv` 存在但没有 `venv-ready` 时重新创建。5.3：没有 `.env` 时以非零退出码结束并输出 `cp .env.example .env`。
    - 5.4：用 `PATH` 中的 `python3` 替身检查 3.10、3.11、3.14、3.15 和"没有 `python3`"，输出支持范围和检测结果。
    - 5.7：第 (1) 至 (5) 步任何一步失败时输出步骤名称和原因，不执行后续步骤（包括第 (4) 步 `BACKEND` 为空或未登记）。5.10：离线时第 (5) 步因缺少 `huggingface_hub` 失败，`.venv` 和已安装的包保留。
    - _Requirements: 5.2, 5.3, 5.4, 5.7, 5.10_
    - 设计：Testing Strategy「start.sh 测试的环境」「覆盖矩阵」

  - [ ] 15.5 编写 Install_Record 和需求 8 的测试（`tests/test_start_script.py`）
    - 按设计「需求 8 的测试」逐条实现：8.1（条目顺序不同或有重复时复用；条目或 `BACKEND` 不同时重新安装）；8.2（条目和间接依赖都已安装且版本满足约束，用 `importlib.metadata` 检查）；8.3（已满足约束的包不被重新安装，版本不变，`PIP_NO_INDEX=1` 下不下载）；8.4（记录内容正确，没有残留的 `install-record.tmp`）。
    - 8.5、8.6：安装失败（`fake-c`）后没有 Install_Record，下一次运行即使 `BACKEND` 和 Dependency_Spec 与上次成功时相同也重新安装；用一个不响应的本机 HTTP 服务作为 `PIP_FIND_LINKS`，在 pip 等待时用 SIGKILL 结束 `start.sh` 的进程组，之后也没有 Install_Record。8.7：`$STATE` 目录只读、Install_Record 删除失败时，第 (5) 步失败，已安装的包不变。
    - 5.5：`BACKEND` 和 Dependency_Spec 都与记录相同时不运行 pip（例如 Install_Record 的 inode 和修改时间不变）。5.6：不同时重新安装，并且不安装另一个 Fake 适配器的依赖。
    - _Requirements: 5.5, 5.6, 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 8.7_
    - 设计：Testing Strategy「需求 8 的测试」

  - [ ] 15.6 编写第 (6) 步的测试（`tests/test_start_script.py`）
    - 用预先创建的 `.venv` 和 HF_Hub 替身，`BACKEND=fake-a` 运行 `start.sh` 到 Ready：Framework 进程的 PID 等于 `start.sh` 的 PID；向该 PID 发送 SIGTERM 和 SIGINT（各一次）后以 0 退出（5.8、5.9）；Fake_Backend 提前退出时 `start.sh` 以 Framework 的退出码 1 结束（5.9）。
    - 这也说明不修改 `start.sh` 就能使用新登记的适配器（3.8）。
    - _Requirements: 3.8, 5.8, 5.9_
    - 设计：关键设计决定 3；Components and Interfaces 第 9 节

  - [ ] 15.7 为 5.1 编写测试（`tests/test_static_files.py`）
    - `git ls-files -s start.sh` 显示 `100755`；第一行是 `#!/usr/bin/env bash`。docstring 说明原因：用户克隆后不执行 `chmod` 就要能运行 `./start.sh`。
    - _Requirements: 5.1_
    - 设计：Components and Interfaces 第 9 节

- [ ] 16. 检查点：Start_Script
  - 确认全部测试通过；有问题时询问用户。
  - 确认不带参数的 `pytest` 仍在 60 秒内结束（7.3）。
  - 按 Overview 中检查点的步骤记录和提交。

- [ ] 17. README
  - [ ] 17.1 编写 `README.md`
    - 按设计「README 大纲」的章节编写；说明文字用简体中文，命令、Config_Item 名称、文件名和代码用英文。
    - `curl` 示例放在 `bash` 代码块中，Python 示例放在 `python` 代码块中，Python 示例之前给出 `pip install openai`；两个示例都用 `http://127.0.0.1:8000/v1` 和 `Qwen/Qwen2.5-0.5B-Instruct`。集成测试会原样运行这两个示例（6.11）。
    - 6.9 中各错误的终端输出要与实现的真实输出相同（从代码和测试中取原文）。写完后逐条对照 6.1 至 6.10 检查。
    - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5, 6.6, 6.7, 6.8, 6.9, 6.10_
    - 设计：Components and Interfaces 第 10 节「README 大纲」

  - [ ] 17.2 编写 README 的测试（`tests/test_static_files.py`）
    - 6.3：编号列表中 `cp .env.example .env`、编辑 `.env`、`./start.sh` 的顺序。6.5：`curl` 和 Python 示例含 `http://127.0.0.1:8000/v1` 和 Env_Example 中 `MODEL_ID` 的值，`pip install openai` 在 Python 示例之前。6.8：含 `pip install -r requirements-test.txt`、`pytest`、`pytest -m integration`。7.7：从 `.env.example` 读取全部 Config_Item 名称，每个名称都原样出现在 README 中。
    - _Requirements: 6.3, 6.5, 6.8, 7.7_
    - 设计：Testing Strategy「覆盖矩阵」

- [ ] 18. 测试覆盖检查
  - [ ] 18.1 编写 `tests/test_meta.py`
    - 从 `.kiro/specs/llm-execution-framework/requirements.md` 读取需求 1 至 5 和需求 8 的全部验收标准编号；用 `ast` 读取 `tests/test_*.py` 中全部测试函数的 docstring。
    - 检查：每个测试函数都有 docstring，并且 docstring 至少含一个 `需求号.条号` 编号；全部编号的并集包含需求 1 至 5 和需求 8 的每一条。失败信息列出缺少的编号。
    - _Requirements: 7.6_
    - 设计：Testing Strategy「方法」「测试文件」

  - [ ] 18.2 补齐测试覆盖
    - 运行 `tests/test_meta.py`，为缺少的验收标准补写测试。只有需要 NVIDIA GPU、`127.0.0.1` 以外的网络或真实模型才能验证的标准（1.5），才留给集成测试。
    - 逐个阅读测试的 docstring，缺少"为什么重要"的说明时补上（AGENTS.md 第 9 节）。
    - _Requirements: 7.6_
    - 设计：Testing Strategy「覆盖矩阵」

  - [ ] 18.3 编写并运行测试套件条件检查脚本（`tests/support/check_suite.py`）
    - 脚本把工作区复制到临时目录（`git ls-files -co --exclude-standard` 列出的文件，保留可执行位），在副本中 `git init` 和 `git add`，用 `.venv-test` 的 Python 运行不带参数的 `pytest --junitxml=<文件>`。脚本先调用 `set_child_subreaper()`。
    - 运行条件：(a) 没有 `.env`；(b) `.env` 含任意内容（包括无效行和错误的值）；(c) 进程环境变量为 8 个 Config_Item 设置任意值，`HF_HOME` 指向放有哨兵文件的目录；(d) 脚本占用 `127.0.0.1:8000`；(e) 用 `unshare -rn` 在只有回环接口的网络命名空间中运行，系统不允许时在报告中写明"没有在断网环境中验证"；(f) 在副本中加一个临时测试，它启动一个长时间运行的子进程后失败。
    - 检查：(a) 至 (e) 退出码为 0、跳过数为 0（7.2），每次少于 60 秒（7.3），每个测试的结果相同（7.10）；`.env`、`.env.example` 和哨兵文件不变（7.11）；每次 pytest 退出后，包括 (f)，脚本没有存活的后代进程（7.12）；`.venv-test` 中找不到 `vllm` 和 `transformers`（7.2）。
    - 运行脚本，修复发现的问题，把每个条件的结果和任务 18.2 的覆盖结果写进 `docs/test/unit-test-report.md`。
    - _Requirements: 7.2, 7.3, 7.10, 7.11, 7.12_
    - 设计：Testing Strategy「隔离」「时间预算」

- [ ] 19. 检查点：文档与测试覆盖
  - 确认全部测试通过；有问题时询问用户。
  - 按 Overview 中检查点的步骤记录和提交。

- [ ] 20. 集成测试（所有计划步骤完成后才运行）
  - [ ] 20.1 编写 `tests/test_integration.py`
    - 全部测试带 `@pytest.mark.integration`。
    - `test_default_model_requirements`：匿名调用 `model_info(<Env_Example 的 MODEL_ID>, token=False)`，检查 `gated` 和 `private` 为假，`safetensors.total` 不超过 1,000,000,000（1.5）。
    - `test_both_backends`：先 `vllm`、后 `transformers` 各运行一次 `./start.sh`。子进程环境用 conftest 净化之前保存的原始环境变量（不含 conftest 设置的临时 `HF_HOME`），加上 `BACKEND=<名称>`，`MODEL_ID` 和 `BACKEND_ARGS` 取 Env_Example 中的值；不修改 `.env`。用 `start_new_session=True` 启动，读输出直到 Ready 行，取得 API_Base_URL。
    - 每次运行：从 README 取出 `curl` 和 Python 示例原样运行，检查 `choices[0].message.content` 是非空字符串（6.11、4.4）；API_Base_URL 不是 `http://127.0.0.1:8000/v1` 时，按 README 6.5 的说明换成 Ready 行中的地址；再用 `openai` 客户端发送一次流式请求并读到结束（4.13）。之后向 `start.sh` 的 PID 发送 SIGTERM，确认进程退出且没有存活的后代进程，才开始下一次运行。
    - 从启动到检查完成超过 1800 秒或任何检查失败时，结束这次运行的全部进程，测试失败，不运行 `transformers`（7.13）。两次运行的 API_Base_URL 相同（3.7）。
    - _Requirements: 1.5, 3.7, 4.4, 4.13, 6.11, 7.9, 7.13_
    - 设计：Testing Strategy「集成测试」

  - [ ] 20.2 运行集成测试并记录结果
    - 前提：本机有 NVIDIA GPU，启动时约 70% 的显存空闲；第一次运行会下载数 GB 的依赖（vLLM、torch、CUDA 库）和约 1 GB 的模型。
    - `.env` 不存在时运行 `cp .env.example .env`；不要修改已有的 `.env`。
    - 按 README 的建议，先在项目根目录运行一次 `./start.sh`，完成依赖安装和模型下载（7.9 的 1800 秒时限包括这两步）。它是长时间运行的命令：用后台进程运行，看到 Ready 行后发送 SIGINT，确认以退出码 0 结束。
    - 运行 `.venv-test/bin/pytest -m integration`。把结果写进 `docs/test/integration-test-report.md`：每个 Backend 的耗时、检查结果、显存情况和失败原因。
    - 失败时修复代码，重新运行 `pytest` 和 `pytest -m integration`，记录修复，提交，然后通知用户（AGENTS.md 第 13 节）。
    - 不要默认加入 `vllm download-kernels` 安装后命令。只有集成测试因 FlashInfer kernel 失败，并得到用户同意后才加（设计"未核实的内容"第 2 条）。
    - _Requirements: 7.9, 7.13_
    - 设计：Testing Strategy「集成测试」；未核实的内容第 1、2、7 条

- [ ] 21. 最终检查点
  - 确认 `pytest` 和 `pytest -m integration` 全部通过；有问题时询问用户。
  - 在 `docs/plan/progress.md` 记录最终结果和遗留问题，提交代码，并通知用户。

## Notes

- 没有可选任务：用户要求全部测试都必须完成。
- 每个子任务都注明了需求编号和设计章节；属性测试注明了属性编号和它验证的需求编号。
- 实现时要处理的设计差异（在 `docs/plan/progress.md` 记录）：
  - Property 11 要求 L 段"紧跟模型路径"，这与 3.12 和 Property 15 中 vllm 的默认显存参数冲突。任务 5.3 按 3.12 检查。
  - 设计中 `Supervisor.__init__` 没有内部端口参数。任务 12.4 增加这个参数。
  - 设计的集成测试使用"当前环境"，但 conftest 已删除 `HF_*` 环境变量并改了 `HF_HOME`，socket 守卫也会拦截外网连接。任务 1.2 保存原始环境变量，并对集成测试关闭守卫；任务 20.1 使用原始环境变量。
- 需要停下来询问用户的情况：git 没有配置用户名或邮箱（1.1）；测试依赖安装失败（1.1）；pip 不把 `.pth` 加入的包视为已安装（15.3）；集成测试需要 `vllm download-kernels`（20.2）。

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
    { "id": 45, "tasks": ["20.2"] }
  ]
}
```
