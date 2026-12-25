"""Unit and regression tests for proxy/render_config.py."""

from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

PROXY_DIR = Path(__file__).resolve().parent.parent
if str(PROXY_DIR) not in sys.path:
    sys.path.insert(0, str(PROXY_DIR))

import render_config  # noqa: E402


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


class RenderConfigTests(unittest.TestCase):
    def _make_sandbox(self) -> tuple[Path, Path]:
        tmp = Path(tempfile.mkdtemp(prefix="llm-proxy-test-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        proxy_dir = tmp / "proxy"
        proxy_dir.mkdir()
        _write(
            proxy_dir / "config.yaml",
            yaml.safe_dump(
                {
                    "providers_dir": "providers",
                    "aliases": {
                        "default": "local-llm",
                        "opus": "gemini-4-neon",
                        "sonnet": "local-llm",
                        "haiku": "local-llm",
                    },
                    "fallback_order": ["local-llm", "gemini-4-neon"],
                    "litellm_settings": {"drop_params": True},
                    "general_settings": {"master_key": "os.environ/LITELLM_MASTER_KEY"},
                },
                sort_keys=False,
            ),
        )
        _write(
            proxy_dir / "providers" / "local.yaml",
            yaml.safe_dump(
                {
                    "models": [
                        {
                            "model_name": "local-llm",
                            "litellm_params": {
                                "model": "hosted_vllm/${LOCAL_LLM_MODEL}",
                                "api_base": "${LOCAL_LLM_BASE_URL}",
                                "api_key": "os.environ/LOCAL_LLM_API_KEY",
                            },
                            "meta": {
                                "display_name": "Local (${LOCAL_LLM_MODEL})",
                                "reasoning": True,
                                "input": ["text", "image"],
                                "context_window": "${LOCAL_LLM_CONTEXT_WINDOW}",
                                "max_tokens": "${LOCAL_LLM_MAX_TOKENS}",
                            },
                        }
                    ]
                },
                sort_keys=False,
            ),
        )
        _write(
            proxy_dir / "providers" / "gemini.yaml",
            yaml.safe_dump(
                {
                    "models": [
                        {
                            "model_name": "gemini-4-neon",
                            "litellm_params": {
                                "model": "gemini/gemini-2.5-pro",
                                "api_key": "os.environ/GEMINI_API_KEY",
                            },
                            "meta": {
                                "display_name": "Gemini Pro",
                                "reasoning": True,
                                "input": ["text", "image"],
                                "context_window": 1000000,
                                "max_tokens": 65536,
                            },
                        }
                    ]
                },
                sort_keys=False,
            ),
        )
        # Example templates must never be auto-loaded.
        _write(
            proxy_dir / "providers" / "openai.yaml.example",
            "models:\n  - model_name: should-not-load\n    litellm_params:\n      model: openai/gpt-4o\n",
        )
        return tmp, proxy_dir

    def test_auto_derives_local_llm_and_falls_back_missing_cloud_key(self) -> None:
        root, proxy_dir = self._make_sandbox()
        secret_master = "sk-local-super-secret-master-key"
        _write(
            root / ".env",
            "\n".join(
                [
                    "MODEL_ID=ISTA-DASLab/Qwen3.8-27B-GSQ-RCO-GGUF",
                    "BACKEND=llama",
                    "PORT=8123",
                    'BACKEND_ARGS="-c 98304 -b 1024 --flash-attn on"',
                ]
            )
            + "\n",
        )
        _write(
            proxy_dir / ".env",
            f"LITELLM_MASTER_KEY={secret_master}\nGEMINI_API_KEY=PASTE_YOUR_GEMINI_API_KEY_HERE\n",
        )

        res = render_config.render(proxy_dir, environ={}, write_files=True)
        runtime = res["runtime_litellm"]
        meta = res["metadata"]

        self.assertEqual(len(runtime["model_list"]), 1)
        local = runtime["model_list"][0]
        self.assertEqual(local["model_name"], "local-llm")
        self.assertEqual(local["litellm_params"]["model"], "hosted_vllm/ISTA-DASLab/Qwen3.8-27B-GSQ-RCO-GGUF")
        self.assertEqual(local["litellm_params"]["api_base"], "http://127.0.0.1:8123/v1")
        self.assertEqual(local["model_info"]["max_input_tokens"], 98304)
        self.assertEqual(local["model_info"]["max_output_tokens"], 98304)

        # opus must visibly fall back to local-llm with explicit reason.
        opus_note = next(a for a in meta["aliases"] if a["alias"] == "opus")
        self.assertTrue(opus_note["fallback"])
        self.assertEqual(opus_note["effective"], "local-llm")
        self.assertIn("GEMINI_API_KEY", opus_note["reason"])
        self.assertEqual(runtime["router_settings"]["model_group_alias"]["opus"], "local-llm")

        # Secrets must never leak into generated files; .runtime/litellm.yaml stays 0600.
        litellm_yaml = proxy_dir / ".runtime" / "litellm.yaml"
        meta_json = proxy_dir / ".runtime" / "models-meta.json"
        self.assertNotIn(secret_master, litellm_yaml.read_text(encoding="utf-8"))
        self.assertNotIn(secret_master, meta_json.read_text(encoding="utf-8"))
        self.assertEqual(stat.S_IMODE(litellm_yaml.stat().st_mode), 0o600)

        # *.yaml.example must not be loaded or even listed in skipped.
        skipped_names = {s["model_name"] for s in meta["skipped"]}
        self.assertIn("gemini-4-neon", skipped_names)
        self.assertNotIn("should-not-load", skipped_names)

    def test_enables_cloud_and_custom_provider_without_exposing_api_keys(self) -> None:
        root, proxy_dir = self._make_sandbox()
        _write(root / ".env", "MODEL_ID=org/root-model\nPORT=8000\n")
        _write(
            proxy_dir / ".env",
            "\n".join(
                [
                    "LITELLM_MASTER_KEY=sk-local-test",
                    "LOCAL_LLM_MODEL=org/override-model",
                    "LOCAL_LLM_BASE_URL=http://127.0.0.1:9000/v1",
                    "GEMINI_API_KEY=AIza-real-secret-key",
                    "DEEPSEEK_API_KEY=sk-ds-real-secret-key",
                ]
            )
            + "\n",
        )
        _write(
            proxy_dir / "providers" / "deepseek.yaml",
            yaml.safe_dump(
                {
                    "models": [
                        {
                            "model_name": "deepseek-chat",
                            "litellm_params": {
                                "model": "deepseek/deepseek-chat",
                                "api_key": "os.environ/DEEPSEEK_API_KEY",
                            },
                            "meta": {
                                "display_name": "DeepSeek Chat",
                                "reasoning": False,
                                "context_window": 128000,
                                "max_tokens": 8192,
                            },
                        }
                    ]
                },
                sort_keys=False,
            ),
        )

        res = render_config.render(proxy_dir, environ={}, write_files=True)
        enabled_ids = {m["model_name"] for m in res["runtime_litellm"]["model_list"]}
        self.assertEqual(enabled_ids, {"local-llm", "gemini-4-neon", "deepseek-chat"})

        # proxy/.env override wins over root .env.
        local = next(m for m in res["runtime_litellm"]["model_list"] if m["model_name"] == "local-llm")
        self.assertEqual(local["litellm_params"]["model"], "hosted_vllm/org/override-model")
        self.assertEqual(local["litellm_params"]["api_base"], "http://127.0.0.1:9000/v1")

        # opus points directly to gemini-4-neon without fallback.
        opus_note = next(a for a in res["metadata"]["aliases"] if a["alias"] == "opus")
        self.assertFalse(opus_note["fallback"])
        self.assertEqual(opus_note["effective"], "gemini-4-neon")

        # Cloud API keys stay as os.environ/... references, never literal keys.
        litellm_text = (proxy_dir / ".runtime" / "litellm.yaml").read_text(encoding="utf-8")
        meta_text = (proxy_dir / ".runtime" / "models-meta.json").read_text(encoding="utf-8")
        for secret in ("AIza-real-secret-key", "sk-ds-real-secret-key"):
            self.assertNotIn(secret, litellm_text)
            self.assertNotIn(secret, meta_text)

    def test_zero_usable_models_returns_exit_78(self) -> None:
        _, proxy_dir = self._make_sandbox()
        _write(proxy_dir / ".env", "LITELLM_MASTER_KEY=sk-local-test\n")

        old_env = os.environ.copy()
        try:
            for key in ("LOCAL_LLM_MODEL", "GEMINI_API_KEY"):
                os.environ.pop(key, None)
            rc = render_config.main(["--proxy-dir", str(proxy_dir), "render", "--quiet"])
        finally:
            os.environ.clear()
            os.environ.update(old_env)
        self.assertEqual(rc, 78)

    def test_switch_updates_aliases_and_rejects_unknown_model(self) -> None:
        root, proxy_dir = self._make_sandbox()
        _write(root / ".env", "MODEL_ID=org/local-model\nPORT=8000\n")
        _write(
            proxy_dir / ".env",
            "LITELLM_MASTER_KEY=sk-local-test\nGEMINI_API_KEY=AIza-real-key\n",
        )

        res = render_config.update_aliases(
            proxy_dir, {"default": "gemini-4-neon", "sonnet": "gemini-4-neon"}, environ={}
        )
        aliases = res["runtime_litellm"]["router_settings"]["model_group_alias"]
        self.assertEqual(aliases["default"], "gemini-4-neon")
        self.assertEqual(aliases["sonnet"], "gemini-4-neon")
        self.assertEqual(aliases["haiku"], "local-llm")

        # Unknown model fails loudly without mutating config.yaml.
        before = (proxy_dir / "config.yaml").read_text(encoding="utf-8")
        with self.assertRaises(ValueError):
            render_config.update_aliases(proxy_dir, {"default": "non-existent-llm"}, environ={})
        self.assertEqual((proxy_dir / "config.yaml").read_text(encoding="utf-8"), before)

        # Rendered models-meta.json reflects updated alias target metadata.
        meta_doc = json.loads((proxy_dir / ".runtime" / "models-meta.json").read_text(encoding="utf-8"))
        default_entry = next(m for m in meta_doc["models"] if m["id"] == "default")
        self.assertEqual(default_entry["aliasOf"], "gemini-4-neon")
        self.assertEqual(default_entry["contextWindow"], 1000000)

    def test_auto_derives_muse_ctx_flag_from_root_env(self) -> None:
        root, proxy_dir = self._make_sandbox()
        # Use local.yaml template with "${LOCAL_LLM_INPUT}" and extra_body to test muse adaptation.
        _write(
            proxy_dir / "providers" / "local.yaml",
            yaml.safe_dump(
                {
                    "models": [
                        {
                            "model_name": "local-llm",
                            "litellm_params": {
                                "model": "hosted_vllm/${LOCAL_LLM_MODEL}",
                                "api_base": "${LOCAL_LLM_BASE_URL}",
                                "api_key": "os.environ/LOCAL_LLM_API_KEY",
                                "extra_body": {
                                    "chat_template_kwargs": {"preserve_thinking": False},
                                    "top_k": 20,
                                    "repeat_penalty": 1.0,
                                },
                            },
                            "meta": {
                                "display_name": "Local (${LOCAL_LLM_MODEL})",
                                "reasoning": True,
                                "input": "${LOCAL_LLM_INPUT}",
                                "context_window": "${LOCAL_LLM_CONTEXT_WINDOW}",
                                "max_tokens": "${LOCAL_LLM_MAX_TOKENS}",
                                "thinking_level_map": {
                                    "off": "none",
                                    "medium": "medium",
                                    "high": "xhigh",
                                    "xhigh": "xhigh",
                                },
                            },
                        }
                    ]
                },
                sort_keys=False,
            ),
        )
        _write(
            root / ".env",
            "\n".join(
                [
                    "MODEL_ID=stort0/Muse-Glimmer-1.5-30B-Muse",
                    "BACKEND=muse",
                    "PORT=8000",
                    "BACKEND_ARGS=--model Muse-Glimmer-1.5-30B.muse --ctx 262144 --spec 15",
                ]
            )
            + "\n",
        )
        _write(proxy_dir / ".env", "LITELLM_MASTER_KEY=sk-local-test\n")
        res = render_config.render(proxy_dir, environ={}, write_files=False)
        local = res["runtime_litellm"]["model_list"][0]
        self.assertEqual(local["litellm_params"]["model"], "hosted_vllm/stort0/Muse-Glimmer-1.5-30B-Muse")
        self.assertEqual(local["model_info"]["max_input_tokens"], 262144)
        self.assertFalse(local["model_info"]["supports_vision"])
        self.assertNotIn("chat_template_kwargs", local["litellm_params"].get("extra_body", {}))
        self.assertNotIn("repeat_penalty", local["litellm_params"].get("extra_body", {}))
        local_meta = next(m for m in res["metadata"]["models"] if m["id"] == "local-llm")
        self.assertEqual(local_meta["input"], ["text"])
        self.assertEqual(local_meta["samplingParams"], {"temperature": 0})

    def test_auto_derives_basalt_max_context_and_keeps_vision(self) -> None:
        root, proxy_dir = self._make_sandbox()
        _write(
            proxy_dir / "providers" / "local.yaml",
            yaml.safe_dump(
                {
                    "models": [
                        {
                            "model_name": "local-llm",
                            "litellm_params": {
                                "model": "hosted_vllm/${LOCAL_LLM_MODEL}",
                                "api_base": "${LOCAL_LLM_BASE_URL}",
                                "api_key": "os.environ/LOCAL_LLM_API_KEY",
                                "extra_body": {
                                    "chat_template_kwargs": {"preserve_thinking": False},
                                    "top_k": 20,
                                    "repeat_penalty": 1.0,
                                },
                            },
                            "meta": {
                                "display_name": "Local (${LOCAL_LLM_MODEL})",
                                "reasoning": True,
                                "input": "${LOCAL_LLM_INPUT}",
                                "context_window": "${LOCAL_LLM_CONTEXT_WINDOW}",
                                "max_tokens": "${LOCAL_LLM_MAX_TOKENS}",
                                "thinking_level_map": {
                                    "off": "none",
                                    "medium": "medium",
                                    "high": "xhigh",
                                    "xhigh": "xhigh",
                                },
                            },
                        }
                    ]
                },
                sort_keys=False,
            ),
        )
        _write(
            root / ".env",
            "\n".join(
                [
                    "MODEL_ID=nokeepai/Muse-Glimmer-1.5-30B-Unbound-Basalt",
                    "BACKEND=basalt",
                    "PORT=8000",
                    "BACKEND_ARGS=--model Muse-Glimmer-1.5-30B-Unbound-STQ-3.00bpw-Attn3.50.basalt --max-context 327680 --kv nvfp4 --spec 16 --vision dynamic",
                ]
            )
            + "\n",
        )
        _write(proxy_dir / ".env", "LITELLM_MASTER_KEY=sk-local-test\n")
        res = render_config.render(proxy_dir, environ={}, write_files=False)
        local = res["runtime_litellm"]["model_list"][0]
        self.assertEqual(local["model_info"]["max_input_tokens"], 327680)
        self.assertEqual(local["model_info"]["max_output_tokens"], 262144)
        self.assertTrue(local["model_info"]["supports_vision"])
        self.assertNotIn("chat_template_kwargs", local["litellm_params"].get("extra_body", {}))
        self.assertNotIn("repeat_penalty", local["litellm_params"].get("extra_body", {}))
        self.assertNotIn("top_k", local["litellm_params"].get("extra_body", {}))
        local_meta = next(m for m in res["metadata"]["models"] if m["id"] == "local-llm")
        self.assertEqual(local_meta["input"], ["text", "image"])
        self.assertEqual(local_meta["contextWindow"], 327680)
        self.assertEqual(local_meta["maxTokens"], 262144)
        self.assertEqual(local_meta["thinkingLevelMap"]["high"], "xhigh")
        self.assertEqual(local_meta["thinkingLevelMap"]["xhigh"], "xhigh")
        self.assertNotIn("samplingParams", local_meta)

    def test_repo_config_loads_without_errors(self) -> None:
        res_llama = render_config.render(
            PROXY_DIR,
            environ={
                "LOCAL_LLM_MODEL": "demo/model",
                "LOCAL_LLM_BACKEND": "llama",
                "LITELLM_MASTER_KEY": "sk-local-demo",
                "GEMINI_API_KEY": "AIza-demo-key",
            },
            write_files=False,
        )
        self.assertGreaterEqual(res_llama["metadata"]["enabledCount"], 1)
        aliases = res_llama["runtime_litellm"]["router_settings"]["model_group_alias"]
        for required in ("default", "opus", "sonnet", "haiku"):
            self.assertIn(required, aliases)
        llama_meta = next(m for m in res_llama["metadata"]["models"] if m["id"] == "local-llm")
        # Qwen3.8 Jinja template accepts xhigh/medium/low (rejects "high"): Pi high maps to medium
        # to curb xhigh over-deliberation/budget cutoffs, while xhigh stays available on demand.
        self.assertEqual(llama_meta["thinkingLevelMap"]["high"], "medium")
        self.assertEqual(llama_meta["thinkingLevelMap"]["xhigh"], "xhigh")
        llama_entry = next(
            m for m in res_llama["runtime_litellm"]["model_list"] if m["model_name"] == "local-llm"
        )
        # Never inject top-level reasoning_effort into litellm_params: LiteLLM's Anthropic adapter
        # turns it into "high", which Qwen3.8's Jinja template rejects with HTTP 500.
        self.assertNotIn("reasoning_effort", llama_entry["litellm_params"])
        self.assertIs(
            llama_entry["litellm_params"]["extra_body"]["chat_template_kwargs"]["enable_thinking"],
            True,
        )
        for gem_name in ("gemini-4-neon", "gemini-helium"):
            gem_entry = next(
                m for m in res_llama["runtime_litellm"]["model_list"] if m["model_name"] == gem_name
            )
            self.assertNotIn("reasoning_effort", gem_entry["litellm_params"])
            self.assertEqual(gem_entry["litellm_params"]["thinking"], {"type": "enabled"})

        res_basalt = render_config.render(
            PROXY_DIR,
            environ={"LOCAL_LLM_MODEL": "demo/model", "LOCAL_LLM_BACKEND": "basalt", "LITELLM_MASTER_KEY": "sk-local-demo"},
            write_files=False,
        )
        basalt_meta = next(m for m in res_basalt["metadata"]["models"] if m["id"] == "local-llm")
        # Muse-Glimmer Option A: Pi default high maps to xhigh (512) matching --reasoning-effort xhigh.
        self.assertEqual(basalt_meta["thinkingLevelMap"]["high"], "xhigh")
        self.assertEqual(basalt_meta["thinkingLevelMap"]["xhigh"], "xhigh")
        basalt_entry = next(
            m for m in res_basalt["runtime_litellm"]["model_list"] if m["model_name"] == "local-llm"
        )
        self.assertNotIn("reasoning_effort", basalt_entry["litellm_params"])
        self.assertEqual(
            basalt_entry["litellm_params"]["extra_body"],
            {"chat_template_kwargs": {"enable_thinking": True}},
        )


if __name__ == "__main__":
    unittest.main()
