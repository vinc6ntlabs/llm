"""测试入口：登记 Fake 适配器，然后运行生产代码的 app.main()（设计决定 4、5）。

用法：python tests/support/run_framework.py <Env_File 路径>

登记用公开的 AdapterRegistry.register()，不修改 Config_Loader、Model_Downloader 和
Start_Script（3.8）。停止流程的时间缩短为 1 秒和 3 秒，使端到端测试在 7.3 的时间预算内完成。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from llm_framework import app  # noqa: E402
from llm_framework.registry import DEFAULT_REGISTRY  # noqa: E402
from llm_framework.supervisor import Timeouts  # noqa: E402
from tests.support.fake_backend import FakeAltBackendAdapter, FakeBackendAdapter  # noqa: E402

DEFAULT_REGISTRY.register(FakeBackendAdapter())
DEFAULT_REGISTRY.register(FakeAltBackendAdapter())

if __name__ == "__main__":
    sys.exit(app.main(env_file=Path(sys.argv[1]),
                      timeouts=Timeouts(stop_grace_s=1.0, exit_deadline_s=3.0)))
