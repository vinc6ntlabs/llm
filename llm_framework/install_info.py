"""start.sh 第 (4) 步的接口：输出 BACKEND 的生效值和要安装的依赖（需求 5.2、5.6）。

本模块只导入标准库，不访问网络。start.sh 在安装任何依赖之前就运行
`.venv/bin/python -m llm_framework.install_info`。
"""

import os
import sys
from pathlib import Path

from llm_framework.config import PROJECT_ROOT, ConfigError, load_config
from llm_framework.registry import DEFAULT_REGISTRY, AdapterRegistry, UnknownBackendError

# Framework 自身的依赖。它和所选适配器的 requirements 一起组成 Dependency_Spec。
CORE_REQUIREMENTS = ("huggingface_hub==2.3.0",)


def main(env_file: Path = PROJECT_ROOT / ".env",
         registry: AdapterRegistry = DEFAULT_REGISTRY) -> int:
    """成功时向 stdout 输出 BACKEND 的生效值和每行一个依赖，返回 0；失败时返回 1。"""
    try:
        cfg = load_config(env_file, os.environ)
        adapter = registry.get(cfg.backend)
    except (ConfigError, UnknownBackendError) as exc:
        sys.stderr.write(f"{exc}\n")
        sys.stderr.flush()
        return 1
    lines = [cfg.backend, *CORE_REQUIREMENTS, *adapter.requirements]
    sys.stdout.write("".join(f"{line}\n" for line in lines))
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
