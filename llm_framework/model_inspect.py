"""Inspect and format model profile parameters, active .env settings, and proxy/Pi state.

Pure standard library so `./model.sh list` and `./model.sh show` stay fast and dependency-free.
"""

from __future__ import annotations

import ctypes
import json
import shlex
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Sequence

from llm_framework.config import parse_env_text
from llm_framework.model_naming import extract_context_window, flag_value

_FFMPEG_SONAMES = (
    "libavformat.so.63",
    "libavformat.so.62",
    "libavformat.so.61",
    "libavformat.so.60",
)


def default_has_ffmpeg() -> bool:
    """Check whether system FFmpeg shared libraries required by basalt video input are loadable."""
    for name in _FFMPEG_SONAMES:
        try:
            ctypes.CDLL(name)
            return True
        except OSError:
            continue
    return False


def _split_args(raw: str) -> list[str]:
    if not raw.strip():
        return []
    try:
        return shlex.split(raw)
    except ValueError:
        return raw.split()


def _has_flag(tokens: Sequence[str], *names: str) -> bool:
    for tok in tokens:
        if tok in names:
            return True
        for name in names:
            if tok.startswith(f"{name}="):
                return True
    return False


def fmt_tokens(value: int | None) -> str:
    if value is None or value <= 0:
        return "默认/未显式设置"
    if value >= 1024 and value % 1024 == 0:
        return f"{value} ({value // 1024}K)"
    if value >= 1024:
        return f"{value} ({value / 1024:.1f}K)"
    return str(value)


def fmt_tokens_short(value: int | None) -> str:
    if value is None or value <= 0:
        return "-"
    if value >= 1024 * 1024 and value % (1024 * 1024) == 0:
        return f"{value // (1024 * 1024)}M"
    if value >= 1024:
        return f"{value // 1024}K"
    return str(value)


def _read_proxy_local_max_tokens(root: Path | None) -> int | None:
    if root is None:
        return None
    proxy_env = root / "proxy" / ".env"
    if not proxy_env.is_file():
        return None
    try:
        parsed = parse_env_text(proxy_env.read_text(encoding="utf-8"))
        raw = parsed.get("LOCAL_LLM_MAX_TOKENS", "").strip()
        return int(raw) if raw.isdigit() else None
    except Exception:
        return None


