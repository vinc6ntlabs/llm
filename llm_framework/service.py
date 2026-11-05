"""Service：在 HOST:PORT 上提供 OpenAI 兼容接口的薄代理（需求 4.1 至 4.4、4.7、4.12 至 4.15）。

Service 自己回答 GET /v1/models，检查 POST /v1/chat/completions 的 model 字段，
然后把请求转发给只监听 127.0.0.1 的 Backend_Process，并把回复原样转发给客户端。
"""

import http.client
import ipaddress
import json
import socket
import socketserver
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

_PREFIX = "[llm-framework] "
_CHAT_PATH = "/v1/chat/completions"
_MODELS_PATH = "/v1/models"


@dataclass(frozen=True)
class BindPlan:
    family: int          # socket.AF_INET 或 socket.AF_INET6
    bind_host: str       # 传给 bind 的地址（等于 HOST）
    v6only: int | None   # AF_INET6 时为 0（:: 双栈）或 1（其他）；AF_INET 时为 None


@dataclass(frozen=True)
class ErrorReply:
    """OpenAI 格式的错误回复。"""

    status: int
    message: str
    code: str
    param: str | None = None

    def body(self) -> bytes:
        return json.dumps({"error": {
            "message": self.message, "type": "invalid_request_error",
            "param": self.param, "code": self.code}}).encode()


class ServiceBindError(OSError):
    """无法在 HOST:PORT 上监听（4.7）。str() 是含 HOST、PORT 和原因的完整错误信息。"""

    def __init__(self, host: str, port: int, reason: str):
        super().__init__(f"{_PREFIX}无法监听：HOST={host}，PORT={port}（原因：{reason}）。")


def resolve_bind(host: str) -> BindPlan:
    """由 HOST 字面量决定地址族和 IPV6_V6ONLY（4.1、4.14、4.15）。不调用 getaddrinfo。

    HOST 已通过 1.19 的校验：含 ":" 的是 IPv6 字面量，其他是 IPv4 字面量。
    """
    if ":" in host:
        v6only = 0 if ipaddress.IPv6Address(host).is_unspecified else 1
        return BindPlan(socket.AF_INET6, host, v6only)
    return BindPlan(socket.AF_INET, host, None)


def format_api_base_url(host: str, port: int) -> str:
    """API_Base_URL（Glossary、4.5）：IPv6 地址加方括号。"""
    if ":" in host:
        return f"http://[{host}]:{port}/v1"
    return f"http://{host}:{port}/v1"


def models_payload(model_id: str, created: int) -> dict:
    """GET /v1/models 的回复：只有 MODEL_ID 一个模型（4.3）。"""
    return {"object": "list", "data": [
        {"id": model_id, "object": "model", "created": created,
         "owned_by": "llm-framework"}]}


def prepare_chat_request(body: bytes, model_id: str,
                         upstream_model: str) -> bytes | ErrorReply:
    """检查请求体，返回转发给 Backend 的请求体，或 OpenAI 格式的错误回复（4.12）。"""
    try:
        request = json.loads(body)
    except ValueError:
        request = None
    if not isinstance(request, dict):
        return ErrorReply(400, "The request body must be a JSON object.", "invalid_request_body")
    model = request.get("model")
    if not isinstance(model, str):
        return ErrorReply(400, "The `model` field must be a string.", "invalid_model", "model")
    if model != model_id:
        return ErrorReply(404, f"The model `{model}` does not exist.", "model_not_found", "model")
    if upstream_model == model_id:
        return body
    request["model"] = upstream_model
    return json.dumps(request).encode()


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128
    allow_reuse_address = True

    def __init__(self, plan: BindPlan, port: int, handler):
        # TCPServer.__init__ 按 address_family 创建 socket，所以要在它之前设置。
        self.address_family = plan.family
        super().__init__((plan.bind_host, port), handler, bind_and_activate=False)

    def server_bind(self):
        # 不调用 HTTPServer.server_bind 中的 socket.getfqdn()：它会做 DNS 反向解析。
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


