# "未核实的内容"验证报告

spec：`.kiro/specs/llm-execution-framework/`。

## 目的

design.md「未核实的内容」列出 7 项还没有在本机验证的行为，并写明了每一项的验证方法。tasks.md 任务 24.1 至 24.7 每个任务验证一项，把方法、实际结果和与预期的对照写进本报告的对应一节。任务 24.8 写结论，并把结果摘要写进 design.md。

规则（tasks.md「验证任务的公共要求」）：

- "不符合预期"的结果也是有效的结果。报告记录事实，不为此修改产品代码、requirements.md 或 design.md，由用户决定处理方式。
- 验证方法在本机不能执行时，报告记录原因，任务停下来，由用户决定。
- 验证脚本保存在 `tests/manual/`，文件名不以 `test_` 开头，所以 pytest 不收集它们。第 6 项修改 `tests/support/check_suite.py`。
- 每项开始前和结束后检查进程、8000 端口、显存、`.env` 和 `.env.example`；使用 docker 的任务另外确认没有名称以 `llmfw-verify-` 开头的容器。

## 本机环境

任务 24.1 在 2026-11-01 记录。

| 项目 | 值 |
|---|---|
| 操作系统 | Ubuntu 24.04.5 LTS，x86_64 |
| 内核 | Linux 7.0.0-38-generic（`#38~24.04.4-Ubuntu SMP PREEMPT_DYNAMIC`） |
| GPU | NVIDIA GeForce RTX 5070 Ti，计算能力 12.0，显存 16303 MiB |
| 驱动 | 580.178.04（nvidia-smi 报告 CUDA 13.0） |
| docker | 29.9.1（客户端和服务端），API 1.56；存储驱动 overlayfs；cgroup v2（systemd）；安全选项 apparmor、seccomp（builtin）、cgroupns |
| vLLM | 0.32.0（`.venv` 中的包元数据；torch 2.13.0） |
| Python | 3.12.3（`/usr/bin/python3.12`，`.venv-test/bin/python` 指向它） |
| 用户 | uid 1001，gid 1001，属于 `docker` 组；没有免密码的 sudo |
| 用户命名空间 | `/proc/sys/kernel/apparmor_restrict_unprivileged_userns` 为 1，`unshare -rn true` 的退出码为 1 |

### docker 镜像 `ubuntu:24.04`

- 拉取之前本机没有这个镜像（`docker image inspect ubuntu:24.04` 输出 `No such image`）。
- 任务 24.1 在 22:59:18 至 22:59:52 运行 `docker pull ubuntu:24.04`，退出码 0。
- 镜像 ID：`sha256:fe81560990fae86dc4743202b2cb4d3df98d0bcf949173cecef15ce1127ef852`（短 ID `fe81560990fa`，与 RepoDigest 相同）。创建时间 2026-10-25T14:17:47Z，架构 amd64。
- 大小：`docker image ls` 的 DISK USAGE 为 119MB，CONTENT SIZE 为 31.7MB；`docker image inspect` 的 `Size` 为 117,404,008 字节。
- 镜像保留，供第 3、6 项和第 2 项的备用方法使用。

## 第 1 项：Backend 运行期间访问的网络地址（3.4、3.14）

任务 24.4 填写。

## 第 2 项：`hf_xet` 传输层出错时的异常类型（2.10 至 2.12）

任务 24.3 填写。

## 第 3 项：`::` 双栈在不能双栈或没有 IPv6 的环境中的行为（4.7、4.15）

任务 24.2，2026-11-01。

### 状态

**完成，6 次运行的结果都符合预期。** 4 种情况的 6 个 `HOST` 都在 docker 容器中用真实的 Framework 进程（`tests/support/run_framework.py`，Fake_Backend）运行。A、B、C 和 D 的 `::1` 在下载之前以 1 退出，stderr 有 4.7 的错误信息（有 `HOST`、`PORT` 和预期的原因），没有 traceback，也没有"下载计划"行。D 的 `::` 进入 Ready，经 `127.0.0.1:<PORT>` 的请求得到 Fake_Backend 的回复，SIGTERM 后以 0 退出。脚本的退出码为 0，输出"全部符合预期。"。

### 方法

脚本：`tests/manual/verify_dual_stack.py`（同一目录中另有空文件 `tests/manual/__init__.py`）。在仓库根目录后台运行 `.venv-test/bin/python -u tests/manual/verify_dual_stack.py`，日志写到 `/tmp` 中用 `mktemp -d` 创建的目录。

