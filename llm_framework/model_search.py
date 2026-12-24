"""Search Hugging Face Hub models and extract benchmarks, weight sizes, uncensored & spec-head metadata.

Standard-library only so `./model.sh search` works without activating heavy ML dependencies.
Never fabricates missing benchmark scores or metadata: unavailable values are reported explicitly.
"""

from __future__ import annotations

import concurrent.futures
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from typing import Callable, Sequence

from llm_framework.model_naming import normalize_params, suggest_profile_name

_USER_AGENT = "llm-execution-framework/1.0"
_README_MAX_BYTES = 65536
_GIB = 1024**3

# Benchmarks to look for in model cards / YAML frontmatter (display label, canonical patterns).
_BENCHMARK_PATTERNS: tuple[tuple[str, str], ...] = (
    ("GSM8K", r"gsm8k(?:[-_\s]*\d+)?"),
    ("HumanEval", r"humaneval\+?(?:[-_\s]*\d+)?"),
    ("MMLU-Pro", r"mmlu[-_\s]*pro"),
    ("MMLU", r"mmlu(?:[-_\s]*\d+)?"),
    ("GPQA", r"gpqa(?:[-_\s]*diamond)?(?:\s*\(\d+\))?"),
    ("BFCL", r"bfcl(?:[-_\s]*v?\d+)?(?:[-_\s]*\d+)?"),
    ("LiveCodeBench", r"livecodebench|lcb(?:[-_\s]*v?\d+)?"),
    ("AIME", r"aime(?:[-_\s]*202\d|2\d)?"),
    ("SWE-bench", r"swe[-_\s]*bench(?:[-_\s]*verified)?"),
    ("MATH", r"math[-_\s]*500"),
    ("IFEval", r"ifeval"),
    ("unboundBench", r"unboundbench(?:\s*v\d+)?(?:\s*\w+)?"),
)

_AUX_GGUF_RE = re.compile(
    r"((?:^|/)mtp[-_/]|mmproj|projector|vision|clip|draft|dflash|mtp[-_]?head|refusal|control[-_]?vec|cvec|imatrix|lora|adapter)",
    re.IGNORECASE,
)
_NEGATED_UNCENSORED_RE = re.compile(r"\b(?:not|non|never|no)\s+(?:an?\s+)?(?:uncensored|abliterated|obliterated)\b", re.IGNORECASE)
_UNCENSORED_RE = re.compile(
    r"\b(uncensored|unbound|abliterat(?:ed|ion)|obliterated|heretic|de-?censored)\b",
    re.IGNORECASE,
)
_REFUSAL_LOW_RE = re.compile(r"(?:harm\d+|refusal(?:\s+rate)?)[^\n|]{0,40}?\b([0-9](?:\.\d+)?)\s*%", re.IGNORECASE)

_SPEC_DFLASH2_RE = re.compile(r"\bdflash[-_\s]?2\b", re.IGNORECASE)
_SPEC_DFLASH_RE = re.compile(r"\bdflash\b", re.IGNORECASE)
_SPEC_MTP_RE = re.compile(r"(?:[-_.]mtp(?:\.|$)|\bmulti[-_\s]?token\s+prediction\b|\bmtp\b(?:\s+(?:head|draft|speculative|enabled|included|weights))?)", re.IGNORECASE)
_SPEC_EAGLE3_RE = re.compile(r"\beagle[-_\s]?3\b", re.IGNORECASE)
_SPEC_EAGLE_RE = re.compile(r"\beagle\b(?:\s+(?:head|draft|speculative))?", re.IGNORECASE)
_SPEC_DSPARK_RE = re.compile(r"\bdspark\b", re.IGNORECASE)


@dataclass(frozen=True)
class WeightFile:
    filename: str
    size_bytes: int