@dataclass(frozen=True)
class ModelParamsSummary:
    profile: str | None
    model_id: str
    backend: str
    weight_file: str
    host: str
    port: int
    context_window: int | None
    max_tokens: int
    max_tokens_source: str
    speculative: str
    speculative_short: str
    kv_cache: str
    kv_short: str
    vision: str
    dynamic_video: str
    video_short: str
    fit_max_tokens: bool
    memory_and_batch: str
    reasoning: str
    sampling: str
    backend_args: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def inspect_model_params(
    *,
    profile: str | None,
    model_id: str,
    backend: str,
    backend_args: str,
    host: str = "127.0.0.1",
    port: int = 8000,
    root: Path | None = None,
    has_ffmpeg: Callable[[], bool] = default_has_ffmpeg,
) -> ModelParamsSummary:
    """Parse BACKEND + BACKEND_ARGS into structured operational parameters."""
    tokens = _split_args(backend_args)
    low_backend = backend.strip().lower()

    # Context window
    ctx_val = extract_context_window(backend_args)

    # Max output tokens (single turn)
    explicit_max_raw = flag_value(tokens, "--max-tokens", "--max_tokens")
    proxy_override = _read_proxy_local_max_tokens(root)
    fit_max = _has_flag(tokens, "--fit-max-tokens")
    if explicit_max_raw and explicit_max_raw.isdigit():
        max_tokens = int(explicit_max_raw)
        max_tokens_source = "BACKEND_ARGS 显式指定"
    elif proxy_override is not None:
        max_tokens = proxy_override
        max_tokens_source = "proxy/.env LOCAL_LLM_MAX_TOKENS 覆盖"
    else:
        eff_ctx = ctx_val or 131072
        cap = 262144 if low_backend in ("basalt", "llama") else 65536
        max_tokens = min(eff_ctx, cap)
        if low_backend == "basalt":
            max_tokens_source = "代理/Pi 上限（Basalt 引擎按剩余上下文动态放行）"
        elif low_backend == "llama":
            max_tokens_source = "代理/Pi 上限（llama.cpp 按剩余上下文自动截断）"
        else:
            max_tokens_source = "代理/Pi 自动推导（min(ctx, 64K)）"

    # Weight file
    weight = flag_value(tokens, "-m", "--model", "--model-weights")
    if not weight:
        weight = "safetensors 仓库目录" if low_backend in ("vllm", "transformers") else "自动匹配单文件"

    # Speculative decoding
    spec_text = "关闭 (no)"
    spec_short = "no"
    if low_backend in ("basalt", "muse"):
        sv = flag_value(tokens, "--spec")
        if sv and sv.isdigit() and int(sv) > 0:
            spec_text = f"开启 (DFlash-2, --spec {sv})"
            spec_short = f"dflash2({sv})"
        elif sv == "0":
            spec_text = "关闭 (--spec 0)"
    elif low_backend == "llama":
        st = (flag_value(tokens, "--spec-type") or "").strip()
        dn = flag_value(tokens, "--spec-draft-n-max")
        md = flag_value(tokens, "--model-draft", "-md")
        if st:
            extra = f", n_max={dn}" if dn else ""
            if md:
                extra += f", draft={Path(md).name}"
            spec_text = f"开启 ({st}{extra})"
            spec_short = "mtp" if "mtp" in st.lower() else ("dflash" if "dflash" in st.lower() else st)
        elif md:
            spec_text = f"开启 (外部草稿 {Path(md).name})"
            spec_short = "draft"
    elif low_backend == "vllm":
        raw_sc = flag_value(tokens, "--speculative-config")
        if raw_sc:
            try:
                sc = json.loads(raw_sc)
                method = str(sc.get("method") or "draft")
                ntok = sc.get("num_speculative_tokens")
                spec_text = f"开启 ({method}" + (f", n={ntok})" if ntok is not None else ")")
                spec_short = f"{method}({ntok})" if ntok is not None else method
            except Exception:
                spec_text = "开启 (--speculative-config)"
                spec_short = "spec"

    # KV Cache quantization
    kv_text = "默认 (fp16)"
    kv_short = "fp16"
    if low_backend == "basalt":
        kv = flag_value(tokens, "--kv") or "fp16"
        kv_text = f"{kv} (--kv {kv})"
        kv_short = kv
    elif low_backend == "llama":
        ctk = flag_value(tokens, "-ctk", "--cache-type-k")
        ctv = flag_value(tokens, "-ctv", "--cache-type-v")
        fa = flag_value(tokens, "-fa", "--flash-attn")
        if ctk or ctv:
            kv_text = f"K={ctk or 'f16'}, V={ctv or 'f16'}" + (f", flash-attn={fa}" if fa else "")
            kv_short = f"{ctk or 'f16'}/{ctv or 'f16'}" if ctk != ctv else (ctk or "f16")
        elif fa:
            kv_text = f"默认 (f16, flash-attn={fa})"
            kv_short = "f16"
    elif low_backend == "vllm":
        kvd = flag_value(tokens, "--kv-cache-dtype")
        if kvd:
            kv_text = kvd
            kv_short = kvd
        else:
            kv_text = "默认 (auto)"
            kv_short = "auto"
    elif low_backend == "muse":
        kv_text = "内置混合量化 KV"
        kv_short = "auto"

    # Vision & Dynamic Video
    if low_backend == "basalt":
        vmode = flag_value(tokens, "--vision")
        if vmode is None and _has_flag(tokens, "--vision"):
            vmode = "dynamic"
        media_cache = _has_flag(tokens, "--media-cache")
        vid_max = flag_value(tokens, "--video-max-tokens")
        if vmode and vmode.lower() != "off":
            flags = [f"--vision {vmode}"]
            if media_cache:
                flags.append("--media-cache")
            vision_text = f"开启（{'，'.join(flags)}；支持图片输入）"
            ffmpeg_ok = has_ffmpeg()
            if ffmpeg_ok:
                vid_extra = f"，--video-max-tokens={vid_max}" if vid_max else ""
                dynamic_video = f"已开启（动态视觉 + 系统 FFmpeg 就绪{vid_extra}）"
                video_short = "动态图+视频"
            else:
                dynamic_video = "动态视觉已开（图片可用；动态视频需安装系统 FFmpeg libavformat.so.60-63）"
                video_short = "动态图(缺FFmpeg)"
        else:
            vision_text = "关闭（未传 --vision）"
            dynamic_video = "关闭"
            video_short = "关"
    elif low_backend == "llama":
        mmproj = flag_value(tokens, "--mmproj", "--mmproj-url")
        no_offload = _has_flag(tokens, "--no-mmproj-offload")
        if mmproj:
            loc = "CPU 驻留 (--no-mmproj-offload)" if no_offload else "GPU 卸载"
            vision_text = f"开启（mmproj: {Path(mmproj).name}，{loc}）"
            dynamic_video = "不支持动态视频（llama.cpp 仅支持静态图片视觉投影）"
            video_short = "仅图片"
        else:
            vision_text = "关闭（无 --mmproj）"
            dynamic_video = "关闭"
            video_short = "关"
    elif low_backend == "muse":
        vision_text = "HTTP 服务关闭（muse --serve 仅文本；CLI 可用 --image）"
        dynamic_video = "关闭"
        video_short = "关"
    else:
        limit_mm = flag_value(tokens, "--limit-mm-per-prompt")
        vision_text = f"按模型能力支持" + (f"（--limit-mm-per-prompt {limit_mm}）" if limit_mm else "")
        dynamic_video = "按模型能力支持（vLLM 多模态）" if limit_mm else "未显式配置（取决于模型架构）"
        video_short = "按模型"

    # Memory / Concurrency / Batching
    mem_parts: list[str] = []
    for flag, label in (
        ("--max-running", "并发"),
        ("-np", "并发"),
        ("--max-num-seqs", "并发"),
        ("-b", "batch"),
        ("-ub", "ubatch"),
        ("--max-num-batched-tokens", "batch_tokens"),
        ("--vram-reserve-mib", "显存预留MiB"),
        ("--gpu-memory-utilization", "显存比例"),
        ("--cpu-offload-gb", "CPU卸载GiB"),
        ("--cache-ram", "RAM缓存MiB"),
        ("-ngl", "GPU层数"),
    ):
        val = flag_value(tokens, flag)
        if val is not None:
            mem_parts.append(f"{label}={val}")
    if fit_max:
        mem_parts.append("fit-max-tokens=on")
    if low_backend == "basalt":
        mem_parts.append("token_embd=Pinned RAM(补丁)")
    mem_text = "，".join(mem_parts) if mem_parts else "默认"

    # Reasoning
    reas_parts: list[str] = []
    for flag, label in (
        ("--reasoning", "reasoning"),
        ("-rea", "reasoning"),
        ("--reasoning-effort", "effort"),
        ("--reasoning-budget", "budget"),
        ("--reasoning-parser", "parser"),
    ):
        val = flag_value(tokens, flag)
        if val is not None:
            reas_parts.append(f"{label}={val}")
    if _has_flag(tokens, "--no-reasoning-preserve"):
        reas_parts.append("preserve=off")
    if _has_flag(tokens, "--jinja"):
        reas_parts.append("jinja=on")
    reas_text = "，".join(reas_parts) if reas_parts else "默认"

    # Sampling
    samp_parts: list[str] = []
    for flag, label in (
        ("--temp", "temp"),
        ("--top-p", "top_p"),
        ("--top-k", "top_k"),
        ("--min-p", "min_p"),
        ("--presence-penalty", "presence_penalty"),
        ("--repeat-penalty", "repeat_penalty"),
    ):
        val = flag_value(tokens, flag)
        if val is not None:
            samp_parts.append(f"{label}={val}")
    override_gen = flag_value(tokens, "--override-generation-config")
    if override_gen:
        samp_parts.append(f"override={override_gen}")
    samp_text = "，".join(samp_parts) if samp_parts else "引擎/模型默认（或由客户端传入）"

    return ModelParamsSummary(
        profile=profile,
        model_id=model_id,
        backend=backend,
        weight_file=weight,
        host=host,
        port=port,
        context_window=ctx_val,
        max_tokens=max_tokens,
        max_tokens_source=max_tokens_source,
        speculative=spec_text,
        speculative_short=spec_short,
        kv_cache=kv_text,
        kv_short=kv_short,
        vision=vision_text,
        dynamic_video=dynamic_video,
        video_short=video_short,
        fit_max_tokens=fit_max,
        memory_and_batch=mem_text,
        reasoning=reas_text,
        sampling=samp_text,
        backend_args=backend_args,
    )


