#!/usr/bin/env python3
"""Repeatable performance, long-context, tool-call, dynamic-vision, and stability verifier for basalt-30b-dflash2.

Run: python3 tests/manual/verify_basalt_30b_dflash2.py --output docs/test/basalt-30b-dflash2-verify.json
"""

from __future__ import annotations

import argparse
import base64
import json
import struct
import subprocess
import time
import urllib.error
import urllib.request
import zlib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
MODEL_ID = "nokeepai/Muse-Glimmer-1.5-30B-Unbound-Basalt"
LOCAL_BASE = "http://127.0.0.1:8000/v1"
PROXY_BASE = "http://127.0.0.1:4000/v1"


def _opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _get_json(url: str, headers: dict[str, str] | None = None, timeout: float = 15.0) -> dict[str, Any]:
    req = urllib.request.Request(url, headers=headers or {}, method="GET")
    with _opener().open(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _stream_chat(
    base_url: str,
    payload: dict[str, Any],
    *,
    api_key: str = "unused",
    timeout: float = 240.0,
) -> dict[str, Any]:
    body = json.dumps({**payload, "stream": True, "stream_options": {"include_usage": True}}).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url}/chat/completions",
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
    finish_reason: str | None = None
    timings: dict[str, Any] = {}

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

    t1 = time.monotonic()
    total_s = t1 - t0
    ttft_s = (first_token_at - t0) if first_token_at is not None else total_s
    decode_s = max(t1 - (first_token_at or t0), 1e-6)
    prompt_tokens = int(usage.get("prompt_tokens") or 0)
    completion_tokens = int(usage.get("completion_tokens") or 0)
    decode_tps = (completion_tokens / decode_s) if completion_tokens > 0 else 0.0
    prefill_tps = (prompt_tokens / ttft_s) if prompt_tokens > 0 and ttft_s > 0 else 0.0

    content = "".join(content_parts)
    reasoning = "".join(reasoning_parts)
    return {
        "total_s": round(total_s, 3),
        "ttft_s": round(ttft_s, 3),
        "decode_s": round(decode_s, 3),
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "prefill_tps": round(prefill_tps, 1),
        "decode_tps": round(decode_tps, 1),
        "finish_reason": finish_reason,
        "content_len": len(content),
        "reasoning_len": len(reasoning),
        "content_preview": content[:300],
        "reasoning_preview": reasoning[:200],
        "tool_calls": [tool_calls_by_idx[k] for k in sorted(tool_calls_by_idx)],
        "usage": usage,
        "timings": timings,
    }


def _gpu_snapshot() -> dict[str, Any]:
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
    parts = [p.strip() for p in res.stdout.strip().splitlines()[0].split(",")]
    return {
        "vram_used_mib": int(parts[0]),
        "vram_free_mib": int(parts[1]),
        "vram_total_mib": int(parts[2]),
        "temp_c": int(parts[3]),
        "power_w": float(parts[4]),
    }


def _make_test_png_data_uri(width: int = 128, height: int = 128) -> str:
    """Create a 128x128 bright RED PNG with a centered 64x64 bright BLUE square using pure stdlib."""
    def _chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack("!I", len(data)) + tag + data + struct.pack("!I", crc)

    rows = bytearray()
    for y in range(height):
        rows.append(0)  # filter type None
        for x in range(width):
            if 32 <= x < 96 and 32 <= y < 96:
                rows.extend((0, 0, 255))    # blue square
            else:
                rows.extend((255, 0, 0))    # red background

    ihdr = struct.pack("!IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png = (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(bytes(rows), level=6))
        + _chunk(b"IEND", b"")
    )
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def _detect_loop(text: str) -> bool:
    """Detect obvious catastrophic n-gram repetition collapse."""
    if len(text) < 400:
        return False
    tail = text[-400:]
    for win in (24, 48, 80):
        chunk = tail[-win:]
        if chunk.strip() and tail.count(chunk) >= 4:
            return True
    return False


