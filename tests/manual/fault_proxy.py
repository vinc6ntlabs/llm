"""本机故障代理：design.md「未核实的内容」第 2 项第 2 步（任务 24.3）。

为什么需要它：2.10、2.11 要求下载没有得到 HF_Hub 的响应时（连接被重置、等待时没有响应）改用
Complete_Copy 或输出无法连接的地址。hf_xet 在传输中出错时抛出什么异常没有核实。本代理在下载进行到
一半时制造这两种故障，tests/manual/verify_xet_errors.py 使用它。

- 只监听 127.0.0.1 的随机端口，只支持 HTTP CONNECT（其他方法回复 405）。只使用标准库。
- 每个隧道记录目标主机、两个方向的字节数和结束方式。日志是 JSON Lines，每行一个事件。
- reset：全部隧道累计向下游（目标主机 → 客户端）转发 threshold 字节后，用 RST 关闭当时的全部隧道
  （SO_LINGER 为 0 后 close）。之后的新连接：读取 CONNECT 请求、记录目标后立即用 RST 关闭，不回复。
- stall：累计转发 threshold 字节后，全部隧道停止转发（两个方向都不再读取），但不关闭连接。之后的
  新连接：读取 CONNECT 请求、记录目标后不回复，也不关闭。这些连接在代理停止时关闭。

用法：

    python tests/manual/fault_proxy.py --mode reset|stall --log <文件> [--threshold <字节数>]
    python tests/manual/fault_proxy.py --self-test

启动后向 stdout 输出一行 `PORT <端口>`，收到 SIGTERM 或 SIGINT 后停止。--self-test 用本机的上游
服务器检查两种模式，退出码 0 表示符合上面的说明。
"""

import argparse
import json
import select
import signal
import socket
import struct
import sys
import threading
import time

THRESHOLD = 50 * 10**6  # 50 MB。与 downloader 的输出相同，1 MB 为 10^6 字节。
POLL_S = 0.2            # 隧道线程检查"已触发"和"停止"的间隔
REQUEST_TIMEOUT_S = 10.0
CONNECT_TIMEOUT_S = 10.0
CHUNK = 65536


def _reset(sock: socket.socket) -> None:
    """SO_LINGER 为 0 时 close() 发送 RST，不发送 FIN。"""
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
    except OSError:
        pass
    sock.close()


def _read_request(client: socket.socket) -> tuple[str, str, bytes]:
    """读取请求头，返回方法、目标和请求头之后已收到的字节。"""
    client.settimeout(REQUEST_TIMEOUT_S)
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = client.recv(4096)
        if not chunk:
            raise ConnectionError("客户端在发送完请求头之前关闭了连接")
        data += chunk
        if len(data) > 65536:
            raise ValueError("请求头超过 65536 字节")
    head, rest = data.split(b"\r\n\r\n", 1)
    parts = head.split(b"\r\n", 1)[0].decode("latin-1").split()
    if len(parts) != 3:
        raise ValueError(f"请求行无效：{parts!r}")
    return parts[0], parts[1], rest


def _reply(client: socket.socket, status: str) -> None:
    """回复一个没有正文的错误状态并关闭连接。客户端已经关闭时忽略错误。"""
    try:
        client.sendall(f"HTTP/1.1 {status}\r\nContent-Length: 0\r\n\r\n".encode())
    except OSError:
        pass
    client.close()


def _split_target(target: str) -> tuple[str, int]:
    host, _, port = target.rpartition(":")
    return host.strip("[]"), int(port)


