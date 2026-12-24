#!/usr/bin/env python3
"""Live end-to-end smoke tests against a running local LLM proxy (OpenAI & Anthropic protocols).

Usage:
    ./proxy/venv/bin/python proxy/tests/smoke_live.py
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

PROXY_DIR = Path(__file__).resolve().parent.parent
if str(PROXY_DIR) not in sys.path:
    sys.path.insert(0, str(PROXY_DIR))

import render_config  # noqa: E402


def _opener() -> urllib.request.OpenerDirector:
    # Bypass any system HTTP(S)_PROXY for local loopback tests.
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _request(url: str, *, method: str = "GET", headers: dict[str, str], body: dict | None = None) -> tuple[int, str]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with _opener().open(req, timeout=60) as resp:
        return resp.status, resp.read().decode("utf-8", errors="replace")


def main() -> int:
    env = render_config.build_effective_env(PROXY_DIR)
    host = env.get("PROXY_HOST", "127.0.0.1")
    port = env.get("PROXY_PORT", "4000")
    key = env.get("LITELLM_MASTER_KEY", "")
    assert key, "proxy/.env 缺少 LITELLM_MASTER_KEY"
    base = f"http://{host}:{port}"

    # 1. GET /v1/models
    status, raw = _request(f"{base}/v1/models", headers={"Authorization": f"Bearer {key}"})
    assert status == 200, f"/v1/models HTTP {status}"
    models_doc = json.loads(raw)
    model_ids = [m["id"] for m in models_doc.get("data", [])]
    for alias in ("default", "opus", "sonnet", "haiku"):
        assert alias in model_ids, f"/v1/models 缺少别名 {alias}: {model_ids}"
    print(f"[PASS] GET /v1/models -> {model_ids}")

    # 2. OpenAI non-streaming /v1/chat/completions
    status, raw = _request(
        f"{base}/v1/chat/completions",
        method="POST",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        body={
            "model": "default",
            "messages": [{"role": "user", "content": "Reply with exactly: OK"}],
            "max_tokens": 64,
            "reasoning_effort": "none",
        },
    )
    assert status == 200, f"OpenAI chat HTTP {status}: {raw}"
    oai = json.loads(raw)
    content = (oai["choices"][0]["message"].get("content") or "").strip()
    assert content, f"OpenAI chat 返回空内容: {oai}"
    print(f"[PASS] OpenAI POST /v1/chat/completions (non-stream) -> {content!r}")

    # 3. OpenAI streaming /v1/chat/completions
    status, raw = _request(
        f"{base}/v1/chat/completions",
        method="POST",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        body={
            "model": "default",
            "messages": [{"role": "user", "content": "Reply with exactly: OK"}],
            "max_tokens": 64,
            "reasoning_effort": "none",
            "stream": True,
        },
    )
    assert status == 200 and "[DONE]" in raw, f"OpenAI stream 失败: HTTP {status}, body={raw[:300]}"
    print("[PASS] OpenAI POST /v1/chat/completions (stream)")

    # 4. Anthropic non-streaming /v1/messages (Claude Code wire protocol)
    status, raw = _request(
        f"{base}/v1/messages",
        method="POST",
        headers={
            "x-api-key": key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        },
        body={
            "model": "default",
            "max_tokens": 128,
            "messages": [{"role": "user", "content": "Reply with exactly: OK"}],
        },
    )
    assert status == 200, f"Anthropic messages HTTP {status}: {raw}"
    anth = json.loads(raw)
    blocks = anth.get("content") or []
    texts = [b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text"]
    assert any(t.strip() for t in texts), f"Anthropic messages 缺少 text 内容: {anth}"
    print(f"[PASS] Anthropic POST /v1/messages (non-stream) -> {''.join(texts).strip()!r}")

    # 5. Anthropic streaming /v1/messages (sonnet alias)
    status, raw = _request(
        f"{base}/v1/messages",
        method="POST",
        headers={
            "x-api-key": key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        },
        body={
            "model": "sonnet",
            "max_tokens": 128,
            "stream": True,
            "messages": [{"role": "user", "content": "Reply with exactly: OK"}],
        },
    )
    assert status == 200 and "message_start" in raw and "message_stop" in raw, (
        f"Anthropic stream 失败: HTTP {status}, body={raw[:400]}"
    )
    print("[PASS] Anthropic POST /v1/messages (stream, model=sonnet)")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except urllib.error.HTTPError as err:
        body = err.read().decode("utf-8", errors="replace")
        print(f"[FAIL] HTTP {err.code} on {err.url}: {body}", file=sys.stderr)
        raise SystemExit(1)
