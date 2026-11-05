"""design.md「未核实的内容」第 2 项：hf_xet 传输层出错时的异常类型和分类（2.10 至 2.12）。

为什么要验证：2.10、2.11 要求下载没有得到 HF_Hub 的响应时（包括连接被重置、等待时没有响应）改用
Complete_Copy 或输出无法连接的地址。classify_failure 只把 httpx2.TransportError 和
OfflineModeIsEnabled 判为无法连接（UNREACHABLE）。Xet 存储的文件由 hf_xet 下载，它在传输中出错时
抛出什么类型没有核实。如果结果是 OTHER，有 Complete_Copy 时 Framework 也会退出，不符合 2.10。

用法（在仓库根目录运行；不使用 GPU；需要访问 huggingface.co 和 Xet 的存储服务）：

    .venv/bin/python tests/manual/verify_xet_errors.py

步骤（design.md 第 2 项）：

1. 在子进程中确认 Env_Example 的 MODEL_ID 的 model.safetensors 使用 Xet：
   get_hf_file_metadata(hf_hub_url(MODEL_ID, "model.safetensors")).xet_file_data 不为空。另外输出
   Xet 服务的地址（xet-read-token 回复中的 endpoint，不输出 token）和 hf_xet 的重试、超时设置。
2. 每次运行启动一个故障代理（tests/manual/fault_proxy.py，阈值 50 MB）。
3. 在子进程中用 .venv/bin/python 运行 ensure_model。配置是 Env_Example 的值，HF_HOME 改为空的临时
   目录，HF_TOKEN、HF_ENDPOINT 为空；HTTPS_PROXY、https_proxy、HTTP_PROXY、http_proxy 指向故障代理，
   其他代理变量和 HF_* 变量被删除；HOME 也是临时目录。reset、stall 两种模式各运行两次：Model_Cache
   中没有 Complete_Copy；有版本为 "b" * 40 的 Complete_Copy（用 write_complete_copy 写记录，记录中的
   两个小文件放在该版本的 snapshot 中）。子进程把 classify_failure 换成记录参数的包装函数（分类仍由
   原函数决定），输出它收到的异常的 __cause__ 链（类型名、MRO、信息）、分类结果、DownloadError 的
   信息和用时。每次最多等待 600 秒（tasks.md），到时向子进程发送 SIGTERM。
4. 汇总代理日志中的 CONNECT 目标。子进程有非回环的 TCP 连接，或代理日志中没有 Xet 主机时，说明
   hf_xet 不使用代理变量：脚本停止，以 3 退出（design.md 的备用方法是 docker，本脚本没有实现）。

输出中的 URL 去掉查询参数（预签名地址中有签名），像 JWT 的字符串换成"<token 已省略>"。

退出码：0 表示 4 次运行都符合 2.10、2.11 的预期；1 表示有不符合预期的运行；2 表示本机不能执行
（找不到 .venv/bin/python、hf_xet 不是 1.8.0、第 1 步失败或 model.safetensors 不使用 Xet）；3 表示
hf_xet 不使用代理变量。
"""

import argparse
import ipaddress
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import traceback
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from llm_framework.config import parse_env_text  # noqa: E402
from llm_framework.downloader import DEFAULT_ENDPOINT, write_complete_copy  # noqa: E402

PYTHON = ROOT / ".venv" / "bin" / "python"
PROXY = ROOT / "tests" / "manual" / "fault_proxy.py"
FILENAME = "model.safetensors"
HF_XET_VERSION = "1.8.0"
LIMIT_S = 600.0   # tasks.md 任务 24.3：hf_xet 的超时和重试时间未知，每次运行最多等待 600 秒
SAMPLE_S = 1.0
FAKE_REVISION = "b" * 40
FAKE_FILES = {"config.json": b'{"model_type": "fake"}', "model.safetensors": b"W" * 32}
PROXY_NAMES = ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy")
RUNS = (("reset", False), ("reset", True), ("stall", False), ("stall", True))
POST_TRIP_EVENTS = ("open", "rejected", "held", "upstream_error", "bad_request")

