"""start.sh 的测试（需求 5.2 至 5.10、8.1 至 8.7，以及 3.8）。

每个测试运行 tmp_path 中的项目副本（tests/support/project_copy.py），不读写项目根目录的
`.env` 和 `.venv/`（7.10、7.11）。pip 只从本地 dummy wheel 目录安装（PIP_NO_INDEX=1），
不访问网络（7.2）。测试适配器 fake-a、fake-b、fake-c 由 tests/support/site/sitecustomize.py 登记。

只检查第 (1) 至 (5) 步的测试把 BACKEND_ARGS 设为 `"`：第 (6) 步启动的 Framework 读完配置后
因 BACKEND_ARGS 无法拆分（3.10）立即以 1 退出，不下载模型。install_info 不拆分 BACKEND_ARGS，
所以第 (4) 步不受影响。

判断 pip 是否运行：每次运行把 PIP_LOG 设为一个新路径，pip 运行时总会创建这个日志文件。
"""

import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from llm_framework.process_tree import live_descendants
from tests.conftest import free_port, kill_process_tree
from tests.support.fake_hub import FakeHub
from tests.support.project_copy import (make_project, precreate_venv, project_env,
                                        venv_site_packages)
from tests.support.wheels import make_wheel

MODEL_ID = "Org/Tiny-Model"
SHA = "c" * 40
FILES = {"config.json": b'{"model_type": "fake"}', "model.safetensors": b"W" * 32}
FAKE_A_SPEC = ["huggingface_hub==2.3.0", "dummy-a==1.0"]
FAKE_A_REQUIREMENTS_ENV = "LLM_FRAMEWORK_TEST_FAKE_A_REQUIREMENTS"
STEP_RE = re.compile(r"^\[start\.sh\] 第 (\d) 步：", re.M)
READY_RE = r"Service 已就绪：API_Base_URL=(\S+?)，模型名称="
# 第 (6) 步的 Framework 立即以 1 退出（见模块说明）。
STOP_AT_STEP_6 = '"'
# 等待某一行输出或进程退出的最长时间。只在测试失败时才会等这么久。
WAIT_S = 30.0


@pytest.fixture(scope="module")
def wheel_dir(tmp_path_factory):
    """本地 dummy wheel：dummy-a 依赖 dummy-dep>=1.0（8.2 的间接依赖）；dummy-dep 有 1.0 和 2.0
    两个版本（8.3：已满足约束的 1.0 不被换成 2.0）。没有 dummy-missing 和 huggingface_hub。"""
    directory = tmp_path_factory.mktemp("wheels")
    make_wheel(directory, "dummy-a", "1.0", ["dummy-dep>=1.0"])
    make_wheel(directory, "dummy-a", "2.0", ["dummy-dep>=1.0"])
    make_wheel(directory, "dummy-b", "1.0")
    make_wheel(directory, "dummy-dep", "1.0")
    make_wheel(directory, "dummy-dep", "2.0")
    return directory


@pytest.fixture(scope="module")
def hub_server():
    server = FakeHub().start()
    yield server
    server.stop()


@pytest.fixture
def hub(hub_server):
    hub_server.reset()
    hub_server.add_repo(MODEL_ID, SHA, FILES)
    yield hub_server
    hub_server.reset()


class Result:
    def __init__(self, completed: subprocess.CompletedProcess, pip_ran: bool):
        self.returncode = completed.returncode
        self.stdout = completed.stdout
        self.stderr = completed.stderr
        self.pip_ran = pip_ran

    @property
    def output(self) -> str:
        return self.stdout + self.stderr

    @property
    def steps(self) -> list[int]:
        """开始执行的步骤编号，按输出顺序。"""
        return [int(number) for number in STEP_RE.findall(self.stdout)]


class Project:
    """tmp_path 中的项目副本。config 是 8 个 Config_Item 中测试要设置的值，用进程环境变量传入
    （1.9：环境变量优先于 `.env`）。"""

    def __init__(self, root: Path, wheel_dir: Path, work: Path):
        self.root = root
        self.wheel_dir = wheel_dir
        self.work = work
        self.state = root / ".venv" / ".llm-framework"
        self.record = self.state / "install-record"
        self.config = {"MODEL_ID": MODEL_ID, "BACKEND": "fake-a", "HOST": "127.0.0.1",
                       "PORT": str(free_port()), "HF_HOME": str(work / "hf"),
                       "BACKEND_ARGS": STOP_AT_STEP_6}
        self._runs = 0

    def env(self, **overrides: str) -> dict[str, str]:
        self._runs += 1
        values = {**self.config, "PIP_LOG": str(self.work / f"pip-{self._runs}.log")}
        values.update(overrides)
        return project_env(self.root, self.wheel_dir, self.work / "pip-cache", **values)

    def run(self, **overrides: str) -> Result:
        env = self.env(**overrides)
        completed = subprocess.run([str(self.root / "start.sh")], cwd=self.root, env=env,
                                   stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                   timeout=120)
        return Result(completed, Path(env["PIP_LOG"]).exists())

    def installed(self, *names: str) -> dict[str, str | None]:
        """用 .venv 的 Python 和 importlib.metadata 查询已安装的版本（没有安装时为 None）。
        -I：不读 PYTHONPATH，只看 .venv 自己的 site-packages 和其中的 .pth 文件。"""
        code = ("import importlib.metadata as m, json, sys\n"
                "def v(n):\n"
                "    try: return m.version(n)\n"
                "    except m.PackageNotFoundError: return None\n"
                "print(json.dumps({n: v(n) for n in sys.argv[1:]}))")
        out = subprocess.run([str(self.root / ".venv" / "bin" / "python"), "-I", "-c", code,
                              *names], stdin=subprocess.DEVNULL, capture_output=True,
                             text=True, check=True, timeout=60).stdout
        return json.loads(out)

    def dist_infos(self) -> list[str]:
        """.venv 自己的 site-packages 中已安装的包（dist-info 目录名）。"""
        return sorted(path.name for path in venv_site_packages(self.root).glob("*.dist-info"))

    def record_lines(self) -> list[str]:
        return self.record.read_text(encoding="utf-8").splitlines()