@dataclass(frozen=True)
class SearchResult:
    index: int
    repo_id: str
    backend: str
    params: str
    primary_file: str | None
    weight_bytes: int
    weight_files: tuple[WeightFile, ...]
    mmproj_file: str | None
    benchmarks: str
    uncensored: bool
    uncensored_note: str
    spec_code: str
    spec_note: str
    downloads: int
    likes: int
    suggested_profile: str
    url: str

    def to_dict(self) -> dict:
        data = asdict(self)
        data["weight_files"] = [asdict(w) for w in self.weight_files]
        return data

    @classmethod
    def from_dict(cls, data: dict) -> "SearchResult":
        files = tuple(
            WeightFile(filename=str(item["filename"]), size_bytes=int(item.get("size_bytes", 0)))
            for item in (data.get("weight_files") or [])
            if isinstance(item, dict) and item.get("filename")
        )
        return cls(
            index=int(data["index"]),
            repo_id=str(data["repo_id"]),
            backend=str(data["backend"]),
            params=str(data.get("params") or "0b"),
            primary_file=data.get("primary_file"),
            weight_bytes=int(data.get("weight_bytes", 0)),
            weight_files=files,
            mmproj_file=data.get("mmproj_file"),
            benchmarks=str(data.get("benchmarks") or "未标注"),
            uncensored=bool(data.get("uncensored", False)),
            uncensored_note=str(data.get("uncensored_note") or "否/未标注"),
            spec_code=str(data.get("spec_code") or "no"),
            spec_note=str(data.get("spec_note") or "无"),
            downloads=int(data.get("downloads", 0)),
            likes=int(data.get("likes", 0)),
            suggested_profile=str(data["suggested_profile"]),
            url=str(data.get("url") or ""),
        )


def _http_get(url: str, *, hf_token: str = "", timeout_s: float = 12.0, max_bytes: int | None = None) -> bytes:
    headers = {"User-Agent": _USER_AGENT}
    if hf_token.strip():
        headers["Authorization"] = f"Bearer {hf_token.strip()}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        return resp.read(max_bytes) if max_bytes is not None else resp.read()


def default_fetch_json(url: str, *, hf_token: str = "", timeout_s: float = 12.0) -> object:
    raw = _http_get(url, hf_token=hf_token, timeout_s=timeout_s)
    return json.loads(raw.decode("utf-8", errors="replace"))


def default_fetch_text(url: str, *, hf_token: str = "", timeout_s: float = 10.0) -> str:
    raw = _http_get(url, hf_token=hf_token, timeout_s=timeout_s, max_bytes=_README_MAX_BYTES)
    return raw.decode("utf-8", errors="replace")


def fmt_size(num: int) -> str:
    if num <= 0:
        return "未知"
    if num >= _GIB:
        return f"{num / _GIB:.2f} GiB"
    if num >= 1024**2:
        return f"{num / (1024**2):.1f} MiB"
    if num >= 1024:
        return f"{num / 1024:.1f} KiB"
    return f"{num} B"


def _sibling_size(sib: dict) -> int:
    size = sib.get("size")
    if isinstance(size, int) and size > 0:
        return size
    lfs = sib.get("lfs")
    if isinstance(lfs, dict) and isinstance(lfs.get("size"), int) and lfs["size"] > 0:
        return lfs["size"]
    return 0


def _pick_preferred_weight(files: list[WeightFile], backend: str) -> WeightFile:
    """Prefer a 16 GB GPU friendly quantization (e.g. 3.00bpw / Q4_K_M / IQ4_XS / IQ3_XXS / NVFP4)."""
    if len(files) == 1:
        return files[0]
    preferred_patterns = (
        (r"3\.00bpw", r"2\.50bpw", r"nvfp4")
        if backend == "basalt"
        else (r"nvfp4", r"iq4_xs", r"q4_k_m", r"iq3_xxs", r"iq3_s", r"q4_0")
    )
    for pat in preferred_patterns:
        matched = [f for f in files if re.search(pat, f.filename, re.IGNORECASE)]
        if matched:
            # Prefer a fit under 16 GiB if available.
            under_16 = [f for f in matched if 0 < f.size_bytes <= int(15.5 * _GIB)]
            pool = under_16 or matched
            return sorted(pool, key=lambda f: f.size_bytes or 10**18)[0]

    known = [f for f in files if f.size_bytes > 0]
    under_16 = [f for f in known if f.size_bytes <= int(15.5 * _GIB)]
    if under_16:
        return sorted(under_16, key=lambda f: f.size_bytes)[-1]
    if known:
        return sorted(known, key=lambda f: f.size_bytes)[0]
    return files[0]


