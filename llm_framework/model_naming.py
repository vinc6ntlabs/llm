"""RFC-0001 model profile naming validation and generation (<backend>-<params>-<spec>[-<variant>])."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Iterable, Sequence

from llm_framework.backends.base import split_backend_args

ALLOWED_BACKENDS = ("llama", "vllm", "basalt", "muse", "transformers")
ALLOWED_SPECS = ("no", "mtp", "dflash", "dflash2", "eagle", "eagle3", "ngram", "draft", "dspark")

PROFILE_NAME_RE = re.compile(
    r"^(?P<backend>llama|vllm|basalt|muse|transformers)"
    r"-(?P<params>\d+(?:\.\d+)?[bm](?:a\d+(?:\.\d+)?[bm])?)"
    r"-(?P<spec>no|mtp|dflash2?|eagle3?|ngram|draft|dspark)"
    r"(?:-(?P<variant>[a-z0-9]+))?$"
)


@dataclass(frozen=True)
class ParsedProfileName:
    backend: str
    params: str
    spec: str
    variant: str | None = None


def parse_profile_name(name: str) -> ParsedProfileName:
    """Parse and validate a profile name against RFC-0001 syntax."""
    match = PROFILE_NAME_RE.match(name)
    if not match:
        raise ValueError(
            f"配置名 `{name}` 不符合 RFC-0001 规范 `<推理服务>-<参数量>-<推测解码>[-<变体>]`"
            "（例如 llama-9b-no、vllm-27b-mtp、basalt-30b-dflash2；详见 docs/spec/rfc-0001-model-naming.md）。"
        )
    return ParsedProfileName(
        backend=match.group("backend"),
        params=match.group("params"),
        spec=match.group("spec"),
        variant=match.group("variant"),
    )


def flag_value(tokens: Sequence[str], *names: str) -> str | None:
    """Return the value of the first matching CLI flag (--flag val or --flag=val)."""
    for idx, tok in enumerate(tokens):
        if tok in names and idx + 1 < len(tokens):
            return tokens[idx + 1]
        for name in names:
            prefix = f"{name}="
            if tok.startswith(prefix):
                return tok[len(prefix):]
    return None


def extract_context_window(backend_args: str) -> int | None:
    """Extract configured context length from BACKEND_ARGS, if explicitly set."""
    if not backend_args.strip():
        return None
    try:
        tokens = split_backend_args(backend_args)
    except Exception:
        return None
    raw = flag_value(tokens, "-c", "--ctx", "--ctx-size", "--max-model-len", "--max-context")
    return int(raw) if raw and raw.isdigit() else None


def detect_spec_from_args(backend: str, backend_args: str) -> set[str]:
    """Infer allowed RFC-0001 <spec> values from BACKEND and BACKEND_ARGS."""
    tokens = split_backend_args(backend_args) if backend_args.strip() else []
    low_backend = backend.strip().lower()

    if low_backend in ("basalt", "muse"):
        spec_val = flag_value(tokens, "--spec")
        if spec_val is not None:
            try:
                if int(spec_val) > 0:
                    return {"dflash2", "dflash", "draft"}
            except ValueError:
                pass
            return {"no"}
        return {"no"}

    if low_backend == "llama":
        spec_type = (flag_value(tokens, "--spec-type") or "").strip().lower()
        draft_model = flag_value(tokens, "--model-draft", "-md")
        if "mtp" in spec_type:
            return {"mtp"}
        if "dflash2" in spec_type:
            return {"dflash2", "dflash"}
        if "dflash" in spec_type:
            return {"dflash", "dflash2"}
        if "eagle3" in spec_type:
            return {"eagle3", "eagle"}
        if "eagle" in spec_type:
            return {"eagle", "eagle3"}
        if "ngram" in spec_type:
            return {"ngram"}
        if "dspark" in spec_type:
            return {"dspark"}
        if spec_type or draft_model:
            return {"draft"}
        return {"no"}

    if low_backend == "vllm":
        raw_cfg = flag_value(tokens, "--speculative-config")
        if raw_cfg:
            method = ""
            try:
                parsed = json.loads(raw_cfg)
                if isinstance(parsed, dict):
                    method = str(parsed.get("method") or "").strip().lower()
            except ValueError:
                method = raw_cfg.lower()
            if "mtp" in method:
                return {"mtp"}
            if "dflash2" in method:
                return {"dflash2", "dflash"}
            if "dflash" in method:
                return {"dflash", "dflash2"}
            if "eagle3" in method:
                return {"eagle3", "eagle"}
            if "eagle" in method:
                return {"eagle", "eagle3"}
            if "ngram" in method:
                return {"ngram"}
            if "dspark" in method:
                return {"dspark"}
            return {"draft"}
        return {"no"}

    return {"no"}


def validate_profile_name(name: str, backend: str, backend_args: str) -> ParsedProfileName:
    """Validate profile name syntax AND consistency with BACKEND and BACKEND_ARGS."""
    parsed = parse_profile_name(name)
    norm_backend = backend.strip().lower()
    if parsed.backend != norm_backend:
        raise ValueError(
            f"配置名 `{name}` 的推理服务前缀 `{parsed.backend}` 与 BACKEND={backend} 不一致（RFC-0001）。"
        )
    allowed_specs = detect_spec_from_args(norm_backend, backend_args)
    if parsed.spec not in allowed_specs:
        expected = "/".join(sorted(allowed_specs))
        raise ValueError(
            f"配置名 `{name}` 的推测解码段 `{parsed.spec}` 与 BACKEND_ARGS 不一致，应为 `{expected}`（RFC-0001）。"
        )
    return parsed


def normalize_params(raw: str | None) -> str:
    """Normalize a parameter count string (e.g. '30B', '35B-A3B', '0.5B') to RFC-0001 <params>."""
    if not raw:
        return "0b"
    text = raw.strip().lower().replace("_", "-")
    moe = re.search(r"(\d+(?:\.\d+)?)\s*([bm])\s*[-/]?\s*a(\d+(?:\.\d+)?)\s*([bm])", text)
    if moe:
        return f"{moe.group(1)}{moe.group(2)}a{moe.group(3)}{moe.group(4)}"
    dense = re.search(r"(\d+(?:\.\d+)?)\s*([bm])\b", text)
    if dense:
        return f"{dense.group(1)}{dense.group(2)}"
    return "0b"


def suggest_profile_name(
    backend: str,
    params: str,
    spec: str,
    *,
    existing_names: Iterable[str] = (),
    variant_hint: str | None = None,
) -> str:
    """Generate an RFC-0001 compliant profile name, adding a short variant suffix only on collision."""
    b = backend.strip().lower()
    if b not in ALLOWED_BACKENDS:
        raise ValueError(f"不支持的推理服务 `{backend}`，可选：{', '.join(ALLOWED_BACKENDS)}")
    p = normalize_params(params)
    s = spec.strip().lower()
    if s not in ALLOWED_SPECS:
        s = "no"

    base = f"{b}-{p}-{s}"
    existing = set(existing_names)
    if base not in existing:
        return base

    cleaned_hint = re.sub(r"[^a-z0-9]", "", (variant_hint or "").lower())[:16]
    if cleaned_hint and f"{base}-{cleaned_hint}" not in existing:
        return f"{base}-{cleaned_hint}"

    idx = 2
    while f"{base}-v{idx}" in existing:
        idx += 1
    return f"{base}-v{idx}"
