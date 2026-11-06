"""Model_Downloader 的测试（需求 2.1 至 2.4、2.7 至 2.15、7.5）。

下载场景用 tests/support/fake_hub.py 的 HF_Hub 替身。替身在本进程的线程中运行，
只监听 127.0.0.1；"无法连接"用已关闭的端口或不响应的替身。
"""

import json
import os
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx2
import pytest
from huggingface_hub.errors import (BadRequestError, GatedRepoError, HfHubHTTPError,
                                    LocalEntryNotFoundError, RemoteEntryNotFoundError,
                                    RepositoryNotFoundError, RevisionNotFoundError)
from hypothesis import given, settings
from hypothesis import strategies as st

from llm_framework.config import PROJECT_ROOT, resolve
from llm_framework.downloader import (DEFAULT_ENDPOINT, DownloadError, FailureKind,
                                      classify_failure, ensure_model, failure_message,
                                      find_complete_copy, hub_address, uses_complete_copy)
from tests.conftest import child_env, closed_port_url
from tests.support.fake_hub import FakeHub, etag_of

MODEL_ID = "Org/Tiny-Model"
SHA1 = "1" * 40
SHA2 = "2" * 40
# Download_Set 是 config.json、model.safetensors、tokenizer.json（共 90 字节）；model.bin 不下载。
FILES = {
    "config.json": b'{"model_type": "fake"}' + b" " * 8,
    "model.safetensors": b"W" * 40,
    "model.bin": b"B" * 70,
    "tokenizer.json": b"T" * 20,
}
DOWNLOAD_SET = ["config.json", "model.safetensors", "tokenizer.json"]
TOKEN = "hf_" + "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789"


@pytest.fixture(scope="module")
def hub_server():
    server = FakeHub().start()
    yield server
    server.stop()


@pytest.fixture
def hub(hub_server):
    hub_server.reset()
    hub_server.add_repo(MODEL_ID, SHA1, FILES)
    yield hub_server
    hub_server.reset()


@pytest.fixture(autouse=True)
def _restore_environ():
    """ensure_model 设置 HF_HOME、HF_ENDPOINT 环境变量；每个测试之后恢复。"""
    saved = dict(os.environ)
    yield
    os.environ.clear()
    os.environ.update(saved)


def _cfg(endpoint: str, hf_home: Path, **overrides):
    environ = {"HF_TOKEN": "", "HF_ENDPOINT": endpoint, "HF_HOME": str(hf_home),
               "MODEL_ID": MODEL_ID, "BACKEND": "fake", "BACKEND_ARGS": "",
               "HOST": "", "PORT": ""}
    environ.update(overrides)
    return resolve({}, environ)


def _cache(hf_home: Path) -> Path:
    return hf_home.resolve() / "hub"


def _snapshot(hf_home: Path, revision: str) -> Path:
    return _cache(hf_home) / "models--Org--Tiny-Model" / "snapshots" / revision


def _download_once(hub, hf_home: Path) -> Path:
    """用正常的替身下载一次，得到 Complete_Copy。"""
    return ensure_model(_cfg(hub.url, hf_home))


# Feature: llm-execution-framework, Property 8: 按状态码分类，HTTP 错误不回退
@settings(max_examples=100)
@given(status=st.integers(min_value=400, max_value=599),
       model_id=st.text(min_size=1, max_size=30),
       error_type=st.sampled_from([HfHubHTTPError, RepositoryNotFoundError, GatedRepoError,
                                   RevisionNotFoundError, RemoteEntryNotFoundError,
                                   BadRequestError]),
       wrapped=st.booleans())
