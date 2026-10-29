"""Config_Loader 的测试（需求 1.8 至 1.14、1.16 至 1.19）。"""

import contextlib
import io
import ipaddress
import tempfile
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from llm_framework.config import (
    CONFIG_KEYS,
    DEFAULTS,
    ConfigError,
    EnvSyntaxError,
    format_effective_config,
    is_valid_host,
    load_config,
    parse_env_text,
    resolve,
)

# ---------------------------------------------------------------- 生成器

# 不含代理字符（Cs）：Env_File 按 UTF-8 解码，解码结果中不会有代理字符。
_NO_NEWLINE = st.characters(blacklist_characters="\n", blacklist_categories=("Cs",))
# 行内空白：不含换行，str.strip() 会去掉这些字符。
_INLINE_SPACE = st.text(st.sampled_from([" ", "\t", "\r", "\x0b", "\x0c"]), max_size=3)
_OTHER_KEYS = st.from_regex(r"[A-Za-z0-9_]{1,12}", fullmatch=True).filter(
    lambda k: k not in CONFIG_KEYS and not k.startswith("NOISE_"))
# 只出现在插入行中的 KEY，与条目中的 KEY 不会相同。
_NOISE_KEYS = _OTHER_KEYS.map(lambda k: "NOISE_" + k)
_KEYS = st.one_of(st.sampled_from(CONFIG_KEYS), _OTHER_KEYS)


def _unquoted_values():
    return st.text(_NO_NEWLINE, max_size=20).map(str.strip).filter(
        lambda v: v[:1] not in ('"', "'"))


@st.composite
def _value_and_rendering(draw):
    """返回 (解析后应得到的值, 写进行内的值文本)。"""
    if draw(st.booleans()):
        value = draw(_unquoted_values())
        return value, value
    quote = draw(st.sampled_from(['"', "'"]))
    inner = draw(st.text(st.characters(blacklist_characters="\n" + quote,
                                       blacklist_categories=("Cs",)), max_size=20))
    return inner, quote + inner + quote


@st.composite
def _entry_line(draw, keys):
    key = draw(keys)
    value, rendered = draw(_value_and_rendering())
    line = (draw(_INLINE_SPACE) + key + draw(_INLINE_SPACE) + "="
            + draw(_INLINE_SPACE) + rendered + draw(_INLINE_SPACE))
    return key, value, line


_FILLER_LINES = st.one_of(
    _INLINE_SPACE,
    st.builds(lambda pad, text: pad + "#" + text, _INLINE_SPACE, st.text(_NO_NEWLINE, max_size=20)),
)


def _valid_hosts():
    return st.one_of(
        st.sampled_from(["127.0.0.1", "0.0.0.0", "::1", "::", "0:0:0:0:0:0:0:0"]),
        st.ip_addresses(v=4).map(str),
        st.ip_addresses(v=6).map(str),
    )


def _valid_ports():
    return st.integers(1, 65535).map(str)


_EMPTYISH = st.sampled_from(["", " ", "\t ", "\r"])


def _outcome(file_values, environ):
    try:
        return ("ok", dict(resolve(file_values, environ).values))
    except ConfigError as exc:
        return ("error", exc.messages)


# ---------------------------------------------------------------- Property 1

# Feature: llm-execution-framework, Property 1: Env_File 解析往返
@settings(max_examples=100)
@given(
    entries=st.lists(_entry_line(_KEYS), max_size=12),
    noise=st.lists(st.one_of(_FILLER_LINES, _entry_line(_NOISE_KEYS).map(lambda e: e[2])),
                   max_size=8),
    data=st.data(),
)
def test_property_1_parse_round_trip(entries, noise, data):
    """验证 1.8、1.16：按 1.8 的规则写出的条目被原样读回，同一 KEY 取最后一次的值；
    其他 KEY 的行不改变 8 个 Config_Item 的生效值。

    用户按 Env_Example 的格式手写 `.env`。解析规则与文档不一致时，
    Framework 会使用与用户所写不同的值，用户很难发现原因。
    """
    lines = [line for _, _, line in entries]
    for filler in noise:
        lines.insert(data.draw(st.integers(0, len(lines))), filler)
    text = "\n".join(lines)

    parsed = parse_env_text(text)
    expected_last = {}
    for key, value, _ in entries:
        expected_last[key] = value
    for key, value in expected_last.items():
        assert parsed[key] == value

    without_other = "\n".join(line for key, _, line in entries if key in CONFIG_KEYS)
    environ = {"MODEL_ID": "m", "BACKEND": "b"} if data.draw(st.booleans()) else {}
    assert _outcome(parsed, environ) == _outcome(parse_env_text(without_other), environ)


