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

## 检查点 9：Model_Downloader（任务 8 至 9）

### 改动

- 任务 8.1、8.4、8.6：`llm_framework/downloader.py`。纯函数 `hub_address`、`select_download_set`、`FailureKind`、`classify_failure`、`uses_complete_copy`、`failure_message`；Complete_Copy 记录 `CompleteCopy`、`write_complete_copy`、`find_complete_copy`；`ensure_model` 和异常 `DownloadError`。`huggingface_hub` 和 `httpx2` 只在函数内导入。
- 任务 8.2：`tests/test_download_set.py`（Property 7）。
- 任务 8.3、8.5、8.8、8.9：`tests/test_downloader.py`（Property 8、9，7.5 的 7 个下载场景，2.3、2.4、2.7、2.10 超时、2.11 `hub_address`、2.12、2.13、2.14 的示例测试）。
- 任务 8.7：`tests/support/fake_hub.py`（HF_Hub 替身）。
- `tests/conftest.py`：净化环境变量后设置 `HF_HUB_DISABLE_TELEMETRY=1`（原因见下面"设计决定"第 1 条）。

### 验证

- `.venv-test/bin/pytest`：75 个测试全部通过，0 个跳过，pytest 报告 3.89 秒（墙钟 4.08 秒）。本阶段新增 21 个：`test_download_set.py` 1 个、`test_downloader.py` 20 个。
- 在进程环境变量中设置 `HF_TOKEN`、`MODEL_ID`（空）、`BACKEND=x`、`BACKEND_ARGS='"'`、`PORT=abc`、`HOST=localhost`、`HF_ENDPOINT=http://example.com`、`HF_HUB_DISABLE_TELEMETRY=0` 后运行：75 个通过。用 `--hypothesis-seed` 1 至 3 各运行一次：每次 75 个通过。
- 手动变异检查（检查后已恢复文件）：去掉 `HF_HUB_DISABLE_TELEMETRY`，2.3 的测试失败；`HF_TOKEN` 为空时传 `token=None`，2.13 的测试失败；`classify_failure` 不看 `__cause__`，Property 8 失败；`uses_complete_copy` 总是返回真，5 个测试失败；`find_complete_copy` 不检查大小，或不检查 `repo_id`，Property 9 失败。

### 设计决定（设计没有写明的细节）

1. 关闭 huggingface_hub 的 agent 统计请求。阅读 `.venv-test` 中 huggingface_hub 2.3.0 的源代码发现：第一次构造请求头时，`utils/_detect_agent.py` 会不带 token 请求 `<constants.ENDPOINT>/api/agent-harnesses`（user-agent 统计，每天一次，结果缓存在 `HF_HOME/.agent_harnesses.json`）。生产中这是一个发往 `HF_ENDPOINT`、不带 token 的额外请求（与 2.3 冲突）；在测试进程中它发往 `https://huggingface.co`（与 7.2 冲突，conftest 的网络守卫报告了这次连接）。处理：`ensure_model` 在导入 huggingface_hub 之前设置 `HF_HUB_DISABLE_TELEMETRY=1`；conftest 在净化环境变量后设置同一个值。这个变量只关闭 user-agent 中的统计内容，不改变下载行为，用户看不到区别。它也会被 Backend_Process 继承（Backend 运行时设置 `HF_HUB_OFFLINE=1`，不访问 HF_Hub）。
2. 2.3 和 2.13 的测试在新进程中运行 `ensure_model`（删除 `HF_HUB_DISABLE_TELEMETRY`）。原因：测试进程的 huggingface_hub 在 conftest 之后就已导入，模块常量（`ENDPOINT`、`HF_TOKEN_PATH`、`HF_HUB_DISABLE_TELEMETRY`）已固定；只有新进程才与生产相同，在 `ensure_model` 设置环境变量之后导入库，所以能检查到上面的额外请求，库也会从这个测试的 `HF_HOME/token` 读取保存的 token。
3. `classify_failure` 沿 `__cause__` 链查找第一个 `HfHubHTTPError`（按状态码分类）或 `httpx2.TransportError`、`OfflineModeIsEnabled`（无法连接）；都没有时为 `OTHER`。原因：`hf_hub_download` 的 HEAD 请求失败且本地没有文件时，库把 403、5xx 和连接错误包装为 `LocalEntryNotFoundError` 再用 `raise ... from` 抛出。仍然只看类型和状态码（AGENTS.md 第 5 节）。`__context__` 不看，因为它可能是处理其他异常时偶然存在的异常。
4. `failure_message` 的"错误原文"（`OTHER` 和无法连接时）包括 `__cause__` 链中每个异常的 `类型名: 信息`，所以被包装的服务器错误信息也会输出（2.12）。错误信息格式：
   - 2.8：`[llm-framework] 下载失败：HF_Hub 拒绝访问模型 <MODEL_ID>（HTTP <状态码>）。请检查：` 加三行编号的检查提示。
   - 2.9：`[llm-framework] 下载失败：HF_Hub 上找不到模型仓库：<MODEL_ID>（HTTP 404）。`
   - 2.11：`[llm-framework] 下载失败：无法连接 HF_Hub：<地址>。Model_Cache 中没有 <MODEL_ID> 的完整副本。（<错误原文>）`
   - 2.12：`[llm-framework] 下载失败：<错误原文>`
   - 2.10 的警告（stderr）：`[llm-framework] 警告：无法连接 HF_Hub：<地址>。使用 Model_Cache 中已有的副本（版本 <commit 哈希>）：<snapshot 目录>`
