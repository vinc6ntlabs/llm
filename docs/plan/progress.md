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

## 第 5 阶段：进程管理（任务 12）

本阶段没有检查点任务。改动在检查点 14 与任务 13 一起提交。

### 改动

- 任务 12.1：`llm_framework/process_tree.py`（`set_child_subreaper`、`live_descendants`、`signal_pids`、`reap_zombie_children`）。只导入标准库。
- 任务 12.2：`tests/conftest.py`。会话开始时调用 `set_child_subreaper()`；新增 `kill_process_tree(proc)`，供启动子进程的 fixture 在结束时调用；会话结束钩子用 SIGKILL 结束剩余的后代进程。
- 任务 12.3：`tests/test_process_tree.py`。
- 任务 12.4、12.5：`llm_framework/supervisor.py`（`Timeouts`、`StopFlag`、`free_internal_port`、`backend_env`、`Supervisor`）。
- 任务 12.6：`tests/support/fake_backend.py`（`FakeBackendAdapter`，`name = "fake"`）；`tests/support/fake_backend_server.py` 增加行为参数 `--ready-delay`、`--exit-after`、`--exit-code`、`--kill-self`、`--ignore-sigterm`、`--spawn-child`、`--spawn-orphan`、`--record`。

### 验证

- `.venv-test/bin/pytest`：116 个测试全部通过，0 个跳过，pytest 报告 8.33 秒（墙钟 8.61 秒）。本阶段新增 1 个（`test_process_tree.py`）。Supervisor 的端到端测试在任务 13.3 至 13.6 中编写。
- 在进程环境变量中设置 `HF_TOKEN`、`MODEL_ID`（空）、`BACKEND=x`、`BACKEND_ARGS='"'`、`PORT=abc`、`HOST=localhost`、`HF_ENDPOINT=http://example.com`、`HF_HUB_DISABLE_TELEMETRY=0` 后运行：116 个通过。
- 手动变异检查（检查后已恢复文件）：`live_descendants` 不逐层查找、计入僵尸进程、`reap_zombie_children` 不排除 `exclude`、`signal_pids` 不忽略 `ProcessLookupError`，每一种都使 `test_process_tree.py` 失败。
- 用 `/tmp` 中的临时脚本（不在仓库中）以 Fake_Backend 运行 `Supervisor`，`stop_grace_s=1`、`exit_deadline_s=3`：SIGTERM（带 `--spawn-child`、`--spawn-orphan`）、SIGINT、`--ignore-sigterm`、`--ready-delay 1.5` 都以 0 退出，`--ignore-sigterm` 和两个子进程在 1 秒后被 SIGKILL 结束；Ready 之前 `--exit-after 0.5 --exit-code 3`、Ready 之后 `--exit-after`、`--kill-self SIGKILL` 都以 1 退出并输出 `退出码 N` 或 `SIGKILL`；可执行文件不存在时以 1 退出并提示运行 `./start.sh`。Ready 行在 Fake_Backend 变为健康后 0.52 至 0.58 秒出现；`--record` 显示 `HF_HUB_OFFLINE=1`、`PYTHONUNBUFFERED=1`，没有 `HF_TOKEN` 和 `HUGGING_FACE_HUB_TOKEN`。每种情况结束后没有遗留进程。
- 用一个临时测试文件（检查后已删除）检查 conftest：留下孤儿进程的测试使会话结束钩子输出 PID 并结束该进程；`kill_process_tree` 结束子进程和孙进程。

### 设计决定（设计没有写明的细节）

1. `Supervisor.__init__(spec, env, timeouts, internal_port)`：增加 `internal_port` 参数（任务 12.4 的要求）。设计的签名没有这个参数，但 Ready 检测和 `service.start()` 需要 Backend 的内部端口。`app.main`（任务 13.1）先调用 `free_internal_port()`，再把同一个端口传给 `adapter.launch_spec()` 和 `Supervisor`。
2. `backend_env(environ, hf_home)` 构造 Backend_Process 的环境变量，`Supervisor` 的 `env` 参数是完整的环境变量。`HF_HOME` 去掉两端空白；为空时删除，与 `ensure_model` 对 `os.environ` 的处理相同（避免 Backend 得到相对路径或只含空白的路径）。
3. `StopFlag` 只记录第一个信号。第二个 SIGINT 或 SIGTERM 不改变停止流程的计时（4.9 的 30 秒从第一个信号开始）。
4. 停止流程的第 1 步：Backend_Process 还在运行时只向它发送 SIGTERM（设计原文）。Backend_Process 已经退出时（4.8），向被收养的剩余后代进程发送 SIGTERM，让它们先自行结束，`stop_grace_s` 后再 SIGKILL。设计对这种情况没有写第 1 步的对象。
5. 停止流程检查的是 `live_descendants(os.getpid())`，即 Framework 的全部后代进程，包括被收养的进程（4.11）。Framework 只启动 Backend_Process 一个子进程。
6. `reap_zombie_children(exclude=<Backend_Process 的 PID>)` 不回收 Backend_Process：它由 `Popen.poll()` 回收，否则读不到真实的退出状态（4.8）。
7. Ready 检测读完 `/health` 的回复体再关闭连接。原因：不读完就关闭时内核发送 RST，Fake_Backend（以及 Backend 的 HTTP 服务）会把"连接被重置"的 traceback 写到终端。
8. `Supervisor.run` 在每条返回路径上调用 `service.stop()`，包括可执行文件不存在的情况。
9. 消息格式（都以 `[llm-framework]` 开头，每条一个字符串写出后立即 `flush()`）：
   - Ready（stdout）：`[llm-framework] Service 已就绪：API_Base_URL=<api_base_url>，模型名称=<MODEL_ID>`（设计原文）。
   - 收到信号（stdout）：`[llm-framework] 收到 SIGTERM，正在停止 Backend_Process。`
   - Backend 提前退出（stderr）：`[llm-framework] 错误：Backend_Process 已退出（退出码 N）。` 或 `（SIGKILL）`。
   - 发送 SIGKILL 前（stderr）：`[llm-framework] 警告：进程在 <stop_grace_s> 秒内没有结束，发送 SIGKILL：PID ...`。
   - 到 `exit_deadline_s` 仍有进程（stderr）：`[llm-framework] 警告：以下进程在 SIGKILL 之后仍在运行：PID ...`。
   - 可执行文件不存在（stderr）：`[llm-framework] 错误：找不到 Backend 的可执行文件：<路径>。请运行 ./start.sh 安装所选 Backend 的依赖。`
10. conftest 的会话结束钩子：剩余的后代进程被 SIGKILL 结束后会话不失败，只输出它们的 PID；5 秒内仍不能结束时会话失败（任务 12.2"在仍有存活进程时使会话失败"按结束之后理解）。`kill_process_tree` 在 `proc` 结束之前取得它的后代进程，并只对这些 PID 调用 `waitpid`，不影响其他测试的 `Popen` 对象。
11. Fake_Backend 的行为参数：`--ready-delay` 之前 `/health` 返回 503；`--kill-self` 在 `--exit-after` 秒（默认 0）后发出，信号可以写 `SIGKILL`、`KILL` 或 `9`；`--spawn-child`、`--spawn-orphan` 启动的进程运行 `time.sleep(600)`；`--record` 在开始监听后写 JSON（先写临时文件再改名），字段为 `argv`、`env`（`HF_HUB_OFFLINE`、`PYTHONUNBUFFERED`、`HF_HOME`、`HF_TOKEN`、`HUGGING_FACE_HUB_TOKEN`，没有设置时为 `null`）、`pid`、`child_pids`、`healthy_at`。`healthy_at` 是 `time.monotonic()` 的值：Linux 的 `CLOCK_MONOTONIC` 在全部进程之间相同，测试可以直接与自己的时间比较（4.5）。

### 遗留问题

- 无。

## 检查点 14：Framework 端到端（任务 13 至 14）

本次提交同时包括第 5 阶段（任务 12，见上一节）的改动。

### 改动

- 任务 13.1：`llm_framework/app.py`（`main(env_file, timeouts, registry)`，按设计第 8 节的 8 个步骤）；`llm_framework/__main__.py`（`sys.exit(main())`）。
- 任务 13.2：`tests/support/run_framework.py`（登记 `fake` 和 `fake-alt`，`Timeouts(stop_grace_s=1.0, exit_deadline_s=3.0)`）。`tests/support/fake_backend.py` 增加 `FakeAltBackendAdapter`（`name = "fake-alt"`）；`tests/support/fake_backend_server.py` 增加 `--reply TEXT`。
- 任务 13.3 至 13.6：`tests/test_framework_e2e.py`（26 个测试）。
- `tests/support/fake_hub.py`：增加 `hang_files`（GET 这些文件时不响应，用于"下载期间收到 SIGTERM"）和 `request_times`（每个请求到达的 `time.monotonic()`，用于 1.14 的先后检查）。

### 验证

- `.venv-test/bin/pytest`（不带参数）：142 个测试全部通过，0 个跳过，pytest 报告 27.80 秒，墙钟 28.06 秒，少于 7.3 的 60 秒。本阶段新增 26 个，都在 `test_framework_e2e.py` 中（单独运行约 20 秒）。
- 另一个进程占用 `127.0.0.1:8000`，并在进程环境变量中设置 `HF_TOKEN`、`MODEL_ID`（空）、`BACKEND=x`、`BACKEND_ARGS='"'`、`PORT=abc`、`HOST=localhost`、`HF_ENDPOINT=http://example.com`、`HF_HUB_DISABLE_TELEMETRY=0` 后运行：142 个通过，墙钟 28.42 秒（7.10）。用 `--hypothesis-seed` 1、2 各运行一次：每次 142 个通过。每次运行后没有遗留的 `run_framework.py`、`fake_backend_server.py` 或 `sleep(600)` 进程。
- 手动变异检查（检查后已恢复 `app.py`）：不安装脱敏包装流，1.15 的测试失败；在第 4 步之前先调用一次 `ensure_model`，3.3、3.10、4.7 的 4 个测试和下载期间收到信号的测试失败；Backend 的环境变量不经过 `backend_env`，3.4 的测试失败；下载期间收到信号时不 `os._exit(0)`，2.14 的测试失败；不安装 SIGTERM 处理函数，选中的 10 个测试中 3 个失败（主流程、SIGTERM、下载期间收到信号）；不调用 `set_child_subreaper()`，4.11 的测试失败；生效配置在下载线程启动之后输出，1.14 的测试失败。
- 在临时目录的项目副本中运行 `python -m llm_framework`（`BACKEND=nope`）：输出 8 行生效配置和 3.3 的错误，退出码 1。

### 设计决定（设计没有写明的细节）

1. 生效配置（1.14）先输出一行 `[llm-framework] 生效配置：`，再输出 8 行不带前缀的 `KEY=VALUE`。原因：1.14 要求按 `KEY=VALUE` 格式输出每一行；Error Handling 要求 Framework 的消息以 `[llm-framework]` 开头，标题行满足这一点。每行单独写出并 `flush()`。
2. 脱敏的受保护值是除 `HF_TOKEN` 以外 7 个 Config_Item 在 `Config.values` 中的生效值（原值，`HOST`、`PORT` 为空时是默认值），与 1.14 输出的值相同。
3. `main` 在第 2 至 6 步之后各检查一次信号标志，收到信号时返回 0；第 6 步之后先 `service.stop()` 再返回。第 7 步下载失败（`DownloadError`）时输出错误、`service.stop()`、返回 1。`ensure_model` 抛出 `DownloadError` 以外的异常时（例如没有安装 `huggingface_hub`）在主线程重新抛出，Python 输出 traceback 并以 1 退出；设计没有列出这种情况。
4. 第 8 步：`free_internal_port()` 取得内部端口，同一个端口传给 `adapter.launch_spec()` 和 `Supervisor`（第 5 阶段决定 1）；Backend 的环境变量是 `backend_env(os.environ, cfg.hf_home)`，`os.environ` 此时已有 `ensure_model` 设置的 `HF_ENDPOINT`、`HF_HUB_DISABLE_TELEMETRY`。
5. 第二个 Fake 适配器 `fake-alt`：固定回复为 `fake-alt-reply`（`fake_backend_server.py --reply`，流式回复只有一个内容块）；`upstream_model` 是本地模型目录，与 transformers 适配器相同，所以 3.7 的测试也经过 Service 替换 `model` 字段的路径。
6. 端到端测试的时间检查都用 `time.monotonic()`：读取线程记录每一行到达的时间；Fake_Backend 的 `--record` 中 `healthy_at` 在它写日志之前取得，是日志写出时间的下界（4.6）；4.8 的 Backend 退出时间用 `healthy_at - ready_delay + exit_after` 估计，早于真实的退出时间，所以检查比 4.8 更严格。1.14 比较最后一行生效配置的到达时间和替身收到第一个请求的时间。
7. 4.9 的"Fake_Backend 收到停止请求"按"Fake_Backend 在没有 SIGKILL 的情况下结束"检查（输出中没有 `SIGKILL`）：Framework 只向 Backend_Process 发 SIGTERM，Fake_Backend 按默认动作结束；如果没有发送停止请求，它会在 `stop_grace_s` 后被 SIGKILL 结束，并输出 SIGKILL 警告。
8. 测试辅助类 `Framework` 在读取线程仍在运行时不关闭输出管道（关闭会因文件对象的锁而阻塞）。这种情况只在有遗留进程持有管道时出现，这时测试已经因为其他检查失败，遗留进程由 conftest 的会话结束钩子结束（7.12）。

### 遗留问题

- 无。

## 检查点 16：Start_Script（任务 15 至 16）

### 改动

- 任务 15.1、15.2：`start.sh`（git 中为 `100755`）。开头按设计第 9 节（`set -u`、`cd "$(dirname "$0")"`、`VENV`、`STATE`、`PY`）；第 (1) 至 (6) 步按设计的表格；第 (5) 步按设计「安装依赖（第 (5) 步）」。
- 任务 15.3：`tests/support/project_copy.py`（`make_project`、`project_env`、`precreate_venv`、`venv_site_packages`）、`tests/support/wheels.py`（`make_wheel`）、`tests/support/site/sitecustomize.py`（登记 `fake-a`、`fake-b`、`fake-c`）。
- 任务 15.4 至 15.6：`tests/test_start_script.py`（18 个测试）。
- 任务 15.7：`tests/test_static_files.py` 增加 `test_start_script_is_executable_in_git`。

### 验证

- 先验证了设计"未核实的内容"第 5 条：在 `python3 -m venv --without-pip` 创建的 venv 中，用 `.pth` 文件加入 `.venv-test` 的 `site-packages` 后，`PIP_NO_INDEX=1` 下运行 `pip install --no-input huggingface_hub==2.3.0`，pip 输出 "Requirement already satisfied"（包括全部 14 个间接依赖），退出码 0。新的 dummy wheel 只安装到这个 venv 的 `site-packages` 中，不安装到 `.venv-test`。成立，所以没有询问用户。
- `.venv-test/bin/pytest`（不带参数）：161 个测试全部通过，0 个跳过，pytest 报告 41.67 秒，墙钟 41.96 秒，少于 7.3 的 60 秒。本阶段新增 19 个（`test_start_script.py` 18 个，`test_static_files.py` 1 个）。`test_start_script.py` 单独运行约 14 秒。
- 另一个进程占用 `127.0.0.1:8000`，并在进程环境变量中设置 `HF_TOKEN`、`MODEL_ID`（空）、`BACKEND=x`、`BACKEND_ARGS='"'`、`PORT=abc`、`HOST=localhost`、`HF_ENDPOINT=http://example.com`、`HF_HOME=/nonexistent`、`HF_HUB_DISABLE_TELEMETRY=0`、`PIP_INDEX_URL`、`PIP_NO_INDEX=0` 后运行：161 个通过，墙钟 42.03 秒（7.10）。`--hypothesis-seed` 1、2 各运行一次：每次 161 个通过（41.64、41.79 秒）。
- 每次运行前后项目根目录都没有 `.env` 和 `.venv/`；运行后没有遗留进程。测试只在 `tmp_path` 中的项目副本里运行 `start.sh`。
- 手动变异检查 `start.sh`（检查后已恢复，`cmp` 确认）。下面每一种变异都使 `test_start_script.py` 中至少一个测试失败：不比较 Dependency_Spec；不 `sort -u`；pip 之前不删除 Install_Record；忽略 `rm` 的失败；pip 带 `--upgrade`；带 `--force-reinstall`；不用 `mv` 改名（只留下 `.tmp`）；第 (6) 步不用 `exec`；`fail` 不退出；不看 `venv-ready`，只看 `.venv` 是否存在；接受 3.10；不输出 `cp .env.example .env`。

### 设计决定（设计没有写明的细节）