1. 宿主机部分用 `tempfile.mkdtemp()` 创建临时目录 `<T>`（本次为 `/tmp/llmfw-verify-dual-stack-_e5p6gax`），在其中写以下文件：
   - `seccomp-A.json`：`defaultAction` 为 `SCMP_ACT_ALLOW`。`setsockopt` 的第 2 个参数（index 1）为 41（`IPPROTO_IPV6`）并且第 3 个参数（index 2）为 26（`IPV6_V6ONLY`）时，动作为 `SCMP_ACT_ERRNO`，`errnoRet` 为 1（`EPERM`）。
   - `seccomp-C.json`：`defaultAction` 为 `SCMP_ACT_ALLOW`。`socket` 的第 1 个参数（index 0）为 10（`AF_INET6`）时，动作为 `SCMP_ACT_ERRNO`，`errnoRet` 为 97（`EAFNOSUPPORT`）。
   - `v6only_readback.c` 和用 `gcc -shared -fPIC -Wall` 编译的 `v6only_readback.so`（gcc 13.3.0，退出码 0，没有输出）。库中的 `getsockopt` 先用 `dlsym(RTLD_NEXT, "getsockopt")` 调用真实的函数。真实的函数成功、`level` 为 `IPPROTO_IPV6` 并且 `optname` 为 `IPV6_V6ONLY` 时，库把读回的值改为 1。库不改变 `setsockopt`，所以设置本身成功。
   - 空目录 `home`（容器的 `HOME`）。
2. 每种情况启动一个容器，依次运行。容器名都是 `llmfw-verify-dual-stack-3976702`（3976702 是脚本的 PID）。`--rm` 的 `docker run` 在删除容器之后才返回，所以名称不冲突。命令是公用 docker 设置（没有 `--init`）加这种情况的参数：

   ```
   docker run --rm --name llmfw-verify-dual-stack-<PID> --user 1001:1001
     -v /usr:/usr:ro -v <仓库>:<仓库>:ro -v <T>:<T> -e HOME=<T>/home
     <这种情况的参数> ubuntu:24.04
     <仓库>/.venv-test/bin/python <仓库>/tests/manual/verify_dual_stack.py --inner <情况> --work <T>
   ```

   | 情况 | 这种情况的参数 | `HOST`（运行顺序） |
   |---|---|---|
   | A | `--network none --security-opt seccomp=<T>/seccomp-A.json` | `::` |
   | B | 没有参数。design.md 没有为 B 规定网络参数，所以容器在 docker 默认的 bridge 网络中。容器内部分只为 Framework 进程设置 `LD_PRELOAD=<T>/v6only_readback.so` | `::` |
   | C | `--network none --security-opt seccomp=<T>/seccomp-C.json` | `::`、`::1` |
   | D | `--network none --sysctl net.ipv6.conf.all.disable_ipv6=1 --sysctl net.ipv6.conf.default.disable_ipv6=1 --sysctl net.ipv6.conf.lo.disable_ipv6=1` | `::1`、`::` |

3. 容器内部分（`--inner <情况>`）对每个 `HOST` 做以下步骤：
   - 在 `<T>/<情况>-<序号>/hf` 中放一个 Complete_Copy。内容与 `tests/test_framework_e2e.py` 相同：`MODEL_ID` 为 `Org/Tiny-Model`，版本为 40 个 `a`，文件为 `config.json` 和 `model.safetensors`，记录用 `write_complete_copy` 写。
   - 同时绑定两个 `("127.0.0.1", 0)`，得到 `PORT` 和一个已关闭的端口，`HF_ENDPOINT` 为 `http://127.0.0.1:<已关闭的端口>`。容器有自己的网络命名空间，所以这些端口不影响宿主机的 8000 端口。
   - Framework 进程的环境变量只有 `PATH`、`HOME` 和 8 个 Config_Item（`HF_TOKEN` 为空，`BACKEND=fake`，`BACKEND_ARGS` 为空）；Env_File 不存在。
   - 运行 `run_framework.py`，逐行读取 stdout 和 stderr，最多等待 20 秒。进入 Ready（stdout 有 `Service 已就绪` 行）时，经 `127.0.0.1:<PORT>` 和 `[::1]:<PORT>` 各发送一个 `POST /v1/chat/completions`（超时 5 秒），然后发送 SIGTERM。Framework 先退出时，在它退出之后连接这两个地址。
   - 输出退出码、stdout、stderr、Ready 行中的 API_Base_URL 和连接结果，另外输出容器的网络接口（`/sys/class/net`）和 `all`、`default`、`lo` 的 `disable_ipv6`。
4. 宿主机部分把结果与 design.md 表中的预期逐项对照。失败的运行检查 stderr 有完整的 4.7 错误信息 `[llm-framework] 无法监听：HOST=<HOST>，PORT=<PORT>（原因：<原因>）。`：design.md 为 A 写出了这一行；B、C 和 D 的 `::1` 用同样的格式和表中的原因。每次 `docker run` 返回后，脚本检查 `docker ps -aq --filter name=<容器名>` 为空。最后删除 `<T>`。

### 结果

运行时间：2026-11-01 23:52:54 至 23:52:59（约 5 秒），脚本的退出码为 0。4 次 `docker run` 的退出码都是 0，stderr 都为空；每次返回后容器都不存在。

容器的网络环境（容器内部分读取）：

| 情况 | 网络接口 | `disable_ipv6`（all、default、lo） |
|---|---|---|
| A | `lo` | 0、0、0 |
| B | `eth0`、`lo` | 0、0、0 |
| C | `lo` | 0、0、0 |
| D | `lo` | 1、1、1 |

实际结果与预期的对照：

