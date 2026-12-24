#!/usr/bin/env bash
set -euo pipefail
# shellcheck source=_common.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/_common.sh"

FOREGROUND=0
case "${1:-}" in
  --foreground) FOREGROUND=1 ;;
  "") ;;
  -h|--help)
    echo "用法: ./start.sh [--foreground]"
    echo "  (无参数)       通过 systemd --user 启动后台服务并等待就绪"
    echo "  --foreground  前台运行 LiteLLM（供 systemd ExecStart 使用）"
    exit 0
    ;;
  *) echo "未知参数: $1" >&2; exit 2 ;;
esac

if [ ! -f "$ENV_FILE" ]; then
  echo "[proxy] 缺少 $ENV_FILE，请先运行: $PROXY_DIR/install.sh" >&2
  exit 78
fi

load_env

if [ -z "${LITELLM_MASTER_KEY:-}" ]; then
  echo "[proxy] 缺少 LITELLM_MASTER_KEY，请先运行: $PROXY_DIR/install.sh" >&2
  exit 78
fi

if [ ! -x "$VENV_DIR/bin/litellm" ]; then
  echo "[proxy] 未找到 $VENV_DIR/bin/litellm，请先运行: $PROXY_DIR/install.sh" >&2
  exit 78
fi

render_runtime_config --quiet

if [ "$FOREGROUND" -eq 1 ]; then
  # Use bundled cost map and disable telemetry so startup never stalls on outbound network calls.
  export LITELLM_LOCAL_MODEL_COST_MAP="${LITELLM_LOCAL_MODEL_COST_MAP:-True}"
  export DO_NOT_TRACK="${DO_NOT_TRACK:-1}"
  export SCARF_NO_ANALYTICS="${SCARF_NO_ANALYTICS:-True}"
  exec "$VENV_DIR/bin/litellm" \
    --config "$RUNTIME_CONFIG" \
    --host "$PROXY_HOST" \
    --port "$PROXY_PORT"
fi

migrate_legacy_service
if [ ! -f "$SERVICE_FILE" ]; then
  render_systemd_unit
fi

systemctl --user start "$SERVICE_NAME"
READY_TIMEOUT="${PROXY_READY_TIMEOUT:-120}"
echo "[start] 正在等待代理就绪（通常约 5-15 秒，高负载下最长等待 ${READY_TIMEOUT} 秒）..."
if wait_ready "$READY_TIMEOUT"; then
  "$PROXY_DIR/status.sh"
else
  echo "[start] 代理未在 ${READY_TIMEOUT} 秒内就绪，最近日志：" >&2
  journalctl --user -u "$SERVICE_NAME" -n 30 --no-pager >&2 || true
  exit 1
fi
