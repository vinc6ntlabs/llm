"""design.md「未核实的内容」第 3 项：`::` 双栈在不能双栈或没有 IPv6 的环境中的行为（4.7、4.15）。

为什么要验证：4.7 要求不能监听时在下载之前输出 HOST、PORT 和原因，不能只有 traceback；4.15 要求
`::` 在 IPv6 不可用时仍接受 IPv4 连接。本机的内核和网络都支持双栈，所以这些情况只能在容器中模拟。

用法（在仓库根目录运行，不使用 GPU）：

    .venv-test/bin/python tests/manual/verify_dual_stack.py

宿主机部分：在 tempfile.mkdtemp() 创建的临时目录中写情况 A、C 的 seccomp 配置，用 gcc 编译情况 B 的
LD_PRELOAD 库。然后每种情况启动一个容器：公用 docker 设置（镜像 ubuntu:24.04，没有 --init）加这种
情况的参数；容器内用 `--inner <情况> --work <临时目录>` 运行本脚本。最后把结果与 design.md 的预期
逐项对照，删除临时目录。

- A：--network none；seccomp 使 setsockopt(IPPROTO_IPV6, IPV6_V6ONLY) 返回 EPERM。HOST 为 ::。
- B：只用公用设置（design.md 没有规定网络参数）；Framework 进程带 LD_PRELOAD 库，它使
  getsockopt(IPPROTO_IPV6, IPV6_V6ONLY) 读回 1。HOST 为 ::。
- C：--network none；seccomp 使 socket(AF_INET6) 返回 EAFNOSUPPORT。HOST 为 :: 和 ::1。
- D：--network none；all、default、lo 的 disable_ipv6 都为 1。HOST 为 ::1 和 ::。

容器内部分：对每个 HOST，在临时 HF_HOME 中放一个 Complete_Copy，HF_ENDPOINT 指向已关闭的端口，运行
真实的 Framework 进程（tests/support/run_framework.py，BACKEND=fake）。进入 Ready 时经
127.0.0.1:<PORT> 和 [::1]:<PORT> 各发送一个 POST /v1/chat/completions，然后发送 SIGTERM；没有进入
Ready 时，在 Framework 退出后连接这两个地址。结果以一行 JSON 写到 stdout。

退出码：0 表示全部符合预期；1 表示有不符合预期的结果；2 表示本机不能执行（缺少 .venv-test、gcc、
docker 或镜像，或 gcc 编译失败）。
"""

import argparse
import errno
import http.client
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from llm_framework.downloader import write_complete_copy  # noqa: E402
from tests.support.fake_backend_server import REPLY  # noqa: E402

PYTHON = ROOT / ".venv-test" / "bin" / "python"
RUNNER = ROOT / "tests" / "support" / "run_framework.py"
IMAGE = "ubuntu:24.04"
PRELOAD = "v6only_readback.so"
# 与 tests/test_framework_e2e.py 相同的模型和 Complete_Copy。
MODEL_ID = "Org/Tiny-Model"
SHA = "a" * 40
FILES = {"config.json": b'{"model_type": "fake"}', "model.safetensors": b"W" * 32}
READY_RE = re.compile(r"Service 已就绪：API_Base_URL=(\S+?)，模型名称=")
# 等待 Ready 或退出的上限，也是 SIGTERM 后等待退出的上限。正常情况下几秒内结束。
WAIT_S = 20.0
CONTAINER_TIMEOUT_S = 120.0

# 每种情况的 HOST，顺序与 tasks.md 任务 24.2 相同。
HOSTS = {"A": ("::",), "B": ("::",), "C": ("::", "::1"), "D": ("::1", "::")}
# 预期的失败原因（design.md 第 3 项的表）。D 的 :: 预期进入 Ready，不用这个表。
REASONS = {"A": "Operation not permitted", "B": "`::` 不能同时接受 IPv4 连接",
           "C": "Address family not supported by protocol",
           "D": "Cannot assign requested address"}


