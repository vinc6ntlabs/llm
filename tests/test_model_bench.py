"""Unit tests for llm_framework.model_bench and `./model.sh test` CLI integration."""

from __future__ import annotations

import http.server
import json
import re
import socketserver
import threading
from pathlib import Path

import pytest

from llm_framework.model_bench import (
    detect_loop,
    make_test_png_data_uri,
    pick_burst_target_tokens,
    pick_standard_ctx_targets,
    pick_stress_target_tokens,
    render_benchmark_summary,
)
from llm_framework.model_cli import main as cli_main


class _FakeOpenAIServer:
    """In-process OpenAI-compatible streaming SSE server for testing quick/standard/stress flows."""

    def __init__(self, model_id: str, *, fail_high_effort: bool = False) -> None:
        self.model_id = model_id
        self.fail_high_effort = fail_high_effort
        self.requests: list[dict] = []
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                if self.path == "/v1/models":
                    body = json.dumps({"object": "list", "data": [{"id": outer.model_id}]}).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(body)
                    return
                self.send_response(404)
                self.end_headers()

            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length") or 0)
                req = json.loads(self.rfile.read(length).decode("utf-8"))
                outer.requests.append(req)

                if outer.fail_high_effort and req.get("reasoning_effort") == "high":
                    self.send_response(500)
                    self.end_headers()
                    self.wfile.write(b"Unexpected reasoning effort high")
                    return

                msgs = req.get("messages") or []
                full_text = "\n".join(
                    m["content"] if isinstance(m.get("content"), str) else json.dumps(m.get("content"))
                    for m in msgs
                )
                last_content = msgs[-1].get("content") if msgs else ""
                last_str = last_content if isinstance(last_content, str) else json.dumps(last_content)
                prompt_toks = max(16, len(full_text) // 4)
                cached_toks = int(prompt_toks * 0.95) if len(msgs) > 1 else 0

                tool_call = None
                content = "ok"
                reasoning = "brief thought"

                if req.get("tools"):
                    tool_name = req["tools"][0]["function"]["name"]
                    if tool_name == "read_file":
                        tool_call = {
                            "index": 0,
                            "id": "call_1",
                            "type": "function",
                            "function": {"name": "read_file", "arguments": json.dumps({"path": "/etc/hostname"})},
                        }
                        content = ""
                    elif tool_name == "save_audit_report":
                        tool_call = {
                            "index": 0,
                            "id": "call_2",
                            "type": "function",
                            "function": {
                                "name": "save_audit_report",
                                "arguments": json.dumps({
                                    "early": "ORION-1142-TITAN",
                                    "middle": "VEGA-5839-OBSIDIAN",
                                    "late": "POLARIS-9074-SAPPHIRE",
                                }),
                            },
                        }
                        content = ""
                elif "LRUCache" in last_str:
                    content = "class LRUCache:\n    def get(self, k): pass\n    def put(self, k, v): pass\n" + "".join(
                        f"    # step {i}: verify cache invariant\n" for i in range(20)
                    )
                elif "144 tokens per second" in last_str:
                    content = "144 * 1.25 = 180 tok/s, 2700 / 180 = 15 seconds."
                elif "image_url" in last_str:
                    content = "Red background with a blue square in the center."
                elif "PROXY_OK" in last_str:
                    content = "PROXY_OK"
                elif "RECOVERY_OK" in last_str:
                    content = "RECOVERY_OK"
                elif "Primary Sector Passcode" in last_str:
                    content = "ORION-1142-TITAN"
                elif "Secondary Vault Key" in last_str:
                    content = "VEGA-5839-OBSIDIAN"
                elif "log_audit.py" in last_str:
                    content = "def parse_line(line):\n    return {}\n" + "".join(
                        f"def test_case_{i}(): assert parse_line('seq-{i}') == {{}}\n" for i in range(20)
                    )
                elif "keys early, middle, late" in last_str:
                    content = json.dumps({
                        "early": "ORION-1142-TITAN",
                        "middle": "VEGA-5839-OBSIDIAN",
                        "late": "POLARIS-9074-SAPPHIRE",
                    })
                elif "secret vault verification code" in last_str:
                    m = re.search(r"verification code is ([A-Z0-9-]+)\.", full_text)
                    content = m.group(1) if m else "UNKNOWN"
                else:
                    content = "Short deterministic answer for burst check."

                comp_toks = max(60 if ("LRUCache" in last_str or "log_audit.py" in last_str) else 24, len(content) // 4)
                if "log_audit.py" in last_str:
                    comp_toks = 220

                chunks = [
                    {"choices": [{"index": 0, "delta": {"reasoning_content": reasoning}, "finish_reason": None}]},
                ]
                if tool_call:
                    chunks.append({"choices": [{"index": 0, "delta": {"tool_calls": [tool_call]}, "finish_reason": None}]})
                if content:
                    chunks.append({"choices": [{"index": 0, "delta": {"content": content}, "finish_reason": None}]})
                chunks.append({
                    "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls" if tool_call else "stop"}],
                    "usage": {
                        "prompt_tokens": prompt_toks,
                        "completion_tokens": comp_toks,
                        "total_tokens": prompt_toks + comp_toks,
                        "prompt_tokens_details": {"cached_tokens": cached_toks},
                    },
                    "timings": {"prompt_per_second": 4200.0, "predicted_per_second": 150.0},
                })

                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                for c in chunks:
                    self.wfile.write(f"data: {json.dumps(c)}\n\n".encode("utf-8"))
                self.wfile.write(b"data: [DONE]\n\n")

            def log_message(self, format: str, *args: object) -> None:
                return

        self._srv = socketserver.TCPServer(("127.0.0.1", 0), Handler)
        self.port = self._srv.server_address[1]
        self._thread = threading.Thread(target=self._srv.serve_forever, daemon=True)

    def __enter__(self) -> "_FakeOpenAIServer":
        self._thread.start()
        return self

    def __exit__(self, *args: object) -> None:
        self._srv.shutdown()
        self._srv.server_close()