5. `ensure_model` 失败时抛出 `DownloadError`，`str()` 是上面的完整错误信息，`__cause__` 是原始异常。任务 13.1 的 `app.main` 捕获它、输出并返回 1。
6. `HF_ENDPOINT`、`HF_HOME` 的值用于 URL 和路径之前去掉两端空白（只有进程环境变量的值可能带空白，Env_File 的值已按 1.8 去掉）。`HF_TOKEN` 按第 1 阶段的决定原样使用。
7. 下载进度：开始前输出 `[llm-framework] 下载计划：<MODEL_ID>（版本 <commit 哈希>），需要下载 N 个文件，共 <大小>。`，每个文件完成后输出 `[llm-framework] 下载进度：i/N 个文件，<已下载> / <总量>`。N 和总量只计算该版本 snapshot 目录中还没有的文件（已有的文件不发请求）。大小用十进制单位：小于 1000 字节写 `N B`，否则写两位小数的 KB、MB 或 GB。`model_info` 没有给出大小的文件按 0 计算。
8. `hf_hub_download` 的 `etag_timeout` 传 `timeout_s`（生产中为 10 秒，与库的默认值相同），所以测试中较短的 `timeout_s` 也用于文件的 HEAD 请求。
9. `find_complete_copy` 忽略无法解析的记录：JSON 无效，缺少 `repo_id`、`revision`、`completed_at_ns`、`files`，或类型不对。不检查 `format` 字段。
10. 与设计描述的差异：设计说 ".incomplete 文件由库续传"。huggingface_hub 2.3.0 实际把每次下载写入 `<etag>.<随机 8 位>.incomplete`，失败时删除这个临时文件，不续传；已有的 `<etag>.incomplete` 残留被忽略，文件重新完整下载。2.2 仍然满足（只有不完整部分的文件算缺少的文件，会被重新下载）；2.14 也满足（已经完整的文件在临时文件改名之后才出现在 Model_Cache 中，失败时不会被删除）。
11. HF_Hub 替身的"单个文件出错"模式（`file_errors`）只对 GET 返回错误状态码，HEAD 正常。原因：HEAD 返回 5xx 时，库会用退避重试（约 23 秒），超出 7.3 的时间预算；GET 的错误状态码（除 408、429）不重试。替身的 HEAD 不返回重定向和任何 Xet 响应头，所以库用普通 HTTP 从替身下载。

### 遗留问题

- 无。

## 检查点 11：Service（任务 10 至 11）

### 改动

- 任务 10.1、10.5、10.6：`llm_framework/service.py`。纯函数 `resolve_bind`、`format_api_base_url`、`models_payload`、`prepare_chat_request`；数据类 `BindPlan`、`ErrorReply`；异常 `ServiceBindError`；`Service`（`__init__` 中绑定并监听，`start`、`stop`）和请求处理。只导入标准库。
- 任务 10.7：`tests/support/fake_backend_server.py`（Fake_Backend 服务进程的 HTTP 部分，只用标准库；`start_in_thread()` 供测试线程使用）。
- 任务 10.2 至 10.4、10.8、10.9：`tests/test_service.py`（Property 12、13、16，请求处理和绑定的示例测试）。

### 验证