| 情况 | `HOST` | `PORT` | 预期（design.md） | 实际结果 | 对照 |
|---|---|---|---|---|---|
| A | `::` | 35995 | 退出码 1；`[llm-framework] 无法监听：HOST=::，PORT=<PORT>（原因：Operation not permitted）。`；没有"下载计划"行 | 退出码 1；stderr 只有一行 `[llm-framework] 无法监听：HOST=::，PORT=35995（原因：Operation not permitted）。`；没有"下载计划"行 | 符合 |
| B | `::` | 60443 | 退出码 1；原因为 "`::` 不能同时接受 IPv4 连接"；没有"下载计划"行 | 退出码 1；stderr 只有一行 ``[llm-framework] 无法监听：HOST=::，PORT=60443（原因：`::` 不能同时接受 IPv4 连接）。``；没有"下载计划"行 | 符合 |
| C | `::` | 58497 | 退出码 1；原因为 `Address family not supported by protocol`；有 `HOST`、`PORT` | 退出码 1；stderr 只有一行 `[llm-framework] 无法监听：HOST=::，PORT=58497（原因：Address family not supported by protocol）。` | 符合 |
| C | `::1` | 40217 | 退出码 1；原因为 `Address family not supported by protocol`；有 `HOST`、`PORT` | 退出码 1；stderr 只有一行 `[llm-framework] 无法监听：HOST=::1，PORT=40217（原因：Address family not supported by protocol）。` | 符合 |
| D | `::1` | 36469 | 退出码 1；原因为 `Cannot assign requested address` | 退出码 1；stderr 只有一行 `[llm-framework] 无法监听：HOST=::1，PORT=36469（原因：Cannot assign requested address）。` | 符合 |
| D | `::` | 51775 | 进入 Ready；经 `127.0.0.1:<PORT>` 的请求得到回复（4.15 的 IPv4 部分）；SIGTERM 后退出码 0 | 进入 Ready，API_Base_URL 为 `http://[::]:51775/v1`；经 `127.0.0.1:51775` 的请求得到 HTTP 200 和 Fake_Backend 的固定回复 `fake-backend-reply`；SIGTERM 后退出码 0 | 符合 |

连接结果（记录数据，design.md 只对 D 的 `::` 经 `127.0.0.1` 的结果规定了预期）：

| 情况 | `HOST` | 连接的时刻 | 经 `127.0.0.1:<PORT>` | 经 `[::1]:<PORT>` |
|---|---|---|---|---|
| A | `::` | Framework 退出之后 | `ConnectionRefusedError: [Errno 111] Connection refused` | `ConnectionRefusedError: [Errno 111] Connection refused` |
| B | `::` | Framework 退出之后 | `ConnectionRefusedError: [Errno 111] Connection refused` | `ConnectionRefusedError: [Errno 111] Connection refused` |
| C | `::` | Framework 退出之后 | `ConnectionRefusedError: [Errno 111] Connection refused` | `OSError: [Errno 97] Address family not supported by protocol` |
| C | `::1` | Framework 退出之后 | `ConnectionRefusedError: [Errno 111] Connection refused` | `OSError: [Errno 97] Address family not supported by protocol` |
| D | `::1` | Framework 退出之后 | `ConnectionRefusedError: [Errno 111] Connection refused` | `OSError: [Errno 99] Cannot assign requested address` |
| D | `::` | Ready 之后、SIGTERM 之前 | `HTTP 200：fake-backend-reply` | `OSError: [Errno 99] Cannot assign requested address` |

其他观察：

- A、B、C 和 D 的 `::1`：stdout 只有生效配置（标题行和 8 行 `KEY=VALUE`），stderr 只有上表中的一行。输出中没有"下载计划"行、2.10 的警告或 Fake_Backend 的输出，所以失败发生在第 7 步下载之前（4.7）。
- 6 次运行的输出中都没有 `Traceback`。C 的结果说明任务 23.3 的修复在真实的 Framework 进程中生效：`socket(AF_INET6)` 失败时输出 4.7 的错误信息，不输出 traceback。
- C 中，容器内部分自己连接 `[::1]` 时也得到 `EAFNOSUPPORT`，说明 seccomp 配置对容器中的全部进程生效。
- A、C 只用 `--network none`、没有 `--sysctl` 时，`lo` 上的 IPv6 是打开的（`disable_ipv6` 都为 0），与第 6 项的探测结果一致。所以 A、B 中经 `[::1]` 的连接得到 `ECONNREFUSED`（没有进程监听）。D 中 `lo` 上没有 IPv6 地址，经 `[::1]` 的连接得到 `EADDRNOTAVAIL`。

D 的 `::` 的完整输出（脚本输出的原文）：