1. `start.sh` 在开头 `exec </dev/null`，所以后面的命令（包括 pip 和 Framework）都不读取标准输入（5.2）。
2. 失败信息：第 (3)、(4)、(5) 步中失败命令的错误输出已直接显示在终端，`fail` 的原因写出命令名和退出码，并写明"错误输出见上方"（设计第 9 节表格）。第 (5) 步 pip 失败时原因中另写"Project_Venv 和已安装的包保留"（5.10）。删除 Install_Record 失败时写"没有改变 Project_Venv 中的任何包"（8.7）。
3. Install_Record 的比较：第 1 行比较 `BACKEND`；其余行用 `LC_ALL=C sort -u` 转为集合后比较。`LC_ALL=C` 使排序和去重逐字节进行，不受用户的 locale 影响（8.1：逐字符相同、区分大小写）。
4. 删除 Install_Record：只在文件存在（包括符号链接）时运行 `rm -f`，检查退出码；之后再检查一次文件已不存在才运行 pip（8.5、8.7）。写记录用 `printf > install-record.tmp && mv -f`；失败时删除 `.tmp`。
5. 第 (3) 步创建 venv 之后，用 `mkdir -p "$STATE" && : > "$STATE/venv-ready"` 写标记；失败时第 (3) 步失败。
6. 测试用的 `.venv`（`precreate_venv`）用 `--without-pip` 创建：`.venv/bin/python -m pip` 通过 `.pth` 使用 `.venv-test` 中的 pip 24.0，包仍然安装到 `.venv` 的 `site-packages` 中（`sys.prefix` 是 `.venv`）。这样每个测试少约 1.4 秒（7.3）。由 `start.sh` 自己创建 `.venv` 的测试（`test_incomplete_venv_recreated_and_kept_after_install_failure`）仍然运行完整的 `python3 -m venv --clear .venv`。
7. 判断 pip 是否运行：每次运行设置一个新的 `PIP_LOG` 路径，pip 只要运行就会创建这个文件。5.5 的测试同时检查 Install_Record 的 inode 和修改时间不变。
8. 只检查第 (1) 至 (5) 步的测试把 `BACKEND_ARGS` 设为 `"`：第 (6) 步的 Framework 因 3.10 立即以 1 退出，不下载模型。`install_info` 不拆分 `BACKEND_ARGS`，所以第 (4) 步不受影响。
9. 5.4 的 `python3` 替身：`PATH` 只含一个临时目录，其中有 `bash`、`env`、`dirname` 的符号链接和替身脚本（"没有 python3"时不放替身）。替身对 `-c` 输出版本号，被用来创建 venv 时以 3 失败，所以 3.11 和 3.14 的测试也检查第 (3) 步用的是第 (2) 步检查过的 `python3`，并检查 venv 失败时第 (3) 步的输出。
10. `sitecustomize.py` 中只供测试使用的环境变量 `LLM_FRAMEWORK_TEST_FAKE_A_REQUIREMENTS`（条目用空白分隔）替换 `fake-a` 的依赖，用于模拟 Dependency_Spec 变化（8.1、8.3）。
11. 8.3 的测试：先安装 `dummy-dep==1.0`，再从 wheel 目录删除 `dummy-dep` 1.0 的 wheel（只剩 2.0），然后把 Dependency_Spec 改为 `dummy-a==1.0`、`dummy-dep>=1.0` 再运行。不带 `--upgrade` 时 pip 保留已安装的 1.0；带 `--upgrade` 时会换成 2.0，测试失败。
12. 8.5、8.6 的 SIGKILL 测试用 HF_Hub 替身的 `hang` 模式作为不响应的 `PIP_FIND_LINKS` 服务。`start.sh` 用 `start_new_session=True` 启动；替身收到 pip 的第一个请求时，检查 Install_Record 已不存在，然后用 `os.killpg` 结束整个进程组。
13. 8.7 的测试把 `.venv/.llm-framework` 设为只读（`0o555`），测试结束前恢复权限。
14. 第 (6) 步的测试用 `/bin/sh -c 'exec "$0" <&-' start.sh` 启动：PID 不变，并且 `start.sh` 在标准输入已关闭时运行（5.2）。测试检查 `/proc/<PID>/cmdline` 等于 `.venv/bin/python -m llm_framework`，所以 Framework 进程就是 `start.sh` 的进程（5.8、5.9）。
15. `project_env` 从子进程环境中删除用户的 `PIP_*` 和代理变量，并设置 `PIP_CONFIG_FILE=/dev/null` 和 `PIP_DISABLE_PIP_VERSION_CHECK=1`，所以用户的 pip 配置和代理设置不影响测试。

### 遗留问题

- 本阶段之外发现的问题（没有修改）：进程环境变量中设置了 `http_proxy` 时，`test_framework_e2e.py` 中的 `test_effective_config_printed_before_first_hub_request` 和 `test_token_never_printed` 会失败；重启前的一次完整运行中，之后的 `test_download_not_found_exits_with_1` 一直等待，超过 300 秒没有结束（重启前的结果，没有重新复现）。原因：`child_env()` 保留代理变量，所以 Framework 子进程中的 huggingface_hub 把发往本机替身的请求发给代理。7.10 只列出 Env_File、Config_Item 和 `127.0.0.1:8000` 三种条件，没有列出代理变量，所以这不违反 7.10。如果要修复，可以在 `child_env()` 中删除代理变量（或设置 `NO_PROXY=127.0.0.1,::1`）。这要改第 1 阶段的公用函数，所以留给用户决定。


## 检查点 19：文档与测试覆盖（任务 17 至 19）

### 改动

- 任务 17.1：`README.md`（简体中文）。章节按设计「README 大纲」：运行前提、第一次使用、配置项、调用示例、切换 Backend、增加新的 Backend_Adapter、测试、常见错误、安全与局域网访问。
- 任务 17.2：`tests/test_static_files.py` 增加 4 个测试：6.3（第一次使用的编号列表顺序）、6.5（`curl` 和 Python 示例的地址和模型名称，`pip install openai` 在 Python 示例之前）、6.8（测试命令）、7.7（`.env.example` 的每个名称都出现在 README 中）。
- 任务 18.1：`tests/test_meta.py`（7.6 的覆盖检查）。
- 任务 18.2：运行 `test_meta.py`，只有 1.5 没有单元测试（需要外网，留给任务 20.1）。逐个阅读 120 个测试函数的 docstring，都说明了原因，没有修改。
- 任务 18.3：`tests/support/check_suite.py`（7.2、7.3、7.10、7.11、7.12 的条件检查脚本）和 `docs/test/unit-test-report.md`（每个条件的结果和覆盖结果）。

### 验证

- `.venv-test/bin/pytest`（不带参数）：166 个测试全部通过，0 个跳过，pytest 报告 41.43 秒，墙钟 41.69 秒（7.3）。本阶段新增 5 个（`test_static_files.py` 4 个，`test_meta.py` 1 个）。
- `.venv-test/bin/python tests/support/check_suite.py`：退出码 0。(a) 至 (d) 每次 166 个通过、0 个跳过、42.85 至 45.85 秒，结果与 (a) 相同；(f) 以 1 结束，遗留的子进程被 conftest 结束；每次之后没有遗留进程；`.env`、`.env.example`、哨兵文件不变；`.venv-test` 中没有 `vllm` 和 `transformers`。**(e) 没有在断网环境中验证**：本机 `kernel.apparmor_restrict_unprivileged_userns = 1`，`unshare -rn` 失败（`write failed /proc/self/uid_map: Operation not permitted`）。
- README 测试的变异检查（检查后已恢复 README）：删除 `pip install openai`、Python 示例改用端口 8001、第 1 步改为 `./start.sh`、删除 `pytest -m integration`、把 `HF_ENDPOINT` 改名，每一种都使一个测试失败。
- `test_meta.py` 的变异检查：在测试文件的副本中删除 `3.11`、加入没有 docstring 的测试，两种都被报告。
- README 中 6.9 的输出取自真实运行：在临时目录中运行没有 `.env` 的 `start.sh`；用 HF_Hub 替身返回 401、403，并占用端口后运行 `tests/support/run_framework.py`。

### 设计决定（设计没有写明的细节）

1. `test_meta.py` 用 `INTEGRATION_ONLY = {"1.5"}` 排除 1.5。7.6 允许只能用外网验证的标准由 Integration_Test 覆盖；任务 20.1 的 `tests/test_integration.py` 加入后，它的 docstring 也会被 `test_meta.py` 读取。到那时可以删除这个排除，让 1.5 也必须出现在某个 docstring 中。
2. `test_meta.py` 收集模块级的 `test*` 函数和 `Test*` 类中的 `test*` 方法（与 pytest 的默认规则相同）。编号用 `(?<![\d.])(\d+)\.(\d+)(?![\d.])` 匹配，所以 IP 地址和三段版本号不算编号；两段的版本号（例如 Python 3.11）会被当作编号，这是已知限制（3.11 另有测试）。
3. README 的"GPU 显存不足"一节引用 vLLM 0.32.0 源代码（`vllm/v1/worker/utils.py`）中的错误信息，并标出会变化的部分。本阶段没有在本机运行 vLLM，所以这部分输出不是在本机观察到的；Framework 自己输出的那一行（`[llm-framework] 错误：Backend_Process 已退出（退出码 <N>）。`）取自 `llm_framework/supervisor.py`。
4. README 的"增加新的 Backend_Adapter"第 2 步提醒同时修改 `tests/test_registry.py`：这个测试检查默认只登记 `vllm` 和 `transformers`（3.1）。
5. `check_suite.py` 中每个条件使用新的工作区副本，基础环境变量是运行脚本时的环境变量去掉 8 个 Config_Item，所以每个条件只改变一项。(f) 不与 (a) 比较结果，并检查 pytest 输出中有 conftest 发现遗留进程时的文字，否则 (f) 没有真正检查到 7.12。(d) 中 8000 端口已被其他进程占用时也算满足条件。
6. `check_suite.py` 的 (e) 命令（`unshare -rn` 加 `ip link set lo up` 和 `setpriv` 去掉 capability）在本机不能运行，没有验证过。

### 遗留问题

- (e) 没有在断网环境中验证（见上）。
- 第 7 阶段记录的代理变量问题仍然存在，没有修改（`child_env()` 保留代理变量；见"检查点 16"的遗留问题）。


## 任务 20.1：集成测试代码（`tests/test_integration.py`）

### 改动

- `tests/test_integration.py`（新文件）：模块级 `pytestmark = pytest.mark.integration`，有两个测试。
  - `test_default_model_requirements`（1.5）：匿名调用 `model_info(<Env_Example 的 MODEL_ID>, token=False)`，检查 `gated is False`、`private is False`、`safetensors.total <= 1_000_000_000`，并输出这三个值。
  - `test_both_backends`（7.9、7.13、3.7、4.4、4.13、6.11、1.5）：先 `vllm`、后 `transformers` 各运行一次 `./start.sh`。环境变量是 `ORIGINAL_ENVIRON` 加上 `BACKEND`、Env_Example 的 `MODEL_ID` 和 `BACKEND_ARGS`；用 `start_new_session=True` 启动；一个线程逐行读取合并的 stdout 和 stderr，直到 Ready 行（模型名称必须等于 `MODEL_ID`）。每次运行：原样运行 README 的 curl 示例和 Python 示例，检查 `choices[0].message.content` 是非空字符串；API_Base_URL 不是 `http://127.0.0.1:8000/v1` 时，按 6.5 替换示例中的地址，并输出一行说明；用 `openai` 客户端发送一次流式请求，读到流结束；检查从启动到完成检查不超过 1800 秒；向 start.sh 的 PID 发送 SIGTERM，最多等待 35 秒，检查退出码为 0、没有存活的后代进程。任何一步失败或超过 1800 秒时，用 SIGKILL 结束这次运行的全部进程，测试失败，不运行下一个 Backend。最后检查两次运行的 API_Base_URL 相同。测试输出 start.sh 的每一行、每一步的用时和 nvidia-smi 报告的显存，供任务 20.2 的报告使用。
- `tests/test_meta.py`：删除 `INTEGRATION_ONLY = {"1.5"}`（检查点 19 的设计决定 1）。现在 1.5 也必须出现在某个测试的 docstring 中。`test_integration.py` 的两个测试都写了 1.5。

IDE 重启前的草稿已有上面的大部分内容。这次检查后修改了以下几处：

1. Python 示例的检查。草稿只检查示例的输出不为空。`content` 为 `None` 时，示例输出 `None`，草稿的检查也通过。现在用一个小的运行程序：它用 `exec` 原样执行 README 的 Python 示例，然后在最后一行输出示例中 `reply.choices[0].message.content` 的 JSON。测试检查这个值是非空字符串。
2. `wait_ready()` 只检查新收到的行。草稿每收到一行就重新检查全部行：有 n 行时约做 n²/2 次匹配，而 vLLM 和进度条会输出数千行。
3. `nvidia-smi` 加 30 秒时限。Ready 之后的那次查询在 1800 秒的时限之内，nvidia-smi 不响应时测试不会一直等待。
4. curl 示例和 Python 示例的输出按 UTF-8 解码（`errors="replace"`），与读取 start.sh 输出的方式相同，不依赖本机的 locale。
5. 流式请求的 `openai` 客户端用 `with` 关闭。
6. 输出从 SIGTERM 到退出的用时。先输出"从启动到完成检查"的用时，再检查 1800 秒的时限。
7. docstring 和注释。`test_both_backends` 写明 3.7 中由它检查的部分：两次运行的 API_Base_URL 相同，同一个请求在两个 Backend 上都得到回复。`GET /v1/models` 由 Service 自己回答，不经过 Backend，由 `test_framework_e2e.py::test_switching_backend_keeps_api_base_url` 检查。`STOP_LIMIT_S` 的注释写明：35 秒只用于发现不退出的情况，4.9 的 30 秒时限由 `test_framework_e2e.py` 检查。

### 验证

- `.venv-test/bin/pytest -q`：166 个通过，2 个 deselected（`test_integration.py` 的两个测试，7.8），0 个跳过，pytest 报告 44.79 秒，墙钟 45.10 秒（7.3）。
- `.venv-test/bin/pytest -m integration --collect-only -q`：收集到 `test_default_model_requirements` 和 `test_both_backends`，166 个 deselected，没有导入错误。
- `tests/test_meta.py` 通过：删除 `INTEGRATION_ONLY` 之后，1.5 由 `test_integration.py` 的 docstring 覆盖。
- 在 pytest 会话中做了一次性检查：`tests.test_integration` 使用的 `ORIGINAL_ENVIRON` 与 conftest 插件中的是同一个对象，保留了启动 pytest 时设置的环境变量，不含会话临时 `HF_HOME`。
- 用 `/tmp` 中的临时脚本（不在仓库中）检查测试代码本身。这个检查不需要 GPU 和网络，21 项预期全部满足：
  - 对进程内的 Fake_Backend 服务运行 `_check_service`（README 的地址按 6.5 替换）：curl 示例、Python 示例和流式请求（5 个数据块）都通过；回复内容为空字符串时失败。
  - Fake_Backend 回复 `content: null` 时，草稿的检查方式通过（确认了上面第 1 条的缺陷）；新的运行程序输出 `null`，检查失败。
  - `READY_RE` 能从 README 中的 Ready 行取出 API_Base_URL 和模型名称；行首有进度条残余、地址是 IPv6 时也能取出。
  - 用 bash 脚本代替 `./start.sh`：3000 行输出之后的 Ready 行在 0.02 秒内找到；带 `trap 'exit 0' TERM` 的脚本在 SIGTERM 后以 0 退出，没有遗留进程；留下 `sleep 300 &` 的脚本使 `stop()` 失败，`kill()` 之后没有遗留进程；Ready 之前以 3 退出时，失败信息包含"退出码 3"；时限改为 2 秒时，在 2.00 秒失败，`kill()` 之后没有遗留进程。
  - 用替身代替 `StartScript` 运行 `test_both_backends`：两次都通过时，按 vllm、transformers 的顺序启动和停止；vllm 失败时只调用 `kill()`，不启动 transformers；SIGTERM 后退出码为 1 时失败，不启动 transformers；两次的 API_Base_URL 不同时失败。
- 没有运行真实的集成测试（任务 20.2 的内容）。测试与真实 vLLM、transformers serve 之间的问题（例如 Ready 用时、回复格式、停止用时）还没有验证。
- `git diff --check` 没有报告问题。

### 设计决定（设计没有写明的细节）

1. Python 示例由运行程序用 `exec` 原样执行，然后读取示例中的 `reply` 变量。README 示例的文字不变（只有 API_Base_URL 不是 README 中的地址时，按 6.5 替换地址）。README 中的变量名 `reply` 改变时，这个测试会失败。
2. `test_both_backends` 也检查 SIGTERM 之后的退出码为 0（4.9 规定的退出码）。原因：退出码不为 0 说明停止流程有问题，这时不应开始下一次运行。本测试最多等待 35 秒，不检查 4.9 的 30 秒时限。
3. `HOST` 和 `PORT` 取自 Env_File：任务原文和 7.9 只用环境变量设置 `BACKEND`、`MODEL_ID` 和 `BACKEND_ARGS`。Env_File 的 `HOST` 或 `PORT` 不是 Env_Example 的值时，6.11 的前提不成立。这时测试按 6.5 替换示例中的地址，并在输出中写出这一点。
4. `test_default_model_requirements` 在测试进程中运行。conftest 删除了 `HF_ENDPOINT`，所以它访问 `https://huggingface.co`（Env_Example 的 `HF_ENDPOINT` 为空）。本机不能直接访问 huggingface.co 时，这个测试因无法连接而失败。

### 给任务 20.2 的说明和遗留问题

- pytest 捕获测试的输出（start.sh 的每一行、用时、显存），只在测试失败时显示。写报告时，可以用 `.venv-test/bin/pytest -m integration -s` 实时显示输出，或用 `-rP` 使通过的测试也显示输出。
- `.venv/.llm-framework/install-record` 现在记录的 Backend 是 `vllm`。所以 `transformers` 那次运行的第 5 步会运行 pip，这段时间计入那次运行的 1800 秒。
- 检查点 16 记录的代理变量问题也可能影响集成测试：运行 `pytest -m integration` 时如果设置了 `http_proxy` 等变量，而 `no_proxy` 中没有 127.0.0.1，README 示例和 `openai` 客户端发往 127.0.0.1 的请求可能被发给代理。当前环境没有设置代理变量。
- `/tmp` 中有 7 个 `llm-framework-test-hf-home-*` 目录，创建时间是 2026-10-29 至 2026-10-31，不是本任务产生的（可能来自以前被中断的测试会话）。没有删除。

## 任务 20.2：运行集成测试并记录结果

### 改动

- `docs/test/integration-test-report.md`（新文件）：预先运行 `./start.sh` 的结果、`pytest -m integration` 的结果、运行环境和设计"未核实的内容"的状态。
- 没有修改代码：集成测试没有失败。没有加入 `vllm download-kernels`。

### 验证

- 预先运行 `./start.sh`（`.env` 已存在，没有读取或修改）：所选 Backend 是 `vllm`。第 5 步没有运行 pip（Install_Record 与本次相同），没有下载模型（0 个文件）。27.4 秒到 Ready，Ready 后已用显存 11,436 MiB。SIGINT 后约 1.2 秒以退出码 0 结束。之后没有遗留进程，8000 端口空闲，已用显存回到 180 MiB。
- `.venv-test/bin/pytest -m integration -s -v --durations=0`：2 个通过，166 个 deselected，pytest 报告 49.30 秒，退出码 0。
  - `test_default_model_requirements`：`gated=False`，`private=False`，`safetensors.total` 为 494,032,768。
  - `test_both_backends`：`vllm` 30.6 秒到 Ready，31.3 秒完成检查。`transformers` 13.0 秒到 Ready（其中 pip 安装 `accelerate` 1.15.0 用 7.0 秒），14.6 秒完成检查。两次的 curl 示例、Python 示例和流式请求都通过；SIGTERM 后都在 0.6 秒后以退出码 0 退出，没有存活的后代进程。两次的 API_Base_URL 都是 `http://127.0.0.1:8000/v1`。
  - 之后没有遗留进程，8000 端口空闲，已用显存回到 180 MiB。`.env` 和 `.env.example` 没有改变（conftest 的 SHA-256 检查）。
