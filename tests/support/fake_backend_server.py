"""Fake_Backend 启动的服务进程（7.4）。只使用标准库。

- GET /health 返回 200（--ready-delay 之前返回 503）。
- POST /v1/chat/completions 返回固定回复 REPLY 的 ChatCompletion JSON；
  stream 为真时用 SSE 分多个数据块返回（chunked 传输），末尾发 "data: [DONE]"；
  --no-done 时不发 "data: [DONE]"（模拟 transformers serve）。

作为脚本运行时监听 127.0.0.1:<--port>，启动时向 stdout 和 stderr 各写一行带时间戳的日志。
测试也可以用 start_in_thread() 在测试进程的线程中启动同样的服务。
参数用 parse_known_args 解析，所以 BACKEND_ARGS 中的任意额外参数都不会使它失败。

行为参数（通过 BACKEND_ARGS 传入，供 Framework 的端到端测试使用）：

- --ready-delay S：启动 S 秒后 /health 才返回 200。
- --exit-after S --exit-code N：启动 S 秒后以退出码 N（默认 0）退出。
- --kill-self SIG：启动 --exit-after 秒（默认 0）后用信号 SIG（例如 SIGKILL 或 9）结束自己。
- --ignore-sigterm：忽略 SIGTERM，只能被 SIGKILL 结束（4.10）。
- --spawn-child：启动一个子进程，它留在本进程的会话和进程组中。
- --spawn-orphan：用双重 fork 加 setsid 启动一个孤儿进程，它脱离本进程的会话和进程组（4.11）。
- --record PATH：把 argv、部分环境变量、PID、子进程 PID 和变为健康的时间写成 JSON。
  时间是 time.monotonic()：Linux 的 CLOCK_MONOTONIC 在全部进程之间相同，测试可以直接比较。
- --reply TEXT：用 TEXT 代替固定回复 REPLY（流式回复只有一个内容块）。第二个 Fake 适配器
  fake-alt 用它返回不同的回复（3.7）。
"""

import argparse
import json
import os
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

REPLY = "fake-backend-reply"
# 流式回复把 REPLY 分成这几块发送。
REPLY_PIECES = ("fake-", "backend-", "reply")
# --record 写入的环境变量。没有设置的写 null。
RECORDED_ENV = ("HF_HUB_OFFLINE", "PYTHONUNBUFFERED", "HF_HOME", "HF_TOKEN",
                "HUGGING_FACE_HUB_TOKEN", "VLLM_NO_USAGE_STATS", "DO_NOT_TRACK",
                "HF_HUB_DISABLE_TELEMETRY")
# --spawn-child、--spawn-orphan 启动的进程。没有被结束时最多运行 600 秒。
_SLEEPER = [sys.executable, "-c", "import time; time.sleep(600)"]


def _signal_arg(value: str) -> int:
    if value.isdigit():
        return int(value)
    name = value.upper()
    return signal.Signals[name if name.startswith("SIG") else "SIG" + name]


def _parser() -> argparse.ArgumentParser:
    # allow_abbrev=False：BACKEND_ARGS 中的 "--no" 等缩写不能被当作这里的参数。
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    parser.add_argument("model_dir", nargs="?")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--no-done", action="store_true")
    parser.add_argument("--ready-delay", type=float, default=0.0)
    parser.add_argument("--exit-after", type=float)
    parser.add_argument("--exit-code", type=int, default=0)
    parser.add_argument("--kill-self", type=_signal_arg)
    parser.add_argument("--ignore-sigterm", action="store_true")
    parser.add_argument("--spawn-child", action="store_true")
    parser.add_argument("--spawn-orphan", action="store_true")
    parser.add_argument("--record")
    parser.add_argument("--reply")
    return parser


def _completion(model: str, reply: str) -> dict:
    return {
        "id": "chatcmpl-fake", "object": "chat.completion", "created": int(time.time()),
        "model": model,
        "choices": [{"index": 0, "finish_reason": "stop",
                     "message": {"role": "assistant", "content": reply}}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }


def _chunk(model: str, delta: dict, finish_reason) -> dict:
    return {
        "id": "chatcmpl-fake", "object": "chat.completion.chunk",
        "created": int(time.time()), "model": model,
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish_reason}],
    }