```
stdout：
  [llm-framework] 生效配置：
  HF_TOKEN=
  HF_ENDPOINT=http://127.0.0.1:55935
  HF_HOME=/tmp/llmfw-verify-dual-stack-_e5p6gax/D-1/hf
  MODEL_ID=Org/Tiny-Model
  BACKEND=fake
  BACKEND_ARGS=
  HOST=::
  PORT=51775
  2026-11-01T15:52:57 fake-backend stdout: listening on 127.0.0.1:56589
  [llm-framework] Service 已就绪：API_Base_URL=http://[::]:51775/v1，模型名称=Org/Tiny-Model
  [llm-framework] 收到 SIGTERM，正在停止 Backend_Process。
stderr：
  [llm-framework] 警告：无法连接 HF_Hub：http://127.0.0.1:55935。使用 Model_Cache 中已有的副本（版本 aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa）：/tmp/llmfw-verify-dual-stack-_e5p6gax/D-1/hf/hub/models--Org--Tiny-Model/snapshots/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
  2026-11-01T15:52:57 fake-backend stderr: model_dir=/tmp/llmfw-verify-dual-stack-_e5p6gax/D-1/hf/hub/models--Org--Tiny-Model/snapshots/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
```

A 的完整输出（B、C 和 D 的 `::1` 的输出结构相同，只有 `HF_ENDPOINT`、`HF_HOME`、`HOST`、`PORT` 和错误信息不同）：

```
stdout：
  [llm-framework] 生效配置：
  HF_TOKEN=
  HF_ENDPOINT=http://127.0.0.1:59383
  HF_HOME=/tmp/llmfw-verify-dual-stack-_e5p6gax/A-0/hf
  MODEL_ID=Org/Tiny-Model
  BACKEND=fake
  BACKEND_ARGS=
  HOST=::
  PORT=35995
stderr：
  [llm-framework] 无法监听：HOST=::，PORT=35995（原因：Operation not permitted）。
```

### 本机不能验证的情况

design.md 列出以下 3 种情况，本任务没有验证：

1. 其他操作系统：不在范围内，README 只支持 Linux。
2. 用 `ipv6.disable=1` 启动的真实内核：容器使用宿主机的内核。C 只用 seccomp 模拟同一个 errno（`socket(AF_INET6)` 返回 `EAFNOSUPPORT`）。
3. `setsockopt` 成功但不起作用的真实系统：Linux 上不会出现。B 只用 LD_PRELOAD 库模拟读回的值。

### 运行前后的检查

- 运行前（23:44:52）：没有 `start.sh`、`llm_framework`、vLLM（包括 `EngineCore`）、`transformers serve`、`check_suite.py`、pytest、`run_framework.py`、Fake_Backend 或本脚本的进程；8000 端口空闲；nvidia-smi 报告已用显存 7182 MiB、空闲 8655 MiB（总显存 16303 MiB），计算进程是另一个用户的 PID 3945521（`.venv/bin/python`，6994 MiB）；`.env` 和 `.env.example` 的 SHA-256 都是 `e9f58d2246f8c76fb3a77b0d8eae6f768fe04a71513266f5dfdaa84ddf5389eb`（与第 6 项相同）；没有名称以 `llmfw-verify-` 开头的容器；`ubuntu:24.04` 镜像存在（ID `sha256:fe81560990fae86dc4743202b2cb4d3df98d0bcf949173cecef15ce1127ef852`，`Size` 117,404,008 字节）；`/tmp` 中没有 `llmfw-verify-*`、`llm-framework-check-suite-*` 和 `llm-framework-test-hf-home-*` 目录。gcc 为 13.3.0，docker 服务端为 29.9.1。
- 运行后（23:54:09）：没有上述进程；8000 端口空闲；`.env`、`.env.example` 的 SHA-256 不变；没有名称以 `llmfw-verify-` 开头的容器；`ubuntu:24.04` 镜像保留（ID 和大小不变）；`/tmp` 中只有本次的日志目录（见"临时文件"），没有其他上述目录。nvidia-smi 报告已用显存 6420 MiB、空闲 9417 MiB。计算进程变为 PID 3974558（`.venv/bin/python -u scripts/sft_mc_soft.py …`，6232 MiB），属于用户 `zhoujifeng`，23:48:24 启动，父进程是 `timeout 10800 .venv/bin/python -u scripts/sft_mc_soft.py …`；运行前的 PID 3945521 已不存在。这两个进程都不是本任务启动的，本任务没有操作它们。本任务不使用 GPU。
- `.venv-test/bin/pytest --co -q`：收集 189 个测试（另有 2 个 integration 测试被取消选择），与第 6 项的测试数量相同；收集结果中没有 `tests/manual` 中的文件。

### 临时文件

- `/tmp/llmfw-verify-dual-stack-_e5p6gax`：脚本用 `tempfile.mkdtemp()` 创建，结束时删除，脚本输出"删除后不存在"。删除时其中有 22 个文件。顶层为 `seccomp-A.json`、`seccomp-C.json`、`v6only_readback.c`、`v6only_readback.so`、空目录 `home/`，以及 6 次运行的目录 `A-0/`、`B-0/`、`C-0/`、`C-1/`、`D-0/`、`D-1/`（每个目录中有 Complete_Copy 的 2 个文件和它的记录）。自定义的 seccomp 配置和 LD_PRELOAD 库只用于本任务的容器，随这个目录删除。
- `/tmp/llmfw-verify-242-run.dvAQJI`：用 `mktemp -d` 创建，其中有日志 `run.log` 和记录开始时间、结束时间、退出码的 `status`。结果写进本报告之后删除，`ls` 确认不存在。
- 4 个容器都用 `--rm` 运行，结束后不存在。容器中只挂载了宿主机的 `/usr`（只读）、仓库（只读）和临时目录；Framework 的 `HF_HOME` 和容器的 `HOME` 都在临时目录中，所以 Framework 和 Fake_Backend 没有读写用户的缓存和配置目录。