def select_backend_and_weights(
    siblings: Sequence[dict], backend_filter: str = "all"
) -> tuple[str, str | None, int, tuple[WeightFile, ...], str | None] | None:
    """Determine (backend, primary_file, primary_or_total_bytes, weight_files, mmproj_file)."""
    basalt_files: list[WeightFile] = []
    muse_files: list[WeightFile] = []
    gguf_main: list[WeightFile] = []
    gguf_all: list[WeightFile] = []
    mmproj_files: list[WeightFile] = []
    safetensors_files: list[WeightFile] = []

    for sib in siblings:
        if not isinstance(sib, dict):
            continue
        name = str(sib.get("rfilename") or "")
        if not name:
            continue
        size = _sibling_size(sib)
        low = name.lower()
        if low.endswith(".basalt"):
            basalt_files.append(WeightFile(name, size))
        elif low.endswith(".muse"):
            muse_files.append(WeightFile(name, size))
        elif low.endswith(".gguf"):
            wf = WeightFile(name, size)
            gguf_all.append(wf)
            if "mmproj" in low:
                mmproj_files.append(wf)
            elif not _AUX_GGUF_RE.search(name):
                gguf_main.append(wf)
        elif low.endswith(".safetensors"):
            safetensors_files.append(WeightFile(name, size))

    candidates: list[tuple[str, str | None, int, tuple[WeightFile, ...], str | None]] = []
    if basalt_files:
        primary = _pick_preferred_weight(basalt_files, "basalt")
        candidates.append(("basalt", primary.filename, primary.size_bytes, tuple(basalt_files), None))
    if muse_files:
        primary = _pick_preferred_weight(muse_files, "muse")
        candidates.append(("muse", primary.filename, primary.size_bytes, tuple(muse_files), None))
    if gguf_main or (gguf_all and not mmproj_files):
        pool = gguf_main or gguf_all
        # Filter out tiny (<50 MiB) auxiliary GGUFs when real model weights (>200 MiB) are present.
        large = [f for f in pool if f.size_bytes >= 200 * 1024**2]
        if large:
            pool = [f for f in pool if f.size_bytes == 0 or f.size_bytes >= 50 * 1024**2] or large
        primary = _pick_preferred_weight(pool, "llama")
        mmproj = sorted(mmproj_files, key=lambda f: f.filename)[0].filename if mmproj_files else None
        candidates.append(("llama", primary.filename, primary.size_bytes, tuple(pool), mmproj))
    if safetensors_files:
        total_bytes = sum(f.size_bytes for f in safetensors_files)
        candidates.append(("vllm", None, total_bytes, tuple(safetensors_files), None))

    if not candidates:
        return None
    if backend_filter and backend_filter != "all":
        for item in candidates:
            if item[0] == backend_filter:
                return item
        return None
    return candidates[0]


def extract_params(repo_id: str, primary_file: str | None, tags: Sequence[str],
                   safetensors: dict | None, readme: str) -> str:
    """Extract normalized RFC-0001 parameter count (e.g. '30b', '27b', '35ba3b', or '0b' if unknown)."""
    # 1. Explicit text in repo_id / filename (preserves MoE like 35B-A3B).
    for src in (repo_id, primary_file or ""):
        norm = normalize_params(src)
        if norm != "0b":
            return norm

    # 2. Exact HF safetensors parameter total.
    if isinstance(safetensors, dict):
        total = safetensors.get("total")
        if isinstance(total, (int, float)) and total >= 1_000_000:
            if total >= 1_000_000_000:
                val = total / 1_000_000_000
                rounded = round(val)
                if abs(val - rounded) <= 0.15 and rounded >= 1:
                    return f"{int(rounded)}b"
                return f"{val:.1f}b"
            val_m = round(total / 1_000_000)
            return f"{int(val_m)}m"

    # 3. Tags and README header.
    for tag in tags:
        norm = normalize_params(str(tag))
        if norm != "0b":
            return norm
    head = readme[:2000]
    norm = normalize_params(head)
    if norm != "0b":
        return norm
    return "0b"


def _valid_score_token(val: float, is_percent: bool) -> bool:
    if is_percent:
        return 0.0 <= val <= 100.0
    return 1.0 <= val <= 100.0


def _strip_md(text: str) -> str:
    return re.sub(r"[*_`~]", "", text).strip()