def test_property_8_classify_by_status_code(status, model_id, error_type, wrapped):
    """验证 2.8、2.9、2.12：HTTP 错误只按状态码分类：401、403 为 AUTH，404 为 NOT_FOUND，
    其他为 OTHER；三种结果都不改用 Complete_Copy；错误信息含 MODEL_ID 和规定的内容。

    库按 URL 和响应头选择异常类（例如未认证访问私有仓库得到 401 的 RepositoryNotFoundError），
    按类名判断会给出错误的处理提示。HTTP 错误说明 HF_Hub 可以连接，这时改用旧副本会掩盖
    token 失效或仓库被删除的问题。库还会把 HEAD 请求的错误包装为 LocalEntryNotFoundError
    再抛出（wrapped），分类要看被包装的异常。
    """
    response = httpx2.Response(status, request=httpx2.Request("GET", "http://127.0.0.1:9/x"))
    exc = error_type(f"original-error-text {status}", response=response)
    if wrapped:
        try:
            raise LocalEntryNotFoundError("cannot find the requested files") from exc
        except LocalEntryNotFoundError as outer:
            exc = outer

    kind = classify_failure(exc)
    message = failure_message(kind, exc, model_id, "http://127.0.0.1:9")
    assert not uses_complete_copy(kind)
    if status in (401, 403):
        assert kind is FailureKind.AUTH
        assert model_id in message
        assert "HF_TOKEN 是否已填写且有效" in message
        assert "是否已获得该模型的访问权限" in message
        assert "MODEL_ID 是否拼写正确" in message
    elif status == 404:
        assert kind is FailureKind.NOT_FOUND
        assert model_id in message
        assert "找不到模型仓库" in message
    else:
        assert kind is FailureKind.OTHER
        assert f"original-error-text {status}" in message


_RECORD_FILES = ["config.json", "model.safetensors", "sub/tokenizer.json"]
_RECORDS = st.lists(
    st.tuples(
        st.sampled_from(["exact", "case", "other"]),                   # repo_id
        st.dictionaries(st.sampled_from(_RECORD_FILES),
                        st.tuples(st.integers(min_value=0, max_value=5),      # 记录中的大小
                                  st.sampled_from(["ok", "missing", "wrong-size"]),
                                  st.booleans()),                              # 记录中大小为空
                        min_size=1)),
    max_size=6)


# Feature: llm-execution-framework, Property 9: Complete_Copy 选择
@settings(max_examples=100)
@given(records=_RECORDS,
       times=st.lists(st.integers(min_value=0, max_value=2**62), min_size=6, max_size=6, unique=True),
       garbage=st.sampled_from(["", "{", "[]", '{"repo_id": 1}', "null"]))
def test_property_9_complete_copy_selection(records, times, garbage):
    """验证 2.10、2.15：find_complete_copy 只选 repo_id 与 MODEL_ID 完全相同（区分大小写）、
    并且每个文件都还在 snapshot 目录中且大小正确的记录，返回其中 completed_at_ns 最大的一条；
    没有时返回空；无法解析的记录被忽略。

    无法连接 HF_Hub 时，Framework 用这个副本启动 Backend。选到另一个仓库（只差大小写）
    的副本会运行错误的模型；选到文件已被删除或截断的副本会使 Backend 加载失败。
    """
    ids = {"exact": MODEL_ID, "case": MODEL_ID.lower(), "other": "Org/Other"}
    with tempfile.TemporaryDirectory() as tmp:
        cache = Path(tmp)
        repo_dir = cache / "models--Org--Tiny-Model"
        records_dir = repo_dir / "llm-framework" / "complete"
        records_dir.mkdir(parents=True)
        (records_dir / "garbage.json").write_text(garbage)
        expected = None
        for index, (id_kind, files) in enumerate(records):
            revision = f"{index:040x}"
            snapshot = repo_dir / "snapshots" / revision
            recorded = {}
            valid = id_kind == "exact"
            for name, (size, state, size_is_none) in files.items():
                recorded[name] = None if size_is_none else size
                if state == "missing":
                    valid = False
                    continue
                path = snapshot / name
                path.parent.mkdir(parents=True, exist_ok=True)
                if state == "wrong-size":
                    path.write_bytes(b"x" * (size + 1))
                    valid = valid and size_is_none
                else:
                    path.write_bytes(b"x" * size)
            record = {"format": 1, "repo_id": ids[id_kind], "revision": revision,
                      "completed_at_ns": times[index], "files": recorded}
            (records_dir / f"{revision}.json").write_text(json.dumps(record))
            if valid and (expected is None or times[index] > expected[1]):
                expected = (revision, times[index])

        copy = find_complete_copy(cache, MODEL_ID)
        if expected is None:
            assert copy is None
        else:
            assert (copy.revision, copy.completed_at_ns) == expected
            assert copy.snapshot_dir == repo_dir / "snapshots" / expected[0]


def test_download_success(hub, tmp_path):
    """验证 2.1、7.5：Model_Downloader 把 Download_Set 下载到 HF_HOME 下的 Model_Cache，
    返回该版本的 snapshot 目录，并写入 Complete_Copy 记录。

    Backend 从这个目录加载模型（3.4）。文件内容不对或缺文件时 Backend 无法启动；
    没有 Complete_Copy 记录时，之后断网就不能改用这个副本（2.10）。
    """
    snapshot = ensure_model(_cfg(hub.url, tmp_path))

    assert snapshot == _snapshot(tmp_path, SHA1)
    for name in DOWNLOAD_SET:
        assert (snapshot / name).read_bytes() == FILES[name]
    assert not (snapshot / "model.bin").exists()
    assert sorted(hub.resolve_gets()) == DOWNLOAD_SET
    assert find_complete_copy(_cache(tmp_path), MODEL_ID).revision == SHA1