## 第 4 项：7.13 的失败分支在真实 Backend 上的行为

任务 24.5 填写。

## 第 5 项：第一次安装依赖和下载模型的用时

任务 24.7 填写。

## 第 6 项：`check_suite.py` 的断网条件 (e)（7.2、7.3、7.10、7.11、7.12）

任务 24.1，2026-11-01。第一次执行在用户决定之前停下；用户决定之后，第二次执行完成了本项。

### 状态

**完成，结果符合预期。** 用户决定去掉公用 docker 设置中的 `--init`（见"用户的决定"）。第二次执行在 docker `--network none` 中运行 (e)：退出码 0，189 个通过、0 个跳过，43.39 秒（包括启动容器的时间），每个测试的结果与 (a) 相同，`docker run` 返回后容器不存在。其他条件仍然通过，`check_suite.py` 的退出码为 0（"全部检查通过。"）。见"第二次执行的结果"。

第一次执行的状态：**本机不能按 design.md 的方法执行，等待用户决定。** 两种方法都不能用：`unshare -rn` 被 AppArmor 拒绝；design.md 的公用 docker 设置中，`--init` 与 `-v /usr:/usr:ro` 不能同时使用，探测容器不能启动。按 tasks.md 的公共要求，第一次执行没有改用 design.md 以外的方法，也没有运行完整的 `check_suite.py`。

### 对 `check_suite.py` 的修改（按 design.md 第 6 项）

- `_unshare_wrapper()` 改为 `_isolation_wrapper(work, copy, env)`。它返回包装命令、docker 容器名和说明：
  1. 先试 `unshare -rn true`。退出码为 0 时，使用与以前相同的 unshare 命令。
  2. 失败时试 docker。条件是：`docker image inspect ubuntu:24.04` 的退出码为 0；探测容器的退出码为 0，并且 stdout 只有 `lo` 和 `0` 两行。探测容器使用公用 docker 设置，另加 `--network none --sysctl net.ipv6.conf.all.disable_ipv6=0 --sysctl net.ipv6.conf.lo.disable_ipv6=0`，命令为 `sh -c 'ls /sys/class/net; cat /proc/sys/net/ipv6/conf/lo/disable_ipv6'`。
  3. 两种方法都不能用时，返回两种方法各自的原因。(e) 报告"没有在断网环境中验证（原因）"。
- docker 方法的 pytest 命令：

  ```
  docker run --rm --name llmfw-verify-check-suite-<PID> --user <uid>:<gid>
    -v /usr:/usr:ro -v <仓库>:<仓库>:ro -v <工作目录>:<工作目录> -e HOME=<工作目录>/home
    --network none --sysctl net.ipv6.conf.all.disable_ipv6=0 --sysctl net.ipv6.conf.lo.disable_ipv6=0
    -w <副本目录> -e <变量名> ... ubuntu:24.04
    <仓库>/.venv-test/bin/python -m pytest --junitxml=<工作目录>/junit-e.xml
  ```

  `-e` 只写变量名：变量与 (a) 相同（`HOME` 除外，它由公用设置指定），docker 从自己的环境变量中取得值，值不出现在命令行上。工作目录是 `check_suite.py` 的临时目录（`/tmp/llm-framework-check-suite-*`），其中有副本、junit 文件和日志。脚本在探测之前创建 `<工作目录>/home`。`<PID>` 是 `check_suite.py` 的进程号。
- 7.12：使用 docker 时，`docker run` 返回后运行 `docker ps -aq --filter name=<容器名>`。输出不为空时 (e) 失败；`docker ps` 本身失败时脚本以异常结束。`docker run` 超过 600 秒时，脚本结束 docker 命令，并运行 `docker kill <容器名>`。脚本仍检查自己的后代进程。
- 报告中 (e) 的说明写明方法：`只有回环接口的网络环境（unshare -rn）` 或 `只有回环接口的网络环境（docker --network none）`。使用 docker 时，"遗留进程"一列另写"容器：…"。脚本开头 docstring 的条件列表和检查说明也写明了两种方法和容器检查。
- 第二次执行按用户的决定去掉 `_docker_run()` 中的 `--init`（上面的命令已经没有 `--init`），docstring 写明原因。design.md 公用 docker 设置的命令也去掉了 `--init`，同一处写明用户的决定和原因。

### 第一次执行的结果

