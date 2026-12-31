#!/usr/bin/env bash
PROXY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="$PROXY_DIR/.env"
CONFIG_FILE="$PROXY_DIR/config.yaml"
REQUIREMENTS_FILE="$PROXY_DIR/requirements.txt"
RUNTIME_DIR="$PROXY_DIR/.runtime"
RUNTIME_CONFIG="$RUNTIME_DIR/litellm.yaml"
RUNTIME_META="$RUNTIME_DIR/models-meta.json"
VENV_DIR="$PROXY_DIR/venv"
SERVICE_NAME="llm-proxy.service"
LEGACY_SERVICE_NAME="claude-gemini-proxy.service"
SERVICE_FILE="$HOME/.config/systemd/user/$SERVICE_NAME"
LEGACY_SERVICE_FILE="$HOME/.config/systemd/user/$LEGACY_SERVICE_NAME"
CLAUDE_SETTINGS="$HOME/.claude/settings.json"
PI_MODELS="$HOME/.pi/agent/models.json"
PI_EXT_TEMPLATE="$PROXY_DIR/pi-extension/llm-proxy.js"
PI_EXT_FILE="$HOME/.pi/agent/extensions/llm-proxy.js"

ensure_local_no_proxy() {
  local entry
  for entry in 127.0.0.1 ::1 localhost; do
    case ",${no_proxy:-}," in
      *,"$entry",*) ;;
      *) no_proxy="${no_proxy:+$no_proxy,}$entry" ;;
    esac
    case ",${NO_PROXY:-}," in
      *,"$entry",*) ;;
      *) NO_PROXY="${NO_PROXY:+$NO_PROXY,}$entry" ;;
    esac
  done
  export no_proxy NO_PROXY
}

load_env() {
  if [ -f "$ENV_FILE" ]; then
    set -a
    # shellcheck disable=SC1090
    source "$ENV_FILE"
    set +a
  fi
  PROXY_HOST="${PROXY_HOST:-127.0.0.1}"
  PROXY_PORT="${PROXY_PORT:-4000}"
  BASE_URL="http://${PROXY_HOST}:${PROXY_PORT}"
  ensure_local_no_proxy
}

render_runtime_config() {
  local py="${VENV_DIR}/bin/python"
  [ -x "$py" ] || py="python3"
  "$py" "$PROXY_DIR/render_config.py" --proxy-dir "$PROXY_DIR" render "$@"
}

wait_ready() {
  local timeout="${1:-${PROXY_READY_TIMEOUT:-120}}"
  local url="http://${PROXY_HOST}:${PROXY_PORT}/health/liveliness"
  local deadline=$((SECONDS + timeout))
  local started=$SECONDS
  local noticed=0
  while [ "$SECONDS" -lt "$deadline" ]; do
    if curl --noproxy '*' -fsS --max-time 2 "$url" >/dev/null 2>&1; then
      return 0
    fi
    if ! systemctl --user is-active --quiet "$SERVICE_NAME" 2>/dev/null; then
      return 1
    fi
    if [ "$noticed" -eq 0 ] && [ $((SECONDS - started)) -ge 15 ]; then
      echo "[proxy] 仍在等待代理就绪（已等待 $((SECONDS - started))s / 上限 ${timeout}s，高负载下 LiteLLM 加载较慢属正常）..." >&2
      noticed=1
    fi
    sleep 1
  done
  curl --noproxy '*' -fsS --max-time 2 "$url" >/dev/null 2>&1
}

set_env_kv() {
  local key="$1"
  local val="$2"
  python3 - "$ENV_FILE" "$key" "$val" <<'PY'
import os, sys, tempfile
env_path, key, val = sys.argv[1], sys.argv[2], sys.argv[3]
lines = []
if os.path.exists(env_path):
    with open(env_path, "r", encoding="utf-8") as f:
        lines = f.read().splitlines()
out = []
found = False
prefix = f"{key}="
for line in lines:
    if line.startswith(prefix):
        out.append(f"{prefix}{val}")
        found = True
    else:
        out.append(line)
if not found:
    out.append(f"{prefix}{val}")
fd, tmp = tempfile.mkstemp(dir=os.path.dirname(env_path), prefix=".env.tmp.")
try:
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, env_path)
finally:
    if os.path.exists(tmp):
        os.unlink(tmp)
PY
}

