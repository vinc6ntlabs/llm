"""为 start.sh 的测试构造临时项目副本（设计 Testing Strategy「start.sh 测试的环境」）。

测试只运行 tmp_path 中的副本，所以不读写项目根目录的 `.env` 和 `.venv/`（7.10、7.11）。
pip 只从本地 wheel 目录安装（PIP_NO_INDEX=1），不访问网络（7.2）。
"""

import os
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path

from llm_framework.config import PROJECT_ROOT
from tests.conftest import child_env

SITE_DIR = PROJECT_ROOT / "tests" / "support" / "site"
# 运行 pytest 的环境（.venv-test）的 site-packages，其中已安装 huggingface_hub==2.3.0。
TEST_SITE_PACKAGES = Path(sysconfig.get_paths()["purelib"])


def make_project(directory: Path, env_text: str | None = "") -> Path:
    """把启动和停止脚本、配置模板和 Framework 复制到 directory，按需写入 .env。"""
    directory.mkdir(parents=True, exist_ok=True)
    shutil.copy2(PROJECT_ROOT / "start.sh", directory / "start.sh")
    shutil.copy2(PROJECT_ROOT / "stop.sh", directory / "stop.sh")
    (directory / "configs").mkdir()
    shutil.copy2(PROJECT_ROOT / "configs/.env.example", directory / "configs/.env.example")
    shutil.copytree(PROJECT_ROOT / "llm_framework", directory / "llm_framework",
                    ignore=shutil.ignore_patterns("__pycache__"))
    if env_text is not None:
        (directory / ".env").write_text(env_text, encoding="utf-8")
    return directory


def project_env(project: Path, wheel_dir: Path, pip_cache: Path, **overrides: str) -> dict[str, str]:
    """start.sh 子进程的环境变量。

    PYTHONPATH 依次为临时项目、tests/support/site、仓库根目录：导入的 llm_framework 是副本，
    sitecustomize 登记测试适配器，tests.support 从仓库根目录导入。
    用户环境中的 pip 设置和代理设置不影响测试（7.10）。
    """
    env = {key: value for key, value in child_env().items()
           if not key.startswith("PIP_") and not key.lower().endswith("_proxy")}
    env.update({
        "PYTHONPATH": os.pathsep.join([str(project), str(SITE_DIR), str(PROJECT_ROOT)]),
        "PIP_NO_INDEX": "1",
        "PIP_FIND_LINKS": str(wheel_dir),
        "PIP_CACHE_DIR": str(pip_cache),
        "PIP_CONFIG_FILE": os.devnull,
        "PIP_DISABLE_PIP_VERSION_CHECK": "1",
    })
    env.update(overrides)
    return env


def venv_site_packages(project: Path) -> Path:
    version = f"python{sys.version_info.major}.{sys.version_info.minor}"
    return project / ".venv" / "lib" / version / "site-packages"


def precreate_venv(project: Path) -> Path:
    """预先创建 .venv：site-packages 中的 .pth 文件指向测试环境的 site-packages，
    再写入 venv-ready 标记，所以 start.sh 第 (3) 步不重新创建它。

    pip 把 .pth 加入的 huggingface_hub==2.3.0 视为已安装（已在实现时验证，设计"未核实的内容"
    第 5 条），所以第 (5) 步不需要下载它，第 (6) 步的 Framework 也能导入它。
    不带 pip 创建：python -m pip 使用测试环境中的 pip，包仍安装到这个 .venv 中。
    """
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(project / ".venv")],
                   check=True, stdin=subprocess.DEVNULL, timeout=60)
    (venv_site_packages(project) / "llm-framework-test.pth").write_text(
        f"{TEST_SITE_PACKAGES}\n", encoding="utf-8")
    state = project / ".venv" / ".llm-framework"
    state.mkdir()
    (state / "venv-ready").touch()
    return project / ".venv"
