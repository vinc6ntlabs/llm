#!/usr/bin/env python3
"""Render unified LiteLLM runtime config and Pi metadata from proxy/config.yaml + providers/*.yaml.

Keeps secrets out of generated runtime files: cloud API keys stay as `os.environ/<VAR>`
references in `.runtime/litellm.yaml`, and `.runtime/models-meta.json` holds only non-secret
routing and capability metadata.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import re
import shlex
import sys
import tempfile
from pathlib import Path
from typing import Any

import yaml

_ENV_TEMPLATE_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
_PLACEHOLDER_PREFIX = "PASTE_"
_DEFAULT_CTX = 131072
_DEFAULT_MAX_TOKENS = 16384


def parse_env_file(path: Path) -> dict[str, str]:
    """Parse a simple KEY=VALUE .env file without executing shell commands."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        if key:
            values[key] = val
    return values


def _extract_context_from_args(backend_args: str) -> int | None:
    if not backend_args.strip():
        return None
    try:
        tokens = shlex.split(backend_args)
    except ValueError:
        return None
    flags = ("-c", "--ctx", "--ctx-size", "--max-model-len", "--max-context")
    for idx, tok in enumerate(tokens):
        if tok in flags and idx + 1 < len(tokens):
            if tokens[idx + 1].isdigit():
                return int(tokens[idx + 1])
        for flag in flags:
            prefix = f"{flag}="
            if tok.startswith(prefix) and tok[len(prefix):].isdigit():
                return int(tok[len(prefix):])
    return None


def is_usable_value(value: str | None) -> bool:
    if value is None:
        return False
    stripped = value.strip()
    return bool(stripped) and not stripped.startswith(_PLACEHOLDER_PREFIX)


def build_effective_env(proxy_dir: Path, environ: dict[str, str] | None = None,
                        root_env_path: Path | None = None) -> dict[str, str]:
    """Combine proxy/.env, process env, and auto-derived LOCAL_LLM_* defaults from repo root .env."""
    env = parse_env_file(proxy_dir / ".env")
    if environ is not None:
        for k, v in environ.items():
            if k not in env or not env[k]:
                env[k] = v

    env.setdefault("PROXY_HOST", "127.0.0.1")
    env.setdefault("PROXY_PORT", "4000")
    if not env.get("LOCAL_LLM_API_KEY"):
        env["LOCAL_LLM_API_KEY"] = "none"

    root_env_file = root_env_path if root_env_path is not None else proxy_dir.parent / ".env"
    root_env = parse_env_file(root_env_file)

    if not is_usable_value(env.get("LOCAL_LLM_MODEL")) and is_usable_value(root_env.get("MODEL_ID")):
        env["LOCAL_LLM_MODEL"] = root_env["MODEL_ID"].strip()

    if not is_usable_value(env.get("LOCAL_LLM_BASE_URL")):
        port = root_env.get("PORT", "").strip() or "8000"
        env["LOCAL_LLM_BASE_URL"] = f"http://127.0.0.1:{port}/v1"

    if not is_usable_value(env.get("LOCAL_LLM_CONTEXT_WINDOW")):
        ctx = _extract_context_from_args(root_env.get("BACKEND_ARGS", ""))
        env["LOCAL_LLM_CONTEXT_WINDOW"] = str(ctx or _DEFAULT_CTX)

    root_backend = root_env.get("BACKEND", "").strip().lower()
    if root_backend:
        env.setdefault("LOCAL_LLM_BACKEND", root_backend)

    if not is_usable_value(env.get("LOCAL_LLM_MAX_TOKENS")):
        try:
            ctx_int = int(env["LOCAL_LLM_CONTEXT_WINDOW"])
        except ValueError:
            ctx_int = _DEFAULT_CTX
        # Basalt (--fit-max-tokens) and llama.cpp both clamp generation safely to remaining context,
        # so allow single-turn output up to min(ctx, 256K); keep 64K cap for other backends.
        max_cap = 262144 if env.get("LOCAL_LLM_BACKEND") in ("basalt", "llama") else 65536
        env["LOCAL_LLM_MAX_TOKENS"] = str(min(ctx_int, max_cap))

    if not is_usable_value(env.get("LOCAL_LLM_INPUT")):
        # stort0/muse --serve rejects image_url parts on /v1/chat/completions.
        env["LOCAL_LLM_INPUT"] = "text" if env.get("LOCAL_LLM_BACKEND") == "muse" else "text,image"

    return env