sync_claude_settings() {
  local base_url="$1"
  local master_key="$2"
  local if_bound="${3:-}"
  python3 - "$CLAUDE_SETTINGS" "$RUNTIME_META" "$base_url" "$master_key" "$if_bound" <<'PY'
import datetime, json, os, shutil, sys, tempfile
settings_path, meta_path, base_url, master_key, if_bound = sys.argv[1:6]
only_if_bound = (if_bound == "--if-bound")

if only_if_bound and not os.path.exists(settings_path):
    sys.exit(0)

os.makedirs(os.path.dirname(settings_path), exist_ok=True)
data = {}
if os.path.exists(settings_path):
    with open(settings_path, "r", encoding="utf-8") as f:
        raw_old = f.read()
        if raw_old.strip():
            data = json.loads(raw_old)

env = data.get("env")
if not isinstance(env, dict):
    env = {}

already_bound = (env.get("ANTHROPIC_BASE_URL") == base_url)
if only_if_bound and not already_bound:
    sys.exit(0)

default_ctx = 131072
default_max_out = 65536
is_local_default = True
if os.path.exists(meta_path):
    try:
        meta_doc = json.loads(open(meta_path, encoding="utf-8").read())
        models = meta_doc.get("models") or []
        d_entry = next((m for m in models if isinstance(m, dict) and m.get("id") == "default"), None)
        if d_entry:
            default_ctx = int(d_entry.get("contextWindow") or default_ctx)
            default_max_out = int(d_entry.get("maxTokens") or min(default_ctx, default_max_out))
            is_local_default = (d_entry.get("aliasOf") == "local-llm")
    except Exception:
        pass

# Bind Claude Code permanently to logical aliases and sync context/timeout/beta settings
# for the active model so auto-compaction matches the real backend window.
new_env = {
    "ANTHROPIC_BASE_URL": base_url,
    "ANTHROPIC_AUTH_TOKEN": master_key,
    "CLAUDE_CODE_ENABLE_GATEWAY_MODEL_DISCOVERY": "1",
    "ANTHROPIC_MODEL": "default",
    "ANTHROPIC_DEFAULT_OPUS_MODEL": "opus",
    "ANTHROPIC_DEFAULT_SONNET_MODEL": "sonnet",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL": "haiku",
    "CLAUDE_CODE_MAX_CONTEXT_TOKENS": str(default_ctx),
    "CLAUDE_CODE_MAX_OUTPUT_TOKENS": str(default_max_out),
    "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": "80",
    "API_TIMEOUT_MS": "600000",
    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
    "CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS": "1",
    "CLAUDE_CODE_EFFORT_LEVEL": "high",
}

desired_subagent_limit = "1" if is_local_default else None
subagent_changed = (
    (desired_subagent_limit is not None and env.get("CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS") != desired_subagent_limit)
    or (desired_subagent_limit is None and "CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS" in env)
)
changed = any(env.get(k) != v for k, v in new_env.items()) or subagent_changed

if changed:
    # Back up original config on first bind; avoid creating noisy .bak files on routine model switches.
    if os.path.exists(settings_path) and not already_bound:
        ts = datetime.datetime.now().strftime("%Y%m%d%H%M%S")
        backup = f"{settings_path}.bak.{ts}"
        shutil.copy2(settings_path, backup)
        print(f"[proxy] 已备份原 Claude 配置: {backup}")
    env.update(new_env)
    if desired_subagent_limit is not None:
        env["CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS"] = desired_subagent_limit
    else:
        env.pop("CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS", None)
    data["env"] = env
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(settings_path), prefix=".settings.json.tmp.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, settings_path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    print(f"[proxy] 已同步 Claude Code 配置: {settings_path} (ctx={default_ctx}, maxOut={default_max_out})")
else:
    os.chmod(settings_path, 0o600)
    print(f"[proxy] Claude Code 配置已是最新: {settings_path}")
PY
}