@pytest.fixture
def project(tmp_path, wheel_dir):
    """有 `.env` 和预先创建的 `.venv` 的项目副本。"""
    root = make_project(tmp_path / "project", env_text="MODEL_ID=Org/From-Env-File\n")
    precreate_venv(root)
    return Project(root, wheel_dir, tmp_path)


@pytest.fixture
def bare_project(tmp_path, wheel_dir):
    """有 `.env`、没有 `.venv` 的项目副本。"""
    root = make_project(tmp_path / "project", env_text="MODEL_ID=Org/From-Env-File\n")
    return Project(root, wheel_dir, tmp_path)


def _failed_at(result: Result, step: int, name: str) -> None:
    """第 step 步失败：以 1 退出，输出步骤名称，没有执行后续步骤（5.7）。"""
    assert result.returncode == 1, result.output
    assert f"[start.sh] 第 {step} 步（{name}）失败：" in result.stderr
    assert result.steps == list(range(1, step + 1)), result.output


def _installed_fake_a(project: Project) -> Result:
    result = project.run()
    assert result.steps == [1, 2, 3, 4, 5, 6], result.output
    assert result.pip_ran
    assert project.record_lines() == ["fake-a", *FAKE_A_SPEC]
    return result


# ---------------------------------------------------------------- 第 (1) 至 (5) 步和失败处理


def test_missing_env_file_prints_cp_command(tmp_path, wheel_dir):
    """验证 5.3、5.7：没有 `.env` 时以非零退出码结束，输出 `cp configs/.env.example .env`，不执行第 (2) 步以后的步骤。

    第一次使用的人最常见的错误就是忘了拷贝配置文件；直接给出要运行的命令，用户不用查文档。
    继续执行会在没有配置的情况下创建 venv 和安装依赖，浪费时间并给出更含糊的错误。
    """
    root = make_project(tmp_path / "project", env_text=None)
    result = Project(root, wheel_dir, tmp_path).run()
    _failed_at(result, 1, "检查 Env_File")
    assert "cp configs/.env.example .env" in result.stderr
    assert not (root / ".venv").exists()


def _python3_stub(bin_dir: Path, version: str | None) -> dict[str, str]:
    """PATH 只含 bin_dir：其中有 start.sh 需要的 bash、env、dirname，version 不为 None 时
    另有一个 python3 替身。替身对 -c 输出 version；被用来创建 venv 时以 3 失败。"""
    bin_dir.mkdir()
    for tool in ("bash", "env", "dirname"):
        (bin_dir / tool).symlink_to(shutil.which(tool))
    if version is not None:
        stub = bin_dir / "python3"
        stub.write_text(f"#!{shutil.which('bash')}\n"
                        f'if [ "$1" = -c ]; then echo {version}; exit 0; fi\n'
                        'echo "python3 stub: $*" >&2\nexit 3\n', encoding="utf-8")
        stub.chmod(0o755)
    return {"PATH": str(bin_dir)}


@pytest.mark.parametrize("version", ["3.10", "3.15", None], ids=["3.10", "3.15", "no-python3"])
def test_unsupported_python_fails(bare_project, tmp_path, version):
    """验证 5.4、5.7：PATH 中没有 python3，或版本是 3.10、3.15 时，第 (2) 步以非零退出码失败，
    输出支持的范围 3.11 至 3.14 和检测结果，不创建 venv。

    vLLM 0.32.0 只支持 3.11 至 3.14。用不支持的版本创建 venv 后，pip 要在下载数 GB 之后才失败；
    提前说明检测到的版本，用户才知道要安装哪个 Python。
    """
    result = bare_project.run(**_python3_stub(tmp_path / "bin", version))
    _failed_at(result, 2, "检查 Python 版本")
    assert "3.11 至 3.14" in result.stderr
    assert (version or "没有找到 python3") in result.stderr
    assert not (bare_project.root / ".venv").exists()


@pytest.mark.parametrize("version", ["3.11", "3.14"])
def test_supported_python_boundaries_pass(bare_project, tmp_path, version):
    """验证 5.4、5.7：python3 为边界版本 3.11、3.14 时第 (2) 步通过，第 (3) 步用这个 python3 创建 venv；
    venv 命令失败时第 (3) 步失败，原因中有退出码，不执行后续步骤。

    范围包括两端：把 3.11 或 3.14 判为不支持，会拒绝能正常运行的环境。
    第 (3) 步必须用第 (2) 步检查过的 python3，否则检查没有意义。
    """
    result = bare_project.run(**_python3_stub(tmp_path / "bin", version))
    _failed_at(result, 3, "准备 Project_Venv")
    assert "python3 stub: -m venv --clear .venv" in result.stderr
    assert "退出码为 3" in result.stderr


