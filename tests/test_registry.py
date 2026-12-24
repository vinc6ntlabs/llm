"""Adapter_Registry 的测试（需求 3.1、3.2、3.3、3.8、3.11）。"""

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from llm_framework.backends.basalt_adapter import BasaltAdapter
from llm_framework.backends.muse_adapter import MuseAdapter
from llm_framework.backends.transformers_adapter import TransformersAdapter
from llm_framework.backends.vllm_adapter import VllmAdapter
from llm_framework.registry import (
    DEFAULT_REGISTRY,
    AdapterRegistry,
    DuplicateAdapterError,
    UnknownBackendError,
)

# 含大小写变体的小集合，使重复登记和大小写不同的查询经常出现。
_NAMES = st.sampled_from(["vllm", "VLLM", "Vllm", "fake", "Fake", "fake-alt"])


class _Adapter:
    requirements = ()

    def __init__(self, name):
        self.name = name

    def launch_spec(self, model_dir, model_id, port, backend_args):
        raise NotImplementedError


# Feature: llm-execution-framework, Property 10: 登记表行为与字典模型一致
@settings(max_examples=100)
@given(ops=st.lists(st.tuples(st.sampled_from(["register", "get"]), _NAMES), max_size=20))
def test_property_10_registry_matches_dict_model(ops):
    """验证 3.2、3.3、3.8、3.11：每个名称第一次登记成功，同名的再次登记失败且保留原适配器；
    get 只返回名称完全相同（区分大小写）的适配器，否则错误中含查询的名称和全部已登记名称。

    BACKEND 选错适配器会启动用户没有选择的 Backend；同名登记覆盖原适配器时，
    新增的适配器会悄悄替换已有的 Backend；错误中没有已登记的名称时，用户不知道该填什么。
    """
    registry = AdapterRegistry()
    model = {}
    for op, name in ops:
        if op == "register":
            adapter = _Adapter(name)
            if name in model:
                with pytest.raises(DuplicateAdapterError) as info:
                    registry.register(adapter)
                assert name in str(info.value)
            else:
                registry.register(adapter)
                model[name] = adapter
        elif name in model:
            assert registry.get(name) is model[name]
        else:
            with pytest.raises(UnknownBackendError) as info:
                registry.get(name)
            message = str(info.value)
            assert "BACKEND" in message
            assert name in message
            assert all(known in message for known in model)
        assert registry.names() == sorted(model)


def test_default_registry_has_production_backends():
    """验证 3.1：默认登记表包含 basalt、llama、muse、vllm 和 transformers，名称分别对应原生 Basalt、llama.cpp、
    stort0/muse、vLLM 和 Transformers 的适配器。

    用户在 `.env` 中可以填写登记的后端名称；多登记或少登记一个，README、start.sh 的安装内容
    和用户的选择就会不一致。
    """
    assert DEFAULT_REGISTRY.names() == ["basalt", "llama", "muse", "transformers", "vllm"]
    assert isinstance(DEFAULT_REGISTRY.get("basalt"), BasaltAdapter)
    assert isinstance(DEFAULT_REGISTRY.get("muse"), MuseAdapter)
    assert isinstance(DEFAULT_REGISTRY.get("vllm"), VllmAdapter)
    assert isinstance(DEFAULT_REGISTRY.get("transformers"), TransformersAdapter)
