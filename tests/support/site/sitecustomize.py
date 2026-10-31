"""start.sh 的测试中登记 Fake 适配器（设计决定 4；需求 3.8）。

测试把本目录加入 PYTHONPATH，所以 start.sh 启动的每个 Python 进程（install_info、pip、
Framework）在启动时都执行这个文件，用公开的 AdapterRegistry.register() 登记 fake-a、fake-b、
fake-c。生产文件和 start.sh 都不改动。

- fake-a：依赖 dummy-a==1.0。环境变量 LLM_FRAMEWORK_TEST_FAKE_A_REQUIREMENTS（只供测试使用，
  条目用空白分隔）可以替换它的依赖，模拟升级 Framework 后 Dependency_Spec 变化（5.6、8.1）。
- fake-b：依赖 dummy-b==1.0（5.6：切换 Backend 后只安装所选 Backend 的依赖）。
- fake-c：依赖不存在的 dummy-missing==1.0（8.5、8.6：安装失败）。

三个适配器启动的进程与 Fake_Backend 相同。
"""

import os

from llm_framework.registry import DEFAULT_REGISTRY
from tests.support.fake_backend import FakeBackendAdapter

FAKE_A_REQUIREMENTS_ENV = "LLM_FRAMEWORK_TEST_FAKE_A_REQUIREMENTS"


class _TestAdapter(FakeBackendAdapter):
    def __init__(self, name: str, requirements: tuple[str, ...]):
        self.name = name
        self.requirements = requirements


_FAKE_A = tuple(os.environ.get(FAKE_A_REQUIREMENTS_ENV, "dummy-a==1.0").split())

DEFAULT_REGISTRY.register(_TestAdapter("fake-a", _FAKE_A))
DEFAULT_REGISTRY.register(_TestAdapter("fake-b", ("dummy-b==1.0",)))
DEFAULT_REGISTRY.register(_TestAdapter("fake-c", ("dummy-missing==1.0",)))
