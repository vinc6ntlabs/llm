"""Service 代理的测试（需求 4.1 至 4.5、4.7、4.12 至 4.15）。

请求处理的测试在本进程的线程中启动 Fake_Backend 服务（tests/support/fake_backend_server.py）
作为上游，用 openai 客户端或 http.client 访问 Service。全部连接只经过回环地址；
IPv6 测试需要 IPv6 回环地址 ::1，没有时测试失败，不跳过（7.2）。
"""

import errno
import http.client
import json
import os
import socket
import socketserver
from contextlib import contextmanager

import openai
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from llm_framework.config import is_valid_host
from llm_framework.service import (ErrorReply, Service, ServiceBindError, format_api_base_url,
                                   models_payload, prepare_chat_request, resolve_bind)
from tests.conftest import free_port
from tests.support import fake_backend_server
from tests.support.fake_backend_server import REPLY

MODEL_ID = "Org/Tiny-Model"
# transformers 适配器的 upstream_model 是本地 snapshot 目录（3.4）。
SNAPSHOT_DIR = "/cache/models--Org--Tiny-Model/snapshots/0123456789abcdef"
MESSAGES = [{"role": "user", "content": "hello"}]

_JSON_VALUES = st.recursive(
    st.none() | st.booleans() | st.integers()
    | st.floats(allow_nan=False, allow_infinity=False) | st.text(max_size=8),
    lambda children: (st.lists(children, max_size=3)
                      | st.dictionaries(st.text(max_size=5), children, max_size=3)),
    max_leaves=8)


@pytest.fixture
def backend():
    server = fake_backend_server.start_in_thread()
    yield server.server_address[1]
    server.shutdown()
    server.server_close()


@pytest.fixture
def backend_no_done():
    server = fake_backend_server.start_in_thread(no_done=True)
    yield server.server_address[1]
    server.shutdown()
    server.server_close()


@contextmanager
def running_service(upstream_port: int, host: str = "127.0.0.1",
                    upstream_model: str = MODEL_ID):
    """在临时端口上启动 Service，返回端口。"""
    port = free_port()
    service = Service(host, port, MODEL_ID)
    service.start(upstream_port, upstream_model)
    try:
        yield port
    finally:
        service.stop()


@contextmanager
def openai_client(port: int):
    # trust_env=False：用户环境中的代理设置不能把回环请求转到别的主机（7.10）。
    client = openai.OpenAI(base_url=format_api_base_url("127.0.0.1", port),
                           api_key="unused", max_retries=0, timeout=10,
                           http_client=openai.DefaultHttpx2Client(trust_env=False))
    with client:
        yield client


def _request(port: int, method: str, path: str, body: bytes | None = None,
             content_length: bool = True):
    """用 http.client 发送一个请求，返回 (状态码, 解码后的 JSON)。"""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.putrequest(method, path)
        conn.putheader("Content-Type", "application/json")
        if body is not None and content_length:
            conn.putheader("Content-Length", str(len(body)))
        conn.endheaders()
        if body is not None:
            conn.send(body)
        response = conn.getresponse()
        return response.status, json.loads(response.read())
    finally:
        conn.close()


def _assert_openai_error(payload: dict) -> dict:
    error = payload["error"]
    assert set(error) == {"message", "type", "param", "code"}
    assert isinstance(error["message"], str) and error["message"]
    assert error["type"] == "invalid_request_error"
    assert isinstance(error["code"], str) and error["code"]
    return error


# Feature: llm-execution-framework, Property 12: 模型列表只含 MODEL_ID
@settings(max_examples=100)
@given(model_id=st.text(), created=st.integers(min_value=0, max_value=2**40))
def test_property_12_models_payload_only_has_model_id(model_id, created):
    """验证 4.3：GET /v1/models 的回复经 JSON 编码再解码后，是只有 MODEL_ID 一个模型的列表。

    客户端（例如 OpenAI 兼容的工具）常用这个列表选择模型名称。列表中出现其他名称时，
    用户可能选中它，然后每个请求都因模型名不匹配而失败。
    """
    decoded = json.loads(json.dumps(models_payload(model_id, created)))
    assert decoded["object"] == "list"
    assert len(decoded["data"]) == 1
    assert decoded["data"][0]["id"] == model_id
    assert decoded["data"][0]["object"] == "model"


# Feature: llm-execution-framework, Property 13: 请求模型名检查
@settings(max_examples=100)
@given(data=st.data(), model_id=st.text(max_size=12), upstream_model=st.text(max_size=12),
       others=st.dictionaries(st.text(max_size=8).filter(lambda key: key != "model"),
                              _JSON_VALUES, max_size=4))