- `.venv-test/bin/pytest -q -rs`（集成测试之后）：166 个通过，2 个 deselected，0 个跳过，pytest 报告 44.42 秒，墙钟 44.76 秒（7.3）。
- 设计"未核实的内容"：第 1、2、7 条已验证。第 2 条只对本机的默认配置验证：vLLM 输出 FlashInfer 预编译 kernel 缺失的警告，但注意力后端是 `FLASH_ATTN`，没有在运行时编译 kernel。第 5 条已在任务 15、16 验证。第 3、4、6 条仍未验证。详见报告。
- 两个长时间运行的命令由 `/tmp/llmfw-it-20.2/` 中的辅助脚本在后台运行，日志也在这个目录中（不在仓库中）。两个 pytest 会话结束后，`/tmp` 中 `llm-framework-test-hf-home-*` 目录仍是 7 个：会话临时目录都已删除。

### 遗留问题

- 7.13 的失败分支没有在真实 Backend 上出现（`vllm` 那次通过了），只有任务 20.1 的替身验证。
- 第一次安装依赖和下载模型的用时没有测量：本任务开始前，依赖和模型已经在本机上。
- Install_Record 现在记录 `transformers`。下一次以 `BACKEND=vllm` 运行 `./start.sh` 时，第 5 步会运行一次 pip。
- 停止 vLLM 时，vLLM 自己的日志中可能有 WARNING（force killing EngineCore）和 ERROR（`EngineDeadError` traceback）。这些行来自 vLLM 的停止流程，Framework 的退出码为 0。本任务没有修改代码或 README。

## 任务 21：最终检查点

### 改动

- `docs/test/integration-test-report.md`：末尾增加"最终检查点的确认运行"一节。没有改写报告的其他部分。
- `docs/plan/progress.md`：增加本节。
- `.kiro/specs/llm-execution-framework/tasks.md`：任务 20、20.1、20.2 和 21 标为 `[x]`。20 至 20.2 的状态由协调者在任务 20.2 之后更新，以前没有提交。
- 没有修改代码、requirements.md 和 design.md。

### 验证

- 代码版本 `cc633d1`（代码与 `219b667` 相同）。运行前没有遗留进程，8000 端口空闲，已用显存 180 MiB、空闲 15,657 MiB（总量 16,303 MiB）。
- `.venv-test/bin/pytest -q -rs`：166 个通过，2 个 deselected，0 个跳过，pytest 报告 42.53 秒，墙钟 42.81 秒（7.3）。
- `.venv-test/bin/pytest -m integration -s -v`：2 个通过，166 个 deselected，0 个跳过，pytest 报告 37.20 秒，退出码 0。
  - `vllm`：25.0 秒到 Ready，25.6 秒完成检查。`transformers`：7.4 秒到 Ready，8.9 秒完成检查。两次的第 5 步都运行了 pip，没有安装包。
  - 两次的 curl 示例、Python 示例和流式请求都通过。两次的 API_Base_URL 都是 `http://127.0.0.1:8000/v1`。
  - SIGTERM 后分别在 0.5 秒、0.6 秒后以退出码 0 退出，没有存活的后代进程。
  - 详见 `docs/test/integration-test-report.md` 的"最终检查点的确认运行"。
- 运行后没有遗留进程，8000 端口空闲，已用显存回到 180 MiB。`.env`、`.env.example` 没有改变。
- 为核对"需要用户决定的问题"第 1 条，用 `.venv` 中 vLLM 0.32.0 的 `FlexibleArgumentParser` 做了一次检查。检查不使用 GPU，在 `/tmp` 中运行，不在仓库中留下文件。结果见该条。

### 最终结果

- tasks.md 的任务 1 至 21 全部完成。没有可选任务。
- `pytest` 和 `pytest -m integration` 全部通过，没有跳过的测试。
- 在本机（RTX 5070 Ti）使用 Env_Example 的 `MODEL_ID` 和 `BACKEND_ARGS` 时，`vllm` 和 `transformers` 两个 Backend 都能启动，并正确回答 README 中的请求。

### 遗留问题

#### 仍未验证的内容

1. 设计"未核实的内容"第 3 条：vLLM 在 `HF_HUB_OFFLINE=1` 时是否访问其他网络服务（例如使用统计）。集成测试不监视 Backend 的网络连接。
2. 第 4 条：`hf_xet` 传输层出错时的异常类型。两次集成测试都没有下载文件，也没有下载错误。
3. 第 6 条：其他机器上 `::` 的双栈行为。需要一台不允许关闭 `IPV6_V6ONLY` 的机器。
4. 第 2 条只对本机的默认配置验证：vLLM 选择 `FLASH_ATTN`，没有在运行时编译 FlashInfer kernel。其他模型或参数使 vLLM 选择 FlashInfer 时，没有测试。
5. 7.13 的失败分支（`vllm` 那次失败或超过 1800 秒时结束它的全部进程，不运行 `transformers`）没有在真实 Backend 上出现：任务 20.2 和本任务中 `vllm` 那次都通过了。只有任务 20.1 用替身验证了这个分支。
6. 没有测量第一次安装依赖和下载模型的用时（设计"发现的需求问题"第 7 条）：任务 20.2 开始前，依赖和模型已经在本机上。
7. `tests/support/check_suite.py` 的条件 (e)（断网）没有在本机运行：本机的 AppArmor 设置使 `unshare -rn` 失败（检查点 19）。

#### 设计文档与实现的差异

design.md 没有同步以下差异。实现和测试按下面的方式处理。

1. Property 11 与 3.12：Property 11 要求 `BACKEND_ARGS` 拆分得到的参数（L 段）紧跟模型路径。按 3.12，vllm 适配器在模型路径和 L 段之间放入默认的 `--gpu-memory-utilization 0.7`。`test_property_11_backend_args_round_trip` 按 3.12 检查（检查点 7）。
2. `Supervisor.__init__`：design.md 的签名是 `(spec, env, timeouts)`。实现增加 `internal_port` 参数，`app.main` 把同一个端口传给 `adapter.launch_spec()` 和 `Supervisor`（第 5 阶段决定 1）。
3. 集成测试的环境变量：设计写"当前环境"。conftest 在导入时删除 Config_Item 和 `HF_*` 变量，并改了 `HF_HOME`，所以集成测试使用 conftest 保存的原始环境变量 `ORIGINAL_ENVIRON`。conftest 的网络守卫对带 `integration` 标记的测试不启用（任务 1.2、20.1）。
4. `.incomplete` 文件：design.md 写"`.incomplete` 文件由库续传"。huggingface_hub 2.3.0 不续传：失败时删除临时文件，下一次重新完整下载这个文件。2.2 和 2.14 仍然满足（检查点 9 决定 10）。
5. `HF_HUB_DISABLE_TELEMETRY=1`：design.md 没有这个变量。`ensure_model` 在导入 huggingface_hub 之前设置它，conftest 也设置它。它关闭 huggingface_hub 2.3.0 发往 `HF_ENDPOINT`、不带 token 的统计请求（2.3、7.2）。Backend_Process 继承这个变量（检查点 9 决定 1）。
6. 增加了设计没有列出的三个测试文件：`tests/test_install_info.py`、`tests/test_process_tree.py`、`tests/support/check_suite.py`。`.env.example` 与 Config_Loader 一起创建，不在参考顺序的位置（tasks.md Overview）。
7. 设计没有列出的情况，按以前记录的决定处理：`Content-Length` 无效时返回 400 `invalid_content_length`（检查点 11 决定 4）；`ensure_model` 抛出 `DownloadError` 以外的异常时，Python 输出 traceback，Framework 以 1 退出（检查点 14 决定 3）；Backend_Process 已经退出时，停止流程的第 1 步向剩余的后代进程发送 SIGTERM（第 5 阶段决定 4）。

#### 需要用户决定的问题

1. 下划线写法 `--gpu_memory_utilization` 不会关掉默认显存参数（设计"发现的需求问题"第 12 条）。3.12、3.13 只按连字符写法判断，所以 vllm 适配器仍传入 `--gpu-memory-utilization 0.7`，用户的参数排在它之后（`test_backend_args.py` 检查这一点）。本任务的检查：在 vLLM 0.32.0 的 `FlexibleArgumentParser` 中，`--gpu-memory-utilization 0.7 --gpu_memory_utilization 0.5` 和 `--gpu-memory-utilization 0.7 --gpu_memory_utilization=0.5` 都得到 0.5，vLLM 同时输出 `Found duplicate keys --gpu-memory-utilization`。所以用户的值生效，但用户会看到这一行。这个检查只用了解析器类和一个参数，没有运行完整的 `vllm serve`。如果要让下划线写法也关掉默认参数，需要修改 3.12、3.13。
2. 停止 vLLM 时 vLLM 自己的输出：按 Ctrl+C（SIGINT）或发送 SIGTERM 后，vLLM 输出 WARNING "force killing remaining process EngineCore"，Python 的 `resource_tracker` 输出泄漏的 semaphore 的警告。任务 20.2 预先运行 `./start.sh`（用 SIGINT 停止）时，还有 ERROR 级别的 `EngineDeadError` traceback。这些行来自 Backend_Process；Framework 没有发送 SIGKILL，退出码为 0。README 没有说明这些行。是否在 README 中说明，由用户决定。
3. 代理变量（检查点 16、19 的遗留问题，仍然存在）：`child_env()` 保留 `http_proxy` 等变量。设置了这些变量时，`test_framework_e2e.py` 中的 2 个测试失败；IDE 重启前的一次运行中，另一个测试超过 300 秒没有结束（没有重新复现）。集成测试中，README 示例和 `openai` 客户端发往 127.0.0.1 的请求也可能被发给代理。修复要改第 1 阶段的公用函数（删除代理变量，或设置 `NO_PROXY`），由用户决定。

#### 其他

1. `test_default_model_requirements` 需要直接访问 `https://huggingface.co`：conftest 删除了 `HF_ENDPOINT`，Env_Example 的 `HF_ENDPOINT` 为空。在不能直接访问 huggingface.co 的机器上，这个测试因无法连接而失败。
2. `/tmp` 中有 7 个 `llm-framework-test-hf-home-*` 目录（2026-10-29 至 2026-10-31 创建），不是任务 20.2 和本任务产生的，没有删除。本任务的两个 pytest 会话结束后仍是 7 个。
3. `.kiro/specs/llm-execution-framework/tasks.meta.json` 是任务工具新建的文件，没有加入 git。
4. 任务 21 开始前，协调者发现一个不知道由谁启动的 Framework 实例，它已经运行了约 4 小时 41 分钟，经用户同意后停止。本任务开始时，没有 `start.sh`、`llm_framework`、vLLM 或 `transformers serve` 进程，8000 端口空闲。
5. Install_Record 现在记录 `transformers`。下一次以 `BACKEND=vllm` 运行 `./start.sh` 时，第 5 步会运行一次 pip（本任务中约 2.9 秒，没有安装包）。

## 任务 22：仓库整理

### 任务 22.1：改正提交 `901003e` 的提交信息（标题行后缺少空行）

任务 21 的提交 `901003e` 的提交信息在标题行后没有空行，所以 `git log --format=%s` 把标题行和正文连成一行。任务 22.1 用 `git commit --amend --only -F <信息文件>` 在标题行后加入一个空行，提交中的文件没有改变。22.1 不修改仓库中的文件，本节由任务 22.3 写入并提交。

- 旧哈希：`901003e`（完整哈希 `901003e1f54c375953bd2544c7553402c4811800`）。没有分支或标签包含它（`git for-each-ref --contains 901003e` 没有输出），它只在 reflog 中（`HEAD@{1}`）。
- 新哈希：`f3e624e`（完整哈希 `f3e624ef956c2876c557397d0cb49475d079a3d6`）。分支 `main` 指向它。

#### 重新运行"之后确认"的检查

任务 22.3 在 2026-11-01 重新运行了这些检查。检查在修改 design.md 和暂存文件之前运行。结果与 22.1 的返回信息相同。

- `git diff 901003e HEAD` 为空：`git diff --quiet 901003e HEAD` 的退出码为 0，`git diff 901003e HEAD` 输出 0 字节。两个提交的 tree 都是 `40bcf9e09aa49ce21c679c54702c3e2af5ca3470`，parent 都是 `cc633d11b9d9932f2d6fbe31853e96bb4ac35604`（`cc633d1`）。
- 提交信息：用 `git log -1 --format=%B` 取得两个提交的信息，逐行比较。新信息的第 1 行与原文的第 1 行相同，即 `docs: record final checkpoint results and open issues (task 21)`。新信息的第 2 行为空。新信息的第 3 行起与原文的第 2 行起相同。用 `git cat-file commit` 取得提交对象中的信息再比较，结果相同：原文 21 行，新信息 22 行，只差第 2 行的空行。
- `git log -1 --format=%s` 只输出 1 行，即标题行（63 个字符）。对照：`git log -1 --format=%s 901003e` 输出的一行含有标题行和全部正文（1,237 个字符）。
- 暂存区为空：`git diff --cached --quiet` 的退出码为 0。
- 信息文件和它的临时目录：22.1 的返回信息中没有它们的路径。`TMPDIR` 没有设置，`/tmp` 中没有当前用户在 2026-11-01 修改的 `tmp.*` 目录（`mktemp -d` 默认的目录名称）。

### 任务 22.2：删除 `/tmp` 中遗留的 `llm-framework-test-hf-home-*` 目录

这些目录是 `tests/conftest.py` 的会话临时目录（`HF_HOME`），由以前被中断的测试会话留下（见任务 21 遗留问题"其他"第 2 条）。本任务只删除这 7 个目录。仓库中只改了本文件，没有修改代码、测试和 spec 文档。本节由任务 22.3 提交。

#### 删除前的检查

检查在 2026-11-01 以当前用户 `liwenchen`（uid 1001）运行，没有使用 root 权限。任务中要求停下来询问用户的条件都不成立。

- 目录集合：`/tmp` 中匹配 `llm-framework-test-hf-home-*` 的条目有 7 个，与任务列出的 7 个目录相同。
- 属主和内容：7 个都是目录（不是符号链接），属主是 `liwenchen`，权限 `0700`，大小 4096 字节，里面没有文件和子目录。它们与 `/tmp` 在同一个文件系统上，里面没有挂载点。创建时间在 2026-10-29 21:15 至 2026-10-31 16:21（+0800）之间，修改时间与创建时间相同。
- 进程：`/proc` 的挂载选项是 `rw`（没有 `hidepid`），能看到全部 573 个进程。按实际用户（real UID）分组：`liwenchen` 50 个，root 362 个，其他用户 161 个。
  - 能读取 `/proc/<PID>/environ`、`cwd`、`fd` 的进程有 43 个，都属于 `liwenchen`。另外也读取了它们的 `maps`（映射到内存的文件）。没有进程的环境变量、工作目录、打开的文件或映射的文件含有这个前缀。
  - 不能读取的进程有 530 个：`liwenchen` 的 7 个（2 个 `su` 和 `fusermount3` 以 root 为有效用户运行；`systemd`、`(sd-pam)` 和 2 个 `sshd` 是登录会话的进程），以及 root 和其他用户的全部进程。读取它们需要 root 权限，所以本任务不能确认这些进程没有使用这些目录。
  - 补充检查：全部 573 个进程的 `/proc/<PID>/cmdline` 都能读取，没有一个含有这个前缀。目录的权限是 `0700`，所以 root 以外的其他用户的进程不能进入这些目录。

#### 删除

2026-11-01 18:48:19（+0800），逐个写出完整路径运行 `rm -rf -- <完整路径>`，没有使用通配符。7 个命令的退出码都是 0。删除的目录：

- `/tmp/llm-framework-test-hf-home-5l8vfptg`
- `/tmp/llm-framework-test-hf-home-5lu81eeh`
- `/tmp/llm-framework-test-hf-home-ag97q6ar`
- `/tmp/llm-framework-test-hf-home-irh93pfu`
- `/tmp/llm-framework-test-hf-home-ry1z22sa`
- `/tmp/llm-framework-test-hf-home-y97x3a4b`
- `/tmp/llm-framework-test-hf-home-yrm09r_6`

#### 删除后的确认

- `ls -ld -- <7 个完整路径>` 对每个路径都报告 `No such file or directory`。
- `find /tmp -maxdepth 1 -name 'llm-framework-test-hf-home-*'` 没有输出，退出码 0。`/tmp` 中没有匹配这个前缀的目录。

### 任务 22.3：提交 spec 文档和 `tasks.meta.json`

#### 改动

- `.kiro/specs/llm-execution-framework/design.md` 第 9 行："本文档按实现（提交 `901003e`）同步"改为"本文档按实现（提交 `f3e624e`）同步"。原因：22.1 的 amend 之后，`901003e` 只在 reflog 中。`f3e624e` 与它的 tree 相同，所以这一行所说的实现版本不变。
  - 修改前，`git grep -n 901003e` 在 design.md 中只找到第 9 行。用 grep 检查工作区中的 design.md，结果相同。
  - 修改后，design.md 中没有 `901003e`，`f3e624e` 只在第 9 行。文件大小不变（157,968 字节，两个哈希都是 7 个字符），行数不变（1,308 行）。design.md 的其他内容没有改变。
- 以下地方引用 `901003e`，它们是历史记录，没有修改：tasks.md 中的 8 处（第 531、532、533、535、550、551 行的任务 22.1、22.3，以及第 730、740 行），`tasks.meta.json` 中任务 22.1 的名称，本文件的任务 22.1 和本节。
- 提交以下 5 个文件。除了 design.md 第 9 行和本文件的任务 22.1、22.3 两节，本任务没有修改它们的内容。
  - `.kiro/specs/llm-execution-framework/requirements.md`：本轮（2026-11-01）更新的 3.12、3.13、3.14、6.9、6.12、6.13、6.14、7.10、7.14，以前没有提交。
  - `.kiro/specs/llm-execution-framework/design.md`：本轮按实现同步的内容和上述需求的设计（Overview 中本次同步的说明，附录"与实现同步的差异"），以及上面的第 9 行。
  - `.kiro/specs/llm-execution-framework/tasks.md`：本轮的任务 22 至 25。任务状态由协调者更新：提交时 22.1、22.2 为 `[x]`，22.3 为 `[-]`。
  - `.kiro/specs/llm-execution-framework/tasks.meta.json`：任务工具的状态文件。按用户的要求，从本次提交起由 git 跟踪。以前它没有加入 git（任务 21 遗留问题"其他"第 3 条）。
  - `docs/plan/progress.md`：任务 22 一节（22.1、22.2 和本节）。
- 没有修改代码和测试。

#### 提交前的检查

