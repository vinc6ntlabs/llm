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


if __name__ == "__main__":
    unittest.main()
