"""生成只含元数据的 dummy wheel，供 start.sh 的测试用 pip 离线安装（设计 Testing Strategy
「start.sh 测试的环境」）。

wheel 中没有代码，只有 dist-info 元数据。pip 安装它时只写入元数据，所以安装结果可以用
importlib.metadata 检查（8.2），也不需要网络和构建工具（7.2）。
"""

import base64
import hashlib
import zipfile
from pathlib import Path
from typing import Sequence


def _record_line(path: str, data: bytes) -> str:
    digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
    return f"{path},sha256={digest},{len(data)}"


def make_wheel(directory: Path, name: str, version: str,
               requires: Sequence[str] = ()) -> Path:
    """在 directory 中生成 name==version 的 wheel，Requires-Dist 为 requires，返回文件路径。"""
    dist = name.replace("-", "_")
    info = f"{dist}-{version}.dist-info"
    metadata = "".join(
        ["Metadata-Version: 2.1\n", f"Name: {name}\n", f"Version: {version}\n"]
        + [f"Requires-Dist: {req}\n" for req in requires]).encode()
    wheel = (b"Wheel-Version: 1.0\nGenerator: llm-framework-tests\n"
             b"Root-Is-Purelib: true\nTag: py3-none-any\n")
    files = {f"{info}/METADATA": metadata, f"{info}/WHEEL": wheel}
    record = "".join(_record_line(path, data) + "\n" for path, data in files.items())
    record += f"{info}/RECORD,,\n"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{dist}-{version}-py3-none-any.whl"
    with zipfile.ZipFile(path, "w") as archive:
        for name_in_zip, data in files.items():
            archive.writestr(name_in_zip, data)
        archive.writestr(f"{info}/RECORD", record)
    return path
