#!/usr/bin/env bash
set -euo pipefail
# shellcheck source=_common.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/_common.sh"

if [ ! -f "$ENV_FILE" ] || [ ! -x "$VENV_DIR/bin/litellm" ]; then
  echo "[setup] 尚未安装，先自动执行 ./install.sh ..."
  "$PROXY_DIR/install.sh"
fi

load_env

prompt_key() {
  local key_name="$1"
  local label="$2"
  local current="${!key_name:-}"
  local input=""
  if [ -n "$current" ] && [[ "$current" != PASTE_* ]]; then
    read -rsp "请输入 ${label} (${key_name}，直接回车保留现有值，输入 '-' 清空): " input
  else
    read -rsp "请输入 ${label} (${key_name}，留空跳过，输入隐藏): " input
  fi
  echo
  input="$(printf '%s' "$input" | tr -d '[:space:]')"
  if [ "$input" = "-" ]; then
    set_env_kv "$key_name" ""
    echo "[setup] 已清空 ${key_name}。"
  elif [ -n "$input" ]; then
    set_env_kv "$key_name" "$input"
    echo "[setup] 已安全更新 ${key_name} (权限 600)。"
  fi
}

echo "== 1. 配置云端 API Keys（全部可选；若仅使用本地 llm_framework 可全部直接回车跳过） =="
prompt_key "GEMINI_API_KEY" "Google AI Studio Key"
prompt_key "OPENAI_API_KEY" "OpenAI Key"
prompt_key "ANTHROPIC_API_KEY" "Anthropic Key"
prompt_key "DEEPSEEK_API_KEY" "DeepSeek Key"

echo
echo "== 2. 本地监听端口 =="
read -rp "本地监听端口 [默认 ${PROXY_PORT}]: " INPUT_PORT
INPUT_PORT="${INPUT_PORT:-$PROXY_PORT}"
if ! [[ "$INPUT_PORT" =~ ^[0-9]+$ ]] || [ "$INPUT_PORT" -lt 1024 ] || [ "$INPUT_PORT" -gt 65535 ]; then
  echo "端口必须在 1024-65535 之间: $INPUT_PORT" >&2
  exit 1
fi
set_env_kv "PROXY_PORT" "$INPUT_PORT"
set_env_kv "PROXY_HOST" "$PROXY_HOST"

load_env
if [ -z "${LITELLM_MASTER_KEY:-}" ]; then
  MASTER_KEY="sk-local-$(python3 -c 'import secrets; print(secrets.token_hex(24))')"
  set_env_kv "LITELLM_MASTER_KEY" "$MASTER_KEY"
  load_env
fi

echo
echo "== 3. 渲染模型清单与选择默认模型 (default) =="
render_runtime_config || true
echo
read -rp "请输入新的 default 目标模型名（直接回车保持 config.yaml 原配置）: " NEW_DEFAULT
if [ -n "${NEW_DEFAULT:-}" ]; then
  "$VENV_DIR/bin/python" "$PROXY_DIR/render_config.py" --proxy-dir "$PROXY_DIR" switch "$NEW_DEFAULT"
fi

migrate_legacy_service
render_systemd_unit
sync_claude_settings "$BASE_URL" "$LITELLM_MASTER_KEY"
sync_pi_settings "$BASE_URL" "$LITELLM_MASTER_KEY"

echo
read -rp "是否立即启用开机自启并启动/重启服务？[Y/n]: " START_NOW
START_NOW="${START_NOW:-Y}"
if [[ "$START_NOW" =~ ^[Yy]$ ]]; then
  systemctl --user enable "$SERVICE_NAME"
  systemctl --user restart "$SERVICE_NAME"
  echo "[setup] 正在等待代理就绪（通常约 5 秒）..."
  if wait_ready 30; then
    "$PROXY_DIR/status.sh"
  else
    echo "[setup] 代理启动超时或失败，请查看日志: journalctl --user -u $SERVICE_NAME -n 50" >&2
    exit 1
  fi
else
  echo "[setup] 已保存设置。之后可运行 ./start.sh 启动服务。"
fi