def _expand_templates(value: Any, env: dict[str, str], missing: list[str]) -> Any:
    if isinstance(value, dict):
        return {k: _expand_templates(v, env, missing) for k, v in value.items()}
    if isinstance(value, list):
        return [_expand_templates(item, env, missing) for item in value]
    if not isinstance(value, str):
        return value

    exact = _ENV_TEMPLATE_RE.fullmatch(value)
    if exact:
        var = exact.group(1)
        resolved = env.get(var, "")
        if not is_usable_value(resolved):
            missing.append(var)
            return value
        if resolved.isdigit():
            return int(resolved)
        return resolved

    def _replace(match: re.Match[str]) -> str:
        var = match.group(1)
        resolved = env.get(var, "")
        if not is_usable_value(resolved):
            missing.append(var)
            return match.group(0)
        return resolved

    return _ENV_TEMPLATE_RE.sub(_replace, value)


def _check_os_environ_refs(value: Any, env: dict[str, str], missing: list[str]) -> None:
    if isinstance(value, dict):
        for v in value.values():
            _check_os_environ_refs(v, env, missing)
    elif isinstance(value, list):
        for item in value:
            _check_os_environ_refs(item, env, missing)
    elif isinstance(value, str) and value.startswith("os.environ/"):
        var = value.split("/", 1)[1].strip()
        if not is_usable_value(env.get(var)):
            missing.append(var)


def _load_yaml(path: Path) -> dict[str, Any]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: 顶层必须是 YAML 映射对象")
    return raw