写完本节之后、暂存文件之前，`git status --short` 的输出如下。只有上面的 5 个文件，没有其他改动。

```
 M .kiro/specs/llm-execution-framework/design.md
 M .kiro/specs/llm-execution-framework/requirements.md
 M .kiro/specs/llm-execution-framework/tasks.md
 M docs/plan/progress.md
?? .kiro/specs/llm-execution-framework/tasks.meta.json
```

逐个写出这 5 个文件名运行 `git add`，然后用 `git commit -F <信息文件>` 创建新的提交。没有使用 `--amend`，没有跳过 hooks。提交信息的第 2 行为空。本节与这些文件在同一个提交中，所以本节不记录这个提交的哈希和提交后的检查结果。它们写在任务 22.3 的返回信息中。

## 任务 23：代码修改

### 任务 23.1：识别显存比例参数（3.12、3.13）

本任务按更新后的 3.12、3.13 和假设 12 修改 vllm 适配器识别显存比例参数的规则，并按 design.md 修改 `tests/test_backend_args.py`。本任务没有提交，任务 23.6 统一提交。

#### 改动

- `llm_framework/backends/vllm_adapter.py`：
  - 增加 `_MEMORY_UTILIZATION_NAMES = (_GMU, "--device-memory-utilization")` 和私有函数 `_is_memory_utilization_arg(arg)`：`arg.startswith("--")`，并且 `arg.split("=", 1)[0].replace("_", "-")` 是这两个名称之一（区分大小写）。
  - `launch_spec` 中的 `has_gmu` 改为"`backend_args` 中有元素使 `_is_memory_utilization_arg` 为真"。默认参数仍是 `--gpu-memory-utilization`、`0.7`，位置不变。原来的注释"只按连字符写法判断"已不正确，改为"用户写了显存比例参数时，不加默认参数"。
- `tests/test_backend_args.py`：
  - 增加 `GMU_NAMES`。`_is_gmu` 按 design.md 独立写成 `arg.startswith("--") and arg.split("=", 1)[0].replace("_", "-") in GMU_NAMES`，不导入产品代码中的私有函数。
  - 生成器：删除 `_GMU_LIKE`，增加 `_gmu_spellings()`（两个名称的各种写法）和 `_NEAR_GMU`（design.md 列出的 7 个相近写法）。`_ARG_LISTS` 改为 `st.lists(st.one_of(_ARG, _gmu_spellings(), _NEAR_GMU), max_size=8)`。
  - `test_property_11_backend_args_round_trip`：代码不变，使用新的 `_is_gmu`。docstring 中"Property 11 写于 3.12 之前"一句改为按更新后的 Property 11 说明 L 段的位置。
  - `test_property_15_vllm_default_gpu_memory_utilization`：按更新后的 Property 15 重写 docstring 和 (a)、(b)。(a) 检查 `argv[3:] == [GMU, "0.7"] + L + 尾部`，并且 argv 中 `_is_gmu` 为真的元素只有 `[GMU]`（原来检查 `argv.count(GMU) == 1`）。(b) 检查 `argv[3:] == L + 尾部`，并且 argv 中 `_is_gmu` 为真的元素等于 L 中的那些，顺序相同。两种情况都检查 `argv[2]` 是模型路径、末尾是 Framework 的 6 个参数。
  - 删除 `test_vllm_underscore_spelling_keeps_default_before_user_value` 和 `test_vllm_user_gpu_memory_utilization_with_equals_sign_suppresses_default`。
  - 增加示例测试一 `test_vllm_user_memory_utilization_arg_suppresses_default`（3.13，6 个参数化用例）和示例测试二 `test_vllm_non_memory_utilization_args_keep_default_first`（3.12、假设 12，3 个参数化用例）。用例与 design.md 相同，期望值用 `split_backend_args(value)` 的结果构造。
- 没有修改 README（任务 23.5）、requirements.md、design.md、tasks.md 和 `tasks.meta.json`。本文件中有两处描述旧规则（只认连字符写法）：检查点 7"设计决定"中关于 Property 11 与 3.12 的一条，以及任务 21"需要用户决定的问题"第 1 条。它们是历史记录，没有修改。现在的规则以本节为准。

#### 验证

- `.venv-test/bin/pytest tests/test_backend_args.py tests/test_adapters.py`：20 个通过（`test_backend_args.py` 17 个，`test_adapters.py` 3 个），0 个失败，0 个跳过，pytest 报告 0.24 秒，墙钟 0.42 秒。
- `.venv-test/bin/pytest -q -rfEs`（完整测试）：173 个通过，0 个失败，0 个跳过，2 个 deselected（`test_integration.py` 的两个测试），pytest 报告 42.37 秒，墙钟 42.67 秒（7.3）。任务 21 是 166 个：本任务删除 2 个，增加 9 个参数化用例。
- `tests/test_meta.py` 通过。tasks.md 预计它在任务 23.2 之前因为 3.14 没有测试而失败，但它没有失败。原因：`tests/test_start_script.py` 的两个 docstring 含 Python 版本范围"3.11 至 3.14"，`test_meta.py` 的正则表达式把其中的 `3.14` 当作验收标准 3.14 的编号。3.14 现在还没有测试。本任务没有修改 `test_meta.py`（见"遗留问题"）。
- 生成器的分布（一次性测量，`database=None`，不是测试，没有保存）：每次 100 个样本，运行 3 次：检查 (a) 的样本 43 至 47 个，检查 (b) 的样本 53 至 57 个；含有带 `_` 的显存比例参数的样本 40 至 46 个；含有带 `=` 的显存比例参数的样本 33 至 47 个；含有相近写法的样本 51 至 75 个；含有开头的 `-` 被换掉的写法的样本 29 至 35 个。1000 个样本时，(a) 479 个，(b) 521 个。在全部样本中，`_is_gmu` 与 `_is_memory_utilization_arg` 的结果都相同。
- 变异检查（一次性检查，在另一个 Python 进程中替换 `vllm_adapter._is_memory_utilization_arg`，没有修改文件）：以下 8 种错误的实现都使 Property 15 失败：旧规则（只认连字符写法）；不检查 `--` 开头；没有 `--device-memory-utilization`；按最后一个 `=` 拆分；前缀匹配；不区分大小写；只替换第一个 `_`；去掉开头的全部 `-` 后再比较。其中旧规则、没有 `--device-memory-utilization` 和只替换第一个 `_` 也使示例测试一失败，不区分大小写也使示例测试二失败。
- `git diff --check`：没有输出，退出码 0。

#### 设计没有写明的实现决定

1. 生成器怎样替换 `-`：名称中间的每个 `-` 以 1/2 的概率换成 `_`。开头的 `--` 只在一半的样本中参与替换，这时它等可能地变成 `--`、`-_`、`_-`、`__`。理由：开头的 `-` 被换掉后，参数不以 `--` 开头，不是显存比例参数；只有这种输入能发现"不检查 `--` 开头"的实现（变异检查中只有 Property 15 发现了它）。第一版让开头的 `-` 也各以 1/2 的概率替换，这时只有 1/4 的写法仍以 `--` 开头，100 个样本中只有 19 至 23 个检查 (b)。
2. `=` 之后的部分取 `""`（没有 `=`）、`=`、`=0.5`、`=0.5=x`。`=0.5=x` 检查规则只看第一个 `=` 之前的部分。
3. 相近写法只用 design.md 列出的 7 个，不再使用原生成器中的 `0.7`、`x--gpu-memory-utilization`、`--gpu-memory` 和 `--gpu-memory-utilization=`。理由：`--gpu-memory-utilization=` 由 `_gmu_spellings()` 产生；`--gpu-memory` 与 `--gpu-memory-util` 一样是缩写；`---gpu-memory-utilization` 也含完整的选项名，与 `x--gpu-memory-utilization` 一样能发现"只检查是否包含选项名"的实现；`0.7` 不影响 (a)、(b) 的完全相等检查。
4. 示例测试一用 `"0.7" not in argv` 检查 argv 中没有加入的 `0.7`（比较列表元素，不比较子串）。
5. 产品代码中的名称元组 `_MEMORY_UTILIZATION_NAMES` 用已有的常量 `_GMU` 作为第一个名称。

#### 遗留问题

- `tests/test_meta.py` 把两段式的版本号（例如 `3.14`）当作验收标准编号。它的注释说版本号不算编号，这只对三段式的版本号（例如 `0.32.0`）成立。现在只有 3.14 因此被误判为已覆盖（3.10、3.11 另有真实的测试）。任务 23.2 增加 3.14 的测试之后，这个误判不再影响 3.14，但以后的验收标准仍可能被版本号掩盖。是否修改 `test_meta.py` 或 `test_start_script.py` 的 docstring，由用户决定。本任务没有修改。

### 任务 23.2：关闭 vLLM 的使用统计（3.14）

本任务按 3.14 和 design.md 为全部 Backend_Process 设置 `VLLM_NO_USAGE_STATS=1` 和 `DO_NOT_TRACK=1`，并增加 3.14、6.14 的测试。按协调者的决定，本任务还修复了任务 23.1 的遗留问题：`tests/test_meta.py` 把两段式的版本号当作验收标准编号。本任务没有提交，任务 23.6 统一提交。

#### 改动

- `llm_framework/supervisor.py`：
  - `backend_env` 在设置 `HF_HUB_OFFLINE`、`PYTHONUNBUFFERED` 之后设置 `env["VLLM_NO_USAGE_STATS"] = "1"` 和 `env["DO_NOT_TRACK"] = "1"`，覆盖从 `environ` 复制来的同名变量。不修改 `VLLM_DO_NOT_TRACK`。docstring 写出 3.14 和原因：vLLM 默认向 `https://stats.vllm.ai` 发送使用统计，`HF_HUB_OFFLINE=1` 不能关闭它；`VLLM_DO_NOT_TRACK=0` 时 vLLM 不读取 `DO_NOT_TRACK`，但 `VLLM_NO_USAGE_STATS=1` 仍关闭统计。
  - 模块 docstring 的需求列表加上 3.14（与 design.md 第 7 节的标题相同）。
- `tests/test_backend_env.py`（新文件）：`test_backend_env_turns_off_vllm_usage_stats`，6 个参数化用例：两个变量都没有设置；都为空字符串；都为 `0`；都为 `false`；都为 `1`；只有 `VLLM_DO_NOT_TRACK=0`。每个用例检查 `backend_env(environ, "")` 的结果中两个变量都是 `"1"`。只写示例测试；模块 docstring 写出 design.md 的理由，测试 docstring 写出 3.14 和为什么重要。
- `tests/support/fake_backend_server.py`：`RECORDED_ENV` 增加 `VLLM_NO_USAGE_STATS`、`DO_NOT_TRACK` 和 `HF_HUB_DISABLE_TELEMETRY`。
- `tests/test_framework_e2e.py::test_backend_gets_local_files_and_raw_args`：启动 Framework 时把这三个变量都设为 `0`，检查 `--record` 记录的三个值都是 `"1"`。docstring 的编号改为 `3.4、3.5、3.14、4.6、6.14`，并写出理由（只测 `backend_env` 发现不了 `app.main` 没有把它的结果交给 Supervisor 的错误；`HF_HUB_DISABLE_TELEMETRY` 的检查确认 README 按 6.14 写的内容成立）。模块 docstring 的需求列表加上 3.14、6.14。
- `tests/test_meta.py`：见下面"`tests/test_meta.py` 的修复"。
- 没有修改 README（任务 23.5）、`docs/test/unit-test-report.md`（任务 23.6）、requirements.md、design.md、tasks.md 和 `tasks.meta.json`。

#### `tests/test_meta.py` 的修复

- 修复前的统计（一次性脚本，没有保存）：在增加本任务的测试之前，`tests/test_*.py` 中有 122 个测试函数。每一个的 docstring 都以"验证 需求号.条号、…："开头，并且开头部分只有编号和"、"（正则表达式 `验证 (\d+\.\d+(?:、\d+\.\d+)*)：` 从开头匹配全部 122 个）。开头之后的文字中有 53 处两段式数字：版本号（`test_start_script.py` 的 3.10、3.11、3.14、3.15、1.0、2.0）、参数值（0.7、0.92、0.5）和对其他验收标准的引用（例如 `test_download_success` 的"（3.4）"和"（2.10）"）。需求 1 至 5 和需求 8 共 80 条验收标准。只从开头部分读取编号时，只缺 3.14；按整个 docstring 读取时，一条也不缺。所以只从开头读取编号不需要修改任何已有测试的 docstring。增加本任务的测试之后是 123 个函数，全部符合这个格式。
- 修改：删除 `_CRITERION`，改用 `_LEAD = re.compile(r"验证 (\d+\.\d+(?:、\d+\.\d+)*)：")`，用 `match` 从 docstring 的开头匹配。第一项检查改为"每个测试的 docstring 都以这一部分开头"（原来是"docstring 中有至少一个编号"）。覆盖的编号只取这一部分中用"、"分开的编号。两条失败信息也相应修改。模块 docstring 说明只读取开头部分；测试 docstring 说明为什么版本号不能算作编号：两段式的版本号与 `需求号.条号` 的写法相同，只看数字不能区分；把开头之后的数字算作编号时，没有测试的验收标准也被当作已覆盖（例如"3.11 至 3.14"使 3.14 被当作已覆盖）。
- 7.6 的检查含义没有改变：仍然检查每个测试写出它验证的编号，以及全部编号覆盖每一条验收标准。改变的是从哪里读取编号。开头部分的格式是 tasks.md 约定的已有写法，全部测试都已符合。
- 确认（在 `mktemp -d` 创建的仓库副本 `/tmp/llmfw-232-S6r3Cu` 中进行，没有修改工作区；检查后已用 `rm -rf` 删除这个目录）：
  - 修复前：去掉两个新测试 docstring 中的 3.14。`test_backend_gets_local_files_and_raw_args` 的开头改为"验证 3.4、3.5、4.6、6.14："。`test_backend_env_turns_off_vllm_usage_stats` 只有 3.14 一个编号，直接删除会使"每个测试都有编号"的检查失败，不能说明误判，所以开头改为"验证 3.4："（3.4 已有其他测试）。旧的 `test_meta.py` 通过（1 passed）。这证明了误判：没有测试的开头写出 3.14，但 `test_start_script.py` 中的"3.11 至 3.14"使 3.14 被当作已覆盖。
  - 修复后：在同一个副本中换成新的 `test_meta.py`，它失败，信息为"以下验收标准没有出现在任何测试 docstring 开头的「验证 …：」中：3.14"。
  - 恢复两个 docstring（`diff -r` 确认副本的 `tests/` 与工作区相同）：新的 `test_meta.py` 通过。
  - 另外检查开头格式：把 `test_unsupported_python_fails` 的开头改为"验证 5.4、5.7（Python 3.11 至 3.14）："，新的 `test_meta.py` 失败，列出这个测试。恢复后通过。

#### 验证

- `.venv-test/bin/pytest tests/test_backend_env.py tests/test_framework_e2e.py tests/test_meta.py`（修复 `test_meta.py` 之后）：33 个通过（6 + 26 + 1），0 个失败，0 个跳过，pytest 报告 19.83 秒，墙钟 20.06 秒。修复之前也运行过一次：33 个通过。
- `.venv-test/bin/pytest -q -rfEs`（完整测试）：179 个通过，0 个失败，0 个跳过，2 个 deselected（`test_integration.py` 的两个测试），pytest 报告 42.96 秒，墙钟 43.22 秒（7.3 要求 60 秒以内）。任务 23.1 是 173 个，本任务增加 6 个参数化用例。运行后没有遗留的 `run_framework.py`、`fake_backend_server.py` 或 `sleep(600)` 进程。
- 变异检查（一次性检查，在上面的仓库副本中修改产品代码；每次检查后从工作区复制回原文件，用 `cmp` 确认）：
  - `backend_env` 不设置这两个变量：`test_backend_env.py` 的 6 个用例中 5 个失败（都为 `1` 的用例通过，因为复制来的值已经是 `1`）；端到端测试在 `VLLM_NO_USAGE_STATS` 的检查处失败。
  - `app.main` 不使用 `backend_env` 的结果（改为 `dict(os.environ)`）：`test_backend_env.py` 全部通过；端到端测试失败（在第一项环境变量检查 `HF_HUB_OFFLINE` 处）。这说明只测 `backend_env` 发现不了这种错误。
  - `ensure_model` 不设置 `HF_HUB_DISABLE_TELEMETRY=1`：端到端测试在 `HF_HUB_DISABLE_TELEMETRY` 的检查处失败。
- `git diff --check`：没有输出，退出码 0。

#### 设计没有写明的实现决定

1. `test_backend_env.py` 用一个参数化的测试函数，6 个用例的 id 为 `unset`、`empty`、`0`、`false`、`1`、`only-VLLM_DO_NOT_TRACK=0`。它把两个变量放在一个字典中比较，失败信息同时显示两个值。
2. "只有 `VLLM_DO_NOT_TRACK=0`"的用例只检查两个变量是 `"1"`，不检查 `VLLM_DO_NOT_TRACK` 仍为 `0`。原因：3.14 不规定 `VLLM_DO_NOT_TRACK` 的值，design.md 只说明 Framework 不需要修改它。
3. 端到端测试用 `start_framework` 的关键字参数设置这三个变量（与 `HF_TOKEN` 的设置方式相同，经 `child_env` 进入 Framework 的进程环境变量）。三个值的检查放在原有的 `HF_HUB_OFFLINE` 和 token 检查之后。
4. `test_meta.py` 的开头格式要求"验证"之后有一个空格，编号之间用"、"，结尾用全角"："，与全部现有 docstring 的写法相同。格式不对的测试被列为"不以「验证 需求号.条号、…：」开头"，不会被忽略。没有检查开头中的编号是否是已有的验收标准（原来的检查也不做）。
5. `supervisor.py` 和 `test_framework_e2e.py` 的模块 docstring 的需求列表加上本任务涉及的编号。`test_meta.py` 不读取模块 docstring；这只使说明与内容一致。

#### 遗留问题

- 任务 23.1 的遗留问题（`test_meta.py` 把两段式的版本号当作编号）已按协调者的决定在本任务中修复。本文件检查点 19"设计决定"第 2 条描述旧的正则表达式和这个已知限制，是历史记录，没有修改。现在的规则以本节为准。
- `docs/test/unit-test-report.md` 的"测试覆盖"一节仍按旧的方法描述 `test_meta.py`（"写出至少一个编号"），"已知限制"一段说 Python 版本"3.11"会被当作编号。这一节还提到 `test_meta.py` 中的 `INTEGRATION_ONLY`，任务 20.1 已删除这个名称。任务 23.6 更新这份报告时要按本节修改。