@pytest.mark.parametrize("backend, expected", [
    ("", "BACKEND"),
    ("nope", "nope（已登记的名称：basalt, fake-a, fake-b, fake-c, llama, muse, transformers, vllm）"),
], ids=["empty", "unknown"])
def test_unknown_or_empty_backend_fails_at_step_4(project, backend, expected):
    """验证 5.2、5.7、1.10、3.3、3.8：BACKEND 为空或未登记时第 (4) 步失败，输出 Config_Loader 的错误
    （空值的名称；未登记的值和全部已登记的名称，包括测试新登记的适配器），不运行 pip。

    第 (4) 步决定安装哪个 Backend 的依赖。名称写错时继续下去会安装错误的依赖，或者在下载
    数 GB 之后才失败。新登记的适配器不修改 start.sh 也出现在名称列表中（3.8）。
    """
    result = project.run(BACKEND=backend)
    _failed_at(result, 4, "确定所选 Backend")
    assert expected in result.stderr
    assert not result.pip_ran
    assert not project.record.exists()


def test_incomplete_venv_recreated_and_kept_after_install_failure(bare_project):
    """验证 5.2、5.7、5.10：`.venv` 存在但没有 venv-ready 时第 (3) 步重新创建它；离线时第 (5) 步
    因缺少 huggingface_hub 失败，不启动 Framework；失败后 `.venv` 和其中已安装的包保留，
    下一次运行不重新创建 `.venv`。

    上一次创建被中断时留下的 `.venv` 可能不能用，必须重新创建。安装失败（例如网络中断）后
    删除 `.venv` 会使下一次运行重新下载全部依赖（vLLM 和 torch 有数 GB）。
    """
    venv = bare_project.root / ".venv"
    venv.mkdir()
    (venv / "left-over").write_text("x", encoding="utf-8")

    first = bare_project.run()
    _failed_at(first, 5, "安装依赖")
    assert "huggingface_hub" in first.output
    assert not (venv / "left-over").exists()
    assert (bare_project.state / "venv-ready").is_file()
    assert (venv / "bin" / "python").exists()
    assert not bare_project.record.exists()

    # 模拟 Project_Venv 中已经安装的包，再离线运行一次。
    subprocess.run([str(venv / "bin" / "python"), "-m", "pip", "install", "--no-input",
                    "dummy-b==1.0"], env=bare_project.env(), stdin=subprocess.DEVNULL,
                   capture_output=True, check=True, timeout=120)
    (venv / "marker").write_text("x", encoding="utf-8")
    second = bare_project.run()
    _failed_at(second, 5, "安装依赖")
    assert "Project_Venv 和已安装的包保留" in second.stderr
    assert (venv / "marker").exists()
    assert bare_project.installed("dummy-b") == {"dummy-b": "1.0"}


# ---------------------------------------------------------------- Install_Record 和需求 8


def test_install_writes_record_and_reuses_it(project):
    """验证 5.5、5.6、8.2、8.4：第一次运行安装所选 Backend 的条目和它们的间接依赖，版本满足约束，
    不安装另一个 Backend 的依赖，写入内容正确的 Install_Record，不留下临时文件；
    BACKEND 和 Dependency_Spec 都不变时再次运行不运行 pip，Install_Record 不被改写。

    Install_Record 是"依赖已经装好"的唯一依据：内容错了，下一次运行会错误地复用或重新安装。
    复用时不运行 pip，所以离线也能启动，启动也更快。
    """
    _installed_fake_a(project)
    versions = project.installed("huggingface_hub", "dummy-a", "dummy-dep", "dummy-b")
    assert versions["huggingface_hub"] == "2.3.0"
    assert versions["dummy-a"] == "1.0"
    assert versions["dummy-dep"] in ("1.0", "2.0")  # dummy-a 要求 dummy-dep>=1.0
    assert versions["dummy-b"] is None
    assert not (project.state / "install-record.tmp").exists()

    before = project.record.stat()
    second = project.run()
    assert second.steps == [1, 2, 3, 4, 5, 6], second.output
    assert not second.pip_ran
    after = project.record.stat()
    assert (after.st_ino, after.st_mtime_ns) == (before.st_ino, before.st_mtime_ns)


def test_dependency_spec_compared_as_set(project):
    """验证 8.1、8.2、5.5、5.6：条目的顺序和重复次数不同时复用；条目大小写不同、版本不同或
    BACKEND 不同时重新安装；条目从 dummy-a==1.0 变为 dummy-a==2.0 后安装的版本是 2.0。

    升级 Framework 后 Dependency_Spec 的写法可能只是换了顺序，这时重新安装没有必要；
    版本真的变了时必须安装新版本，否则 Framework 用旧依赖运行。
    """
    _installed_fake_a(project)

    project.record.write_text(
        "fake-a\ndummy-a==1.0\nhuggingface_hub==2.3.0\ndummy-a==1.0\n", encoding="utf-8")
    assert not project.run().pip_ran
    assert not project.run(**{FAKE_A_REQUIREMENTS_ENV: "dummy-a==1.0 dummy-a==1.0"}).pip_ran

    project.record.write_text("fake-a\nhuggingface_hub==2.3.0\nDUMMY-A==1.0\n", encoding="utf-8")
    assert project.run().pip_ran
    assert project.record_lines() == ["fake-a", *FAKE_A_SPEC]

    upgraded = project.run(**{FAKE_A_REQUIREMENTS_ENV: "dummy-a==2.0"})
    assert upgraded.pip_ran
    assert project.installed("dummy-a") == {"dummy-a": "2.0"}
    assert project.record_lines() == ["fake-a", "huggingface_hub==2.3.0", "dummy-a==2.0"]

    switched = project.run(BACKEND="fake-b")
    assert switched.pip_ran
    assert project.installed("dummy-b") == {"dummy-b": "1.0"}
    assert project.record_lines() == ["fake-b", "huggingface_hub==2.3.0", "dummy-b==1.0"]


