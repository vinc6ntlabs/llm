"""测试套件条件检查（需求 7.2、7.3、7.10、7.11、7.12；tasks.md 任务 18.3）。

用法（在项目根目录）：`.venv-test/bin/python tests/support/check_suite.py`

脚本把工作区（`git ls-files -co --exclude-standard` 列出的文件，保留可执行位）复制到临时目录，
在副本中 `git init` 和 `git add`，然后在以下每个条件下用 `.venv-test` 的 Python 运行不带参数的
`pytest --junitxml=<文件>`：

- (a) 没有 `.env`；
- (b) `.env` 含任意内容（无效行、错误的值、不是 UTF-8 的字节）；
- (c) 进程环境变量为 8 个 Config_Item 设置任意值，`HF_HOME` 指向放有哨兵文件的目录；
- (d) 本脚本占用 `127.0.0.1:8000`；
- (e) 在只有回环接口的网络环境中运行。先试 `unshare -rn`（网络命名空间）；系统不允许时试 docker
  `--network none`（design.md「未核实的内容」的公用 docker 设置和第 6 项，镜像 `ubuntu:24.04`）；
  两种方法都不能用时报告"没有在断网环境中验证"和原因。报告中 (e) 的说明写明使用了哪种方法；
- (f) 副本中多一个临时测试，它启动一个长时间运行的子进程后失败；
- (g) 7.10 列出的 8 个代理变量都指向一个已关闭的本机端口（本脚本绑定这个端口，但不调用 `listen()`）。

检查：(a) 至 (e) 和 (g) 退出码为 0、跳过数为 0（7.2），每次少于 60 秒（7.3；(e) 包括启动容器的时间），
每个测试的结果相同（7.10）；`.env`、`configs/.env.example` 和哨兵文件不变（7.11）；每次 pytest 退出后
（包括 (f)）本脚本没有存活的后代进程（7.12）；(e) 使用 docker 时，容器中的进程不是本脚本的后代，
所以另外检查 `docker run` 返回后 `docker ps -aq --filter name=<容器名>` 为空（7.12）；
`.venv-test` 中找不到 `vllm` 和 `transformers`（7.2）。
全部检查通过时以 0 退出，否则以 1 退出。
"""

import errno
import hashlib
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from llm_framework.config import CONFIG_KEYS  # noqa: E402
from llm_framework.process_tree import (live_descendants, reap_zombie_children,  # noqa: E402
                                        set_child_subreaper, signal_pids)

PYTHON = ROOT / ".venv-test" / "bin" / "python"
TIME_LIMIT_S = 60.0
# 只用于防止脚本在测试卡住时永远等待；超过 TIME_LIMIT_S 已经算失败。
RUN_TIMEOUT_S = 600.0
NOT_ISOLATED = "没有在断网环境中验证"
# (e) 的 docker 方法（design.md「未核实的内容」的公用 docker 设置和第 6 项）。探测命令的输出应只有
# lo 和 0：容器中只有回环接口，并且 lo 上的 IPv6 是打开的（单元测试需要 ::1）。
DOCKER_IMAGE = "ubuntu:24.04"
DOCKER_PROBE = "ls /sys/class/net; cat /proc/sys/net/ipv6/conf/lo/disable_ipv6"
# tests/conftest.py 的会话结束钩子发现遗留进程时输出的文字。
LEFTOVER_REPORTED = "测试会话结束时仍有后代进程在运行"

# (b)：无效行、错误的值和不是 UTF-8 的字节。
BAD_ENV = (b"HF_TOKEN=hf_CheckSuiteToken0123456789abc\n"
           b"MODEL_ID=\n"
           b"BACKEND=nope\n"
           b"BACKEND_ARGS=\"unclosed\n"
           b"HOST=localhost\n"
           b"PORT=abc\n"
           b"HF_ENDPOINT=http://192.0.2.1:9\n"
           b"HF_HOME=/nonexistent/check-suite-hf-home\n"
           b"this line has no equals sign\n"
           b"=no-key\n"
           b"bad-key!=1\n"
           b"QUOTED='unterminated\n"
           b"\xff\xfe not utf-8\n")

# (c)：8 个 Config_Item 的任意值。HF_HOME 在运行时换成哨兵目录。
BAD_CONFIG_ENV = {"HF_TOKEN": "hf_CheckSuiteToken0123456789abc",
                  "HF_ENDPOINT": "http://192.0.2.1:9", "MODEL_ID": "Org/Not-A-Model",
                  "BACKEND": "nope", "BACKEND_ARGS": '"', "HOST": "localhost", "PORT": "abc"}