# ---------------------------------------------------------------- Property 2

_MARKER = st.text(st.sampled_from("ABCDEFGHJKMNPQRSTUVWXYZabcdefghjkmnpqrstuvwxyz23456789"),
                  min_size=12, max_size=12)


@st.composite
def _invalid_line(draw, marker):
    kind = draw(st.sampled_from(["no_equals", "empty_key", "bad_key", "quote"]))
    if kind == "no_equals":
        return marker
    if kind == "empty_key":
        return draw(_INLINE_SPACE) + "=" + marker
    if kind == "bad_key":
        bad = draw(st.characters(
            blacklist_characters="=\n",
            blacklist_categories=("Cs",)).filter(
                lambda c: not (c.isascii() and (c.isalnum() or c == "_"))))
        return "K" + bad + marker + "=v"
    quote = draw(st.sampled_from(['"', "'"]))
    other = "'" if quote == '"' else '"'
    template = draw(st.sampled_from([
        "{q}{m}", "{q}{m}{o}", "{q}{m}{q}x{q}", "{q}", "{q}{m}{q}tail",
    ]))
    return "KEY=" + template.format(q=quote, o=other, m=marker)


# Feature: llm-execution-framework, Property 2: 无效行被拒绝且不输出内容
@settings(max_examples=100)
@given(
    valid=st.lists(st.one_of(_FILLER_LINES, _entry_line(_KEYS).map(lambda e: e[2])),
                   max_size=10),
    marker=_MARKER,
    data=st.data(),
)
def test_property_2_invalid_line_rejected_without_content(valid, marker, data):
    """验证 1.18：无效行使 Config_Loader 失败，错误信息给出行号，但不输出该行的内容。

    写错的行可能含有 HF_TOKEN。如果错误信息回显行内容，token 会出现在终端和日志中。
    """
    line = data.draw(_invalid_line(marker))
    k = data.draw(st.integers(1, len(valid) + 1))
    lines = list(valid)
    lines.insert(k - 1, line)

    out, err = io.StringIO(), io.StringIO()
    with tempfile.TemporaryDirectory() as tmp:
        env_file = Path(tmp) / ".env"
        env_file.write_text("\n".join(lines), encoding="utf-8")
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            with pytest.raises(EnvSyntaxError) as info:
                load_config(env_file, {})

    assert [number for number, _ in info.value.problems] == [k]
    assert f"第 {k} 行" in str(info.value)
    assert marker not in str(info.value)
    assert marker not in out.getvalue() + err.getvalue()


# ---------------------------------------------------------------- Property 3

def _config_value(key):
    if key == "HOST":
        return st.one_of(_EMPTYISH, _valid_hosts())
    if key == "PORT":
        return st.one_of(_EMPTYISH, _valid_ports())
    return st.one_of(_EMPTYISH, st.text(max_size=12))


@st.composite
def _value_map(draw):
    result = {}
    for key in CONFIG_KEYS:
        if draw(st.booleans()):
            result[key] = draw(_config_value(key))
    result.update(draw(st.dictionaries(_OTHER_KEYS, st.text(max_size=8), max_size=3)))
    return result


# Feature: llm-execution-framework, Property 3: 生效值解析
@settings(max_examples=100)
@given(file_values=_value_map(), environ=_value_map())
def test_property_3_effective_values(file_values, environ):
    """验证 1.9、1.10、1.12、1.13、1.17：环境变量优先于 Env_File（包括空字符串）；
    MODEL_ID、BACKEND 缺失或只含空白时报告每一个为空的名称；HOST、PORT 为空时使用默认值。

    集成测试和临时运行用环境变量覆盖 `.env`，所以覆盖规则必须可靠；
    只含空白的必填项如果被当作有效值，用户会在下载阶段才看到含糊的错误。
    """
    raw = {key: environ[key] if key in environ else file_values.get(key, "")
           for key in CONFIG_KEYS}
    empty = [key for key in ("MODEL_ID", "BACKEND") if raw[key].strip() == ""]

    if empty:
        with pytest.raises(ConfigError) as info:
            resolve(file_values, environ)
        assert info.value.messages == [
            f"[llm-framework] 配置错误：{key} 为空。" for key in empty]
        return

    values = resolve(file_values, environ).values
    for key in CONFIG_KEYS:
        if key in DEFAULTS and raw[key].strip() == "":
            assert values[key] == DEFAULTS[key]
        else:
            assert values[key] == raw[key]


# ---------------------------------------------------------------- Property 4