def _handler_class(no_done: bool, healthy_at: float, reply: str | None):
    pieces = REPLY_PIECES if reply is None else (reply,)

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format, *args):
            pass

        def do_GET(self):
            if self.path == "/health":
                if time.monotonic() < healthy_at:
                    self._send(503, "application/json", b"{}")
                else:
                    self._send(200, "application/json", b"{}")
            else:
                self._send(404, "application/json", b'{"error": "not found"}')

        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            if self.path != "/v1/chat/completions":
                self._send(404, "application/json", b'{"error": "not found"}')
                return
            request = json.loads(body)
            model = request.get("model", "")
            if not request.get("stream"):
                self._send(200, "application/json", json.dumps(_completion(model, "".join(pieces))).encode())
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            events = [_chunk(model, {"role": "assistant", "content": ""}, None)]
            events += [_chunk(model, {"content": piece}, None) for piece in pieces]
            events.append(_chunk(model, {}, "stop"))
            lines = [f"data: {json.dumps(event)}\n\n" for event in events]
            if not no_done:
                lines.append("data: [DONE]\n\n")
            for line in lines:
                data = line.encode()
                self.wfile.write(b"%x\r\n%s\r\n" % (len(data), data))
                self.wfile.flush()
            self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()

        def _send(self, status, content_type, data):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    return Handler


def make_server(port: int = 0, no_done: bool = False, healthy_at: float = 0.0,
                reply: str | None = None) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", port),
                                 _handler_class(no_done, healthy_at, reply))
    server.daemon_threads = True
    return server


def start_in_thread(no_done: bool = False) -> ThreadingHTTPServer:
    """在测试进程的线程中启动服务，监听 127.0.0.1 的随机端口。

    端口为 server.server_address[1]。用完后调用 server.shutdown() 和 server.server_close()。
    """
    server = make_server(0, no_done)
    # 较短的 poll_interval 使 shutdown() 很快返回（默认最多等待 0.5 秒，7.3）。
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05},
                     daemon=True).start()
    return server


def _spawn_orphan() -> int:
    """双重 fork 加 setsid：中间进程退出后，孙进程成为孤儿，并且脱离本进程的会话和进程组。

    返回孙进程的 PID。在启动任何线程和绑定端口之前调用。
    """
    read_fd, write_fd = os.pipe()
    middle = os.fork()
    if middle == 0:
        os.setsid()
        grandchild = os.fork()
        if grandchild == 0:
            os.execv(sys.executable, _SLEEPER)
        os.write(write_fd, str(grandchild).encode())
        os._exit(0)
    os.close(write_fd)
    os.waitpid(middle, 0)
    pid = int(os.read(read_fd, 32))
    os.close(read_fd)
    return pid


def _write_record(path: str, child_pids: list[int], healthy_at: float) -> None:
    record = {"argv": sys.argv, "env": {key: os.environ.get(key) for key in RECORDED_ENV},
              "pid": os.getpid(), "child_pids": child_pids, "healthy_at": healthy_at}
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as file:
        json.dump(record, file)
    # 先写临时文件再改名：测试读到的总是完整的记录。
    os.replace(tmp, path)


def _exit_action(args) -> None:
    if args.kill_self is not None:
        os.kill(os.getpid(), args.kill_self)
    else:
        os._exit(args.exit_code)


def main(argv: list[str]) -> None:
    args, _ = _parser().parse_known_args(argv)
    if args.ignore_sigterm:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    child_pids = []
    if args.spawn_orphan:
        child_pids.append(_spawn_orphan())
    if args.spawn_child:
        child_pids.append(subprocess.Popen(_SLEEPER, stdin=subprocess.DEVNULL).pid)
    healthy_at = time.monotonic() + args.ready_delay
    server = make_server(args.port, args.no_done, healthy_at, args.reply)
    if args.record:
        _write_record(args.record, child_pids, healthy_at)
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S")
    print(f"{stamp} fake-backend stdout: listening on 127.0.0.1:{args.port}", flush=True)
    print(f"{stamp} fake-backend stderr: model_dir={args.model_dir}", file=sys.stderr, flush=True)
    if args.exit_after is not None or args.kill_self is not None:
        timer = threading.Timer(args.exit_after or 0.0, _exit_action, (args,))
        timer.daemon = True
        timer.start()
    server.serve_forever()


if __name__ == "__main__":
    main(sys.argv[1:])
