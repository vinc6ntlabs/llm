"""Adapter_Registry：按名称登记和选择 Backend_Adapter（需求 3.1、3.2、3.3、3.8、3.11）。

本模块只导入标准库。start.sh 第 (4) 步在安装依赖之前就要使用它。
"""

from llm_framework.backends.basalt_adapter import BasaltAdapter
from llm_framework.backends.base import BackendAdapter
from llm_framework.backends.llama_adapter import LlamaAdapter
from llm_framework.backends.muse_adapter import MuseAdapter
from llm_framework.backends.transformers_adapter import TransformersAdapter
from llm_framework.backends.vllm_adapter import VllmAdapter


class DuplicateAdapterError(Exception):
    """名称已登记（3.11）。原来登记的 Backend_Adapter 保留。"""


class UnknownBackendError(Exception):
    """BACKEND 的值不等于任何已登记的名称（3.3）。"""


class AdapterRegistry:
    def __init__(self) -> None:
        self._adapters: dict[str, BackendAdapter] = {}

    def register(self, adapter: BackendAdapter) -> None:
        if adapter.name in self._adapters:
            raise DuplicateAdapterError(
                f"[llm-framework] Backend_Adapter 的名称已登记：{adapter.name}")
        self._adapters[adapter.name] = adapter

    def get(self, name: str) -> BackendAdapter:
        """按完全相同的字符串查找（区分大小写，3.2）。"""
        try:
            return self._adapters[name]
        except KeyError:
            raise UnknownBackendError(
                f"[llm-framework] 配置错误：BACKEND 的值没有对应的 Backend_Adapter：{name}"
                f"（已登记的名称：{', '.join(self.names())}）。") from None

    def names(self) -> list[str]:
        return sorted(self._adapters)


# Register production backends without importing runtime packages.
DEFAULT_REGISTRY = AdapterRegistry()
DEFAULT_REGISTRY.register(VllmAdapter())
DEFAULT_REGISTRY.register(TransformersAdapter())

DEFAULT_REGISTRY.register(LlamaAdapter())
DEFAULT_REGISTRY.register(MuseAdapter())
DEFAULT_REGISTRY.register(BasaltAdapter())
