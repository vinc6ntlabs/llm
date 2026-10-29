"""输出脱敏：Framework 自身的输出中不出现 HF_TOKEN（需求 1.15）。

本模块只导入标准库。
"""

import io
import sys
from typing import Iterable, Sequence

_REPLACEMENT = "***"


def _occurrences(text: str, sub: str) -> list[int]:
    """sub 在 text 中每一处出现的起点，包括重叠的出现。"""
    starts = []
    start = text.find(sub)
    while start != -1:
        starts.append(start)
        start = text.find(sub, start + 1)
    return starts


def redact(text: str, token: str, protected: Iterable[str]) -> str:
    """把 text 中 token 的出现换成 ***。

    完全位于某个受保护值（其他 Config_Item 的生效值）的一处出现之内的 token 保持原样。
    两种出现重叠时，排除优先（见设计"发现的需求问题"第 1 条）。
    """
    if not token or token not in text:
        return text
    spans = [(start, start + len(value))
             for value in protected if token in value
             for start in _occurrences(text, value)]
    excluded = [False] * len(text)
    for start in _occurrences(text, token):
        end = start + len(token)
        if any(low <= start and end <= high for low, high in spans):
            continue
        for index in range(start, end):
            excluded[index] = True

    parts = []
    index = 0
    while index < len(text):
        if excluded[index]:
            while index < len(text) and excluded[index]:
                index += 1
            parts.append(_REPLACEMENT)
        else:
            end = index
            while end < len(text) and not excluded[end]:
                end += 1
            parts.append(text[index:end])
            index = end
    return "".join(parts)


class RedactingStream(io.TextIOBase):
    """包装一个文本流。每次 write() 先调用 redact()，其他操作转发给原来的流。"""

    def __init__(self, stream, token: str, protected: Sequence[str]):
        super().__init__()
        self._stream = stream
        self._token = token
        self._protected = tuple(protected)

    def write(self, s: str) -> int:
        self._stream.write(redact(s, self._token, self._protected))
        return len(s)

    def writable(self) -> bool:
        return True

    def flush(self) -> None:
        self._stream.flush()

    def isatty(self) -> bool:
        return self._stream.isatty()

    def fileno(self) -> int:
        return self._stream.fileno()

    @property
    def encoding(self):
        return self._stream.encoding

    @property
    def errors(self):
        return self._stream.errors


def install(token: str, protected: Sequence[str]) -> None:
    """HF_TOKEN 不为空时，把 sys.stdout 和 sys.stderr 换成脱敏包装流。

    不论 token 的长度都启用（设计决定 7）。之后新建的 logging.StreamHandler
    默认写到 sys.stderr，所以第三方库的日志也经过包装流。
    """
    if token.strip() == "":
        return
    sys.stdout = RedactingStream(sys.stdout, token, protected)
    sys.stderr = RedactingStream(sys.stderr, token, protected)