def test_property_13_prepare_chat_request_checks_model(data, model_id, upstream_model, others):
    """验证 4.12：请求的模型名等于 MODEL_ID 时，转发的请求只把 model 换成 upstream_model，
    其他字段不变；不等时返回 404 错误，错误信息含请求的模型名。

    字段被改动时 Backend 会按与客户端请求不同的参数生成；模型名不匹配时不报错，
    客户端会以为自己在调用另一个模型。错误信息含模型名，用户才能看出是哪个名称写错了。
    """
    model = data.draw(st.one_of(st.just(model_id), st.text(max_size=12)), label="model")
    request = dict(others, model=model)
    result = prepare_chat_request(json.dumps(request).encode(), model_id, upstream_model)
    if model == model_id:
        assert isinstance(result, bytes)
        assert json.loads(result) == dict(request, model=upstream_model)
    else:
        assert isinstance(result, ErrorReply)
        assert result.status == 404
        assert model in result.message


_IPV4_HOSTS = st.ip_addresses(v=4).map(lambda address: (str(address), False))
_IPV6_HOSTS = st.ip_addresses(v=6).flatmap(
    lambda address: st.sampled_from([(str(address), True), (address.exploded, True)]))


# Feature: llm-execution-framework, Property 16: API_Base_URL 格式
@settings(max_examples=100)
@given(host=st.one_of(_IPV4_HOSTS, _IPV6_HOSTS), port=st.integers(1, 65535))
def test_property_16_api_base_url_format(host, port):
    """验证 4.5：IPv6 地址的 API_Base_URL 写成 http://[<HOST>]:<PORT>/v1，IPv4 地址不加方括号。

    Framework 在 Ready 时输出这个地址，用户直接把它复制到客户端中。IPv6 地址不加方括号时，
    地址中的 ":" 与端口分隔符混在一起，客户端无法解析这个 URL。
    """
    host, is_ipv6 = host
    assert is_valid_host(host)
    if is_ipv6:
        assert format_api_base_url(host, port) == f"http://[{host}]:{port}/v1"
    else:
        assert format_api_base_url(host, port) == f"http://{host}:{port}/v1"


def test_models_list_only_has_model_id(backend):
    """验证 4.2、4.3：openai 客户端的 models.list() 只读到 MODEL_ID 一个模型。

    transformers serve 自己的 /v1/models 会列出本机缓存中的全部模型（设计决定 2），
    所以这个接口必须由 Service 回答，用户看到的才是实际运行的那个模型。
    """
    with running_service(backend) as port, openai_client(port) as client:
        models = client.models.list()
    assert [model.id for model in models.data] == [MODEL_ID]


@pytest.mark.parametrize("upstream_model", [MODEL_ID, SNAPSHOT_DIR])
def test_chat_completion_non_stream(backend, upstream_model):
    """验证 4.4：非流式请求经 Service 转发，openai 客户端读到 Fake_Backend 的固定回复。

    upstream_model 为本地目录时（transformers 适配器），转发的请求中 model 被换成这个目录，
    所以 Fake_Backend 回显的 model 是该目录。不替换时 transformers serve 会拒绝请求（4.12 的设计）。
    """
    with (running_service(backend, upstream_model=upstream_model) as port,
          openai_client(port) as client):
        completion = client.chat.completions.create(model=MODEL_ID, messages=MESSAGES)
    assert completion.choices[0].message.content == REPLY
    assert completion.model == upstream_model


@pytest.mark.parametrize("fixture_name", ["backend", "backend_no_done"])
def test_chat_completion_stream_reads_all_chunks(request, fixture_name):
    """验证 4.13：流式请求时 openai 客户端读完全部数据块，包括流末尾没有 `data: [DONE]` 的情况。

    transformers serve 的流末尾不发 [DONE]（设计决定 2），客户端靠连接结束判断流结束。
    Service 不逐块转发或不关闭连接时，客户端会一直等待或丢失回复的一部分。
    """
    upstream_port = request.getfixturevalue(fixture_name)
    with running_service(upstream_port) as port, openai_client(port) as client:
        stream = client.chat.completions.create(model=MODEL_ID, messages=MESSAGES, stream=True)
        pieces = [chunk.choices[0].delta.content or "" for chunk in stream if chunk.choices]
    assert "".join(pieces) == REPLY
    assert len([piece for piece in pieces if piece]) == len(fake_backend_server.REPLY_PIECES)