_QUERY_RE = re.compile(r"(https?://[^\s?#\"'<>]+)\?[^\s\"'<>]*")
_JWT_RE = re.compile(r"eyJ[\w-]+\.[\w-]+\.[\w-]+")


def _redact(text: str) -> str:
    return _JWT_RE.sub("<token 已省略>", _QUERY_RE.sub(r"\1?<查询参数已省略>", text))


def _name(cls: type) -> str:
    return f"{cls.__module__}.{cls.__qualname__}"


def _where(exc: BaseException) -> str | None:
    frames = traceback.extract_tb(exc.__traceback__)
    if not frames:
        return None
    path = frames[-1].filename.split("site-packages/")[-1].replace(f"{ROOT}/", "")
    return f"{path}:{frames[-1].lineno}（{frames[-1].name}）"


def _describe_chain(exc: BaseException | None) -> list[dict]:
    """exc 和它的 __cause__ 链（与 classify_failure 查找的顺序相同）。"""
    items, seen = [], set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        item = {"type": _name(type(exc)), "mro": [_name(cls) for cls in type(exc).__mro__],
                "message": _redact(str(exc)), "raised_at": _where(exc)}
        if exc.__context__ is not None and exc.__context__ is not exc.__cause__:
            item["context"] = f"{_name(type(exc.__context__))}: {_redact(str(exc.__context__))}"
        items.append(item)
        exc = exc.__cause__
    return items


# ---- 子进程 ----

def metadata_child(result_path: Path) -> None:
    """第 1 步。HF_HOME 由父进程设为临时目录，没有代理变量。"""
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"  # 与 ensure_model 相同，不发送统计请求
    import importlib.metadata

    import hf_xet
    from huggingface_hub import get_hf_file_metadata, hf_hub_url
    from huggingface_hub.utils import build_hf_headers
    from huggingface_hub.utils._xet import refresh_xet_connection_info

    model_id = os.environ["MODEL_ID"]
    url = hf_hub_url(model_id, FILENAME, endpoint=DEFAULT_ENDPOINT)
    config = dict(iter(hf_xet.XetConfig()))
    result = {"model_id": model_id, "url": url, "xet": None,
              "versions": {name: importlib.metadata.version(name)
                           for name in ("huggingface_hub", "hf_xet", "httpx2")},
              "xet_config": {key: str(value) for key, value in config.items()
                             if key.startswith("client.") and ("retry" in key or "timeout" in key)}}
    try:
        meta = get_hf_file_metadata(url, token=False, endpoint=DEFAULT_ENDPOINT)
        result.update(commit_hash=meta.commit_hash, etag=meta.etag, size=meta.size,
                      location=_redact(meta.location or ""))
        if meta.xet_file_data is not None:
            info = refresh_xet_connection_info(file_data=meta.xet_file_data,
                                               headers=build_hf_headers(token=False))
            result["xet"] = {"file_hash": meta.xet_file_data.file_hash,
                             "refresh_route": _redact(meta.xet_file_data.refresh_route or ""),
                             "endpoint": info.endpoint}
    except Exception as exc:  # noqa: BLE001 — 记录后由父进程判定"本机不能执行"
        result["error"] = _describe_chain(exc)
    result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")


def download_child(result_path: Path) -> None:
    """第 3 步。环境变量由父进程设置。"""
    from llm_framework import config, downloader

    cfg = config.resolve({}, os.environ)
    calls: list[tuple[BaseException, object]] = []
    real_classify = downloader.classify_failure

    def recording_classify(exc):
        kind = real_classify(exc)
        calls.append((exc, kind))
        return kind

    # ensure_model 按模块的全局名称调用 classify_failure，所以包装函数看到它收到的异常。
    downloader.classify_failure = recording_classify
    result = {"started": time.time()}
    start = time.monotonic()
    try:
        result.update(outcome="returned", path=str(downloader.ensure_model(cfg)))
    except downloader.DownloadError as exc:
        result.update(outcome="DownloadError", message=_redact(str(exc)),
                      cause_is_classified=bool(calls) and exc.__cause__ is calls[-1][0])
    except BaseException as exc:  # noqa: BLE001 — app.main 会重新抛出 DownloadError 以外的异常
        result.update(outcome="other", chain=_describe_chain(exc))
    result.update(elapsed=time.monotonic() - start, ended=time.time(),
                  classified=[{"kind": kind.name,
                               "uses_complete_copy": downloader.uses_complete_copy(kind),
                               "chain": _describe_chain(exc)} for exc, kind in calls])
    result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")


