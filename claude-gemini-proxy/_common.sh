#!/usr/bin/env bash
PROXY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="$PROXY_DIR/.env"
CONFIG_FILE="$PROXY_DIR/config.yaml"
VENV_DIR="$PROXY_DIR/venv"
SERVICE_NAME="claude-gemini-proxy.service"
SERVICE_FILE="$HOME/.config/systemd/user/$SERVICE_NAME"
CLAUDE_SETTINGS="$HOME/.claude/settings.json"
PLACEHOLDER_KEY="PASTE_YOUR_GEMINI_API_KEY_HERE"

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
}

is_key_configured() {
  [ -n "${GEMINI_API_KEY:-}" ] && [ "$GEMINI_API_KEY" != "$PLACEHOLDER_KEY" ]
}

require_key_configured() {
  if ! is_key_configured; then
    echo "[claude-gemini-proxy] 尚未填入 GEMINI_API_KEY，请先运行: $PROXY_DIR/setup.sh" >&2
    return 78
  fi
}

wait_ready() {
  local timeout="${1:-30}"
  local url="http://${PROXY_HOST}:${PROXY_PORT}/health/liveliness"
  local i
  for i in $(seq 1 "$timeout"); do
    if curl -fsS --max-time 2 "$url" >/dev/null 2>&1; then
      return 0
    fi
    if ! systemctl --user is-active --quiet "$SERVICE_NAME" 2>/dev/null; then
      return 1
    fi
    sleep 1
  done
  return 1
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
  local default_model="${3:-}"
  python3 - "$CLAUDE_SETTINGS" "$base_url" "$master_key" "$default_model" <<'PY'
import json, os, shutil, sys, datetime
settings_path, base_url, master_key, default_model = sys.argv[1:5]
os.makedirs(os.path.dirname(settings_path), exist_ok=True)
data = {}
raw_old = ""
if os.path.exists(settings_path):
    with open(settings_path, "r", encoding="utf-8") as f:
        raw_old = f.read()
        if raw_old.strip():
            data = json.loads(raw_old)

env = data.get("env")
if not isinstance(env, dict):
    env = {}

chosen_model = default_model or env.get("ANTHROPIC_MODEL") or "gemini-helium"
new_env = {
    "ANTHROPIC_BASE_URL": base_url,
    "ANTHROPIC_AUTH_TOKEN": master_key,
    "CLAUDE_CODE_ENABLE_GATEWAY_MODEL_DISCOVERY": "1",
    "ANTHROPIC_MODEL": chosen_model,
    "ANTHROPIC_DEFAULT_OPUS_MODEL": "gemini-4-neon",
    "ANTHROPIC_DEFAULT_SONNET_MODEL": "gemini-helium",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL": "gemini-helium",
}
changed = any(env.get(k) != v for k, v in new_env.items())
if changed:
    if os.path.exists(settings_path):
        ts = datetime.datetime.now().strftime("%Y%m%d%H%M%S")
        backup = f"{settings_path}.bak.{ts}"
        shutil.copy2(settings_path, backup)
        print(f"[claude-gemini-proxy] 已备份原配置: {backup}")
    env.update(new_env)
    data["env"] = env
    with open(settings_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.chmod(settings_path, 0o600)
    print(f"[claude-gemini-proxy] 已更新 {settings_path} (默认模型: {chosen_model})")
else:
    os.chmod(settings_path, 0o600)
    print(f"[claude-gemini-proxy] {settings_path} 已是最新（默认模型: {chosen_model}）")
PY
}

render_systemd_unit() {
  mkdir -p "$(dirname "$SERVICE_FILE")"
  cat > "$SERVICE_FILE" <<UNIT
[Unit]
Description=LiteLLM local proxy for Claude Code -> Gemini (Neon & Helium)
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