def test_wrong_model_name_gives_not_found(backend):
    """验证 4.12：请求的模型名不等于 MODEL_ID 时，openai 客户端得到 NotFoundError，
    错误信息含请求的模型名。

    用户把模型名写错时，要从错误信息中看出写错的是哪个名称；Service 不检查时，
    vLLM 和 transformers serve 返回的错误不同（设计决定 2），切换 Backend 后行为会改变。
    """
    with running_service(backend) as port, openai_client(port) as client:
        with pytest.raises(openai.NotFoundError) as info:
            client.chat.completions.create(model="Other/Model-Name", messages=MESSAGES)
    assert info.value.status_code == 404
    assert "Other/Model-Name" in str(info.value)
    assert info.value.body["code"] == "model_not_found"


@pytest.mark.parametrize("body", [b"not json", b"[1, 2]", b'"text"', b"\xff\xfe"])
def test_body_not_json_object_gives_400(backend, body):
    """验证 4.4、4.12：请求体不是 JSON 对象时返回 400，回复是 OpenAI 格式的错误。

    Service 必须先解析请求体才能检查模型名（4.12）。解析失败时要给客户端一个它能读懂的错误，
    而不是断开连接或返回 Python 的异常信息。
    """
    with running_service(backend) as port:
        status, payload = _request(port, "POST", "/v1/chat/completions", body)
    assert status == 400
    _assert_openai_error(payload)


@pytest.mark.parametrize("body", [b'{"messages": []}', b'{"model": 1, "messages": []}'])
def test_missing_string_model_gives_400(backend, body):
    """验证 4.12：请求体中没有字符串 model 时返回 400，错误的 param 为 model。

    没有模型名时无法按 4.12 检查；把请求原样转发会让不同 Backend 给出不同的行为。
    """
    with running_service(backend) as port:
        status, payload = _request(port, "POST", "/v1/chat/completions", body)
    assert status == 400
    assert _assert_openai_error(payload)["param"] == "model"


def test_missing_content_length_gives_411(backend):
    """验证 4.4：没有 Content-Length 时返回 411，回复是 OpenAI 格式的错误。

    Service 要读取完整的请求体才能检查模型名；没有长度时它无法知道请求体在哪里结束。
    """
    with running_service(backend) as port:
        status, payload = _request(port, "POST", "/v1/chat/completions", b"",
                                   content_length=False)
    assert status == 411
    _assert_openai_error(payload)


def test_backend_unreachable_gives_502():
    """验证 4.4：Backend 无法连接时返回 502，回复是 OpenAI 格式的错误。

    客户端要能区分"请求有错"和"后端不可用"；返回 OpenAI 格式时 openai 客户端能显示原因。
    """
    with running_service(free_port()) as port:
        body = json.dumps({"model": MODEL_ID, "messages": MESSAGES}).encode()
        status, payload = _request(port, "POST", "/v1/chat/completions", body)
    assert status == 502
    _assert_openai_error(payload)


@pytest.mark.parametrize("method, path", [
    ("GET", "/v1/unknown"), ("POST", "/v1/completions"), ("GET", "/v1/chat/completions"),
    ("DELETE", "/v1/models"), ("GET", "/health")])
def test_other_paths_give_404(backend, method, path):
    """验证 4.2：只提供 /v1/models 和 /v1/chat/completions，其他路径和方法返回 OpenAI 格式的 404。

    Service 不把请求转发到 Backend 的其他接口（例如 transformers serve 的 /reset），
    所以 HOST:PORT 上不会暴露 Backend 的管理接口（设计决定 2）。
    """
    with running_service(backend) as port:
        status, payload = _request(port, method, path)
    assert status == 404
    _assert_openai_error(payload)


@pytest.mark.parametrize("host, family, v6only", [
    ("127.0.0.1", socket.AF_INET, None),
    ("0.0.0.0", socket.AF_INET, None),
    ("192.168.1.10", socket.AF_INET, None),
    ("::1", socket.AF_INET6, 1),
    ("fe80::1", socket.AF_INET6, 1),
    ("::", socket.AF_INET6, 0),
    ("0:0:0:0:0:0:0:0", socket.AF_INET6, 0),
    ("::0", socket.AF_INET6, 0),
])
def test_resolve_bind(host, family, v6only):
    """验证 4.1、4.14、4.15：地址族由 HOST 字面量决定；只有 `::` 的各种写法关闭 IPV6_V6ONLY。

    `0.0.0.0` 只接受 IPv4，`::` 同时接受 IPv4 和 IPv6，其他地址只接受发往该地址的连接。
    v6only 错了时，Service 会接受用户没有打算开放的连接，或拒绝用户期望的连接。
    """
    plan = resolve_bind(host)
    assert (plan.family, plan.bind_host, plan.v6only) == (family, host, v6only)


