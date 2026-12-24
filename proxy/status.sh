#!/usr/bin/env bash
set -euo pipefail
# shellcheck source=_common.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/_common.sh"

if [ "${1:-}" = "--logs" ]; then
  exec journalctl --user -u "$SERVICE_NAME" -n 50 --no-pager
fi

load_env
echo "== 代理概览 =="
echo "目录: $PROXY_DIR"
echo "监听: $BASE_URL"
echo "litellm 版本: $("$VENV_DIR/bin/python" -c "import importlib.metadata as m; print(m.version('litellm'))" 2>/dev/null || echo '未安装')"

PY="${VENV_DIR}/bin/python"
[ -x "$PY" ] || PY="python3"
"$PY" "$PROXY_DIR/render_config.py" --proxy-dir "$PROXY_DIR" summary 2>/dev/null || true

echo "== systemd 状态 =="
echo "service: $SERVICE_NAME"
echo "active:  $(systemctl --user is-active "$SERVICE_NAME" 2>/dev/null || true)"
echo "enabled: $(systemctl --user is-enabled "$SERVICE_NAME" 2>/dev/null || true)"

echo "== 健康检查 =="
if curl --noproxy '*' -fsS --max-time 3 "$BASE_URL/health/liveliness" 2>/dev/null; then
  echo
else
  echo "未响应"
fi

echo "== 实时 /v1/models =="
if [ -n "${LITELLM_MASTER_KEY:-}" ]; then
  if MODELS_JSON="$(curl --noproxy '*' -fsS --max-time 5 -H "Authorization: Bearer ${LITELLM_MASTER_KEY}" "$BASE_URL/v1/models" 2>/dev/null)"; then
    printf '%s' "$MODELS_JSON" | python3 -c "import sys,json; d=json.load(sys.stdin); print('\n'.join('  - ' + m['id'] for m in d.get('data',[])))"
  else
    echo "  无法获取模型列表（服务未运行或未响应）"
  fi
else
  echo "  缺少 LITELLM_MASTER_KEY"
fi
