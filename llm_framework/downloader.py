"""Model_Downloader：把 Download_Set 从 HF_Hub 下载到 Model_Cache（需求 2.1 至 2.15）。

huggingface_hub 只在函数内导入。导入发生在 app.main 安装脱敏包装流之后，
也发生在 ensure_model 设置 HF_HOME、HF_ENDPOINT 环境变量之后。
"""

import enum
import json
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Mapping, Sequence

from llm_framework.config import Config

DEFAULT_ENDPOINT = "https://huggingface.co"
HUB_TIMEOUT_S = 10.0
WEIGHT_EXTENSIONS = (".safetensors", ".bin", ".pth", ".pt", ".gguf", ".h5", ".msgpack", ".onnx")

_PREFIX = "[llm-framework] "


class FailureKind(enum.Enum):
    AUTH = "auth"                  # 2.8：HTTP 401 或 403
    NOT_FOUND = "not_found"        # 2.9：HTTP 404
    UNREACHABLE = "unreachable"    # 2.10、2.11：没有得到 HTTP 响应
    OTHER = "other"                # 2.12：其他原因


class DownloadError(Exception):
    """下载失败。str() 是要输出给用户的完整错误信息。"""


@dataclass(frozen=True)
class CompleteCopy:
    revision: str
    snapshot_dir: Path
    completed_at_ns: int


def _is_empty(value: str) -> bool:
    return value.strip() == ""


def hub_address(cfg: Config) -> str:
    """HF_HUB 的地址：HF_ENDPOINT 去掉末尾 "/" 后的值；为空时是默认地址（2.4、2.11）。"""
    if _is_empty(cfg.hf_endpoint):
        return DEFAULT_ENDPOINT
    return cfg.hf_endpoint.strip().rstrip("/")


def select_download_set(paths: Sequence[str]) -> list[str]:
    """按 2.5、2.6 选出 Download_Set：全部非 Weight_File，加上一种扩展名的全部 Weight_File。"""
    suffixes = [PurePosixPath(path).suffix for path in paths]
    chosen = ".safetensors" if ".safetensors" in suffixes else ".bin"
    result: list[str] = []
    seen: set[str] = set()
    for path, suffix in zip(paths, suffixes):
        if (suffix not in WEIGHT_EXTENSIONS or suffix == chosen) and path not in seen:
            seen.add(path)
            result.append(path)
    return result


def _causes(exc: BaseException):
    """exc 和它的 __cause__ 链。库常把底层错误包装后用 raise ... from 抛出。"""
    seen: set[int] = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        yield exc
        exc = exc.__cause__


def _http_status(exc: BaseException) -> int | None:
    from huggingface_hub.errors import HfHubHTTPError

    for item in _causes(exc):
        if isinstance(item, HfHubHTTPError):
            return item.response.status_code
    return None


def classify_failure(exc: BaseException) -> FailureKind:
    """只按异常类型和 HTTP 状态码分类（AGENTS.md 第 5 节），不看错误信息文本。"""
    import httpx2
    from huggingface_hub.errors import HfHubHTTPError, OfflineModeIsEnabled

    for item in _causes(exc):
        if isinstance(item, HfHubHTTPError):
            status = item.response.status_code
            if status in (401, 403):
                return FailureKind.AUTH
            if status == 404:
                return FailureKind.NOT_FOUND
            return FailureKind.OTHER
        if isinstance(item, (httpx2.TransportError, OfflineModeIsEnabled)):
            return FailureKind.UNREACHABLE
    return FailureKind.OTHER


def uses_complete_copy(kind: FailureKind) -> bool:
    """只有无法连接时才改用 Complete_Copy（2.8、2.9、2.10、2.12）。"""
    return kind is FailureKind.UNREACHABLE