class Service:
    def __init__(self, host: str, port: int, model_id: str):
        """按 resolve_bind 立即绑定并监听。失败时抛 ServiceBindError（4.7）。

        Ready 之前不调用 serve_forever()，连接在内核队列中等待（4.1）。
        """
        self.model_id = model_id
        self.created = int(time.time())
        self.upstream_port: int | None = None
        self.upstream_model: str | None = None
        self._thread: threading.Thread | None = None
        plan = resolve_bind(host)
        try:
            # _Server 在构造时按地址族创建 socket。内核没有 IPv6 时 socket(AF_INET6) 返回
            # EAFNOSUPPORT（4.7）。这时还没有 self._server，所以不调用 server_close()。
            self._server = _Server(plan, port, _handler_class(self))
        except OSError as exc:
            raise ServiceBindError(host, port, exc.strerror or str(exc)) from exc
        sock = self._server.socket
        try:
            if plan.v6only is not None:
                sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, plan.v6only)
                if plan.v6only == 0 and sock.getsockopt(
                        socket.IPPROTO_IPV6, socket.IPV6_V6ONLY) != 0:
                    raise ServiceBindError(host, port, "`::` 不能同时接受 IPv4 连接")
            self._server.server_bind()
            self._server.server_activate()
        except ServiceBindError:
            self._server.server_close()
            raise
        except OSError as exc:
            self._server.server_close()
            raise ServiceBindError(host, port, exc.strerror or str(exc)) from exc

    def start(self, upstream_port: int, upstream_model: str) -> None:
        """Ready 后在线程中开始接收请求。"""
        self.upstream_port = upstream_port
        self.upstream_model = upstream_model
        # poll_interval 决定 stop() 最多等待多久（默认 0.5 秒），与主线程的 0.1 秒轮询相同。
        self._thread = threading.Thread(target=self._server.serve_forever,
                                        kwargs={"poll_interval": 0.1}, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._thread is not None:
            self._server.shutdown()
            self._thread.join()
            self._thread = None
        self._server.server_close()


def _handler_class(service: Service):
    class Handler(BaseHTTPRequestHandler):
        # HTTP/1.1：BaseHTTPRequestHandler 会自动回应 "Expect: 100-continue"。
        protocol_version = "HTTP/1.1"

        def handle(self):
            try:
                super().handle()
            except (BrokenPipeError, ConnectionResetError):
                # 客户端取消请求：停止读写此连接，不作为服务错误输出 traceback。
                self.close_connection = True

        def log_message(self, format, *args):
            # Framework 自身的消息都以 [llm-framework] 开头；不输出逐个请求的访问日志。
            pass

        def __getattr__(self, name):
            # 其他方法（PUT、DELETE 等）返回 404，不返回 BaseHTTPRequestHandler 默认的 501。
            if name.startswith("do_"):
                return self._not_found
            raise AttributeError(name)

        def do_GET(self):
            if urlsplit(self.path).path == _MODELS_PATH:
                self._send_json(200, json.dumps(
                    models_payload(service.model_id, service.created)).encode())
            else:
                self._not_found()

        def do_POST(self):
            if urlsplit(self.path).path != _CHAT_PATH:
                self._not_found()
                return
            length = self.headers.get("Content-Length")
            if length is None:
                self._send_error(ErrorReply(
                    411, "The Content-Length header is required.", "length_required"), close=True)
                return
            try:
                size = int(length)
                if size < 0:
                    raise ValueError
            except ValueError:
                self._send_error(ErrorReply(
                    400, "The Content-Length header is invalid.", "invalid_content_length"),
                    close=True)
                return
            prepared = prepare_chat_request(
                self.rfile.read(size), service.model_id, service.upstream_model)
            if isinstance(prepared, ErrorReply):
                self._send_error(prepared)
                return
            self._forward(prepared)

        def _forward(self, body: bytes):
            upstream = http.client.HTTPConnection("127.0.0.1", service.upstream_port)
            try:
                try:
                    upstream.request("POST", _CHAT_PATH, body=body,
                                     headers={"Content-Type": "application/json"})
                    response = upstream.getresponse()
                    content_type = response.getheader("Content-Type", "")
                    if not content_type.startswith("text/event-stream"):
                        data = response.read()
                except (OSError, http.client.HTTPException):
                    self._send_error(ErrorReply(
                        502, "The backend is not reachable.", "backend_unavailable"))
                    return
                if content_type.startswith("text/event-stream"):
                    self._stream(response, content_type)
                else:
                    self._send_json(response.status, data, content_type)
            finally:
                # 客户端在流式传输中断开时，关闭上游连接使 Backend 中止生成。
                upstream.close()

        def _stream(self, response, content_type: str):
            # 流式回复用关闭连接表示结束（4.13）。
            self.close_connection = True
            self.send_response(response.status)
            self.send_header("Content-Type", content_type)
            self.send_header("Connection", "close")
            self.end_headers()
            try:
                while True:
                    chunk = response.read1(65536)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    self.wfile.flush()
            except (OSError, http.client.HTTPException):
                pass

        def _not_found(self):
            self._send_error(ErrorReply(
                404, f"Unknown path: {self.command} {urlsplit(self.path).path}", "not_found"),
                close=True)

        def _send_error(self, reply: ErrorReply, close: bool = False):
            # close：请求体没有读取时关闭连接，否则剩下的请求体会被当作下一个请求。
            self._send_json(reply.status, reply.body(), close=close)

        def _send_json(self, status: int, data: bytes,
                       content_type: str = "application/json", close: bool = False):
            self.send_response(status)
            if content_type:
                self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            if close:
                self.close_connection = True
                self.send_header("Connection", "close")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)

    return Handler
