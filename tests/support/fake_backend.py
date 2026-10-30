"""Fake_Backend 的 Backend_Adapter（name = "fake"，7.4）。

它启动 fake_backend_server.py，只用标准库，不依赖 vLLM 或 Transformers（7.2）。
测试通过公开的 AdapterRegistry.register() 登记它（3.8；设计决定 4）。
"""

import sys
from pathlib import Path
from typing import Sequence

from llm_framework.backends.base import LaunchSpec

SERVER = Path(__file__).resolve().with_name("fake_backend_server.py")


class FakeBackendAdapter:
    name = "fake"
    requirements = ()

    def launch_spec(self, model_dir: Path, model_id: str, port: int,
                    backend_args: Sequence[str]) -> LaunchSpec:
        argv = [sys.executable, str(SERVER), str(model_dir), *backend_args,
                "--port", str(port)]
        return LaunchSpec(argv=argv, upstream_model=model_id)


ALT_REPLY = "fake-alt-reply"


class FakeAltBackendAdapter:
    """第二个 Fake 适配器（3.7）：固定回复不同；upstream_model 是本地模型目录，
    与 transformers 适配器相同，所以 Service 转发时要替换请求中的 model 字段。"""

    name = "fake-alt"
    requirements = ()

    def launch_spec(self, model_dir: Path, model_id: str, port: int,
                    backend_args: Sequence[str]) -> LaunchSpec:
        argv = [sys.executable, str(SERVER), str(model_dir), *backend_args,
                "--reply", ALT_REPLY, "--port", str(port)]
        return LaunchSpec(argv=argv, upstream_model=str(model_dir))