def failure_message(kind: FailureKind, exc: BaseException,
                    model_id: str, address: str) -> str:
    """按失败类型生成错误信息（2.8、2.9、2.11、2.12）。

    错误原文包括 __cause__ 链中的每个异常：库把底层错误包装后再抛出时，
    原因（例如服务器返回的错误信息）只在被包装的异常中。
    """
    original = "\n  原因：".join(f"{type(item).__name__}: {item}" for item in _causes(exc))
    if kind is FailureKind.AUTH:
        return (f"{_PREFIX}下载失败：HF_Hub 拒绝访问模型 {model_id}"
                f"（HTTP {_http_status(exc)}）。请检查：\n"
                "  1. HF_TOKEN 是否已填写且有效；\n"
                "  2. HF_TOKEN 对应的账号是否已获得该模型的访问权限；\n"
                "  3. MODEL_ID 是否拼写正确。")
    if kind is FailureKind.NOT_FOUND:
        return f"{_PREFIX}下载失败：HF_Hub 上找不到模型仓库：{model_id}（HTTP 404）。"
    if kind is FailureKind.UNREACHABLE:
        return (f"{_PREFIX}下载失败：无法连接 HF_Hub：{address}。"
                f"Model_Cache 中没有 {model_id} 的完整副本。（{original}）")
    return f"{_PREFIX}下载失败：{original}"


def _repo_dir(cache_dir: Path, model_id: str) -> Path:
    return Path(cache_dir) / ("models--" + model_id.replace("/", "--"))


def _records_dir(cache_dir: Path, model_id: str) -> Path:
    return _repo_dir(cache_dir, model_id) / "llm-framework" / "complete"


def write_complete_copy(cache_dir: Path, model_id: str, revision: str,
                        files: Mapping[str, int | None]) -> None:
    """写 Complete_Copy 记录。先写临时文件再 os.replace，不会留下内容不完整的记录。"""
    directory = _records_dir(cache_dir, model_id)
    directory.mkdir(parents=True, exist_ok=True)
    record = {"format": 1, "repo_id": model_id, "revision": revision,
              "completed_at_ns": time.time_ns(), "files": dict(files)}
    target = directory / f"{revision}.json"
    temporary = directory / f"{revision}.json.tmp"
    temporary.write_text(json.dumps(record), encoding="utf-8")
    os.replace(temporary, target)


def _read_record(path: Path, model_id: str, repo_dir: Path) -> CompleteCopy | None:
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        revision = record["revision"]
        completed_at_ns = record["completed_at_ns"]
        files = record["files"]
        if (record["repo_id"] != model_id or not isinstance(revision, str)
                or not isinstance(completed_at_ns, int) or not isinstance(files, dict)):
            return None
        snapshot_dir = repo_dir / "snapshots" / revision
        for name, size in files.items():
            file = snapshot_dir / name
            if not file.is_file():
                return None
            if size is not None and file.stat().st_size != size:
                return None
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return CompleteCopy(revision=revision, snapshot_dir=snapshot_dir,
                        completed_at_ns=completed_at_ns)


def find_complete_copy(cache_dir: Path, model_id: str) -> CompleteCopy | None:
    """返回 MODEL_ID 的最近一次完成的、文件仍完整的 Complete_Copy（2.10、2.15）。"""
    repo_dir = _repo_dir(cache_dir, model_id)
    directory = _records_dir(cache_dir, model_id)
    if not directory.is_dir():
        return None
    best: CompleteCopy | None = None
    for path in sorted(directory.glob("*.json")):
        copy = _read_record(path, model_id, repo_dir)
        if copy is not None and (best is None or copy.completed_at_ns > best.completed_at_ns):
            best = copy
    return best


def _emit(stream, message: str) -> None:
    stream.write(message + "\n")
    stream.flush()


def _format_size(size: int) -> str:
    if size < 1000:
        return f"{size} B"
    for unit, scale in (("KB", 10**3), ("MB", 10**6), ("GB", 10**9)):
        if size < scale * 1000 or unit == "GB":
            return f"{size / scale:.2f} {unit}"


