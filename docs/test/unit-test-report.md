# 单元测试报告（Test_Suite）

spec：`.kiro/specs/llm-execution-framework/`。本报告记录 tasks.md 任务 18.2（测试覆盖）和任务 18.3（测试套件条件检查）的结果。日期：2026-10-31。

## 测试覆盖（任务 18.1、18.2，需求 7.6）

检查方法：`tests/test_meta.py` 从 `requirements.md` 读取需求 1 至 5 和需求 8 的全部验收标准编号，用 `ast` 读取 `tests/test_*.py` 中全部测试函数的 docstring。它检查每个测试函数都写出至少一个 `需求号.条号` 编号，并且全部编号的并集包含每一条验收标准。

结果：

- 需求 1 至 5 和需求 8 共 79 条验收标准：需求 1 有 19 条，需求 2 有 15 条，需求 3 有 13 条，需求 4 有 15 条，需求 5 有 10 条，需求 8 有 7 条。
- 120 个测试函数（参数化后 pytest 收集 166 个测试）。每个函数都有 docstring，并写出至少一个编号。
- 78 条由单元测试覆盖。只有 1.5 没有单元测试：它要查询 Hugging Face Hub 上默认模型的元数据，需要 `127.0.0.1` 以外的网络。`test_meta.py` 把它列在 `INTEGRATION_ONLY` 中，由任务 20.1 的 `tests/test_integration.py`（`test_default_model_requirements`）覆盖。
- 任务 18.2 没有发现缺少的编号，所以没有补写测试。
- 逐个阅读了 120 个 docstring：每个都说明了被测行为为什么重要（AGENTS.md 第 9 节），没有需要补写的说明。
- 变异检查：在测试文件的副本中删除全部 `3.11`、加入一个没有 docstring 的测试函数，`test_meta.py` 分别报告"以下测试的 docstring 没有写出验收标准编号"和"以下验收标准没有出现在任何测试的 docstring 中：3.11"。

已知限制：编号只按文字匹配。`test_start_script.py` 中 Python 版本"3.11"也会被当作编号 3.11。3.11 另有 `test_registry.py` 的测试，所以这不影响本次结果。

## 测试套件条件检查（任务 18.3，需求 7.2、7.3、7.10、7.11、7.12）

脚本：`tests/support/check_suite.py`。运行命令（项目根目录）：

```bash
.venv-test/bin/python tests/support/check_suite.py
```

脚本先调用 `set_child_subreaper()`。每个条件使用一个新的工作区副本：复制 `git ls-files -co --exclude-standard` 列出的文件（保留可执行位），在副本中运行 `git init` 和 `git add -A`，再用 `.venv-test` 的 Python 运行不带参数的 `pytest --junitxml=<文件>`。每个条件只改变一项：基础环境变量是运行脚本时的环境变量去掉 8 个 Config_Item。

| 条件 | 退出码 | 通过/失败/错误/跳过 | 耗时（秒） | 结果与 (a) 相同 | `.env`、`.env.example`、哨兵文件不变 | pytest 退出后的遗留进程 |
|---|---|---|---|---|---|---|
| (a) 没有 `.env` | 0 | 166/0/0/0 | 44.90 | — | 是 | 无 |
| (b) `.env` 含无效行、错误的值和不是 UTF-8 的字节 | 0 | 166/0/0/0 | 45.85 | 是 | 是 | 无 |
| (c) 环境变量为 8 个 Config_Item 设置任意值，`HF_HOME` 指向放有哨兵文件的目录 | 0 | 166/0/0/0 | 43.63 | 是 | 是 | 无 |
| (d) 本脚本占用 `127.0.0.1:8000` | 0 | 166/0/0/0 | 42.85 | 是 | 是 | 无 |
| (e) `unshare -rn`（只有回环接口的网络命名空间） | 没有运行 | — | — | — | — | — |
| (f) 临时测试启动长时间运行的子进程后失败 | 1 | 166/1/0/0 | 42.89 | 不比较 | 是 | 无 |

其他检查：

- `.venv-test` 中找不到 `vllm` 和 `transformers`（7.2）：是。
- 项目根目录的 `.env`、`.env.example` 不变（7.11）：是。
- 脚本退出码：0（"全部检查通过"）。脚本总耗时 220.43 秒。

结论：

- 7.2：(a) 至 (d) 的退出码都是 0，跳过数都是 0。**没有在断网环境中验证**：本机不允许无特权的用户命名空间（`kernel.apparmor_restrict_unprivileged_userns = 1`），`unshare -rn true` 失败，输出 `unshare: write failed /proc/self/uid_map: Operation not permitted`。所以 (e) 没有运行。Test_Suite 的网络守卫（`tests/conftest.py`）在每个测试中拒绝回环地址以外的连接，这是测试进程内的检查；子进程中的连接不经过这个守卫。
- 7.3：每次运行都少于 60 秒（最长 45.85 秒）。
- 7.10：(b)、(c)、(d) 中每个测试的结果都与 (a) 相同。
- 7.11：每个条件下副本中的 `.env`、`.env.example` 都不变；(c) 中哨兵目录的全部文件不变。
- 7.12：每次 pytest 退出后，脚本都没有存活的后代进程。(f) 中 conftest 的会话结束钩子发现并结束了临时测试留下的子进程（脚本检查 pytest 输出中有"测试会话结束时仍有后代进程在运行"）。

(e) 的命令没有在本机运行过：系统允许时，脚本运行 `unshare -rn sh -c 'ip link set lo up && exec setpriv --inh-caps=-all --bounding-set=-all -- "$@"' sh <pytest 命令>`。新的网络命名空间中 `lo` 默认关闭，所以先打开它。`-r` 使进程在命名空间中是 root，`setpriv` 去掉全部 capability，使只读目录的权限检查与普通用户相同（2.12、8.7 的测试依赖这一点）。

脚本的自检：用一个会跳过一个测试、并留下一个后台子进程的临时项目运行 `run_pytest` 和 `report`，脚本报告"跳过了 1 个测试（7.2）"和"pytest 退出后仍有后代进程"，以退出码 1 结束，并结束了遗留的进程。

## 检查点 19 的完整运行

`.venv-test/bin/pytest`（不带参数，项目根目录）：166 个通过，0 个失败，0 个跳过，pytest 报告 41.43 秒，墙钟 41.69 秒。运行前后项目根目录都没有 `.env` 和 `.venv/`，运行后没有遗留进程。