def extract_benchmarks(card_data: dict | None, readme: str, primary_file: str | None = None) -> str:
    """Extract reported benchmark scores from HF cardData and README without fabricating values."""
    scores: dict[str, str] = {}

    # 1. Structured Hugging Face model-index metadata.
    if isinstance(card_data, dict):
        model_index = card_data.get("model-index")
        if isinstance(model_index, list):
            for entry in model_index:
                if not isinstance(entry, dict):
                    continue
                for res in entry.get("results") or []:
                    if not isinstance(res, dict):
                        continue
                    for metric in res.get("metrics") or []:
                        if not isinstance(metric, dict):
                            continue
                        m_name = str(metric.get("name") or metric.get("type") or "")
                        m_val = metric.get("value")
                        if not isinstance(m_val, (int, float)):
                            continue
                        for label, pat in _BENCHMARK_PATTERNS:
                            if label not in scores and re.search(pat, m_name, re.IGNORECASE):
                                suffix = "%" if 0 < m_val <= 100 else ""
                                scores[label] = f"{m_val:.1f}{suffix}" if isinstance(m_val, float) else f"{m_val}{suffix}"

    # 2. Markdown tables in README (both header-column and vertical Metric|Score layouts).
    if readme:
        lines = readme.splitlines()
        pack_stem = (primary_file or "").rsplit(".", 1)[0].lower()
        pack_hint = ""
        m_bpw = re.search(r"(stq[-_][\d.]+bpw[-_]attn[\d.]+|q\d+_k_[ms]|iq\d+_[a-z]+|nvfp4|fp8)", pack_stem)
        if m_bpw:
            pack_hint = m_bpw.group(1)

        idx = 0
        while idx < len(lines):
            line = lines[idx].strip()
            if line.startswith("|") and idx + 1 < len(lines) and re.match(r"^\|[\s:\-|]+\|$", lines[idx + 1].strip()):
                headers = [_strip_md(c) for c in line.strip("|").split("|")]
                rows: list[list[str]] = []
                j = idx + 2
                while j < len(lines) and lines[j].strip().startswith("|"):
                    rows.append([_strip_md(c) for c in lines[j].strip().strip("|").split("|")])
                    j += 1

                # Case A: Horizontal table (columns are benchmarks like GSM8K-100 | HumanEval-164 | MMLU | BFCL).
                col_map: dict[int, str] = {}
                for c_idx, hdr in enumerate(headers):
                    for label, pat in _BENCHMARK_PATTERNS:
                        if re.search(rf"\b(?:{pat})\b", hdr, re.IGNORECASE):
                            col_map[c_idx] = label
                            break
                if col_map and rows:
                    chosen_row = rows[0]
                    if pack_hint:
                        for row in rows:
                            if row and pack_hint in row[0].lower().replace(" ", "-"):
                                chosen_row = row
                                break
                    for c_idx, label in col_map.items():
                        if label in scores or c_idx >= len(chosen_row):
                            continue
                        cell = chosen_row[c_idx]
                        m_num = re.search(r"(?P<score>\d{1,3}(?:\.\d+)?)\s*(?P<pct>%?)", cell)
                        if m_num:
                            val = float(m_num.group("score"))
                            is_pct = bool(m_num.group("pct"))
                            if _valid_score_token(val, is_pct):
                                scores[label] = f"{m_num.group('score')}{m_num.group('pct')}"

                # Case B: Vertical table (row[0] is benchmark name, row[1] is model score).
                for row in rows:
                    if len(row) < 2:
                        continue
                    metric_col = row[0]
                    val_col = row[1]
                    for label, pat in _BENCHMARK_PATTERNS:
                        if label in scores:
                            continue
                        if re.search(rf"\b(?:{pat})\b", metric_col, re.IGNORECASE):
                            m_num = re.search(r"(?P<score>\d{1,3}(?:\.\d+)?)\s*(?P<pct>%?)", val_col)
                            if m_num:
                                val = float(m_num.group("score"))
                                is_pct = bool(m_num.group("pct"))
                                if _valid_score_token(val, is_pct):
                                    scores[label] = f"{m_num.group('score')}{m_num.group('pct')}"
                idx = j
                continue
            idx += 1

        # 3. Inline prose fallback (e.g. "GSM8K: 98.5%", "HumanEval 99.39%").
        plain = _strip_md(readme)
        for label, pat in _BENCHMARK_PATTERNS:
            if label in scores:
                continue
            m = re.search(rf"\b(?:{pat})\b\s*[:=]\s*(?P<score>\d{{1,3}}(?:\.\d+)?)\s*(?P<pct>%)", plain, re.IGNORECASE)
            if m and _valid_score_token(float(m.group("score")), True):
                scores[label] = f"{m.group('score')}%"

    if not scores:
        return "未标注"
    ordered = [f"{label} {scores[label]}" for label, _ in _BENCHMARK_PATTERNS if label in scores]
    return ", ".join(ordered[:5])