1. `unshare -rn true`：退出码 1，输出 `unshare: write failed /proc/self/uid_map: Operation not permitted`。与 design.md 记录的原因相同。
2. 在修改脚本之前，手动运行一次当时 design.md 的探测命令（公用 docker 设置中还有 `--init`；用 `mktemp -d` 创建的目录作为 `<临时目录>`，容器名 `llmfw-verify-check-suite-manual-3916818`）：

   ```
   docker run --rm --init --name llmfw-verify-check-suite-manual-3916818 --user 1001:1001
     -v /usr:/usr:ro -v /home/liwenchen/workspace/llm:/home/liwenchen/workspace/llm:ro
     -v <临时目录>:<临时目录> -e HOME=<临时目录>/home --network none
     --sysctl net.ipv6.conf.all.disable_ipv6=0 --sysctl net.ipv6.conf.lo.disable_ipv6=0
     ubuntu:24.04 sh -c 'ls /sys/class/net; cat /proc/sys/net/ipv6/conf/lo/disable_ipv6'
   ```

   退出码 127，stdout 为空，stderr 为：

   ```
   docker: Error response from daemon: failed to create task for container: failed to create shim task: OCI runtime create failed: runc create failed: unable to start container process: error during container init: exec: "/sbin/docker-init": stat /sbin/docker-init: no such file or directory
   Run 'docker run --help' for more information
   ```

3. 修改脚本之后的自检（23:10）：用 `.venv-test/bin/python` 导入 `tests.support.check_suite`，以一个 `mktemp -d` 目录调用 `_isolation_wrapper()`。结果：没有选择任何方法（包装命令和容器名都是 `None`）。返回的说明为：

   ```
   `unshare -rn true` 的退出码为 1：unshare: write failed /proc/self/uid_map: Operation not permitted；探测容器的退出码为 127，stdout 为 []（应只有 lo 和 0），stderr 为 docker: Error response from daemon: failed to create task for container: failed to create shim task: OCI runtime create failed: runc create failed: unable to start container process: error during container init: exec: "/sbin/docker-init": stat /sbin/docker-init: no such file or directory Run 'docker run --help' for more information
   ```

   所以修改后的脚本对 (e) 仍报告"没有在断网环境中验证"，原因中有 docker 的错误。

### 原因

`--init` 使 docker 把宿主机的 init 程序挂载到容器中的 `/sbin/docker-init`，并把它作为容器的第一个进程。本机的 init 程序是 `/usr/libexec/docker/docker-init`（`docker info` 的 InitBinary 为 `docker-init`）。`ubuntu:24.04` 中 `/sbin` 是指向 `usr/sbin` 的符号链接，所以 `/sbin/docker-init` 在容器的 `/usr/sbin` 中。公用设置用宿主机的 `/usr` 只读覆盖容器的 `/usr`，宿主机的 `/usr/sbin` 中没有 `docker-init`（宿主机也没有 `/usr/bin/docker-init`），所以容器启动时找不到这个文件。

诊断运行。每次只运行探测命令，容器用 `--rm` 运行，没有用其他方法运行测试：

| 运行 | 结果 |
|---|---|
| 公用设置去掉 `--init`，其他参数相同 | 退出码 0，stdout 为 `lo`、`0` |
| 保留 `--init`，去掉 `-v /usr:/usr:ro`（使用镜像自己的 `sh`、`ls`、`cat`） | 退出码 0，stdout 为 `lo`、`0` |
| 镜像本身（`--network none`，不挂载目录）：`ls -l /sbin /usr/sbin/docker-init` | `/sbin -> usr/sbin`；没有 `/usr/sbin/docker-init` |

结论：只有 `--init` 与 `-v /usr:/usr:ro` 的组合不能用。`--network none` 和两个 `--sysctl` 参数在本机可以使用，容器中只有 `lo`，`lo` 上的 IPv6 是打开的。`ubuntu:24.04` 本身没有 Python 和 git，所以不能去掉 `/usr` 的挂载。

### 需要用户决定的问题（第一次执行）

这个问题也影响第 3 项（任务 24.2）和第 2 项的备用方法（任务 24.3）：它们使用同一个公用 docker 设置。可选的处理方式：

1. 公用 docker 设置去掉 `--init`（建议）。上表第 1 行确认探测可以通过。影响：容器中的第一个进程是命令本身，(e) 中是 pytest。发给第一个进程的信号只有在它设置了处理函数时才生效，从宿主机发出的 SIGKILL 和 SIGSTOP 除外（pid_namespaces(7)）。pytest 处理 SIGINT；`docker kill` 发出 SIGKILL。conftest 在会话开始时把 pytest 设为子进程收养者，所以在两种设置下孤儿进程都由 pytest 收养。第一个进程退出时，内核结束容器中的其他进程，有 `--init` 时也是这样（init 程序在 pytest 退出后退出）。所以预期 (e) 的结果和 7.12 的检查不变。这一点在运行之前没有验证。
2. 保留 `--init`，不整体挂载宿主机的 `/usr`，改为分别挂载 `/usr` 下除 `sbin` 以外的目录。容器中的 `/usr/sbin`（和 `/sbin`）是镜像自己的目录。需要的挂载更多，没有试过。
3. 不修改公用设置。本机的 (e) 仍报告"没有在断网环境中验证"，7.2 的"无法访问 `127.0.0.1` 以外的网络地址"仍没有在断网环境中验证。

### 用户的决定

2026-11-01，用户选择第 1 种方式：公用 docker 设置去掉 `--init`。第二次执行按这个决定修改了两处：