### 任务 23.3：修复创建 socket 失败时的错误处理（4.7）

本任务修复 design.md 记录的缺陷：创建 socket 失败时，`Service.__init__` 抛出普通的 `OSError`，不符合 4.7。先写重现缺陷的测试，确认它在修复前失败，然后修改代码（AGENTS.md 第 4 节）。本任务没有提交，任务 23.6 统一提交。

#### 缺陷

- `Service.__init__` 在 `try` 之外构造 `_Server(...)`。`_Server` 是 `socketserver.TCPServer` 的子类，`TCPServer.__init__` 按 `address_family` 调用 `socket.socket(...)` 创建 socket（`/usr/lib/python3.12/socketserver.py` 第 453 行）。
- 内核没有 IPv6 时，`socket(AF_INET6)` 返回 `EAFNOSUPPORT`。这时 `Service.__init__` 抛出普通的 `OSError`，不是 `ServiceBindError`。
- `app.main` 第 6 步只捕获 `ServiceBindError`，所以 Python 输出 traceback，输出中没有 `HOST`、`PORT`。4.7 要求输出 `HOST` 的值、`PORT` 的值和原因。

#### 改动

- `tests/test_service.py`：增加 `test_bind_fails_when_kernel_has_no_ipv6`，`host` 参数化为 `::1` 和 `::`（2 个用例）。
  - 测试先用 `free_port()` 取得端口，再用 `monkeypatch.setattr(socket, "socket", socket_without_ipv6)` 替换 `socket.socket`。
  - `family == socket.AF_INET6` 时，替换函数抛出 `OSError(errno.EAFNOSUPPORT, os.strerror(errno.EAFNOSUPPORT))`。异常类型、`errno` 和 `strerror` 与 CPython 中 `socket(2)` 失败时相同。其他地址族调用原来的 `socket.socket`，参数不变。
  - 检查 `Service(host, port, MODEL_ID)` 抛出 `ServiceBindError`。用已有的 `_assert_bind_error` 检查信息含 `HOST=<host>`、`PORT=<port>` 和 `Address family not supported by protocol`。
  - docstring 以"验证 4.7："开头，写出理由：内核没有 IPv6 的机器上，用户要看到哪个配置项不可用，而不是 traceback。docstring 也写出 AGENTS.md 第 4 节（先写能重现缺陷的测试）。
- `llm_framework/service.py`：`Service.__init__` 中构造 `_Server(...)` 的一行放进 `try`。捕获 `OSError` 后抛出 `ServiceBindError(host, port, exc.strerror or str(exc))`（`from exc`）。原因的取法与已有的绑定失败分支相同。这时还没有 `self._server`，所以不调用 `server_close()`。注释写出原因。`_Server` 以 `bind_and_activate=False` 构造，`TCPServer.__init__` 在创建 socket 之后不做其他操作，所以这个分支中没有要关闭的 socket。
- 没有修改 `app.py`：修复后，创建 socket 失败也抛出 `ServiceBindError`，`app.main` 第 6 步已有的处理（输出信息，返回 1）适用。没有修改 README、requirements.md、design.md、tasks.md 和 `tasks.meta.json`。

#### 修复前测试失败的证据

写完测试后，在修改 `service.py` 之前运行：

```
.venv-test/bin/pytest tests/test_service.py -k test_bind_fails_when_kernel_has_no_ipv6 -q -rfEs --tb=line -p no:cacheprovider
```

pytest 的退出码为 1，结果为 `2 failed, 40 deselected in 0.32s`：

```
FAILED tests/test_service.py::test_bind_fails_when_kernel_has_no_ipv6[::1] - OSError: [Errno 97] Address family not supported by protocol
FAILED tests/test_service.py::test_bind_fails_when_kernel_has_no_ipv6[::] - OSError: [Errno 97] Address family not supported by protocol
```

两个用例都因为普通的 `OSError` 失败，`pytest.raises(ServiceBindError)` 不捕获它。第一次运行用默认的 `--tb`，traceback 显示异常的路径：修复前 `service.py` 第 125 行 `self._server = _Server(plan, port, _handler_class(self))`；`service.py` 第 105 行 `super().__init__((plan.bind_host, port), handler, bind_and_activate=False)`；`socketserver.py` 第 453 行 `self.socket = socket.socket(self.address_family, ...)`。异常从这里传出 `Service.__init__`，与 design.md 描述的缺陷相同。

#### 验证

- `.venv-test/bin/pytest tests/test_service.py tests/test_framework_e2e.py -q -rfEs`（修复后）：68 个通过（`test_service.py` 42 个，其中本任务增加 2 个；`test_framework_e2e.py` 26 个），0 个失败，0 个跳过，pytest 报告 23.80 秒，墙钟 24.04 秒。
- `socket.socket` 的恢复（一次性检查）：用 `pytest -v` 和 3 个节点 ID，按顺序运行新测试、`test_bind_ipv6_any_is_dual_stack` 和 `test_bind_specific_address_only`：6 个通过。后两个测试在新测试之后创建 AF_INET6 的 socket，并绑定 `::`、`0:0:0:0:0:0:0:0` 和 `::1`。所以测试结束后，monkeypatch 已恢复 `socket.socket`。
- `.venv-test/bin/pytest -q -rfEs`（完整测试）：181 个通过，0 个失败，0 个跳过，2 个 deselected（`test_integration.py` 的两个测试），pytest 报告 42.24 秒，墙钟 42.52 秒（7.3 要求 60 秒以内）。任务 23.2 是 179 个，本任务增加 2 个参数化用例。`tests/test_meta.py` 通过（新测试的 docstring 以"验证 4.7："开头）。运行后没有遗留的 `run_framework.py`、`fake_backend_server.py` 或 `sleep(600)` 进程。
- `git diff --check`：没有输出，退出码 0。

#### 设计没有写明的实现决定

1. 用函数替换 `socket.socket`，不用子类。`TCPServer.__init__` 在调用时从 `socket` 模块读取 `socket.socket`，所以替换模块属性就能使 `_Server` 创建 socket 失败。替换函数的第一个参数是 `family`（默认值 `-1`，与 `socket.socket` 相同），其他参数原样传给原来的类。
2. 端口在替换之前取得。替换期间，测试只尝试创建一个 socket（`_Server` 的 AF_INET6 socket），所以"其他地址族调用原来的类"这个分支在本测试中不执行。它只保证替换期间创建的其他 socket 不受影响。
3. 原因用字符串 `Address family not supported by protocol` 检查（tasks.md 和 design.md「未核实的内容」第 3 项情况 C 的原文），不用 `os.strerror(errno.EAFNOSUPPORT)`。这个字符串是用户在 Linux 上看到的原因。替换函数用 `os.strerror` 构造异常，与 CPython 相同；本机（glibc）上两者相同。
4. 新测试放在 `test_service.py` 末尾，排在其他 4.7 的绑定失败测试之后。

#### 遗留问题

- 没有需要用户决定的问题。
- `docs/test/unit-test-report.md` 中的测试数量（166 个）由任务 23.6 更新。任务 23.2 的遗留问题已经记录这份报告要更新。
- 本测试在测试进程中模拟内核没有 IPv6。真实的 Framework 进程中的行为（design.md 情况 C 的预期：退出码 1；原因为 `Address family not supported by protocol`；输出有 `HOST`、`PORT`）由任务 24.2 在容器中验证。
### 任务 23.4：代理变量（7.10、7.14）

本任务按 design.md「代理变量」修改测试代码：conftest 删除代理变量；集成测试用两个纯函数构造环境变量；增加检查它们的普通测试和代理变量的端到端回归测试；`check_suite.py` 增加条件 (g)。产品代码没有修改（design.md：根本原因在测试代码中）。本任务没有提交，任务 23.6 统一提交。

#### 修复前的证据

修改任何文件之前运行。一个一次性的 Python 包装程序绑定 `("127.0.0.1", 0)`，不调用 `listen()`，在运行期间一直持有这个端口（连接被拒绝）。它把 7.10 列出的 8 个代理变量都设为 `http://127.0.0.1:56471`，然后运行：

```
.venv-test/bin/pytest -q -rfEs --tb=line -p no:cacheprovider
```

（外面用 `timeout -s INT -k 30 1200`。`-p no:cacheprovider` 使失败的结果不写进 `.pytest_cache`。）

- 结果：31 个失败，150 个通过，0 个跳过，2 个 deselected，pytest 报告 27.26 秒，墙钟 27.53 秒，退出码 1。运行后没有遗留的 `run_framework.py`、`fake_backend_server.py` 或 `sleep(600)` 进程。
- 失败的分布与 design.md 记录的相同：`test_framework_e2e.py` 17 个，`test_downloader.py` 14 个。其他测试都通过（design.md 记录时是 135 个，现在是 150 个）。第一个错误是 `httpcore2.ConnectError: [Errno 111] Connection refused`：发往替身的请求连接代理端口被拒绝。
- 失败的位置（`--tb=line`，行号是本任务修改之前的文件）：
  - `llm_framework/downloader.py:272`（`raise DownloadError`，"下载失败：无法连接"），10 个。它们在测试进程中调用 `ensure_model`：`test_download_success`、`test_only_missing_files_are_downloaded`、`test_auth_error_fails_even_with_complete_copy[401]`、`[403]`、`test_not_found_fails_even_with_complete_copy`、`test_unreachable_uses_complete_copy`、`test_all_requests_go_to_hf_endpoint`、`test_progress_shows_downloaded_and_total`、`test_server_error_reports_original_message`、`test_no_response_within_timeout_is_unreachable`。
  - `tests/test_downloader.py:326`，2 个：`test_token_is_sent_with_every_request`、`test_empty_token_is_anonymous_even_with_saved_token`（运行 `ensure_model` 的子进程以非零退出码结束）。
  - `tests/test_downloader.py:413`（`test_unwritable_model_cache_fails`，期望 `PermissionError`）和 `:426`（`test_failed_download_keeps_complete_files`，期望替身的文件错误），各 1 个。两者得到的都是"无法连接"。
  - `tests/test_framework_e2e.py:103`（`wait_line` 没有等到 Ready 行，Framework 在下载失败后以 1 退出），11 个：`test_main_flow_with_fake_backend`、`test_backend_gets_local_files_and_raw_args`、`test_switching_backend_keeps_api_base_url`、`test_ipv6_host`、`test_ready_line_within_2_seconds`、`test_backend_exit_is_reported[after-ready-exit-code]`、`[after-ready-signal]`、`test_signal_stops_backend_and_exits_0[SIGTERM]`、`[SIGINT]`、`test_sigkill_after_stop_grace`、`test_spawned_processes_end_before_exit`。
  - `tests/test_framework_e2e.py:350`（`test_effective_config_printed_before_first_hub_request`，`hub.request_times` 为空）、`:367`（`test_token_never_printed`，没有回显的 `authorization=Bearer ***`）、`:381`（`test_download_not_found_exits_with_1`，没有 404 的信息）、`:588`（`test_signal_during_download_exits_0_and_keeps_files`），各 1 个；`:508`（`test_backend_exit_is_reported[before-ready-exit-code]`、`[before-ready-signal]`，Backend 没有启动，没有"Backend_Process 已退出"），2 个。
- 结论：全部失败都发生在下载步骤，与 design.md 的根本原因相同。

#### 改动

- `tests/conftest.py`：
  - 定义 `PROXY_VARS`（7.10 列出的 8 个名称）。
  - 导入时的删除循环增加一个条件：名称转为小写后等于 `PROXY_VARS` 中的一个名称（只可能是 4 个小写名称之一）。所以 8 个名称和大小写混合的写法（例如 `Https_Proxy`）都被删除。删除在删除 `HF_*` 的同一个循环中进行。`ORIGINAL_ENVIRON` 仍在删除之前保存，保留这些变量。`ORIGINAL_ENVIRON` 的注释改为说明它包括代理变量（7.14）。
- `tests/test_integration.py`：
  - 增加纯函数 `_start_script_env(environ, backend)`：`environ` 的副本，加 `BACKEND` 和 Env_Example 中的 `MODEL_ID`、`BACKEND_ARGS`；代理变量不改动、不追加。`StartScript.__init__` 用 `_start_script_env(ORIGINAL_ENVIRON, backend)` 启动 start.sh（原来的 3 行代码移到这个函数中）。
  - 增加纯函数 `_example_env(environ)` 和常量 `EXAMPLE_NO_PROXY = "127.0.0.1,::1,localhost"`：`no_proxy` 和 `NO_PROXY` 各自改为"原值,127.0.0.1,::1,localhost"，原值为空或不存在时只有这 3 个地址。
  - `_check_service`：在调用时计算 `_example_env(ORIGINAL_ENVIRON)`，用它运行 curl 示例和 Python 示例（原来用 `ORIGINAL_ENVIRON`）。流式请求的 `openai` 客户端增加 `http_client=openai.DefaultHttpx2Client(trust_env=False)`，`max_retries=0` 不变。名称按 `.venv-test` 中 openai 3.41.0 核对：`openai.DefaultHttpx2Client` 是导出的函数，返回 `httpx2.Client`。docstring 说明 `ORIGINAL_ENVIRON` 在调用时读取。
  - `test_default_model_requirements` 改为在子进程中运行程序 `_MODEL_INFO_PROGRAM`：`sys.executable -c <程序> <PROJECT_ROOT/.env> <MODEL_ID>`，`cwd` 为项目根目录，环境变量为 `_start_script_env(ORIGINAL_ENVIRON, "vllm")`。程序用 `load_config(<Env_File>, os.environ)` 和 `hub_address()` 得到 HF_Hub 的地址，先在 stderr 输出这个地址，设置 `HF_ENDPOINT` 和 `HF_HUB_DISABLE_TELEMETRY=1`，再导入 `huggingface_hub`，调用 `HfApi(endpoint=<地址>).model_info(<MODEL_ID>, token=False, timeout=10)`，在 stdout 输出 `gated`、`private`、`safetensors_total` 的 JSON。测试在子进程失败时以 `result.stderr` 作为失败信息，然后检查 `gated` 为 `False`、`private` 为 `False`、`safetensors_total` 不为空且不超过 1,000,000,000。程序只输出 HF_Hub 的地址和模型信息，不输出其他配置值。docstring 增加在子进程中运行的理由。
  - 模块 docstring 的需求列表加上 7.14，并说明这几个函数由 `tests/test_integration_env.py` 检查。
- `tests/test_integration_env.py`（新文件，普通测试）：
  - `test_integration_environments_keep_proxy_settings`（7.14）：输入 `PATH`、`no_proxy=corp.example`、`HTTPS_PROXY=http://proxy.example:3128`（没有 `NO_PROXY`）。检查 `_start_script_env(environ, "vllm")` 等于输入加 `BACKEND`、`MODEL_ID`、`BACKEND_ARGS`（所以每个代理变量的有无和值都与输入相同）；`_example_env(environ)` 等于输入，只有 `no_proxy` 为 `corp.example,127.0.0.1,::1,localhost`、`NO_PROXY` 为 `127.0.0.1,::1,localhost`；两个函数都不改变输入。
  - `test_readme_examples_bypass_proxy`（7.14、6.13、6.11）：用 `fake_backend_server.start_in_thread()` 启动 Fake_Backend；用 `monkeypatch.setenv` 把 6 个代理变量（`no_proxy`、`NO_PROXY` 以外）设为 `closed_port_url()`，再用 `monkeypatch.setattr` 把 `tests.test_integration.ORIGINAL_ENVIRON` 换成 `dict(os.environ)`；然后用 `SimpleNamespace(backend="fake", remaining=lambda: 30.0)` 调用 `_check_service(<对象>, "http://127.0.0.1:<端口>/v1")`。`_check_service` 自己检查 curl 示例、Python 示例的回复和流式请求。
- `tests/test_framework_e2e.py`：增加 `test_local_requests_ignore_proxy_variables`（4.4、4.5、2.10），放在 `test_ready_line_within_2_seconds` 之后。测试先把 `FILES` 写进 snapshot 目录，用 `write_complete_copy` 写 Complete_Copy 记录；然后启动 Framework，`HF_ENDPOINT` 为一个 `closed_port_url()`，`PROXY_VARS` 的 8 个变量都为另一个 `closed_port_url()`。检查：stderr 中有 `警告：无法连接 HF_Hub：<HF_ENDPOINT>。使用 Model_Cache 中已有的副本`；进入 Ready；经 Service 的 `POST /v1/chat/completions` 得到 `REPLY`；SIGTERM 后退出码为 0。模块 docstring 的需求列表加上 2.10 和 4.4。
- `tests/support/check_suite.py`：增加条件 (g)，在 (f) 之后运行。脚本自己定义 `PROXY_VARS`（不导入 conftest），绑定 `("127.0.0.1", 0)` 但不调用 `listen()`，把 8 个代理变量都设为 `http://127.0.0.1:<端口>`，其他环境变量与 (a) 相同（`_base_env()`）。pytest 结束后关闭这个 socket。`report()` 不需要修改：名称不是 `f` 的条件都按 (a) 至 (d) 的规则检查。模块 docstring 的条件列表和检查说明加上 (g)。
- 没有修改产品代码、README（任务 23.5）、`docs/test/unit-test-report.md`（任务 23.6）、requirements.md、design.md、tasks.md 和 `tasks.meta.json`。没有改动任务 23.1 至 23.3 的改动。

#### 验证

