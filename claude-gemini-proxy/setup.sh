#!/usr/bin/env bash
set -euo pipefail
# shellcheck source=_common.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/_common.sh"

if [ ! -f "$ENV_FILE" ] || [ ! -x "$VENV_DIR/bin/litellm" ]; then
  echo "[setup] 尚未安装，先自动执行 ./install.sh ..."
  "$PROXY_DIR/install.sh"
fi

load_env

# 1. API Key (hidden input)
if is_key_configured; then
  read -rsp "请输入 Google AI Studio GEMINI_API_KEY（直接回车保留现有 Key）: " INPUT_KEY
else
  read -rsp "请输入 Google AI Studio GEMINI_API_KEY（输入隐藏）: " INPUT_KEY
fi
echo
INPUT_KEY="$(printf '%s' "$INPUT_KEY" | tr -d '[:space:]')"
if [ -n "$INPUT_KEY" ]; then
  set_env_kv "GEMINI_API_KEY" "$INPUT_KEY"
  echo "[setup] 已安全更新 GEMINI_API_KEY (权限 600)。"
elif ! is_key_configured; then
  echo "[setup] 未输入 API Key，已取消。" >&2
  exit 1
fi

# 2. Default model
CURRENT_MODEL="$(python3 - "$CLAUDE_SETTINGS" <<'PY'
import json, os, sys
p = sys.argv[1]
if os.path.exists(p):
    try:
        print(json.load(open(p, encoding="utf-8")).get("env", {}).get("ANTHROPIC_MODEL", "gemini-helium"))
    except Exception:
        print("gemini-helium")
else:
    print("gemini-helium")
PY
)"
echo "请选择 Claude Code 默认模型（opus 固定映射 Neon，sonnet/haiku 固定映射 Helium）："
echo "  1) gemini-helium  (更快更省，推荐)"
echo "  2) gemini-4-neon  (更强推理)"
read -rp "选择 [1/2，直接回车保持 ${CURRENT_MODEL}]: " MODEL_CHOICE
case "${MODEL_CHOICE:-}" in
  1) DEFAULT_MODEL="gemini-helium" ;;
  2) DEFAULT_MODEL="gemini-4-neon" ;;
  "") DEFAULT_MODEL="$CURRENT_MODEL" ;;
  *) echo "无效选择: $MODEL_CHOICE" >&2; exit 1 ;;
esac

# 3. Port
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

render_systemd_unit
sync_claude_settings "$BASE_URL" "$LITELLM_MASTER_KEY" "$DEFAULT_MODEL"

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