def test_satisfied_packages_are_not_reinstalled(project, tmp_path):
    """验证 8.3、8.2：Dependency_Spec 变为 dummy-a==1.0、dummy-dep>=1.0 后重新安装时，已安装且满足
    约束的包（dummy-dep 1.0，既是条目也是 dummy-a 的依赖；huggingface_hub 2.3.0）不被重新安装，
    版本不变，也不被下载：本地 wheel 目录中已经没有 dummy-dep 1.0，只有更新的 2.0，PIP_NO_INDEX=1。

    vLLM 的依赖闭包有数 GB（torch、CUDA 库）。只因一个条目变化就重新下载或升级全部包，
    升级会很慢，还可能换掉用户环境中正常工作的版本。
    """
    wheels = tmp_path / "own-wheels"
    shutil.copytree(project.wheel_dir, wheels)
    project.wheel_dir = wheels
    assert project.run(**{FAKE_A_REQUIREMENTS_ENV: "dummy-dep==1.0"}).pip_ran
    dep_metadata = venv_site_packages(project.root) / "dummy_dep-1.0.dist-info" / "METADATA"
    before = dep_metadata.stat()
    (wheels / "dummy_dep-1.0-py3-none-any.whl").unlink()

    result = project.run(**{FAKE_A_REQUIREMENTS_ENV: "dummy-a==1.0 dummy-dep>=1.0"})
    assert result.pip_ran
    assert result.steps == [1, 2, 3, 4, 5, 6], result.output
    assert project.installed("dummy-a", "dummy-dep", "huggingface_hub") == {
        "dummy-a": "1.0", "dummy-dep": "1.0", "huggingface_hub": "2.3.0"}
    after = dep_metadata.stat()
    assert (after.st_ino, after.st_mtime_ns) == (before.st_ino, before.st_mtime_ns)
    # huggingface_hub 仍是测试环境中的那一份，没有被安装到 .venv 中。
    assert not [name for name in project.dist_infos() if name.startswith("huggingface_hub")]


def test_failed_install_leaves_no_record(project):
    """验证 8.5、8.6、5.6、5.7：安装失败（fake-c 依赖不存在的包）时第 (5) 步失败，不启动 Framework，
    之前的 Install_Record 已被删除，也没有临时文件；下一次运行即使 BACKEND 和 Dependency_Spec
    与上次成功时相同，也重新安装。

    安装失败时 Project_Venv 中的包可能只装了一部分。如果留下旧的 Install_Record，
    下一次运行会以为依赖已经装好，跳过安装，Framework 再因缺少包而失败。
    """
    _installed_fake_a(project)

    failed = project.run(BACKEND="fake-c")
    _failed_at(failed, 5, "安装依赖")
    assert "dummy-missing" in failed.output
    assert not project.record.exists()
    assert not (project.state / "install-record.tmp").exists()

    again = project.run()
    assert again.pip_ran
    assert project.record_lines() == ["fake-a", *FAKE_A_SPEC]


def signal_group_and_reap(proc: subprocess.Popen, pids: set[int]) -> None:
    """用 SIGKILL 结束 proc 的进程组，并回收其中被 pytest 收养的进程（pytest 是子进程收养者）。"""
    os.killpg(proc.pid, signal.SIGKILL)
    assert proc.wait(WAIT_S) == -signal.SIGKILL
    for pid in pids:
        try:
            os.waitpid(pid, 0)
        except ChildProcessError:
            pass


