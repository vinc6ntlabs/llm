#!/usr/bin/env bash
set -euo pipefail
# shellcheck source=_common.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/_common.sh"

DISABLE=0
for arg in "$@"; do
  case "$arg" in
    --disable) DISABLE=1 ;;
    -h|--help)
      echo "用法: ./stop.sh [--disable]"
      echo "  --disable  停止服务并同时关闭开机自启"
      exit 0
      ;;
    *) echo "未知参数: $arg" >&2; exit 2 ;;
  esac
done

load_env

for svc in "$SERVICE_NAME" "$LEGACY_SERVICE_NAME"; do
  if systemctl --user list-unit-files "$svc" --no-legend 2>/dev/null | grep -q "$svc"; then
    if [ "$DISABLE" -eq 1 ]; then
      systemctl --user disable --now "$svc" || true
      echo "[stop] 已停止并禁用自启: $svc"
    else
      systemctl --user stop "$svc" || true
      echo "[stop] 已停止: $svc"
    fi
  fi
done

if ss -tln 2>/dev/null | grep -q ":${PROXY_PORT} "; then
  echo "[stop] 警告: 端口 ${PROXY_PORT} 仍被其他进程占用" >&2
  exit 1
fi
echo "[stop] 端口 ${PROXY_PORT} 已释放。"