def _extract_refusal_pct(readme: str) -> str | None:
    m = _REFUSAL_LOW_RE.search(readme)
    if m:
        return f"{m.group(1)}%"
    lines = readme.splitlines()
    for idx, raw in enumerate(lines):
        line = raw.strip()
        if line.startswith("|") and idx + 2 < len(lines) and re.match(r"^\|[\s:\-|]+\|$", lines[idx + 1].strip()):
            headers = [_strip_md(c) for c in line.strip("|").split("|")]
            for c_idx, hdr in enumerate(headers):
                if re.search(r"(?:harm\d+|refusal)", hdr, re.IGNORECASE):
                    row = [_strip_md(c) for c in lines[idx + 2].strip().strip("|").split("|")]
                    if c_idx < len(row):
                        mc = re.search(r"\b([0-9](?:\.\d+)?)\s*%", row[c_idx])
                        if mc:
                            return f"{mc.group(1)}%"
    return None


def detect_uncensored(repo_id: str, tags: Sequence[str], readme: str) -> tuple[bool, str]:
    """Detect whether the model is explicitly uncensored / unbound / abliterated."""
    tag_set = {str(t).lower() for t in tags}
    for kw in ("uncensored", "unbound", "abliterated", "obliterated"):
        if kw in repo_id.lower() or kw in tag_set:
            ref = _extract_refusal_pct(readme)
            if ref:
                return True, f"是 ({kw}, 拒答 {ref})"
            return True, f"是 ({kw})"

    cleaned = _NEGATED_UNCENSORED_RE.sub("", readme[:8000])
    m = _UNCENSORED_RE.search(cleaned)
    if m:
        ref = _extract_refusal_pct(cleaned)
        extra = f", 拒答 {ref}" if ref else ""
        return True, f"是 ({m.group(1).lower()}{extra})"
    return False, "否/未标注"


def detect_spec_head(
    repo_id: str,
    primary_file: str | None,
    siblings: Sequence[dict],
    tags: Sequence[str],
    readme: str,
) -> tuple[str, str]:
    """Detect whether the model includes/supports a speculative draft head."""
    names_blob = " ".join([repo_id, primary_file or "", *(str(t) for t in tags)])
    sib_names = " ".join(str(s.get("rfilename") or "") for s in siblings if isinstance(s, dict))
    readme_head = readme[:12000]
    combined = f"{names_blob}\n{sib_names}\n{readme_head}"

    if _SPEC_DFLASH2_RE.search(combined):
        return "dflash2", "有 (DFlash-2)"
    if _SPEC_DFLASH_RE.search(combined):
        return "dflash", "有 (DFlash)"
    if _SPEC_MTP_RE.search(f"{names_blob}\n{sib_names}") or re.search(
        r"\b(multi[-_\s]?token\s+prediction|draft[-_]?mtp|mtp\s+(?:head|layers?|weights?|enabled|built[- ]?in))\b",
        readme_head,
        re.IGNORECASE,
    ):
        return "mtp", "有 (MTP)"
    if _SPEC_EAGLE3_RE.search(combined):
        return "eagle3", "有 (EAGLE-3)"
    if _SPEC_EAGLE_RE.search(f"{names_blob}\n{readme_head}"):
        return "eagle", "有 (EAGLE)"
    if _SPEC_DSPARK_RE.search(names_blob):
        return "dspark", "有 (DSpark)"
    return "no", "无"


def effective_spec_for_config(backend: str, spec_code: str) -> str:
    """Return the RFC-0001 <spec> code actually enabled by build_default_backend_args."""
    if backend in ("basalt", "muse") and spec_code in ("dflash2", "dflash"):
        return spec_code
    if backend == "llama" and spec_code == "mtp":
        return "mtp"
    return "no"


