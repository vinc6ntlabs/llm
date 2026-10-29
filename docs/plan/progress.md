# llm-execution-framework 实现进度

spec：`.kiro/specs/llm-execution-framework/`（requirements.md、design.md、tasks.md）。

## 检查点 4：配置与脱敏（任务 1 至 4）

### 改动

- 任务 1.1：`git init`；创建空包文件 `llm_framework/__init__.py`、`llm_framework/backends/__init__.py`、`tests/__init__.py`、`tests/support/__init__.py`；`pyproject.toml`（只有 pytest 配置）；`requirements-test.txt`；`.gitignore`；`.venv-test`（`pip install -r requirements-test.txt` 成功，版本与文件中固定的版本相同）。
- 任务 1.2：`tests/conftest.py`。导入时保存原始环境变量（`ORIGINAL_ENVIRON`），删除 8 个 Config_Item 和全部 `HF_*`、`HUGGING_FACE_*`，把 `HF_HOME` 设为会话临时目录；公用函数 `free_port()`、`closed_port_url()`、`child_env(**overrides)`；autouse 网络守卫；会话开始和结束时比较 `.env`、`.env.example`。
- 任务 1.3：`tests/test_static_files.py` 中 7.8 的测试。
- 任务 2.1：`llm_framework/config.py`（Config_Loader）。
- 任务 2.2 至 2.8：`tests/test_config.py`（Property 1 至 5、14 和示例测试）。
- 任务 2.9：`.env.example`，内容与设计第 10 节相同。
- 任务 2.10：`tests/test_static_files.py` 中 1.1 至 1.4、1.6、1.7、1.16 的测试。
- 任务 3.1：`llm_framework/redact.py`（`redact`、`RedactingStream`、`install`）。
- 任务 3.2、3.3：`tests/test_redact.py`（Property 6 和示例测试）。

### 验证

- `.venv-test/bin/pytest`：31 个测试全部通过，0 个跳过，pytest 报告 1.62 秒（墙钟 1.79 秒）。
- 在进程环境变量中设置 `HF_TOKEN`、`MODEL_ID`（空）、`BACKEND`、`PORT=abc`、`HOST=localhost`、`HF_ENDPOINT` 后再运行 `.venv-test/bin/pytest`：31 个测试全部通过（conftest 的环境净化有效）。
- 手动检查了两个守卫（检查后删除了临时测试文件）：连接 `8.8.8.8:53` 的测试被网络守卫判为失败；在测试中创建 `.env` 时，会话以退出码 1 结束，并输出被改变的文件。
- 手动变异检查：把 `redact` 换成 `str.replace`，Property 6 失败；放宽 IPv4 前导零检查，Property 14 失败。

### 设计决定（设计没有写明的细节）

- `EnvSyntaxError` 是 `ConfigError` 的子类。两者都有 `messages`（每项是一行完整的错误信息），`str()` 是这些行用换行连接的结果；`EnvSyntaxError` 另有 `problems`（行号和原因类别）。`app.main` 只需捕获 `ConfigError`。错误信息中的文件名固定写 `.env`（Env_File 的定义）。
- Env_File 不是有效的 UTF-8 时也抛出 `EnvSyntaxError`，原因类别为"不是有效的 UTF-8 编码"，行号是第一个无效字节所在的行。
- 生效值：环境变量中的值不做修改（1.9），所以 `Config.values` 和辅助属性 `hf_token`、`model_id`、`backend` 等返回原值，可能带两端空白。`host` 返回去掉两端空白的值，因为设计规定 HOST 用去空白后的值校验。PORT 不去空白就校验（Property 4：` 8000` 无效）。后续阶段用 `hf_token` 认证时，要把同一个字符串传给 `redact.install`。
- PORT 允许前导零（设计：`08000` 的值是 8000）。先去掉前导零再检查位数，所以很长的数字串不会触发 Python 的整数转换长度限制。
- `redact.install` 按 1.17 判断 HF_TOKEN 是否为空（去掉两端空白后为空字符串）。为空时不替换 `sys.stdout`、`sys.stderr`。`RedactingStream` 转发 `flush`、`isatty`、`fileno`、`encoding`、`errors`；不转发 `buffer`，因为直接写 `buffer` 会绕过脱敏。`install` 的受保护值由调用方（任务 13.1 的 `app.main`）传入其他 7 个 Config_Item 的生效值。
- conftest 的网络守卫对被拒绝的连接抛出 `OSError(ENETUNREACH)`（与没有外部网络时相同），同时记录这次连接，测试结束时使测试失败。这样即使被测代码捕获了这个错误，误用外网的测试也会被发现。
- `child_env()` 从净化后的环境构造：`HF_HOME` 是会话临时目录，`HF_ENDPOINT` 默认是已关闭的端口，其他 Config_Item 默认为空字符串。测试用 `from tests.conftest import ...` 导入公用函数。会话结束时删除会话临时 `HF_HOME` 目录。
- conftest 从 `llm_framework.config` 导入 `CONFIG_KEYS` 和 `PROJECT_ROOT`。`config.py` 只导入标准库，所以这不会提前导入 `huggingface_hub`。
- 1.7 的测试用 `git check-ignore --no-index`。不加 `--no-index` 时，git 对已跟踪的文件总是报告"不忽略"；`.env.example` 提交后，即使 `.gitignore` 写了 `.env*`，测试也会通过。
- `.git/info/exclude` 中加入 `.agents/`（工作流的审查文件），没有改 `.gitignore`。

### 提交后发现并修复的问题