def test_only_missing_files_are_downloaded(hub, tmp_path):
    """验证 2.2、7.5：Model_Cache 中已有部分文件时，只下载缺少的文件：内容已变化的文件、
    新增的文件，以及只有中断后留下的 .incomplete 部分的文件；内容没有变化的文件不再下载。

    模型权重常有数 GB，每次启动都重新下载会浪费时间和流量；而 .incomplete 残留和
    旧版本的内容不能被当作完整的最新文件，否则 Backend 会加载损坏或过时的模型。
    """
    _download_once(hub, tmp_path)
    new_weight = b"N" * 30
    files_v2 = dict(FILES, **{"config.json": b'{"model_type": "fake-v2"}',
                              "extra.safetensors": new_weight})
    hub.add_repo(MODEL_ID, SHA2, files_v2)
    blobs = _cache(tmp_path) / "models--Org--Tiny-Model" / "blobs"
    (blobs / f"{etag_of(new_weight)}.incomplete").write_bytes(new_weight[:10])
    hub.requests.clear()

    snapshot = ensure_model(_cfg(hub.url, tmp_path))

    assert snapshot == _snapshot(tmp_path, SHA2)
    assert sorted(hub.resolve_gets()) == ["config.json", "extra.safetensors"]
    for name in DOWNLOAD_SET + ["extra.safetensors"]:
        assert (snapshot / name).read_bytes() == files_v2[name]


@pytest.mark.parametrize("status", [401, 403])
def test_auth_error_fails_even_with_complete_copy(hub, tmp_path, status):
    """验证 2.8、7.5：HF_Hub 返回 401 或 403 时失败，即使有 Complete_Copy；错误信息含 MODEL_ID
    和三条检查提示（HF_TOKEN 是否有效、账号是否有访问权限、MODEL_ID 是否拼写正确）。

    401、403 说明 token 或权限有问题。改用旧副本会使用户不知道 token 已失效；
    提示让用户不看源代码就能找到原因。
    """
    _download_once(hub, tmp_path)
    hub.status = status

    with pytest.raises(DownloadError) as info:
        ensure_model(_cfg(hub.url, tmp_path))
    message = str(info.value)
    assert MODEL_ID in message
    assert f"HTTP {status}" in message
    assert "HF_TOKEN 是否已填写且有效" in message
    assert "是否已获得该模型的访问权限" in message
    assert "MODEL_ID 是否拼写正确" in message


def test_not_found_fails_even_with_complete_copy(hub, tmp_path):
    """验证 2.9、7.5：HF_Hub 返回 404 时失败，即使有 Complete_Copy；错误信息说明找不到
    模型仓库，并含 MODEL_ID。

    404 说明仓库不存在或已被删除，或 MODEL_ID 写错；改用旧副本会掩盖拼写错误。
    """
    _download_once(hub, tmp_path)
    hub.status = 404

    with pytest.raises(DownloadError) as info:
        ensure_model(_cfg(hub.url, tmp_path))
    assert "找不到模型仓库" in str(info.value)
    assert MODEL_ID in str(info.value)


def test_unreachable_uses_complete_copy(hub, tmp_path, capsys):
    """验证 2.10、2.15、7.5：HF_Hub 无法连接（连接被拒绝）且有 Complete_Copy 时，
    使用这个副本，并输出含 HF_Hub 地址的警告。

    断网时用户仍能用已下载的模型启动服务；警告让用户知道用的可能不是最新版本。
    """
    expected = _download_once(hub, tmp_path)
    capsys.readouterr()
    address = closed_port_url()

    snapshot = ensure_model(_cfg(address, tmp_path))

    assert snapshot == expected
    err = capsys.readouterr().err
    assert "警告" in err
    assert address in err
    assert SHA1 in err