class FaultProxy:
    def __init__(self, mode: str, threshold: int, log_path: str | None = None):
        self.mode = mode
        self.threshold = threshold
        self.remaining = threshold
        self.down_total = 0
        self.tripped = threading.Event()
        self.stopping = threading.Event()
        self.events: list[dict] = []
        self._budget_lock = threading.Lock()
        self._log_lock = threading.Lock()
        self._log_file = open(log_path, "a", encoding="utf-8") if log_path else None
        self._threads: list[threading.Thread] = []
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(128)
        self.port = self.listener.getsockname()[1]

    def log(self, event: str, **fields) -> None:
        record = {"time": time.time(), "event": event, **fields}
        with self._log_lock:
            self.events.append(record)
            if self._log_file:
                self._log_file.write(json.dumps(record, ensure_ascii=False) + "\n")
                self._log_file.flush()

    def _take(self, size: int, tunnel: int) -> int:
        """返回这次可以向下游转发的字节数。累计达到 threshold 时触发故障，之后总是返回 0。"""
        with self._budget_lock:
            if self.tripped.is_set():
                return 0
            allowed = min(size, self.remaining)
            self.remaining -= allowed
            self.down_total += allowed
            trip = self.remaining == 0
            if trip:
                self.tripped.set()
        if trip:
            self.log("trip", tunnel=tunnel, down_total=self.down_total)
        return allowed

    def serve_forever(self) -> None:
        self.log("listen", port=self.port, mode=self.mode, threshold=self.threshold)
        self.listener.settimeout(POLL_S)
        number = 0
        while not self.stopping.is_set():
            try:
                client, _ = self.listener.accept()
            except (socket.timeout, InterruptedError):
                continue
            number += 1
            thread = threading.Thread(target=self._handle, args=(client, number), daemon=True)
            self._threads.append(thread)
            thread.start()
        self.listener.close()

    def stop(self) -> None:
        """停止接受连接；隧道线程在 POLL_S 秒内关闭各自的连接并写 close 事件。"""
        self.stopping.set()
        for thread in self._threads:
            thread.join(2.0)
        self.log("stop", down_total=self.down_total, tripped=self.tripped.is_set(),
                 connections=len(self._threads))
        if self._log_file:
            self._log_file.close()

    def _handle(self, client: socket.socket, tunnel: int) -> None:
        try:
            method, target, rest = _read_request(client)
        except (OSError, ValueError) as exc:
            self.log("bad_request", id=tunnel, error=f"{type(exc).__name__}: {exc}")
            client.close()
            return
        if method != "CONNECT":
            self.log("bad_request", id=tunnel, error=f"不支持的方法 {method} {target}")
            _reply(client, "405 Method Not Allowed")
            return
        if self.tripped.is_set():
            if self.mode == "reset":
                self.log("rejected", id=tunnel, target=target)
                _reset(client)
            else:
                self.log("held", id=tunnel, target=target)
                self.stopping.wait()
                client.close()
            return
        try:
            upstream = socket.create_connection(_split_target(target), timeout=CONNECT_TIMEOUT_S)
        except (OSError, ValueError) as exc:
            self.log("upstream_error", id=tunnel, target=target, error=f"{type(exc).__name__}: {exc}")
            _reply(client, "502 Bad Gateway")
            return
        self._forward(client, upstream, tunnel, target, rest)

    def _forward(self, client, upstream, tunnel: int, target: str, rest: bytes) -> None:
        up = down = 0
        end = None
        try:
            client.settimeout(None)
            upstream.settimeout(None)
            client.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            self.log("open", id=tunnel, target=target)
            if rest:
                upstream.sendall(rest)
                up += len(rest)
            while end is None and not self.tripped.is_set():
                if self.stopping.is_set():
                    end = "proxy_stop"
                    break
                readable, _, _ = select.select([client, upstream], [], [], POLL_S)
                for sock in readable:
                    data = sock.recv(CHUNK)
                    if not data:
                        end = "client_eof" if sock is client else "upstream_eof"
                        break
                    if sock is upstream:
                        allowed = self._take(len(data), tunnel)
                        if allowed:
                            client.sendall(data[:allowed])
                            down += allowed
                        if allowed < len(data):
                            break  # 已触发
                    elif not self.tripped.is_set():
                        upstream.sendall(data)
                        up += len(data)
        except OSError as exc:
            end = f"error: {type(exc).__name__}: {exc}"
        if end is None:  # 已触发故障
            if self.mode == "reset":
                _reset(client)
                end = "reset"
            else:
                self.log("stalled", id=tunnel, target=target, up=up, down=down)
                self.stopping.wait()
                end = "stalled_until_proxy_stop"
        client.close()
        upstream.close()
        self.log("close", id=tunnel, target=target, up=up, down=down, end=end)


