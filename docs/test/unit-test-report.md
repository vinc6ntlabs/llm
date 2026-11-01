# 单元测试报告（Test_Suite）

spec：`.kiro/specs/llm-execution-framework/`。本报告记录测试覆盖（需求 7.6）和测试套件条件检查（需求 7.2、7.3、7.10、7.11、7.12）的结果。任务 18.2、18.3 在 2026-10-31 写了第一版。本版的结果来自 tasks.md 任务 23.6（2026-11-01）。

## 测试覆盖（需求 7.6）

检查方法：`tests/test_meta.py` 从 `requirements.md` 读取需求 1 至 5 和需求 8 的全部验收标准编号，用 `ast` 读取 `tests/test_*.py` 中全部测试函数的 docstring。编号只从 docstring 开头的「验证 需求号.条号、…：」读取（例如「验证 3.4、3.5：」），这一部分只能有编号和「、」。检查有两项：

- 每个测试函数的 docstring 都以这一部分开头。
- 全部测试的这些编号的并集包含每一条验收标准。

只从开头读取编号的原因（任务 23.2）：两段式的版本号（例如 Python 3.14）与 `需求号.条号` 的写法相同，只看数字不能区分它们。以前的方法从整个 docstring 读取编号，`tests/test_start_script.py` 中的 Python 版本范围"3.11 至 3.14"使 3.14 在还没有测试时就被当作已覆盖。

结果：

- 需求 1 至 5 和需求 8 共 80 条验收标准：需求 1 有 19 条，需求 2 有 15 条，需求 3 有 14 条，需求 4 有 15 条，需求 5 有 10 条，需求 8 有 7 条。
- 17 个测试文件中有 131 个测试函数。参数化后 pytest 收集 191 个测试：不带参数的 `pytest` 运行其中 189 个；`tests/test_integration.py` 的 2 个带 `integration` 标记，不运行（7.8）。每个函数的 docstring 都以「验证 …：」开头。
- 没有缺少的编号。79 条由单元测试覆盖。只有 1.5 只由 Integration_Test 覆盖（`tests/test_integration.py::test_default_model_requirements`）：它要查询 Hugging Face Hub 上默认模型的元数据，需要 `127.0.0.1` 以外的网络（7.6 允许）。
- 变异检查（任务 23.2，在仓库副本中进行）：
  - 从两个 3.14 测试的 docstring 开头去掉 3.14：以前的 `test_meta.py` 仍通过（误判）；现在的 `test_meta.py` 失败，信息为"以下验收标准没有出现在任何测试 docstring 开头的「验证 …：」中：3.14"。
  - 把一个测试的开头改为"验证 5.4、5.7（Python 3.11 至 3.14）："：现在的 `test_meta.py` 失败，并列出这个测试。
- docstring 中的理由（AGENTS.md 第 9 节）：任务 18.2 逐个阅读了当时的 120 个 docstring，每个都说明了被测行为为什么重要。任务 23 增加和修改的测试的理由记录在 `docs/plan/progress.md` 的任务 23.1 至 23.5 中。任务 23.6 没有再次逐个阅读全部 131 个 docstring。

## 测试套件条件检查（需求 7.2、7.3、7.10、7.11、7.12）

脚本：`tests/support/check_suite.py`（任务 18.3 创建，任务 23.4 增加条件 (g)）。运行命令（项目根目录）：

```bash
.venv-test/bin/python tests/support/check_suite.py
```

脚本先调用 `set_child_subreaper()`。每个条件使用一个新的工作区副本：复制 `git ls-files -co --exclude-standard` 列出的文件（保留可执行位），在副本中运行 `git init` 和 `git add -A`，再用 `.venv-test` 的 Python 运行不带参数的 `pytest --junitxml=<文件>`。每个条件只改变一项：基础环境变量是运行脚本时的环境变量去掉 8 个 Config_Item。

任务 23.6 的结果（脚本在后台运行，日志写到仓库之外）：