sync_pi_settings() {
  local base_url="$1"
  local master_key="$2"
  python3 - "$PI_MODELS" "$RUNTIME_META" "$base_url" "$master_key" "$PI_EXT_TEMPLATE" "$PI_EXT_FILE" "$PROXY_DIR" <<'PY'
import datetime, json, os, shutil, sys, tempfile
(models_path, meta_path, base_url, master_key,
 ext_tpl, ext_dst, proxy_dir) = sys.argv[1:8]

os.makedirs(os.path.dirname(models_path), exist_ok=True)
data = {}
if os.path.exists(models_path):
    with open(models_path, "r", encoding="utf-8") as f:
        raw = f.read()
        if raw.strip():
            data = json.loads(raw)

providers = data.get("providers")
if not isinstance(providers, dict):
    providers = {}

meta_by_id = {}
if os.path.exists(meta_path):
    try:
        meta_doc = json.loads(open(meta_path, encoding="utf-8").read())
        for item in meta_doc.get("models", []):
            if isinstance(item, dict) and item.get("id"):
                meta_by_id[item["id"]] = item
    except Exception:
        pass

default_compat = {
    "supportsReasoningEffort": True,
    "thinkingFormat": "openai",
    "maxTokensField": "max_tokens",
    "supportsStrictMode": False,
    "supportsOpenAIGrammarTools": False,
    "supportsUsageInStreaming": True,
}

static_models = []
for alias in ("default", "opus", "sonnet", "haiku"):
    m = meta_by_id.get(alias) or {}
    entry = {
        "id": alias,
        "name": m.get("name") or f"{alias} (LLM Proxy)",
        "reasoning": bool(m.get("reasoning", True)),
        "input": m.get("input") or ["text", "image"],
        "contextWindow": int(m.get("contextWindow") or 131072),
        "maxTokens": int(m.get("maxTokens") or 65536),
        "compat": {**default_compat, **(m.get("compat") or {})},
    }
    if isinstance(m.get("thinkingLevelMap"), dict):
        entry["thinkingLevelMap"] = m["thinkingLevelMap"]
    static_models.append(entry)

new_provider = {
    "name": "LLM Proxy",
    "baseUrl": f"{base_url}/v1",
    "api": "openai-completions",
    "apiKey": master_key,
    "models": static_models,
}

had_proxy_provider = ("proxy" in providers)
if providers.get("proxy") != new_provider:
    if os.path.exists(models_path) and not had_proxy_provider:
        ts = datetime.datetime.now().strftime("%Y%m%d%H%M%S")
        backup = f"{models_path}.bak.{ts}"
        shutil.copy2(models_path, backup)
        print(f"[proxy] 已备份原 Pi 配置: {backup}")
    providers["proxy"] = new_provider
    data["providers"] = providers
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(models_path), prefix=".models.json.tmp.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, models_path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    print(f"[proxy] 已同步 Pi models.json: 新增/更新 proxy provider（原有 llama-cpp/vllm 保持不变）")
else:
    os.chmod(models_path, 0o600)
    print(f"[proxy] Pi models.json 中的 proxy provider 已是最新")

if os.path.exists(ext_tpl):
    os.makedirs(os.path.dirname(ext_dst), exist_ok=True)
    rendered = open(ext_tpl, "r", encoding="utf-8").read().replace("__PROXY_DIR__", proxy_dir)
    old_ext = open(ext_dst, "r", encoding="utf-8").read() if os.path.exists(ext_dst) else None
    if old_ext != rendered:
        with open(ext_dst, "w", encoding="utf-8") as f:
            f.write(rendered)
        os.chmod(ext_dst, 0o600)
        print(f"[proxy] 已安装/更新 Pi 动态发现扩展: {ext_dst}")
    else:
        os.chmod(ext_dst, 0o600)
        print(f"[proxy] Pi 动态发现扩展已是最新: {ext_dst}")
PY
}

migrate_legacy_service() {
  if [ -f "$LEGACY_SERVICE_FILE" ] || systemctl --user list-unit-files "$LEGACY_SERVICE_NAME" --no-legend 2>/dev/null | grep -q "$LEGACY_SERVICE_NAME"; then
    systemctl --user disable --now "$LEGACY_SERVICE_NAME" 2>/dev/null || true
    rm -f "$LEGACY_SERVICE_FILE"
    systemctl --user reset-failed "$LEGACY_SERVICE_NAME" 2>/dev/null || true
    echo "[proxy] 已迁移并移除旧 systemd 服务: $LEGACY_SERVICE_NAME -> $SERVICE_NAME"
  fi
}

render_systemd_unit() {
  mkdir -p "$(dirname "$SERVICE_FILE")"
  cat > "$SERVICE_FILE" <<UNIT
[Unit]
Description=Unified Local LLM Proxy (LiteLLM -> Local & Cloud LLMs)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=$PROXY_DIR
ExecStart=$PROXY_DIR/start.sh --foreground
Restart=on-failure
RestartSec=5
RestartPreventExitStatus=78
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=default.target
UNIT
  chmod 644 "$SERVICE_FILE"
  systemctl --user daemon-reload
}