def build_default_backend_args(item: SearchResult, chosen_file: str | None = None) -> str:
    """Build sensible default BACKEND_ARGS matching the detected backend and speculative head."""
    weight = chosen_file or item.primary_file
    eff_spec = effective_spec_for_config(item.backend, item.spec_code)
    if item.backend == "basalt":
        parts = ["--model", weight] if weight else []
        parts += ["--max-running", "1", "--max-context", "196608", "--kv", "nvfp4"]
        parts += ["--spec", "16"] if eff_spec in ("dflash2", "dflash") else ["--spec", "0"]
        parts += ["--vision", "dynamic", "--media-cache", "--fit-max-tokens", "--vram-reserve-mib", "512"]
        return " ".join(parts)

    if item.backend == "muse":
        parts = ["--model", weight] if weight else []
        parts += ["--ctx", "262144"]
        parts += ["--spec", "15"] if eff_spec in ("dflash2", "dflash") else ["--spec", "0"]
        return " ".join(parts)

    if item.backend == "llama":
        parts = ["--model", weight] if weight else []
        parts += ["-ngl", "99", "-c", "65536", "-fa", "on", "--jinja"]
        if eff_spec == "mtp":
            parts += ["--spec-type", "draft-mtp", "--spec-draft-n-max", "3"]
        return " ".join(parts)

    # vllm / transformers
    return "--max-model-len 32768 --gpu-memory-utilization 0.90"


def search_models(
    query: str,
    *,
    limit: int = 8,
    backend_filter: str = "all",
    sort: str = "downloads",
    hf_endpoint: str = "",
    hf_token: str = "",
    existing_profiles: Sequence[str] = (),
    fetch_json: Callable[..., object] = default_fetch_json,
    fetch_text: Callable[..., str] = default_fetch_text,
) -> list[SearchResult]:
    """Search Hugging Face Hub and return enriched model candidates with RFC-0001 names."""
    q = query.strip()
    if not q:
        raise ValueError("请提供搜索关键词，例如 `./model.sh search \"muse glimmer 30b\"`。")

    base = (hf_endpoint.strip() or "https://huggingface.co").rstrip("/")
    api_sort = "likes" if sort == "likes" else "downloads"
    hf_query = q
    if backend_filter == "basalt" and "basalt" not in q.lower():
        hf_query = f"{q} basalt"
    elif backend_filter == "muse" and "muse" not in q.lower():
        hf_query = f"{q} muse"
    elif backend_filter == "llama" and "gguf" not in q.lower():
        hf_query = f"{q} gguf"
    fetch_count = max(limit * 4, 20)
    search_url = (
        f"{base}/api/models?search={urllib.parse.quote(hf_query)}"
        f"&sort={api_sort}&direction=-1&limit={fetch_count}&full=true"
    )
    raw_list = fetch_json(search_url, hf_token=hf_token, timeout_s=15.0)
    if not isinstance(raw_list, list):
        return []

    # Quick pre-filter to repos that actually expose compatible Linux/NVIDIA weight files.
    want_mlx = "mlx" in q.lower()
    shortlist: list[dict] = []
    for entry in raw_list:
        if not isinstance(entry, dict) or not entry.get("id"):
            continue
        repo_low = str(entry["id"]).lower()
        tags_low = {str(t).lower() for t in (entry.get("tags") or [])}
        if not want_mlx and ("-mlx" in repo_low or "mlx" in tags_low):
            continue
        siblings = entry.get("siblings") or []
        if siblings and select_backend_and_weights(siblings, backend_filter=backend_filter) is None:
            continue
        shortlist.append(entry)
        if len(shortlist) >= max(limit * 2, limit + 4):
            break

    def _enrich(entry: dict) -> dict | None:
        repo_id = str(entry["id"])
        quoted = urllib.parse.quote(repo_id, safe="/")
        detail = entry
        try:
            full = fetch_json(f"{base}/api/models/{quoted}?blobs=true", hf_token=hf_token, timeout_s=12.0)
            if isinstance(full, dict):
                detail = full
        except Exception:
            pass

        siblings = detail.get("siblings") or entry.get("siblings") or []
        picked = select_backend_and_weights(siblings, backend_filter=backend_filter)
        if picked is None:
            return None

        readme = ""
        try:
            readme = fetch_text(f"{base}/{quoted}/raw/main/README.md", hf_token=hf_token, timeout_s=10.0)
        except Exception:
            readme = ""

        return {"detail": detail, "picked": picked, "readme": readme}

    enriched: list[dict] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        for res in pool.map(_enrich, shortlist):
            if res is not None:
                enriched.append(res)

    if sort == "size":
        enriched.sort(key=lambda x: x["picked"][2] or 10**18)
    elif sort == "likes":
        enriched.sort(key=lambda x: int(x["detail"].get("likes") or 0), reverse=True)
    else:
        enriched.sort(key=lambda x: int(x["detail"].get("downloads") or 0), reverse=True)

    used_names = set(existing_profiles)
    results: list[SearchResult] = []
    for item in enriched[:limit]:
        detail = item["detail"]
        backend, primary_file, weight_bytes, weight_files, mmproj = item["picked"]
        readme = item["readme"]
        repo_id = str(detail["id"])
        tags = detail.get("tags") or []
        safetensors = detail.get("safetensors")
        card_data = detail.get("cardData")

        params = extract_params(repo_id, primary_file, tags, safetensors, readme)
        benchmarks = extract_benchmarks(card_data, readme, primary_file=primary_file)
        uncensored, uncensored_note = detect_uncensored(repo_id, tags, readme)
        spec_code, spec_note = detect_spec_head(repo_id, primary_file, detail.get("siblings") or [], tags, readme)

        owner_hint = repo_id.split("/", 1)[0] if "/" in repo_id else repo_id
        eff_spec = effective_spec_for_config(backend, spec_code)
        suggested = suggest_profile_name(
            backend, params, eff_spec, existing_names=used_names, variant_hint=owner_hint
        )
        used_names.add(suggested)

        results.append(
            SearchResult(
                index=len(results) + 1,
                repo_id=repo_id,
                backend=backend,
                params=params,
                primary_file=primary_file,
                weight_bytes=weight_bytes,
                weight_files=weight_files,
                mmproj_file=mmproj,
                benchmarks=benchmarks,
                uncensored=uncensored,
                uncensored_note=uncensored_note,
                spec_code=spec_code,
                spec_note=spec_note,
                downloads=int(detail.get("downloads") or 0),
                likes=int(detail.get("likes") or 0),
                suggested_profile=suggested,
                url=f"{base}/{repo_id}",
            )
        )
    return results


