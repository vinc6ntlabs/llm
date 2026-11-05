#!/usr/bin/env bash
# 一键启动（Start_Script，需求 5.1 至 5.10、8.1 至 8.7）：
# (1) 检查 .env → (2) 检查 Python 版本 → (3) 准备 .venv → (4) 确定所选 Backend
# → (5) 安装依赖 → (6) 用 exec 启动 Framework。
# 已登记的 Backend 名称和依赖只写在 Python 代码中（llm_framework.install_info），
# 所以增加 Backend 时不修改本脚本（3.8）。
set -u
cd "$(dirname "$0")" || exit 1
VENV=.venv; STATE="$VENV/.llm-framework"; PY="$VENV/bin/python"

# 所有命令都不读取标准输入，也不要求用户输入（5.2）。
exec </dev/null

step() {
    STEP_NO=$1
    STEP_NAME=$2
    echo "[start.sh] 第 $STEP_NO 步：$STEP_NAME"
}

# 输出失败的步骤和原因，以 1 退出，不执行后续步骤（5.7）。
fail() {
    echo "[start.sh] 第 $STEP_NO 步（$STEP_NAME）失败：$1" >&2
    exit 1
}

# 每行一个条目，按字节排序并去掉重复。LC_ALL=C 使比较逐字符进行、区分大小写（8.1）。
entry_set() {
    if [ $# -gt 0 ]; then
        printf '%s\n' "$@" | LC_ALL=C sort -u
    fi
}

step 1 "检查 Env_File"
if [ ! -f .env ]; then
    fail "没有找到 .env。请在项目根目录运行 cp configs/.env.example .env，编辑 .env 后重新运行 ./start.sh。"
fi

step 2 "检查 Python 版本"
if ! command -v python3 >/dev/null 2>&1; then
    fail "PATH 中没有找到 python3。支持的 Python 版本范围是 3.11 至 3.14。"
fi
version=$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>&1)
case "$version" in
    3.11|3.12|3.13|3.14) ;;
    *) fail "支持的 Python 版本范围是 3.11 至 3.14，检测到的 python3 版本是：$version" ;;
esac

step 3 "准备 Project_Venv"
# 只在上一次创建没有完成时重新创建。安装依赖失败不会删除 venv-ready，
# 所以已安装的包保留（5.10）。
if [ ! -f "$STATE/venv-ready" ]; then
    python3 -m venv --clear "$VENV"
    rc=$?
    if [ "$rc" -ne 0 ]; then
        fail "python3 -m venv --clear $VENV 的退出码为 $rc（错误输出见上方）。"
    fi
    if ! { mkdir -p "$STATE" && : > "$STATE/venv-ready"; }; then
        fail "无法创建 $STATE/venv-ready（错误输出见上方）。"
    fi
fi

# 子进程和编译工具使用 Project_Venv，与直接调用其中的 Python 保持一致。
export VIRTUAL_ENV="$PWD/$VENV"
export PATH="$VIRTUAL_ENV/bin:$PATH"
unset PYTHONHOME

step 4 "确定所选 Backend"
# 第 1 行是 BACKEND 的生效值，其余每行是 Dependency_Spec 的一个条目。
out=$("$PY" -m llm_framework.install_info)
rc=$?
if [ "$rc" -ne 0 ]; then
    fail "$PY -m llm_framework.install_info 的退出码为 $rc（错误信息见上方）。"
fi
mapfile -t lines <<< "$out"
backend=${lines[0]}
spec=("${lines[@]:1}")

step 5 "安装依赖"
record="$STATE/install-record"
reuse=no
if [ -f "$record" ]; then
    mapfile -t old < "$record"
    # BACKEND 相同，并且两边的 Dependency_Spec 作为集合相同时复用（5.5、8.1）。
    if [ "${old[0]-}" = "$backend" ] \
        && [ "$(entry_set "${old[@]:1}")" = "$(entry_set "${spec[@]}")" ]; then
        reuse=yes
    fi
fi
# 安装记录不能证明包仍兼容：外部 pip 操作可能改变依赖。
if [ "$reuse" = yes ] && ! PIP_LOG=/dev/null "$PY" -m pip check; then
    reuse=no
fi
if [ "$reuse" = no ]; then
    # 改变任何包之前先删除 Install_Record（8.5）。删除失败时不运行 pip（8.7）。
    if [ -e "$record" ] || [ -L "$record" ]; then
        if ! rm -f -- "$record"; then
            fail "无法删除 Install_Record：$record（错误输出见上方）。没有改变 Project_Venv 中的任何包。"
        fi
    fi
    if [ -e "$record" ] || [ -L "$record" ]; then
        fail "Install_Record 仍然存在：$record。没有改变 Project_Venv 中的任何包。"
    fi
    # 不带 --upgrade：已满足约束的包被复用，不重新下载（8.3）。
    "$PY" -m pip install --no-input "${spec[@]}"
    rc=$?
    if [ "$rc" -ne 0 ]; then
        fail "pip install 的退出码为 $rc（错误输出见上方）。Project_Venv 和已安装的包保留。"
    fi
    if ! PIP_LOG=/dev/null "$PY" -m pip check; then
        fail "Project_Venv 中仍有依赖冲突（错误输出见上方），没有写入 Install_Record。"
    fi
    # 先写临时文件再改名，不会留下内容不完整的 Install_Record（8.4、8.6）。
    if ! { printf '%s\n' "$backend" "${spec[@]}" > "$record.tmp" \
            && mv -f -- "$record.tmp" "$record"; }; then
        rm -f -- "$record.tmp"
        fail "无法写入 Install_Record：$record（错误输出见上方）。"
    fi
fi

# pip 安装后再检查 CUDA：首次安装和复用依赖时都能发现项目内的工具链。
cuda_root=$("$PY" -c 'import sysconfig; from pathlib import Path; print(Path(sysconfig.get_path("purelib")) / "nvidia" / "cu13")') \
    || fail "无法确定 Project_Venv 的 CUDA 工具链目录。"
if [ -x "$cuda_root/bin/nvcc" ] && [ -f "$cuda_root/include/cuda_runtime.h" ]; then
    export CUDA_HOME="$cuda_root"
    export CUDA_PATH="$cuda_root"
    export PATH="$VIRTUAL_ENV/bin:$cuda_root/bin:$PATH"
fi

step 6 "启动 Framework"
# exec：Framework 与本脚本是同一个进程，收到同一个信号，退出码也相同（5.8、5.9）。
exec "$PY" -m llm_framework