# (g)：7.10 列出的 8 个代理变量。与 tests/conftest.py 的 PROXY_VARS 相同。本脚本不导入 conftest：
# 导入它会净化本脚本的环境变量。
PROXY_VARS = ("http_proxy", "https_proxy", "all_proxy", "no_proxy",
              "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY")

# (f)：启动一个长时间运行的子进程，然后失败。
LEFTOVER_TEST = '''"""check_suite.py 条件 (f) 的临时测试，只存在于工作区副本中。"""
import subprocess
import sys


def test_leaves_long_running_child():
    """验证 7.12：测试失败并留下一个长时间运行的子进程时，pytest 退出前也要结束它。

    遗留的进程会继续占用端口和内存，使后面的测试运行得到不同的结果。
    """
    subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"],
                     start_new_session=True)
    assert False, "check_suite.py 条件 (f)：故意失败"
'''


@dataclass
class Run:
    name: str
    description: str
    exit_code: int | None = None
    seconds: float = 0.0
    outcomes: dict[str, str] = field(default_factory=dict)
    leftover: set[int] = field(default_factory=set)
    # 只有使用 docker 时才检查：docker run 返回后仍存在的容器 ID。None 表示没有使用 docker。
    leftover_containers: list[str] | None = None
    files_unchanged: bool = True
    note: str = ""
    log: str = ""

    def count(self, outcome: str) -> int:
        return sum(1 for value in self.outcomes.values() if value == outcome)


def _tree_state(path: Path):
    """目录（或文件）的存在状态和全部文件内容的 SHA-256。"""
    if not path.exists():
        return None
    if path.is_file():
        return hashlib.sha256(path.read_bytes()).hexdigest()
    return {str(p.relative_to(path)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(path.rglob("*")) if p.is_file()}


def copy_workspace(dest: Path) -> Path:
    listed = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-co", "--exclude-standard", "-z"],
                            check=True, capture_output=True, stdin=subprocess.DEVNULL).stdout
    for name in sorted(set(filter(None, listed.decode("utf-8").split("\0")))):
        source = ROOT / name
        if not source.is_file():  # 已跟踪但在工作区中被删除的文件
            continue
        target = dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)  # 保留可执行位（5.1 的测试读取 git 记录的模式）
    for args in (["init", "-q"], ["add", "-A"]):
        subprocess.run(["git", "-C", str(dest), *args], check=True, stdin=subprocess.DEVNULL,
                       capture_output=True)
    return dest


def _base_env() -> dict[str, str]:
    # 每个条件只改变一项：先去掉开发者环境中的 Config_Item。
    return {key: value for key, value in os.environ.items() if key not in CONFIG_KEYS}


def _read_junit(path: Path) -> dict[str, str]:
    outcomes = {}
    for case in ET.parse(path).getroot().iter("testcase"):
        test_id = f"{case.get('classname')}::{case.get('name')}"
        outcome = "passed"
        for tag in ("failure", "error", "skipped"):
            if case.find(tag) is not None:
                outcome = tag
                break
        outcomes[test_id] = outcome
    return outcomes


def _finish_leftovers() -> set[int]:
    """返回本脚本存活的后代进程，并用 SIGKILL 结束它们（7.12）。"""
    reap_zombie_children(exclude=0)
    leftover = live_descendants(os.getpid())
    deadline = time.monotonic() + 5.0
    while live_descendants(os.getpid()) and time.monotonic() < deadline:
        signal_pids(live_descendants(os.getpid()), signal.SIGKILL)
        time.sleep(0.05)
        reap_zombie_children(exclude=0)
    return leftover


def _docker(*args: str, check: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=check,
                          stdin=subprocess.DEVNULL, timeout=60)


