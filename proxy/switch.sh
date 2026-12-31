#!/usr/bin/env bash
set -euo pipefail
# shellcheck source=_common.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/_common.sh"

if [ "${1:-}" = "-h" ] || [ "${1:-}" = "--help" ]; then
  cat <<'HELP'
用法:
  ./switch.sh                                   查看当前路由别名与所有模型状态
  ./switch.sh <MODEL>                           将 default 别名切换到 <MODEL>
  ./switch.sh --all <MODEL>                     将 default/opus/sonnet/haiku 全部切换到 <MODEL>
  ./switch.sh --opus <M1> --sonnet <M2> ...     按档位分别指定逻辑别名目标
  ./switch.sh --set <ALIAS>=<MODEL>             设置任意自定义别名

切换后会自动重新渲染配置；若代理服务正在运行会自动重启生效，无需修改 Claude Code / Pi 配置。
HELP
  exit 0
fi

load_env
PY="${VENV_DIR}/bin/python"
[ -x "$PY" ] || PY="python3"

if [ "$#" -eq 0 ]; then
  "$PY" "$PROXY_DIR/render_config.py" --proxy-dir "$PROXY_DIR" summary
  exit 0
fi

"$PY" "$PROXY_DIR/render_config.py" --proxy-dir "$PROXY_DIR" switch "$@"

# Keep Claude Code's context/output window and local-slot optimizations synced when already bound to this proxy.
if [ -n "${LITELLM_MASTER_KEY:-}" ]; then
  sync_claude_settings "$BASE_URL" "$LITELLM_MASTER_KEY" --if-bound >/dev/null
fi

# Always sync static Pi models.json as well: headless callers like Amber invoke
# `pi --no-extensions`, which bypasses llm-proxy.js and relies on thinkingLevelMap
# and contextWindow from ~/.pi/agent/models.json.
if [ -n "${LITELLM_MASTER_KEY:-}" ]; then
  sync_pi_settings "$BASE_URL" "$LITELLM_MASTER_KEY" >/dev/null
fi

if systemctl --user is-active --quiet "$SERVICE_NAME" 2>/dev/null; then
  READY_TIMEOUT="${PROXY_READY_TIMEOUT:-120}"
  echo "[switch] 正在重启 $SERVICE_NAME 使新路由生效..."
  systemctl --user restart "$SERVICE_NAME"
  if wait_ready "$READY_TIMEOUT"; then
    echo "[switch] 代理已就绪；Claude Code / Pi 无需改配置即可直接使用新模型。"
  else
    echo "[switch] 代理重启超时（>${READY_TIMEOUT}s），请查看日志: $PROXY_DIR/status.sh --logs" >&2
    exit 1
  fi
else
  echo "[switch] 路由已写入 config.yaml；服务当前未运行，执行 ./start.sh 后生效。"
fi
