"""Backend_Adapter 的公用部分：LaunchSpec、BackendAdapter 协议和 BACKEND_ARGS 的拆分。

本模块只导入标准库（3.9）。start.sh 第 (4) 步在安装依赖之前就要使用它。
"""

import shlex
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, Sequence


@dataclass(frozen=True)
class LaunchSpec:
    """启动 Backend_Process 所需的内容。"""

    argv: list[str]             # Backend_Process 的完整命令行
    upstream_model: str         # 转发请求时 "model" 字段要使用的值
    health_path: str = "/health"


class BackendAdapter(Protocol):
    """Backend_Adapter 只构造命令行，不导入 Backend 的包（3.9）。"""

    name: str                       # 唯一名称，例如 "vllm"
    requirements: tuple[str, ...]   # 该 Backend 的 pip 依赖

    def launch_spec(self, model_dir: Path, model_id: str, port: int,
                    backend_args: Sequence[str]) -> LaunchSpec: ...


class BackendArgsError(Exception):
    """BACKEND_ARGS 不能按 POSIX shell 的规则拆分（3.10）。"""


def split_backend_args(value: str) -> list[str]:
    """按 POSIX shell 的引号和转义规则拆分 BACKEND_ARGS，不展开任何内容（3.5、3.6）。

    值为空（1.17：去掉两端空白后是空字符串）时返回空列表。
    """
    if value.strip() == "":
        return []
    try:
        return shlex.split(value, comments=False, posix=True)
    except ValueError as exc:
        raise BackendArgsError(
            f"[llm-framework] 配置错误：BACKEND_ARGS 的值无法拆分：{value}"
            f"（原因：{exc}）。") from None