def _collect_raw_models(proxy_dir: Path, config: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """Return ordered [(source_label, model_entry)] from providers/*.yaml and config.yaml model_list."""
    by_name: dict[str, tuple[str, dict[str, Any]]] = {}
    order: list[str] = []

    providers_rel = config.get("providers_dir", "providers")
    if providers_rel:
        providers_dir = (proxy_dir / str(providers_rel)).resolve()
        if providers_dir.is_dir():
            for path in sorted(providers_dir.glob("*.yaml")):
                doc = _load_yaml(path)
                entries = doc.get("models") or doc.get("model_list") or []
                if not isinstance(entries, list):
                    raise ValueError(f"{path}: models 必须是列表")
                for entry in entries:
                    if not isinstance(entry, dict) or not entry.get("model_name"):
                        raise ValueError(f"{path}: 每个模型必须包含 model_name")
                    name = str(entry["model_name"])
                    if name not in by_name:
                        order.append(name)
                    by_name[name] = (path.name, entry)

    inline = config.get("model_list") or []
    if not isinstance(inline, list):
        raise ValueError("config.yaml: model_list 必须是列表")
    for entry in inline:
        if not isinstance(entry, dict) or not entry.get("model_name"):
            raise ValueError("config.yaml: model_list 中每个模型必须包含 model_name")
        name = str(entry["model_name"])
        if name not in by_name:
            order.append(name)
        by_name[name] = ("config.yaml", entry)

    return [by_name[name] for name in order]


def _normalize_meta(model_name: str, raw_meta: dict[str, Any], *,
                    alias_of: str | None = None) -> dict[str, Any]:
    display_name = str(raw_meta.get("display_name") or model_name)
    ctx = int(raw_meta.get("context_window") or _DEFAULT_CTX)
    max_tok = int(raw_meta.get("max_tokens") or min(ctx, _DEFAULT_MAX_TOKENS))
    reasoning = bool(raw_meta.get("reasoning", False))
    inputs = raw_meta.get("input") or ["text"]
    if isinstance(inputs, str):
        inputs = [part.strip() for part in inputs.split(",") if part.strip()] or ["text"]
    elif not isinstance(inputs, list):
        inputs = ["text"]
    entry: dict[str, Any] = {
        "id": model_name,
        "name": display_name,
        "reasoning": reasoning,
        "input": [str(x) for x in inputs],
        "contextWindow": ctx,
        "maxTokens": max_tok,
    }
    if alias_of is not None:
        entry["aliasOf"] = alias_of
    if isinstance(raw_meta.get("thinking_level_map"), dict):
        entry["thinkingLevelMap"] = raw_meta["thinking_level_map"]
    if isinstance(raw_meta.get("compat"), dict):
        entry["compat"] = raw_meta["compat"]
    if isinstance(raw_meta.get("sampling_params"), dict):
        entry["samplingParams"] = raw_meta["sampling_params"]
    return entry


def _atomic_write(path: Path, text: str, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.tmp.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def render(proxy_dir: Path, environ: dict[str, str] | None = None,
           root_env_path: Path | None = None, *, write_files: bool = True) -> dict[str, Any]:
    """Merge config.yaml + providers/*.yaml, validate availability, and write runtime artifacts."""
    proxy_dir = Path(proxy_dir).resolve()
    config_path = proxy_dir / "config.yaml"
    config = _load_yaml(config_path)
    env = build_effective_env(proxy_dir, environ=environ, root_env_path=root_env_path)

    raw_models = _collect_raw_models(proxy_dir, config)
    enabled_litellm: list[dict[str, Any]] = []
    enabled_meta: dict[str, dict[str, Any]] = {}
    enabled_sources: dict[str, str] = {}
    skipped: list[dict[str, Any]] = []

    for source, entry in raw_models:
        model_name = str(entry["model_name"])
        raw_params = copy.deepcopy(entry.get("litellm_params") or {})
        raw_meta = copy.deepcopy(entry.get("meta") or {})

        missing: list[str] = []
        expanded_params = _expand_templates(raw_params, env, missing)
        _check_os_environ_refs(expanded_params, env, missing)
        expanded_meta = _expand_templates(raw_meta, env, missing)

        if missing:
            skipped.append({
                "model_name": model_name,
                "source": source,
                "missing": sorted(set(missing)),
            })
            continue

        meta_norm = _normalize_meta(model_name, expanded_meta)
        # Adapt local-llm sampling/extra_body cleanly for muse and basalt backends.
        if model_name == "local-llm" and env.get("LOCAL_LLM_BACKEND") in ("muse", "basalt"):
            extra = expanded_params.get("extra_body")
            if isinstance(extra, dict):
                if env.get("LOCAL_LLM_BACKEND") == "basalt":
                    ctk = extra.get("chat_template_kwargs")
                    if isinstance(ctk, dict):
                        ctk.pop("preserve_thinking", None)
                        if not ctk:
                            extra.pop("chat_template_kwargs", None)
                    else:
                        extra.pop("chat_template_kwargs", None)
                else:
                    extra.pop("chat_template_kwargs", None)
                extra.pop("repeat_penalty", None)
                extra.pop("top_k", None)
                if not extra:
                    expanded_params.pop("extra_body", None)
            if env.get("LOCAL_LLM_BACKEND") == "basalt":
                # Keep Muse-Glimmer (basalt) aligned with --reasoning-effort xhigh (512 default).
                tlm = dict(meta_norm.get("thinkingLevelMap") or {})
                if tlm.get("high") == "medium":
                    tlm["high"] = "xhigh"
                    meta_norm["thinkingLevelMap"] = tlm
            if env.get("LOCAL_LLM_BACKEND") == "muse":
                # stort0/muse enables DFlash-2 speculative decoding only when temperature == 0 (greedy).
                sp = dict(meta_norm.get("samplingParams") or {})
                sp.setdefault("temperature", 0)
                meta_norm["samplingParams"] = sp
        litellm_entry: dict[str, Any] = {
            "model_name": model_name,
            "litellm_params": expanded_params,
            "model_info": {
                "max_input_tokens": meta_norm["contextWindow"],
                "max_output_tokens": meta_norm["maxTokens"],
                "supports_vision": "image" in meta_norm["input"],
                "supports_reasoning": meta_norm["reasoning"],
            },
        }
        enabled_litellm.append(litellm_entry)
        enabled_meta[model_name] = meta_norm
        enabled_sources[model_name] = source

    skipped_map = {item["model_name"]: item for item in skipped}
    configured_aliases = dict(config.get("aliases") or {})
    legacy_aliases = (config.get("router_settings") or {}).get("model_group_alias") or {}
    for k, v in legacy_aliases.items():
        configured_aliases.setdefault(str(k), str(v))

    fallback_order = [str(x) for x in (config.get("fallback_order") or [])]
    fallback_target: str | None = None
    for candidate in fallback_order:
        if candidate in enabled_meta:
            fallback_target = candidate
            break
    if fallback_target is None and enabled_meta:
        fallback_target = next(iter(enabled_meta))

    resolved_aliases: dict[str, str] = {}
    alias_notes: list[dict[str, Any]] = []

    for alias_name, target in configured_aliases.items():
        alias_name = str(alias_name)
        target = str(target)
        if alias_name in enabled_meta:
            continue
        if target in enabled_meta:
            resolved_aliases[alias_name] = target
            alias_notes.append({
                "alias": alias_name,
                "configured": target,
                "effective": target,
                "fallback": False,
                "reason": "",
            })
        elif fallback_target is not None:
            miss = skipped_map.get(target, {}).get("missing")
            reason = (f"缺少环境变量 {', '.join(miss)}" if miss
                      else f"目标模型 {target} 未定义")
            resolved_aliases[alias_name] = fallback_target
            alias_notes.append({
                "alias": alias_name,
                "configured": target,
                "effective": fallback_target,
                "fallback": True,
                "reason": reason,
            })

    # Ensure `default` alias always exists when at least one model is enabled.
    if enabled_meta and "default" not in enabled_meta and "default" not in resolved_aliases:
        assert fallback_target is not None
        resolved_aliases["default"] = fallback_target
        alias_notes.append({
            "alias": "default",
            "configured": fallback_target,
            "effective": fallback_target,
            "fallback": False,
            "reason": "",
        })

    router_settings = copy.deepcopy(config.get("router_settings") or {})
    if resolved_aliases:
        router_settings["model_group_alias"] = resolved_aliases
    else:
        router_settings.pop("model_group_alias", None)

    litellm_settings = copy.deepcopy(config.get("litellm_settings") or {"drop_params": True})
    general_settings = copy.deepcopy(
        config.get("general_settings") or {"master_key": "os.environ/LITELLM_MASTER_KEY"}
    )

    runtime_litellm: dict[str, Any] = {
        "model_list": enabled_litellm,
        "litellm_settings": litellm_settings,
        "general_settings": general_settings,
    }
    if router_settings:
        runtime_litellm["router_settings"] = router_settings

    # Build Pi-ready model metadata: aliases first (default/opus/sonnet/haiku), then physical models.
    pi_models: list[dict[str, Any]] = []
    alias_priority = ["default", "opus", "sonnet", "haiku"]
    ordered_aliases = [a for a in alias_priority if a in resolved_aliases] + [
        a for a in resolved_aliases if a not in alias_priority
    ]
    for alias_name in ordered_aliases:
        target = resolved_aliases[alias_name]
        base = copy.deepcopy(enabled_meta[target])
        base["id"] = alias_name
        base["name"] = f"{alias_name} -> {base['name']}"
        base["aliasOf"] = target
        pi_models.append(base)
    for model_name, meta in enabled_meta.items():
        pi_models.append(copy.deepcopy(meta))

    host = env.get("PROXY_HOST", "127.0.0.1")
    port = env.get("PROXY_PORT", "4000")
    metadata = {
        "baseUrl": f"http://{host}:{port}/v1",
        "enabledCount": len(enabled_litellm),
        "aliases": alias_notes,
        "models": pi_models,
        "sources": enabled_sources,
        "skipped": skipped,
    }

    if write_files:
        runtime_dir = proxy_dir / ".runtime"
        yaml_text = (
            "# Auto-generated by proxy/render_config.py — do not edit manually.\n"
            + yaml.safe_dump(runtime_litellm, sort_keys=False, allow_unicode=True)
        )
        _atomic_write(runtime_dir / "litellm.yaml", yaml_text, mode=0o600)
        _atomic_write(
            runtime_dir / "models-meta.json",
            json.dumps(metadata, indent=2, ensure_ascii=False) + "\n",
            mode=0o644,
        )

    return {
        "runtime_litellm": runtime_litellm,
        "metadata": metadata,
        "env": env,
    }


def update_aliases(proxy_dir: Path, updates: dict[str, str],
                   environ: dict[str, str] | None = None,
                   root_env_path: Path | None = None) -> dict[str, Any]:
    """Update aliases in proxy/config.yaml and re-render runtime artifacts."""
    proxy_dir = Path(proxy_dir).resolve()
    config_path = proxy_dir / "config.yaml"
    config = _load_yaml(config_path)

    raw_models = _collect_raw_models(proxy_dir, config)
    known_names = {str(entry["model_name"]) for _, entry in raw_models}
    unknown = sorted({target for target in updates.values() if target not in known_names})
    if unknown:
        avail = ", ".join(sorted(known_names)) or "(无)"
        raise ValueError(f"未知目标模型: {', '.join(unknown)}；已配置的模型: {avail}")

    aliases = dict(config.get("aliases") or {})
    aliases.update(updates)
    config["aliases"] = aliases

    text = yaml.safe_dump(config, sort_keys=False, allow_unicode=True)
    _atomic_write(config_path, text, mode=0o644)
    return render(proxy_dir, environ=environ, root_env_path=root_env_path, write_files=True)


def _print_summary(metadata: dict[str, Any]) -> None:
    print("== 逻辑别名路由 ==")
    for item in metadata["aliases"]:
        if item["fallback"]:
            print(
                f"  {item['alias']:<8} -> {item['effective']} "
                f"(配置目标 {item['configured']} 未就绪：{item['reason']}，已自动回退)"
            )
        else:
            print(f"  {item['alias']:<8} -> {item['effective']}")
    print("== 已启用模型 ==")
    physical = [m for m in metadata["models"] if "aliasOf" not in m]
    if not physical:
        print("  (无可用模型)")
    for m in physical:
        src = metadata["sources"].get(m["id"], "")
        print(f"  - {m['id']} ({m['name']}, ctx={m['contextWindow']}, 来源={src})")
    if metadata["skipped"]:
        print("== 未启用模型（缺少配置项，已跳过） ==")
        for item in metadata["skipped"]:
            miss = ", ".join(item["missing"])
            print(f"  - {item['model_name']} (来源={item['source']}, 缺少: {miss})")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render and manage unified LLM proxy config.")
    parser.add_argument("--proxy-dir", default=str(Path(__file__).resolve().parent))
    sub = parser.add_subparsers(dest="cmd")

    p_render = sub.add_parser("render", help="Render .runtime/litellm.yaml and models-meta.json")
    p_render.add_argument("--quiet", action="store_true")

    sub.add_parser("summary", help="Print current routing summary without rewriting config.yaml")

    p_switch = sub.add_parser("switch", help="Switch logical aliases in config.yaml and re-render")
    p_switch.add_argument("default_model", nargs="?", help="Set default alias target")
    p_switch.add_argument("--all", dest="all_model", help="Set default/opus/sonnet/haiku to MODEL")
    p_switch.add_argument("--default", dest="alias_default")
    p_switch.add_argument("--opus", dest="alias_opus")
    p_switch.add_argument("--sonnet", dest="alias_sonnet")
    p_switch.add_argument("--haiku", dest="alias_haiku")
    p_switch.add_argument("--set", action="append", default=[], metavar="ALIAS=MODEL")

    args = parser.parse_args(argv)
    proxy_dir = Path(args.proxy_dir).resolve()
    cmd = args.cmd or "render"

    try:
        if cmd == "switch":
            updates: dict[str, str] = {}
            if args.all_model:
                for key in ("default", "opus", "sonnet", "haiku"):
                    updates[key] = args.all_model
            if args.default_model:
                updates["default"] = args.default_model
            for key, attr in (
                ("default", args.alias_default),
                ("opus", args.alias_opus),
                ("sonnet", args.alias_sonnet),
                ("haiku", args.alias_haiku),
            ):
                if attr:
                    updates[key] = attr
            for item in args.set:
                if "=" not in item:
                    raise ValueError(f"--set 参数格式应为 ALIAS=MODEL，收到: {item}")
                k, v = item.split("=", 1)
                updates[k.strip()] = v.strip()
            if not updates:
                res = render(proxy_dir, environ=dict(os.environ), write_files=True)
                _print_summary(res["metadata"])
                return 0
            res = update_aliases(proxy_dir, updates, environ=dict(os.environ))
            _print_summary(res["metadata"])
            return 0 if res["metadata"]["enabledCount"] > 0 else 78

        res = render(proxy_dir, environ=dict(os.environ), write_files=True)
        meta = res["metadata"]
        if cmd == "summary" or not getattr(args, "quiet", False):
            _print_summary(meta)
        if meta["enabledCount"] == 0:
            print(
                f"[proxy] 没有任何可用模型：请配置本地根目录 .env 或在 {proxy_dir}/.env 填入至少一个云端 API Key。",
                file=sys.stderr,
            )
            return 78
        return 0
    except Exception as exc:
        print(f"[proxy] 配置处理失败: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