def test_sigkill_during_install_leaves_no_record(project, hub):
    """验证 8.5、8.6：重新安装时，pip 开始之前 Install_Record 已被删除；pip 等待一个不响应的
    PIP_FIND_LINKS 服务时用 SIGKILL 结束 start.sh 的进程组，之后没有 Install_Record，
    也没有临时文件。

    用户可能在安装中途按 Ctrl-C 或关闭终端，系统也可能直接结束进程。这时包可能只改了一部分；
    只要 Install_Record 不存在，下一次运行就会重新安装，不会使用不完整的依赖。
    """
    _installed_fake_a(project)
    hub.hang = True
    env = project.env(BACKEND="fake-b", PIP_FIND_LINKS=hub.url + "/")
    proc = subprocess.Popen([str(project.root / "start.sh")], cwd=project.root, env=env,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        deadline = time.monotonic() + WAIT_S
        while not hub.requests:
            assert proc.poll() is None, "start.sh 在 pip 请求 PIP_FIND_LINKS 之前就结束了"
            assert time.monotonic() < deadline, "pip 没有请求 PIP_FIND_LINKS"
            time.sleep(0.02)
        assert not project.record.exists()  # 8.5：改变包之前已删除
        pids = live_descendants(proc.pid)
        assert pids, "pip 进程应当在运行"
        signal_group_and_reap(proc, pids)
    finally:
        kill_process_tree(proc)
    assert not project.record.exists()
    assert not (project.state / "install-record.tmp").exists()


def test_record_delete_failure_changes_no_packages(project):
    """验证 8.7、5.7：Install_Record 删除失败（`.venv/.llm-framework` 只读）时第 (5) 步失败并输出原因，
    不运行 pip，Project_Venv 中的包不变。

    删除失败时如果继续安装，Install_Record 会留在一个包已经改变的环境中，描述的却是旧的依赖；
    下一次运行会据此错误地复用。
    """
    _installed_fake_a(project)
    packages = project.dist_infos()
    project.state.chmod(0o555)
    try:
        result = project.run(BACKEND="fake-b")
    finally:
        project.state.chmod(0o755)
    _failed_at(result, 5, "安装依赖")
    assert "无法删除 Install_Record" in result.stderr
    assert not result.pip_ran
    assert project.dist_infos() == packages
    assert project.record_lines() == ["fake-a", *FAKE_A_SPEC]


# ---------------------------------------------------------------- 第 (6) 步


class Running:
    """一个运行中的 start.sh。一个线程逐行读取合并后的 stdout 和 stderr。"""

    def __init__(self, project: Project, *, detached: bool = False, **overrides: str):
        # 用 sh 关闭标准输入后 exec start.sh：PID 不变，start.sh 在没有标准输入时运行（5.2）。
        self.proc = subprocess.Popen(
            ["/bin/sh", "-c", 'exec "$0" <&-', str(project.root / "start.sh")],
            cwd=project.root, env=project.env(**overrides), stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
            start_new_session=detached)
        self.lines: list[str] = []
        self._cond = threading.Condition()
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    def _read(self) -> None:
        for line in iter(self.proc.stdout.readline, ""):
            with self._cond:
                self.lines.append(line.rstrip("\n"))
                self._cond.notify_all()

    def text(self) -> str:
        with self._cond:
            return "\n".join(self.lines)

    def wait_line(self, pattern: str) -> int:
        """等到某一行匹配 pattern，返回它的行号。"""
        regex = re.compile(pattern)
        deadline = time.monotonic() + WAIT_S
        with self._cond:
            while True:
                for index, line in enumerate(self.lines):
                    if regex.search(line):
                        return index
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not self._reader.is_alive():
                    pytest.fail(f"没有等到匹配 {pattern!r} 的输出。输出：\n" + "\n".join(self.lines))
                self._cond.wait(min(remaining, 0.1))

    def wait_exit(self) -> int:
        code = self.proc.wait(WAIT_S)
        self._reader.join(2.0)
        return code

    def close(self) -> None:
        kill_process_tree(self.proc)
        self._reader.join(2.0)
        if not self._reader.is_alive():
            self.proc.stdout.close()


@pytest.fixture
def start(project, hub):
    """启动 start.sh 到第 (6) 步：Framework 从 HF_Hub 替身下载模型并启动 fake-a。"""
    started: list[Running] = []

    def run(backend_args: str, *, detached: bool = False) -> Running:
        running = Running(project, detached=detached, HF_ENDPOINT=hub.url, BACKEND_ARGS=backend_args)
        started.append(running)
        return running

    yield run
    for running in started:
        running.close()


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGINT, signal.SIGHUP],
                         ids=["SIGTERM", "SIGINT", "SIGHUP"])
def test_framework_replaces_start_sh_and_gets_its_signals(start, project, tmp_path, sig):
    """验证 5.2、5.8、5.9、3.8：没有标准输入时，start.sh 按 (1) 至 (6) 的顺序执行步骤，然后 Framework
    进入 Ready；Framework 进程就是 start.sh 的进程（同一个 PID）；向这个 PID 发送 SIGTERM 或
    SIGINT 或 SIGHUP 后，Fake_Backend 结束，start.sh 以 Framework 的退出码 0 结束。新登记的 fake-a
    不修改 start.sh 就能使用。

    用户在终端按 Ctrl-C 或用 kill 停止 ./start.sh 时，信号必须到达 Framework，Framework 才能
    结束 Backend 并释放 GPU 显存和端口；如果 start.sh 是另一个进程，信号可能只结束了脚本。
    """
    record = tmp_path / "record.json"
    running = start(f"--record {shlex.quote(str(record))}")
    ready = running.wait_line(READY_RE)
    step_lines = [running.wait_line(rf"^\[start\.sh\] 第 {n} 步：") for n in range(1, 7)]
    assert step_lines == sorted(step_lines) and step_lines[-1] < ready, running.text()

    pid = running.proc.pid
    cmdline = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")[:-1]
    assert cmdline == [b".venv/bin/python", b"-m", b"llm_framework"]
    backend = json.loads(record.read_text(encoding="utf-8"))
    pids = {backend["pid"], *backend["child_pids"]}
    assert pids <= live_descendants(pid)

    running.proc.send_signal(sig)
    assert running.wait_exit() == 0, running.text()
    assert not pids & live_descendants(os.getpid())


def test_stop_from_another_session(start, project, tmp_path):
    """验证 4.9、4.11：从新终端停止指定项目的后台服务，释放端口并结束后端进程树。"""
    record = tmp_path / "record.json"
    running = start(f"--record {shlex.quote(str(record))}", detached=True)
    running.wait_line(READY_RE)
    backend = json.loads(record.read_text(encoding="utf-8"))
    pids = {backend["pid"], *backend["child_pids"]}
    assert pids <= live_descendants(running.proc.pid)

    def stop(root: Path) -> str:
        return subprocess.run([str(root / "stop.sh")], cwd=tmp_path, check=True,
                              capture_output=True, text=True, timeout=40).stdout

    other = make_project(tmp_path / "other", env_text=None)
    assert "没有正在运行" in stop(other)
    assert running.proc.poll() is None

    (project.root / ".env").unlink()
    assert "Framework 已退出" in stop(project.root)
    assert running.wait_exit() == 0, running.text()
    assert not pids & live_descendants(os.getpid())
    with socket.socket() as listener:
        listener.bind((project.config["HOST"], int(project.config["PORT"])))
    assert "没有正在运行" in stop(project.root)


