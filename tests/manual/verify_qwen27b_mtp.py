"""Verify live Qwen3.8-27B MTP service, Pi config alignment, prompt cache reuse, and throughput."""
import json
from pathlib import Path
import subprocess
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
MODEL_ID = "ISTA-DASLab/Qwen3.8-27B-GSQ-RCO-GGUF"
EXPECTED_CTX = 196608
EXPECTED_MAX_TOKENS = 196608
CLIENT = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def api_json(url: str, body: dict | None = None, timeout: int = 180) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"} if data else {}
    )
    with CLIENT.open(req, timeout=timeout) as resp:
        return json.load(resp)


def find_native_port() -> int:
    exe = str(ROOT / ".venv/bin/llama-server")
    for proc in Path("/proc").glob("[0-9]*"):
        try:
            argv = (proc / "cmdline").read_bytes().decode().strip("\0").split("\0")
            if argv and argv[0] == exe and "--port" in argv:
                return int(argv[argv.index("--port") + 1])
        except (OSError, UnicodeDecodeError, ValueError):
            continue
    raise RuntimeError("No running project .venv/bin/llama-server found")


def gpu_used_mib() -> int:
    return int(
        subprocess.check_output(
            ["nvidia-smi", "--id=0", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            text=True,
        ).strip()
    )


def main() -> None:
    # 1. Verify Pi private config agrees with backend
    pi_dir = Path.home() / ".pi/agent"
    models = json.loads((pi_dir / "models.json").read_text())
    settings = json.loads((pi_dir / "settings.json").read_text())
    entry = next(
        m for m in models["providers"]["llama-cpp"]["models"] if m["id"] == MODEL_ID
    )
    assert entry["contextWindow"] == EXPECTED_CTX, entry
    assert entry["maxTokens"] == EXPECTED_MAX_TOKENS, entry
    assert settings["defaultProvider"] == "llama-cpp", settings
    assert settings["defaultModel"] == MODEL_ID, settings

    # 2. Verify public proxy and native server properties
    public_models = api_json("http://127.0.0.1:8000/v1/models", timeout=5)
    assert public_models["data"][0]["id"] == MODEL_ID, public_models
    native_port = find_native_port()
    props = api_json(f"http://127.0.0.1:{native_port}/props", timeout=5)
    assert props["model_alias"] == MODEL_ID, props
    assert props["default_generation_settings"]["n_ctx"] == EXPECTED_CTX, props
    assert props["total_slots"] == 1, props
    assert props["modalities"]["vision"] and props["modalities"]["video"], props

    report = {
        "model_id": MODEL_ID,
        "n_ctx": EXPECTED_CTX,
        "total_slots": props["total_slots"],
        "modalities": props["modalities"],
        "idle_vram_mib": gpu_used_mib(),
        "runs": {},
    }

    def run_chat(name: str, prompt: str, max_tokens: int, *, cache_prompt: bool, thinking: bool = False):
        payload = {
            "model": MODEL_ID,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_tokens,
            "temperature": 0.6,
            "top_p": 0.95,
            "top_k": 20,
            "seed": 42,
            "cache_prompt": cache_prompt,
            "chat_template_kwargs": {"enable_thinking": thinking},
        }
        t0 = time.monotonic()
        res = api_json("http://127.0.0.1:8000/v1/chat/completions", payload, timeout=180)
        elapsed = time.monotonic() - t0
        tim = res["timings"]
        assert tim.get("draft_n", 0) > 0 and tim.get("draft_n_accepted", 0) > 0, tim
        report["runs"][name] = {
            "elapsed_s": round(elapsed, 3),
            "usage": res["usage"],
            "timings": tim,
            "vram_mib": gpu_used_mib(),
        }
        print(
            f"[{name}] pt={res['usage']['prompt_tokens']} ct={res['usage']['completion_tokens']} "
            f"cache_n={tim.get('cache_n', 0)} pp={tim.get('prompt_per_second', 0):.1f} t/s "
            f"gen={tim.get('predicted_per_second', 0):.2f} t/s "
            f"draft={tim['draft_n_accepted']}/{tim['draft_n']} "
            f"vram={report['runs'][name]['vram_mib']} MiB",
            flush=True,
        )

    # 3. Short code warmup + measured run
    code_prompt = "Write a complete Python HTTP server with logging and graceful shutdown."
    run_chat("short_code_warmup", code_prompt, 512, cache_prompt=False)
    run_chat("short_code", code_prompt, 512, cache_prompt=False)

    # 4. Realistic ~11K-token Pi coding prompt: cold prefill vs cached prefix reuse
    code_prefix = (
        "Existing codebase:\n```python\n"
        + (
            "def process_record(idx: int, payload: dict) -> dict:\n"
            "    return {'id': idx, 'status': 'ok', 'size': len(payload)}\n\n"
        )
        * 320
        + "```\n\n"
    )
    run_chat(
        "pi_11k_cold",
        code_prefix + "Refactor `process_record` into an async batch processor with retry.",
        256,
        cache_prompt=True,
    )
    run_chat(
        "pi_11k_cached",
        code_prefix + "Write pytest unit tests for `process_record` covering edge cases.",
        256,
        cache_prompt=True,
    )
    assert report["runs"]["pi_11k_cached"]["timings"].get("cache_n", 0) > 8000, report["runs"]["pi_11k_cached"]

    # 5. Thinking mode sanity
    run_chat("thinking_mode", code_prompt, 256, cache_prompt=False, thinking=True)

    out = ROOT / "docs/test/qwen27b-mtp-verify.json"
    out.write_text(json.dumps(report, indent=2) + "\n")
    print("Wrote:", out, flush=True)


if __name__ == "__main__":
    main()
