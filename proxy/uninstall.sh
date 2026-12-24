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
      echo "  --purge  同时删除本目录下的 .env、.runtime/ 与 venv/"
      exit 0
      ;;
    *) echo "未知参数: $arg" >&2; exit 2 ;;
  esac
done

if [ "$ASSUME_YES" -ne 1 ]; then
  echo "将执行以下卸载操作："
  echo "  1. 停止并禁用 $SERVICE_NAME，删除 $SERVICE_FILE"
  echo "  2. 从 $CLAUDE_SETTINGS 移除代理相关环境变量（保留其他设置与 hooks）"
  echo "  3. 从 $PI_MODELS 移除 proxy provider 并删除 $PI_EXT_FILE（保留 llama-cpp/vllm）"
  if [ "$PURGE" -eq 1 ]; then
    echo "  4. 删除 $ENV_FILE、$RUNTIME_DIR 与 $VENV_DIR"
  else
    echo "  4. 保留 $ENV_FILE 与 $VENV_DIR（如需彻底清除可加 --purge）"
  fi
  read -rp "确认卸载？[y/N]: " CONFIRM
  [[ "${CONFIRM:-}" =~ ^[Yy]$ ]] || { echo "已取消。"; exit 0; }
fi

for svc in "$SERVICE_NAME" "$LEGACY_SERVICE_NAME"; do
  if systemctl --user list-unit-files "$svc" --no-legend 2>/dev/null | grep -q "$svc"; then
    systemctl --user disable --now "$svc" 2>/dev/null || true
  fi
  unit_path="$HOME/.config/systemd/user/$svc"
  if [ -f "$unit_path" ]; then
    rm -f "$unit_path"
    echo "[uninstall] 已删除 $unit_path"
  fi
  systemctl --user reset-failed "$svc" 2>/dev/null || true
done
systemctl --user daemon-reload 2>/dev/null || true

if [ -f "$CLAUDE_SETTINGS" ]; then
  python3 - "$CLAUDE_SETTINGS" <<'PY'
import datetime, json, os, shutil, sys
settings_path = sys.argv[1]
keys = {
    "ANTHROPIC_BASE_URL",
    "ANTHROPIC_AUTH_TOKEN",
    "CLAUDE_CODE_ENABLE_GATEWAY_MODEL_DISCOVERY",
    "ANTHROPIC_MODEL",
    "ANTHROPIC_DEFAULT_OPUS_MODEL",
    "ANTHROPIC_DEFAULT_SONNET_MODEL",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL",
    "CLAUDE_CODE_MAX_CONTEXT_TOKENS",
    "CLAUDE_CODE_MAX_OUTPUT_TOKENS",
    "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE",
    "API_TIMEOUT_MS",
    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC",
    "CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS",
    "CLAUDE_CODE_EFFORT_LEVEL",
    "CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS",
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
        print(f"[uninstall] 已备份 Claude 配置至 {backup} 并移除变量: {', '.join(sorted(removed))}")
    else:
        print(f"[uninstall] {settings_path} 无需改动")
PY
fi

if [ -f "$PI_MODELS" ]; then
  python3 - "$PI_MODELS" <<'PY'
import datetime, json, shutil, sys
models_path = sys.argv[1]
with open(models_path, "r", encoding="utf-8") as f:
    data = json.load(f)
providers = data.get("providers")
if isinstance(providers, dict) and "proxy" in providers:
    ts = datetime.datetime.now().strftime("%Y%m%d%H%M%S")
    backup = f"{models_path}.bak.uninstall.{ts}"
    shutil.copy2(models_path, backup)
    del providers["proxy"]
    with open(models_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
    print(f"[uninstall] 已备份 Pi 配置至 {backup} 并移除 proxy provider")
else:
    print(f"[uninstall] {models_path} 无需改动")
PY
fi

if [ -f "$PI_EXT_FILE" ]; then
  rm -f "$PI_EXT_FILE"
  echo "[uninstall] 已删除 Pi 扩展: $PI_EXT_FILE"
fi

if [ "$PURGE" -eq 1 ]; then
  rm -rf "$ENV_FILE" "$RUNTIME_DIR" "$VENV_DIR"
  echo "[uninstall] 已删除 $ENV_FILE、$RUNTIME_DIR 与 $VENV_DIR"
fi

echo "[uninstall] 卸载完成。"