def render_search_results(results: Sequence[SearchResult], query: str) -> str:
    """Format search results into a readable summary with exact background download commands."""
    if not results:
        return f"[model] 未找到与 `{query}` 匹配的模型资源（可尝试更短关键词或 `--backend all`）。"

    lines: list[str] = [
        f"== 模型搜索结果（关键词：{query}，共 {len(results)} 条）==",
        "",
    ]
    for r in results:
        params_disp = r.params.upper() if r.params != "0b" else "未知"
        size_disp = fmt_size(r.weight_bytes)
        if r.primary_file and len(r.weight_files) > 1:
            known_sizes = [w.size_bytes for w in r.weight_files if w.size_bytes > 0]
            if known_sizes:
                size_range = f"{fmt_size(min(known_sizes))}–{fmt_size(max(known_sizes))}"
                weight_desc = f"{r.primary_file} ({size_disp}；同仓共 {len(r.weight_files)} 档，{size_range})"
            else:
                weight_desc = f"{r.primary_file} ({size_disp}；同仓共 {len(r.weight_files)} 档)"
        elif r.primary_file:
            weight_desc = f"{r.primary_file} ({size_disp})"
        else:
            weight_desc = f"safetensors 共 {len(r.weight_files)} 分片 ({size_disp})"

        lines.extend([
            f"[@{r.index}] {r.repo_id}  (↓{r.downloads}  ♥{r.likes})",
            f"  推理/参数/权重: {r.backend} | 参数量={params_disp} | 权重={weight_desc}",
            f"  智能测试得分  : {r.benchmarks}",
            f"  是否无审查    : {r.uncensored_note}",
            f"  随机猜测头    : {r.spec_note}",
            f"  RFC-0001 命名 : {r.suggested_profile}",
            f"  后台下载命令  : ./model.sh download @{r.index}",
        ])
        if r.primary_file and len(r.weight_files) > 1:
            other_examples = ", ".join(w.filename for w in r.weight_files[:4])
            lines.append(f"  指定其他权重  : ./model.sh download @{r.index} --file <文件名>  (如: {other_examples})")
        lines.append("")

    lines.append("提示：执行 `./model.sh download @<编号>` 会自动按 RFC-0001 生成 `configs/.env.<规范名>` 并在后台静默下载；")
    lines.append("      可用 `--as <backend>-<params>-<spec>` 指定自定义 RFC 名称，用 `./model.sh status` 查看进度。")
    return "\n".join(lines)