| 条件 | 退出码 | 通过/失败/错误/跳过 | 耗时（秒） | 结果与 (a) 相同 | `.env`、`.env.example`、哨兵文件不变 | pytest 退出后的遗留进程 |
|---|---|---|---|---|---|---|
| (a) 没有 `.env` | 0 | 189/0/0/0 | 45.59 | — | 是 | 无 |
| (b) `.env` 含无效行、错误的值和不是 UTF-8 的字节 | 0 | 189/0/0/0 | 44.76 | 是 | 是 | 无 |
| (c) 环境变量为 8 个 Config_Item 设置任意值，`HF_HOME` 指向放有哨兵文件的目录 | 0 | 189/0/0/0 | 45.30 | 是 | 是 | 无 |
| (d) 本脚本占用 `127.0.0.1:8000` | 0 | 189/0/0/0 | 45.80 | 是 | 是 | 无 |
| (e) `unshare -rn`（只有回环接口的网络命名空间） | 没有运行 | — | — | — | — | — |
| (f) 临时测试启动长时间运行的子进程后失败 | 1 | 189/1/0/0 | 45.30 | 不比较 | 是 | 无 |
| (g) 7.10 列出的 8 个代理变量都为 `http://127.0.0.1:51641`（本脚本绑定这个端口，不调用 `listen()`） | 0 | 189/0/0/0 | 44.96 | 是 | 是 | 无 |

其他检查：

- `.venv-test` 中找不到 `vllm` 和 `transformers`（7.2）：是。
- 项目根目录的 `.env`、`.env.example` 不变（7.11）：是。
- 脚本退出码：0（"全部检查通过。"）。脚本总耗时 272.12 秒（墙钟）。
- 脚本结束后没有遗留进程，`/tmp` 中没有 `llm-framework-check-suite-*` 和 `llm-framework-test-hf-home-*` 目录。

结论：

- 7.2：(a) 至 (d) 和 (g) 的退出码都是 0，跳过数都是 0。**没有在断网环境中验证**：本机不允许无特权的用户命名空间（`/proc/sys/kernel/apparmor_restrict_unprivileged_userns` 为 1），`unshare -rn true` 的退出码为 1，输出 `unshare: write failed /proc/self/uid_map: Operation not permitted`。所以 (e) 没有运行。任务 24.1 按 design.md「未核实的内容」第 6 项增加 docker `--network none` 的方法。Test_Suite 的网络守卫（`tests/conftest.py`）在每个测试中拒绝回环地址以外的连接，这是测试进程内的检查；子进程中的连接不经过这个守卫。
- 7.3：每次运行都少于 60 秒（最长 45.80 秒）。
- 7.10：(b)、(c)、(d)、(g) 中每个测试的结果都与 (a) 相同。(g) 检查代理变量。任务 23.4 修复之前，在同样设置了 8 个代理变量的环境中直接运行 `pytest`，有 31 个测试失败（`docs/plan/progress.md` 任务 23.4"修复前的证据"）。
- 7.11：每个条件下副本中的 `.env`、`.env.example` 都不变；(c) 中哨兵目录的全部文件不变。
- 7.12：每次 pytest 退出后，脚本都没有存活的后代进程。(f) 中 conftest 的会话结束钩子发现并结束了临时测试留下的子进程（脚本检查 pytest 输出中有"测试会话结束时仍有后代进程在运行"）。

(e) 的命令没有在本机运行过：系统允许时，脚本运行 `unshare -rn sh -c 'ip link set lo up && exec setpriv --inh-caps=-all --bounding-set=-all -- "$@"' sh <pytest 命令>`。新的网络命名空间中 `lo` 默认关闭，所以先打开它。`-r` 使进程在命名空间中是 root，`setpriv` 去掉全部 capability，使只读目录的权限检查与普通用户相同（2.12、8.7 的测试依赖这一点）。

脚本的自检（任务 18.3）：用一个会跳过一个测试、并留下一个后台子进程的临时项目运行 `run_pytest` 和 `report`，脚本报告"跳过了 1 个测试（7.2）"和"pytest 退出后仍有后代进程"，以退出码 1 结束，并结束了遗留的进程。

## 任务 23.6 的完整运行

`.venv-test/bin/pytest`（不带参数，项目根目录）：189 个通过，0 个失败，0 个跳过，2 个 deselected（`tests/test_integration.py` 的两个测试），pytest 报告 43.95 秒，墙钟 44.22 秒，退出码 0（7.2、7.3）。运行后没有遗留进程，`/tmp` 中没有 `llm-framework-test-hf-home-*` 目录。项目根目录有 `.env` 和 `.env.example`（两者内容相同），运行前后两者的 SHA-256 不变（7.11）。
