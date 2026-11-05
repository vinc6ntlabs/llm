"""名称为 vllm 的 Backend_Adapter：启动 `vllm serve`（3.1、3.4、3.12、3.13）。

只构造命令行，不导入 vllm、torch（3.9）。
"""

import sys
from pathlib import Path
from typing import Sequence

from llm_framework.backends.base import LaunchSpec

_GMU = "--gpu-memory-utilization"
_GMU_DEFAULT = "0.7"
# vLLM 0.32.0 为显存比例选项登记的两个名称。
_MEMORY_UTILIZATION_NAMES = (_GMU, "--device-memory-utilization")


def _is_memory_utilization_arg(arg: str) -> bool:
    """3.12：arg 是不是显存比例参数。

    规则与 vLLM 0.32.0 识别选项的方式相同：以 `--` 开头，第一个 `=` 之前的部分把每个 `_`
    换成 `-` 后等于两个名称之一（区分大小写）。缩写和 `--config` 不是（假设 12）。
    """
    return (arg.startswith("--")
            and arg.split("=", 1)[0].replace("_", "-") in _MEMORY_UTILIZATION_NAMES)


class VllmAdapter:
    name = "vllm"
    # 与 vLLM 所需 PyTorch 的 CUDA 13.0 runtime 配套，供 FlashInfer JIT 使用。
    requirements = ("vllm==0.32.0", "nvidia-cuda-nvcc==13.0.88",
                    "nvidia-cuda-crt==13.0.88", "nvidia-nvvm==13.0.88")

    def launch_spec(self, model_dir: Path, model_id: str, port: int,
                    backend_args: Sequence[str]) -> LaunchSpec:
        backend_args = list(backend_args)
        # 3.12、3.13：用户写了显存比例参数时，不加默认参数。
        has_gmu = any(_is_memory_utilization_arg(arg) for arg in backend_args)
        gmu_default = [] if has_gmu else [_GMU, _GMU_DEFAULT]
        executable = Path(sys.executable).parent / "vllm"
        # backend_args 在模型路径之后：--served-model-name 接受多个值，放在前面会吞掉模型路径。
        # Framework 的参数在最后：同名参数以最后一次为准，用户不能改掉内部端口。
        argv = [str(executable), "serve", str(model_dir), *gmu_default, *backend_args,
                "--served-model-name", model_id,
                "--host", "127.0.0.1", "--port", str(port)]
        return LaunchSpec(argv=argv, upstream_model=model_id)