def test_shutdown_logging_after_terminal_closes():
    """验证 4.9：终端关闭后，停止日志仍允许清理继续，并保留正常退出码。"""
    master, terminal = os.openpty()
    os.close(master)
    try:
        result = subprocess.run(
            [sys.executable, "-c", "import sys; from llm_framework.supervisor import _emit; "
             "_emit(sys.stdout, 'Stopping backend')"],
            stdout=terminal, stderr=subprocess.PIPE, text=True, timeout=10)
    finally:
        os.close(terminal)
    assert result.returncode == 0, result.stderr


def test_stop_llama_without_framework(tmp_path):
    """验证 4.9、4.11：主进程消失后仍能停止本机 llama-server，包括工作目录不是本项目的实例。

    进程名不是 llama-server 的进程保留。
    """
    root = make_project(tmp_path / "project", env_text=None)
    binary = root / ".venv/.llm-framework/llama.cpp-test/build-ON/bin/llama-server"
    binary.parent.mkdir(parents=True)
    shutil.copy2("/bin/sleep", binary)
    launcher = root / ".venv/bin/llama-server"
    launcher.parent.mkdir()
    launcher.symlink_to(binary)
    other_server = tmp_path / "llama-server"
    shutil.copy2("/bin/sleep", other_server)
    unrelated = tmp_path / "sleep-not-llama"
    shutil.copy2("/bin/sleep", unrelated)

    running = []
    try:
        for executable, cwd in ((launcher, root), (launcher, tmp_path),
                                (other_server, tmp_path), (unrelated, root)):
            running.append(subprocess.Popen([executable, "60"], cwd=cwd, start_new_session=True))
        stopped = subprocess.run([str(root / "stop.sh")], cwd=tmp_path, check=True,
                                 capture_output=True, text=True, timeout=40)
        assert "llama-server 已退出" in stopped.stdout
        assert all(proc.wait(timeout=1) == -signal.SIGTERM for proc in running[:3])
        assert running[3].poll() is None
    finally:
        for proc in running:
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=10)


def _run_stop_with_timeouts(root: Path, *, framework_grace_s: float = 0.3,
                            backend_grace_s: float = 0.3,
                            kill_timeout_s: float = 3.0) -> subprocess.CompletedProcess[str]:
    code = (
        "import sys; from pathlib import Path; from llm_framework.stop import main; "
        f"sys.exit(main(Path(sys.argv[1]), framework_grace_s={framework_grace_s}, "
        f"backend_grace_s={backend_grace_s}, kill_timeout_s={kill_timeout_s}))"
    )
    return subprocess.run(
        [sys.executable, "-BES", "-c", code, str(root)],
        cwd=root, capture_output=True, text=True, timeout=30)


def _pid_alive(pid: int) -> bool:
    try:
        text = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return False
    state = text[text.rindex(")") + 2:].split()[0]
    return state not in ("Z", "X")


def test_stop_escalates_sigkill_for_stuck_llama_server(tmp_path):
    """验证 4.9、4.10、4.11：忽略 SIGTERM 的卡死 llama-server 及其子进程会被 stop 升级 SIGKILL 清理，
    不相关进程保持运行。

    原因：CUDA 推理或预填充卡住时 llama-server 可能不响应 SIGTERM；只发 SIGTERM 超时退出会把
    显存和子进程遗留在后台。
    """
    root = make_project(tmp_path / "project", env_text=None)
    stuck = tmp_path / "llama-server"
    stuck.write_text(
        f"#!{sys.executable}\n"
        "import signal, subprocess, sys, time\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        "print(child.pid, flush=True)\n"
        "time.sleep(60)\n",
        encoding="utf-8")
    stuck.chmod(0o755)
    unrelated = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                                 cwd=root, start_new_session=True)
    proc = subprocess.Popen([str(stuck)], cwd=tmp_path, stdout=subprocess.PIPE,
                            text=True, start_new_session=True)
    child_pid = None
    try:
        child_pid = int(proc.stdout.readline().strip())
        assert _pid_alive(child_pid)

        result = _run_stop_with_timeouts(root)
        assert result.returncode == 0, result.stdout + result.stderr
        assert "发送 SIGKILL" in result.stderr
        assert "llama-server 已退出" in result.stdout
        assert proc.wait(timeout=3) == -signal.SIGKILL
        assert not _pid_alive(child_pid)
        assert unrelated.poll() is None
    finally:
        for item in (proc, unrelated):
            if item.poll() is None:
                item.kill()
            item.wait(timeout=10)
        if child_pid is not None and _pid_alive(child_pid):
            os.kill(child_pid, signal.SIGKILL)


def test_stop_cleans_orphaned_backend_after_framework_sigkill(start, project, tmp_path):
    """验证 4.9、4.11：Framework 被 SIGKILL 意外杀死后，本项目遗留的非 llama 后端及其子进程和
    脱离会话的孤儿进程仍能被 stop.sh 完整清理，且其他项目的 stop.sh 不误杀本项目的遗留后端。

    原因：Framework 异常退出时 Backend_Process 处于独立会话，之前只查 llama-server 会漏掉
    vllm/transformers/自定义后端及其工作进程。
    """
    record = tmp_path / "record.json"
    running = start(f"--spawn-child --spawn-orphan --record {shlex.quote(str(record))}",
                    detached=True)
    running.wait_line(READY_RE)
    backend = json.loads(record.read_text(encoding="utf-8"))
    pids = {backend["pid"], *backend["child_pids"]}
    assert len(pids) == 3

    running.proc.kill()
    assert running.wait_exit() == -signal.SIGKILL
    assert all(_pid_alive(pid) for pid in pids)

    other = make_project(tmp_path / "other", env_text=None)
    other_stop = subprocess.run([str(other / "stop.sh")], cwd=tmp_path, check=True,
                                capture_output=True, text=True, timeout=40)
    assert "没有正在运行" in other_stop.stdout
    assert all(_pid_alive(pid) for pid in pids)

    stopped = subprocess.run([str(project.root / "stop.sh")], cwd=tmp_path, check=True,
                             capture_output=True, text=True, timeout=40)
    assert "后端进程 已退出" in stopped.stdout
    assert not any(_pid_alive(pid) for pid in pids)