- `.venv-test/bin/pytest`：115 个测试全部通过，0 个跳过，pytest 报告 8.11 秒（墙钟 8.45 秒）。本阶段新增 40 个，都在 `test_service.py` 中。
- 在进程环境变量中设置 `HF_TOKEN`、`MODEL_ID`（空）、`BACKEND=x`、`BACKEND_ARGS='"'`、`PORT=abc`、`HOST=localhost`、`HF_ENDPOINT=http://example.com`、`HF_HUB_DISABLE_TELEMETRY=0` 后运行：115 个通过。用 `--hypothesis-seed` 1 至 3 各运行一次：每次 115 个通过。另一个进程占用 `127.0.0.1:8000` 时运行：115 个通过（7.10）。
- 手动变异检查（检查后已恢复文件）：`::` 的 `v6only` 改为 1，6 个测试失败；去掉 `setsockopt(IPV6_V6ONLY)`，2 个测试失败；不把 `model` 换成 `upstream_model`，2 个失败；不检查模型名，2 个失败；IPv6 地址不加方括号，Property 16 失败；流式回复不关闭连接，没有 `[DONE]` 的流式测试失败（客户端等到 10 秒超时）。
- 手动以脚本方式运行 `fake_backend_server.py /x/model '$HOME' --max-model-len 4096 --no --port <端口>`：未知参数没有使它失败；stdout、stderr 各有一行带时间戳的日志；`/health` 返回 200，流式请求返回 SSE 数据块。

### 设计决定（设计没有写明的细节）

1. `Service.__init__` 绑定失败时抛出 `ServiceBindError`（`OSError` 的子类，与设计"失败时抛 OSError"一致）。`str()` 是完整的错误信息：`[llm-framework] 无法监听：HOST=<HOST>，PORT=<PORT>（原因：<strerror>）。`；`::` 读回 `IPV6_V6ONLY` 非 0 时，原因为 "`::` 不能同时接受 IPv4 连接"。任务 13.1 的 `app.main` 只需输出 `str(exc)`。`IPV6_V6ONLY` 只对 `::` 检查读回值（4.7 只规定这一种情况）；其他 IPv6 地址设为 1 后不读回。
2. `_Server.server_bind` 不调用 `HTTPServer.server_bind`，因为后者调用 `socket.getfqdn()`，会做 DNS 反向解析（下载之前不访问网络；7.2）。`server_name` 直接设为绑定的地址。
3. `serve_forever(poll_interval=0.1)`：标准库的默认值 0.5 秒是 `stop()` 的最长等待时间。0.1 秒与主线程的轮询间隔相同；测试中每次停止 Service 少等约 0.4 秒（7.3）。Fake_Backend 的 `start_in_thread()` 同样用 0.05 秒。
4. 错误回复（`ErrorReply`）的字段：`type` 总是 `invalid_request_error`（按设计原文）；`param` 只在与 `model` 有关的错误中为 `"model"`，其他为 `null`。各错误的 `code`：411 `length_required`；400 `invalid_request_body`（不是 JSON 对象）、`invalid_model`（没有字符串 `model`）、`invalid_content_length`（`Content-Length` 不是非负整数，设计没有列出这种情况）；404 `model_not_found`（4.12，信息为 ``The model `<名称>` does not exist.``）、`not_found`（其他路径或方法）；502 `backend_unavailable`。
5. 没有读取请求体的错误回复（411、`Content-Length` 无效、其他路径）带 `Connection: close` 并关闭连接。原因：HTTP/1.1 下没有读取的请求体会被当作下一个请求。
6. "其他方法"：Handler 的 `__getattr__` 对全部 `do_<方法>` 返回 404 的处理函数，所以 PUT、DELETE 等返回 404，不是 `BaseHTTPRequestHandler` 默认的 501。HEAD 的回复不写回复体。
7. Service 不输出逐个请求的访问日志（`log_message` 为空）。原因：`BaseHTTPRequestHandler` 的默认日志不以 `[llm-framework]` 开头，与 Error Handling 中"所有 Framework 消息以 `[llm-framework]` 开头"的约定不一致；需求也没有要求访问日志。
8. 转发上游时不设超时（生成可能很久）。上游在发送响应头之前断开、或非流式回复体没有读完就断开时都返回 502（此时还没有向客户端发送响应头）。流式传输中上游或客户端断开时停止转发，并关闭上游连接。
9. Fake_Backend 的流式回复用 chunked 传输（与 uvicorn 相同），所以测试经过 `http.client` 的 chunked 解码和 `read1()`。`argparse` 设 `allow_abbrev=False`，`BACKEND_ARGS` 中的缩写（例如 `--no`）不会被当作 Fake_Backend 自己的参数。
10. 测试中的 `openai` 客户端用 `DefaultHttpx2Client(trust_env=False)`、`max_retries=0`、`timeout=10`：用户环境中的代理设置不影响回环请求（7.10）；502 不重试；Service 出错时测试在 10 秒内失败，不挂起。
11. 设计"覆盖矩阵"列出的 `resolve_bind` 示例放在任务 10.9 的测试中（`test_resolve_bind`）。另加 `test_bind_sets_ipv6_v6only_explicitly`：本机 `net.ipv6.bindv6only` 为 0，不显式设置 `IPV6_V6ONLY` 时连接测试也能通过，只有记录 `setsockopt` 的调用才能发现这个问题。

### 遗留问题

- 无。