- 第一次提交后再次运行 `.venv-test/bin/pytest`，Property 2 失败一次：生成器产生了代理字符（`\ud800`），写入 UTF-8 文件时抛出 `UnicodeEncodeError`。原因：`st.characters(blacklist_characters=...)` 不会自动排除代理字符。修复：`tests/test_config.py` 中行内字符的生成器加上 `blacklist_categories=("Cs",)`。Env_File 按 UTF-8 解码，解码结果中不会有代理字符，所以这不缩小被测的输入范围。
- 修复后用不同的 `--hypothesis-seed` 连续运行完整的 `.venv-test/bin/pytest` 6 次，每次 31 个测试全部通过（1.59 至 1.70 秒）。

### 遗留问题

- 无。

## 检查点 7：适配层与 install_info（任务 5 至 7）

### 改动

- 任务 5.1：`llm_framework/backends/base.py`（`LaunchSpec`、`BackendAdapter` 协议、`BackendArgsError`、`split_backend_args`）。
- 任务 5.2：`llm_framework/backends/vllm_adapter.py`（`VllmAdapter`，含 `gmu_default`）、`llm_framework/backends/transformers_adapter.py`（`TransformersAdapter`）。
- 任务 5.3 至 5.5：`tests/test_backend_args.py`（Property 11、15 和示例测试）。
- 任务 5.6：`llm_framework/registry.py`（`AdapterRegistry`、`DuplicateAdapterError`、`UnknownBackendError`、`DEFAULT_REGISTRY`）。
- 任务 5.7、5.8：`tests/test_registry.py`（Property 10 和 3.1 的示例测试）。
- 任务 5.9：`tests/test_adapters.py`（3.4 的 argv 检查；3.9 的子进程导入检查）。
- 任务 6.1：`llm_framework/install_info.py`（`CORE_REQUIREMENTS`、`main`，支持 `python -m llm_framework.install_info`）。
- 任务 6.2：`tests/test_install_info.py`。

### 验证

- `.venv-test/bin/pytest`：54 个测试全部通过，0 个跳过，pytest 报告 1.99 秒（墙钟 2.16 秒）。本阶段新增 23 个：`test_backend_args.py` 10 个、`test_registry.py` 2 个、`test_adapters.py` 3 个、`test_install_info.py` 8 个。
- 在进程环境变量中设置 `HF_TOKEN`、`MODEL_ID`（空）、`BACKEND=x`、`BACKEND_ARGS='"'`、`PORT=abc`、`HOST=localhost`、`HF_ENDPOINT` 后运行：54 个通过。用 `--hypothesis-seed` 1 至 4 各运行一次：每次 54 个通过。
- 手动变异检查（检查后已恢复文件）：把 vllm 的默认显存参数移到 `backend_args` 之后，3 个测试失败（含 Property 15）；`get` 改为不区分大小写，Property 10 失败；`split_backend_args` 在 `shlex.split` 结果为空时返回 `[""]`，Property 11、15 和下划线写法的示例测试失败。
- 在临时目录的项目副本中运行 `python3 -m llm_framework.install_info`：输出 `transformers`、`huggingface_hub==2.3.0`、`transformers[serving]==5.19.0`，退出码 0；`BACKEND=nope` 时输出 3.3 的错误，退出码 1。单元测试不用 `-m` 运行它，因为 `-m` 读取项目根目录的 `.env`（7.10）；任务 15 的 `start.sh` 测试会在项目副本中通过 `-m` 运行它。

### 设计决定（设计没有写明的细节）

- Property 11 与 3.12 的差异：Property 11 写于 3.12 之前，要求 L 段"紧跟模型路径"。vllm 适配器在 L 中没有连字符写法的显存参数时，模型路径之后先是 `--gpu-memory-utilization`、`0.7`，然后才是 L 段。`test_property_11_backend_args_round_trip` 按 3.12 检查：对 vllm，L 段从模型路径之后第 3 个元素开始（有显存参数时从紧跟模型路径的位置开始）；对 transformers，L 段紧跟模型路径。
- 错误信息格式：`BackendArgsError` 为 `[llm-framework] 配置错误：BACKEND_ARGS 的值无法拆分：<值>（原因：<shlex 的原因>）。`；`UnknownBackendError` 为 `[llm-framework] 配置错误：BACKEND 的值没有对应的 Backend_Adapter：<值>（已登记的名称：<按名称排序，用 ", " 连接>）。`；`DuplicateAdapterError` 为 `[llm-framework] Backend_Adapter 的名称已登记：<名称>`。三个异常只带信息字符串，没有其他属性。
- 适配器的 `name` 和 `requirements` 是类属性；`launch_spec` 把 `model_dir` 和 `port` 转为字符串放入 `argv`。适配器模块用绝对导入（`from llm_framework.backends.base import LaunchSpec`）。
- `registry.get` 用 `Config.backend` 的原值查找（第 1 阶段的决定：环境变量的值不修改）。所以环境变量 `BACKEND=" vllm"` 不匹配 `vllm`，按 3.3 报错；Env_File 中的值已按 1.8 去掉两端空白。`install_info` 第 1 行输出的也是这个原值。
- `install_info.main` 捕获 `ConfigError`（含 `EnvSyntaxError`）和 `UnknownBackendError`，把 `str(exc)` 写到 stderr，所以输出与 Framework 的错误信息相同。
- 3.9 和 install_info 只导入标准库的检查在子进程中运行。install_info 的检查用 `python -I -S`，排除 site-packages 中 `.pth` 文件预先导入的模块；判断标准是模块的顶层名称在 `sys.stdlib_module_names` 中，或是 `llm_framework`，或是 `__main__`。

### 遗留问题

- 无。
