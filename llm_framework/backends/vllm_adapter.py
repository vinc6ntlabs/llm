"""名称为 vllm 的 Backend_Adapter：启动 `vllm serve`（3.1、3.4、3.12、3.13）。

只构造命令行，不导入 vllm、torch（3.9）。
"""

import sys
from pathlib import Path
from typing import Sequence

from llm_framework.backends.base import LaunchSpec

_GMU = "--gpu-memory-utilization"
_GMU_DEFAULT = "0.7"


class VllmAdapter:
    name = "vllm"
    requirements = ("vllm==0.32.0",)

    def launch_spec(self, model_dir: Path, model_id: str, port: int,
                    backend_args: Sequence[str]) -> LaunchSpec:
        backend_args = list(backend_args)
        # 3.12、3.13：只按连字符写法判断用户是否指定了显存比例。
        has_gmu = any(arg == _GMU or arg.startswith(_GMU + "=")
                      for arg in backend_args)
        gmu_default = [] if has_gmu else [_GMU, _GMU_DEFAULT]
        executable = Path(sys.executable).parent / "vllm"
        # backend_args 在模型路径之后：--served-model-name 接受多个值，放在前面会吞掉模型路径。
        # Framework 的参数在最后：同名参数以最后一次为准，用户不能改掉内部端口。
        argv = [str(executable), "serve", str(model_dir), *gmu_default, *backend_args,
                "--served-model-name", model_id,
                "--host", "127.0.0.1", "--port", str(port)]
        return LaunchSpec(argv=argv, upstream_model=model_id)