def _seccomp(syscall: str, errno_ret: int, args: dict[int, int]) -> dict:
    """defaultAction 为 SCMP_ACT_ALLOW；syscall 的第 i 个参数都等于 args[i] 时返回 errno_ret。"""
    return {"defaultAction": "SCMP_ACT_ALLOW", "syscalls": [{
        "names": [syscall], "action": "SCMP_ACT_ERRNO", "errnoRet": errno_ret,
        "args": [{"index": i, "value": v, "op": "SCMP_CMP_EQ"} for i, v in args.items()]}]}


# Linux x86_64：IPPROTO_IPV6 = 41，IPV6_V6ONLY = 26，AF_INET6 = 10，EPERM = 1，EAFNOSUPPORT = 97。
SECCOMP = {"A": _seccomp("setsockopt", errno.EPERM,
                         {1: socket.IPPROTO_IPV6, 2: socket.IPV6_V6ONLY}),
           "C": _seccomp("socket", errno.EAFNOSUPPORT, {0: socket.AF_INET6})}

PRELOAD_SOURCE = r"""/* 情况 B：真实的 getsockopt 成功后，把 IPPROTO_IPV6、IPV6_V6ONLY 的读回值改为 1。 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <netinet/in.h>
#include <sys/socket.h>

int getsockopt(int fd, int level, int name, void *value, socklen_t *length)
{
    int (*real)(int, int, int, void *, socklen_t *) = dlsym(RTLD_NEXT, "getsockopt");
    int rc = real(fd, level, name, value, length);
    if (rc == 0 && level == IPPROTO_IPV6 && name == IPV6_V6ONLY && *length >= sizeof(int))
        *(int *)value = 1;
    return rc;
}
"""


# ---- 容器内部分（--inner） ----

def _environment() -> dict:
    """容器的网络接口和 IPv6 开关（disable_ipv6 为 1 表示关闭）。"""
    conf = Path("/proc/sys/net/ipv6/conf")
    return {"interfaces": sorted(os.listdir("/sys/class/net")),
            "disable_ipv6": {name: (conf / name / "disable_ipv6").read_text().strip()
                             for name in ("all", "default", "lo")}}


def _free_ports(count: int) -> list[int]:
    """同时绑定 count 个 ("127.0.0.1", 0)，所以端口互不相同。容器有自己的网络命名空间，
    这些端口不影响宿主机的 8000 端口。"""
    socks = [socket.socket(socket.AF_INET, socket.SOCK_STREAM) for _ in range(count)]
    try:
        for sock in socks:
            sock.bind(("127.0.0.1", 0))
        return [sock.getsockname()[1] for sock in socks]
    finally:
        for sock in socks:
            sock.close()


def _chat(address: str, port: int) -> str:
    """经 address:port 发送一个 POST /v1/chat/completions，返回结果的说明。"""
    body = json.dumps({"model": MODEL_ID, "messages": [{"role": "user", "content": "hello"}]})
    conn = http.client.HTTPConnection(address, port, timeout=5)
    try:
        conn.request("POST", "/v1/chat/completions", body, {"Content-Type": "application/json"})
        response = conn.getresponse()
        data = response.read()
    except (OSError, http.client.HTTPException) as exc:
        return f"{type(exc).__name__}: {exc}"
    finally:
        conn.close()
    try:
        content = json.loads(data)["choices"][0]["message"]["content"]
    except (ValueError, LookupError, TypeError):
        content = data[:200].decode("utf-8", "replace")
    return f"HTTP {response.status}：{content}"


def _read(stream, name: str, lines: list) -> None:
    for line in iter(stream.readline, ""):
        lines.append((name, line.rstrip("\n")))


def _ready_url(lines: list) -> str | None:
    for name, line in list(lines):
        match = READY_RE.search(line)
        if match and name == "stdout":
            return match.group(1)
    return None