- `tests/support/check_suite.py` 的 `_docker_run()` 去掉 `--init`，docstring 写明原因。
- design.md「未核实的内容」公用 docker 设置的命令去掉 `--init`，同一处写明：用户在 2026-11-01 决定去掉它；原因是 `--init` 挂载的 `/sbin/docker-init` 被只读挂载的宿主机 `/usr` 遮住；命令本身（第 6 项中是 pytest）是容器中的第一个进程。任务 24.2（第 3 项）和任务 24.3（第 2 项的备用方法）按修改后的设置运行。

### 第二次执行的结果

1. 自检（23:24:44）：用 `.venv-test/bin/python` 导入 `tests/support/check_suite.py`，以一个 `mktemp -d` 目录调用 `_isolation_wrapper()`。结果：选择 docker 方法，容器名 `llmfw-verify-check-suite-3954828`，说明为 `镜像 ubuntu:24.04，容器 llmfw-verify-check-suite-3954828；探测容器只输出 lo 和 0`。返回的包装命令中没有 `--init`；有 50 个 `-e <变量名>`，变量名中都没有 `=`，所以值不在命令行上（`HOME` 由公用设置指定）。另外用同一个 `_docker_run()` 单独运行一次探测命令：退出码 0，stdout 为 `lo`、`0`，stderr 为空。自检之后没有名称以 `llmfw-verify-` 开头的容器。
2. 完整运行 `.venv-test/bin/python tests/support/check_suite.py`：在后台运行，日志写到 `/tmp` 中的 `mktemp -d` 目录。23:26:17 开始，23:31:26 结束（墙钟 309.17 秒），退出码 0。`check_suite.py` 的 PID 是 3955772，所以容器名是 `llmfw-verify-check-suite-3955772`。23:29:46 时 `docker ps -a --filter name=llmfw-verify-` 显示这个容器正在运行（`Up 31 seconds`）；(e) 结束后（23:30:13）没有这个容器。容器中 pytest 的输出是 `189 passed, 2 deselected in 42.34s`。脚本的输出：

   ```
   条件 | 退出码 | 通过/失败/错误/跳过 | 耗时（秒） | 结果与 (a) 相同 | 受保护文件不变 | 遗留进程 | 说明
   (a) 没有 .env | 0 | 189/0/0/0 | 44.29 | 是 | 是 | 无 |
   (b) .env 含无效行、错误的值和不是 UTF-8 的字节 | 0 | 189/0/0/0 | 44.04 | 是 | 是 | 无 |
   (c) 环境变量为 8 个 Config_Item 设置任意值，HF_HOME 指向有哨兵文件的目录 | 0 | 189/0/0/0 | 43.99 | 是 | 是 | 无 |
   (d) 127.0.0.1:8000 已被占用 | 0 | 189/0/0/0 | 43.90 | 是 | 是 | 无 | 由本脚本占用
   (e) 只有回环接口的网络环境（docker --network none） | 0 | 189/0/0/0 | 43.39 | 是 | 是 | 无；容器：无 | 镜像 ubuntu:24.04，容器 llmfw-verify-check-suite-3955772；探测容器只输出 lo 和 0
   (f) 临时测试启动长时间运行的子进程后失败 | 1 | 189/1/0/0 | 44.15 | 不比较 | 是 | 无 |
   (g) 8 个代理变量都指向已关闭的本机端口 | 0 | 189/0/0/0 | 44.13 | 是 | 是 | 无 | 代理变量的值为 http://127.0.0.1:48943
   .venv-test 中没有 vllm 和 transformers（7.2）：是
   项目根目录的 .env、.env.example 不变（7.11）：是
   全部检查通过。
   ```

3. 判定（tasks.md 任务 24.1）：

   | 条件 | 结果 |
   |---|---|
   | (e) 退出码 0（7.2） | 通过：0 |
   | (e) 没有跳过（7.2） | 通过：0 个跳过 |
   | (e) 少于 60 秒，包括启动容器的时间（7.3） | 通过：43.39 秒（从 `docker run` 开始到它返回） |
   | (e) 每个测试的结果与 (a) 相同（7.10） | 通过：189 个测试的结果相同 |
   | (e) 副本中的 `.env`、`.env.example` 不变（7.11） | 通过 |
   | (e) `docker run` 返回后容器不存在（7.12） | 通过：`docker ps -aq --filter name=llmfw-verify-check-suite-3955772` 为空；脚本也没有存活的后代进程 |
   | 其他条件仍然通过 | 通过：(a) 至 (d)、(g) 的退出码为 0、0 个跳过、少于 60 秒、结果与 (a) 相同；(f) 失败，并且 pytest 的输出中有"测试会话结束时仍有后代进程在运行"；`.venv-test` 中没有 `vllm` 和 `transformers`；项目根目录的 `.env`、`.env.example` 不变 |

   与第一次执行的预期一致：去掉 `--init` 之后，(e) 的结果和 7.12 的检查与其他条件相同。7.2 的"无法访问 `127.0.0.1` 以外的网络地址"现在在只有 `lo` 的网络环境中验证了：容器中没有其他网络接口，全部测试都通过。