def test_unreachable_without_complete_copy_fails(tmp_path):
    """验证 2.11、7.5：HF_Hub 无法连接且 Model_Cache 中没有 Complete_Copy 时失败，
    错误信息含无法连接的 HF_Hub 地址（HF_ENDPOINT 的值）。

    用户需要知道是哪个地址连不上，才能判断是网络问题还是 HF_ENDPOINT 写错了。
    """
    address = closed_port_url()
    with pytest.raises(DownloadError) as info:
        ensure_model(_cfg(address, tmp_path))
    assert "无法连接" in str(info.value)
    assert address in str(info.value)


_SUBPROCESS_CODE = """
import os
from llm_framework.config import resolve
from llm_framework.downloader import ensure_model
print(ensure_model(resolve({}, os.environ)))
"""


def _ensure_model_in_subprocess(endpoint: str, hf_home: Path, **overrides: str) -> None:
    """在新进程中运行 ensure_model。

    与生产相同，huggingface_hub 在 ensure_model 设置环境变量之后才被导入，所以库从
    HF_HOME 读取保存的 token，并按 ensure_model 设置的 HF_HUB_DISABLE_TELEMETRY 决定
    是否发出额外的请求。本测试进程的 huggingface_hub 在 conftest 设置环境变量后就已导入。
    """
    env = child_env(HF_ENDPOINT=endpoint, HF_HOME=str(hf_home), MODEL_ID=MODEL_ID,
                    BACKEND="fake", **overrides)
    env.pop("HF_HUB_DISABLE_TELEMETRY", None)
    result = subprocess.run([sys.executable, "-c", _SUBPROCESS_CODE], cwd=PROJECT_ROOT,
                            env=env, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr


def test_token_is_sent_with_every_request(hub, tmp_path):
    """验证 2.3、2.4：HF_TOKEN 不为空时，发往 HF_ENDPOINT 的每个请求都带 authorization 头。

    受限模型的文件列表和每个文件都需要认证；漏掉任何一个请求都会得到 401。
    huggingface_hub 2.3.0 默认还会不带 token 请求 /api/agent-harnesses，ensure_model 关闭了它；
    在新进程中运行，才能检查到这个请求（见 _ensure_model_in_subprocess）。
    """
    _ensure_model_in_subprocess(hub.url, tmp_path, HF_TOKEN=TOKEN)

    assert sorted(hub.resolve_gets()) == DOWNLOAD_SET
    for method, path, headers in hub.requests:
        assert headers.get("authorization") == f"Bearer {TOKEN}", (method, path)


def test_empty_token_is_anonymous_even_with_saved_token(hub, tmp_path):
    """验证 2.13：HF_TOKEN 为空时匿名访问，即使 HF_HOME 下保存了 token 文件。

    用户清空 HF_TOKEN 表示不用 token；使用本机以其他方式保存的 token
    会把用户的身份发给 HF_ENDPOINT 指定的镜像服务。
    在新进程中运行，库才会从这个 HF_HOME 找保存的 token（见 _ensure_model_in_subprocess）。
    """
    (tmp_path / "token").write_text(TOKEN)

    _ensure_model_in_subprocess(hub.url, tmp_path)

    assert sorted(hub.resolve_gets()) == DOWNLOAD_SET
    for method, path, headers in hub.requests:
        assert "authorization" not in headers, (method, path)


def test_all_requests_go_to_hf_endpoint(hub, tmp_path):
    """验证 2.4：HF_ENDPOINT 不为空时，文件列表和 Download_Set 中的文件都从该地址获取。

    国内用户常用镜像下载；有任何请求发往默认地址时，下载会卡住或失败。
    conftest 的网络守卫拒绝回环地址以外的连接，所以发往 huggingface.co 的请求会使测试失败。
    """
    ensure_model(_cfg(hub.url + "/", tmp_path))

    paths = [(method, path) for method, path, _ in hub.requests]
    assert ("GET", f"/api/models/{MODEL_ID}") in paths
    assert sorted(hub.resolve_gets()) == DOWNLOAD_SET
    assert os.environ["HF_ENDPOINT"] == hub.url


def test_progress_shows_downloaded_and_total(hub, tmp_path, capsys):
    """验证 2.7：下载时输出要下载的文件数和总大小，并在每个文件完成后输出已下载量和总量。

    大模型下载要很长时间；没有进度时用户无法判断是在下载还是卡住了。
    """
    ensure_model(_cfg(hub.url, tmp_path))

    out = capsys.readouterr().out
    assert "需要下载 3 个文件，共 90 B" in out
    assert "1/3 个文件，30 B / 90 B" in out
    assert "3/3 个文件，90 B / 90 B" in out


def test_server_error_reports_original_message(hub, tmp_path):
    """验证 2.12：HF_Hub 返回 500 时失败（即使有 Complete_Copy），并输出错误原文。

    500 不属于"无法连接"，改用旧副本会掩盖服务端的问题；错误原文让用户能查到原因。
    """
    _download_once(hub, tmp_path)
    hub.status = 500

    with pytest.raises(DownloadError) as info:
        ensure_model(_cfg(hub.url, tmp_path))
    assert "fake-hub-500" in str(info.value)
    assert "500" in str(info.value)


def test_unwritable_model_cache_fails(hub, tmp_path):
    """验证 2.12：Model_Cache 没有写权限时失败，并输出错误原文。

    不能写入时继续运行，Backend 会因缺少文件而以含糊的错误退出。
    """
    cache = tmp_path / "hub"
    cache.mkdir()
    cache.chmod(stat.S_IRUSR | stat.S_IXUSR)
    try:
        with pytest.raises(DownloadError) as info:
            ensure_model(_cfg(hub.url, tmp_path))
    finally:
        cache.chmod(stat.S_IRWXU)
    assert "PermissionError" in str(info.value)


def test_failed_download_keeps_complete_files(hub, tmp_path):
    """验证 2.14：某个文件下载出错时，已完整下载的文件仍在 Model_Cache 中，且不写 Complete_Copy。

    下一次启动只需要下载出错的文件（2.2）；删除已完成的文件会使用户重新下载数 GB。
    下载没有完成时写 Complete_Copy，断网时会用不完整的副本启动。
    """
    hub.file_errors["tokenizer.json"] = 500

    with pytest.raises(DownloadError) as info:
        ensure_model(_cfg(hub.url, tmp_path))
    assert "fake-hub-file-error tokenizer.json" in str(info.value)
    snapshot = _snapshot(tmp_path, SHA1)
    assert (snapshot / "config.json").read_bytes() == FILES["config.json"]
    assert (snapshot / "model.safetensors").read_bytes() == FILES["model.safetensors"]
    assert not (snapshot / "tokenizer.json").exists()
    assert find_complete_copy(_cache(tmp_path), MODEL_ID) is None


def test_no_response_within_timeout_is_unreachable(hub, tmp_path, capsys):
    """验证 2.10：HF_Hub 接受连接但不响应时，在 timeout_s 后判定为无法连接，改用 Complete_Copy。

    防火墙或代理常常只是不响应而不是拒绝连接；没有超时时 Framework 会一直等下去。
    生产中 timeout_s 是 10 秒，这里用 0.5 秒使测试很快结束。
    """
    expected = _download_once(hub, tmp_path)
    hub.hang = True

    started = time.monotonic()
    snapshot = ensure_model(_cfg(hub.url, tmp_path), timeout_s=0.5)

    assert time.monotonic() - started < 5
    assert snapshot == expected
    assert hub.url in capsys.readouterr().err


@pytest.mark.parametrize("endpoint, expected", [
    ("", DEFAULT_ENDPOINT),
    ("  ", DEFAULT_ENDPOINT),
    ("https://hf-mirror.com/", "https://hf-mirror.com"),
])
def test_hub_address(tmp_path, endpoint, expected):
    """验证 2.11、2.4：HF_ENDPOINT 为空时 HF_Hub 地址是 https://huggingface.co，
    否则是 HF_ENDPOINT 的值（去掉末尾的 "/"）。

    2.11 的错误信息输出这个地址；地址不对时用户会去检查错误的服务。只测函数，不访问外网。
    """
    assert hub_address(_cfg(endpoint, tmp_path)) == expected


@pytest.mark.parametrize('backend, option', [('llama', '--model'), ('vllm', '--model-weights')])
def test_native_backends_download_only_the_requested_gguf(hub, tmp_path, backend, option):
    """验证 2.2、2.5、2.6：GGUF 仓库只下载指定量化，不能误取其他量化或漏下权重。"""
    hub.add_repo(MODEL_ID, SHA2, {'chosen.gguf': b'GGUF', 'other.gguf': b'other',
                                'model.safetensors': b'unused', 'README.md': b'readme'})
    cfg = _cfg(hub.url, tmp_path / 'hf', BACKEND=backend, BACKEND_ARGS=option+' chosen.gguf')
    snapshot = ensure_model(cfg)
    assert (snapshot / 'chosen.gguf').read_bytes() == b'GGUF'
    assert not (snapshot / 'other.gguf').exists()
    assert not (snapshot / 'model.safetensors').exists()