def _run_host(case: str, host: str, run_dir: Path, work: Path) -> dict:
    """在 run_dir 中运行一次 Framework，返回退出码、输出、Ready 和连接结果。"""
    hub = run_dir / "hf" / "hub"
    snapshot = hub / "models--Org--Tiny-Model" / "snapshots" / SHA
    snapshot.mkdir(parents=True)
    for name, content in FILES.items():
        (snapshot / name).write_bytes(content)
    write_complete_copy(hub, MODEL_ID, SHA, {name: len(content) for name, content in FILES.items()})
    port, closed = _free_ports(2)
    # 8 个 Config_Item 都显式设置。Env_File 不存在，所以 Framework 只用这些环境变量。
    env = {"PATH": os.environ["PATH"], "HOME": os.environ["HOME"],
           "HF_TOKEN": "", "HF_ENDPOINT": f"http://127.0.0.1:{closed}",
           "HF_HOME": str(run_dir / "hf"), "MODEL_ID": MODEL_ID, "BACKEND": "fake",
           "BACKEND_ARGS": "", "HOST": host, "PORT": str(port)}
    if case == "B":
        env["LD_PRELOAD"] = str(work / PRELOAD)
    proc = subprocess.Popen(
        [sys.executable, str(RUNNER), str(run_dir / "absent.env")], env=env, cwd=run_dir,
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace")
    lines: list[tuple[str, str]] = []
    readers = [threading.Thread(target=_read, args=(stream, name, lines), daemon=True)
               for stream, name in ((proc.stdout, "stdout"), (proc.stderr, "stderr"))]
    for reader in readers:
        reader.start()
    deadline = time.monotonic() + WAIT_S
    ready_url = None
    while ready_url is None and proc.poll() is None and time.monotonic() < deadline:
        time.sleep(0.1)
        ready_url = _ready_url(lines)
    connections = {address: _chat(address, port) for address in ("127.0.0.1", "::1")}
    sent = None
    if proc.poll() is None:
        # 进入 Ready 时发送 SIGTERM；WAIT_S 秒内既没有进入 Ready 也没有退出时发送 SIGKILL。
        sent = "SIGTERM" if ready_url else "SIGKILL"
        proc.send_signal(signal.SIGTERM if ready_url else signal.SIGKILL)
    try:
        code = proc.wait(WAIT_S)
    except subprocess.TimeoutExpired:
        proc.kill()
        code = proc.wait()
        sent = f"{sent}，{WAIT_S:g} 秒内没有退出，再发送 SIGKILL"
    for reader in readers:
        reader.join(5)
    return {"host": host, "port": port, "hf_endpoint": env["HF_ENDPOINT"], "exit_code": code,
            "ready_url": ready_url or _ready_url(lines), "signal": sent,
            "connections": connections,
            "stdout": [line for name, line in lines if name == "stdout"],
            "stderr": [line for name, line in lines if name == "stderr"]}


def inner(case: str, work: Path) -> None:
    runs = [_run_host(case, host, work / f"{case}-{index}", work)
            for index, host in enumerate(HOSTS[case])]
    print(json.dumps({"environment": _environment(), "runs": runs}, ensure_ascii=False))


# ---- 宿主机部分 ----

def _docker_run(name: str, work: Path) -> list[str]:
    """design.md「未核实的内容」的公用 docker 设置（用户在 2026-11-01 决定去掉 --init）。"""
    return ["docker", "run", "--rm", "--name", name, "--user", f"{os.getuid()}:{os.getgid()}",
            "-v", "/usr:/usr:ro", "-v", f"{ROOT}:{ROOT}:ro", "-v", f"{work}:{work}",
            "-e", f"HOME={work / 'home'}"]


def _case_options(case: str, work: Path) -> list[str]:
    """design.md 第 3 项的表中这种情况在公用设置之外的 docker 参数。"""
    if case in SECCOMP:
        return ["--network", "none", "--security-opt", f"seccomp={work / f'seccomp-{case}.json'}"]
    if case == "D":
        sysctls = [f"net.ipv6.conf.{name}.disable_ipv6=1" for name in ("all", "default", "lo")]
        return ["--network", "none", *(item for value in sysctls for item in ("--sysctl", value))]
    return []  # B：design.md 没有规定网络参数。LD_PRELOAD 由容器内部分设置。


def _cannot_run() -> str | None:
    if not PYTHON.exists():
        return f"找不到 {PYTHON}"
    for tool in ("gcc", "docker"):
        if shutil.which(tool) is None:
            return f"找不到 {tool}"
    image = subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True, text=True,
                           stdin=subprocess.DEVNULL)
    if image.returncode != 0:
        return f"`docker image inspect {IMAGE}` 的退出码为 {image.returncode}：{image.stderr.strip()}"
    return None


