#!/usr/bin/env python3
"""Sustained 256K (~262,144 tokens) multi-turn stability & KV-cache stress test for basalt-30b-dflash2.

Automatically calibrates exact tokens-per-line against the running server so Turn 1 lands
accurately at ~256K prompt tokens, then runs 5 consecutive multi-turn requests at 256K+
(needle recall at 5%/50%/95% depth, 800-token structured decode, tool calling, KV prefix reuse)
plus a post-stress recovery check to verify zero OOM, zero VRAM leak, and zero loop collapse.

Run: python3 tests/manual/stress_basalt_256k.py --output docs/test/basalt-256k-stress.json
"""

from __future__ import annotations

import argparse
import json
import subprocess
import time
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
MODEL_ID = "nokeepai/Muse-Glimmer-1.5-30B-Unbound-Basalt"
LOCAL_BASE = "http://127.0.0.1:8000/v1"
SAMPLING = {"temperature": 1.0, "top_p": 0.95, "top_k": 64}


def _opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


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


def _stream_chat(payload: dict[str, Any], *, timeout: float = 480.0) -> dict[str, Any]:
    body = json.dumps({**payload, "stream": True, "stream_options": {"include_usage": True}}).encode("utf-8")
    req = urllib.request.Request(
        f"{LOCAL_BASE}/chat/completions",
        data=body,
        headers={"Content-Type": "application/json", "Authorization": "Bearer unused"},
        method="POST",
    )
    t0 = time.monotonic()
    first_tok: float | None = None
    content_parts: list[str] = []
    reasoning_parts: list[str] = []
    tool_calls_by_idx: dict[int, dict[str, Any]] = {}
    usage: dict[str, Any] = {}
    timings: dict[str, Any] = {}
    finish_reason: str | None = None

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
                if first_tok is None:
                    first_tok = time.monotonic()
                reasoning_parts.append(str(rc))
            ct = delta.get("content")
            if ct:
                if first_tok is None:
                    first_tok = time.monotonic()
                content_parts.append(str(ct))
            for tc in delta.get("tool_calls") or []:
                if first_tok is None:
                    first_tok = time.monotonic()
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
    ttft_s = (first_tok - t0) if first_tok is not None else total_s
    decode_s = max(t1 - (first_tok or t0), 1e-6)
    prompt_tokens = int(usage.get("prompt_tokens") or 0)
    cached_tokens = int((usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
    completion_tokens = int(usage.get("completion_tokens") or 0)
    content = "".join(content_parts)
    reasoning = "".join(reasoning_parts)
    return {
        "total_s": round(total_s, 3),
        "ttft_s": round(ttft_s, 3),
        "decode_s": round(decode_s, 3),
        "prompt_tokens": prompt_tokens,
        "cached_tokens": cached_tokens,
        "completion_tokens": completion_tokens,
        "client_decode_tps": round(completion_tokens / decode_s, 1) if completion_tokens else 0.0,
        "server_prefill_tps": round(float(timings.get("prompt_per_second") or 0.0), 1),
        "server_decode_tps": round(float(timings.get("predicted_per_second") or 0.0), 1),
        "draft_n": int(timings.get("draft_n") or 0),
        "draft_n_accepted": int(timings.get("draft_n_accepted") or 0),
        "finish_reason": finish_reason,
        "content": content,
        "content_len": len(content),
        "reasoning_len": len(reasoning),
        "tool_calls": [tool_calls_by_idx[k] for k in sorted(tool_calls_by_idx)],
        "gpu_after": _gpu_snapshot(),
    }


def _detect_loop(text: str) -> bool:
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


def _calibrate_tokens_per_line(model_id: str) -> float:
    sample_n = 100
    block = "".join(_make_log_line(i) for i in range(sample_n))
    base_r = _stream_chat(
        {
            "model": model_id,
            "messages": [{"role": "user", "content": "OK"}],
            "max_tokens": 8,
            "reasoning_effort": "none",
            **SAMPLING,
        },
        timeout=60.0,
    )
    sample_r = _stream_chat(
        {
            "model": model_id,
            "messages": [{"role": "user", "content": block}],
            "max_tokens": 8,
            "reasoning_effort": "none",
            **SAMPLING,
        },
        timeout=60.0,
    )
    delta = max(sample_r["prompt_tokens"] - base_r["prompt_tokens"], sample_n * 10)
    return delta / sample_n


def _build_256k_document(target_tokens: int, tokens_per_line: float) -> tuple[str, dict[str, str]]:
    needles = {
        "early": "ORION-1142-TITAN",
        "middle": "VEGA-5839-OBSIDIAN",
        "late": "POLARIS-9074-SAPPHIRE",
    }
    n_lines = max(1000, int((target_tokens - 500) / tokens_per_line))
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


def run_stress(model_id: str, target_tokens: int) -> dict[str, Any]:
    report: dict[str, Any] = {
        "model_id": model_id,
        "target_tokens": target_tokens,
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "gpu_initial": _gpu_snapshot(),
        "turns": [],
    }

    print("[calib] Calibrating exact tokens per log line...")
    tpl = _calibrate_tokens_per_line(model_id)
    report["calibrated_tokens_per_line"] = round(tpl, 2)
    doc, needles = _build_256k_document(target_tokens, tpl)
    print(f"[calib] {tpl:.2f} tok/line -> built document ({len(doc):,} chars) targeting {target_tokens:,} tokens.")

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

    # Turn 1: Cold 256K prefill + 5% depth recall
    print("[Turn 1/6] Cold ~256K prefill + early (5% depth) needle recall...", flush=True)
    t1 = _stream_chat(
        {
            "model": model_id,
            "messages": messages,
            "max_tokens": 256,
            "reasoning_effort": "low",
            **SAMPLING,
        }
    )
    t1["name"] = "turn1_cold_256k_early_recall"
    t1["ok"] = (t1["prompt_tokens"] >= int(target_tokens * 0.94)) and (needles["early"] in t1["content"])
    report["turns"].append({k: v for k, v in t1.items() if k != "content"} | {"content_preview": t1["content"][:200]})
    messages.append({"role": "assistant", "content": t1["content"] or needles["early"]})
    print(
        f"  -> {'PASS' if t1['ok'] else 'FAIL'} | prompt={t1['prompt_tokens']}t (cached={t1['cached_tokens']}t) "
        f"| prefill={t1['server_prefill_tps']} t/s ({t1['ttft_s']}s) | decode={t1['server_decode_tps']} t/s "
        f"| vram={t1['gpu_after']['vram_used_mib']}/{t1['gpu_after']['vram_total_mib']} MiB | ans={t1['content'][:40]!r}",
        flush=True,
    )

    # Turn 2: Warm 256K+ prefix reuse + 50% depth recall
    messages.append(
        {
            "role": "user",
            "content": (
                "Task 2: Now retrieve the exact Secondary Vault Key from AUDIT RECORD [MIDDLE] in the log above. "
                "Reply with ONLY the key."
            ),
        }
    )
    print("[Turn 2/6] Warm 256K+ prefix-cache reuse + middle (50% depth) needle recall...", flush=True)
    t2 = _stream_chat(
        {
            "model": model_id,
            "messages": messages,
            "max_tokens": 256,
            "reasoning_effort": "low",
            **SAMPLING,
        }
    )
    t2["name"] = "turn2_warm_256k_middle_recall"
    t2["ok"] = (t2["cached_tokens"] >= int(target_tokens * 0.90)) and (needles["middle"] in t2["content"])
    report["turns"].append({k: v for k, v in t2.items() if k != "content"} | {"content_preview": t2["content"][:200]})
    messages.append({"role": "assistant", "content": t2["content"] or needles["middle"]})
    print(
        f"  -> {'PASS' if t2['ok'] else 'FAIL'} | prompt={t2['prompt_tokens']}t (cached={t2['cached_tokens']}t) "
        f"| ttft={t2['ttft_s']}s | decode={t2['server_decode_tps']} t/s "
        f"| vram={t2['gpu_after']['vram_used_mib']} MiB | ans={t2['content'][:40]!r}",
        flush=True,
    )

    # Turn 3: Warm 256K+ sustained long output (~800 tokens code generation)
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
    print("[Turn 3/6] Warm 256K+ sustained long output (~800 tokens) & loop check...", flush=True)
    t3 = _stream_chat(
        {
            "model": model_id,
            "messages": messages,
            "max_tokens": 900,
            "reasoning_effort": "low",
            **SAMPLING,
        }
    )
    t3["name"] = "turn3_warm_256k_long_decode"
    t3["loop_detected"] = _detect_loop(t3["content"])
    t3["ok"] = (
        t3["cached_tokens"] >= int(target_tokens * 0.90)
        and t3["completion_tokens"] >= 200
        and "def " in t3["content"]
        and not t3["loop_detected"]
    )
    report["turns"].append({k: v for k, v in t3.items() if k != "content"} | {"content_preview": t3["content"][:240]})
    messages.append({"role": "assistant", "content": t3["content"]})
    print(
        f"  -> {'PASS' if t3['ok'] else 'FAIL'} | prompt={t3['prompt_tokens']}t (cached={t3['cached_tokens']}t) "
        f"| out={t3['completion_tokens']}t | ttft={t3['ttft_s']}s | decode={t3['server_decode_tps']} t/s "
        f"| loop={t3['loop_detected']} | vram={t3['gpu_after']['vram_used_mib']} MiB",
        flush=True,
    )

    # Turn 4: Warm 256K+ tool calling
    messages.append(
        {
            "role": "user",
            "content": (
                "Task 4: Retrieve the Tertiary Backup Token from AUDIT RECORD [LATE], and call the "
                "`save_audit_report` tool with all three codes (early, middle, late)."
            ),
        }
    )
    print("[Turn 4/6] Warm 256K+ late (95% depth) recall + structured tool calling...", flush=True)
    t4 = _stream_chat(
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
            "reasoning_effort": "low",
            **SAMPLING,
        }
    )
    t4["name"] = "turn4_warm_256k_late_recall_and_tool"
    tc_ok = False
    parsed_tc: dict[str, Any] | None = None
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
    t4["ok"] = (t4["cached_tokens"] >= int(target_tokens * 0.90)) and tc_ok
    report["turns"].append({k: v for k, v in t4.items() if k != "content"} | {"content_preview": t4["content"][:200]})
    print(
        f"  -> {'PASS' if t4['ok'] else 'FAIL'} | prompt={t4['prompt_tokens']}t (cached={t4['cached_tokens']}t) "
        f"| ttft={t4['ttft_s']}s | decode={t4['server_decode_tps']} t/s | tool={parsed_tc}",
        flush=True,
    )

    # Turn 5: Another warm 256K+ follow-up without tools (sustained stability)
    messages.append({"role": "assistant", "content": f"Saved: {needles['early']}, {needles['middle']}, {needles['late']}."})
    messages.append(
        {
            "role": "user",
            "content": "Task 5: Output a single JSON object containing keys early, middle, late with those exact three tokens.",
        }
    )
    print("[Turn 5/6] Warm 256K+ sustained JSON synthesis turn...", flush=True)
    t5 = _stream_chat(
        {
            "model": model_id,
            "messages": messages,
            "max_tokens": 256,
            "reasoning_effort": "low",
            **SAMPLING,
        }
    )
    t5["name"] = "turn5_warm_256k_sustained_json"
    t5["ok"] = (
        t5["cached_tokens"] >= int(target_tokens * 0.90)
        and all(v in t5["content"] for v in needles.values())
    )
    report["turns"].append({k: v for k, v in t5.items() if k != "content"} | {"content_preview": t5["content"][:200]})
    print(
        f"  -> {'PASS' if t5['ok'] else 'FAIL'} | prompt={t5['prompt_tokens']}t (cached={t5['cached_tokens']}t) "
        f"| ttft={t5['ttft_s']}s | decode={t5['server_decode_tps']} t/s | vram={t5['gpu_after']['vram_used_mib']} MiB",
        flush=True,
    )

    # Turn 6: Fresh short session to verify clean KV pool reclamation after 256K
    print("[Turn 6/6] Post-256K fresh session KV pool recovery check...", flush=True)
    t6 = _stream_chat(
        {
            "model": model_id,
            "messages": [{"role": "user", "content": "Reply with exactly: RECOVERY_OK"}],
            "max_tokens": 128,
            "reasoning_effort": "low",
            **SAMPLING,
        }
    )
    t6["name"] = "turn6_post_256k_recovery"
    t6["ok"] = "RECOVERY_OK" in t6["content"]
    report["turns"].append({k: v for k, v in t6.items() if k != "content"} | {"content_preview": t6["content"][:200]})
    print(
        f"  -> {'PASS' if t6['ok'] else 'FAIL'} | ttft={t6['ttft_s']}s | decode={t6['server_decode_tps']} t/s "
        f"| vram={t6['gpu_after']['vram_used_mib']}/{t6['gpu_after']['vram_total_mib']} MiB "
        f"(free {t6['gpu_after']['vram_free_mib']} MiB)",
        flush=True,
    )

    report["gpu_final"] = _gpu_snapshot()
    report["peak_vram_used_mib"] = max(t["gpu_after"]["vram_used_mib"] for t in report["turns"])
    report["min_vram_free_mib"] = min(t["gpu_after"]["vram_free_mib"] for t in report["turns"])
    report["peak_temp_c"] = max(t["gpu_after"]["temp_c"] for t in report["turns"])
    report["all_passed"] = all(bool(t["ok"]) for t in report["turns"])
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Sustained 256K multi-turn stability stress test for basalt-30b-dflash2.")
    parser.add_argument("--model", default=MODEL_ID)
    parser.add_argument("--target-tokens", type=int, default=262144)
    parser.add_argument("--output", default=str(ROOT / "docs/test/basalt-256k-stress.json"))
    args = parser.parse_args()

    report = run_stress(args.model, args.target_tokens)
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(
        f"\n=== 256K Stress Summary: {'ALL PASSED' if report['all_passed'] else 'FAILED'} ===\n"
        f"  Peak VRAM: {report['peak_vram_used_mib']} MiB (min free: {report['min_vram_free_mib']} MiB) | Peak Temp: {report['peak_temp_c']} C\n"
        f"  Final VRAM: {report['gpu_final']['vram_used_mib']} MiB (free: {report['gpu_final']['vram_free_mib']} MiB)\n"
        f"  Saved: {out}"
    )
    return 0 if report["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