- 新测试：`.venv-test/bin/pytest tests/test_integration_env.py "tests/test_framework_e2e.py::test_local_requests_ignore_proxy_variables" tests/test_meta.py -q -rfEs -p no:cacheprovider`：4 个通过，0 个失败，0 个跳过，2.33 秒。
- 完整测试，普通环境：`.venv-test/bin/pytest -q -rfEs`：184 个通过，0 个失败，0 个跳过，2 个 deselected（`test_integration.py` 的两个测试），pytest 报告 44.25 秒，墙钟 44.54 秒（7.3 要求 60 秒以内）。任务 23.3 是 181 个，本任务增加 3 个。
- 完整测试，8 个代理变量都指向已关闭的本机端口（与"修复前的证据"相同的包装程序，端口 54013，命令 `.venv-test/bin/pytest -q -rfEs`）：184 个通过，0 个失败，0 个跳过，2 个 deselected，pytest 报告 44.55 秒，墙钟 44.83 秒。修复前同样的运行有 31 个失败。
- 两次完整测试之后：没有遗留的 `run_framework.py`、`fake_backend_server.py` 或 `sleep(600)` 进程；`/tmp` 中没有 `llm-framework-test-hf-home-*` 目录。
- 集成测试只收集，不运行（任务 25 运行）：`.venv-test/bin/pytest -m integration --collect-only -q -p no:cacheprovider` 收集到 `test_default_model_requirements` 和 `test_both_backends`，`2/186 tests collected (184 deselected)`。
- 变异检查（一次性检查，在 `mktemp -d` 创建的仓库副本 `/tmp/llmfw-234-0OBXfa` 中修改文件，没有修改工作区；检查后已用 `rm -rf` 删除这个目录）：
  - `_check_service` 用 `dict(ORIGINAL_ENVIRON)` 代替 `_example_env(ORIGINAL_ENVIRON)`：`test_readme_examples_bypass_proxy` 失败，位置是 curl 示例退出码的检查（curl 连接代理被拒绝）。
  - 流式请求去掉 `http_client=openai.DefaultHttpx2Client(trust_env=False)`：`test_readme_examples_bypass_proxy` 失败，`openai.APIConnectionError`（`httpx2.ConnectError: [Errno 111] Connection refused`）。
  - `supervisor.py` 的 `_check_ready` 改用 `urllib.request.urlopen`（它读取代理变量）：`test_local_requests_ignore_proxy_variables` 在 15.87 秒后失败（没有等到 Ready 行）；同样的修改下 `test_main_flow_with_fake_backend` 通过。所以只有新测试能发现这种错误。
  - 恢复后，上面两个文件的 3 个测试都通过。
- 一次性检查（没有保存为测试）：
  - conftest 删除大小写混合的写法：设置 `Http_Proxy`、`HTTPS_PROXY`、`all_proxy`、`No_Proxy` 和 `FTP_PROXY` 后导入 `tests.conftest`。`os.environ` 中只剩 `FTP_PROXY`（不在 7.10 的范围内）；`ORIGINAL_ENVIRON` 保留全部 5 个。检查后删除了导入时创建的会话临时目录。
  - `_MODEL_INFO_PROGRAM` 对 HF_Hub 替身运行（不读取真实的 `.env`，不访问外网）：Env_File 是 `mktemp -d` 目录中的临时文件，内容为 `HF_ENDPOINT=<替身地址>/`；环境变量只有 `PATH`、临时 `HF_HOME`、`BACKEND`、`MODEL_ID`、`BACKEND_ARGS`。退出码 0；stderr 为 `HF_Hub 的地址：<替身地址>`（末尾的 `/` 已去掉）；stdout 为一行 JSON（替身不返回 `gated` 等字段，所以都是 `null`）；替身只收到一个请求 `GET /api/models/Org/Tiny-Model`，没有 `authorization` 头。检查后删除了临时目录。
  - `check_suite.py` 条件 (g) 的连接（用替代函数代替 `run_pytest`，不运行 pytest；替代 `_tree_state`，不读取 `.env`）：(g) 在 (f) 之后运行；8 个代理变量都是 `http://127.0.0.1:39751`；环境中没有 Config_Item；运行期间连接这个端口被拒绝；`main()` 返回后这个端口可以重新绑定（socket 已关闭）；报告中有 (g) 一行，与 (a) 比较。替代函数不运行 pytest，所以 (f) 的检查失败、`main()` 返回 1，这是预期的结果。`check_suite.py` 的完整运行在任务 23.6。
- `git diff --check`：没有输出，退出码 0。

#### 设计没有写明的实现决定

1. conftest 的删除条件写成 `_key.lower() in PROXY_VARS`。转为小写的名称只可能等于其中的 4 个小写名称，所以这与"名称转为小写后是 `http_proxy`、`https_proxy`、`all_proxy` 或 `no_proxy`"相同。`FTP_PROXY` 等其他以 `_proxy` 结尾的变量不删除（7.10 只列出 8 个名称）。
2. `_MODEL_INFO_PROGRAM` 从命令行参数得到 Env_File 的路径和 `MODEL_ID`，测试传入 `PROJECT_ROOT / ".env"`（与 `run_framework.py <Env_File 路径>` 相同的方式）。理由：可以用临时 Env_File 和替身检查这个程序，不读取真实的 `.env`（上面的一次性检查）。
3. 子进程的时限 `MODEL_INFO_LIMIT_S = 60` 秒，与 `GPU_QUERY_LIMIT_S` 相同的写法：超时时 `subprocess.run` 结束子进程并抛出 `TimeoutExpired`。`model_info` 的 `timeout=10` 不包括域名解析的时间，所以另设这个上限。
4. 模型没有 safetensors 信息时，程序输出 `"safetensors_total": null`，测试检查它不为空（原来的测试检查 `info.safetensors is not None`）。成功时测试输出子进程的 stderr（HF_Hub 的地址）和 stdout（JSON），供集成测试的日志使用。
5. `_example_env` 只把空字符串当作"原值为空"。只含空白的原值保留，后面加 3 个地址。
6. `test_readme_examples_bypass_proxy` 除了替换 `ORIGINAL_ENVIRON`，还用 `monkeypatch.setenv` 在测试进程的 `os.environ` 中设置这 6 个变量，然后把 `ORIGINAL_ENVIRON` 换成 `dict(os.environ)`（即"当前环境加 6 个代理变量"）。理由：流式请求在测试进程中发出，conftest 已删除测试进程中的代理变量；不设置时，去掉 `trust_env=False` 也不会使测试失败，design.md 写的理由就不成立。上面的第二个变异检查确认了这一点。测试结束时 monkeypatch 恢复两者。
7. 替代 `StartScript` 的对象是 `SimpleNamespace(backend="fake", remaining=lambda: LIMIT_S)`，`LIMIT_S = 30` 秒（两个示例子进程和流式请求的时限，只在失败时才会等这么久）。Fake_Backend 不检查 `model`，所以示例中的模型名称不用替换；地址不是 `http://127.0.0.1:8000/v1`，所以 `_check_service` 按 6.5 替换示例中的地址，这一段代码也被执行。
8. 单元测试中的"已关闭的本机端口"用 conftest 已有的 `closed_port_url()`（绑定后立即关闭），不持有 socket。理由：代码正确时请求不发往这个端口；代码错误时请求发往这个端口，连接被拒绝（即使有其他进程恰好监听这个端口，请求也几乎一定失败），所以不会得到错误的"通过"。`check_suite.py` 的 (g) 按 design.md 持有 socket。
9. 端到端测试中 `HF_ENDPOINT` 和代理变量用两次 `closed_port_url()` 得到的地址。2.10 的警告用正则表达式匹配 stderr 中的 `警告：无法连接 HF_Hub：<HF_ENDPOINT>。使用 Model_Cache 中已有的副本`，`<HF_ENDPOINT>` 用 `re.escape`。
10. `check_suite.py` 的 (g) 在 (f) 之后运行，所以报告中的顺序是 (a) 至 (g)。"说明"一列写出代理变量的值。

#### 遗留问题

- 没有需要用户决定的问题。
- `check_suite.py` 的 (g) 只用替代函数检查了连接，没有完整运行（任务 23.6）。
- 集成测试没有运行（任务 25）。`test_default_model_requirements` 的程序只对替身运行过；真实 HF_Hub 返回的 `gated`、`private`、`safetensors_total` 由任务 25 检查。
- conftest 删除代理变量之后，集成测试的 pytest 进程中也没有代理变量，所以流式请求即使不用 `trust_env=False` 也不经过代理。`trust_env=False` 使这一点不依赖 conftest，`test_readme_examples_bypass_proxy` 检查它。
- `tests/support/project_copy.py` 的 `project_env()` 仍删除名称以 `_proxy` 结尾的变量。conftest 已删除其中的 8 个名称，这一步对它们是重复的，但它还删除 `ftp_proxy` 等其他名称，结果正确。本任务没有修改它。
- `docs/test/unit-test-report.md` 中的测试数量由任务 23.6 更新：现在是 184 个。

### 任务 23.5：README 和 README 的测试（6.9、6.12、6.13、6.14）

本任务按 design.md「README 大纲」修改 `README.md`，按「README 6.12、6.13 的测试」和「3.14、6.14 的测试」增加 README 的测试，并使 `test_signal_stops_backend_and_exits_0` 检查整行停止信息。本任务没有提交，也没有暂存，任务 23.6 统一提交。

#### 改动

- `README.md`：
  - "运行前提"（6.2）：vLLM 一项的"`BACKEND_ARGS` 中没有 `--gpu-memory-utilization` 时"改为"`BACKEND_ARGS` 中没有显存比例参数时"，并指向"常见错误"中"GPU 显存不足"的写法说明。
  - 新的二级标题"停止 Framework"（6.12），放在"第一次使用"之后。原来"第一次使用"末尾的停止说明移到这里。内容：`Ctrl+C` 或 `SIGTERM`；顶格的 `text` 代码块中的整行停止信息 `[llm-framework] 收到 SIGINT，正在停止 Backend_Process。`（与 `supervisor.py` 相同），以及 `SIGTERM` 时的写法；收到信号后 30 秒内以退出码 0 结束，用 `echo $?` 查看；vLLM 停止时可能出现的三种输出；这些输出不是 Framework 的输出，不表示停止失败。
  - "调用示例"（6.13）：在 Python 示例之后、"Service 提供以下接口"之前，增加代理变量的说明和一个 bash 代码块，内容是 design.md 给出的 `export no_proxy=...` 和 `export NO_PROXY=...` 两行。代码块不含 `curl `。
  - "测试"（6.8）：前提改为列表：本机启用 IPv6 回环地址 `::1`；`PATH` 中有 `curl` 命令（一个测试运行"调用示例"中的 `curl` 示例）。不满足时相关的测试失败，不会跳过。
  - "常见错误"中的"GPU 显存不足"（6.9）：第三个处理步骤删除"`BACKEND_ARGS` 中没有这个参数时，Framework 传入 `0.7`"。处理步骤之后增加显存比例参数的说明：两个名称 `--gpu-memory-utilization` 和 `--device-memory-utilization`；选项名中的 `-` 写成 `_` 的写法（开头的 `--` 除外）；选项和值之间用空格或 `=`；用 `--config` 文件设置显存比例不会生效（原因和处理方法）。"修改 `.env` 后，重新运行 `./start.sh`"仍是最后一句。
  - 新的二级标题"使用统计"（6.14），放在"安全与局域网访问"之后（README 的最后一节）。
- `tests/test_static_files.py`：增加 `import os`、`import pytest` 和常量 `_STOP_LINE`；增加 4 个测试函数（5 个测试用例）：
  - `test_readme_explains_stop_output`（6.12）：`_STOP_LINE` 是"停止 Framework"一节中的一整行；该节包含 `Ctrl+C`、`SIGTERM`、`退出码 0`、`WARNING`、`force killing remaining process EngineCore`、`resource_tracker`、`semaphore`、`ERROR`、`EngineDeadError`、`不是 Framework 的输出`。
  - `test_readme_call_examples_explain_proxy_variables`（6.13）："调用示例"一节包含带反引号的 8 个变量名和 `127.0.0.1`、`::1`、`localhost`。
  - `test_readme_no_proxy_commands_keep_existing_value`（6.13，参数化 `unset`、`corp.example`）：找到 README 中唯一含 `no_proxy` 的顶格 bash 代码块，用 `bash -c` 运行"代码块 + `printenv no_proxy NO_PROXY`"。环境变量只有 `PATH` 和用例给定的变量。检查退出码为 0，输出分别是两行 `127.0.0.1,::1,localhost` 和两行 `corp.example,127.0.0.1,::1,localhost`。
  - `test_readme_names_usage_stats_settings`（6.14）："使用统计"一节包含 `` `VLLM_NO_USAGE_STATS=1` ``、`` `DO_NOT_TRACK=1` ``、`` `HF_HUB_DISABLE_TELEMETRY=1` ``（带反引号）。
- `tests/test_framework_e2e.py::test_signal_stops_backend_and_exits_0`：原来检查 stdout 包含 `收到 <信号名>`，改为检查 stdout 中有一整行等于 `[llm-framework] 收到 <信号名>，正在停止 Backend_Process。`。docstring 开头改为"验证 4.9、4.11、6.12："，并写出理由（README 6.12 引用这一整行；`supervisor.py` 的文字改变时测试失败，提醒同时修改 README 和 6.12 的测试）。模块 docstring 的需求列表加上 6.12。这个文件中的其他测试没有改动。
- 没有修改产品代码、requirements.md、design.md、tasks.md、`tasks.meta.json` 和 `docs/test/` 中的报告。没有改动任务 23.1 至 23.4 的改动。

#### 逐条对照

| 验收标准 | 要求 | README 中的位置 | 结果 |
|---|---|---|---|
| 6.2 | Linux x86_64，不支持 Windows 和 macOS；Python 3.11 至 3.14；vLLM 需要 NVIDIA GPU；Transformers 可以用 CPU。大纲另有：没有显存比例参数时传 `--gpu-memory-utilization 0.7`，约 70% 显存空闲，可用 `BACKEND_ARGS` 调整 | "运行前提"的第 1 至 4 项 | 符合 |
| 6.8 | 安装测试依赖的命令（含 pytest）、`pytest`、`pytest -m integration`；Test_Suite 不需要 GPU、网络和模型文件；Integration_Test 需要 GPU 和 Env_File，经 Start_Script 下载和加载真实模型；建议先运行一次 `./start.sh` 及原因（1800 秒包括安装和下载）。大纲另有：需要 `::1` 和 `curl` | "测试" | 符合。`::1` 和 `curl` 是本次增加的 |
| 6.9 | 4 种错误各有终端输出和处理步骤；显存不足：改小 `MODEL_ID`、`--max-model-len`、`--gpu-memory-utilization`；没有显存比例参数（3.12 的定义）时传入 `0.7`；`--config` 文件不生效，要在 `BACKEND_ARGS` 中写显存比例参数 | "常见错误"的 4 个三级标题 | 符合。显存比例参数的说明与 3.12 一致：以 `--` 开头；第一个 `=` 之前的部分把 `_` 换成 `-` 后等于两个名称之一 |
| 6.12 | vLLM 停止时可能出现的三种输出（WARNING 的 `force killing remaining process EngineCore`；`resource_tracker` 泄漏 semaphore 的警告；SIGINT 时有时有 ERROR 的 `EngineDeadError` traceback）；它们不是 Framework 的输出；Framework 输出停止信息并以退出码 0 结束时不表示停止失败。大纲另有：整行停止信息、30 秒、`echo $?` | "停止 Framework" | 符合 |
| 6.13 | 设置了 6 个代理变量中的任意一个时，两个示例可能把请求发给代理；运行示例之前把 `127.0.0.1`、`::1`、`localhost` 加进 `no_proxy` 和 `NO_PROXY`。大纲另有：保留原值的两行 `export`，不含 `curl ` | "调用示例"中 Python 示例之后 | 符合 |
| 6.14 | `VLLM_NO_USAGE_STATS=1`、`DO_NOT_TRACK=1` 关闭 vLLM 的使用统计，启动时的值不改变这个设置；访问 HF_Hub 之前设置 `HF_HUB_DISABLE_TELEMETRY=1`，关闭 huggingface_hub 的统计功能，启动时的值不改变这个设置；Backend_Process 继承这个值 | "使用统计"（"安全与局域网访问"之后） | 符合 |

另外检查了 6.1（说明文字是简体中文；命令、Config_Item 名称、文件名和代码是英文，并放在反引号中）和 6.5（curl 示例仍是唯一含 `curl ` 的 bash 代码块，Python 示例仍是唯一的 python 代码块）。引用的文字取自代码：停止信息取自 `llm_framework/supervisor.py`（`_PREFIX` 加 `收到 {信号名}，正在停止 Backend_Process。`）；vLLM 的 WARNING 在 `.venv` 中 vLLM 0.32.0 的 `vllm/v1/utils.py` 中是 `[shutdown] Process manager: force killing remaining process %s pid %d`；`resource_tracker` 的警告在 `/usr/lib/python3.12/multiprocessing/resource_tracker.py` 中含 `leaked %s objects`；`https://stats.vllm.ai` 是 `vllm/envs.py` 中 `VLLM_USAGE_STATS_SERVER` 的默认值；`HF_HUB_DISABLE_TELEMETRY=1` 由 `llm_framework/downloader.py` 的 `ensure_model` 设置。

#### 验证

- 相关测试：`.venv-test/bin/pytest tests/test_static_files.py "tests/test_framework_e2e.py::test_signal_stops_backend_and_exits_0" tests/test_meta.py tests/test_integration_env.py -v -rfEs -p no:cacheprovider`：22 个通过，0 个失败，0 个跳过，3.40 秒。6.5 的测试 `test_readme_call_examples_use_default_address_and_model` 和 `test_readme_examples_bypass_proxy` 通过：两者都检查只有一个 curl 示例和一个 Python 示例。`tests/test_meta.py` 通过。
- 完整测试（README 的最后修改之后）：`.venv-test/bin/pytest -q -rfEs`：189 个通过，0 个失败，0 个跳过，2 个 deselected（`test_integration.py` 的两个测试），pytest 报告 44.20 秒，墙钟 44.49 秒（7.3 要求 60 秒以内）。任务 23.4 是 184 个，本任务增加 5 个测试用例。README 最后几处文字修改之前也运行过一次：189 个通过，44.39 秒，墙钟 44.66 秒。
- 两次完整测试之后：没有遗留的 `run_framework.py`、`fake_backend_server.py` 或 `sleep(600)` 进程；`/tmp` 中没有 `llm-framework-test-hf-home-*` 目录。
- 集成测试只收集，不运行（任务 25 运行）：`.venv-test/bin/pytest -m integration --collect-only -q -p no:cacheprovider` 收集到 `test_default_model_requirements` 和 `test_both_backends`，`2/191 tests collected (189 deselected)`。
- 变异检查（一次性检查，在 `mktemp -d` 创建的仓库副本 `/tmp/llmfw-235-J6hbjn` 中修改文件，没有修改工作区；检查后已用 `rm -rf` 删除这个目录）。每种修改只运行相关的测试：
  - README 的停止信息改为 `[llm-framework] 收到 SIGINT，正在停止 Backend。`：`test_readme_explains_stop_output` 失败。
  - README 中的"不是 Framework 的输出"改为"不由 Framework 输出"：`test_readme_explains_stop_output` 失败。
  - 两行命令去掉 `export`：`test_readme_no_proxy_commands_keep_existing_value[unset]` 失败，`[corp.example]` 通过（从环境继承的变量已经是 export 的）。
  - 两行命令不保留原值（`"127.0.0.1,::1,localhost"`）：`[corp.example]` 失败。
  - 代码块中加一行 `# 然后运行 curl 示例`（含 `curl `）：6.5 的测试失败（`assert (2 == 1)`），运行代码块的测试通过。这确认新代码块含 `curl ` 时，6.5 的规则能发现它。
  - 说明文字中的 `` `::1` `` 去掉反引号（代码块中仍有 `::1`）：`test_readme_call_examples_explain_proxy_variables` 失败。
  - "使用统计"中的 `` `DO_NOT_TRACK=1` `` 改为 `` `VLLM_DO_NOT_TRACK=1` ``：`test_readme_names_usage_stats_settings` 失败。
  - `supervisor.py` 的停止信息末尾改为 `正在停止 Backend_Process（最多 30 秒）。`：新的 `test_signal_stops_backend_and_exits_0` 的两个用例都失败；同样的修改下，原来的检查（包含 `收到 <信号名>`）两个用例都通过。
  - 恢复后，以上 6 个测试（8 个用例）都通过；副本中的文件与工作区相同（`cmp`）。