def _download(cfg: Config, address: str, token, cache_dir: Path, timeout_s: float) -> Path:
    from huggingface_hub import HfApi, hf_hub_download

    info = HfApi(endpoint=address, token=token).model_info(
        cfg.model_id, files_metadata=True, timeout=timeout_s, token=token)
    revision = info.sha
    sizes = {sibling.rfilename: sibling.size for sibling in info.siblings or []}
    from llm_framework.registry import DEFAULT_REGISTRY
    from llm_framework.backends.base import split_backend_args

    adapter = DEFAULT_REGISTRY.get(cfg.backend) if cfg.backend in DEFAULT_REGISTRY.names() else None
    selector = getattr(adapter, "select_download_set", None)
    files = (selector(list(sizes), split_backend_args(cfg.backend_args))
             if selector else select_download_set(list(sizes)))
    snapshot_dir = _repo_dir(cache_dir, cfg.model_id) / "snapshots" / revision

    # 2.2：已在该版本 snapshot 中的文件不下载，也不发请求。
    missing = [name for name in files if not (snapshot_dir / name).exists()]
    total = sum(sizes[name] or 0 for name in missing)
    _emit(sys.stdout, f"{_PREFIX}下载计划：{cfg.model_id}（版本 {revision}），"
                      f"需要下载 {len(missing)} 个文件，共 {_format_size(total)}。")
    done = 0
    for index, name in enumerate(missing, start=1):
        hf_hub_download(repo_id=cfg.model_id, filename=name, revision=revision,
                        cache_dir=str(cache_dir), endpoint=address, token=token,
                        etag_timeout=timeout_s)
        done += sizes[name] or 0
        _emit(sys.stdout, f"{_PREFIX}下载进度：{index}/{len(missing)} 个文件，"
                          f"{_format_size(done)} / {_format_size(total)}")

    for name in files:
        file = snapshot_dir / name
        if not file.is_file():
            raise OSError(f"下载后文件不存在：{file}")
        if sizes[name] is not None and file.stat().st_size != sizes[name]:
            raise OSError(f"下载后文件大小不正确：{file}"
                          f"（{file.stat().st_size} 字节，应为 {sizes[name]} 字节）")
    write_complete_copy(cache_dir, cfg.model_id, revision, {name: sizes[name] for name in files})
    return snapshot_dir


def ensure_model(cfg: Config, *, timeout_s: float = HUB_TIMEOUT_S) -> Path:
    """下载 MODEL_ID 最新版本的 Download_Set，返回本地 snapshot 目录。

    无法连接时改用 Complete_Copy 并输出警告（2.10）；其他失败抛出 DownloadError。
    失败时不删除任何文件（2.14）。
    """
    address = hub_address(cfg)
    hf_home = cfg.hf_home.strip()
    # 导入 huggingface_hub 之前设置环境变量。HF_HOME 为空时删除它，避免库得到相对路径。
    if hf_home:
        os.environ["HF_HOME"] = hf_home
    else:
        os.environ.pop("HF_HOME", None)
    os.environ["HF_ENDPOINT"] = address
    # huggingface_hub 2.3.0 第一次构造请求头时，会不带 token 请求
    # <HF_ENDPOINT>/api/agent-harnesses（用于 user-agent 统计）。关闭它，
    # 使发往 HF_ENDPOINT 的每个请求都是下载需要的请求，并且都带 token（2.3、2.4）。
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"

    from huggingface_hub import constants

    # 2.3：HF_TOKEN 不为空时用它认证；2.13：为空时匿名，不读取本机保存的 token。
    token = False if _is_empty(cfg.hf_token) else cfg.hf_token
    cache_dir = Path(hf_home) / "hub" if hf_home else Path(constants.HF_HUB_CACHE)
    cache_dir = cache_dir.expanduser().resolve()

    try:
        return _download(cfg, address, token, cache_dir, timeout_s)
    except Exception as exc:
        kind = classify_failure(exc)
        if uses_complete_copy(kind):
            copy = find_complete_copy(cache_dir, cfg.model_id)
            if copy is not None:
                _emit(sys.stderr, f"{_PREFIX}警告：无法连接 HF_Hub：{address}。"
                                  f"使用 Model_Cache 中已有的副本（版本 {copy.revision}）："
                                  f"{copy.snapshot_dir}")
                return copy.snapshot_dir
        raise DownloadError(failure_message(kind, exc, cfg.model_id, address)) from exc
