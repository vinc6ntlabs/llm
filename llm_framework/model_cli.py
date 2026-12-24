"""Unified CLI for background model downloads, local model switching, proxy routing, and Pi binding.

Kept standard-library-only at import time; `huggingface_hub` is imported lazily inside
`llm_framework.downloader.ensure_model` only when running a download worker.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from llm_framework import redact
from llm_framework.config import PROJECT_ROOT, Config, load_config, parse_env_text
from llm_framework.downloader import _repo_dir, ensure_model, find_complete_copy
from llm_framework.model_bench import render_benchmark_summary, run_benchmark
from llm_framework.model_inspect import (
    fmt_tokens_short,
    inspect_model_params,
    read_pi_default,
    read_proxy_metadata,
    render_model_show,
)
from llm_framework.model_naming import extract_context_window, suggest_profile_name, validate_profile_name
from llm_framework.model_search import (
    SearchResult,
    build_default_backend_args,
    effective_spec_for_config,
    fmt_size,
    render_search_results,
    search_models,
)

_PREFIX = "[model] "
_PRIVATE_KEYS = ("HF_TOKEN", "HF_ENDPOINT", "HF_HOME")
PUBLIC_SUBCOMMANDS = (
    "list",
    "show",
    "search",
    "download",
    "delete",
    "status",
    "logs",
    "cancel",
    "switch",
    "test",
    "use",
    "pi-bind",
    "completion",
)


class ModelCliError(Exception):
    """User-facing CLI error with clear actionable message."""


@dataclass(frozen=True)
class ProfileInfo:
    name: str
    path: Path
    model_id: str
    backend: str
    backend_args: str
    port: int
    context_window: int | None


def _is_selectable_profile(path: Path) -> bool:
    name = path.name
    if not name.startswith(".env."):
        return False
    if name == ".env.example" or ".bak" in name:
        return False
    return path.is_file()


def list_profiles(root: Path = PROJECT_ROOT) -> list[ProfileInfo]:
    configs_dir = root / "configs"
    if not configs_dir.is_dir():
        return []
    out: list[ProfileInfo] = []
    for path in sorted(configs_dir.iterdir()):
        if not _is_selectable_profile(path):
            continue
        try:
            cfg = load_config(path, {})
        except Exception:
            continue
        out.append(
            ProfileInfo(
                name=path.name[len(".env."):],
                path=path,
                model_id=cfg.model_id,
                backend=cfg.backend,
                backend_args=cfg.backend_args,
                port=cfg.port_number,
                context_window=extract_context_window(cfg.backend_args),
            )
        )
    return out


def resolve_profile(root: Path, query: str) -> ProfileInfo:
    raw = query.strip()
    if not raw:
        raise ModelCliError("请提供模型配置名（运行 `./model.sh list` 查看可用模板）。")

    # Allow explicit file path (e.g., configs/.env.muse-glimmer-1.5-30b-nvfp4-iq3_s).
    candidate = Path(raw)
    if not candidate.is_absolute():
        candidate = (root / candidate).resolve()
    if candidate.is_file() and candidate.name.startswith(".env."):
        cfg = load_config(candidate, {})
        return ProfileInfo(
            name=candidate.name[len(".env."):],
            path=candidate,
            model_id=cfg.model_id,
            backend=cfg.backend,
            backend_args=cfg.backend_args,
            port=cfg.port_number,
            context_window=_extract_ctx(cfg.backend_args),
        )

    profiles = list_profiles(root)
    norm = raw[len(".env."):] if raw.startswith(".env.") else raw
    for prof in profiles:
        if prof.name == norm:
            return prof

    low = norm.lower()
    matches = [p for p in profiles if low in p.name.lower() or low in p.model_id.lower()]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        names = ", ".join(p.name for p in matches)
        raise ModelCliError(f"名称 `{query}` 匹配多个模板，请更具体：{names}")
    avail = ", ".join(p.name for p in profiles) or "(无)"
    raise ModelCliError(f"未找到模型模板 `{query}`。可用模板：{avail}")


def _state_dir(root: Path) -> Path:
    return root / ".venv" / ".llm-framework" / "downloads"


def _search_cache_path(root: Path) -> Path:
    return root / ".venv" / ".llm-framework" / "search-results.json"


def _save_search_results(root: Path, query: str, results: Sequence[SearchResult]) -> None:
    payload = {
        "query": query,
        "updated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "results": [r.to_dict() for r in results],
    }
    _atomic_write(
        _search_cache_path(root),
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        mode=0o644,
    )


def _load_search_results(root: Path) -> list[SearchResult]:
    path = _search_cache_path(root)
    if not path.is_file():
        return []
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        raw_items = doc.get("results") if isinstance(doc, dict) else None
        if not isinstance(raw_items, list):
            return []
        return [SearchResult.from_dict(item) for item in raw_items if isinstance(item, dict)]
    except (OSError, ValueError, KeyError):
        return []


def _parse_search_pick(query: str) -> int | None:
    raw = query.strip()
    if len(raw) >= 2 and raw[0] in ("@", "#") and raw[1:].isdigit():
        return int(raw[1:])
    return None


def create_profile_from_search(
    root: Path,
    item: SearchResult,
    *,
    chosen_file: str | None = None,
    custom_name: str | None = None,
) -> ProfileInfo:
    """Create (or reuse identical) RFC-0001 config profile under configs/.env.<name> from a search result."""
    selected_file = chosen_file or item.primary_file
    if chosen_file:
        known = {w.filename for w in item.weight_files}
        if known and chosen_file not in known:
            avail = ", ".join(sorted(known)[:8])
            raise ModelCliError(
                f"仓库 {item.repo_id} 中未找到权重文件 `{chosen_file}`。可选：{avail}"
            )

    backend_args = build_default_backend_args(item, chosen_file=selected_file)
    eff_spec = effective_spec_for_config(item.backend, item.spec_code)

    existing = list_profiles(root)
    existing_by_name = {p.name: p for p in existing}

    if custom_name:
        profile_name = custom_name.strip()
        if profile_name.startswith(".env."):
            profile_name = profile_name[len(".env."):]
        try:
            validate_profile_name(profile_name, item.backend, backend_args)
        except ValueError as exc:
            raise ModelCliError(str(exc)) from exc
        if profile_name in existing_by_name and existing_by_name[profile_name].model_id != item.repo_id:
            raise ModelCliError(
                f"配置名 `{profile_name}` 已被其他模型 {existing_by_name[profile_name].model_id} 占用，请换用其他变体名。"
            )
    else:
        # Reuse existing profile if it already points to the exact same repo, backend, and weight file.
        for prof in existing:
            if (
                prof.model_id == item.repo_id
                and prof.backend == item.backend
                and (selected_file is None or selected_file in prof.backend_args)
            ):
                return prof
        owner_hint = item.repo_id.split("/", 1)[0] if "/" in item.repo_id else item.repo_id
        profile_name = suggest_profile_name(
            item.backend,
            item.params,
            eff_spec,
            existing_names=existing_by_name.keys(),
            variant_hint=owner_hint,
        )
        try:
            validate_profile_name(profile_name, item.backend, backend_args)
        except ValueError as exc:
            raise ModelCliError(str(exc)) from exc

    target_path = root / "configs" / f".env.{profile_name}"
    if target_path.is_file():
        return resolve_profile(root, profile_name)

    content = "\n".join([
        "# Hugging Face 访问令牌（token）。下载需要申请访问权限的模型时填写，可以留空。",
        "HF_TOKEN=",
        "# Hugging Face 镜像地址，例如 https://hf-mirror.com。留空时使用 https://huggingface.co。",
        "HF_ENDPOINT=",
        "# 模型缓存目录（Hugging Face 的 HF_HOME）。留空时使用 Hugging Face 的默认缓存目录。",
        "HF_HOME=",
        f"# 要下载和运行的 Hugging Face 模型仓库名称（来源：./model.sh search，RFC-0001={profile_name}）。必填。",
        f"MODEL_ID={item.repo_id}",
        f"# 推理后端名称：{item.backend}。必填。",
        f"BACKEND={item.backend}",
        "# 直接传给推理后端的额外命令行参数。",
        f"# 智能得分：{item.benchmarks} | 无审查：{item.uncensored_note} | 随机猜测头：{item.spec_note}",
        f"BACKEND_ARGS={backend_args}",
        "# Service 监听的网络地址。留空时使用 127.0.0.1。",
        "HOST=0.0.0.0",
        "# Service 监听的端口。留空时使用 8000。",
        "PORT=8000",
    ]) + "\n"
    _atomic_write(target_path, content, mode=0o644)
    print(f"{_PREFIX}已按 RFC-0001 生成配置模板：configs/.env.{profile_name}")
    return resolve_profile(root, profile_name)


def _atomic_write(path: Path, text: str, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.tmp.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _read_root_private_env(root: Path) -> dict[str, str]:
    env_file = root / ".env"
    if not env_file.is_file():
        return {}
    try:
        parsed = parse_env_text(env_file.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return {k: parsed[k] for k in _PRIVATE_KEYS if parsed.get(k, "").strip()}


def _build_profile_config(root: Path, profile: ProfileInfo, environ: dict[str, str] | None = None) -> Config:
    env = dict(os.environ if environ is None else environ)
    private = _read_root_private_env(root)
    for k, v in private.items():
        if not env.get(k, "").strip():
            env[k] = v
    return load_config(profile.path, env)


def _cache_dir_for(cfg: Config) -> Path:
    if cfg.hf_home.strip():
        return (Path(cfg.hf_home.strip()).expanduser() / "hub").resolve()
    env_hub = os.environ.get("HF_HUB_CACHE", "").strip()
    if env_hub:
        return Path(env_hub).expanduser().resolve()
    env_home = os.environ.get("HF_HOME", "").strip()
    if env_home:
        return (Path(env_home).expanduser() / "hub").resolve()
    return (Path.home() / ".cache" / "huggingface" / "hub").resolve()


def _blobs_bytes(cache_dir: Path, model_id: str) -> int:
    blobs = _repo_dir(cache_dir, model_id) / "blobs"
    if not blobs.is_dir():
        return 0
    total = 0
    for entry in blobs.iterdir():
        try:
            if entry.is_file():
                total += entry.stat().st_size
        except OSError:
            pass
    return total


def _fmt_bytes(num: int) -> str:
    return "0 B" if num <= 0 else fmt_size(num)


def _pid_is_download_worker(pid: int) -> bool:
    if pid <= 1:
        return False
    proc = Path("/proc") / str(pid)
    try:
        stat_text = (proc / "stat").read_text(encoding="utf-8")
        state = stat_text[stat_text.rindex(")") + 2:].split()[0]
        if state in ("Z", "X"):
            return False
        cmdline = (proc / "cmdline").read_bytes().decode("utf-8", errors="replace")
        return "llm_framework.model_cli" in cmdline and "_download-worker" in cmdline
    except (OSError, ValueError, IndexError):
        return False


def _read_job(root: Path, profile_name: str) -> dict | None:
    path = _state_dir(root) / f"{profile_name}.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    pid = data.get("pid")
    alive = isinstance(pid, int) and _pid_is_download_worker(pid)
    data["alive"] = alive
    if data.get("state") == "downloading" and not alive:
        data["state"] = "stopped"
    return data


def _write_job(root: Path, profile_name: str, data: dict) -> None:
    clean = {k: v for k, v in data.items() if k != "alive"}
    _atomic_write(_state_dir(root) / f"{profile_name}.json",
                  json.dumps(clean, indent=2, ensure_ascii=False) + "\n", mode=0o644)


def _venv_python(root: Path) -> Path:
    py = root / ".venv" / "bin" / "python"
    if py.is_file():
        return py
    return Path(sys.executable)


def _active_model_pair(root: Path) -> tuple[str | None, str | None, str | None]:
    env_file = root / ".env"
    if not env_file.is_file():
        return None, None, None
    try:
        cfg = load_config(env_file, {})
        return cfg.model_id, cfg.backend, cfg.backend_args
    except Exception:
        return None, None, None


def _is_active_profile(prof: ProfileInfo, active: tuple[str | None, str | None, str | None]) -> bool:
    model_id, backend, backend_args = active
    return (prof.model_id == model_id and prof.backend == backend
            and prof.backend_args.strip() == (backend_args or "").strip())


def _find_job_for_profile(root: Path, profile_name: str, model_id: str) -> dict | None:
    job = _read_job(root, profile_name)
    if job and (job.get("alive") or job.get("model_id") == model_id):
        return job
    state_dir = _state_dir(root)
    if state_dir.is_dir():
        for p in sorted(state_dir.glob("*.json")):
            other = _read_job(root, p.stem)
            if other and other.get("alive") and other.get("model_id") == model_id:
                return other
    return job


def _cache_state_label(root: Path, profile_name: str | None, cfg: Config) -> str:
    cache_dir = _cache_dir_for(cfg)
    job = _find_job_for_profile(root, profile_name, cfg.model_id) if profile_name else None
    if job and job.get("alive"):
        dl_bytes = _blobs_bytes(cache_dir, cfg.model_id)
        return f"downloading ({_fmt_bytes(dl_bytes)})"
    if find_complete_copy(cache_dir, cfg.model_id) is not None:
        return "cached"
    partial = _blobs_bytes(cache_dir, cfg.model_id)
    return f"partial ({_fmt_bytes(partial)})" if partial > 0 else "not cached"


def cmd_list(root: Path, *, as_json: bool = False) -> int:
    profiles = list_profiles(root)
    active = _active_model_pair(root)
    proxy_meta = read_proxy_metadata(root)

    local_rows: list[dict] = []
    for prof in profiles:
        cfg = _build_profile_config(root, prof)
        summary = inspect_model_params(
            profile=prof.name,
            model_id=prof.model_id,
            backend=prof.backend,
            backend_args=prof.backend_args,
            host=cfg.values["HOST"],
            port=prof.port,
            root=root,
        )
        local_rows.append({
            "active": _is_active_profile(prof, active),
            "cache_state": _cache_state_label(root, prof.name, cfg),
            "params": summary.to_dict(),
            "summary": summary,
        })

    if as_json:
        payload = {
            "local_models": [
                {"active": row["active"], "cache_state": row["cache_state"], **row["params"]}
                for row in local_rows
            ],
            "proxy_models": [
                m for m in ((proxy_meta or {}).get("models") or []) if "aliasOf" not in m
            ],
            "proxy_aliases": (proxy_meta or {}).get("aliases") or [],
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0

    if not local_rows:
        print(f"{_PREFIX}configs/ 下没有可用模型模板。")
    else:
        print("== 本地已支持模型模板 (configs/) ==")
        print(
            f"{'':2s}{'配置名':<20s} {'后端':<7s} {'上下文':<6s} {'最大输出':<8s} "
            f"{'推测解码':<12s} {'KV':<6s} {'视觉/视频':<16s} {'缓存状态':<16s} {'MODEL_ID'}"
        )
        print("-" * 130)
        for row in local_rows:
            s = row["summary"]
            mark = "*" if row["active"] else " "
            print(
                f"{mark} {s.profile:<20s} {s.backend:<7s} {fmt_tokens_short(s.context_window):<6s} "
                f"{fmt_tokens_short(s.max_tokens):<8s} {s.speculative_short:<12s} {s.kv_short:<6s} "
                f"{s.video_short:<16s} {row['cache_state']:<16s} {s.model_id}"
            )

    if proxy_meta:
        physical = [m for m in (proxy_meta.get("models") or []) if "aliasOf" not in m]
        aliases = proxy_meta.get("aliases") or []
        alias_by_target: dict[str, list[str]] = {}
        for item in aliases:
            tgt = item.get("effective")
            if tgt:
                alias_by_target.setdefault(tgt, []).append(str(item.get("alias") or ""))
        if physical:
            print("\n== 统一代理已启用模型 (proxy/) ==")
            for m in physical:
                mid = str(m.get("id") or "")
                bound = ", ".join(alias_by_target.get(mid, []))
                bound_str = f"  [路由别名: {bound}]" if bound else ""
                inputs = ",".join(m.get("input") or [])
                print(
                    f"  - {mid:<16s} ctx={fmt_tokens_short(m.get('contextWindow')):<5s} "
                    f"maxOut={fmt_tokens_short(m.get('maxTokens')):<5s} "
                    f"input={inputs:<10s} ({m.get('name', mid)}){bound_str}"
                )

    print(
        "\n说明：* 表示当前根 .env 激活配置。查看详细运行参数请运行 `./model.sh show`（当前配置）"
        "或 `./model.sh show <配置名>`；搜索新模型请运行 `./model.sh search <关键词>`。"
    )
    return 0


def cmd_show(root: Path, query: str | None = None, *, as_json: bool = False) -> int:
    proxy_meta = read_proxy_metadata(root)
    pi_default = read_pi_default()

    if query:
        prof = resolve_profile(root, query)
        cfg = _build_profile_config(root, prof)
        summary = inspect_model_params(
            profile=prof.name,
            model_id=prof.model_id,
            backend=prof.backend,
            backend_args=prof.backend_args,
            host=cfg.values["HOST"],
            port=prof.port,
            root=root,
        )
        cache_state = _cache_state_label(root, prof.name, cfg)
        active = _is_active_profile(prof, _active_model_pair(root))
        live_state = None
        if active:
            live = _probe_local_models(prof.port)
            live_state = f"运行中 ({', '.join(live)})" if live else "未运行"
        if as_json:
            print(json.dumps({
                "is_active_env": active,
                "cache_state": cache_state,
                "live_state": live_state,
                **summary.to_dict(),
            }, indent=2, ensure_ascii=False))
            return 0
        print(render_model_show(
            summary,
            is_active_env=False,
            cache_state=cache_state,
            live_state=live_state,
        ))
        return 0

    env_file = root / ".env"
    if not env_file.is_file():
        raise ModelCliError("项目根目录尚未配置 `.env`，请先运行 `./model.sh switch <配置名>` 或 `cp configs/.env.llama-9b-no .env`。")
    cfg = load_config(env_file, {})
    active_pair = (cfg.model_id, cfg.backend, cfg.backend_args)
    matched_profile = next((p.name for p in list_profiles(root) if _is_active_profile(p, active_pair)), None)
    summary = inspect_model_params(
        profile=matched_profile,
        model_id=cfg.model_id,
        backend=cfg.backend,
        backend_args=cfg.backend_args,
        host=cfg.values["HOST"],
        port=cfg.port_number,
        root=root,
    )
    cache_state = _cache_state_label(root, matched_profile, cfg)
    live = _probe_local_models(cfg.port_number)
    live_state = f"运行中 ({', '.join(live)})" if live else "未运行"
    if as_json:
        print(json.dumps({
            "is_active_env": True,
            "cache_state": cache_state,
            "live_state": live_state,
            "proxy_aliases": (proxy_meta or {}).get("aliases") or [],
            "pi_default": {"provider": pi_default[0], "model": pi_default[1]},
            **summary.to_dict(),
        }, indent=2, ensure_ascii=False))
        return 0
    print(render_model_show(
        summary,
        is_active_env=True,
        cache_state=cache_state,
        live_state=live_state,
        proxy_meta=proxy_meta,
        pi_default=pi_default,
    ))
    return 0


def cmd_search(
    root: Path,
    query: str,
    *,
    limit: int = 8,
    backend: str = "all",
    sort: str = "downloads",
    as_json: bool = False,
    download_index: int | None = None,
    chosen_file: str | None = None,
    custom_name: str | None = None,
    foreground: bool = False,
) -> int:
    private = _read_root_private_env(root)
    hf_endpoint = os.environ.get("HF_ENDPOINT", "").strip() or private.get("HF_ENDPOINT", "")
    hf_token = os.environ.get("HF_TOKEN", "").strip() or private.get("HF_TOKEN", "")
    existing = [p.name for p in list_profiles(root)]

    try:
        results = search_models(
            query,
            limit=limit,
            backend_filter=backend,
            sort=sort,
            hf_endpoint=hf_endpoint,
            hf_token=hf_token,
            existing_profiles=existing,
        )
    except (ValueError, urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ModelCliError(f"搜索失败：{exc}") from exc

    _save_search_results(root, query, results)
    if as_json:
        print(json.dumps([r.to_dict() for r in results], indent=2, ensure_ascii=False))
    else:
        print(render_search_results(results, query))

    if download_index is not None:
        return cmd_download(
            root,
            f"@{download_index}",
            foreground=foreground,
            chosen_file=chosen_file,
            custom_name=custom_name,
        )
    return 0


def cmd_download(
    root: Path,
    query: str,
    *,
    foreground: bool = False,
    chosen_file: str | None = None,
    custom_name: str | None = None,
) -> int:
    pick_idx = _parse_search_pick(query)
    if pick_idx is not None:
        cached = _load_search_results(root)
        if not cached:
            raise ModelCliError("尚未有搜索缓存，请先运行 `./model.sh search <关键词>`。")
        if pick_idx < 1 or pick_idx > len(cached):
            raise ModelCliError(f"搜索编号 @{pick_idx} 超出范围（当前共 {len(cached)} 条，可用 @1..@{len(cached)}）。")
        prof = create_profile_from_search(
            root, cached[pick_idx - 1], chosen_file=chosen_file, custom_name=custom_name
        )
    else:
        prof = resolve_profile(root, query)
    py = _venv_python(root)
    # Verify huggingface_hub is importable before detaching so failures are immediate and loud.
    probe = subprocess.run([str(py), "-c", "import huggingface_hub"],
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15)
    if probe.returncode != 0:
        raise ModelCliError(
            f"{py} 尚未安装 huggingface_hub。请先执行一次 `./start.sh` 或在 .venv 中安装 `huggingface_hub==2.3.0`。"
        )

    existing = _find_job_for_profile(root, prof.name, prof.model_id)
    if existing and existing.get("alive"):
        print(f"{_PREFIX}任务已在后台下载中：{prof.name}（PID {existing['pid']}）")
        print(f"  日志：{existing.get('log_file')}")
        print(f"  查看进度：./model.sh status {prof.name}")
        return 0

    if foreground:
        return cmd_download_worker(root, prof.name)

    state_dir = _state_dir(root)
    state_dir.mkdir(parents=True, exist_ok=True)
    log_path = state_dir / f"{prof.name}.log"
    now = datetime.datetime.now().isoformat(timespec="seconds")

    with log_path.open("a", encoding="utf-8") as log_fh:
        log_fh.write(f"\n=== [{now}] Start background download: {prof.name} ({prof.model_id}) ===\n")
        log_fh.flush()
        proc = subprocess.Popen(
            [str(py), "-u", "-m", "llm_framework.model_cli", "_download-worker", prof.name],
            cwd=str(root),
            stdin=subprocess.DEVNULL,
            stdout=log_fh,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )

    _write_job(root, prof.name, {
        "profile": prof.name,
        "model_id": prof.model_id,
        "backend": prof.backend,
        "pid": proc.pid,
        "state": "downloading",
        "started_at": now,
        "finished_at": None,
        "log_file": str(log_path),
        "snapshot_dir": None,
        "error": None,
    })
    print(f"{_PREFIX}已启动后台下载：{prof.name} ({prof.model_id})")
    print(f"  PID:  {proc.pid}")
    print(f"  日志: {log_path}")
    print(f"  查进度: ./model.sh status {prof.name}")
    print(f"  看日志: ./model.sh logs {prof.name} -f")
    print(f"  完成后切换: ./model.sh switch {prof.name}")
    return 0


def cmd_download_worker(root: Path, profile_name: str) -> int:
    prof = resolve_profile(root, profile_name)
    cfg = _build_profile_config(root, prof)
    redact.install(cfg.hf_token, [cfg.values[k] for k in cfg.values if k != "HF_TOKEN"])

    log_path = _state_dir(root) / f"{prof.name}.log"
    started = datetime.datetime.now().isoformat(timespec="seconds")
    job = {
        "profile": prof.name,
        "model_id": prof.model_id,
        "backend": prof.backend,
        "pid": os.getpid(),
        "state": "downloading",
        "started_at": started,
        "finished_at": None,
        "log_file": str(log_path),
        "snapshot_dir": None,
        "error": None,
    }
    _write_job(root, prof.name, job)
    try:
        snapshot = ensure_model(cfg, timeout_s=30.0)
    except Exception as exc:
        job["state"] = "failed"
        job["finished_at"] = datetime.datetime.now().isoformat(timespec="seconds")
        job["error"] = str(exc)
        _write_job(root, prof.name, job)
        print(f"{_PREFIX}下载失败：{exc}", file=sys.stderr, flush=True)
        return 1

    job["state"] = "done"
    job["finished_at"] = datetime.datetime.now().isoformat(timespec="seconds")
    job["snapshot_dir"] = str(snapshot)
    _write_job(root, prof.name, job)
    print(f"{_PREFIX}下载完成：{prof.name} -> {snapshot}", flush=True)
    return 0


def _probe_local_models(port: int) -> list[str] | None:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{port}/v1/models", timeout=2) as resp:
            if resp.status != 200:
                return None
            doc = json.loads(resp.read().decode("utf-8", errors="replace"))
            return [m["id"] for m in doc.get("data", []) if isinstance(m, dict) and m.get("id")]
    except Exception:
        return None


def cmd_status(root: Path, query: str | None = None) -> int:
    state_dir = _state_dir(root)
    job_names: list[str] = []
    if query:
        job_names = [resolve_profile(root, query).name]
    elif state_dir.is_dir():
        job_names = sorted(p.stem for p in state_dir.glob("*.json"))

    print("== 后台下载任务 ==")
    if not job_names:
        print("  (无下载记录)")
    for name in job_names:
        job = _read_job(root, name)
        if not job:
            print(f"  - {name}: 无下载记录")
            continue
        model_id = job.get("model_id", "")
        try:
            prof = resolve_profile(root, name)
            cache_dir = _cache_dir_for(_build_profile_config(root, prof))
            disk_bytes = _blobs_bytes(cache_dir, model_id)
            cached = find_complete_copy(cache_dir, model_id) is not None
        except Exception:
            disk_bytes = 0
            cached = False
        pid_str = f"PID={job.get('pid')}" if job.get("alive") else "未运行"
        extra = "cached" if cached else f"已落盘 {_fmt_bytes(disk_bytes)}"
        print(f"  - {name}: state={job.get('state')} ({pid_str}, {extra})")
        if job.get("error"):
            print(f"    error: {job['error']}")
        log_file = Path(job.get("log_file", ""))
        if log_file.is_file():
            tail = log_file.read_text(encoding="utf-8", errors="replace").splitlines()[-3:]
            for line in tail:
                if line.strip():
                    print(f"    | {line[:120]}")

    print("== 当前本地服务 (.env) ==")
    env_file = root / ".env"
    if env_file.is_file():
        try:
            cfg = load_config(env_file, {})
            live = _probe_local_models(cfg.port_number)
            live_str = f"运行中 ({', '.join(live)})" if live else "未运行"
            print(f"  MODEL_ID={cfg.model_id} | BACKEND={cfg.backend} | PORT={cfg.port_number} | 状态={live_str}")
        except Exception as exc:
            print(f"  .env 读取失败: {exc}")
    else:
        print("  未配置根 .env")
    return 0


def cmd_logs(root: Path, query: str, *, lines: int = 40, follow: bool = False) -> int:
    prof = resolve_profile(root, query)
    log_path = _state_dir(root) / f"{prof.name}.log"
    if not log_path.is_file():
        raise ModelCliError(f"没有找到 {prof.name} 的下载日志：{log_path}")
    if follow:
        os.execvp("tail", ["tail", "-n", str(lines), "-f", str(log_path)])
    content = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    for line in content[-lines:]:
        print(line)
    return 0


def _dir_size(path: Path) -> int:
    if path.is_symlink():
        return 0
    if path.is_file():
        try:
            return path.stat().st_size
        except OSError:
            return 0
    if not path.is_dir():
        return 0
    total = 0
    for child in path.rglob("*"):
        if child.is_file() and not child.is_symlink():
            try:
                total += child.stat().st_size
            except OSError:
                pass
    return total


def _find_exclusive_shared_blobs(cache_dir: Path, repo_dir: Path) -> list[Path]:
    """Find hub/blobs/<xx>/<hash> files referenced ONLY by repo_dir (never by any other repo)."""
    shared_blobs_root = (cache_dir / "blobs").resolve()
    if not shared_blobs_root.is_dir() or not repo_dir.is_dir():
        return []

    refs: dict[Path, set[str]] = {}
    for repo in cache_dir.glob("models--*"):
        if not repo.is_dir():
            continue
        for entry in repo.rglob("*"):
            if entry.is_symlink():
                try:
                    target = (entry.parent / os.readlink(entry)).resolve()
                except OSError:
                    continue
                if shared_blobs_root in target.parents:
                    refs.setdefault(target, set()).add(repo.name)

    exclusive: list[Path] = []
    for target, owners in sorted(refs.items()):
        if owners == {repo_dir.name} and target.is_file():
            exclusive.append(target)
    return exclusive


def _find_companion_files(root: Path, prof: ProfileInfo, other_profiles: Sequence[ProfileInfo]) -> list[tuple[str, Path]]:
    """Find model-specific companion files (mmproj, --mmproj-url llama.cpp cache, draft, cvec) not used by other profiles."""
    from llm_framework.backends.base import split_backend_args
    from llm_framework.model_naming import flag_value

    tokens = split_backend_args(prof.backend_args) if prof.backend_args.strip() else []
    other_args_blob = "\n".join(p.backend_args for p in other_profiles)
    models_root = (root / ".venv" / ".llm-framework" / "models").resolve()
    llama_cache = (Path.home() / ".cache" / "llama.cpp").resolve()

    found: list[tuple[str, Path]] = []
    seen: set[Path] = set()

    def _add(label: str, path: Path) -> None:
        key = path.absolute()
        if key not in seen and (path.exists() or path.is_symlink()):
            seen.add(key)
            found.append((label, path))

    # 1. Local companion files under .venv/.llm-framework/models/ (--mmproj, --model-draft, --control-vector*)
    for flag in ("--mmproj", "--model-draft", "-md", "--control-vector", "--control-vector-scaled"):
        raw = flag_value(tokens, flag)
        if not raw:
            continue
        file_part = raw.rsplit(":", 1)[0] if flag == "--control-vector-scaled" and ":" in raw else raw
        if file_part in other_args_blob or Path(file_part).name in other_args_blob:
            continue
        p = Path(file_part)
        if not p.is_absolute():
            p = (root / p)
        try:
            parent_ok = models_root in p.parent.resolve().parents or p.parent.resolve() == models_root
        except OSError:
            parent_ok = False
        if parent_ok and (p.exists() or p.is_symlink()):
            _add("伴随模型文件", p)
            # If this is a symlink into an HF repo cache dir not referenced by other profiles, track that repo too.
            if p.is_symlink():
                try:
                    real = p.resolve()
                    for anc in real.parents:
                        if anc.name.startswith("models--") and anc.parent.name == "hub":
                            if anc.name not in other_args_blob:
                                _add("伴随 HF 缓存目录", anc)
                                lock = anc.parent / ".locks" / anc.name
                                if lock.is_dir():
                                    _add("伴随 HF 锁目录", lock)
                            break
                except OSError:
                    pass

    # 2. llama.cpp --mmproj-url downloaded cache under ~/.cache/llama.cpp/
    mmproj_url = flag_value(tokens, "--mmproj-url")
    if mmproj_url:
        fname = mmproj_url.rstrip("/").rsplit("/", 1)[-1]
        if fname and fname not in other_args_blob:
            for suffix in ("", ".etag", ".lock"):
                candidate = llama_cache / f"{fname}{suffix}"
                if candidate.is_file():
                    _add("llama.cpp 视觉缓存", candidate)

    return found


def _find_pi_model_entries(model_id: str, *, pi_models_path: Path | None = None) -> list[tuple[str, str]]:
    """Return [(provider_name, model_id)] matching model_id in ~/.pi/agent/models.json (excluding proxy)."""
    target = pi_models_path or (Path.home() / ".pi" / "agent" / "models.json")
    if not target.is_file():
        return []
    try:
        doc = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    providers = doc.get("providers") if isinstance(doc, dict) else None
    if not isinstance(providers, dict):
        return []
    matches: list[tuple[str, str]] = []
    for prov_name, prov in providers.items():
        if prov_name == "proxy" or not isinstance(prov, dict):
            continue
        for m in prov.get("models") or []:
            if isinstance(m, dict) and m.get("id") == model_id:
                matches.append((prov_name, model_id))
    return matches


def _remove_pi_model_entries(model_id: str, *, pi_models_path: Path | None = None) -> list[str]:
    """Remove direct model entries for model_id from ~/.pi/agent/models.json, dropping empty providers."""
    target = pi_models_path or (Path.home() / ".pi" / "agent" / "models.json")
    if not target.is_file():
        return []
    doc = json.loads(target.read_text(encoding="utf-8"))
    providers = doc.get("providers")
    if not isinstance(providers, dict):
        return []
    removed: list[str] = []
    empty_providers: list[str] = []
    for prov_name, prov in providers.items():
        if prov_name == "proxy" or not isinstance(prov, dict):
            continue
        models = prov.get("models")
        if not isinstance(models, list):
            continue
        kept = [m for m in models if not (isinstance(m, dict) and m.get("id") == model_id)]
        if len(kept) != len(models):
            prov["models"] = kept
            removed.append(f"{prov_name}/{model_id}")
            if not kept:
                empty_providers.append(prov_name)
    for prov_name in empty_providers:
        del providers[prov_name]
    if removed:
        _atomic_write(target, json.dumps(doc, indent=2, ensure_ascii=False) + "\n", mode=0o600)
    return removed


def cmd_delete(
    root: Path,
    query: str,
    *,
    cache_only: bool = False,
    config_only: bool = False,
    dry_run: bool = False,
    yes: bool = False,
    force: bool = False,
    pi_models_path: Path | None = None,
) -> int:
    """Safely delete a model's downloaded files and config to revert to the pre-download state."""
    if cache_only and config_only:
        raise ModelCliError("`--cache-only` 与 `--config-only` 不能同时使用。")

    prof = resolve_profile(root, query)
    cfg = _build_profile_config(root, prof)
    active_pair = _active_model_pair(root)
    is_active = _is_active_profile(prof, active_pair)

    if is_active:
        live = _probe_local_models(cfg.port_number)
        if live and cfg.model_id in live:
            raise ModelCliError(
                f"模型 {prof.name} ({cfg.model_id}) 正在运行中（端口 {cfg.port_number}），"
                "请先执行 `./stop.sh` 或 `./model.sh switch <其他模型>` 后再删除。"
            )
        if not force:
            raise ModelCliError(
                f"模型 {prof.name} 是当前根目录 `.env` 的激活配置；"
                "请先切换其他模型，或追加 `--force` 强制删除。"
            )

    remove_cache = not config_only
    remove_config = not cache_only

    cache_dir = _cache_dir_for(cfg)
    repo_dir = _repo_dir(cache_dir, prof.model_id)
    lock_dir = cache_dir / ".locks" / repo_dir.name
    other_profiles = [p for p in list_profiles(root) if p.name != prof.name]
    other_sharing = [p.name for p in other_profiles if p.model_id == prof.model_id]

    targets_desc: list[tuple[str, Path, int]] = []
    exclusive_blobs: list[Path] = []
    skipped_shared_cache = False

    if remove_cache:
        if other_sharing and not force:
            skipped_shared_cache = True
        else:
            if repo_dir.is_dir():
                exclusive_blobs = _find_exclusive_shared_blobs(cache_dir, repo_dir)
                for blob in exclusive_blobs:
                    targets_desc.append(("共享缓存 blob（独占）", blob, _dir_size(blob)))
                targets_desc.append(("HF 仓库缓存目录", repo_dir, _dir_size(repo_dir)))
            if lock_dir.is_dir():
                targets_desc.append(("HF 下载锁目录", lock_dir, _dir_size(lock_dir)))
            for label, comp_path in _find_companion_files(root, prof, other_profiles):
                targets_desc.append((label, comp_path, _dir_size(comp_path)))

    state_dir = _state_dir(root)
    job = _find_job_for_profile(root, prof.name, prof.model_id)
    for suffix in (".json", ".log"):
        state_file = state_dir / f"{prof.name}{suffix}"
        if state_file.is_file():
            targets_desc.append(("下载状态/日志", state_file, _dir_size(state_file)))

    if remove_config and prof.path.is_file():
        targets_desc.append(("配置模板", prof.path, _dir_size(prof.path)))

    pi_entries: list[tuple[str, str]] = []
    if remove_config and (not other_sharing or force):
        pi_entries = _find_pi_model_entries(prof.model_id, pi_models_path=pi_models_path)

    total_bytes = sum(sz for _, _, sz in targets_desc)
    print(f"== 删除计划（还原到下载前状态）：{prof.name} ({prof.model_id}) ==")
    if skipped_shared_cache:
        print(
            f"  [保留缓存] 其他模板仍在引用同一 MODEL_ID：{', '.join(other_sharing)}"
            "（如需连同缓存一并删除请加 `--force`）"
        )
    if job and job.get("alive"):
        print(f"  [将先中止后台下载] PID={job.get('pid')}")
    if not targets_desc and not pi_entries:
        print("  (没有可删除的本地文件、缓存或配置)")
        return 0
    for label, path, sz in targets_desc:
        print(f"  - [{label}] {path} ({_fmt_bytes(sz)})")
    for prov_name, mid in pi_entries:
        print(f"  - [Pi 直连配置] ~/.pi/agent/models.json -> {prov_name}/{mid}")
    print(f"预计释放空间：{_fmt_bytes(total_bytes)}")

    if dry_run:
        print(f"{_PREFIX}--dry-run 预览模式，未删除任何文件。")
        return 0

    if not yes:
        if not sys.stdin.isatty():
            raise ModelCliError("非交互终端拒绝直接删除；请先用 `--dry-run` 预览，确认后追加 `-y` / `--yes` 执行。")
        try:
            ans = input("确认执行以上删除操作？[y/N]: ").strip().lower()
        except EOFError:
            ans = ""
        if ans not in ("y", "yes"):
            print(f"{_PREFIX}已取消删除。")
            return 0

    if job and job.get("alive"):
        cmd_cancel(root, prof.name)

    for _, path, _ in targets_desc:
        if path in exclusive_blobs:
            if path.exists():
                path.unlink()
            for side in (".lock", ".refs"):
                s_path = path.with_name(path.name + side)
                if s_path.exists():
                    s_path.unlink()
            if path.parent.is_dir() and not any(path.parent.iterdir()):
                path.parent.rmdir()
        elif path.is_symlink() or path.is_file():
            path.unlink()
        elif path.is_dir():
            shutil.rmtree(path, ignore_errors=False)

    if pi_entries:
        _remove_pi_model_entries(prof.model_id, pi_models_path=pi_models_path)

    print(f"{_PREFIX}已删除：{prof.name}（共释放 {_fmt_bytes(total_bytes)}，已还原至下载前状态）。")
    return 0