- `git diff --check`：没有输出，退出码 0。

#### 设计没有写明的实现决定

1. "运行前提"写"Framework 向 vLLM 传入 `--gpu-memory-utilization 0.7`"，没有照 tasks.md 和 design.md 大纲写"适配器传"。理由：README 的其他地方（"配置项"表、"GPU 显存不足"）都用 Framework 作主语，6.9 也写"Framework 按需求 3 第 12 条传入 `0.7`"；Glossary 中 Framework 包括全部 Backend_Adapter；README 在"运行前提"中还没有介绍"适配器"。改动的要点"没有显存比例参数时"与大纲相同。
2. 停止信息放在顶格的 `text` 代码块中，作为单独的一行。`SIGTERM` 时的写法用文字说明。6.12 的测试检查它是该节中的一整行（比 design.md 写的"包含"更严格），与 e2e 测试检查的"整行"一致。顶格的 `text` 代码块不影响 `_FENCE` 的两条规则（curl 示例只在 bash 代码块中找，Python 示例只在 python 代码块中找）。
3. vLLM 的 WARNING 写成"WARNING 级别的一行，其中有 `force killing remaining process EngineCore`"。理由：vLLM 0.32.0 的这一行前后还有其他内容（见上面的"逐条对照"），这段文字是它的一部分。
4. `Backend_Process` 在"停止 Framework"中第一次出现时说明为"Framework 启动的 Backend 进程"。原来 README 只在"GPU 显存不足"的终端输出中有这个词。
5. 6.13 和 6.14 的字符串检查带反引号（例如 `` `::1` ``、`` `DO_NOT_TRACK=1` ``），比 design.md 写的"包含"更严格。理由：示例的 API_Base_URL 中有 `127.0.0.1`，命令中有 `::1`、`localhost`、`no_proxy` 和 `NO_PROXY`，不带反引号时说明文字漏写它们也能通过；`VLLM_DO_NOT_TRACK=1` 也含 `DO_NOT_TRACK=1`。上面的变异检查确认了这两种情况：说明文字中的 `::1` 去掉反引号时测试失败；`VLLM_DO_NOT_TRACK=1` 代替 `DO_NOT_TRACK=1` 时测试失败。
6. 运行代码块的测试用 `printenv no_proxy NO_PROXY`（子进程）读取结果，不用 bash 的 `$no_proxy`。理由：curl 和 Python 示例是子进程，只能读到 export 的变量。`printenv` 在任一个变量没有设置时退出码为 1，所以测试也检查退出码为 0。变异检查中，去掉 `export` 只有用这种方法才能发现。
7. 子进程的环境变量只有 `PATH` 和用例给定的变量，不用 `child_env()`。理由：开发者环境中如果有 `BASH_ENV`，`bash -c` 会先运行它指定的文件；只用给定的变量，结果也不依赖 conftest 是否删除了代理变量。测试进程的环境不变。
8. "测试"一节写"一个测试运行'调用示例'中的 `curl` 示例"，没有写 design.md「测试环境前提」中的"原样运行"和"Ubuntu 默认安装 curl"。理由：`_check_service` 在地址不同时替换示例中的地址（`test_readme_examples_bypass_proxy` 用 Fake_Backend 的地址）；本任务没有核实 Ubuntu 的各个版本是否默认安装 curl。
9. 显存比例参数的说明放在"GPU 显存不足"的处理步骤之后、"修改 `.env` 后，重新运行 `./start.sh`"之前，使最后一句仍是重新运行。说明中没有写缩写（`--gpu-memory-util`）和大小写的规则：6.9 不要求这两点。
10. `test_signal_stops_backend_and_exits_0` 的 docstring 开头加上 6.12：它检查 README 6.12 引用的那一行与 Framework 的输出相同。`tests/test_meta.py` 不检查需求 6，所以这不影响覆盖检查。
11. 新测试按 README 的章节顺序放在已有的 README 测试之间：6.12 的测试在 6.3 的测试之后，6.13 的两个测试在 6.5 的测试之后，6.14 的测试在 6.8 的测试之后。7.7 的测试仍在最后。

#### 遗留问题

- 没有需要用户决定的问题。
- `docs/test/unit-test-report.md` 中的测试数量由任务 23.6 更新：现在是 189 个。
- design.md「测试环境前提」写的是"`test_integration_env.py` 原样运行 README 的 curl 示例（Ubuntu 默认安装 curl）"。实际的测试会替换示例中的地址（见决定 8）。本任务不修改 design.md，这里只记录这个差异。
- README 的 6.1、6.2、6.4 的说明、6.6、6.7、6.9、6.10 仍按 design.md 由人工评审，本任务的逐条对照见上表。

### 任务 23.6：检查点

本任务运行完整的 Test_Suite 和 `tests/support/check_suite.py`，更新 `docs/test/unit-test-report.md`，并提交任务 23 的全部改动。本任务没有修改代码、测试和 README。

#### 验证

- 运行前：没有 pytest、`check_suite.py`、`run_framework.py`、`fake_backend_server.py`、`start.sh`、`llm_framework`、vLLM（包括 `EngineCore`）或 `transformers serve` 进程；8000 端口空闲；`/tmp` 中没有 `llm-framework-test-hf-home-*` 和 `llm-framework-check-suite-*` 目录。项目根目录有 `.env` 和 `.env.example`，两者的 SHA-256 都是 `e9f58d2246f8c76fb3a77b0d8eae6f768fe04a71513266f5dfdaa84ddf5389eb`。
- 完整测试：`.venv-test/bin/pytest`（不带参数，输出写到仓库之外的日志文件）：189 个通过，0 个失败，0 个跳过，2 个 deselected（`test_integration.py` 的两个测试），pytest 报告 43.95 秒，墙钟 44.22 秒，退出码 0（7.2、7.3）。测试数量与任务 23.5 相同。运行后没有遗留的 pytest、`run_framework.py`、`fake_backend_server.py` 或 `sleep(600)` 进程；`/tmp` 中没有 `llm-framework-test-hf-home-*` 目录。
- `check_suite.py`：用 `nohup` 在后台运行，日志为 `/tmp/llmfw-236-check-suite.log`，轮询日志和进程。脚本退出码 0，输出"全部检查通过。"，墙钟 272.12 秒。每个条件的结果（通过/失败/错误/跳过）：
  - (a) 没有 `.env`：退出码 0，189/0/0/0，45.59 秒。
  - (b) `.env` 含无效行、错误的值和不是 UTF-8 的字节：退出码 0，189/0/0/0，44.76 秒，结果与 (a) 相同。
  - (c) 8 个 Config_Item 的任意值，`HF_HOME` 指向哨兵目录：退出码 0，189/0/0/0，45.30 秒，结果与 (a) 相同，哨兵文件不变。
  - (d) 本脚本占用 `127.0.0.1:8000`：退出码 0，189/0/0/0，45.80 秒，结果与 (a) 相同。
  - (e) 没有运行。脚本的说明为"没有在断网环境中验证（`unshare -rn true` 的退出码为 1：unshare: write failed /proc/self/uid_map: Operation not permitted）"。本机 `/proc/sys/kernel/apparmor_restrict_unprivileged_userns` 为 1，与任务 18.3 的原因相同。按 tasks.md，由任务 24.1 处理。
  - (f) 临时测试启动长时间运行的子进程后失败：退出码 1，189/1/0/0，45.30 秒，pytest 的输出中有"测试会话结束时仍有后代进程在运行"。
  - (g) 8 个代理变量都为 `http://127.0.0.1:51641`：退出码 0，189/0/0/0，44.96 秒，结果与 (a) 相同。这是 (g) 的第一次完整运行。
  - 每个条件下副本中的 `.env`、`.env.example` 都不变，pytest 退出后都没有遗留进程（7.11、7.12）。`.venv-test` 中没有 `vllm` 和 `transformers`（7.2）。项目根目录的 `.env`、`.env.example` 不变。
- `check_suite.py` 结束后：没有遗留进程；`/tmp` 中没有 `llm-framework-check-suite-*` 和 `llm-framework-test-hf-home-*` 目录；项目根目录的 `.env`、`.env.example` 的 SHA-256 与运行前相同。
- 除 (e) 以外，没有不通过的条件，所以没有修复，也没有重新运行。
- `tests/test_meta.py` 的统计（一次性脚本，用与 `test_meta.py` 相同的正则表达式和 `ast` 读取，没有导入 conftest，没有保存）：80 条验收标准（需求 1 有 19 条，需求 2 有 15 条，需求 3 有 14 条，需求 4 有 15 条，需求 5 有 10 条，需求 8 有 7 条）；17 个测试文件中有 131 个测试函数，每个的 docstring 都以「验证 …：」开头；没有缺少的编号；只有 1.5 只由 `test_integration.py` 覆盖。
- 没有运行 `pytest -m integration`（任务 25）。
- `git diff --check`：没有输出，退出码 0。

#### 报告的更新（`docs/test/unit-test-report.md`）

- 开头：写明本版的结果来自任务 23.6。
- "测试覆盖"：
  - 检查方法按任务 23.2 改写：只从 docstring 开头的「验证 需求号.条号、…：」读取编号，每个测试都必须有这一部分。增加只从开头读取编号的原因。
  - 结果改为本次的数量：80 条验收标准（需求 3 增加了 3.14），17 个文件中的 131 个测试函数，pytest 收集 191 个测试，不带参数时运行 189 个。1.5 由 `test_integration.py::test_default_model_requirements` 覆盖。
  - 删除已不成立的内容：任务 20.1 已删除的 `INTEGRATION_ONLY`；"已知限制"一段（Python 版本"3.11"被当作编号，任务 23.2 修复后不成立）；任务 18.2 按旧方法做的变异检查。变异检查改为任务 23.2 的结果。
  - 写明任务 23.6 没有再次逐个阅读全部 131 个 docstring。
- "测试套件条件检查"：写明任务 23.4 增加了条件 (g)；表格改为本次 (a) 至 (g) 的结果；"其他检查"增加脚本结束后没有遗留进程和临时目录；结论按本次结果修改：7.2 加上 (g) 和任务 24.1，7.3 的最长耗时改为 45.80 秒，7.10 加上 (g) 和任务 23.4 修复前的 31 个失败。(e) 的命令说明和脚本的自检保留，自检注明是任务 18.3 的结果。
- "检查点 19 的完整运行"改为"任务 23.6 的完整运行"，写本次的结果。

#### 任务 23 的总结

- 23.1：vllm 适配器按 3.12 识别显存比例参数（两个名称、选项名中 `_` 的写法、带 `=` 的写法），Property 15 和示例测试按新规则重写。
- 23.2：`backend_env` 为 Backend_Process 设置 `VLLM_NO_USAGE_STATS=1` 和 `DO_NOT_TRACK=1`（3.14），增加 `tests/test_backend_env.py` 和端到端检查；`tests/test_meta.py` 改为只从 docstring 开头读取编号。
- 23.3：`Service.__init__` 把创建 socket 失败也转换为 `ServiceBindError`（4.7），重现缺陷的测试在修复前失败、修复后通过。
- 23.4：conftest 删除代理变量；集成测试用 `_start_script_env`、`_example_env` 构造环境变量；增加 `tests/test_integration_env.py`、代理变量的端到端测试和 `check_suite.py` 的条件 (g)（7.10、7.14）。
- 23.5：README 按 design.md 大纲修改（6.2、6.8、6.9、6.12、6.13、6.14），增加 README 的测试，停止信息的端到端检查改为检查整行。
- 23.6：完整测试和 `check_suite.py` 通过（(e) 没有运行），更新 `docs/test/unit-test-report.md`，提交任务 23 的全部改动。

#### 设计没有写明的实现决定

1. 报告的条件表中，(a) 的"结果与 (a) 相同"一列写"—"，与任务 18.3 的报告相同。脚本对 (a) 输出"是"（与自己比较）。
2. 报告只写本次的结果，不保留任务 18.3 的条件表和检查点 19 的完整运行结果。它们记录在本文件的检查点 19 一节和 git 历史中。
3. `test_meta.py` 的统计用一次性脚本，不导入 `tests.test_meta`：导入它会导入 `tests/conftest.py`，conftest 在导入时创建 `/tmp/llm-framework-test-hf-home-*` 目录。

#### 遗留问题

- (e) 没有运行：本机 AppArmor 不允许无特权的用户命名空间。在任务 24.1 增加 docker `--network none` 的方法之前，7.2 的前提"无法访问 `127.0.0.1` 以外的网络地址"没有在断网环境中验证。
- 集成测试没有运行（任务 25）。`test_default_model_requirements` 的子进程程序只对替身运行过；`_check_service` 中的 `_example_env` 和 `trust_env=False` 只由 `test_readme_examples_bypass_proxy` 用 Fake_Backend 检查过（任务 23.4）。
- 任务 23.3 的测试只在测试进程中模拟内核没有 IPv6。真实的 Framework 进程中的行为由任务 24.2 在容器中验证。
- design.md「测试环境前提」写"`test_integration_env.py` 原样运行 README 的 curl 示例"，实际的测试会替换示例中的地址（任务 23.5 决定 8）。本任务没有修改 design.md。
- README 的 6.1、6.2、6.4 的说明、6.6、6.7、6.9、6.10 仍按 design.md 由人工评审（任务 23.5 的逐条对照）。
- `tests/support/project_copy.py` 的 `project_env()` 仍删除名称以 `_proxy` 结尾的变量。对 8 个代理变量，这与 conftest 重复，但结果正确，没有修改（任务 23.4）。
- 本文件中描述旧规则的记录没有修改，它们是历史记录：检查点 7"设计决定"中关于 Property 11 与 3.12 的一条和任务 21"需要用户决定的问题"第 1 条（旧的显存比例参数规则，任务 23.1）；检查点 19"设计决定"第 2 条（旧的 `test_meta.py` 正则表达式，任务 23.2）。现在的规则以任务 23.1、23.2 两节为准。
- 任务 23.6 没有再次逐个阅读全部 131 个 docstring（见上面的报告更新）。

#### 提交前的检查

写完本节之后、暂存文件之前，`git status --short` 的输出如下。只有任务 23 的文件、tasks.md 和 `tasks.meta.json`，没有其他改动。tasks.md 和 `tasks.meta.json` 的内容由协调者更新，本任务只提交它们的当前内容。

```
 M .kiro/specs/llm-execution-framework/tasks.md
 M .kiro/specs/llm-execution-framework/tasks.meta.json
 M README.md
 M docs/plan/progress.md
 M docs/test/unit-test-report.md
 M llm_framework/backends/vllm_adapter.py
 M llm_framework/service.py
 M llm_framework/supervisor.py
 M tests/conftest.py
 M tests/support/check_suite.py
 M tests/support/fake_backend_server.py
 M tests/test_backend_args.py
 M tests/test_framework_e2e.py
 M tests/test_integration.py
 M tests/test_meta.py
 M tests/test_service.py
 M tests/test_static_files.py
?? tests/test_backend_env.py
?? tests/test_integration_env.py
```

逐个写出这 19 个文件名运行 `git add`，然后用 `git commit -F <信息文件>` 创建新的提交。没有使用 `--amend`，没有跳过 hooks。本节与这些文件在同一个提交中，所以本节不记录这个提交的哈希和提交后的检查。

## 任务 24：验证未核实的内容

### 任务 24.1：第 6 项，`check_suite.py` 的断网条件 (e)

状态：**完成。** 第一次执行在用户决定之前停下：下面从"改动（没有提交）"到"遗留问题"是第一次执行的记录。用户决定去掉公用 docker 设置中的 `--init`，第二次执行按这个决定完成本任务，见"用户的决定"和"第二次执行"。

第一次执行的状态：**没有完成，等待用户决定。** design.md 的公用 docker 设置在本机不能启动容器：`--init` 与 `-v /usr:/usr:ro` 不能同时使用。按 tasks.md 的公共要求，本任务没有改用 design.md 以外的方法，没有运行完整的 `check_suite.py`，没有提交。方法、命令、错误信息和诊断运行见 `docs/test/verification-report.md` 第 6 项。

#### 改动（没有提交）

- `docs/test/verification-report.md`（新文件）：目的、本机环境、`ubuntu:24.04` 镜像，第 1 至 7 项各一节和"结论"一节。第 6 项写入本任务的结果，其他各节由之后的任务填写。
- `tests/support/check_suite.py`：按 design.md 第 6 项修改。`_unshare_wrapper()` 改为 `_isolation_wrapper(work, copy, env)`（先试 `unshare -rn true`，再试 docker，都不能用时返回两种方法各自的原因）；增加 `_docker_run()`（公用 docker 设置加第 6 项的网络设置）和 `_docker()`；`run_pytest()` 增加参数 `container`：超时时运行 `docker kill <容器名>`，`docker run` 返回后用 `docker ps -aq --filter name=<容器名>` 检查容器已不存在（7.12）；`Run` 增加 `leftover_containers`；报告中 (e) 的说明写明方法，使用 docker 时"遗留进程"一列另写容器的检查结果；开头 docstring 的条件列表和检查说明写明两种方法和容器检查。
- 运行 `docker pull ubuntu:24.04`（退出码 0）。镜像 ID `sha256:fe81560990fae86dc4743202b2cb4d3df98d0bcf949173cecef15ce1127ef852`，DISK USAGE 119MB，CONTENT SIZE 31.7MB。镜像保留。

#### 验证