def run_pytest(run: Run, copy: Path, work: Path, env: dict[str, str],
               wrapper: tuple[str, ...] = (), container: str | None = None) -> None:
    """container 是 wrapper 中 `docker run` 的容器名（不使用 docker 时为 None）。"""
    protected = [copy / ".env", copy / "configs/.env.example"]
    hf_home = Path(env["HF_HOME"]) if env.get("HF_HOME") else None
    watched = protected + ([hf_home] if hf_home else [])
    before = [_tree_state(path) for path in watched]
    junit = work / f"junit-{run.name}.xml"
    log = work / f"pytest-{run.name}.log"
    command = [*wrapper, str(PYTHON), "-m", "pytest", f"--junitxml={junit}"]
    started = time.monotonic()
    with log.open("w", encoding="utf-8") as out:
        try:
            run.exit_code = subprocess.run(command, cwd=copy, env=env, stdin=subprocess.DEVNULL,
                                           stdout=out, stderr=subprocess.STDOUT,
                                           timeout=RUN_TIMEOUT_S).returncode
        except subprocess.TimeoutExpired:
            run.note = f"超过 {RUN_TIMEOUT_S:g} 秒仍没有结束，已结束进程"
            if container:
                # 结束 docker 命令不会结束容器。
                _docker("kill", container)
    run.seconds = time.monotonic() - started
    run.leftover = _finish_leftovers()
    if container:
        # 容器中的进程不是本脚本的后代（7.12）。--rm 的 docker run 在删除容器之后才返回。
        run.leftover_containers = _docker("ps", "-aq", "--filter", f"name={container}",
                                          check=True).stdout.split()
    run.files_unchanged = before == [_tree_state(path) for path in watched]
    run.outcomes = _read_junit(junit) if junit.exists() else {}
    run.log = log.read_text(encoding="utf-8", errors="replace")


def _docker_run(name: str, work: Path) -> list[str]:
    """design.md「未核实的内容」的公用 docker 设置，加上第 6 项的网络设置。

    宿主机的 /usr 提供 Python 3.12（.venv-test 的 python 指向它）、git 和 sh；仓库只读挂载，
    本脚本的工作目录（副本、junit 文件）可写挂载，两者的路径与宿主机相同。非 root 用户运行，
    所以目录权限的检查（2.12、8.7 的测试）与宿主机相同。

    不使用 --init（用户在 2026-11-01 决定）：--init 使 docker 把 init 程序挂载到容器的
    /sbin/docker-init，ubuntu:24.04 中 /sbin 指向 usr/sbin，被只读挂载的宿主机 /usr 遮住，
    容器不能启动。所以命令本身（pytest）是容器中的第一个进程。
    """
    return ["docker", "run", "--rm", "--name", name,
            "--user", f"{os.getuid()}:{os.getgid()}",
            "-v", "/usr:/usr:ro", "-v", f"{ROOT}:{ROOT}:ro", "-v", f"{work}:{work}",
            "-e", f"HOME={work / 'home'}",
            "--network", "none", "--sysctl", "net.ipv6.conf.all.disable_ipv6=0",
            "--sysctl", "net.ipv6.conf.lo.disable_ipv6=0"]


