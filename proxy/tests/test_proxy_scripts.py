#!/usr/bin/env python3
"""Regression tests for proxy/_common.sh, proxy/start.sh, and proxy/switch.sh."""

from __future__ import annotations

import http.server
import os
import socketserver
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

PROXY_DIR = Path(__file__).resolve().parent.parent


class _DelayedHealthHandler(http.server.BaseHTTPRequestHandler):
    ready_after = 2
    calls = 0

    def do_GET(self) -> None:  # noqa: N802
        type(self).calls += 1
        if self.path == "/health/liveliness" and type(self).calls >= type(self).ready_after:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'"I\'m alive!"')
        else:
            self.send_response(503)
            self.end_headers()

    def log_message(self, format: str, *args: object) -> None:
        return


class ProxyScriptsTests(unittest.TestCase):
    def test_shell_scripts_syntax_valid(self) -> None:
        for name in ("_common.sh", "start.sh", "switch.sh", "status.sh"):
            res = subprocess.run(
                ["bash", "-n", str(PROXY_DIR / name)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, f"{name}: {res.stderr}")

    def test_wait_ready_succeeds_when_health_becomes_ready_within_timeout(self) -> None:
        class Handler(_DelayedHealthHandler):
            ready_after = 2
            calls = 0

        with socketserver.TCPServer(("127.0.0.1", 0), Handler) as srv:
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                with tempfile.TemporaryDirectory() as tmp:
                    fake_bin = Path(tmp) / "bin"
                    fake_bin.mkdir()
                    systemctl = fake_bin / "systemctl"
                    systemctl.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
                    systemctl.chmod(0o755)

                    env = {
                        **os.environ,
                        "PATH": f"{fake_bin}:{os.environ['PATH']}",
                    }
                    cmd = (
                        f'source "{PROXY_DIR}/_common.sh"; '
                        f'PROXY_HOST=127.0.0.1; PROXY_PORT={port}; '
                        f'wait_ready 10'
                    )
                    res = subprocess.run(
                        ["bash", "-c", cmd],
                        env=env,
                        capture_output=True,
                        text=True,
                        timeout=15,
                    )
                    self.assertEqual(res.returncode, 0, res.stderr)
                    self.assertGreaterEqual(Handler.calls, 2)
            finally:
                srv.shutdown()

    def test_wait_ready_fails_fast_when_service_stops(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_bin = Path(tmp) / "bin"
            fake_bin.mkdir()
            systemctl = fake_bin / "systemctl"
            systemctl.write_text("#!/usr/bin/env bash\nexit 3\n", encoding="utf-8")
            systemctl.chmod(0o755)

            env = {
                **os.environ,
                "PATH": f"{fake_bin}:{os.environ['PATH']}",
            }
            # Port 1 will refuse connection immediately; inactive service must cause immediate exit.
            cmd = (
                f'source "{PROXY_DIR}/_common.sh"; '
                f'PROXY_HOST=127.0.0.1; PROXY_PORT=1; '
                f'wait_ready 60'
            )
            res = subprocess.run(
                ["bash", "-c", cmd],
                env=env,
                capture_output=True,
                text=True,
                timeout=10,
            )
            self.assertNotEqual(res.returncode, 0)

    def test_start_and_switch_use_high_load_timeout_and_offline_litellm_flags(self) -> None:
        start_text = (PROXY_DIR / "start.sh").read_text(encoding="utf-8")
        switch_text = (PROXY_DIR / "switch.sh").read_text(encoding="utf-8")
        common_text = (PROXY_DIR / "_common.sh").read_text(encoding="utf-8")

        self.assertIn("LITELLM_LOCAL_MODEL_COST_MAP", start_text)
        self.assertIn("DO_NOT_TRACK", start_text)
        self.assertIn("PROXY_READY_TIMEOUT:-120", start_text)
        self.assertIn("PROXY_READY_TIMEOUT:-120", switch_text)
        self.assertIn("PROXY_READY_TIMEOUT:-120", common_text)
        self.assertNotIn("wait_ready 30", start_text)
        self.assertNotIn("wait_ready 30", switch_text)
        self.assertIn("$PROXY_DIR/status.sh --logs", switch_text)
        self.assertIn("sync_claude_settings", switch_text)
        self.assertIn("sync_pi_settings", switch_text)
        self.assertNotIn('[ ! -f "$PI_EXT_FILE" ]', switch_text)

    def test_sync_pi_settings_copies_thinking_level_map_without_backup_spam(self) -> None:
        import json, stat

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            models_cfg = tmp_path / "models.json"
            meta_file = tmp_path / "models-meta.json"
            ext_tpl = tmp_path / "missing-ext.js"
            ext_dst = tmp_path / "dst-ext.js"
            models_cfg.write_text(
                json.dumps({"providers": {"llama-cpp": {"baseUrl": "http://127.0.0.1:8000/v1", "models": []}}}),
                encoding="utf-8",
            )
            meta_file.write_text(
                json.dumps({
                    "models": [
                        {
                            "id": "default",
                            "name": "default -> Local",
                            "reasoning": True,
                            "input": ["text", "image"],
                            "contextWindow": 131072,
                            "maxTokens": 131072,
                            "thinkingLevelMap": {"high": "medium", "xhigh": "xhigh"},
                        }
                    ]
                }),
                encoding="utf-8",
            )
            cmd = (
                f'source "{PROXY_DIR}/_common.sh"; '
                f'PI_MODELS="{models_cfg}"; RUNTIME_META="{meta_file}"; '
                f'PI_EXT_TEMPLATE="{ext_tpl}"; PI_EXT_FILE="{ext_dst}"; '
                f'sync_pi_settings "http://127.0.0.1:4000" "sk-test"'
            )
            # First bind creates 1 backup and copies thinkingLevelMap while keeping llama-cpp intact.
            subprocess.run(["bash", "-c", cmd], check=True, capture_output=True, text=True)
            doc = json.loads(models_cfg.read_text(encoding="utf-8"))
            self.assertIn("llama-cpp", doc["providers"])
            default_entry = doc["providers"]["proxy"]["models"][0]
            self.assertEqual(default_entry["thinkingLevelMap"], {"high": "medium", "xhigh": "xhigh"})
            self.assertEqual(default_entry["contextWindow"], 131072)
            self.assertEqual(stat.S_IMODE(models_cfg.stat().st_mode), 0o600)
            self.assertEqual(len(list(tmp_path.glob("models.json.bak.*"))), 1)

            # Subsequent switch updates thinkingLevelMap without spawning extra .bak files.
            meta_file.write_text(
                json.dumps({
                    "models": [
                        {
                            "id": "default",
                            "name": "default -> Basalt",
                            "reasoning": True,
                            "input": ["text", "image"],
                            "contextWindow": 262144,
                            "maxTokens": 262144,
                            "thinkingLevelMap": {"high": "xhigh", "xhigh": "xhigh"},
                        }
                    ]
                }),
                encoding="utf-8",
            )
            subprocess.run(["bash", "-c", cmd], check=True, capture_output=True, text=True)
            doc2 = json.loads(models_cfg.read_text(encoding="utf-8"))
            self.assertEqual(doc2["providers"]["proxy"]["models"][0]["thinkingLevelMap"]["high"], "xhigh")
            self.assertEqual(doc2["providers"]["proxy"]["models"][0]["contextWindow"], 262144)
            self.assertEqual(len(list(tmp_path.glob("models.json.bak.*"))), 1)

    def test_sync_claude_settings_tracks_context_window_and_local_slot_limit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            claude_cfg = tmp_path / "settings.json"
            meta_file = tmp_path / "models-meta.json"
            claude_cfg.write_text(
                '{"theme": "auto", "hooks": {"Stop": [{"type": "command"}]}, "env": {"CUSTOM_FLAG": "keep"}}\n',
                encoding="utf-8",
            )
            meta_file.write_text(
                '{"models": [{"id": "default", "aliasOf": "local-llm", "contextWindow": 262144, "maxTokens": 262144}]}\n',
                encoding="utf-8",
            )

            # 1. --if-bound must NOT touch an unbound settings.json.
            cmd_if_bound = (
                f'source "{PROXY_DIR}/_common.sh"; '
                f'CLAUDE_SETTINGS="{claude_cfg}"; RUNTIME_META="{meta_file}"; '
                f'sync_claude_settings "http://127.0.0.1:4000" "sk-test" --if-bound'
            )
            subprocess.run(["bash", "-c", cmd_if_bound], check=True, capture_output=True, text=True)
            self.assertNotIn("ANTHROPIC_BASE_URL", claude_cfg.read_text(encoding="utf-8"))

            # 2. First explicit bind backs up original, writes 256K + local optimizations, preserves theme/hooks/CUSTOM_FLAG.
            cmd_bind = (
                f'source "{PROXY_DIR}/_common.sh"; '
                f'CLAUDE_SETTINGS="{claude_cfg}"; RUNTIME_META="{meta_file}"; '
                f'sync_claude_settings "http://127.0.0.1:4000" "sk-test"'
            )
            subprocess.run(["bash", "-c", cmd_bind], check=True, capture_output=True, text=True)
            import json, stat

            doc = json.loads(claude_cfg.read_text(encoding="utf-8"))
            self.assertEqual(doc["theme"], "auto")
            self.assertIn("Stop", doc["hooks"])
            self.assertEqual(doc["env"]["CUSTOM_FLAG"], "keep")
            self.assertEqual(doc["env"]["CLAUDE_CODE_MAX_CONTEXT_TOKENS"], "262144")
            self.assertEqual(doc["env"]["CLAUDE_CODE_MAX_OUTPUT_TOKENS"], "262144")
            self.assertEqual(doc["env"]["CLAUDE_AUTOCOMPACT_PCT_OVERRIDE"], "80")
            self.assertEqual(doc["env"]["API_TIMEOUT_MS"], "600000")
            self.assertEqual(doc["env"]["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"], "1")
            self.assertEqual(doc["env"]["CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS"], "1")
            self.assertEqual(doc["env"]["CLAUDE_CODE_EFFORT_LEVEL"], "high")
            self.assertEqual(doc["env"]["CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS"], "1")
            self.assertEqual(stat.S_IMODE(claude_cfg.stat().st_mode), 0o600)
            baks_after_bind = list(tmp_path.glob("settings.json.bak.*"))
            self.assertEqual(len(baks_after_bind), 1)

            # 3. Switching to 128K local model updates window via --if-bound without spawning extra .bak files.
            meta_file.write_text(
                '{"models": [{"id": "default", "aliasOf": "local-llm", "contextWindow": 131072, "maxTokens": 131072}]}\n',
                encoding="utf-8",
            )
            subprocess.run(["bash", "-c", cmd_if_bound], check=True, capture_output=True, text=True)
            doc2 = json.loads(claude_cfg.read_text(encoding="utf-8"))
            self.assertEqual(doc2["env"]["CLAUDE_CODE_MAX_CONTEXT_TOKENS"], "131072")
            self.assertEqual(doc2["env"]["CLAUDE_CODE_MAX_OUTPUT_TOKENS"], "131072")
            self.assertEqual(doc2["env"]["CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS"], "1")
            self.assertEqual(len(list(tmp_path.glob("settings.json.bak.*"))), 1)

            # 4. Switching default to cloud removes the single-slot subagent cap.
            meta_file.write_text(
                '{"models": [{"id": "default", "aliasOf": "gemini-helium", "contextWindow": 1048576, "maxTokens": 65536}]}\n',
                encoding="utf-8",
            )
            subprocess.run(["bash", "-c", cmd_if_bound], check=True, capture_output=True, text=True)
            doc3 = json.loads(claude_cfg.read_text(encoding="utf-8"))
            self.assertEqual(doc3["env"]["CLAUDE_CODE_MAX_CONTEXT_TOKENS"], "1048576")
            self.assertEqual(doc3["env"]["CLAUDE_CODE_MAX_OUTPUT_TOKENS"], "65536")
            self.assertNotIn("CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS", doc3["env"])


if __name__ == "__main__":
    unittest.main()