- `unshare -rn true`：退出码 1（`unshare: write failed /proc/self/uid_map: Operation not permitted`）。
- 修改脚本之前，手动运行一次 design.md 的探测命令：退出码 127，docker 输出 `exec: "/sbin/docker-init": stat /sbin/docker-init: no such file or directory`。
- 诊断运行（只运行探测命令）：去掉 `--init` 时探测通过（stdout 为 `lo`、`0`）；保留 `--init`、去掉 `-v /usr:/usr:ro` 时探测也通过。镜像中 `/sbin` 是指向 `usr/sbin` 的符号链接；本机的 init 程序是 `/usr/libexec/docker/docker-init`，宿主机的 `/usr/sbin` 中没有 `docker-init`。所以只读挂载的宿主机 `/usr` 遮住了 docker 挂载的 `/sbin/docker-init`。
- 修改之后的自检：调用 `_isolation_wrapper()`，没有选择任何方法，说明中有两种方法各自的原因（全文见报告）。所以修改后的脚本对 (e) 报告"没有在断网环境中验证"。
- `.venv-test/bin/python -m py_compile tests/support/check_suite.py` 成功；`git diff --check` 没有输出。
- **没有验证**：没有运行完整的 `check_suite.py`，所以修改后的脚本在 (a) 至 (d)、(f)、(g) 下的结果，以及 docker 方法中 pytest 的运行（`-w`、`-e` 变量名、junit 文件、容器检查、`docker kill`）都没有在本机运行过。
- 运行前后的检查（进程、8000 端口、显存、`.env`、`.env.example`、`llmfw-verify-` 容器）和删除的临时目录见报告第 6 项。运行后有一个不是本任务启动的 GPU 进程（见下面"需要用户决定的问题"第 2 条）。

#### 设计没有写明的实现决定

1. `_isolation_wrapper()` 需要工作目录、(e) 的副本和环境变量（docker 命令的挂载、`-w` 和 `-e` 需要它们），所以 (e) 的副本在选择方法之前创建。两种方法都不能用时，这个副本不被使用，随工作目录删除。
2. 探测之前创建 `<工作目录>/home`，`HOME` 指向它。
3. 探测容器和 pytest 容器使用同一个名称 `llmfw-verify-check-suite-<PID>`。`--rm` 的 `docker run` 在删除容器之后才返回，所以两次运行的名称不冲突。
4. `docker ps` 失败时脚本以异常结束（`check=True`，与 `copy_workspace` 相同），不把失败当作"没有容器"。`docker image inspect` 不检查退出码：退出码不为 0 是"镜像不存在"的正常结果，脚本把 stderr 写进原因。
5. 方法写在 (e) 的说明（`Run.description`）中，不写在 `note` 中：超时时 `run_pytest()` 会改写 `note`。
6. 探测失败时，stderr 中的换行换成空格，使报告中 (e) 的一行不换行。

#### 需要用户决定的问题

1. 公用 docker 设置中的 `--init`。可选的处理方式（详细的影响见报告第 6 项）：
   - 去掉 `--init`（建议）。诊断运行确认探测可以通过。预期不改变 (e) 的结果和 7.12 的检查，运行之前没有验证。
   - 保留 `--init`，改为分别挂载 `/usr` 下除 `sbin` 以外的目录。没有试过。
   - 不修改。本机的 (e) 仍报告"没有在断网环境中验证"。

   这个问题也影响任务 24.2（第 3 项）和任务 24.3（第 2 项的备用方法）：它们使用同一个公用设置。design.md 由任务 24.8 统一更新。
2. GPU 被另一个用户的进程占用。本任务结束时（23:12），nvidia-smi 报告已用 7056 MiB、空闲 8781 MiB（约 54%），计算进程 PID 3945521（`.venv/bin/python`，6868 MiB）属于另一个用户，23:06:14 启动，父进程是 `timeout 21600 .venv/bin/python -u scripts/ecare_translate_train.py --batch 24`（最长 6 小时）。本任务不使用 GPU，没有结束它。任务 24.4 至 24.7 要求空闲显存约 70% 以上，这个进程运行期间不满足。

#### 遗留问题

- `docs/test/unit-test-report.md` 没有更新：本任务没有新的条件检查结果。
- tasks.md 和 `tasks.meta.json` 只有协调者的状态更新，本任务没有修改它们。

#### 用户的决定

2026-11-01，用户选择"去掉 `--init`"（上面"需要用户决定的问题"第 1 条的第一种方式）。按这个决定：

- `tests/support/check_suite.py` 的 `_docker_run()` 去掉 `--init`，docstring 写明原因。
- design.md「未核实的内容」公用 docker 设置的命令去掉 `--init`，同一处加一句：用户在 2026-11-01 决定去掉它；`--init` 使 docker 把 init 程序挂载到容器的 `/sbin/docker-init`，`ubuntu:24.04` 中 `/sbin` 指向 `usr/sbin`，被只读挂载的宿主机 `/usr` 遮住，容器不能启动；所以命令本身（第 6 项中是 pytest）是容器中的第一个进程。这是本任务唯一修改 design.md 的地方。任务 24.2、24.3 按修改后的设置运行。

#### 第二次执行

改动：

- `tests/support/check_suite.py`：`_docker_run()` 的命令去掉 `"--init"`，docstring 增加一段原因。第一次执行的其他改动不变。
- `.kiro/specs/llm-execution-framework/design.md`：「未核实的内容」的公用 docker 设置（见"用户的决定"）。其他内容不变。
- `docs/test/verification-report.md` 第 6 项：状态改为完成；增加"用户的决定"和"第二次执行的结果"；"运行前后的检查"和"临时文件"增加第二次执行的记录；第一次执行的记录保留。
- `docs/test/unit-test-report.md`：条件检查的表、其他检查和结论换成本次的结果；增加 (e) 的方法和 docker 命令。

验证：

- 自检（23:24:44）：以一个 `mktemp -d` 目录调用 `_isolation_wrapper()`，选择 docker 方法（容器名 `llmfw-verify-check-suite-3954828`，说明为"镜像 ubuntu:24.04，容器 llmfw-verify-check-suite-3954828；探测容器只输出 lo 和 0"）。包装命令中没有 `--init`，50 个 `-e` 参数都只有变量名。用同一个 `_docker_run()` 单独运行探测命令：退出码 0，stdout 为 `lo`、`0`，stderr 为空。
- 完整运行 `.venv-test/bin/python tests/support/check_suite.py`（后台运行，日志在 `/tmp` 的 `mktemp -d` 目录中）：23:26:17 至 23:31:26，墙钟 309.17 秒，退出码 0，输出"全部检查通过。"。

  | 条件 | 退出码 | 通过/失败/错误/跳过 | 耗时（秒） | 结果与 (a) 相同 | 受保护文件不变 | 遗留进程 |
  |---|---|---|---|---|---|---|
  | (a) | 0 | 189/0/0/0 | 44.29 | — | 是 | 无 |
  | (b) | 0 | 189/0/0/0 | 44.04 | 是 | 是 | 无 |
  | (c) | 0 | 189/0/0/0 | 43.99 | 是 | 是 | 无 |
  | (d) | 0 | 189/0/0/0 | 43.90 | 是 | 是 | 无 |
  | (e) docker `--network none` | 0 | 189/0/0/0 | 43.39 | 是 | 是 | 无；容器：无 |
  | (f) | 1 | 189/1/0/0 | 44.15 | 不比较 | 是 | 无 |
  | (g) | 0 | 189/0/0/0 | 44.13 | 是 | 是 | 无 |

  (e) 的容器名是 `llmfw-verify-check-suite-3955772`（3955772 是 `check_suite.py` 的 PID）。(e) 运行时 `docker ps` 显示这个容器，(e) 结束后没有。`.venv-test` 中没有 `vllm` 和 `transformers`；项目根目录的 `.env`、`.env.example` 不变。
- 判定（任务 24.1）：(e) 与 (a) 至 (d) 相同（退出码 0、0 个跳过、43.39 秒少于 60 秒（包括启动容器的时间）、每个测试的结果与 (a) 相同）；`docker run` 返回后容器不存在；其他条件仍然通过。结果符合预期，不需要修改 `check_suite.py`、产品代码或测试。
- `.venv-test/bin/python -m py_compile tests/support/check_suite.py` 成功；`git diff --check` 没有输出。
- **没有验证**：`docker run` 超过 600 秒时运行 `docker kill <容器名>` 的分支（没有超时）；`docker ps` 本身失败的分支；`unshare -rn` 方法（本机仍不能用）。
- 运行前（23:23:39）和运行后（23:31:43）的检查：没有 `start.sh`、`llm_framework`、vLLM（包括 `EngineCore`）、`transformers serve`、`check_suite.py` 或 pytest 进程；8000 端口空闲；`.env`、`.env.example` 的 SHA-256 不变；没有名称以 `llmfw-verify-` 开头的容器；`ubuntu:24.04` 镜像保留。两次 nvidia-smi 都报告已用显存 7182 MiB、空闲 8655 MiB，计算进程是另一个用户的 PID 3945521（6994 MiB）。本任务不使用 GPU，没有结束这个进程。
- 临时文件：`/tmp/llmfw-verify-241-self2.vHJW0B`（自检，只有空目录 `copy-e`、`home`）和 `/tmp/llmfw-verify-241-run.ztMj9u`（完整运行的日志和状态文件）。两个目录都已删除，`ls` 确认不存在。`check_suite.py` 的工作目录由脚本自己删除。4 个容器都用 `--rm` 运行，结束后不存在。

需要用户决定的问题（第一次执行的第 2 条，仍然存在）：GPU 被另一个用户的进程（PID 3945521）占用。本次运行后空闲显存 8655 MiB，约占总显存 16303 MiB 的 53%。任务 24.4 至 24.7 要求约 70% 以上。

提交：逐个写出 7 个文件名运行 `git add`（`tests/support/check_suite.py`、design.md、`docs/test/verification-report.md`、`docs/test/unit-test-report.md`、本文件、tasks.md、`tasks.meta.json`），然后创建新的提交。tasks.md 和 `tasks.meta.json` 是协调者更新的当前内容，本任务没有修改它们。没有使用 `--amend`，没有跳过 hooks。本节与这些文件在同一个提交中，所以本节不记录这个提交的哈希和提交后的检查。

### 任务 24.2：第 3 项，`::` 双栈的 A 至 D 四种情况

状态：**完成，6 次运行的结果都符合预期。** 方法、命令、完整的对照表和输出见 `docs/test/verification-report.md` 第 3 项。

#### 改动

- `tests/manual/__init__.py`（新文件，空）：design.md 的公用规则，使第 4 项的 pytest 插件可以用模块名加载。
- `tests/manual/verify_dual_stack.py`（新文件）：宿主机部分在 `tempfile.mkdtemp()` 创建的临时目录中写 A、C 的 seccomp 配置，用 gcc 编译 B 的 LD_PRELOAD 库，每种情况用公用 docker 设置加这种情况的参数启动一个容器，把结果与 design.md 的预期逐项对照，最后删除临时目录。容器内部分（`--inner <情况> --work <临时目录>`）对每个 `HOST` 放一个 Complete_Copy，`HF_ENDPOINT` 指向已关闭的端口，运行 `tests/support/run_framework.py`（`BACKEND=fake`），输出退出码、输出、是否 Ready 和经 `127.0.0.1:<PORT>`、`[::1]:<PORT>` 的连接结果。退出码：0 全部符合预期，1 有不符合预期的结果，2 本机不能执行。
- `docs/test/verification-report.md` 第 3 项：本任务的结果。
- 没有修改 `service.py`、其他产品代码、requirements.md 和 design.md。

#### 验证

- 后台运行 `.venv-test/bin/python -u tests/manual/verify_dual_stack.py`（日志在 `/tmp` 的 `mktemp -d` 目录中）：2026-11-01 23:52:54 至 23:52:59，退出码 0，输出"全部符合预期。"。4 次 `docker run` 的退出码都是 0；每次返回后容器都不存在。

  | 情况 | `HOST` | 退出码 | Ready | 经 `127.0.0.1:<PORT>` | 经 `[::1]:<PORT>` | 与预期 |
  |---|---|---|---|---|---|---|
  | A | `::` | 1 | 否 | 拒绝连接 | 拒绝连接 | 符合：原因 `Operation not permitted`，没有"下载计划"行 |
  | B | `::` | 1 | 否 | 拒绝连接 | 拒绝连接 | 符合：原因 "`::` 不能同时接受 IPv4 连接"，没有"下载计划"行 |
  | C | `::` | 1 | 否 | 拒绝连接 | `EAFNOSUPPORT` | 符合：原因 `Address family not supported by protocol`，有 `HOST`、`PORT` |
  | C | `::1` | 1 | 否 | 拒绝连接 | `EAFNOSUPPORT` | 符合：同上 |
  | D | `::1` | 1 | 否 | 拒绝连接 | `EADDRNOTAVAIL` | 符合：原因 `Cannot assign requested address` |
  | D | `::` | 0 | 是（`http://[::]:51775/v1`） | HTTP 200，Fake_Backend 的固定回复 | `EADDRNOTAVAIL` | 符合：进入 Ready，IPv4 请求得到回复，SIGTERM 后退出码 0 |

  失败的 5 次运行都没有 traceback，也没有"下载计划"行、2.10 的警告或 Fake_Backend 的输出。C 的结果说明任务 23.3 的修复在真实进程中生效。
- 本机不能验证的 3 种情况（design.md）：其他操作系统；用 `ipv6.disable=1` 启动的真实内核（C 只模拟同一个 errno）；`setsockopt` 成功但不起作用的真实系统（B 只是模拟）。
- `.venv-test/bin/pytest --co -q`：收集 189 个测试（2 个 integration 测试被取消选择），没有收集 `tests/manual` 中的文件。没有运行完整的 `.venv-test/bin/pytest`：本任务没有修改产品代码和测试。
- 运行前（23:44:52）和运行后（23:54:09）的检查：没有 `start.sh`、`llm_framework`、vLLM（包括 `EngineCore`）、`transformers serve`、`check_suite.py`、pytest、`run_framework.py`、Fake_Backend 或本脚本的进程；8000 端口空闲；`.env`、`.env.example` 的 SHA-256 不变；没有名称以 `llmfw-verify-` 开头的容器；`ubuntu:24.04` 镜像保留。显存：运行前已用 7182 MiB、空闲 8655 MiB（另一个用户的 PID 3945521，6994 MiB）；运行后已用 6420 MiB、空闲 9417 MiB（用户 `zhoujifeng` 的 PID 3974558，23:48:24 启动，6232 MiB；PID 3945521 已不存在）。这两个进程都不是本任务启动的，本任务没有操作它们，也不使用 GPU。
- 临时文件：`/tmp/llmfw-verify-dual-stack-_e5p6gax`（seccomp 配置、LD_PRELOAD 库的源文件和库、`home/`、6 次运行的 Complete_Copy，共 22 个文件）由脚本删除；`/tmp/llmfw-verify-242-run.dvAQJI`（日志和状态文件）在结果写进报告之后删除。`ls` 确认两个目录都不存在。4 个容器都用 `--rm` 运行，结束后不存在。

#### 设计没有写明的实现决定

1. 每种情况一个容器，容器内部分按 tasks.md 的顺序运行这种情况的全部 `HOST`。容器名都是 `llmfw-verify-dual-stack-<PID>`，依次运行。
2. B 只用公用 docker 设置，没有网络参数（design.md 没有为 B 规定网络参数），所以容器在 docker 默认的 bridge 网络中。`LD_PRELOAD` 只设置在 Framework 进程的环境中，所以容器内部分自己的连接检查不受影响。
3. 连接检查：每个地址发送一个 `POST /v1/chat/completions`（超时 5 秒）。进入 Ready 时在 SIGTERM 之前检查；Framework 先退出时在它退出之后检查。
4. 失败的每次运行都检查完整的 4.7 错误信息（有 `HOST`、`PORT` 和表中的原因）。design.md 只为 A 写出了完整的一行，B、C 和 D 的 `::1` 用同样的格式。"没有下载计划行"只按 design.md 对 A、B 判定，其他运行作为数据输出。
5. `PORT` 和已关闭的端口：同时绑定两个 `("127.0.0.1", 0)`，所以两者不同。容器有自己的网络命名空间，这些端口不影响宿主机的 8000 端口。
6. 等待上限（design.md 没有规定）：等待 Ready 或退出 20 秒，SIGTERM 后等待退出 20 秒，每个容器 120 秒；容器超时时运行 `docker kill <容器名>`。
7. 临时目录用 `tempfile.mkdtemp()` 创建（与 `mktemp -d` 相同，`check_suite.py` 也这样做）。seccomp 配置中的数值用 Python 的常量（`socket.IPPROTO_IPV6`、`socket.IPV6_V6ONLY`、`socket.AF_INET6`、`errno.EPERM`、`errno.EAFNOSUPPORT`），在 Linux x86_64 上等于 design.md 中的 41、26、10、1、97。
8. 容器内部分另外输出网络接口和 `all`、`default`、`lo` 的 `disable_ipv6`，用来确认每种模拟是否生效。结果：A、C 只用 `--network none` 时 `lo` 上的 IPv6 是打开的；D 中三个值都是 1。

#### 遗留问题

- 本项没有需要用户决定的问题。
- GPU 仍被另一个用户的进程占用：运行后空闲显存 9417 MiB，约占总显存 16303 MiB 的 58%。任务 24.4 至 24.7 要求约 70% 以上。

提交：逐个写出 6 个文件名运行 `git add`（`tests/manual/__init__.py`、`tests/manual/verify_dual_stack.py`、`docs/test/verification-report.md`、本文件、tasks.md、`tasks.meta.json`），然后创建新的提交。tasks.md 和 `tasks.meta.json` 是协调者更新的当前内容，本任务没有修改它们。没有使用 `--amend`，没有跳过 hooks。本节与这些文件在同一个提交中，所以本节不记录这个提交的哈希和提交后的检查。

## 停止 Framework

`stop.sh` 从任意终端停止本项目由当前用户启动的 Framework。它使用 pidfd 发送 SIGTERM 并等待退出。普通终端挂断时，Framework 也会清理后端进程树。

`.venv-test/bin/python -m pytest -q` 通过 222 项测试。模拟后端验证了跨会话停止、项目目录隔离、后端进程树退出和端口释放。两个真实模型集成测试未运行。

`stop.sh` 现在调用 `python3 -m llm_framework stop`。Framework 先处理正常关闭，再按用户、工作目录和真实可执行文件检查遗留的 `llama-server`。真实进程 PID `3493188` 的停服验证确认端口 `41369` 释放，GPU 空闲显存为 15,657 MiB。最终入口通过 223 项默认测试，两个真实模型集成测试未运行。