def test_stop_escalates_hung_framework_and_still_cleans_descendants(tmp_path):
    """验证 4.9、4.10、4.11：即使 Framework 以绝对路径和额外 Python 参数启动并忽略 SIGTERM，
    stop 仍能识别它、升级 SIGKILL，并继续清理它遗留的忽略 SIGTERM 的独立会话子进程。

    原因：之前精确字节匹配 cmdline 会漏掉绝对路径/带参数启动的 Framework，且 Framework 超时后
    直接报错退出，导致 Framework 和后端子进程双双残留。
    """
    root = make_project(tmp_path / "project", env_text=None)
    venv_bin = root / ".venv" / "bin"
    venv_bin.mkdir(parents=True)
    venv_python = venv_bin / "python"
    venv_python.symlink_to(sys.executable)
    (root / "llm_framework" / "__main__.py").write_text(
        "import signal, subprocess, sys, time\n"
        "if sys.argv[1:] == ['stop']:\n"
        "    from llm_framework.stop import main\n"
        "    sys.exit(main())\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "child = subprocess.Popen(\n"
        "    [sys.executable, '-c',\n"
        "     'import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)'],\n"
        "    start_new_session=True)\n"
        "print(child.pid, flush=True)\n"
        "time.sleep(60)\n",
        encoding="utf-8")

    env = dict(os.environ)
    env["PYTHONPATH"] = str(root)
    fw = subprocess.Popen(
        [str(venv_python), "-u", "-m", "llm_framework"],
        cwd=tmp_path, env=env, stdout=subprocess.PIPE, text=True, start_new_session=True)
    child_pid = None
    try:
        child_pid = int(fw.stdout.readline().strip())
        assert _pid_alive(child_pid)

        result = _run_stop_with_timeouts(root)
        assert result.returncode == 0, result.stdout + result.stderr
        assert "Framework 已退出" in result.stdout
        assert "后端进程 已退出" in result.stdout
        assert "发送 SIGKILL" in result.stderr
        assert fw.wait(timeout=3) == -signal.SIGKILL
        assert not _pid_alive(child_pid)
    finally:
        if fw.poll() is None:
            fw.kill()
        fw.wait(timeout=10)
        if child_pid is not None and _pid_alive(child_pid):
            os.kill(child_pid, signal.SIGKILL)


def test_stop_cleans_legacy_vllm_and_transformers_without_framework(tmp_path):
    """验证 4.9、4.11：没有 Framework 和环境标记时，stop.sh 也能清理本项目的 vllm serve、
    transformers serve 和 VLLM::EngineCore 残留，同时保留普通 .venv Python 脚本和其他项目后端。
    """
    root = make_project(tmp_path / "project", env_text=None)
    other = make_project(tmp_path / "other", env_text=None)
    for proj in (root, other):
        vbin = proj / ".venv" / "bin"
        vbin.mkdir(parents=True)
        (vbin / "python").symlink_to(sys.executable)
        for tool in ("vllm", "transformers"):
            script = vbin / tool
            script.write_text("import time; print('ready', flush=True); time.sleep(60)\n",
                              encoding="utf-8")
            script.chmod(0o755)

    worker = tmp_path / "VLLM::EngineCore"
    worker.write_text(
        f"#!{sys.executable}\nimport time; print('ready', flush=True); time.sleep(60)\n",
        encoding="utf-8")
    worker.chmod(0o755)

    proj_env = {**os.environ, "VIRTUAL_ENV": str(root / ".venv")}
    other_env = {**os.environ, "VIRTUAL_ENV": str(other / ".venv")}
    targets = [
        subprocess.Popen([str(root / ".venv/bin/python"), str(root / ".venv/bin/vllm"),
                          "serve", "model"], cwd=root, env=proj_env,
                         stdout=subprocess.PIPE, text=True, start_new_session=True),
        subprocess.Popen([str(root / ".venv/bin/python"), str(root / ".venv/bin/transformers"),
                          "serve", "model"], cwd=root, env=proj_env,
                         stdout=subprocess.PIPE, text=True, start_new_session=True),
        subprocess.Popen([str(worker)], cwd=tmp_path, env=proj_env,
                         stdout=subprocess.PIPE, text=True, start_new_session=True),
    ]
    preserved = [
        subprocess.Popen([str(root / ".venv/bin/python"), "-c",
                          "import time; print('ready', flush=True); time.sleep(60)"],
                         cwd=root, env=proj_env,
                         stdout=subprocess.PIPE, text=True, start_new_session=True),
        subprocess.Popen([str(other / ".venv/bin/python"), str(other / ".venv/bin/vllm"),
                          "serve", "model"], cwd=other, env=other_env,
                         stdout=subprocess.PIPE, text=True, start_new_session=True),
    ]
    try:
        for proc in (*targets, *preserved):
            assert proc.stdout.readline().strip() == "ready"

        stopped = subprocess.run([str(root / "stop.sh")], cwd=tmp_path, check=True,
                                 capture_output=True, text=True, timeout=40)
        assert "后端进程 已退出" in stopped.stdout
        assert all(proc.wait(timeout=3) == -signal.SIGTERM for proc in targets)
        assert all(proc.poll() is None for proc in preserved)
    finally:
        for proc in (*targets, *preserved):
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=10)


