#!/usr/bin/env bash
set -euo pipefail
# shellcheck source=_common.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/_common.sh"

UPGRADE=0
SYNC_HARNESSES=1
for arg in "$@"; do
  case "$arg" in
    --upgrade) UPGRADE=1 ;;
    --no-sync) SYNC_HARNESSES=0 ;;
    -h|--help)
      echo "用法: ./install.sh [--upgrade] [--no-sync]"
      echo "  --upgrade  按 requirements.txt 升级 venv 内的依赖"
      echo "  --no-sync  仅安装代理环境与 systemd 服务，不修改 ~/.claude 或 ~/.pi 配置"
      exit 0
      ;;
    *) echo "未知参数: $arg" >&2; exit 2 ;;
  esac
done

command -v python3 >/dev/null 2>&1 || { echo "缺少 python3" >&2; exit 1; }
python3 -m venv --help >/dev/null 2>&1 || { echo "缺少 python3-venv，请先安装 python3-venv" >&2; exit 1; }
command -v systemctl >/dev/null 2>&1 || { echo "缺少 systemctl" >&2; exit 1; }
[ -f "$REQUIREMENTS_FILE" ] || { echo "缺少 $REQUIREMENTS_FILE" >&2; exit 1; }

if [ ! -d "$VENV_DIR" ]; then
  echo "[install] 创建独立 Python venv: $VENV_DIR"
  python3 -m venv "$VENV_DIR"
fi

if [ "$UPGRADE" -eq 1 ] || [ ! -x "$VENV_DIR/bin/litellm" ]; then
  echo "[install] 按 $REQUIREMENTS_FILE 安装/升级代理依赖..."
  "$VENV_DIR/bin/pip" install --upgrade pip --progress-bar off
  if [ "$UPGRADE" -eq 1 ]; then
    "$VENV_DIR/bin/pip" install --upgrade -r "$REQUIREMENTS_FILE" --progress-bar off
  else
    "$VENV_DIR/bin/pip" install -r "$REQUIREMENTS_FILE" --progress-bar off
  fi
else
  echo "[install] 检测到已安装 litellm: $("$VENV_DIR/bin/python" -c "import importlib.metadata as m; print(m.version('litellm'))")（如需升级请加 --upgrade）"
fi

if [ ! -f "$ENV_FILE" ]; then
  cp "$PROXY_DIR/.env.example" "$ENV_FILE"
  chmod 600 "$ENV_FILE"
  MASTER_KEY="sk-local-$(python3 -c 'import secrets; print(secrets.token_hex(24))')"
  set_env_kv "LITELLM_MASTER_KEY" "$MASTER_KEY"
  echo "[install] 已创建 $ENV_FILE (权限 600) 并生成随机 LITELLM_MASTER_KEY"
else
  chmod 600 "$ENV_FILE"
  load_env
  if [ -z "${LITELLM_MASTER_KEY:-}" ]; then
    MASTER_KEY="sk-local-$(python3 -c 'import secrets; print(secrets.token_hex(24))')"
    set_env_kv "LITELLM_MASTER_KEY" "$MASTER_KEY"
    echo "[install] 已补全缺失的 LITELLM_MASTER_KEY"
  fi
fi

load_env
migrate_legacy_service
render_systemd_unit
echo "[install] 已安装 systemd 用户服务: $SERVICE_FILE"

render_rc=0
render_runtime_config || render_rc=$?

if [ "$SYNC_HARNESSES" -eq 1 ]; then
  sync_claude_settings "$BASE_URL" "$LITELLM_MASTER_KEY"
  sync_pi_settings "$BASE_URL" "$LITELLM_MASTER_KEY"
fi

if [ "$render_rc" -eq 0 ]; then
  echo "[install] 安装完成。运行 ./start.sh 启动服务，./switch.sh 切换模型，或 ./setup.sh 配置云端 Key。"
else
  echo "[install] 安装完成，但当前尚无可用模型。请启动本地根目录服务或运行 ./setup.sh 填入云端 API Key。"
fi
