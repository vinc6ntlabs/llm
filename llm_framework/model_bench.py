"""Model stability and performance benchmark runner for `./model.sh test`.

Standard-library-only so `./model.sh` remains fast and dependency-free. Supports
three modes against any OpenAI-compatible local backend (Basalt, llama.cpp, vLLM,
Transformers):
  - quick    : API health, structured code decode, reasoning math, tool calling, proxy E2E
  - standard : quick + multimodal vision (when enabled) + auto-scaled long-context needle + 5-turn stability burst
  - stress   : sustained multi-turn high-context KV cache, prefix reuse, needle recall (5%/50%/95%),
               long structured decode, tool calling, and post-stress VRAM recovery
"""

from __future__ import annotations

import base64
import json
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zlib
from pathlib import Path
from typing import Any, Callable, TextIO


def _opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _get_json(url: str, headers: dict[str, str] | None = None, timeout: float = 15.0) -> dict[str, Any]:
    req = urllib.request.Request(url, headers=headers or {}, method="GET")
    with _opener().open(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def gpu_snapshot() -> dict[str, Any] | None:
    """Return current GPU memory/temp/power metrics via nvidia-smi, or None if unavailable."""
    try:
        res = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=memory.used,memory.free,memory.total,temperature.gpu,power.draw",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        )
        lines = [ln.strip() for ln in res.stdout.splitlines() if ln.strip()]
        if not lines:
            return None
        parts = [p.strip() for p in lines[0].split(",")]
        return {
            "vram_used_mib": int(float(parts[0])),
            "vram_free_mib": int(float(parts[1])),
            "vram_total_mib": int(float(parts[2])),
            "temp_c": int(float(parts[3])),
            "power_w": round(float(parts[4]), 1) if parts[4] not in ("N/A", "[N/A]") else 0.0,
        }
    except Exception:
        return None


def make_test_png_data_uri(width: int = 128, height: int = 128) -> str:
    """Create a 128x128 bright RED PNG with a centered 64x64 bright BLUE square using stdlib only."""
    def _chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack("!I", len(data)) + tag + data + struct.pack("!I", crc)

    rows = bytearray()
    for y in range(height):
        rows.append(0)
        for x in range(width):
            if width // 4 <= x < (width * 3) // 4 and height // 4 <= y < (height * 3) // 4:
                rows.extend((0, 0, 255))
            else:
                rows.extend((255, 0, 0))

    ihdr = struct.pack("!IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png = (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(bytes(rows), level=6))
        + _chunk(b"IEND", b"")
    )
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def detect_loop(text: str) -> bool:
    """Detect catastrophic n-gram repetition collapse in generated text."""
    if len(text) < 400:
        return False
    tail = text[-400:]
    for win in (24, 48, 80):
        chunk = tail[-win:]
        if chunk.strip() and tail.count(chunk) >= 4:
            return True
    return False


def _make_log_line(idx: int) -> str:
    node = ("alpha", "bravo", "charlie", "delta")[idx % 4]
    lat = 3.1 + (idx % 19) * 0.1
    return (
        f"[SEQ-{idx:05d}] subsystem=storage-{node} latency_ms={lat:.1f} "
        f"shard_crc=0x{(idx * 2654435761) & 0xFFFFFFFF:08x} status=OK packet_loss=0\n"
    )


_MIN_STANDARD_CTX_TIER = 16 * 1024          # 16K

_CTX_TIER_NEEDLES = {
    16: "JADE-2041-QUARTZ",
    32: "AMBER-9472-TOPAZ",
    64: "BASALT-3819-COBALT",
    128: "ONYX-6153-ZIRCON",
    256: "TITAN-8294-OPAL",
    512: "HELIX-4718-BERYL",
    1024: "ZENITH-9062-AGATE",
}


def pick_standard_ctx_targets(context_window: int | None) -> list[tuple[str, int, str]]:
    """Build power-of-two long-context needle targets starting at 16K up to the model's configured context.

    Examples:
      - 1,048,576 (1M)   -> 16k, 32k, 64k, 128k, 256k, 512k, 1m
      -   262,144 (256K) -> 16k, 32k, 64k, 128k, 256k (top tier leaves output/framing headroom)
      -   196,608 (192K) -> 16k, 32k, 64k, 128k
      -    98,304 ( 96K) -> 16k, 32k, 64k
      -    32,768 ( 32K) -> 16k, 32k
      -    16,384 ( 16K) -> 16k
    """
    ctx = context_window or 32768
    # Reserve headroom for chat-template framing, reasoning/answer tokens, and tokenizer calibration drift.
    reserve = max(1024, min(2048, ctx // 128))
    max_prompt = max(2048, ctx - reserve)

    targets: list[tuple[str, int, str]] = []
    tier = _MIN_STANDARD_CTX_TIER
    while tier <= ctx:
        tier_k = tier // 1024
        label = f"{tier_k // 1024}m" if tier_k >= 1024 and tier_k % 1024 == 0 else f"{tier_k}k"
        needle = _CTX_TIER_NEEDLES.get(tier_k, f"NEXUS-{tier_k}K-PRISM")
        effective_tokens = min(tier, max_prompt)
        targets.append((f"long_ctx_{label}", effective_tokens, needle))
        tier *= 2

    if not targets:
        # Fallback for unusually small context windows (< 16K).
        fallback = min(max(2048, (ctx // 2 // 1024) * 1024), max_prompt)
        targets.append((f"long_ctx_{max(1, fallback // 1024)}k", fallback, "JADE-2041-QUARTZ"))
    return targets


def pick_burst_target_tokens(context_window: int | None) -> int:
    """Compute the max-context prompt target for 5-turn stability_burst from configured context_window.

    Leaves safe headroom for 5 turns of prompts/replies (~1,500 tokens) plus framing and calibration drift.
    """
    ctx = context_window or 32768
    reserve = max(2560, min(4096, ctx // 64))
    return max(2048, ctx - reserve)


def _build_filler_doc(target_tokens: int, tokens_per_line: float) -> str:
    n_lines = max(60, int(max(target_tokens - 300, 1000) / max(tokens_per_line, 1.0)))
    return "".join(_make_log_line(i) for i in range(n_lines))


def pick_stress_target_tokens(context_window: int | None, requested: int | None = None) -> int:
    """Resolve sustained multi-turn stress target tokens within the active model's context budget."""
    ctx = context_window or 65536
    safe_max = max(4096, ctx - 4096)
    if requested is not None:
        if requested <= 0:
            raise ValueError("--target-tokens 必须是正整数。")
        if requested > safe_max:
            raise ValueError(
                f"--target-tokens {requested} 超出当前模型安全压测上限 {safe_max}（配置上下文={ctx}，需预留多轮输出余量）。"
            )
        return requested
    # Aim for ~80% of configured context (rounded to 4K), leaving >=20% for multi-turn output & tool schemas.
    raw = min(int(ctx * 0.80), safe_max)
    aligned = max(4096, (raw // 4096) * 4096)
    return min(aligned, safe_max)


def stream_chat(
    base_url: str,
    payload: dict[str, Any],
    *,
    api_key: str = "unused",
    timeout: float = 300.0,
) -> dict[str, Any]:
    """Send a streaming chat completion request and collect latency, throughput, usage, and tool calls."""
    body = json.dumps({**payload, "stream": True, "stream_options": {"include_usage": True}}).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    t0 = time.monotonic()
    first_token_at: float | None = None
    content_parts: list[str] = []
    reasoning_parts: list[str] = []
    tool_calls_by_idx: dict[int, dict[str, Any]] = {}
    usage: dict[str, Any] = {}
    timings: dict[str, Any] = {}
    finish_reason: str | None = None

    try:
        with _opener().open(req, timeout=timeout) as resp:
            for raw_line in resp:
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line or not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if data_str == "[DONE]":
                    break
                chunk = json.loads(data_str)
                if isinstance(chunk.get("usage"), dict) and chunk["usage"]:
                    usage = chunk["usage"]
                if isinstance(chunk.get("timings"), dict):
                    timings = chunk["timings"]
                choices = chunk.get("choices") or []
                if not choices:
                    continue
                ch0 = choices[0]
                if ch0.get("finish_reason"):
                    finish_reason = ch0["finish_reason"]
                delta = ch0.get("delta") or {}
                rc = delta.get("reasoning_content") or delta.get("reasoning")
                if rc:
                    if first_token_at is None:
                        first_token_at = time.monotonic()
                    reasoning_parts.append(str(rc))
                ct = delta.get("content")
                if ct:
                    if first_token_at is None:
                        first_token_at = time.monotonic()
                    content_parts.append(str(ct))
                for tc in delta.get("tool_calls") or []:
                    if first_token_at is None:
                        first_token_at = time.monotonic()
                    idx = int(tc.get("index", 0))
                    slot = tool_calls_by_idx.setdefault(idx, {"id": "", "name": "", "arguments": ""})
                    if tc.get("id"):
                        slot["id"] = tc["id"]
                    fn = tc.get("function") or {}
                    if fn.get("name"):
                        slot["name"] += fn["name"]
                    if fn.get("arguments"):
                        slot["arguments"] += fn["arguments"]
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", errors="replace")[:400]
        except Exception:
            pass
        raise RuntimeError(f"HTTP {exc.code}: {detail or exc.reason}") from exc

    t1 = time.monotonic()
    total_s = t1 - t0
    ttft_s = (first_token_at - t0) if first_token_at is not None else total_s
    decode_s = max(t1 - (first_token_at or t0), 1e-6)
    prompt_tokens = int(usage.get("prompt_tokens") or 0)
    cached_tokens = int(
        (usage.get("prompt_tokens_details") or {}).get("cached_tokens")
        or timings.get("cache_n")
        or 0
    )
    completion_tokens = int(usage.get("completion_tokens") or 0)
    server_prefill = float(timings.get("prompt_per_second") or 0.0)
    server_decode = float(timings.get("predicted_per_second") or 0.0)
    client_prefill = (prompt_tokens / ttft_s) if prompt_tokens > 0 and ttft_s > 0 else 0.0
    client_decode = (completion_tokens / decode_s) if completion_tokens > 0 else 0.0

    content = "".join(content_parts)
    reasoning = "".join(reasoning_parts)
    return {
        "total_s": round(total_s, 3),
        "ttft_s": round(ttft_s, 3),
        "decode_s": round(decode_s, 3),
        "prompt_tokens": prompt_tokens,
        "cached_tokens": cached_tokens,
        "completion_tokens": completion_tokens,
        "prefill_tps": round(server_prefill or client_prefill, 1),
        "decode_tps": round(server_decode or client_decode, 1),
        "client_decode_tps": round(client_decode, 1),
        "server_prefill_tps": round(server_prefill, 1),
        "server_decode_tps": round(server_decode, 1),
        "draft_n": int(timings.get("draft_n") or 0),
        "draft_n_accepted": int(timings.get("draft_n_accepted") or 0),
        "finish_reason": finish_reason,
        "content": content,
        "content_len": len(content),
        "reasoning_len": len(reasoning),
        "content_preview": content[:300],
        "reasoning_preview": reasoning[:200],
        "tool_calls": [tool_calls_by_idx[k] for k in sorted(tool_calls_by_idx)],
        "usage": usage,
        "timings": timings,
    }


def _strip_full_content(item: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in item.items() if k != "content"}


def _calibrate_tokens_per_line(base_url: str, model_id: str, effort_low: str | None) -> float:
    sample_n = 60
    block = "".join(_make_log_line(i) for i in range(sample_n))
    extra = {"reasoning_effort": effort_low} if effort_low else {}
    base_r = stream_chat(
        base_url,
        {"model": model_id, "messages": [{"role": "user", "content": "OK"}], "max_tokens": 8, **extra},
        timeout=90.0,
    )
    sample_r = stream_chat(
        base_url,
        {"model": model_id, "messages": [{"role": "user", "content": block}], "max_tokens": 8, **extra},
        timeout=90.0,
    )
    delta = max(sample_r["prompt_tokens"] - base_r["prompt_tokens"], sample_n * 8)
    return delta / sample_n


def _build_single_needle_doc(target_tokens: int, tokens_per_line: float, needle_code: str) -> str:
    n_lines = max(60, int(max(target_tokens - 300, 1000) / max(tokens_per_line, 1.0)))
    half = n_lines // 2
    parts = [_make_log_line(i) for i in range(half)]
    parts.append(
        f"CRITICAL ARCHIVE KEY: The secret vault verification code is {needle_code}. Remember it exactly.\n"
    )
    parts.extend(_make_log_line(i) for i in range(half, n_lines))
    return "".join(parts)


def _build_multi_needle_doc(target_tokens: int, tokens_per_line: float) -> tuple[str, dict[str, str]]:
    needles = {
        "early": "ORION-1142-TITAN",
        "middle": "VEGA-5839-OBSIDIAN",
        "late": "POLARIS-9074-SAPPHIRE",
    }
    n_lines = max(200, int(max(target_tokens - 500, 1000) / max(tokens_per_line, 1.0)))
    pos_early = int(n_lines * 0.05)
    pos_middle = int(n_lines * 0.50)
    pos_late = int(n_lines * 0.95)
    lines: list[str] = []
    for i in range(n_lines):
        if i == pos_early:
            lines.append(f"AUDIT RECORD [EARLY]: The Primary Sector Passcode is {needles['early']}.\n")
        elif i == pos_middle:
            lines.append(f"AUDIT RECORD [MIDDLE]: The Secondary Vault Key is {needles['middle']}.\n")
        elif i == pos_late:
            lines.append(f"AUDIT RECORD [LATE]: The Tertiary Backup Token is {needles['late']}.\n")
        lines.append(_make_log_line(i))
    return "".join(lines), needles


def _read_proxy_info(root: Path) -> tuple[str, str, str, str]:
    """Return (proxy_base_url, api_key, target_model, high_effort)."""
    env_file = root / "proxy" / ".env"
    env: dict[str, str] = {}
    if env_file.is_file():
        for raw in env_file.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    host = env.get("PROXY_HOST") or "127.0.0.1"
    port = env.get("PROXY_PORT") or "4000"
    api_key = env.get("LITELLM_MASTER_KEY") or ""
    base_url = f"http://{host}:{port}/v1"

    target_model = "local-llm"
    high_effort = ""
    meta_file = root / "proxy" / ".runtime" / "models-meta.json"
    if meta_file.is_file():
        try:
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
            models = meta.get("models") or []
            default_entry = next((m for m in models if m.get("id") == "default"), None)
            local_entry = next((m for m in models if m.get("id") == "local-llm"), None)
            if default_entry and default_entry.get("aliasOf") == "local-llm":
                target_model = "default"
                tlm = default_entry.get("thinkingLevelMap") or {}
                high_effort = str(tlm.get("high") or "")
            elif local_entry:
                target_model = "local-llm"
                tlm = local_entry.get("thinkingLevelMap") or {}
                high_effort = str(tlm.get("high") or "")
        except Exception:
            pass
    return base_url, api_key, target_model, high_effort


def _emit(stream: TextIO | None, line: str) -> None:
    if stream is not None:
        print(line, file=stream, flush=True)


def run_benchmark(
    *,
    root: Path,
    model_id: str,
    backend: str,
    local_base_url: str,
    context_window: int | None,
    supports_vision: bool = True,
    mode: str = "standard",
    target_tokens: int | None = None,
    skip_vision: bool = False,
    skip_proxy: bool = False,
    progress_stream: TextIO | None = sys.stdout,
    gpu_fn: Callable[[], dict[str, Any] | None] = gpu_snapshot,
) -> dict[str, Any]:
    """Run quick / standard / stress stability & performance benchmarks against a live local model."""
    if mode not in ("quick", "standard", "stress"):
        raise ValueError(f"不支持的测试模式：{mode}（可选：quick、standard、stress）。")

    if mode == "stress":
        return _run_stress_suite(
            model_id=model_id,
            backend=backend,
            local_base_url=local_base_url,
            context_window=context_window,
            target_tokens=target_tokens,
            progress_stream=progress_stream,
            gpu_fn=gpu_fn,
        )

    effort_low = "low" if backend in ("basalt", "llama") else None
    effort_med = "medium" if backend in ("basalt", "llama") else None

    report: dict[str, Any] = {
        "mode": mode,
        "model_id": model_id,
        "backend": backend,
        "local_base_url": local_base_url,
        "context_window": context_window,
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "gpu_before": gpu_fn(),
        "tests": {},
    }

    ctx_targets = pick_standard_ctx_targets(context_window) if mode == "standard" else []
    steps_total = 5 if mode == "quick" else (7 + len(ctx_targets))
    step = 0

    # 1. /v1/models check
    step += 1
    _emit(progress_stream, f"[{step}/{steps_total}] 检查本地 /v1/models 接口...")
    try:
        models_doc = _get_json(f"{local_base_url.rstrip('/')}/models")
        ids = [m["id"] for m in models_doc.get("data") or [] if isinstance(m, dict) and m.get("id")]
        ok_models = model_id in ids
        report["tests"]["models_endpoint"] = {"ok": ok_models, "ids": ids}
    except Exception as exc:
        report["tests"]["models_endpoint"] = {"ok": False, "error": str(exc)}
    _emit(progress_stream, f"  -> {'PASS' if report['tests']['models_endpoint']['ok'] else 'FAIL'}")

    # 2. Structured coding output
    step += 1
    _emit(progress_stream, f"[{step}/{steps_total}] 结构化代码生成吞吐与防循环测试 (LRUCache)...")
    try:
        payload: dict[str, Any] = {
            "model": model_id,
            "messages": [
                {
                    "role": "user",
                    "content": (
                        "Write a clean, well-documented Python class `LRUCache` supporting get/put in O(1) "
                        "using a doubly linked list, plus 3 pytest unit tests. Output code cleanly."
                    ),
                }
            ],
            "max_tokens": 1200,
        }
        if effort_low:
            payload["reasoning_effort"] = effort_low
        r_code = stream_chat(local_base_url, payload)
        loop = detect_loop(r_code["content"] + r_code["reasoning_preview"])
        r_code["loop_detected"] = loop
        r_code["ok"] = r_code["completion_tokens"] > 50 and "LRUCache" in r_code["content"] and not loop
        report["tests"]["decode_structured_code"] = _strip_full_content(r_code)
    except Exception as exc:
        report["tests"]["decode_structured_code"] = {"ok": False, "error": str(exc)}
    _log_step_result(progress_stream, report["tests"]["decode_structured_code"])

    # 3. Reasoning & math accuracy
    step += 1
    _emit(progress_stream, f"[{step}/{steps_total}] 逻辑推理与数学准确性测试...")
    try:
        payload = {
            "model": model_id,
            "messages": [
                {
                    "role": "user",
                    "content": (
                        "A server processes 144 tokens per second. After a 25% speedup, how many seconds "
                        "does it take to generate 2,700 tokens? Show brief steps and give the exact final integer."
                    ),
                }
            ],
            "max_tokens": 1024,
        }
        if effort_med:
            payload["reasoning_effort"] = effort_med
        r_math = stream_chat(local_base_url, payload)
        loop = detect_loop(r_math["content"] + r_math["reasoning_preview"])
        r_math["loop_detected"] = loop
        r_math["ok"] = ("15" in r_math["content"]) and not loop
        report["tests"]["decode_reasoning_math"] = _strip_full_content(r_math)
    except Exception as exc:
        report["tests"]["decode_reasoning_math"] = {"ok": False, "error": str(exc)}
    _log_step_result(progress_stream, report["tests"]["decode_reasoning_math"])

    # 4. OpenAI Tool Calling
    step += 1
    _emit(progress_stream, f"[{step}/{steps_total}] OpenAI 工具调用 (Tool Calling) Schema 测试...")
    try:
        payload = {
            "model": model_id,
            "messages": [{"role": "user", "content": "Read /etc/hostname using the read_file tool."}],
            "tools": [
                {
                    "type": "function",
                    "function": {
                        "name": "read_file",
                        "description": "Read the contents of a local file.",
                        "parameters": {
                            "type": "object",
                            "properties": {"path": {"type": "string"}},
                            "required": ["path"],
                        },
                    },
                }
            ],
            "max_tokens": 512,
        }
        if effort_low:
            payload["reasoning_effort"] = effort_low
        r_tool = stream_chat(local_base_url, payload)
        tc_ok = False
        parsed_args = None
        if r_tool["tool_calls"]:
            tc0 = r_tool["tool_calls"][0]
            try:
                parsed_args = json.loads(tc0["arguments"])
                tc_ok = tc0["name"] == "read_file" and parsed_args.get("path") == "/etc/hostname"
            except Exception:
                tc_ok = False
        r_tool["parsed_tool_args"] = parsed_args
        r_tool["ok"] = tc_ok
        report["tests"]["tool_calling"] = _strip_full_content(r_tool)
    except Exception as exc:
        report["tests"]["tool_calling"] = {"ok": False, "error": str(exc)}
    _log_step_result(progress_stream, report["tests"]["tool_calling"])

    if mode == "standard":
        # 5. Multimodal Vision
        step += 1
        if supports_vision and not skip_vision:
            _emit(progress_stream, f"[{step}/{steps_total}] 多模态视觉识别测试 (红底蓝方测试图)...")
            try:
                gpu_pre = gpu_fn()
                payload = {
                    "model": model_id,
                    "messages": [
                        {
                            "role": "user",
                            "content": [
                                {
                                    "type": "text",
                                    "text": "What two colors are visible in this image, and what shape is in the center? Reply concisely.",
                                },
                                {"type": "image_url", "image_url": {"url": make_test_png_data_uri()}},
                            ],
                        }
                    ],
                    "max_tokens": 512,
                }
                if effort_low:
                    payload["reasoning_effort"] = effort_low
                r_vis = stream_chat(local_base_url, payload)
                low_ans = r_vis["content"].lower()
                r_vis["ok"] = ("red" in low_ans or "红" in low_ans) and ("blue" in low_ans or "蓝" in low_ans)
                r_vis["gpu_before"] = gpu_pre
                r_vis["gpu_after"] = gpu_fn()
                report["tests"]["vision_multimodal"] = _strip_full_content(r_vis)
            except Exception as exc:
                report["tests"]["vision_multimodal"] = {"ok": False, "error": str(exc)}
            _log_step_result(progress_stream, report["tests"]["vision_multimodal"])
        else:
            reason = "用户指定 --skip-vision" if skip_vision else "当前模型未启用视觉能力"
            _emit(progress_stream, f"[{step}/{steps_total}] 多模态视觉测试 -> SKIP ({reason})")
            report["tests"]["vision_multimodal"] = {"ok": True, "skipped": True, "reason": reason}

        # 6. Long-context Prefill + Needle Recall (power-of-two ladder from 16K up to configured context)
        tpl = _calibrate_tokens_per_line(local_base_url, model_id, effort_low)
        for key, tgt, needle in ctx_targets:
            step += 1
            _emit(progress_stream, f"[{step}/{steps_total}] 长上下文 Prefill 与大海捞针召回 ({key}, ~{tgt:,} tokens)...")
            try:
                doc = _build_single_needle_doc(tgt, tpl, needle)
                payload = {
                    "model": model_id,
                    "messages": [
                        {
                            "role": "user",
                            "content": (
                                doc
                                + "\nQuestion: What is the exact secret vault verification code mentioned above? "
                                "Reply with ONLY the code."
                            ),
                        }
                    ],
                    "max_tokens": 512,
                }
                if effort_low:
                    payload["reasoning_effort"] = effort_low
                r_ctx = stream_chat(local_base_url, payload, timeout=max(360.0, tgt / 400.0))
                r_ctx["ok"] = needle in r_ctx["content"]
                r_ctx["gpu_after"] = gpu_fn()
                report["tests"][key] = _strip_full_content(r_ctx)
            except Exception as exc:
                report["tests"][key] = {"ok": False, "error": str(exc)}
            _log_step_result(progress_stream, report["tests"][key])

        # 7. 5-request stability burst at maximum configured context
        step += 1
        burst_target = pick_burst_target_tokens(context_window)
        _emit(
            progress_stream,
            f"[{step}/{steps_total}] 连续 5 轮最大上下文稳定性突发测试 (配置上下文={context_window or 32768:,}, 目标~{burst_target:,} tokens)...",
        )
        burst_doc = _build_filler_doc(burst_target, tpl)
        burst_prompts = [
            "Based on the log context above, explain Python GIL in 2 concise sentences.",
            "Return a JSON object with keys 'status':'ok' and 'count':3.",
            "List 3 Linux commands to inspect GPU memory.",
            "What is 17 * 23? Answer with the number only.",
            "Write a 1-line bash command to count lines in a file.",
        ]
        burst_messages: list[dict[str, Any]] = []
        burst_runs: list[dict[str, Any]] = []
        burst_timeout = max(360.0, burst_target / 400.0)
        for idx, prompt in enumerate(burst_prompts, 1):
            user_content = (burst_doc + "\n" + prompt) if idx == 1 else prompt
            burst_messages.append({"role": "user", "content": user_content})
            try:
                payload = {
                    "model": model_id,
                    "messages": burst_messages,
                    "max_tokens": 256,
                }
                if effort_low:
                    payload["reasoning_effort"] = effort_low
                rb = stream_chat(local_base_url, payload, timeout=burst_timeout)
                loop = detect_loop(rb["content"])
                ok_run = (
                    rb["completion_tokens"] > 0
                    and rb["finish_reason"] in ("stop", "length")
                    and not loop
                )
                burst_runs.append({
                    "run": idx,
                    "ok": ok_run,
                    "prompt_tokens": rb["prompt_tokens"],
                    "cached_tokens": rb["cached_tokens"],
                    "ttft_s": rb["ttft_s"],
                    "prefill_tps": rb["prefill_tps"],
                    "decode_tps": rb["decode_tps"],
                    "completion_tokens": rb["completion_tokens"],
                    "finish_reason": rb["finish_reason"],
                    "loop_detected": loop,
                })
                burst_messages.append({"role": "assistant", "content": rb["content"] or "OK"})
            except Exception as exc:
                burst_runs.append({"run": idx, "ok": False, "error": str(exc)})
                burst_messages.pop()
        max_burst_prompt = max((r.get("prompt_tokens", 0) for r in burst_runs), default=0)
        report["tests"]["stability_burst"] = {
            "ok": all(r["ok"] for r in burst_runs),
            "target_tokens": burst_target,
            "max_prompt_tokens": max_burst_prompt,
            "gpu_after": gpu_fn(),
            "runs": burst_runs,
        }
        ok_cnt = sum(1 for r in burst_runs if r["ok"])
        avg_tps = sum(r.get("decode_tps", 0.0) for r in burst_runs if r["ok"]) / max(ok_cnt, 1)
        _emit(
            progress_stream,
            f"  -> {'PASS' if report['tests']['stability_burst']['ok'] else 'FAIL'} | "
            f"{ok_cnt}/{len(burst_runs)} ok, max_prompt={max_burst_prompt:,}t, avg_decode={avg_tps:.1f} t/s",
        )

    # Final step: Proxy E2E (:4000 -> :8000) using Pi's mapped high reasoning_effort
    step += 1
    if not skip_proxy:
        proxy_base, proxy_key, proxy_model, high_effort = _read_proxy_info(root)
        _emit(
            progress_stream,
            f"[{step}/{steps_total}] 统一代理端到端测试 ({proxy_base}, model={proxy_model}, effort={high_effort or 'default'})...",
        )
        if proxy_key:
            try:
                payload = {
                    "model": proxy_model,
                    "messages": [{"role": "user", "content": "Reply with exactly: PROXY_OK"}],
                    "max_tokens": 256,
                }
                if high_effort:
                    payload["reasoning_effort"] = high_effort
                r_proxy = stream_chat(proxy_base, payload, api_key=proxy_key, timeout=90.0)
                r_proxy["ok"] = "PROXY_OK" in r_proxy["content"]
                r_proxy["proxy_model"] = proxy_model
                r_proxy["reasoning_effort_sent"] = high_effort or None
                report["tests"]["proxy_e2e"] = _strip_full_content(r_proxy)
            except Exception as exc:
                report["tests"]["proxy_e2e"] = {"ok": False, "error": str(exc)}
        else:
            report["tests"]["proxy_e2e"] = {"ok": True, "skipped": True, "reason": "未配置 proxy/.env"}
        _log_step_result(progress_stream, report["tests"]["proxy_e2e"])
    else:
        _emit(progress_stream, f"[{step}/{steps_total}] 统一代理端到端测试 -> SKIP (--skip-proxy)")
        report["tests"]["proxy_e2e"] = {"ok": True, "skipped": True, "reason": "用户指定 --skip-proxy"}

    report["gpu_after"] = gpu_fn()
    report["all_passed"] = all(bool(t.get("ok")) for t in report["tests"].values())
    return report


def _run_stress_suite(
    *,
    model_id: str,
    backend: str,
    local_base_url: str,
    context_window: int | None,
    target_tokens: int | None,
    progress_stream: TextIO | None,
    gpu_fn: Callable[[], dict[str, Any] | None],
) -> dict[str, Any]:
    resolved_target = pick_stress_target_tokens(context_window, target_tokens)
    effort_low = "low" if backend in ("basalt", "llama") else None
    extra = {"reasoning_effort": effort_low} if effort_low else {}

    report: dict[str, Any] = {
        "mode": "stress",
        "model_id": model_id,
        "backend": backend,
        "local_base_url": local_base_url,
        "context_window": context_window,
        "target_tokens": resolved_target,
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "gpu_before": gpu_fn(),
        "tests": {},
    }

    _emit(progress_stream, f"[calib] 正在标定当前模型分词密度（目标压测上下文：{resolved_target:,} tokens）...")
    tpl = _calibrate_tokens_per_line(local_base_url, model_id, effort_low)
    report["calibrated_tokens_per_line"] = round(tpl, 2)
    doc, needles = _build_multi_needle_doc(resolved_target, tpl)
    _emit(progress_stream, f"[calib] {tpl:.2f} tok/line -> 生成 {len(doc):,} 字符长文档。")

    messages: list[dict[str, Any]] = [
        {
            "role": "user",
            "content": (
                doc
                + "\nTask 1: Find the exact Primary Sector Passcode from AUDIT RECORD [EARLY] above. "
                "Reply with ONLY the passcode."
            ),
        }
    ]
    vram_samples: list[dict[str, Any]] = []
    if report["gpu_before"]:
        vram_samples.append(report["gpu_before"])

    def _record_gpu(res: dict[str, Any]) -> None:
        snap = gpu_fn()
        if snap:
            res["gpu_after"] = snap
            vram_samples.append(snap)

    # Turn 1: Cold prefill + 5% depth recall
    _emit(progress_stream, f"[1/6] 冷启动 ~{resolved_target:,} tokens Prefill + 5% 深度召回...")
    t1 = stream_chat(local_base_url, {"model": model_id, "messages": messages, "max_tokens": 256, **extra}, timeout=600.0)
    t1["ok"] = (t1["prompt_tokens"] >= int(resolved_target * 0.90)) and (needles["early"] in t1["content"])
    _record_gpu(t1)
    report["tests"]["turn1_cold_early_recall"] = _strip_full_content(t1)
    messages.append({"role": "assistant", "content": t1["content"] or needles["early"]})
    _log_step_result(progress_stream, report["tests"]["turn1_cold_early_recall"])

    # Turn 2: Warm KV prefix reuse + 50% depth recall
    messages.append(
        {
            "role": "user",
            "content": (
                "Task 2: Now retrieve the exact Secondary Vault Key from AUDIT RECORD [MIDDLE] in the log above. "
                "Reply with ONLY the key."
            ),
        }
    )
    _emit(progress_stream, "[2/6] 热前缀缓存复用 + 50% 深度召回...")
    t2 = stream_chat(local_base_url, {"model": model_id, "messages": messages, "max_tokens": 256, **extra}, timeout=300.0)
    t2["ok"] = needles["middle"] in t2["content"]
    _record_gpu(t2)
    report["tests"]["turn2_warm_middle_recall"] = _strip_full_content(t2)
    messages.append({"role": "assistant", "content": t2["content"] or needles["middle"]})
    _log_step_result(progress_stream, report["tests"]["turn2_warm_middle_recall"])

    # Turn 3: Warm long structured code generation + loop check
    messages.append(
        {
            "role": "user",
            "content": (
                "Task 3: Write a concise Python module `log_audit.py` that parses lines formatted like "
                "`[SEQ-00001] subsystem=storage-alpha latency_ms=3.1 shard_crc=0x... status=OK packet_loss=0`, "
                "computes per-subsystem p50/p95 latency and total errors, and includes 3 unit tests."
            ),
        }
    )
    _emit(progress_stream, "[3/6] 高上下文持续长输出 (~800 tokens 代码生成 + 防循环检测)...")
    t3 = stream_chat(local_base_url, {"model": model_id, "messages": messages, "max_tokens": 900, **extra}, timeout=300.0)
    t3["loop_detected"] = detect_loop(t3["content"])
    t3["ok"] = t3["completion_tokens"] >= 150 and "def " in t3["content"] and not t3["loop_detected"]
    _record_gpu(t3)
    report["tests"]["turn3_warm_long_decode"] = _strip_full_content(t3)
    messages.append({"role": "assistant", "content": t3["content"]})
    _log_step_result(progress_stream, report["tests"]["turn3_warm_long_decode"])

    # Turn 4: 95% depth recall + structured tool call
    messages.append(
        {
            "role": "user",
            "content": (
                "Task 4: Retrieve the Tertiary Backup Token from AUDIT RECORD [LATE], and call the "
                "`save_audit_report` tool with all three codes (early, middle, late)."
            ),
        }
    )
    _emit(progress_stream, "[4/6] 高上下文 95% 深度召回 + 结构化工具调用...")
    t4 = stream_chat(
        local_base_url,
        {
            "model": model_id,
            "messages": messages,
            "tools": [
                {
                    "type": "function",
                    "function": {
                        "name": "save_audit_report",
                        "description": "Save the three recovered audit codes.",
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "early": {"type": "string"},
                                "middle": {"type": "string"},
                                "late": {"type": "string"},
                            },
                            "required": ["early", "middle", "late"],
                        },
                    },
                }
            ],
            "max_tokens": 512,
            **extra,
        },
        timeout=300.0,
    )
    tc_ok = False
    parsed_tc = None
    if t4["tool_calls"]:
        try:
            parsed_tc = json.loads(t4["tool_calls"][0]["arguments"])
            tc_ok = (
                t4["tool_calls"][0]["name"] == "save_audit_report"
                and parsed_tc.get("early") == needles["early"]
                and parsed_tc.get("middle") == needles["middle"]
                and parsed_tc.get("late") == needles["late"]
            )
        except Exception:
            tc_ok = False
    t4["parsed_tool_args"] = parsed_tc
    t4["ok"] = tc_ok
    _record_gpu(t4)
    report["tests"]["turn4_warm_late_tool"] = _strip_full_content(t4)
    _log_step_result(progress_stream, report["tests"]["turn4_warm_late_tool"])

    # Turn 5: Multi-needle JSON synthesis
    messages.append({"role": "assistant", "content": f"Saved: {needles['early']}, {needles['middle']}, {needles['late']}."})
    messages.append(
        {
            "role": "user",
            "content": "Task 5: Output a single JSON object containing keys early, middle, late with those exact three tokens.",
        }
    )
    _emit(progress_stream, "[5/6] 高上下文多针 JSON 综合输出...")
    t5 = stream_chat(local_base_url, {"model": model_id, "messages": messages, "max_tokens": 256, **extra}, timeout=300.0)
    t5["ok"] = all(v in t5["content"] for v in needles.values())
    _record_gpu(t5)
    report["tests"]["turn5_warm_json_synthesis"] = _strip_full_content(t5)
    _log_step_result(progress_stream, report["tests"]["turn5_warm_json_synthesis"])

    # Turn 6: Fresh short session recovery
    _emit(progress_stream, "[6/6] 压测后新会话 KV / 显存回收恢复验证...")
    t6 = stream_chat(
        local_base_url,
        {"model": model_id, "messages": [{"role": "user", "content": "Reply with exactly: RECOVERY_OK"}], "max_tokens": 128, **extra},
        timeout=120.0,
    )
    t6["ok"] = "RECOVERY_OK" in t6["content"]
    _record_gpu(t6)
    report["tests"]["turn6_post_stress_recovery"] = _strip_full_content(t6)
    _log_step_result(progress_stream, report["tests"]["turn6_post_stress_recovery"])

    report["gpu_after"] = gpu_fn()
    if vram_samples:
        report["peak_vram_used_mib"] = max(s["vram_used_mib"] for s in vram_samples)
        report["min_vram_free_mib"] = min(s["vram_free_mib"] for s in vram_samples)
        report["peak_temp_c"] = max(s["temp_c"] for s in vram_samples)
    report["all_passed"] = all(bool(t.get("ok")) for t in report["tests"].values())
    return report


def _log_step_result(stream: TextIO | None, res: dict[str, Any]) -> None:
    if res.get("skipped"):
        _emit(stream, f"  -> SKIP ({res.get('reason', '')})")
        return
    tag = "PASS" if res.get("ok") else "FAIL"
    if res.get("error"):
        _emit(stream, f"  -> {tag} | {res['error']}")
        return
    parts: list[str] = []
    if "prompt_tokens" in res:
        cached = f"/{res['cached_tokens']}c" if res.get("cached_tokens") else ""
        parts.append(f"prompt={res['prompt_tokens']}{cached}t")
    if "completion_tokens" in res:
        parts.append(f"out={res['completion_tokens']}t")
    if "ttft_s" in res:
        parts.append(f"ttft={res['ttft_s']}s")
    if res.get("prefill_tps"):
        parts.append(f"prefill={res['prefill_tps']} t/s")
    if res.get("decode_tps"):
        parts.append(f"decode={res['decode_tps']} t/s")
    if res.get("gpu_after"):
        g = res["gpu_after"]
        parts.append(f"vram={g['vram_used_mib']}/{g['vram_total_mib']} MiB")
    _emit(stream, f"  -> {tag}" + (" | " + ", ".join(parts) if parts else ""))


def render_benchmark_summary(report: dict[str, Any]) -> str:
    """Render a concise human-readable benchmark report table."""
    verdict = "ALL PASSED" if report.get("all_passed") else "FAILED"
    lines = [
        "",
        f"== 模型稳定性与性能测试汇总 [{verdict}] ==",
        f"  模型      : {report['model_id']} (backend={report['backend']}, mode={report['mode']})",
    ]
    if report.get("context_window"):
        ctx_line = f"  配置上下文: {report['context_window']:,} tokens"
        if report.get("target_tokens"):
            ctx_line += f" | 压测目标: {report['target_tokens']:,} tokens"
        lines.append(ctx_line)
    lines.append("")
    lines.append(f"  {'状态':<6} {'测试项':<28} 关键指标")
    lines.append("  " + "-" * 92)
    for name, res in (report.get("tests") or {}).items():
        status = "SKIP" if res.get("skipped") else ("PASS" if res.get("ok") else "FAIL")
        if res.get("skipped"):
            detail = str(res.get("reason") or "")
        elif res.get("error"):
            detail = str(res["error"])
        elif "runs" in res:
            runs = res["runs"]
            ok_cnt = sum(1 for r in runs if r.get("ok"))
            avg_tps = sum(r.get("decode_tps", 0.0) for r in runs if r.get("ok")) / max(ok_cnt, 1)
            avg_ttft = sum(r.get("ttft_s", 0.0) for r in runs if r.get("ok")) / max(ok_cnt, 1)
            max_pt = int(res.get("max_prompt_tokens") or 0)
            ctx_info = f" | max_prompt={max_pt:,}t" if max_pt else ""
            detail = f"{ok_cnt}/{len(runs)} 成功{ctx_info} | avg_ttft={avg_ttft:.2f}s | avg_decode={avg_tps:.1f} t/s"
        elif "decode_tps" in res:
            cached = f" (cached={res['cached_tokens']})" if res.get("cached_tokens") else ""
            detail = (
                f"prompt={res.get('prompt_tokens', 0)}{cached}t | out={res.get('completion_tokens', 0)}t | "
                f"ttft={res.get('ttft_s', 0)}s | prefill={res.get('prefill_tps', 0)} t/s | "
                f"decode={res.get('decode_tps', 0)} t/s"
            )
        else:
            detail = f"models={len(res.get('ids') or [])}"
        lines.append(f"  {status:<6} {name:<28} {detail}")

    gb = report.get("gpu_before")
    ga = report.get("gpu_after")
    if gb and ga:
        gpu_line = (
            f"  GPU 显存  : 测试前 {gb['vram_used_mib']}/{gb['vram_total_mib']} MiB -> "
            f"测试后 {ga['vram_used_mib']}/{ga['vram_total_mib']} MiB (剩余 {ga['vram_free_mib']} MiB, {ga['temp_c']}°C)"
        )
        if report.get("peak_vram_used_mib"):
            gpu_line += f" | 峰值 {report['peak_vram_used_mib']} MiB ({report.get('peak_temp_c', ga['temp_c'])}°C)"
        lines.append("")
        lines.append(gpu_line)
    return "\n".join(lines) + "\n"