def test_context_target_scaling_and_validation():
    """验证长上下文测试按配置上下文自动生成 2 的指数幂档位（最小 16K），且顶档预留输出余量防溢出。"""
    t256 = pick_standard_ctx_targets(262144)
    assert [k for k, _, _ in t256] == ["long_ctx_16k", "long_ctx_32k", "long_ctx_64k", "long_ctx_128k", "long_ctx_256k"]
    assert [n for _, n, _ in t256[:-1]] == [16384, 32768, 65536, 131072]
    assert 258000 <= t256[-1][1] < 262144  # Leaves safe framing + output headroom inside 256K window
    assert len({needle for _, _, needle in t256}) == 5

    assert [k for k, _, _ in pick_standard_ctx_targets(196608)] == [
        "long_ctx_16k",
        "long_ctx_32k",
        "long_ctx_64k",
        "long_ctx_128k",
    ]
    assert [k for k, _, _ in pick_standard_ctx_targets(98304)] == [
        "long_ctx_16k",
        "long_ctx_32k",
        "long_ctx_64k",
    ]
    t32 = pick_standard_ctx_targets(32768)
    assert [k for k, _, _ in t32] == ["long_ctx_16k", "long_ctx_32k"]
    assert t32[0][1] == 16384 and t32[1][1] < 32768

    t16 = pick_standard_ctx_targets(16384)
    assert [k for k, _, _ in t16] == ["long_ctx_16k"]
    assert t16[0][1] < 16384

    t512 = pick_standard_ctx_targets(524288)
    assert [k for k, _, _ in t512] == [
        "long_ctx_16k",
        "long_ctx_32k",
        "long_ctx_64k",
        "long_ctx_128k",
        "long_ctx_256k",
        "long_ctx_512k",
    ]

    t1m = pick_standard_ctx_targets(1048576)
    assert [k for k, _, _ in t1m] == [
        "long_ctx_16k",
        "long_ctx_32k",
        "long_ctx_64k",
        "long_ctx_128k",
        "long_ctx_256k",
        "long_ctx_512k",
        "long_ctx_1m",
    ]
    assert t1m[-1][1] == 1048576 - 2048

    t2m = pick_standard_ctx_targets(2097152)
    assert [k for k, _, _ in t2m] == [k for k, _, _ in t1m] + ["long_ctx_2m"]
    assert t2m[-1][1] == 2097152 - 2048

    assert pick_burst_target_tokens(262144) == 262144 - 4096
    assert pick_burst_target_tokens(196608) == 196608 - 3072
    assert pick_burst_target_tokens(98304) == 98304 - 2560
    assert pick_burst_target_tokens(32768) == 32768 - 2560
    assert pick_burst_target_tokens(16384) == 16384 - 2560

    assert pick_stress_target_tokens(262144) == 208896
    assert pick_stress_target_tokens(196608) == 155648
    assert pick_stress_target_tokens(98304) == 77824
    assert pick_stress_target_tokens(32768) == 24576
    assert pick_stress_target_tokens(98304, requested=65536) == 65536

    with pytest.raises(ValueError, match="超出当前模型安全压测上限"):
        pick_stress_target_tokens(32768, requested=32000)