def _status_of_models(host: str, port: int) -> int:
    conn = http.client.HTTPConnection(host, port, timeout=5)
    try:
        conn.request("GET", "/v1/models")
        response = conn.getresponse()
        response.read()
        return response.status
    finally:
        conn.close()


def _assert_refused(host: str, port: int) -> None:
    with pytest.raises(ConnectionRefusedError):
        socket.create_connection((host, port), timeout=5).close()


@pytest.mark.parametrize("host, accepted, refused", [
    ("127.0.0.1", ["127.0.0.1"], ["::1"]),
    ("::1", ["::1"], ["127.0.0.1"]),
])
def test_bind_specific_address_only(backend, host, accepted, refused):
    """验证 4.1：HOST 为某个具体地址时，Service 只接受发往这个地址的连接。

    用户把 HOST 设为 127.0.0.1 或 ::1，是为了只让本机通过这个地址访问 Service；
    Service 没有身份认证，多监听一个地址就多开放一个入口。
    """
    with running_service(backend, host=host) as port:
        for address in accepted:
            assert _status_of_models(address, port) == 200
        for address in refused:
            _assert_refused(address, port)


def test_bind_ipv4_any_only_accepts_ipv4(backend):
    """验证 4.14：HOST 为 0.0.0.0 时，Service 接受发往 127.0.0.1 的连接，拒绝发往 ::1 的连接。

    README 说明 0.0.0.0 只开放 IPv4（6.10）。同时接受 IPv6 时，用户以为没有开放的 IPv6 入口
    也能不经认证访问 Service。
    """
    with running_service(backend, host="0.0.0.0") as port:
        assert _status_of_models("127.0.0.1", port) == 200
        _assert_refused("::1", port)


@pytest.mark.parametrize("host", ["::", "0:0:0:0:0:0:0:0"])
def test_bind_ipv6_any_is_dual_stack(backend, host):
    """验证 4.15：HOST 为 `::`（包括 0:0:0:0:0:0:0:0 的写法）时，Service 同时接受发往 ::1 和
    127.0.0.1 的连接。

    用户选择 `::` 是为了让 IPv4 和 IPv6 的客户端都能访问；系统默认的 IPV6_V6ONLY 不可依赖，
    Service 不显式设置为 0 时，IPv4 客户端可能连不上。
    """
    with running_service(backend, host=host) as port:
        assert _status_of_models("::1", port) == 200
        assert _status_of_models("127.0.0.1", port) == 200


@pytest.mark.parametrize("host, expected", [("::", 0), ("::1", 1)])
def test_bind_sets_ipv6_v6only_explicitly(monkeypatch, host, expected):
    """验证 4.1、4.15：绑定 IPv6 地址之前显式设置 IPV6_V6ONLY（`::` 为 0，其他为 1）。

    新 socket 的默认值来自系统设置 net.ipv6.bindv6only，各台机器可能不同。本机默认为 0，
    所以上面的连接测试在不设置时也能通过；只有显式设置，`::` 在其他机器上也是双栈。
    """
    calls = []
    original = socket.socket.setsockopt

    def recording_setsockopt(sock, level, option, value, *args):
        calls.append((level, option, value))
        return original(sock, level, option, value, *args)

    monkeypatch.setattr(socket.socket, "setsockopt", recording_setsockopt)
    Service(host, free_port(), MODEL_ID).stop()
    assert (socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, expected) in calls


def _assert_bind_error(info, host: str, port: int, reason: str) -> None:
    message = str(info.value)
    assert f"HOST={host}" in message
    assert f"PORT={port}" in message
    assert reason in message