# ---- 父进程 ----

def _config_values() -> dict[str, str]:
    """Env_Example 的值（不读取 .env）。"""
    return parse_env_text((ROOT / "configs" / ".env.example").read_text(encoding="utf-8"))


def _child_env(hf_home: Path, home: Path, proxy_url: str | None) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items()
           if not key.upper().startswith(("HF_", "HUGGING_FACE_"))
           and key.lower() not in ("http_proxy", "https_proxy", "all_proxy", "no_proxy")}
    env.update(_config_values())
    env.update({"HOME": str(home), "HF_HOME": str(hf_home), "HF_TOKEN": "", "HF_ENDPOINT": ""})
    if proxy_url:
        env.update({name: proxy_url for name in PROXY_NAMES})
    return env


def _local_time(timestamp: float) -> str:
    return time.strftime("%H:%M:%S", time.localtime(timestamp))


def _print_chain(chain: list[dict], indent: str = "  ") -> None:
    for index, item in enumerate(chain):
        print(f"{indent}[{index}] {item['type']}")
        print(f"{indent}    MRO：{' > '.join(item['mro'])}")
        print(f"{indent}    信息：{item['message']}")
        print(f"{indent}    抛出位置：{item['raised_at']}")
        if "context" in item:
            print(f"{indent}    __context__：{item['context']}")


def _step1(work: Path) -> dict | None:
    """第 1 步。返回结果；本机不能执行时输出原因并返回 None。"""
    step = work / "step1"
    (step / "hf").mkdir(parents=True)
    result_path = step / "result.json"
    print("\n=== 第 1 步：model.safetensors 是否使用 Xet", flush=True)
    try:
        proc = subprocess.run([str(PYTHON), str(Path(__file__).resolve()), "--metadata",
                               str(result_path)], env=_child_env(step / "hf", work / "home", None),
                              cwd=step, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              timeout=120)
    except subprocess.TimeoutExpired:
        print("本机不能执行：第 1 步超过 120 秒没有结束")
        return None
    print(f"子进程的退出码：{proc.returncode}；stderr：{_redact(proc.stderr.strip()) or '无'}")
    if not result_path.exists():
        print("本机不能执行：第 1 步没有输出结果")
        return None
    result = json.loads(result_path.read_text(encoding="utf-8"))
    print(f"MODEL_ID（Env_Example）：{result['model_id']}；URL：{result['url']}")
    print("版本：" + "，".join(f"{name} {version}" for name, version in result["versions"].items()))
    print("hf_xet 的客户端设置（默认值）：" + "，".join(f"{key}={value}"
                                             for key, value in result["xet_config"].items()))
    if "error" in result:
        print("本机不能执行：第 1 步的请求失败：")
        _print_chain(result["error"])
        return None
    print(f"commit：{result['commit_hash']}；ETag：{result['etag']}；大小：{result['size']} 字节；"
          f"location：{result['location']}")
    if result["versions"]["hf_xet"] != HF_XET_VERSION:
        print(f"本机不能执行：hf_xet 不是 {HF_XET_VERSION}")
        return None
    if result["xet"] is None:
        print("本机不能执行：xet_file_data 为空，model.safetensors 不使用 Xet（需要换一个仓库）")
        return None
    print(f"xet_file_data.file_hash：{result['xet']['file_hash']}；refresh_route："
          f"{result['xet']['refresh_route']}；Xet 服务的地址：{result['xet']['endpoint']}")
    return result