_PORT_CANDIDATES = st.one_of(
    st.text(min_size=1, max_size=10),
    st.from_regex(r"[0-9]{1,8}", fullmatch=True),
    st.integers(-10, 70000).map(str),
    st.builds(lambda pad, n: pad + str(n), st.sampled_from(["0", "00", " ", "+"]),
              st.integers(0, 70000)),
    st.sampled_from(["0", "1", "65535", "65536", "08000", "١٢٣", "８０００", "80 80"]),
).filter(lambda p: p.strip() != "")


# Feature: llm-execution-framework, Property 4: PORT 校验
@settings(max_examples=100)
@given(port=_PORT_CANDIDATES, via_environ=st.booleans())
def test_property_4_port_validation(port, via_environ):
    """验证 1.11：PORT 只接受由 0 至 9 组成、数值在 1 至 65535 之间的整数；
    拒绝时错误信息含 PORT 的值。

    无效端口如果被接受，Service 会在绑定时才失败，或监听用户没有想到的端口；
    错误信息含原值，用户才能找到写错的地方。
    """
    base = {"MODEL_ID": "m", "BACKEND": "b"}
    if via_environ:
        file_values, environ = base, {"PORT": port}
    else:
        file_values, environ = {**base, "PORT": port}, {}
    accepted = (all(c in "0123456789" for c in port) and 1 <= int(port) <= 65535)

    if accepted:
        cfg = resolve(file_values, environ)
        assert cfg.values["PORT"] == port
        assert cfg.port_number == int(port)
    else:
        with pytest.raises(ConfigError) as info:
            resolve(file_values, environ)
        assert len(info.value.messages) == 1
        assert port in info.value.messages[0]
        assert "PORT" in info.value.messages[0]


# ---------------------------------------------------------------- Property 5

# Feature: llm-execution-framework, Property 5: 生效配置输出
@settings(max_examples=100)
@given(values=_value_map(),
       model_id=st.text(min_size=1, max_size=12).filter(lambda v: v.strip() != ""),
       backend=st.text(min_size=1, max_size=12).filter(lambda v: v.strip() != ""))
def test_property_5_effective_config_output(values, model_id, backend):
    """验证 1.14：按 CONFIG_KEYS 的顺序为每个 Config_Item 输出一行 KEY=生效值，
    HF_TOKEN 不为空时显示为 ***。

    用户在下载开始前要能看到 Framework 实际使用的配置；
    如果 token 原样显示，它会留在终端历史和日志中。
    """
    environ = {**values, "MODEL_ID": model_id, "BACKEND": backend}
    lines = format_effective_config(resolve({}, environ))

    assert len(lines) == 8
    for key, line in zip(CONFIG_KEYS, lines):
        assert line.startswith(key + "=")
        shown = line[len(key) + 1:]
        raw = environ.get(key, "")
        if key == "HF_TOKEN":
            assert shown == ("" if raw.strip() == "" else "***")
        elif key in DEFAULTS and raw.strip() == "":
            assert shown == DEFAULTS[key]
        else:
            assert shown == raw


# ---------------------------------------------------------------- Property 14

def _oracle_ipv4(s):
    parts = s.split(".")
    return len(parts) == 4 and all(
        p != "" and all(c in "0123456789" for c in p)
        and (p == "0" or p[0] != "0") and int(p) <= 255 for p in parts)


def _oracle_host(s):
    if "%" in s:
        return False
    if _oracle_ipv4(s):
        return True
    try:
        ipaddress.IPv6Address(s)
        return True
    except ValueError:
        return False


_HOST_CANDIDATES = st.one_of(
    st.text(max_size=20),
    st.ip_addresses().map(str),
    st.lists(st.one_of(st.integers(0, 300).map(str),
                       st.from_regex(r"0[0-9]{1,2}", fullmatch=True),
                       st.text(st.sampled_from("0123456789a"), max_size=4)),
             min_size=1, max_size=6).map(".".join),
    st.builds(lambda ip, zone: f"{ip}%{zone}", st.ip_addresses(v=6).map(str),
              st.sampled_from(["eth0", "1", "lo"])),
    st.sampled_from(["127.0.0.1", "0.0.0.0", "::1", "::", "0:0:0:0:0:0:0:0",
                     "010.0.0.1", "127.0.0", "localhost", "fe80::1%eth0",
                     " 127.0.0.1", "::ffff:1.2.3.4", "1.2.3.4.", "[::1]"]),
)