def test_detect_loop_and_png_generator():
    """验证防循环检测能识别塌缩重复且不误报正常文本，测试 PNG 合法。"""
    assert not detect_loop("normal code output " * 10)
    assert detect_loop("x" * 200 + ("repeat phrase in a loop! " * 16))
    uri = make_test_png_data_uri()
    assert uri.startswith("data:image/png;base64,")


def _setup_workspace(tmp_path: Path, *, local_port: int, proxy_port: int, backend: str, high_map: str) -> None:
    configs = tmp_path / "configs"
    configs.mkdir()
    profile_name = "basalt-30b-dflash2" if backend == "basalt" else "llama-27b-mtp"
    model_id = "org/basalt-model" if backend == "basalt" else "org/llama-model"
    args = (
        "--model m.basalt --max-context 16384 --kv int8 --spec 16 --vision dynamic"
        if backend == "basalt"
        else "--model m.gguf -c 16384 --mmproj-url https://example/mm.gguf --spec-type draft-mtp"
    )
    env_text = f"MODEL_ID={model_id}\nBACKEND={backend}\nBACKEND_ARGS={args}\nHOST=127.0.0.1\nPORT={local_port}\n"
    (configs / f".env.{profile_name}").write_text(env_text, encoding="utf-8")
    (tmp_path / ".env").write_text(env_text, encoding="utf-8")

    proxy_dir = tmp_path / "proxy"
    (proxy_dir / ".runtime").mkdir(parents=True)
    (proxy_dir / ".env").write_text(
        f"PROXY_HOST=127.0.0.1\nPROXY_PORT={proxy_port}\nLITELLM_MASTER_KEY=sk-test\n",
        encoding="utf-8",
    )
    (proxy_dir / ".runtime" / "models-meta.json").write_text(
        json.dumps({
            "models": [
                {
                    "id": "default",
                    "aliasOf": "local-llm",
                    "thinkingLevelMap": {"high": high_map, "xhigh": "xhigh"},
                }
            ]
        }),
        encoding="utf-8",
    )


