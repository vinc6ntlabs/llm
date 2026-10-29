"""Config_Loader：读取并校验 Config_Item（需求 1.8 至 1.19）。

本模块只导入标准库。start.sh 第 (4) 步在安装依赖之前就要使用它。
"""

import ipaddress
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

# llm_framework 包的上一级目录，即项目根目录。install_info 和 app 共用。
PROJECT_ROOT = Path(__file__).resolve().parent.parent

# 与 Env_Example 中的顺序相同（1.2、1.16）。
CONFIG_KEYS = ("HF_TOKEN", "HF_ENDPOINT", "HF_HOME", "MODEL_ID",
               "BACKEND", "BACKEND_ARGS", "HOST", "PORT")
DEFAULTS = {"HOST": "127.0.0.1", "PORT": "8000"}

_PREFIX = "[llm-framework] 配置错误："
_KEY_RE = re.compile(r"[A-Za-z0-9_]+")
_DIGITS_RE = re.compile(r"[0-9]+")
_IPV4_PART_RE = re.compile(r"0|[1-9][0-9]{0,2}")


class ConfigError(Exception):
    """配置错误。messages 中每一项是一行完整的错误信息。"""

    def __init__(self, messages: list[str]):
        self.messages = list(messages)
        super().__init__("\n".join(self.messages))


class EnvSyntaxError(ConfigError):
    """Env_File 中有无效行（1.18）或不是有效的 UTF-8（1.8）。

    只带行号和原因类别，不带行的内容，所以错误信息中不会出现 HF_TOKEN。
    """

    def __init__(self, problems: list[tuple[int, str]]):
        self.problems = list(problems)
        super().__init__([f"{_PREFIX}.env 第 {line} 行无效（{reason}）。"
                          for line, reason in self.problems])


@dataclass(frozen=True)
class Config:
    """8 个 Config_Item 的生效值。HOST、PORT 为空时已换成默认值。"""

    values: Mapping[str, str]

    @property
    def port_number(self) -> int:
        return int(self.values["PORT"])

    @property
    def hf_token(self) -> str:
        return self.values["HF_TOKEN"]

    @property
    def hf_endpoint(self) -> str:
        return self.values["HF_ENDPOINT"]

    @property
    def hf_home(self) -> str:
        return self.values["HF_HOME"]

    @property
    def model_id(self) -> str:
        return self.values["MODEL_ID"]

    @property
    def backend(self) -> str:
        return self.values["BACKEND"]

    @property
    def backend_args(self) -> str:
        return self.values["BACKEND_ARGS"]

    @property
    def host(self) -> str:
        # 校验 HOST 时用的是去掉两端空白的值，这里返回同一个值。
        return self.values["HOST"].strip()


def _is_empty(value) -> bool:
    return value is None or value.strip() == ""


def parse_env_text(text: str) -> dict[str, str]:
    """按 1.8 的规则解析 Env_File 的文本。有无效行时抛出 EnvSyntaxError（1.18）。"""
    result: dict[str, str] = {}
    problems: list[tuple[int, str]] = []
    for number, line in enumerate(text.split("\n"), start=1):
        stripped = line.strip()
        if stripped == "" or stripped.startswith("#"):
            continue
        if "=" not in line:
            problems.append((number, '缺少 "="'))
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if key == "":
            problems.append((number, "KEY 为空"))
            continue
        if not _KEY_RE.fullmatch(key):
            problems.append((number, "KEY 含有英文字母、数字和下划线以外的字符"))
            continue
        if value[:1] in ('"', "'"):
            quote = value[0]
            inner = value[1:-1]
            if len(value) < 2 or value[-1] != quote or quote in inner:
                problems.append((number, "引号不匹配"))
                continue
            value = inner
        result[key] = value
    if problems:
        raise EnvSyntaxError(problems)
    return result


def _is_ipv4(value: str) -> bool:
    parts = value.split(".")
    return len(parts) == 4 and all(
        _IPV4_PART_RE.fullmatch(part) and int(part) <= 255 for part in parts)


def is_valid_host(value: str) -> bool:
    """value 是 1.19 定义的 IPv4 地址或不带区域标识的 IPv6 地址时为真。"""
    if "%" in value:
        return False
    if _is_ipv4(value):
        return True
    try:
        ipaddress.IPv6Address(value)
    except ValueError:
        return False
    return True


def _is_valid_port(value: str) -> bool:
    if not _DIGITS_RE.fullmatch(value):
        return False
    significant = value.lstrip("0")
    return len(significant) <= 5 and 1 <= int(significant or "0") <= 65535


def resolve(file_values: Mapping[str, str], environ: Mapping[str, str]) -> Config:
    """按 1.9 至 1.13、1.16、1.17、1.19 得到生效值。一次报告全部值错误。"""
    values: dict[str, str] = {}
    for key in CONFIG_KEYS:
        if key in environ:
            values[key] = environ[key]
        else:
            values[key] = file_values.get(key, "")

    errors: list[str] = []
    for key in ("MODEL_ID", "BACKEND"):
        if _is_empty(values[key]):
            errors.append(f"{_PREFIX}{key} 为空。")
    if not _is_empty(values["PORT"]) and not _is_valid_port(values["PORT"]):
        errors.append(f"{_PREFIX}PORT 的值无效：{values['PORT']}"
                      "（需要 1 至 65535 之间的整数）。")
    if not _is_empty(values["HOST"]) and not is_valid_host(values["HOST"].strip()):
        errors.append(f"{_PREFIX}HOST 的值无效：{values['HOST']}"
                      "（需要 IPv4 或 IPv6 地址）。")
    if errors:
        raise ConfigError(errors)

    for key, default in DEFAULTS.items():
        if _is_empty(values[key]):
            values[key] = default
    return Config(values=values)


def load_config(env_file: Path, environ: Mapping[str, str]) -> Config:
    """按 UTF-8 读取 Env_File 并得到生效值。Env_File 不存在时只用环境变量。"""
    env_file = Path(env_file)
    file_values: dict[str, str] = {}
    if env_file.exists():
        data = env_file.read_bytes()
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            line = data[:exc.start].count(b"\n") + 1
            raise EnvSyntaxError([(line, "不是有效的 UTF-8 编码")]) from None
        file_values = parse_env_text(text)
    return resolve(file_values, environ)


def format_effective_config(cfg: Config) -> list[str]:
    """为每个 Config_Item 生成一行 KEY=生效值。HF_TOKEN 不为空时显示 ***（1.14）。"""
    lines = []
    for key in CONFIG_KEYS:
        value = cfg.values[key]
        if key == "HF_TOKEN":
            value = "" if _is_empty(value) else "***"
        lines.append(f"{key}={value}")
    return lines