4. 没有验证的部分：`docker run` 超过 600 秒时的分支（结束 docker 命令并运行 `docker kill <容器名>`）没有运行，因为没有超时。`docker ps` 本身失败时的分支没有运行。`unshare -rn` 方法在本机仍不能用（`unshare -rn true` 的退出码为 1），它的命令仍没有在本机运行过。

### 运行前后的检查

- 第一次执行运行前（22:58:55）：没有 `start.sh`、`llm_framework`、vLLM（包括 `EngineCore`）、`transformers serve`、`check_suite.py` 或 pytest 进程；8000 端口空闲；nvidia-smi 报告已用显存 180 MiB、空闲 15657 MiB，没有计算进程；`.env` 和 `.env.example` 的 SHA-256 都是 `e9f58d2246f8c76fb3a77b0d8eae6f768fe04a71513266f5dfdaa84ddf5389eb`；没有名称以 `llmfw-verify-` 开头的容器（本机另有 4 个其他用途的容器，本任务没有操作它们）。
- 第一次执行运行后（23:12:04）：没有上述进程；8000 端口空闲；`.env`、`.env.example` 的 SHA-256 不变；没有名称以 `llmfw-verify-` 开头的容器；`ubuntu:24.04` 镜像保留。nvidia-smi 报告已用显存 7056 MiB、空闲 8781 MiB，有一个计算进程（PID 3945521，`.venv/bin/python`，6868 MiB）。这个进程不是本任务启动的：它属于另一个用户，23:06:14 启动，父进程是 `timeout 21600 .venv/bin/python -u scripts/ecare_translate_train.py --batch 24`。本任务没有结束它。本任务不使用 GPU。
- 第二次执行运行前（23:23:39）：没有 `start.sh`、`llm_framework`、vLLM（包括 `EngineCore`）、`transformers serve`、`check_suite.py` 或 pytest 进程；8000 端口空闲；nvidia-smi 报告已用显存 7182 MiB、空闲 8655 MiB（总显存 16303 MiB），计算进程仍是另一个用户的 PID 3945521（`.venv/bin/python`，6994 MiB）；`.env` 和 `.env.example` 的 SHA-256 与第一次执行相同；没有名称以 `llmfw-verify-` 开头的容器；`ubuntu:24.04` 镜像存在（ID 不变，`Size` 117,404,008 字节）；`/tmp` 中没有 `llm-framework-check-suite-*`、`llm-framework-test-hf-home-*` 和 `llmfw-verify-*` 目录。
- 第二次执行运行后（23:31:43）：与运行前相同。没有上述进程；8000 端口空闲；nvidia-smi 报告已用显存 7182 MiB、空闲 8655 MiB，计算进程仍是 PID 3945521（6994 MiB），本任务没有结束它；`.env`、`.env.example` 的 SHA-256 不变；没有名称以 `llmfw-verify-` 开头的容器；`ubuntu:24.04` 镜像保留；`/tmp` 中没有上述目录。

### 临时文件

第一次执行用 `mktemp -d` 创建了 3 个目录，每个目录在使用后立即删除，删除后用 `ls` 确认不存在：

- `/tmp/llmfw-verify-241-probe.K0RvAZ`：手动探测（其中只有空目录 `home`）。
- `/tmp/llmfw-verify-241-diag.Cr8Et1`：诊断运行（其中只有空目录 `home`）。
- `/tmp/llmfw-verify-241-self.O9NVUW`：自检（其中只有 `_isolation_wrapper()` 创建的空目录 `home`）。

5 个探测容器（手动探测、3 次诊断运行和自检）都用 `--rm` 运行，结束后不存在。没有创建其他文件；没有运行完整的 `check_suite.py`，所以没有 `/tmp/llm-framework-check-suite-*` 目录。

第二次执行用 `mktemp -d` 创建了 2 个目录，使用后删除，删除后用 `ls` 确认不存在：

- `/tmp/llmfw-verify-241-self2.vHJW0B`：自检。其中只有两个空目录：自检创建的 `copy-e` 和 `_isolation_wrapper()` 创建的 `home`。
- `/tmp/llmfw-verify-241-run.ztMj9u`：完整运行的日志（`check_suite.log`）和开始时间、结束时间、退出码（`status`）。结果记入本报告之后删除。

`check_suite.py` 自己的工作目录 `/tmp/llm-framework-check-suite-7nm0m1p1`（副本、junit 文件和 pytest 日志）由脚本在结束时删除，运行后不存在。(e) 中 pytest 会话的 `llm-framework-test-hf-home-*` 目录在容器自己的 `/tmp` 中，没有挂载到宿主机。第二次执行运行了 4 个容器，都用 `--rm` 运行，结束后不存在：自检中 `_isolation_wrapper()` 的探测容器（`llmfw-verify-check-suite-3954828`）和单独的探测容器（`llmfw-verify-check-suite-probe-3954828`）；完整运行中的探测容器和 pytest 容器（都是 `llmfw-verify-check-suite-3955772`，先后运行）。

## 第 7 项：vLLM 选择 FlashInfer 时是否要在运行时编译 kernel

任务 24.6 填写。

## 结论

任务 24.8 填写。
