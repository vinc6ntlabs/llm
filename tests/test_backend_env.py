"""backend_env 的测试（需求 3.14）。

只写示例测试，不写属性测试：backend_env 把 VLLM_NO_USAGE_STATS 和 DO_NOT_TRACK 设为常量 "1"，
结果不随输入的值变化，几个有代表性的输入就能发现错误（设计 Testing Strategy「3.14、6.14 的测试」）。
Backend_Process 实际得到的值由 test_framework_e2e.py::test_backend_gets_local_files_and_raw_args 检查。
"""

import pytest

from llm_framework.supervisor import backend_env

STATS_VARS = ("VLLM_NO_USAGE_STATS", "DO_NOT_TRACK")


@pytest.mark.parametrize("environ", [
    {},
    {"VLLM_NO_USAGE_STATS": "", "DO_NOT_TRACK": ""},
    {"VLLM_NO_USAGE_STATS": "0", "DO_NOT_TRACK": "0"},
    {"VLLM_NO_USAGE_STATS": "false", "DO_NOT_TRACK": "false"},
    {"VLLM_NO_USAGE_STATS": "1", "DO_NOT_TRACK": "1"},
    {"VLLM_DO_NOT_TRACK": "0"},
], ids=["unset", "empty", "0", "false", "1", "only-VLLM_DO_NOT_TRACK=0"])
def test_backend_env_turns_off_vllm_usage_stats(environ):
    """验证 3.14：Framework 的环境变量中这两个变量没有设置、为空字符串、为 0、为 false、为 1，
    或只有 VLLM_DO_NOT_TRACK=0 时，backend_env 的结果中 VLLM_NO_USAGE_STATS 和 DO_NOT_TRACK 都是 "1"。

    用户的环境中可能有这些变量的任意值。Framework 要覆盖它们，Backend 运行期间才不向
    stats.vllm.ai 发送数据。VLLM_DO_NOT_TRACK=0 时 vLLM 不读取 DO_NOT_TRACK，只有
    VLLM_NO_USAGE_STATS=1 能关闭统计，所以这种输入也要得到 VLLM_NO_USAGE_STATS=1。
    """
    env = backend_env(environ, "")
    assert {key: env.get(key) for key in STATS_VARS} == {key: "1" for key in STATS_VARS}
