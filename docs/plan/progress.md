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