def test_stop_stops_inflight_start_script(tmp_path):
    """验证 4.9、4.11：start.sh 尚未进入第 6 步 exec 时，stop.sh 也能停止本项目正在运行的 start.sh
    及其子进程，而不影响其他项目的 start.sh。
    """
    root = make_project(tmp_path / "project", env_text=None)
    other = make_project(tmp_path / "other", env_text=None)
    script_body = (
        "#!/usr/bin/env bash\n"
        "sleep 60 &\n"
        "echo $!\n"
        "wait\n"
    )
    for proj in (root, other):
        (proj / "start.sh").write_text(script_body, encoding="utf-8")
        (proj / "start.sh").chmod(0o755)

    mine = subprocess.Popen(["bash", str(root / "start.sh")], cwd=root,
                            stdout=subprocess.PIPE, text=True, start_new_session=True)
    theirs = subprocess.Popen(["bash", str(other / "start.sh")], cwd=other,
                              stdout=subprocess.PIPE, text=True, start_new_session=True)
    my_child = None
    their_child = None
    try:
        my_child = int(mine.stdout.readline().strip())
        their_child = int(theirs.stdout.readline().strip())
        assert _pid_alive(my_child) and _pid_alive(their_child)

        stopped = subprocess.run([str(root / "stop.sh")], cwd=tmp_path, check=True,
                                 capture_output=True, text=True, timeout=40)
        assert "start.sh 已退出" in stopped.stdout
        assert mine.wait(timeout=3) == -signal.SIGTERM
        assert not _pid_alive(my_child)
        assert theirs.poll() is None and _pid_alive(their_child)
    finally:
        for proc in (mine, theirs):
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=10)
        for pid in (my_child, their_child):
            if pid is not None and _pid_alive(pid):
                os.kill(pid, signal.SIGKILL)


def test_exit_code_is_framework_exit_code(start):
    """验证 5.9：Fake_Backend 提前退出时 Framework 以 1 退出，start.sh 也以 1 结束。

    脚本和服务管理工具（例如 systemd）按 ./start.sh 的退出码判断服务是否异常结束；
    脚本自己的退出码掩盖 Framework 的退出码时，失败会被当作正常结束。
    """
    running = start("--exit-after 0.3 --exit-code 3")
    running.wait_line(r"^\[start\.sh\] 第 6 步：")
    assert running.wait_exit() == 1, running.text()
    assert "退出码 3" in running.text()


@pytest.mark.parametrize("toolkit", ["complete", "missing", "incomplete"])
def test_project_runtime_environment_reaches_backend(project, toolkit):
    """验证 5.2、5.5、5.6：Child tools must use the project environment, not an old system nvcc.

    Without a complete project toolkit, keep the caller's CUDA settings.
    Check both dependency installation and reuse without a GPU or network.
    """
    cuda = venv_site_packages(project.root) / "nvidia" / "cu13"
    if toolkit != "missing":
        (cuda / "bin").mkdir(parents=True)
        nvcc = cuda / "bin" / "nvcc"
        nvcc.write_text("#!/bin/sh\necho project-cuda\n")
        nvcc.chmod(0o755)
    if toolkit == "complete":
        (cuda / "include").mkdir()
        (cuda / "include" / "cuda_runtime.h").touch()
    # Replace only the copied entry point: inspect exactly what the backend inherits.
    (project.root / "llm_framework" / "__main__.py").write_text(
        "import json, os, shutil\n"
        "from llm_framework.supervisor import backend_env\n"
        "env = backend_env(os.environ, '')\n"
        "print('RUNTIME=' + json.dumps({k: env.get(k) for k in "
        "('VIRTUAL_ENV', 'CUDA_HOME', 'CUDA_PATH', 'PATH')}))\n"
        "print('PYTHON=' + str(shutil.which('python')))\n")
    for pip_ran in (True, False):
        result = project.run(CUDA_HOME="/external/cuda", CUDA_PATH="/external/cuda")
        assert result.returncode == 0, result.output
        assert result.pip_ran == pip_ran
        runtime = json.loads(next(line.removeprefix("RUNTIME=")
                                 for line in result.stdout.splitlines()
                                 if line.startswith("RUNTIME=")))
        venv = project.root / ".venv"
        assert runtime["VIRTUAL_ENV"] == str(venv)
        paths = runtime["PATH"].split(os.pathsep)
        assert paths[0] == str(venv / "bin")
        assert f"PYTHON={venv / 'bin' / 'python'}" in result.stdout
        expected_cuda = str(cuda) if toolkit == "complete" else "/external/cuda"
        assert runtime["CUDA_HOME"] == expected_cuda
        assert runtime["CUDA_PATH"] == expected_cuda
        if toolkit == "complete":
            assert paths[1] == str(cuda / "bin")



def test_reuse_repairs_missing_dependency(project):
    """验证 5.5、8.2：An install record must not hide broken dependencies.

    A package removed outside start.sh must be restored before backend startup.
    """
    _installed_fake_a(project)
    metadata = venv_site_packages(project.root) / "dummy_dep-2.0.dist-info"
    shutil.rmtree(metadata)
    result = project.run()
    assert result.pip_ran, result.output
    assert project.installed("dummy-dep") == {"dummy-dep": "2.0"}
    assert project.record_lines() == ["fake-a", *FAKE_A_SPEC]