# ---- 自检 ----

def _tunnel_client(proxy_port: int, target_port: int, wait_s: float) -> dict:
    """经代理建立到 target_port 的隧道，读到 EOF、错误或 wait_s 秒没有数据为止。"""
    sock = socket.create_connection(("127.0.0.1", proxy_port), timeout=wait_s)
    status, received, ending = None, 0, "EOF"
    try:
        sock.sendall(f"CONNECT 127.0.0.1:{target_port} HTTP/1.1\r\n"
                     f"Host: 127.0.0.1:{target_port}\r\n\r\n".encode())
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = sock.recv(1)
            if not chunk:
                return {"status": None, "received": 0, "ending": "EOF"}
            head += chunk
        status = head.split(b"\r\n", 1)[0].decode()
        while chunk := sock.recv(CHUNK):
            received += len(chunk)
    except socket.timeout:
        ending = "timeout"
    except OSError as exc:
        ending = type(exc).__name__
    finally:
        sock.close()
    return {"status": status, "received": received, "ending": ending}


def self_test() -> int:
    threshold, payload, wait_s = 100_000, 1_000_000, 2.0
    upstream = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    upstream.bind(("127.0.0.1", 0))
    upstream.listen(16)

    def feed(conn: socket.socket) -> None:
        try:  # 发送 payload 字节后保持连接，直到对方关闭
            conn.sendall(b"x" * payload)
            conn.recv(1)
        except OSError:
            pass
        finally:
            conn.close()

    def serve() -> None:
        while True:
            conn, _ = upstream.accept()
            threading.Thread(target=feed, args=(conn,), daemon=True).start()

    threading.Thread(target=serve, daemon=True).start()
    target = upstream.getsockname()[1]
    ok = True
    for mode in ("reset", "stall"):
        proxy = FaultProxy(mode, threshold)
        threading.Thread(target=proxy.serve_forever, daemon=True).start()
        first = _tunnel_client(proxy.port, target, wait_s)
        second = _tunnel_client(proxy.port, target, wait_s)
        proxy.stop()
        events = [event["event"] for event in proxy.events]
        if mode == "reset":
            expected = {"第一个隧道：200，收到不超过阈值的字节，然后 RST":
                        first["status"] == "HTTP/1.1 200 Connection established"
                        and 0 < first["received"] <= threshold
                        and first["ending"] == "ConnectionResetError",
                        "触发后的新连接：没有回复，RST": second["status"] is None
                        and second["ending"] == "ConnectionResetError",
                        "日志有 trip、rejected": "trip" in events and "rejected" in events}
        else:
            expected = {"第一个隧道：200，正好收到阈值的字节，然后没有数据也没有 EOF":
                        first["status"] == "HTTP/1.1 200 Connection established"
                        and first["received"] == threshold and first["ending"] == "timeout",
                        "触发后的新连接：没有回复，也没有关闭": second["status"] is None
                        and second["ending"] == "timeout",
                        "日志有 trip、stalled、held":
                        all(name in events for name in ("trip", "stalled", "held"))}
        print(f"{mode}：第一个隧道 {first}；触发后的新连接 {second}；事件 {events}")
        for text, passed in expected.items():
            print(f"  {'符合' if passed else '不符合'}：{text}")
            ok = ok and passed
    upstream.close()
    print("自检通过。" if ok else "自检不通过。")
    return 0 if ok else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="本机故障代理（任务 24.3）")
    parser.add_argument("--mode", choices=("reset", "stall"))
    parser.add_argument("--log", help="JSON Lines 日志文件")
    parser.add_argument("--threshold", type=int, default=THRESHOLD,
                        help=f"累计向下游转发多少字节后触发故障（默认 {THRESHOLD}）")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        return self_test()
    if args.mode is None or args.log is None:
        parser.error("需要 --mode 和 --log")
    proxy = FaultProxy(args.mode, args.threshold, args.log)
    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, lambda *_: proxy.stopping.set())
    print(f"PORT {proxy.port}", flush=True)
    proxy.serve_forever()
    proxy.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