def cmd_cancel(root: Path, query: str) -> int:
    prof = resolve_profile(root, query)
    job = _read_job(root, prof.name)
    if not job or not job.get("alive"):
        print(f"{_PREFIX}{prof.name} 当前没有运行中的后台下载任务。")
        return 0
    pid = int(job["pid"])
    try:
        os.killpg(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline and _pid_is_download_worker(pid):
        time.sleep(0.1)
    if _pid_is_download_worker(pid):
        try:
            os.killpg(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    job["state"] = "cancelled"
    job["finished_at"] = datetime.datetime.now().isoformat(timespec="seconds")
    _write_job(root, prof.name, job)
    print(f"{_PREFIX}已取消后台下载：{prof.name}（PID {pid}；已下载的分片已保留，后续可断点续传）。")
    return 0


def _check_native_binary(root: Path, backend: str) -> None:
    venv_bin = root / ".venv" / "bin"
    if backend == "llama" and not (venv_bin / "llama-server").is_file():
        raise ModelCliError("缺少 .venv/bin/llama-server，请先运行 `scripts/install_llama.sh --cuda`。")
    if backend == "muse" and not (venv_bin / "muse").is_file():
        raise ModelCliError("缺少 .venv/bin/muse，请先运行 `scripts/install_muse.sh`。")
    if backend == "basalt" and not (venv_bin / "basalt").is_file():
        raise ModelCliError("缺少 .venv/bin/basalt，请先运行 `scripts/install_basalt.sh`。")


def write_switched_env(root: Path, profile: ProfileInfo) -> Path | None:
    """Copy profile into root .env while preserving private HF_TOKEN/HF_ENDPOINT/HF_HOME."""
    env_file = root / ".env"
    private = _read_root_private_env(root)
    backup: Path | None = None
    if env_file.is_file():
        ts = datetime.datetime.now().strftime("%Y%m%d%H%M%S")
        backup = root / f".env.bak.{ts}"
        shutil.copy2(env_file, backup)
        if private.get("HF_TOKEN"):
            os.chmod(backup, 0o600)

    lines = profile.path.read_text(encoding="utf-8").splitlines()
    out: list[str] = []
    seen: set[str] = set()
    for line in lines:
        replaced = False
        for key in _PRIVATE_KEYS:
            if line.startswith(f"{key}="):
                seen.add(key)
                if key in private and not line.split("=", 1)[1].strip():
                    out.append(f"{key}={private[key]}")
                    replaced = True
                break
        if not replaced:
            out.append(line)
    for key in _PRIVATE_KEYS:
        if key in private and key not in seen:
            out.insert(0, f"{key}={private[key]}")

    mode = 0o600 if private.get("HF_TOKEN") else 0o644
    _atomic_write(env_file, "\n".join(out) + "\n", mode=mode)
    return backup


def _wait_service_ready(port: int, expected_model: str, proc: subprocess.Popen,
                        timeout_s: float) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            return False
        models = _probe_local_models(port)
        if models and expected_model in models:
            return True
        time.sleep(1.0)
    return False


def _sync_proxy(root: Path, *, set_default_local: bool) -> None:
    proxy_dir = root / "proxy"
    switch_sh = proxy_dir / "switch.sh"
    start_sh = proxy_dir / "start.sh"
    if not switch_sh.is_file():
        return
    if set_default_local:
        res = subprocess.run([str(switch_sh), "local-llm"], cwd=str(proxy_dir),
                             stdin=subprocess.DEVNULL)
        if res.returncode != 0:
            raise ModelCliError("更新 proxy 路由失败（见上方输出）。")
    elif start_sh.is_file():
        subprocess.run([str(start_sh)], cwd=str(proxy_dir), stdin=subprocess.DEVNULL, check=False)


def cmd_switch(root: Path, query: str, *, allow_download: bool = False,
               foreground: bool = False, no_start: bool = False,
               keep_proxy: bool = False, timeout_s: float = 180.0) -> int:
    prof = resolve_profile(root, query)
    _check_native_binary(root, prof.backend)

    cfg = _build_profile_config(root, prof)
    cache_dir = _cache_dir_for(cfg)
    cached = find_complete_copy(cache_dir, prof.model_id) is not None
    if not cached and not allow_download and not no_start:
        job = _read_job(root, prof.name)
        hint = (f"该模型正在后台下载（PID {job['pid']}），请先等待完成：`./model.sh status {prof.name}`"
                if job and job.get("alive")
                else f"请先后台下载：`./model.sh download {prof.name}`（或追加 `--allow-download` 强制边下边切）。")
        raise ModelCliError(
            f"模型 {prof.name} ({prof.model_id}) 尚未完成本地缓存，已中止切换以免中断当前服务。{hint}"
        )

    backup = write_switched_env(root, prof)
    print(f"{_PREFIX}已切换根 .env -> {prof.name} ({prof.model_id}, backend={prof.backend})")
    if backup:
        print(f"{_PREFIX}原 .env 已备份：{backup.name}")

    if no_start:
        if not keep_proxy:
            _sync_proxy(root, set_default_local=True)
        print(f"{_PREFIX}已跳过启动服务（--no-start）。后续执行 `./start.sh` 启动。")
        return 0

    print(f"{_PREFIX}正在停止旧本地服务...")
    stop_res = subprocess.run([str(root / "stop.sh")], cwd=str(root), stdin=subprocess.DEVNULL)
    if stop_res.returncode != 0:
        raise ModelCliError("停止旧服务失败，已中止启动新模型。")

    if foreground:
        if not keep_proxy:
            # Render proxy runtime before execing into foreground start.sh.
            _sync_proxy(root, set_default_local=True)
        os.execv(str(root / "start.sh"), [str(root / "start.sh")])

    service_log = root / ".venv" / ".llm-framework" / "service.log"
    service_log.parent.mkdir(parents=True, exist_ok=True)
    now = datetime.datetime.now().isoformat(timespec="seconds")
    with service_log.open("a", encoding="utf-8") as log_fh:
        log_fh.write(f"\n=== [{now}] Start local service: {prof.name} ({prof.model_id}) ===\n")
        log_fh.flush()
        proc = subprocess.Popen(
            [str(root / "start.sh")],
            cwd=str(root),
            stdin=subprocess.DEVNULL,
            stdout=log_fh,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )

    print(f"{_PREFIX}已在后台启动 {prof.name}（PID {proc.pid}，日志 {service_log}），等待就绪...")
    if not _wait_service_ready(prof.port, prof.model_id, proc, timeout_s):
        tail = service_log.read_text(encoding="utf-8", errors="replace").splitlines()[-20:]
        detail = "\n".join(tail)
        raise ModelCliError(
            f"新服务未在 {timeout_s:g}s 内就绪（退出码={proc.poll()}）。最近日志：\n{detail}"
        )

    print(f"{_PREFIX}本地服务已就绪：http://127.0.0.1:{prof.port}/v1 ({prof.model_id})")
    if not keep_proxy:
        _sync_proxy(root, set_default_local=True)
    return 0


def cmd_use(root: Path, proxy_args: Sequence[str]) -> int:
    switch_sh = root / "proxy" / "switch.sh"
    if not switch_sh.is_file():
        raise ModelCliError(f"未找到代理切换脚本：{switch_sh}")
    res = subprocess.run([str(switch_sh), *proxy_args], cwd=str(root / "proxy"))
    return res.returncode


def cmd_test(
    root: Path,
    query: str | None = None,
    *,
    mode: str = "standard",
    target_tokens: int | None = None,
    switch_first: bool = False,
    skip_vision: bool = False,
    skip_proxy: bool = False,
    output_path: str | None = None,
    as_json: bool = False,
) -> int:
    """Run model stability and performance benchmarks against a running local model."""
    if query:
        prof = resolve_profile(root, query)
        model_id = prof.model_id
        backend = prof.backend
        backend_args = prof.backend_args
        port = prof.port
        profile_name: str | None = prof.name
        live_models = _probe_local_models(port)
        if not live_models or model_id not in live_models:
            if switch_first:
                rc = cmd_switch(root, prof.name)
                if rc != 0:
                    return rc
            else:
                running_desc = f"当前运行中：{', '.join(live_models)}" if live_models else f"端口 {port} 未运行服务"
                raise ModelCliError(
                    f"模型 {prof.name} ({model_id}) 未就绪（{running_desc}）；"
                    f"请先执行 `./model.sh switch {prof.name}`，或追加 `--switch` 自动切换后测试。"
                )
    else:
        env_path = root / ".env"
        if not env_path.is_file():
            raise ModelCliError("未找到根目录 .env；请先执行 `./model.sh switch <配置名>` 启动模型。")
        cfg = load_config(env_path, {})
        model_id = cfg.model_id
        backend = cfg.backend
        backend_args = cfg.backend_args
        port = cfg.port_number
        profile_name = None
        for prof in list_profiles(root):
            if prof.model_id == model_id and prof.backend == backend:
                profile_name = prof.name
                break
        live_models = _probe_local_models(port)
        if not live_models:
            raise ModelCliError(
                f"当前本地推理服务未运行（http://127.0.0.1:{port}/v1 无响应）；"
                "请先执行 `./start.sh` 或 `./model.sh switch <配置名>`。"
            )
        if model_id not in live_models:
            model_id = live_models[0]

    params = inspect_model_params(
        profile=profile_name,
        model_id=model_id,
        backend=backend,
        backend_args=backend_args,
        port=port,
        root=root,
    )
    supports_vision = params.vision.startswith("开启")
    local_base = f"http://127.0.0.1:{port}/v1"

    try:
        report = run_benchmark(
            root=root,
            model_id=model_id,
            backend=backend,
            local_base_url=local_base,
            context_window=params.context_window,
            supports_vision=supports_vision,
            mode=mode,
            target_tokens=target_tokens,
            skip_vision=skip_vision,
            skip_proxy=skip_proxy,
            progress_stream=sys.stderr if as_json else sys.stdout,
        )
    except ValueError as exc:
        raise ModelCliError(str(exc)) from exc

    if output_path:
        out = Path(output_path)
        if not out.is_absolute():
            out = root / out
        _atomic_write(out, json.dumps(report, indent=2, ensure_ascii=False) + "\n", mode=0o644)
        if not as_json:
            print(f"{_PREFIX}已保存测试报告 JSON：{out}")

    if as_json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(render_benchmark_summary(report), end="")
    return 0 if report.get("all_passed") else 1


def bind_pi_default_to_proxy(settings_path: Path | None = None) -> tuple[bool, Path | None]:
    """Point Pi's defaultProvider/defaultModel permanently to proxy/default."""
    target = settings_path or (Path.home() / ".pi" / "agent" / "settings.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    data: dict = {}
    if target.is_file():
        raw = target.read_text(encoding="utf-8")
        if raw.strip():
            data = json.loads(raw)

    changed = data.get("defaultProvider") != "proxy" or data.get("defaultModel") != "default"
    backup: Path | None = None
    if changed:
        if target.is_file():
            ts = datetime.datetime.now().strftime("%Y%m%d%H%M%S")
            backup = target.with_name(f"{target.name}.bak.{ts}")
            shutil.copy2(target, backup)
        data["defaultProvider"] = "proxy"
        data["defaultModel"] = "default"
        _atomic_write(target, json.dumps(data, indent=2, ensure_ascii=False) + "\n", mode=0o600)
    return changed, backup


def generate_completion_script(shell: str = "bash") -> str:
    """Return a fast pure-shell Tab completion script for `./model.sh`."""
    subs = " ".join(PUBLIC_SUBCOMMANDS)
    bash_body = f'''# Tab completion for ./model.sh (generated by `./model.sh completion bash`)
_model_sh_complete() {{
    local cur prev cmd subcommands root_dir
    COMPREPLY=()
    cur="${{COMP_WORDS[COMP_CWORD]}}"
    prev="${{COMP_WORDS[COMP_CWORD-1]}}"
    subcommands="{subs}"

    if [[ $COMP_CWORD -eq 1 ]]; then
        COMPREPLY=( $(compgen -W "$subcommands" -- "$cur") )
        return 0
    fi

    cmd="${{COMP_WORDS[1]}}"
    root_dir="$(cd "$(dirname "${{COMP_WORDS[0]}}")" 2>/dev/null && pwd)"
    [[ -d "$root_dir/configs" ]] || root_dir="$PWD"

    _model_sh_profiles() {{
        local f name
        for f in "$root_dir"/configs/.env.*; do
            [[ -f "$f" ]] || continue
            name="${{f##*/.env.}}"
            [[ "$name" == "example" || "$name" == *.bak* ]] && continue
            printf '%s\\n' "$name"
        done
    }}

    _model_sh_proxy_models() {{
        local meta="$root_dir/proxy/.runtime/models-meta.json"
        [[ -f "$meta" ]] || return 0
        grep -oE '"id":[[:space:]]*"[^"]+"' "$meta" 2>/dev/null | sed -E 's/.*"([^"]+)"$/\\1/' | sort -u
    }}

    _model_sh_search_picks() {{
        local cache="$root_dir/.venv/.llm-framework/search-results.json"
        [[ -f "$cache" ]] || return 0
        grep -oE '"index":[[:space:]]*[0-9]+' "$cache" 2>/dev/null | sed -E 's/.*:[[:space:]]*/@/'
    }}

    case "$cmd" in
        list)
            COMPREPLY=( $(compgen -W "--json" -- "$cur") )
            ;;
        show)
            if [[ "$cur" == -* ]]; then
                COMPREPLY=( $(compgen -W "--json" -- "$cur") )
            else
                COMPREPLY=( $(compgen -W "$(_model_sh_profiles)" -- "$cur") )
            fi
            ;;
        search)
            case "$prev" in
                --backend) COMPREPLY=( $(compgen -W "all basalt llama muse vllm" -- "$cur") ); return 0 ;;
                --sort)    COMPREPLY=( $(compgen -W "downloads likes size" -- "$cur") ); return 0 ;;
            esac
            if [[ "$cur" == -* ]]; then
                COMPREPLY=( $(compgen -W "-n --limit --backend --sort --json --download --file --as --foreground" -- "$cur") )
            fi
            ;;
        download)
            if [[ "$cur" == -* ]]; then
                COMPREPLY=( $(compgen -W "--file --as --foreground" -- "$cur") )
            else
                COMPREPLY=( $(compgen -W "$(_model_sh_profiles) $(_model_sh_search_picks)" -- "$cur") )
            fi
            ;;
        delete)
            if [[ "$cur" == -* ]]; then
                COMPREPLY=( $(compgen -W "--cache-only --config-only --dry-run -y --yes --force" -- "$cur") )
            else
                COMPREPLY=( $(compgen -W "$(_model_sh_profiles)" -- "$cur") )
            fi
            ;;
        status|cancel)
            COMPREPLY=( $(compgen -W "$(_model_sh_profiles)" -- "$cur") )
            ;;
        logs)
            if [[ "$cur" == -* ]]; then
                COMPREPLY=( $(compgen -W "-n --lines -f --follow" -- "$cur") )
            else
                COMPREPLY=( $(compgen -W "$(_model_sh_profiles)" -- "$cur") )
            fi
            ;;
        switch)
            if [[ "$cur" == -* ]]; then
                COMPREPLY=( $(compgen -W "--allow-download --foreground --no-start --keep-proxy --timeout" -- "$cur") )
            else
                COMPREPLY=( $(compgen -W "$(_model_sh_profiles)" -- "$cur") )
            fi
            ;;
        test)
            case "$prev" in
                --mode) COMPREPLY=( $(compgen -W "quick standard stress" -- "$cur") ); return 0 ;;
            esac
            if [[ "$cur" == -* ]]; then
                COMPREPLY=( $(compgen -W "--mode --target-tokens --switch --skip-vision --skip-proxy --output --json" -- "$cur") )
            else
                COMPREPLY=( $(compgen -W "$(_model_sh_profiles)" -- "$cur") )
            fi
            ;;
        use)
            if [[ "$cur" == -* ]]; then
                COMPREPLY=( $(compgen -W "--all --default --opus --sonnet --haiku --set" -- "$cur") )
            else
                COMPREPLY=( $(compgen -W "$(_model_sh_proxy_models)" -- "$cur") )
            fi
            ;;
        completion)
            if [[ "$cur" == -* ]]; then
                COMPREPLY=( $(compgen -W "--install" -- "$cur") )
            else
                COMPREPLY=( $(compgen -W "bash zsh" -- "$cur") )
            fi
            ;;
    esac
}}
complete -F _model_sh_complete ./model.sh model.sh
'''
    if shell == "zsh":
        return "autoload -Uz bashcompinit && bashcompinit\n" + bash_body
    if shell == "bash":
        return bash_body
    raise ModelCliError(f"不支持的 shell：`{shell}`（可选：bash、zsh）。")


def install_completion(shell: str = "bash", *, home: Path | None = None) -> tuple[Path, Path | None]:
    """Install Tab completion for ./model.sh idempotently under the user's home directory."""
    home_dir = home or Path.home()
    script = generate_completion_script(shell)
    if shell == "bash":
        comp_file = home_dir / ".local" / "share" / "bash-completion" / "completions" / "model.sh"
        _atomic_write(comp_file, script, mode=0o644)
        loader = home_dir / ".bash_completion"
        marker = f'[ -f "{comp_file}" ] && . "{comp_file}"'
        existing = loader.read_text(encoding="utf-8") if loader.is_file() else ""
        if marker not in existing:
            prefix = existing if (not existing or existing.endswith("\n")) else existing + "\n"
            _atomic_write(loader, prefix + marker + "\n", mode=0o644)
        return comp_file, loader
    if shell == "zsh":
        comp_file = home_dir / ".zsh" / "completions" / "model.sh.zsh"
        _atomic_write(comp_file, script, mode=0o644)
        return comp_file, None
    raise ModelCliError(f"不支持的 shell：`{shell}`（可选：bash、zsh）。")


def main(argv: Sequence[str] | None = None, *, root: Path = PROJECT_ROOT) -> int:
    parser = argparse.ArgumentParser(
        prog="./model.sh",
        description="后台下载模型、一键切换本地模型及 Proxy 路由（无需修改 Pi 配置）。",
    )
    sub = parser.add_subparsers(dest="cmd")

    p_list = sub.add_parser("list", help="列出所有已支持的本地与代理模型、核心参数与缓存状态")
    p_list.add_argument("--json", dest="as_json", action="store_true", help="以 JSON 输出模型列表")

    p_show = sub.add_parser(
        "show",
        help="查看当前激活配置（.env）或指定模板的完整运行参数（上下文、最大单次输出、推测解码、KV 量化、动态视觉/视频等）",
    )
    p_show.add_argument("name", nargs="?", help="可选：模型配置名或关键字（留空时查看当前激活的根 .env）")
    p_show.add_argument("--json", dest="as_json", action="store_true", help="以 JSON 输出配置参数")

    p_search = sub.add_parser(
        "search",
        help="在线搜索 Hugging Face 模型，展示智能得分、权重大小、是否无审查、随机猜测头及一键后台下载命令",
    )
    p_search.add_argument("query", nargs="+", help="搜索关键词（如 muse glimmer 30b、qwen3.8 27b gguf）")
    p_search.add_argument("-n", "--limit", type=int, default=6, help="返回结果数量（默认 6）")
    p_search.add_argument(
        "--backend",
        choices=("all", "basalt", "llama", "muse", "vllm"),
        default="all",
        help="按推理后端过滤",
    )
    p_search.add_argument(
        "--sort",
        choices=("downloads", "likes", "size"),
        default="downloads",
        help="排序方式：downloads / likes / size",
    )
    p_search.add_argument("--json", dest="as_json", action="store_true", help="以 JSON 输出搜索结果")
    p_search.add_argument("--download", type=int, metavar="N", help="搜索后直接按编号 N 生成配置并后台下载")
    p_search.add_argument("--file", dest="chosen_file", help="配合 --download 指定仓库内特定权重文件")
    p_search.add_argument("--as", dest="custom_name", help="配合 --download 指定自定义 RFC-0001 配置名")
    p_search.add_argument("--foreground", action="store_true", help="配合 --download 在前台执行下载")

    p_dl = sub.add_parser("download", help="后台下载指定模型（支持配置名、关键字或搜索结果 @1）")
    p_dl.add_argument("name", help="configs/.env.<name> 名称、唯一关键字，或搜索编号 @1")
    p_dl.add_argument("--file", dest="chosen_file", help="从搜索结果 @N 下载时指定具体权重文件名")
    p_dl.add_argument("--as", dest="custom_name", help="从搜索结果 @N 生成配置时指定自定义 RFC-0001 名称")
    p_dl.add_argument("--foreground", action="store_true", help="在前台执行下载")

    p_del = sub.add_parser("delete", help="安全删除模型本地缓存与配置模板（保护共享 blob 与运行中服务）")
    p_del.add_argument("name", help="模型配置名或唯一关键字（如 muse、vllm-20b-dflash）")
    p_del.add_argument("--cache-only", action="store_true", help="仅清理本地下载缓存，保留 configs/.env.<名称> 模板")
    p_del.add_argument("--config-only", action="store_true", help="仅删除配置模板，保留本地下载缓存")
    p_del.add_argument("--dry-run", action="store_true", help="仅预览待删除文件与释放空间，不执行删除")
    p_del.add_argument("-y", "--yes", action="store_true", help="跳过交互确认直接执行删除")
    p_del.add_argument("--force", action="store_true", help="允许删除当前 .env 引用（未运行）或与其他模板共享缓存的模型")

    p_st = sub.add_parser("status", help="查看后台下载进度与当前服务状态")
    p_st.add_argument("name", nargs="?", help="可选：只看指定模型")

    p_log = sub.add_parser("logs", help="查看下载日志")
    p_log.add_argument("name", help="模型配置名或关键字")
    p_log.add_argument("-n", "--lines", type=int, default=40)
    p_log.add_argument("-f", "--follow", action="store_true")

    p_cancel = sub.add_parser("cancel", help="取消后台下载任务（保留已下载分片以便断点续传）")
    p_cancel.add_argument("name", help="模型配置名或关键字")

    p_sw = sub.add_parser("switch", help="一键切换本地模型并自动刷新 proxy（不改 Pi 配置）")
    p_sw.add_argument("name", help="模型配置名或关键字（如 muse、27b、dflash）")
    p_sw.add_argument("--allow-download", action="store_true", help="未缓存时仍强制切换并下载")
    p_sw.add_argument("--foreground", action="store_true", help="在前台启动 ./start.sh")
    p_sw.add_argument("--no-start", action="store_true", help="只切 .env 和 proxy，不启停服务")
    p_sw.add_argument("--keep-proxy", action="store_true", help="不修改 proxy 默认别名")
    p_sw.add_argument("--timeout", type=float, default=180.0, help="等待本地服务就绪超时秒数")

    p_test = sub.add_parser(
        "test",
        help="测试当前或指定本地模型的稳定性与性能（支持 quick / standard / stress 三档压测）",
    )
    p_test.add_argument("name", nargs="?", help="可选：模型配置名或关键字（留空时测试当前运行中的模型）")
    p_test.add_argument(
        "--mode",
        choices=("quick", "standard", "stress"),
        default="standard",
        help="测试档位：quick（快速烟测）/ standard（默认，含视觉+长上下文召回+5轮突发）/ stress（高上下文持续多轮 KV 压测）",
    )
    p_test.add_argument("--target-tokens", type=int, help="stress 模式下指定压测上下文 token 数（默认按配置上下文 80%% 自动适配）")
    p_test.add_argument("--switch", dest="switch_first", action="store_true", help="指定模型未运行时自动先执行切换启动再测试")
    p_test.add_argument("--skip-vision", action="store_true", help="跳过多模态视觉测试")
    p_test.add_argument("--skip-proxy", action="store_true", help="跳过统一代理 (:4000) 端到端测试")
    p_test.add_argument("--output", dest="output_path", help="将完整 JSON 测试报告保存到指定路径")
    p_test.add_argument("--json", dest="as_json", action="store_true", help="以 JSON 输出完整测试结果")

    p_use = sub.add_parser("use", help="切换 proxy 路由（透传参数给 ./proxy/switch.sh，如 local-llm / gemini-helium）")
    p_use.add_argument("proxy_args", nargs=argparse.REMAINDER)

    sub.add_parser("pi-bind", help="一次性将 Pi 默认模型绑定到 proxy/default（以后切模型再不用改 Pi）")

    p_comp = sub.add_parser("completion", help="输出或安装 ./model.sh 的 Bash/Zsh Tab 自动补全脚本")
    p_comp.add_argument("shell", nargs="?", choices=("bash", "zsh"), default="bash", help="目标 shell（默认 bash）")
    p_comp.add_argument("--install", action="store_true", help="将补全脚本安装到当前用户目录（幂等）")

    p_wk = sub.add_parser("_download-worker", help=argparse.SUPPRESS)
    p_wk.add_argument("name")

    args = parser.parse_args(list(argv) if argv is not None else None)
    cmd = args.cmd or "list"
    try:
        if cmd == "list":
            return cmd_list(root, as_json=getattr(args, "as_json", False))
        if cmd == "show":
            return cmd_show(root, args.name, as_json=args.as_json)
        if cmd == "search":
            return cmd_search(
                root,
                " ".join(args.query),
                limit=args.limit,
                backend=args.backend,
                sort=args.sort,
                as_json=args.as_json,
                download_index=args.download,
                chosen_file=args.chosen_file,
                custom_name=args.custom_name,
                foreground=args.foreground,
            )
        if cmd == "download":
            return cmd_download(
                root,
                args.name,
                foreground=args.foreground,
                chosen_file=args.chosen_file,
                custom_name=args.custom_name,
            )
        if cmd == "delete":
            return cmd_delete(
                root,
                args.name,
                cache_only=args.cache_only,
                config_only=args.config_only,
                dry_run=args.dry_run,
                yes=args.yes,
                force=args.force,
            )
        if cmd == "status":
            return cmd_status(root, args.name)
        if cmd == "logs":
            return cmd_logs(root, args.name, lines=args.lines, follow=args.follow)
        if cmd == "cancel":
            return cmd_cancel(root, args.name)
        if cmd == "switch":
            return cmd_switch(
                root, args.name,
                allow_download=args.allow_download,
                foreground=args.foreground,
                no_start=args.no_start,
                keep_proxy=args.keep_proxy,
                timeout_s=args.timeout,
            )
        if cmd == "test":
            return cmd_test(
                root,
                args.name,
                mode=args.mode,
                target_tokens=args.target_tokens,
                switch_first=args.switch_first,
                skip_vision=args.skip_vision,
                skip_proxy=args.skip_proxy,
                output_path=args.output_path,
                as_json=args.as_json,
            )
        if cmd == "use":
            return cmd_use(root, args.proxy_args)
        if cmd == "pi-bind":
            changed, backup = bind_pi_default_to_proxy()
            if changed:
                if backup:
                    print(f"{_PREFIX}已备份原 Pi 配置：{backup}")
                print(f"{_PREFIX}已将 Pi 默认模型永久绑定到 proxy/default（~/.pi/agent/settings.json）。")
            else:
                print(f"{_PREFIX}Pi 默认模型已绑定到 proxy/default，无需修改。")
            return 0
        if cmd == "completion":
            if args.install:
                comp_file, loader = install_completion(args.shell)
                print(f"{_PREFIX}已安装 {args.shell} Tab 自动补全：{comp_file}")
                if loader:
                    print(f"{_PREFIX}已登记自动加载：{loader}")
                print(f"当前终端立即生效请执行：source {comp_file}")
                return 0
            print(generate_completion_script(args.shell), end="")
            return 0
        if cmd == "_download-worker":
            return cmd_download_worker(root, args.name)
        parser.print_help()
        return 2
    except ModelCliError as exc:
        print(f"{_PREFIX}错误：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
