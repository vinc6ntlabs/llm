"""Fake_Backend 启动的服务进程（7.4）。只使用标准库。

- GET /health 返回 200。
- POST /v1/chat/completions 返回固定回复 REPLY 的 ChatCompletion JSON；
  stream 为真时用 SSE 分多个数据块返回（chunked 传输），末尾发 "data: [DONE]"；
  --no-done 时不发 "data: [DONE]"（模拟 transformers serve）。

作为脚本运行时监听 127.0.0.1:<--port>，启动时向 stdout 和 stderr 各写一行带时间戳的日志。
测试也可以用 start_in_thread() 在测试进程的线程中启动同样的服务。
参数用 parse_known_args 解析，所以 BACKEND_ARGS 中的任意额外参数都不会使它失败。
"""

import argparse
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

REPLY = "fake-backend-reply"
# 流式回复把 REPLY 分成这几块发送。
REPLY_PIECES = ("fake-", "backend-", "reply")


def _parser() -> argparse.ArgumentParser:
    # allow_abbrev=False：BACKEND_ARGS 中的 "--no" 等缩写不能被当作这里的参数。
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    parser.add_argument("model_dir", nargs="?")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--no-done", action="store_true")
    return parser


def _completion(model: str) -> dict:
    return {
        "id": "chatcmpl-fake", "object": "chat.completion", "created": int(time.time()),
        "model": model,
        "choices": [{"index": 0, "finish_reason": "stop",
                     "message": {"role": "assistant", "content": REPLY}}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }


def _chunk(model: str, delta: dict, finish_reason) -> dict:
    return {
        "id": "chatcmpl-fake", "object": "chat.completion.chunk",
        "created": int(time.time()), "model": model,
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish_reason}],
    }


def _handler_class(no_done: bool):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format, *args):
            pass

        def do_GET(self):
            if self.path == "/health":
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
                self._send(200, "application/json", json.dumps(_completion(model)).encode())
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            events = [_chunk(model, {"role": "assistant", "content": ""}, None)]
            events += [_chunk(model, {"content": piece}, None) for piece in REPLY_PIECES]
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


def make_server(port: int = 0, no_done: bool = False) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", port), _handler_class(no_done))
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


def main(argv: list[str]) -> None:
    args, _ = _parser().parse_known_args(argv)
    server = make_server(args.port, args.no_done)
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S")
    print(f"{stamp} fake-backend stdout: listening on 127.0.0.1:{args.port}", flush=True)
    print(f"{stamp} fake-backend stderr: model_dir={args.model_dir}", file=sys.stderr, flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main(sys.argv[1:])