def _isolation_wrapper(work: Path, copy: Path, env: dict[str, str]
                       ) -> tuple[tuple[str, ...] | None, str | None, str]:
    """条件 (e) 的包装命令。返回 (包装命令, docker 容器名, 说明)。

    先试 `unshare -rn true`；失败时试 docker（design.md「未核实的内容」第 6 项）。两种方法都
    不能用时返回 (None, None, 两种方法各自的原因)。
    """
    try:
        probe = subprocess.run(["unshare", "-rn", "true"], capture_output=True, text=True,
                               stdin=subprocess.DEVNULL, timeout=30)
        unshare_problem = (None if probe.returncode == 0 else
                           f"`unshare -rn true` 的退出码为 {probe.returncode}：{probe.stderr.strip()}")
    except FileNotFoundError:
        unshare_problem = "找不到 unshare 命令"
    if unshare_problem is None:
        # 新的网络命名空间中 lo 默认是关闭的，先打开它。-r 使进程在命名空间中是 root，
        # setpriv 去掉全部 capability，使只读目录等权限检查与普通用户相同（2.12、8.7 的测试）。
        script = 'ip link set lo up && exec setpriv --inh-caps=-all --bounding-set=-all -- "$@"'
        return ("unshare", "-rn", "sh", "-c", script, "sh"), None, "在只有回环接口的网络命名空间中运行"

    name = f"llmfw-verify-check-suite-{os.getpid()}"
    try:
        image = _docker("image", "inspect", DOCKER_IMAGE)
    except FileNotFoundError:
        return None, None, f"{unshare_problem}；找不到 docker 命令"
    if image.returncode != 0:
        return None, None, (f"{unshare_problem}；`docker image inspect {DOCKER_IMAGE}` 的退出码为 "
                            f"{image.returncode}：{image.stderr.strip()}")
    (work / "home").mkdir(exist_ok=True)
    try:
        probe = subprocess.run([*_docker_run(name, work), DOCKER_IMAGE, "sh", "-c", DOCKER_PROBE],
                               capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
    except subprocess.TimeoutExpired:
        _docker("kill", name)
        return None, None, f"{unshare_problem}；探测容器超过 60 秒没有结束"
    output = probe.stdout.splitlines()
    if probe.returncode != 0 or output != ["lo", "0"]:
        return None, None, (f"{unshare_problem}；探测容器的退出码为 {probe.returncode}，stdout 为 "
                            f"{output}（应只有 lo 和 0），stderr 为 {' '.join(probe.stderr.split())}")
    # 与 (a) 相同的每个环境变量只写名称：docker 从自己的环境变量中取得值，值不出现在命令行上。
    # HOME 除外，它由公用设置指定。
    names = [item for key in sorted(env) if key != "HOME" for item in ("-e", key)]
    return ((*_docker_run(name, work), "-w", str(copy), *names, DOCKER_IMAGE), name,
            f"镜像 {DOCKER_IMAGE}，容器 {name}；探测容器只输出 lo 和 0")


def _backend_packages_absent() -> tuple[bool, str]:
    code = ("import importlib.util as u; "
            "print(' '.join(n for n in ('vllm', 'transformers') if u.find_spec(n)))")
    found = subprocess.run([str(PYTHON), "-c", code], capture_output=True, text=True, check=True,
                           stdin=subprocess.DEVNULL).stdout.strip()
    return found == "", found


def main() -> int:
    set_child_subreaper()
    root_files = [ROOT / ".env", ROOT / "configs/.env.example"]
    root_before = [_tree_state(path) for path in root_files]
    work = Path(tempfile.mkdtemp(prefix="llm-framework-check-suite-"))
    runs: list[Run] = []
    try:
        def fresh_copy(name: str) -> Path:
            return copy_workspace(work / f"copy-{name}")

        # (a)
        run = Run("a", "没有 .env")
        run_pytest(run, fresh_copy("a"), work, _base_env())
        runs.append(run)

        # (b)
        run = Run("b", ".env 含无效行、错误的值和不是 UTF-8 的字节")
        copy = fresh_copy("b")
        (copy / ".env").write_bytes(BAD_ENV)
        run_pytest(run, copy, work, _base_env())
        runs.append(run)

        # (c)
        run = Run("c", "环境变量为 8 个 Config_Item 设置任意值，HF_HOME 指向有哨兵文件的目录")
        sentinel_home = work / "sentinel-hf-home"
        (sentinel_home / "hub").mkdir(parents=True)
        (sentinel_home / "SENTINEL").write_text("check_suite sentinel\n", encoding="utf-8")
        (sentinel_home / "hub" / "SENTINEL").write_text("check_suite sentinel\n", encoding="utf-8")
        env = {**_base_env(), **BAD_CONFIG_ENV, "HF_HOME": str(sentinel_home)}
        run_pytest(run, fresh_copy("c"), work, env)
        runs.append(run)

        # (d)
        run = Run("d", "127.0.0.1:8000 已被占用")
        holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            holder.bind(("127.0.0.1", 8000))
            holder.listen()
            run.note = "由本脚本占用"
        except OSError as exc:
            if exc.errno != errno.EADDRINUSE:
                raise
            run.note = "已被其他进程占用"
        try:
            run_pytest(run, fresh_copy("d"), work, _base_env())
        finally:
            holder.close()
        runs.append(run)

        # (e)
        copy = fresh_copy("e")
        env = _base_env()
        wrapper, container, note = _isolation_wrapper(work, copy, env)
        run = Run("e", "只有回环接口的网络环境")
        if wrapper is None:
            run.note = f"{NOT_ISOLATED}（{note}）"
        else:
            run.description += "（docker --network none）" if container else "（unshare -rn）"
            run.note = note
            run_pytest(run, copy, work, env, wrapper, container)
        runs.append(run)

        # (f)
        run = Run("f", "临时测试启动长时间运行的子进程后失败")
        copy = fresh_copy("f")
        (copy / "tests" / "test_zz_check_suite_leftover.py").write_text(LEFTOVER_TEST,
                                                                         encoding="utf-8")
        run_pytest(run, copy, work, _base_env())
        runs.append(run)

        # (g)
        run = Run("g", "8 个代理变量都指向已关闭的本机端口")
        # 绑定但不调用 listen()：连接这个端口被拒绝，并且运行期间其他进程不能占用它。
        closed = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            closed.bind(("127.0.0.1", 0))
            proxy = f"http://127.0.0.1:{closed.getsockname()[1]}"
            run.note = f"代理变量的值为 {proxy}"
            run_pytest(run, fresh_copy("g"), work,
                       {**_base_env(), **dict.fromkeys(PROXY_VARS, proxy)})
        finally:
            closed.close()
        runs.append(run)
    finally:
        _finish_leftovers()
        shutil.rmtree(work, ignore_errors=True)

    return report(runs, root_before == [_tree_state(path) for path in root_files])


def report(runs: list[Run], root_unchanged: bool) -> int:
    failures = []
    reference = runs[0].outcomes
    print("条件 | 退出码 | 通过/失败/错误/跳过 | 耗时（秒） | 结果与 (a) 相同 | 受保护文件不变 | 遗留进程 | 说明")
    for run in runs:
        if run.exit_code is None and run.note.startswith(NOT_ISOLATED):
            print(f"({run.name}) {run.description} | — | — | — | — | — | — | {run.note}")
            continue
        same = run.outcomes == reference
        counts = (f"{run.count('passed')}/{run.count('failure')}/"
                  f"{run.count('error')}/{run.count('skipped')}")
        compared = "不比较" if run.name == "f" else ("是" if same else "否")
        leftover = f"{sorted(run.leftover) or '无'}"
        if run.leftover_containers is not None:
            leftover += f"；容器：{run.leftover_containers or '无'}"
        print(f"({run.name}) {run.description} | {run.exit_code} | {counts} | {run.seconds:.2f} | "
              f"{compared} | {'是' if run.files_unchanged else '否'} | {leftover} | {run.note}")
        problems = []
        if run.name == "f":
            if run.exit_code in (0, None):
                problems.append("临时测试没有使 pytest 失败")
            # conftest 的会话结束钩子发现并结束了遗留的子进程。没有这一行时，子进程没有启动，
            # (f) 就没有检查到 7.12。
            if LEFTOVER_REPORTED not in run.log:
                problems.append(f"pytest 的输出中没有「{LEFTOVER_REPORTED}」")
        else:
            if run.exit_code != 0:
                problems.append(f"退出码为 {run.exit_code}（7.2）")
            if run.count("skipped"):
                problems.append(f"跳过了 {run.count('skipped')} 个测试（7.2）")
            if run.seconds >= TIME_LIMIT_S:
                problems.append(f"耗时 {run.seconds:.2f} 秒，不少于 {TIME_LIMIT_S:g} 秒（7.3）")
            if not run.outcomes:
                problems.append("没有读到 junit 结果")
            elif not same:
                diff = sorted(k for k in set(reference) | set(run.outcomes)
                              if reference.get(k) != run.outcomes.get(k))
                problems.append(f"与 (a) 结果不同的测试（7.10）：{diff}")
        if not run.files_unchanged:
            problems.append(".env、configs/.env.example 或哨兵文件被改变（7.11）")
        if run.leftover:
            problems.append(f"pytest 退出后仍有后代进程：{sorted(run.leftover)}（7.12）")
        if run.leftover_containers:
            problems.append(f"docker run 返回后容器仍存在：{run.leftover_containers}（7.12）")
        if problems:
            failures.append(f"({run.name}) " + "；".join(problems))
            print("  pytest 输出的最后 40 行：")
            print("\n".join("    " + line for line in run.log.splitlines()[-40:]))
    absent, found = _backend_packages_absent()
    print(f".venv-test 中没有 vllm 和 transformers（7.2）：{'是' if absent else '否：' + found}")
    if not absent:
        failures.append(f".venv-test 中能找到：{found}（7.2）")
    print(f"项目根目录的 .env、configs/.env.example 不变（7.11）：{'是' if root_unchanged else '否'}")
    if not root_unchanged:
        failures.append("项目根目录的 .env 或 configs/.env.example 被改变（7.11）")
    if failures:
        print("检查失败：")
        print("\n".join("  " + item for item in failures))
        return 1
    print("全部检查通过。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