# Feature: llm-execution-framework, Property 14: HOST 校验
@settings(max_examples=100)
@given(host=_HOST_CANDIDATES)
def test_property_14_host_validation(host):
    """验证 1.19：HOST 只接受 1.19 定义的 IPv4 地址和不带区域标识的 IPv6 地址。

    HOST 决定 Service 监听哪个地址。主机名或写错的地址如果被接受，
    Service 可能监听用户没有想到的地址，把没有认证的接口暴露出去。
    """
    assert is_valid_host(host) == _oracle_host(host)


@pytest.mark.parametrize("host,expected", [
    ("127.0.0.1", True), ("0.0.0.0", True), ("::1", True), ("::", True),
    ("0:0:0:0:0:0:0:0", True),
    ("010.0.0.1", False), ("127.0.0", False), ("localhost", False), ("fe80::1%eth0", False),
])
def test_host_validation_named_cases(host, expected):
    """验证 1.19：设计列出的特例。前导零的 IPv4、段数不对的 IPv4、主机名和带区域标识的
    IPv6 被拒绝，常用的监听地址被接受。

    这些写法是用户最可能写出的值；结果错误时，用户要么不能用常用地址，要么监听错误的地址。
    """
    assert is_valid_host(host) is expected


# ---------------------------------------------------------------- 示例测试

def test_invalid_utf8_reports_line_number_only(tmp_path):
    """验证 1.8：Env_File 不是有效的 UTF-8 时报告出错的行号，不输出该行的内容。

    用编码错误的编辑器保存的 `.env` 可能在 token 所在行出错；
    输出行号使用户能找到问题，不输出内容使 token 不出现在终端中。
    """
    env_file = tmp_path / ".env"
    env_file.write_bytes(b"MODEL_ID=m\nHF_TOKEN=secret\xff\xfevalue\nBACKEND=b\n")

    with pytest.raises(EnvSyntaxError) as info:
        load_config(env_file, {})

    assert info.value.problems[0][0] == 2
    assert "第 2 行" in str(info.value)
    assert "secret" not in str(info.value)


def test_carriage_return_is_whitespace(tmp_path):
    """验证 1.8：行尾的 `\\r` 按空白处理，Windows 换行的 `.env` 与 Unix 换行的结果相同。

    用户可能在 Windows 上编辑 `.env`；如果 `\\r` 留在值中，MODEL_ID 和 PORT 会变成无效值。
    """
    env_file = tmp_path / ".env"
    env_file.write_bytes(b"# comment\r\nMODEL_ID=org/model\r\nBACKEND='vllm'\r\nPORT=8001\r\n\r\n")

    cfg = load_config(env_file, {})

    assert cfg.model_id == "org/model"
    assert cfg.backend == "vllm"
    assert cfg.port_number == 8001


def test_missing_env_file_uses_environment_only(tmp_path):
    """验证 1.8、1.9：Env_File 不存在时，Config_Loader 只用进程环境变量。

    直接运行 `python -m llm_framework` 时可以没有 `.env`；这时不能失败，也不能读到其他文件。
    """
    cfg = load_config(tmp_path / "missing.env", {"MODEL_ID": "m", "BACKEND": "b"})

    assert cfg.values == {"HF_TOKEN": "", "HF_ENDPOINT": "", "HF_HOME": "",
                          "MODEL_ID": "m", "BACKEND": "b", "BACKEND_ARGS": "",
                          "HOST": "127.0.0.1", "PORT": "8000"}


def test_invalid_host_error_contains_value():
    """验证 1.19：HOST 无效时，错误信息含 HOST 的值。

    用户写了主机名 `localhost` 时，要从错误信息中看到是哪个值被拒绝，才能改为 `127.0.0.1`。
    """
    with pytest.raises(ConfigError) as info:
        resolve({"MODEL_ID": "m", "BACKEND": "b", "HOST": "localhost"}, {})

    assert info.value.messages == [
        "[llm-framework] 配置错误：HOST 的值无效：localhost（需要 IPv4 或 IPv6 地址）。"]


def test_all_value_errors_reported_at_once():
    """验证 1.10、1.11：多个值错误一次全部报告，包括每一个为空的必填项和 PORT 的无效值。

    如果每次只报告一个错误，用户要反复修改、运行多次才能启动。
    """
    with pytest.raises(ConfigError) as info:
        resolve({"MODEL_ID": "  ", "PORT": "abc", "HOST": "localhost"}, {})

    assert info.value.messages == [
        "[llm-framework] 配置错误：MODEL_ID 为空。",
        "[llm-framework] 配置错误：BACKEND 为空。",
        "[llm-framework] 配置错误：PORT 的值无效：abc（需要 1 至 65535 之间的整数）。",
        "[llm-framework] 配置错误：HOST 的值无效：localhost（需要 IPv4 或 IPv6 地址）。",
    ]