def _write_fake_copy(hub: Path, model_id: str) -> Path:
    snapshot = hub / ("models--" + model_id.replace("/", "--")) / "snapshots" / FAKE_REVISION
    snapshot.mkdir(parents=True)
    for name, content in FAKE_FILES.items():
        (snapshot / name).write_bytes(content)
    write_complete_copy(hub, model_id, FAKE_REVISION,
                        {name: len(content) for name, content in FAKE_FILES.items()})
    return snapshot


def _decode_address(text: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    """/proc/net/tcp* 中的地址（按 32 位字的主机字节序写成的十六进制）。"""
    raw = bytes.fromhex(text.split(":")[0])
    words = b"".join(raw[index:index + 4][::-1] for index in range(0, len(raw), 4))
    return ipaddress.ip_address(words)


def _external_tcp_peers(pid: int) -> set[str]:
    """pid 的 TCP socket 中远端不是回环地址的连接。经代理的连接的远端都是 127.0.0.1。"""
    inodes = set()
    try:
        names = os.listdir(f"/proc/{pid}/fd")
    except OSError:
        return set()
    for name in names:
        try:  # 列出目录时用的 fd 等，在 readlink 之前可能已经关闭
            link = os.readlink(f"/proc/{pid}/fd/{name}")
        except OSError:
            continue
        if link.startswith("socket:["):
            inodes.add(link[8:-1])
    peers = set()
    for table in ("tcp", "tcp6"):
        try:
            lines = Path(f"/proc/{pid}/net/{table}").read_text().splitlines()[1:]
        except OSError:
            continue
        for line in lines:
            fields = line.split()
            if fields[9] not in inodes:
                continue
            address = _decode_address(fields[2])
            mapped = getattr(address, "ipv4_mapped", None)
            if not (address.is_loopback or address.is_unspecified or (mapped and mapped.is_loopback)):
                peers.add(f"{address}:{int(fields[2].split(':')[1], 16)}")
    return peers


def _incomplete(hf: Path) -> tuple[int, int]:
    """.incomplete 文件的大小之和与已分配空间之和。"""
    size = allocated = 0
    try:
        for item in hf.rglob("*.incomplete"):
            stat = item.stat()
            size += stat.st_size
            allocated += stat.st_blocks * 512
    except OSError:  # 文件在遍历时被删除
        pass
    return size, allocated


def _tree_size(path: Path) -> int:
    return sum(item.stat().st_size for item in path.rglob("*") if item.is_file()) if path.exists() else 0


def _start_proxy(mode: str, log: Path) -> tuple[subprocess.Popen, int]:
    proc = subprocess.Popen([sys.executable, str(PROXY), "--mode", mode, "--log", str(log)],
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True)
    line = proc.stdout.readline()
    if not line.startswith("PORT "):
        proc.kill()
        proc.wait()
        raise RuntimeError(f"故障代理没有输出端口：{line!r}")
    return proc, int(line.split()[1])


def _stop(proc: subprocess.Popen) -> str:
    """发送 SIGTERM，10 秒内没有退出时发送 SIGKILL。返回说明。"""
    if proc.poll() is not None:
        return f"已自行退出，退出码 {proc.returncode}"
    proc.send_signal(signal.SIGTERM)
    try:
        return f"发送 SIGTERM 后退出，退出码 {proc.wait(10)}"
    except subprocess.TimeoutExpired:
        proc.kill()
        return f"SIGTERM 后 10 秒没有退出，发送 SIGKILL，退出码 {proc.wait()}"


def _segments(path: Path) -> list[str]:
    """输出按换行和回车分段（进度条用回车刷新）。"""
    text = path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""
    return [part.strip() for part in re.split(r"[\r\n]+", text) if part.strip()]


def _xet_log_lines(hf: Path) -> list[str]:
    lines = []
    for log in sorted((hf / "xet" / "logs").glob("*.log")):
        for raw in log.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                record = json.loads(raw)
            except ValueError:
                continue
            if record.get("level") in ("WARN", "ERROR"):
                fields = record.get("fields", {})
                lines.append(_redact(f"{record.get('timestamp')} {record['level']} "
                                     + json.dumps(fields, ensure_ascii=False))[:600])
    return lines


def _checks(with_copy: bool, result: dict | None, stderr: str, fake: Path | None,
            model_id: str) -> list[tuple[str, bool]]:
    """2.10（有 Complete_Copy）或 2.11（没有）的预期，逐项返回 (预期, 是否符合)。"""
    if result is None:
        return [(f"ensure_model 在 {LIMIT_S:g} 秒内结束", False)]
    unreachable = [item["kind"] for item in result["classified"]][-1:] == ["UNREACHABLE"]
    checks = [("classify_failure 返回 UNREACHABLE", unreachable)]
    if with_copy:
        warning = (f"[llm-framework] 警告：无法连接 HF_Hub：{DEFAULT_ENDPOINT}。"
                   f"使用 Model_Cache 中已有的副本（版本 {FAKE_REVISION}）：")
        returned = result["outcome"] == "returned" and Path(result["path"]).resolve() == fake.resolve()
        checks += [("ensure_model 返回 Complete_Copy 的 snapshot 目录（2.10）", returned),
                   ("stderr 有 2.10 的警告，含 HF_Hub 地址", warning in stderr)]
    else:
        prefix = f"[llm-framework] 下载失败：无法连接 HF_Hub：{DEFAULT_ENDPOINT}。"
        checks += [("ensure_model 抛出 DownloadError（Framework 以 1 退出）",
                    result["outcome"] == "DownloadError"),
                   (f"错误信息含无法连接的 HF_Hub 地址（2.11）：{prefix}",
                    result.get("message", "").startswith(prefix))]
    return checks


def _run(mode: str, with_copy: bool, work: Path, model_id: str, xet_host) -> dict:
    """运行一次，输出结果，返回汇总行的数据。"""
    label = f"{mode}，{'有' if with_copy else '没有'} Complete_Copy"
    run_dir = work / f"{mode}-{'copy' if with_copy else 'nocopy'}"
    hf = run_dir / "hf"
    (hf / "hub").mkdir(parents=True)
    fake = _write_fake_copy(hf / "hub", model_id) if with_copy else None
    print(f"\n=== 第 3 步：{label}", flush=True)
    proxy, port = _start_proxy(mode, run_dir / "proxy.jsonl")
    child = None
    status = "子进程已结束"
    peers: set[str] = set()
    biggest = [0, 0]
    try:
        env = _child_env(hf, work / "home", f"http://127.0.0.1:{port}")
        print(f"故障代理：127.0.0.1:{port}，模式 {mode}；HF_HOME={hf}"
              + (f"；Complete_Copy：{fake}" if fake else ""), flush=True)
        with open(run_dir / "child.out", "wb") as out, open(run_dir / "child.err", "wb") as err:
            child = subprocess.Popen([str(PYTHON), str(Path(__file__).resolve()), "--child",
                                      str(run_dir / "result.json")], env=env, cwd=run_dir,
                                     stdin=subprocess.DEVNULL, stdout=out, stderr=err)
            started_wall, started = time.time(), time.monotonic()
            while child.poll() is None:
                if time.monotonic() - started >= LIMIT_S:
                    status = f"{LIMIT_S:g} 秒内没有失败"
                    break
                peers |= _external_tcp_peers(child.pid)
                if peers:
                    status = "子进程有非回环的 TCP 连接（不经过代理）"
                    break
                biggest = [max(old, new) for old, new in zip(biggest, _incomplete(hf))]
                time.sleep(SAMPLE_S)
            waited = time.monotonic() - started
            if child.poll() is None:
                status += f"；{_stop(child)}"
            else:
                status += f"，退出码 {child.returncode}"
    finally:
        if child is not None and child.poll() is None:
            child.kill()
            child.wait()
        proxy_status = _stop(proxy)

    result_path = run_dir / "result.json"
    result = json.loads(result_path.read_text(encoding="utf-8")) if result_path.exists() else None
    events = [json.loads(line) for line in (run_dir / "proxy.jsonl").read_text().splitlines()]
    trip = next((event for event in events if event["event"] == "trip"), None)
    stop = next((event for event in events if event["event"] == "stop"), {})
    stdout, stderr = _segments(run_dir / "child.out"), _segments(run_dir / "child.err")

    print(f"开始 {_local_time(started_wall)}，等待 {waited:.1f} 秒；{status}；故障代理：{proxy_status}")
    if peers:
        print(f"非回环的 TCP 连接：{'、'.join(sorted(peers))}")
    if result is not None:
        print(f"ensure_model 的结果：{result['outcome']}；用时 {result['elapsed']:.1f} 秒"
              + (f"；返回 {result['path']}" if result["outcome"] == "returned" else ""))
        for item in result["classified"]:
            print(f"classify_failure：{item['kind']}；uses_complete_copy：{item['uses_complete_copy']}；"
                  "收到的异常的 __cause__ 链：")
            _print_chain(item["chain"])
        if not result["classified"]:
            print("classify_failure 没有被调用")
        if result["outcome"] == "DownloadError":
            print(f"DownloadError.__cause__ 是 classify_failure 收到的异常：{result['cause_is_classified']}")
            print("DownloadError 的信息：\n  " + result["message"].replace("\n", "\n  "))
        if result["outcome"] == "other":
            print("ensure_model 抛出 DownloadError 以外的异常：")
            _print_chain(result["chain"])
    print("stdout 中 Framework 的行：")
    for line in stdout:
        print(f"  {_redact(line)}")
    framework_err = [line for line in stderr if line.startswith("[llm-framework]")]
    others = [line for line in stderr if not line.startswith("[llm-framework]")]
    print("stderr 中 Framework 的行：" + ("" if framework_err else "无"))
    for line in framework_err:
        print(f"  {_redact(line)}")
    print(f"stderr 的其他内容（共 {len(others)} 段，最后 12 段）：")
    for line in others[-12:]:
        print(f"  {_redact(line)[:300]}")

    by_target: dict[str, dict] = {}
    for event in events:
        if event["event"] == "close":
            entry = by_target.setdefault(event["target"], {"tunnels": 0, "up": 0, "down": 0,
                                                           "ends": Counter()})
            entry["tunnels"] += 1
            entry["up"] += event["up"]
            entry["down"] += event["down"]
            entry["ends"][event["end"]] += 1
    print(f"代理：向下游转发共 {stop.get('down_total')} 字节；"
          + (f"触发于 {_local_time(trip['time'])}（子进程开始后 {trip['time'] - started_wall:.1f} 秒），"
             f"触发时累计 {trip['down_total']} 字节" if trip else "没有触发故障"))
    print("隧道（按目标汇总）：目标 | 隧道数 | 上行字节 | 下行字节 | 结束方式")
    for target, entry in sorted(by_target.items()):
        ends = "，".join(f"{end} ×{count}" for end, count in entry["ends"].items())
        print(f"  {target} | {entry['tunnels']} | {entry['up']} | {entry['down']} | {ends}")
    others_events = Counter(event["event"] for event in events if event["event"] not in
                            ("listen", "open", "close", "trip", "stop", "stalled"))
    print("其他连接事件：" + ("，".join(f"{name} ×{count}" for name, count in others_events.items())
                         or "无"))
    if trip:
        after = [event for event in events
                 if event["time"] >= trip["time"] and event["event"] in POST_TRIP_EVENTS]
        print(f"触发之后的新连接（共 {len(after)} 个，最多列出 60 个）：")
        for event in after[:60]:
            print(f"  +{event['time'] - trip['time']:.1f} 秒 {event['event']} {event['target']}")
    if result is not None and trip:
        print(f"从触发故障到 ensure_model 结束：{result['ended'] - trip['time']:.1f} 秒")
    xet_lines = _xet_log_lines(hf)
    print(f"hf_xet 日志中 WARN、ERROR 的行（共 {len(xet_lines)} 行，最多列出 30 行）：")
    for line in xet_lines[:30]:
        print(f"  {line}")
    print(f"运行中 .incomplete 文件的最大大小：{biggest[0]} 字节（已分配 {biggest[1]} 字节）；"
          f"结束后 hub 目录 {_tree_size(hf / 'hub')} 字节，xet 目录 {_tree_size(hf / 'xet')} 字节")

    targets = {event["target"] for event in events if "target" in event}
    xet_targets = sorted(target for target in targets if xet_host(target.rpartition(":")[0]))
    print(f"CONNECT 的目标：{'、'.join(sorted(targets)) or '无'}；其中 Xet 主机：{'、'.join(xet_targets) or '无'}")
    checks = _checks(with_copy, result, "\n".join(stderr), fake, model_id)
    print("与预期对照：")
    for text, passed in checks:
        print(f"  {'符合' if passed else '不符合'}：{text}")
    kind = result["classified"][-1]["kind"] if result and result["classified"] else "—"
    return {"label": label, "outcome": result["outcome"] if result else status, "kind": kind,
            "elapsed": f"{result['elapsed']:.1f}" if result else f"{waited:.1f}（未结束）",
            "after_trip": f"{result['ended'] - trip['time']:.1f}" if result and trip else "—",
            "down": str(stop.get("down_total")), "matched": all(passed for _, passed in checks),
            "bypass": bool(peers), "xet_targets": xet_targets}


def main() -> int:
    if not PYTHON.exists():
        print(f"本机不能执行：找不到 {PYTHON}")
        return 2
    # 被 SIGTERM 结束时也执行 finally：结束子进程和代理，删除临时目录。
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    model_id = _config_values()["MODEL_ID"]
    work = Path(tempfile.mkdtemp(prefix="llmfw-verify-xet-"))
    (work / "home").mkdir()
    print(f"临时目录：{work}", flush=True)
    rows = []
    try:
        step1 = _step1(work)
        if step1 is None:
            return 2
        cas_host = step1["xet"]["endpoint"].split("://", 1)[-1].split("/", 1)[0]

        def xet_host(host: str) -> bool:
            return host == cas_host or host.endswith(".xethub.hf.co")

        for mode, with_copy in RUNS:
            rows.append(_run(mode, with_copy, work, model_id, xet_host))
            if rows[-1]["bypass"]:
                print("\n第 4 步：子进程不经过故障代理连接外部地址，hf_xet 不使用代理变量。"
                      "按 design.md 应改用 docker 方法（本脚本没有实现）。")
                return 3
    finally:
        home = sorted(str(path.relative_to(work)) for path in (work / "home").rglob("*"))
        count = sum(1 for path in work.rglob("*") if path.is_file())
        size = _tree_size(work)
        entries = sorted(path.name for path in work.iterdir())
        shutil.rmtree(work)
        print(f"\n临时 HOME 中的内容：{'、'.join(home) or '无'}")
        print(f"删除临时目录 {work}：{count} 个文件，共 {size} 字节，顶层为 {'、'.join(entries)}；"
              f"删除后{'仍存在' if work.exists() else '不存在'}。")
    xet_seen = sorted({target for row in rows for target in row["xet_targets"]})
    print(f"\n第 4 步：代理日志中 Xet 主机的 CONNECT：{'、'.join(xet_seen) or '无'}")
    print("\n运行 | ensure_model 的结果 | classify_failure | 用时（秒） | 触发后到结束（秒） | "
          "代理转发的下游字节 | 与 2.10、2.11 的预期")
    for row in rows:
        print(f"{row['label']} | {row['outcome']} | {row['kind']} | {row['elapsed']} | "
              f"{row['after_trip']} | {row['down']} | {'符合' if row['matched'] else '不符合'}")
    if not xet_seen:
        print("代理日志中没有 Xet 主机：hf_xet 不使用代理变量，按 design.md 应改用 docker 方法。")
        return 3
    matched = all(row["matched"] for row in rows)
    print("4 次运行都符合 2.10、2.11 的预期。" if matched else "有不符合 2.10、2.11 预期的运行。")
    return 0 if matched else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="design.md「未核实的内容」第 2 项")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--metadata", type=Path, metavar="RESULT", help="子进程：第 1 步")
    group.add_argument("--child", type=Path, metavar="RESULT", help="子进程：第 3 步")
    args = parser.parse_args()
    if args.metadata:
        metadata_child(args.metadata)
    elif args.child:
        download_child(args.child)
    else:
        sys.exit(main())
