"""名称为 transformers 的 Backend_Adapter：启动 `transformers serve`（3.1、3.4）。

只构造命令行，不导入 transformers、torch（3.9）。
"""

import sys
from pathlib import Path
from typing import Sequence

from llm_framework.backends.base import LaunchSpec


class TransformersAdapter:
    name = "transformers"
    requirements = ("transformers[serving]==5.19.0",)

    def launch_spec(self, model_dir: Path, model_id: str, port: int,
                    backend_args: Sequence[str]) -> LaunchSpec:
        executable = Path(sys.executable).parent / "transformers"
        # Framework 的参数在最后：同名参数以最后一次为准，用户不能改掉内部端口。
        argv = [str(executable), "serve", str(model_dir), *backend_args,
                "--host", "127.0.0.1", "--port", str(port)]
        # transformers serve 固定模型后，请求中的 model 必须等于这个本地路径。
        return LaunchSpec(argv=argv, upstream_model=str(model_dir))
