#!/usr/bin/env bash
set -euo pipefail
# shellcheck source=_common.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/_common.sh"

ASSUME_YES=0
PURGE=0
for arg in "$@"; do
  case "$arg" in
    --yes|-y) ASSUME_YES=1 ;;
    --purge) PURGE=1 ;;
    -h|--help)
      echo "用法: ./uninstall.sh [--yes] [--purge]"
      echo "  --yes    跳过确认提示"
      echo "  --purge  同时删除本目录下的 .env 与 venv/"
      exit 0
      ;;
    *) echo "未知参数: $arg" >&2; exit 2 ;;
  esac
done

if [ "$ASSUME_YES" -ne 1 ]; then
  echo "将执行以下卸载操作："
  echo "  1. 停止并禁用 $SERVICE_NAME，删除 $SERVICE_FILE"
  echo "  2. 从 $CLAUDE_SETTINGS 移除代理相关 7 个环境变量（保留其他设置）"
  if [ "$PURGE" -eq 1 ]; then
    echo "  3. 删除 $ENV_FILE 与 $VENV_DIR"
  else
    echo "  3. 保留 $ENV_FILE 与 $VENV_DIR（如需彻底清除可加 --purge）"
  fi
  read -rp "确认卸载？[y/N]: " CONFIRM
  [[ "${CONFIRM:-}" =~ ^[Yy]$ ]] || { echo "已取消。"; exit 0; }
fi

if systemctl --user list-unit-files "$SERVICE_NAME" --no-legend 2>/dev/null | grep -q "$SERVICE_NAME"; then
  systemctl --user disable --now "$SERVICE_NAME" 2>/dev/null || true
fi
if [ -f "$SERVICE_FILE" ]; then
  rm -f "$SERVICE_FILE"
  echo "[uninstall] 已删除 $SERVICE_FILE"
fi
systemctl --user daemon-reload 2>/dev/null || true
systemctl --user reset-failed "$SERVICE_NAME" 2>/dev/null || true

if [ -f "$CLAUDE_SETTINGS" ]; then
  python3 - "$CLAUDE_SETTINGS" <<'PY'
import json, os, shutil, sys, datetime
settings_path = sys.argv[1]
keys = {
    "ANTHROPIC_BASE_URL",
    "ANTHROPIC_AUTH_TOKEN",
    "CLAUDE_CODE_ENABLE_GATEWAY_MODEL_DISCOVERY",
    "ANTHROPIC_MODEL",
    "ANTHROPIC_DEFAULT_OPUS_MODEL",
    "ANTHROPIC_DEFAULT_SONNET_MODEL",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL",
}
with open(settings_path, "r", encoding="utf-8") as f:
    data = json.load(f)
env = data.get("env")
if isinstance(env, dict):
    removed = [k for k in list(env) if k in keys]
    if removed:
        ts = datetime.datetime.now().strftime("%Y%m%d%H%M%S")
        backup = f"{settings_path}.bak.uninstall.{ts}"
        shutil.copy2(settings_path, backup)
        for k in removed:
            del env[k]
        if not env:
            del data["env"]
        with open(settings_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
        print(f"[uninstall] 已备份至 {backup} 并移除变量: {', '.join(sorted(removed))}")
    else:
        print(f"[uninstall] {settings_path} 无需改动")
else:
    print(f"[uninstall] {settings_path} 无需改动")
PY
fi

if [ "$PURGE" -eq 1 ]; then
  rm -rf "$ENV_FILE" "$VENV_DIR"
  echo "[uninstall] 已删除 $ENV_FILE 与 $VENV_DIR"
fi

echo "[uninstall] 卸载完成。如需删除本目录本身，可手动执行: rm -rf $PROXY_DIR"
