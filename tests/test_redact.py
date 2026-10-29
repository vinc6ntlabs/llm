"""输出脱敏的测试（需求 1.15）。"""

import io
import logging
import sys

from hypothesis import given, settings
from hypothesis import strategies as st

from llm_framework.redact import RedactingStream, install, redact

_WORD = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_"
# 不在 [A-Za-z0-9_] 中的分隔字符。
_SEPARATORS = " ,.;:!?-/\\|()[]{}<>@#$%^&+=~'\"\n\t*"

_PLAIN_TOKENS = st.text(st.sampled_from(_WORD), min_size=20, max_size=40)
# 有自重叠（前缀等于后缀）的 token：周期串，或 u + v + u。
_PERIODIC_TOKENS = st.builds(
    lambda unit, length: (unit * length)[:length],
    st.text(st.sampled_from(_WORD), min_size=1, max_size=6),
    st.integers(20, 40))
_BORDERED_TOKENS = st.builds(
    lambda u, v: u + v + u,
    st.text(st.sampled_from(_WORD), min_size=1, max_size=10),
    st.text(st.sampled_from(_WORD), max_size=20)).filter(lambda t: len(t) >= 20)
TOKENS = st.one_of(_PLAIN_TOKENS, _PERIODIC_TOKENS, _BORDERED_TOKENS)

TOKEN = "hf_" + "A1b2C3d4E5f6G7h8I9j0K"


@st.composite
def _text_with_token(draw, token):
    """由任意文本、token 和 token 的重叠拼接组成的文本。"""
    pieces = draw(st.lists(st.one_of(
        st.text(max_size=10),
        st.just(token),
        st.integers(1, len(token) - 1).map(lambda i: token[:i] + token),
        st.integers(1, len(token) - 1).map(lambda i: token + token[i:]),
        st.text(st.sampled_from(_WORD), max_size=5),
    ), max_size=8))
    return "".join(pieces)


# Feature: llm-execution-framework, Property 6: token 脱敏
@settings(max_examples=100)
@given(token=TOKENS, data=st.data())
def test_property_6_token_redaction(token, data):
    """验证 1.15：Framework 输出中 token 的每一处出现都被排除；只有随其他 Config_Item 的
    生效值一起输出、位于该值之内的出现保持原样。

    HF_TOKEN 是用户 Hugging Face 账号的凭据。它出现在终端或日志中，就可能被别人看到并使用；
    但 1.14 要求原样输出其他 Config_Item 的值，所以这些值中的同样文字不能被改掉。
    """
    # (a) 受保护值都不含 token 时，结果中没有 token；文本不含 token 时结果不变。
    text = data.draw(_text_with_token(token))
    protected = data.draw(st.lists(st.text(max_size=30).filter(lambda p: token not in p),
                                   max_size=3))
    result = redact(text, token, protected)
    assert token not in result
    if token not in text:
        assert result == text

    # (b) 受保护值 p 含有 token 时，p 之内的出现保持原样，其他出现换成 ***。
    p = data.draw(st.one_of(
        st.just(token),
        st.builds(lambda a, b: a + token + b, st.text(max_size=8), st.text(max_size=8))))
    allowed = [c for c in _SEPARATORS if c not in p]
    separator = st.text(st.sampled_from(allowed), min_size=1, max_size=3)
    f1, f2, f3 = data.draw(separator), data.draw(separator), data.draw(separator)
    x = token if p == token else "***"
    assert redact(f1 + p + f2 + token + f3, token, [p]) == f1 + p + f2 + x + f3


def test_install_redacts_stdout_stderr_and_new_log_handlers(monkeypatch):
    """验证 1.15：install() 之后，写到 sys.stdout、sys.stderr 的内容和之后新建的
    logging.StreamHandler 的输出都不含 token，其他 Config_Item 的值原样输出。

    huggingface_hub 等第三方库用 logging 和 sys.stderr 输出错误信息，其中可能带有请求头；
    这些输出不经过 Framework 自己的代码，只有替换输出流才能脱敏。
    """
    out, err = io.StringIO(), io.StringIO()
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)
    backend_args = f"--api-key {TOKEN}"

    install(TOKEN, [backend_args, "127.0.0.1"])
    print(f"stdout {TOKEN}")
    print(f"BACKEND_ARGS={backend_args}")
    sys.stderr.write(f"stderr Bearer {TOKEN}\n")
    logger = logging.getLogger("test_redact.third_party")
    handler = logging.StreamHandler()
    logger.addHandler(handler)
    logger.propagate = False
    try:
        logger.error("authorization: Bearer %s", TOKEN)
    finally:
        logger.removeHandler(handler)

    assert out.getvalue() == f"stdout ***\nBACKEND_ARGS={backend_args}\n"
    assert err.getvalue() == "stderr Bearer ***\nauthorization: Bearer ***\n"


class _RecordingStream:
    encoding = "test-encoding"
    errors = "test-errors"

    def __init__(self):
        self.calls = []
        self.written = []

    def write(self, s):
        self.written.append(s)
        return len(s)

    def flush(self):
        self.calls.append("flush")

    def isatty(self):
        self.calls.append("isatty")
        return True

    def fileno(self):
        self.calls.append("fileno")
        return 42


def test_redacting_stream_forwards_to_original_stream():
    """验证 1.15：包装流把 flush、isatty、fileno、encoding 转发给原来的流。

    进度条和日志库用 isatty 决定输出格式，用 fileno 和 encoding 判断终端；
    Framework 每条消息写出后调用 flush。转发错误时，脱敏会改变或丢失正常输出。
    """
    original = _RecordingStream()
    stream = RedactingStream(original, TOKEN, [])

    assert stream.write(f"x{TOKEN}y") == len(TOKEN) + 2
    stream.flush()
    assert stream.isatty() is True
    assert stream.fileno() == 42
    assert stream.encoding == "test-encoding"
    assert original.written == ["x***y"]
    assert original.calls == ["flush", "isatty", "fileno"]


def test_install_with_empty_token_keeps_output(monkeypatch):
    """验证 1.15、1.17：HF_TOKEN 为空（包括只含空白）时不脱敏，输出不变。

    HF_TOKEN 为空时没有要保护的值；如果仍然替换，空字符串或空白会使正常输出被改坏。
    """
    for token in ("", "  "):
        out = io.StringIO()
        monkeypatch.setattr(sys, "stdout", out)
        install(token, [])
        assert sys.stdout is out
        print("text with  spaces")
        assert out.getvalue() == "text with  spaces\n"