def read_proxy_metadata(root: Path) -> dict[str, Any] | None:
    meta_path = root / "proxy" / ".runtime" / "models-meta.json"
    if not meta_path.is_file():
        return None
    try:
        doc = json.loads(meta_path.read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else None
    except (OSError, ValueError):
        return None


def read_pi_default(settings_path: Path | None = None) -> tuple[str | None, str | None]:
    target = settings_path or (Path.home() / ".pi" / "agent" / "settings.json")
    if not target.is_file():
        return None, None
    try:
        doc = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(doc, dict):
            return doc.get("defaultProvider"), doc.get("defaultModel")
    except (OSError, ValueError):
        pass
    return None, None


def render_model_show(
    summary: ModelParamsSummary,
    *,
    is_active_env: bool,
    cache_state: str,
    live_state: str | None = None,
    proxy_meta: dict[str, Any] | None = None,
    pi_default: tuple[str | None, str | None] = (None, None),
) -> str:
    """Format a human-readable detail view for `./model.sh show [name]`."""
    title = (
        f"当前激活配置 (.env -> {summary.profile or '自定义 .env'})"
        if is_active_env
        else f"模型模板配置 (configs/.env.{summary.profile})"
    )
    lines = [
        f"== {title} ==",
        f"  模型仓库 (MODEL_ID) : {summary.model_id}",
        f"  推理服务 (BACKEND)  : {summary.backend}",
        f"  权重文件            : {summary.weight_file}",
        f"  监听地址            : {summary.host}:{summary.port}"
        + (f"  | 服务状态: {live_state}" if live_state is not None else ""),
        f"  本地缓存状态        : {cache_state}",
        "",
        "== 核心运行参数 ==",
        f"  上下文长度          : {fmt_tokens(summary.context_window)}",
        f"  最大单次输出        : {fmt_tokens(summary.max_tokens)}（{summary.max_tokens_source}）",
        f"  推测解码 (猜测头)   : {summary.speculative}",
        f"  KV Cache 量化       : {summary.kv_cache}",
        f"  视觉 / 图片输入     : {summary.vision}",
        f"  动态视频支持        : {summary.dynamic_video}",
        f"  显存与并发          : {summary.memory_and_batch}",
        f"  思考 / 推理控制     : {summary.reasoning}",
        f"  采样参数            : {summary.sampling}",
        "",
        f"  原始 BACKEND_ARGS   : {summary.backend_args or '(空)'}",
    ]

    if is_active_env:
        if proxy_meta:
            lines.append("")
            lines.append("== 统一代理 (proxy/) 当前路由 ==")
            for alias in proxy_meta.get("aliases") or []:
                fb = f" [回退: {alias.get('reason')}]" if alias.get("fallback") else ""
                lines.append(f"  {alias.get('alias', ''):<8s} -> {alias.get('effective', '')}{fb}")
            local_m = next((m for m in (proxy_meta.get("models") or []) if m.get("id") == "local-llm"), None)
            if local_m:
                lines.append(
                    f"  local-llm 元数据    : ctx={fmt_tokens(local_m.get('contextWindow'))}, "
                    f"maxTokens={fmt_tokens(local_m.get('maxTokens'))}, "
                    f"input={','.join(local_m.get('input') or [])}"
                )
        pi_prov, pi_model = pi_default
        if pi_prov or pi_model:
            lines.append(f"  Pi 当前默认模型     : {pi_prov or '-'} / {pi_model or '-'}")

    return "\n".join(lines)
