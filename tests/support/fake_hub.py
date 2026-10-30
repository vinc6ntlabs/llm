"""HF_Hub 测试替身（7.5）。

在测试进程的一个线程中运行，监听 127.0.0.1:<随机端口>。只提供 huggingface_hub 2.3.0
用普通 HTTP 下载文件时使用的接口：

- GET /api/models/{repo_id}：返回 id、sha、siblings[].rfilename、siblings[].size。
- HEAD 和 GET /{repo_id}/resolve/{revision}/{path}：返回 X-Repo-Commit、ETag、Content-Length；
  GET 支持 "Range: bytes=N-" 并返回 206。

不返回 X-Xet-Hash、X-Xet-Refresh-Route 和 xet-auth 链接，所以库不使用 Xet 传输；
HEAD 不返回重定向，所以库直接从这个地址下载文件。
"""

import hashlib
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

_RANGE_RE = re.compile(r"bytes=(\d+)-$")


def etag_of(content: bytes) -> str:
    """替身为文件内容返回的 ETag（去掉引号后的值，也是 Model_Cache 中 blob 的文件名）。"""
    return hashlib.sha256(content).hexdigest()


class FakeHub:
    """HF_Hub 替身。repos、status、file_errors、hang 可以在测试中途修改。"""

    def __init__(self):
        # {repo_id: {"sha": 40 位十六进制, "files": {路径: 字节内容}}}
        self.repos: dict[str, dict] = {}
        # 不为空时全部请求返回这个状态码。
        self.status: int | None = None
        # 为真时在 X-Error-Message 中回显请求的 authorization 头。
        self.echo_authorization = False
        # {文件路径: 状态码}：GET 这些文件时返回错误状态码，HEAD 正常。
        self.file_errors: dict[str, int] = {}
        # 为真时接受连接，但不发送任何响应，直到 stop()。
        self.hang = False
        # GET 这些文件时不发送任何响应，直到 stop() 或 reset()；HEAD 正常（2.14：下载中途中断）。
        self.hang_files: set[str] = set()
        # 每个请求的 (方法, 路径, 小写名称的请求头)。
        self.requests: list[tuple[str, str, dict[str, str]]] = []
        # 每个请求到达时的 time.monotonic()，与 requests 一一对应（1.14：输出早于第一个请求）。
        self.request_times: list[float] = []
        self._release = threading.Event()
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler_class())
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._server.server_address[1]}"

    def start(self) -> "FakeHub":
        self._thread.start()
        return self

    def stop(self) -> None:
        self._release.set()
        self._server.shutdown()
        self._server.server_close()
        self._thread.join()

    def reset(self) -> None:
        # 放开 hang 模式下仍在等待的请求处理线程。
        self._release.set()
        self._release = threading.Event()
        self.repos.clear()
        self.status = None
        self.echo_authorization = False
        self.file_errors.clear()
        self.hang = False
        self.hang_files.clear()
        self.requests.clear()
        self.request_times.clear()

    def add_repo(self, repo_id: str, sha: str, files: dict[str, bytes]) -> None:
        self.repos[repo_id] = {"sha": sha, "files": dict(files)}

    def resolve_gets(self) -> list[str]:
        """全部 GET /{repo_id}/resolve/... 请求中的文件路径。"""
        return [path.split("/resolve/", 1)[1].split("/", 1)[1]
                for method, path, _ in self.requests
                if method == "GET" and "/resolve/" in path]

    def _handler_class(self):
        hub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                pass

            def do_GET(self):
                self._handle(send_body=True)

            def do_HEAD(self):
                self._handle(send_body=False)

            def _handle(self, send_body):
                path = urlsplit(self.path).path
                hub.request_times.append(time.monotonic())
                hub.requests.append((self.command, path,
                                     {k.lower(): v for k, v in self.headers.items()}))
                if hub.hang:
                    hub._release.wait()
                    self.close_connection = True
                    return
                if hub.status is not None:
                    message = f"fake-hub-{hub.status}"
                    if hub.echo_authorization:
                        message += f" authorization={self.headers.get('authorization')}"
                    self._send_error(hub.status, message, send_body)
                    return
                if path.startswith("/api/models/"):
                    self._model_info(unquote(path[len("/api/models/"):]), send_body)
                elif "/resolve/" in path:
                    repo_id, rest = path[1:].split("/resolve/", 1)
                    revision, _, file_path = rest.partition("/")
                    self._resolve(unquote(repo_id), unquote(revision), unquote(file_path), send_body)
                else:
                    self._send_error(404, "unknown path", send_body)

            def _model_info(self, repo_id, send_body):
                repo = hub.repos.get(repo_id)
                if repo is None:
                    self._send_error(404, "Repository not found", send_body, "RepoNotFound")
                    return
                body = json.dumps({
                    "id": repo_id, "sha": repo["sha"],
                    "siblings": [{"rfilename": name, "size": len(content)}
                                 for name, content in repo["files"].items()],
                }).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if send_body:
                    self.wfile.write(body)

            def _resolve(self, repo_id, revision, file_path, send_body):
                repo = hub.repos.get(repo_id)
                if repo is None:
                    self._send_error(404, "Repository not found", send_body, "RepoNotFound")
                    return
                if revision not in (repo["sha"], "main"):
                    self._send_error(404, "Revision not found", send_body, "RevisionNotFound")
                    return
                content = repo["files"].get(file_path)
                if content is None:
                    self._send_error(404, "Entry not found", send_body, "EntryNotFound")
                    return
                if send_body and file_path in hub.hang_files:
                    hub._release.wait()
                    self.close_connection = True
                    return
                if send_body and file_path in hub.file_errors:
                    self._send_error(hub.file_errors[file_path], f"fake-hub-file-error {file_path}", True)
                    return
                start = 0
                match = _RANGE_RE.match(self.headers.get("Range", ""))
                if send_body and match:
                    start = min(int(match.group(1)), len(content))
                    self.send_response(206)
                    self.send_header("Content-Range", f"bytes {start}-{len(content) - 1}/{len(content)}")
                else:
                    self.send_response(200)
                self.send_header("X-Repo-Commit", repo["sha"])
                self.send_header("ETag", f'"{etag_of(content)}"')
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(len(content) - start))
                self.end_headers()
                if send_body:
                    self.wfile.write(content[start:])

            def _send_error(self, status, message, send_body, error_code=None):
                body = json.dumps({"error": message}).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("X-Error-Message", message)
                if error_code:
                    self.send_header("X-Error-Code", error_code)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if send_body:
                    self.wfile.write(body)

        return Handler