def _prepare(work: Path) -> str | None:
    """写 seccomp 配置，编译 LD_PRELOAD 库，创建 HOME 目录。gcc 失败时返回原因。"""
    (work / "home").mkdir()
    for case, profile in SECCOMP.items():
        (work / f"seccomp-{case}.json").write_text(json.dumps(profile, indent=2) + "\n")
    source = work / "v6only_readback.c"
    source.write_text(PRELOAD_SOURCE)
    gcc = subprocess.run(["gcc", "-shared", "-fPIC", "-Wall", "-o", str(work / PRELOAD),
                          str(source)], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    print(f"gcc 的退出码：{gcc.returncode}；输出：{(gcc.stdout + gcc.stderr).strip() or '无'}")
    return None if gcc.returncode == 0 else f"gcc 的退出码为 {gcc.returncode}"


def _checks(case: str, run: dict) -> list[tuple[str, bool]]:
    """design.md 第 3 项的表中这种情况、这个 HOST 的预期，逐项返回 (预期, 是否符合)。"""
    host, port = run["host"], run["port"]
    if case == "D" and host == "::":
        return [("进入 Ready", run["ready_url"] is not None),
                (f"经 127.0.0.1:{port} 的请求得到 Fake_Backend 的回复",
                 run["connections"]["127.0.0.1"] == f"HTTP 200：{REPLY}"),
                ("SIGTERM 后退出码 0", run["signal"] == "SIGTERM" and run["exit_code"] == 0)]
    line = f"[llm-framework] 无法监听：HOST={host}，PORT={port}（原因：{REASONS[case]}）。"
    checks = [("退出码 1", run["exit_code"] == 1), (f"stderr 有一行：{line}", line in run["stderr"])]
    if case in ("A", "B"):
        checks.append(("没有“下载计划”行",
                       not any("下载计划" in text for text in run["stdout"] + run["stderr"])))
    return checks


def _run_case(case: str, work: Path) -> list[list[str]]:
    """启动一个容器运行这种情况的全部 HOST，输出结果，返回汇总表的行。"""
    name = f"llmfw-verify-dual-stack-{os.getpid()}"
    command = [*_docker_run(name, work), *_case_options(case, work), IMAGE, str(PYTHON),
               str(Path(__file__).resolve()), "--inner", case, "--work", str(work)]
    print(f"\n=== 情况 {case}\n命令：{' '.join(command)}", flush=True)
    result = None
    try:
        proc = subprocess.run(command, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", stdin=subprocess.DEVNULL,
                              timeout=CONTAINER_TIMEOUT_S)
        print(f"docker run 的退出码：{proc.returncode}；stderr：{proc.stderr.strip() or '无'}")
        try:
            result = json.loads(proc.stdout)
        except ValueError:
            print(f"错误：stdout 不是 JSON：{proc.stdout!r}")
    except subprocess.TimeoutExpired:
        subprocess.run(["docker", "kill", name], capture_output=True, stdin=subprocess.DEVNULL)
        print(f"错误：容器超过 {CONTAINER_TIMEOUT_S:g} 秒没有结束，已运行 docker kill {name}")
    # --rm 的 docker run 在删除容器之后才返回，所以这时不应再有这个容器。
    leftover = subprocess.run(["docker", "ps", "-aq", "--filter", f"name={name}"],
                              capture_output=True, text=True, check=True,
                              stdin=subprocess.DEVNULL).stdout.split()
    print(f"docker run 返回后的容器：{' '.join(leftover) or '无'}")
    if result is None:
        return [[case, host, "—", "—", "—", "—", "不能判定"] for host in HOSTS[case]]
    env = result["environment"]
    print("容器的网络接口：" + " ".join(env["interfaces"]) + "；disable_ipv6："
          + "，".join(f"{key}={value}" for key, value in env["disable_ipv6"].items()))
    rows = []
    for run in result["runs"]:
        checks = _checks(case, run)
        if leftover:
            checks.append(("docker run 返回后容器不存在", False))
        output = run["stdout"] + run["stderr"]
        print(f"\n--- 情况 {case}，HOST={run['host']}，PORT={run['port']}，"
              f"HF_ENDPOINT={run['hf_endpoint']}")
        print(f"退出码：{run['exit_code']}；Ready：{run['ready_url'] or '否'}；"
              f"发送的信号：{run['signal'] or '无'}；"
              f"“下载计划”行：{'有' if any('下载计划' in text for text in output) else '无'}；"
              f"Traceback：{'有' if any(text.startswith('Traceback') for text in output) else '无'}")
        for address, outcome in run["connections"].items():
            print(f"经 {f'[{address}]' if ':' in address else address}:{run['port']}：{outcome}")
        for stream in ("stdout", "stderr"):
            print(f"{stream}：")
            for text in run[stream]:
                print(f"  {text}")
        print("与预期对照：")
        for text, passed in checks:
            print(f"  {'符合' if passed else '不符合'}：{text}")
        rows.append([case, run["host"], str(run["exit_code"]), "是" if run["ready_url"] else "否",
                     run["connections"]["127.0.0.1"], run["connections"]["::1"],
                     "符合" if all(passed for _, passed in checks) else "不符合"])
    return rows


def main() -> int:
    problem = _cannot_run()
    if problem:
        print(f"本机不能执行：{problem}")
        return 2
    work = Path(tempfile.mkdtemp(prefix="llmfw-verify-dual-stack-"))
    print(f"临时目录：{work}", flush=True)
    try:
        problem = _prepare(work)
        if problem:
            print(f"本机不能执行：{problem}")
            return 2
        rows = [row for case in HOSTS for row in _run_case(case, work)]
    finally:
        entries = sorted(path.name + ("/" if path.is_dir() else "") for path in work.iterdir())
        count = sum(1 for path in work.rglob("*") if path.is_file())
        shutil.rmtree(work)
        print(f"\n删除临时目录 {work}：{count} 个文件，顶层为 {'、'.join(entries)}；"
              f"删除后{'仍存在' if work.exists() else '不存在'}。")
    print("\n情况 | HOST | 退出码 | Ready | 经 127.0.0.1 | 经 [::1] | 与预期")
    for row in rows:
        print(" | ".join(row))
    matched = all(row[-1] == "符合" for row in rows)
    print("全部符合预期。" if matched else "有不符合预期的结果。")
    return 0 if matched else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="design.md「未核实的内容」第 3 项")
    parser.add_argument("--inner", choices=sorted(HOSTS), help="在容器内运行这种情况")
    parser.add_argument("--work", type=Path, help="宿主机部分创建的临时目录（与 --inner 一起使用）")
    args = parser.parse_args()
    if args.inner is None:
        sys.exit(main())
    if args.work is None:
        parser.error("--inner 需要 --work")
    inner(args.inner, args.work)