def test_bind_fails_when_port_in_use():
    """验证 4.7：端口已被占用时 Service 构造失败，错误含 HOST、PORT 的值和原因。

    这个检查在下载模型之前进行；用户能立即知道要改 PORT 或结束占用端口的进程，
    不用等下载完成、Backend 启动后才发现无法监听。
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as occupier:
        occupier.bind(("127.0.0.1", 0))
        occupier.listen()
        port = occupier.getsockname()[1]
        with pytest.raises(ServiceBindError) as info:
            Service("127.0.0.1", port, MODEL_ID)
    _assert_bind_error(info, "127.0.0.1", port, os.strerror(errno.EADDRINUSE))


def test_bind_fails_when_address_not_on_host():
    """验证 4.7：本机没有 HOST 指定的地址（192.0.2.1 是文档专用地址）时失败，错误含原因。

    HOST 写成另一台机器的地址是常见的配置错误；错误信息要说明是地址不可用，而不是端口问题。
    """
    port = free_port()
    with pytest.raises(ServiceBindError) as info:
        Service("192.0.2.1", port, MODEL_ID)
    _assert_bind_error(info, "192.0.2.1", port, os.strerror(errno.EADDRNOTAVAIL))


def test_bind_fails_when_dual_stack_not_allowed(monkeypatch):
    """验证 4.7、4.15：系统不允许关闭 IPV6_V6ONLY（读回非 0）时，HOST 为 `::` 的绑定失败。

    这时 Service 只能接受 IPv6 连接，不满足 4.15；静默继续时，IPv4 客户端无法访问，
    用户却以为已经开放了两种连接。
    """
    original = socket.socket.getsockopt

    def fake_getsockopt(sock, level, option, *args):
        if (level, option) == (socket.IPPROTO_IPV6, socket.IPV6_V6ONLY):
            return 1
        return original(sock, level, option, *args)

    monkeypatch.setattr(socket.socket, "getsockopt", fake_getsockopt)
    port = free_port()
    with pytest.raises(ServiceBindError) as info:
        Service("::", port, MODEL_ID)
    _assert_bind_error(info, "::", port, "`::` 不能同时接受 IPv4 连接")


@pytest.mark.parametrize("host", ["::1", "::"])
def test_bind_fails_when_kernel_has_no_ipv6(monkeypatch, host):
    """验证 4.7：内核没有 IPv6 时（创建 AF_INET6 的 socket 返回 EAFNOSUPPORT），HOST 为 ::1 或 `::`
    的 Service 构造失败，抛出 ServiceBindError，错误含 HOST、PORT 的值和原因。

    在内核没有 IPv6 的机器上，用户要从错误信息中看出哪个配置项不可用，而不是看到 traceback。
    app.main 只捕获 ServiceBindError。如果 Service 在创建 socket 失败时抛出普通的 OSError，Python 会输出
    traceback，输出中没有 HOST 和 PORT。这个测试在修复之前写成，用来重现这个缺陷（AGENTS.md 第 4 节：
    先写能重现缺陷的测试）。

    替换后的 socket.socket 只使 AF_INET6 失败，其他地址族的 socket 不变。monkeypatch 在测试结束时
    恢复原来的 socket.socket。
    """
    real_socket = socket.socket

    def socket_without_ipv6(family=-1, *args, **kwargs):
        # 与内核没有 IPv6 时的 socket(2) 相同：errno 为 EAFNOSUPPORT。
        if family == socket.AF_INET6:
            raise OSError(errno.EAFNOSUPPORT, os.strerror(errno.EAFNOSUPPORT))
        return real_socket(family, *args, **kwargs)

    port = free_port()
    monkeypatch.setattr(socket, "socket", socket_without_ipv6)
    with pytest.raises(ServiceBindError) as info:
        Service(host, port, MODEL_ID)
    _assert_bind_error(info, host, port, "Address family not supported by protocol")


@pytest.mark.parametrize("error", [BrokenPipeError, ConnectionResetError, ValueError])
@pytest.mark.parametrize("phase", ["headers", "body"])
def test_disconnected_client_does_not_break_service(monkeypatch, capsys, error, phase):
    """验证 4.3：A cancelled client request must not produce a server traceback.

    Inject the socket write failure to avoid timing-dependent TCP disconnects.
    Unrelated exceptions must still be reported. Later requests must succeed.
    """
    original_write = socketserver._SocketWriter.write
    failed = []

    def write(writer, data):
        target = b"HTTP/1.1" if phase == "headers" else b'{"object"'
        if not failed and data.startswith(target):
            failed.append(True)
            raise error("test client disconnected")
        return original_write(writer, data)

    with running_service(1) as port:
        with monkeypatch.context() as patch:
            patch.setattr(socketserver._SocketWriter, "write", write)
            with pytest.raises((OSError, http.client.HTTPException)):
                _request(port, "GET", "/v1/models")
        assert failed
        assert _request(port, "GET", "/v1/models")[0] == 200
    stderr = capsys.readouterr().err
    if error is ValueError:
        assert "ValueError: test client disconnected" in stderr
    else:
        assert "Traceback" not in stderr