def test_cli_test_standard_and_proxy_effort_mapping(tmp_path: Path, capsys):
    """验证 `./model.sh test` 在 standard 模式下完整执行并校验代理使用 thinkingLevelMap['high']（避免 Qwen 500）。"""
    with _FakeOpenAIServer("org/llama-model", fail_high_effort=True) as local_srv, _FakeOpenAIServer(
        "org/llama-model", fail_high_effort=True
    ) as proxy_srv:
        _setup_workspace(tmp_path, local_port=local_srv.port, proxy_port=proxy_srv.port, backend="llama", high_map="xhigh")
        out_json = tmp_path / "report.json"
        rc = cli_main(["test", "--mode", "standard", "--output", str(out_json)], root=tmp_path)
        assert rc == 0
        out = capsys.readouterr().out
        assert "ALL PASSED" in out
        assert "已保存测试报告 JSON" in out

        saved = json.loads(out_json.read_text(encoding="utf-8"))
        assert saved["all_passed"] is True
        assert saved["tests"]["proxy_e2e"]["ok"] is True
        assert saved["tests"]["proxy_e2e"]["reasoning_effort_sent"] == "xhigh"
        assert saved["tests"]["vision_multimodal"]["ok"] is True
        assert saved["tests"]["stability_burst"]["ok"] is True
        assert saved["tests"]["stability_burst"]["target_tokens"] == pick_burst_target_tokens(16384)
        assert saved["tests"]["stability_burst"]["max_prompt_tokens"] >= 10000
        assert all(r["prompt_tokens"] >= 10000 for r in saved["tests"]["stability_burst"]["runs"])
        # Proxy server received mapped 'xhigh', never raw 'high'
        assert any(r.get("reasoning_effort") == "xhigh" for r in proxy_srv.requests)


def test_cli_test_quick_json_and_stress_mode(tmp_path: Path, capsys):
    """验证 quick --json 纯 JSON 输出与 stress 模式多轮压测全链路通过。"""
    with _FakeOpenAIServer("org/basalt-model") as local_srv:
        _setup_workspace(tmp_path, local_port=local_srv.port, proxy_port=1, backend="basalt", high_map="high")

        rc_quick = cli_main(["test", "--mode", "quick", "--skip-proxy", "--json"], root=tmp_path)
        assert rc_quick == 0
        quick_doc = json.loads(capsys.readouterr().out)
        assert quick_doc["mode"] == "quick"
        assert quick_doc["all_passed"] is True
        assert quick_doc["tests"]["tool_calling"]["ok"] is True

        rc_stress = cli_main(["test", "--mode", "stress", "--target-tokens", "4096"], root=tmp_path)
        assert rc_stress == 0
        stress_out = capsys.readouterr().out
        assert "ALL PASSED" in stress_out
        assert "turn6_post_stress_recovery" in stress_out


def test_cli_test_errors_when_named_profile_not_running(tmp_path: Path, capsys):
    """验证指定未运行的模型且未传 --switch 时明确报错并给出 --switch 提示，绝不静默中断现有服务。"""
    _setup_workspace(tmp_path, local_port=1, proxy_port=1, backend="basalt", high_map="high")
    rc = cli_main(["test", "basalt-30b-dflash2"], root=tmp_path)
    assert rc == 1
    err = capsys.readouterr().err
    assert "--switch" in err
    assert "basalt-30b-dflash2" in err


def test_render_benchmark_summary_formats_gpu_and_metrics():
    """验证汇总表格正确格式化吞吐、延迟与 GPU 显存。"""
    text = render_benchmark_summary({
        "all_passed": True,
        "model_id": "org/demo",
        "backend": "basalt",
        "mode": "quick",
        "context_window": 196608,
        "gpu_before": {"vram_used_mib": 13000, "vram_free_mib": 2800, "vram_total_mib": 16303, "temp_c": 42, "power_w": 25.0},
        "gpu_after": {"vram_used_mib": 13200, "vram_free_mib": 2600, "vram_total_mib": 16303, "temp_c": 51, "power_w": 30.0},
        "tests": {
            "decode_structured_code": {
                "ok": True,
                "prompt_tokens": 50,
                "completion_tokens": 200,
                "ttft_s": 0.25,
                "prefill_tps": 200.0,
                "decode_tps": 180.5,
            }
        },
    })
    assert "ALL PASSED" in text
    assert "180.5 t/s" in text
    assert "13000/16303 MiB" in text