def _read_proxy_key() -> str:
    env_file = ROOT / "proxy" / ".env"
    if not env_file.is_file():
        return ""
    for line in env_file.read_text(encoding="utf-8").splitlines():
        if line.startswith("LITELLM_MASTER_KEY="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def _build_haystack(target_tokens: int, needle_code: str) -> str:
    # Roughly ~12 tokens per filler line.
    filler = (
        "Telemetry log record: subsystem storage-node-alpha reported nominal latency 4.2ms "
        "with checksum verified across replica shards and zero packet drops.\n"
    )
    n_lines = max(100, target_tokens // 22)
    half = n_lines // 2
    needle = f"CRITICAL ARCHIVE KEY: The secret vault verification code is {needle_code}. Remember it exactly.\n"
    return (filler * half) + needle + (filler * half)


def run_suite(model_id: str, include_64k: bool) -> dict[str, Any]:
    report: dict[str, Any] = {
        "model_id": model_id,
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "gpu_before": _gpu_snapshot(),
        "tests": {},
    }

    # 1. Model list
    models_doc = _get_json(f"{LOCAL_BASE}/models")
    ids = [m["id"] for m in models_doc.get("data") or []]
    report["tests"]["models_endpoint"] = {"ok": model_id in ids, "ids": ids}
    assert model_id in ids, f"Expected {model_id} in {ids}"

    sampling = {"temperature": 1.0, "top_p": 0.95, "top_k": 64}

    # 2. Structured coding output (DFlash-2 high-acceptance benchmark)
    print("[1/7] Running structured code generation benchmark...")
    r_code = _stream_chat(
        LOCAL_BASE,
        {
            "model": model_id,
            "messages": [
                {
                    "role": "user",
                    "content": (
                        "Write a clean, well-documented Python class `LRUCache` supporting get/put in O(1) "
                        "using a doubly linked list, plus 4 pytest unit tests. Output code cleanly."
                    ),
                }
            ],
            "max_tokens": 1200,
            "reasoning_effort": "low",
            **sampling,
        },
    )
    r_code["loop_detected"] = _detect_loop(r_code["content_preview"] + r_code["reasoning_preview"])
    r_code["ok"] = (
        r_code["completion_tokens"] > 50
        and "LRUCache" in r_code["content_preview"]
        and not r_code["loop_detected"]
    )
    report["tests"]["decode_structured_code"] = r_code

    # 3. Reasoning + math accuracy
    print("[2/7] Running reasoning & math benchmark...")
    r_math = _stream_chat(
        LOCAL_BASE,
        {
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
            "reasoning_effort": "medium",
            **sampling,
        },
    )
    r_math["loop_detected"] = _detect_loop(r_math["reasoning_preview"] + r_math["content_preview"])
    r_math["ok"] = ("15" in r_math["content_preview"]) and not r_math["loop_detected"]
    report["tests"]["decode_reasoning_math"] = r_math

    # 4. OpenAI Tool Calling
    print("[3/7] Running tool-calling schema check...")
    r_tool = _stream_chat(
        LOCAL_BASE,
        {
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
            "reasoning_effort": "low",
            **sampling,
        },
    )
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
    report["tests"]["tool_calling"] = r_tool

    # 5. Dynamic Vision test (red background + blue center square)
    print("[4/7] Running dynamic vision multimodal check...")
    gpu_pre_vis = _gpu_snapshot()
    data_uri = _make_test_png_data_uri()
    r_vis = _stream_chat(
        LOCAL_BASE,
        {
            "model": model_id,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": "What two colors are visible in this image, and what shape is in the center? Reply concisely.",
                        },
                        {"type": "image_url", "image_url": {"url": data_uri}},
                    ],
                }
            ],
            "max_tokens": 512,
            "reasoning_effort": "low",
            **sampling,
        },
    )
    gpu_post_vis = _gpu_snapshot()
    low_ans = r_vis["content_preview"].lower()
    r_vis["ok"] = ("red" in low_ans or "红" in low_ans) and ("blue" in low_ans or "蓝" in low_ans)
    r_vis["gpu_before"] = gpu_pre_vis
    r_vis["gpu_after"] = gpu_post_vis
    report["tests"]["vision_dynamic"] = r_vis

    # 6. Long-context prefill + Needle-in-a-Haystack (32K, and optional 64K)
    ctx_targets = [("long_ctx_32k", 32768, "AMBER-9472-QUARTZ")]
    if include_64k:
        ctx_targets.append(("long_ctx_64k", 65536, "BASALT-3819-COBALT"))
    for key, target_toks, needle in ctx_targets:
        print(f"[5/7] Running {key} (~{target_toks} tokens) prefill & needle recall...")
        haystack = _build_haystack(target_toks, needle)
        r_ctx = _stream_chat(
            LOCAL_BASE,
            {
                "model": model_id,
                "messages": [
                    {
                        "role": "user",
                        "content": (
                            haystack
                            + "\nQuestion: What is the exact secret vault verification code mentioned above? "
                            "Reply with ONLY the code."
                        ),
                    }
                ],
                "max_tokens": 256,
                "reasoning_effort": "low",
                **sampling,
            },
            timeout=300.0,
        )
        r_ctx["ok"] = needle in r_ctx["content_preview"]
        r_ctx["gpu_after"] = _gpu_snapshot()
        report["tests"][key] = r_ctx

    # 7. Multi-turn stability burst (5 consecutive requests)
    print("[6/7] Running 5-request stability burst...")
    burst_prompts = [
        "Explain Python GIL in 2 concise sentences.",
        "Return a JSON object with keys 'status':'ok' and 'count':3.",
        "List 3 Linux commands to inspect GPU memory.",
        "What is 17 * 23? Answer with the number only.",
        "Write a 1-line bash command to count lines in a file.",
    ]
    burst_results = []
    for idx, prompt in enumerate(burst_prompts, 1):
        rb = _stream_chat(
            LOCAL_BASE,
            {
                "model": model_id,
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": 256,
                "reasoning_effort": "none",
                **sampling,
            },
        )
        burst_results.append({
            "run": idx,
            "ok": rb["completion_tokens"] > 0 and rb["finish_reason"] in ("stop", "length"),
            "ttft_s": rb["ttft_s"],
            "decode_tps": rb["decode_tps"],
            "completion_tokens": rb["completion_tokens"],
            "finish_reason": rb["finish_reason"],
        })
    report["tests"]["stability_burst"] = {
        "ok": all(item["ok"] for item in burst_results),
        "runs": burst_results,
    }

    # 8. Proxy end-to-end check (:4000 -> :8000)
    print("[7/7] Running unified proxy (:4000) end-to-end check...")
    proxy_key = _read_proxy_key()
    if proxy_key:
        try:
            r_proxy = _stream_chat(
                PROXY_BASE,
                {
                    "model": "default",
                    "messages": [{"role": "user", "content": "Reply with exactly: PROXY_OK"}],
                    "max_tokens": 128,
                    "reasoning_effort": "none",
                },
                api_key=proxy_key,
                timeout=60.0,
            )
            r_proxy["ok"] = "PROXY_OK" in r_proxy["content_preview"]
            report["tests"]["proxy_e2e"] = r_proxy
        except Exception as exc:
            report["tests"]["proxy_e2e"] = {"ok": False, "error": str(exc)}
    else:
        report["tests"]["proxy_e2e"] = {"ok": False, "error": "LITELLM_MASTER_KEY not found in proxy/.env"}

    report["gpu_after"] = _gpu_snapshot()
    report["all_passed"] = all(bool(t.get("ok")) for t in report["tests"].values())
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify basalt-30b-dflash2 performance and stability.")
    parser.add_argument("--model", default=MODEL_ID)
    parser.add_argument("--output", default=str(ROOT / "docs/test/basalt-30b-dflash2-verify.json"))
    parser.add_argument("--skip-64k", action="store_true")
    args = parser.parse_args()

    report = run_suite(args.model, include_64k=not args.skip_64k)
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print("\n=== Verification Summary ===")
    for name, res in report["tests"].items():
        status = "PASS" if res.get("ok") else "FAIL"
        extra = ""
        if "decode_tps" in res:
            extra = (
                f" | prompt={res.get('prompt_tokens')}t, out={res.get('completion_tokens')}t, "
                f"ttft={res.get('ttft_s')}s, prefill={res.get('prefill_tps')} t/s, decode={res.get('decode_tps')} t/s"
            )
        elif "runs" in res:
            avg_tps = sum(x["decode_tps"] for x in res["runs"]) / max(len(res["runs"]), 1)
            extra = f" | {sum(1 for x in res['runs'] if x['ok'])}/{len(res['runs'])} ok, avg_decode={avg_tps:.1f} t/s"
        print(f"  {status:4s}  {name:<24s}{extra}")
    print(f"GPU before: {report['gpu_before']}")
    print(f"GPU after : {report['gpu_after']}")
    print(f"Saved JSON: {out_path}")
    return 0 if report["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
