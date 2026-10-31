"""测试覆盖检查（需求 7.6）。

从 requirements.md 读取需求 1 至 5 和需求 8 的全部验收标准编号，用 ast 读取
tests/test_*.py 中全部测试函数的 docstring，检查每条验收标准都至少出现在一个 docstring 中。
"""

import ast
import re

from tests.conftest import PROJECT_ROOT

REQUIREMENTS = PROJECT_ROOT / ".kiro" / "specs" / "llm-execution-framework" / "requirements.md"
TESTS_DIR = PROJECT_ROOT / "tests"
# 需求 6 的 README 内容和需求 7 的测试结构不全由单个测试函数覆盖（设计「覆盖矩阵」）。
CHECKED_REQUIREMENTS = (1, 2, 3, 4, 5, 8)
# 只能用 127.0.0.1 以外的网络验证的验收标准（7.6 允许只由 Integration_Test 覆盖）：
# 1.5 要查询 Hugging Face Hub 上默认模型的元数据。它由 tests/test_integration.py（任务 20.1）覆盖。
INTEGRATION_ONLY = {"1.5"}
# `需求号.条号`。前后不能紧接数字或 `.`，所以 IP 地址（127.0.0.1）和版本号（0.32.0）不算编号。
_CRITERION = re.compile(r"(?<![\d.])(\d+)\.(\d+)(?![\d.])")


def _criteria() -> set[str]:
    """需求 1 至 5 和需求 8 的全部验收标准编号，例如 {"1.1", ..., "8.7"}。"""
    criteria = set()
    requirement = None
    for line in REQUIREMENTS.read_text(encoding="utf-8").split("\n"):
        heading = re.match(r"### Requirement (\d+):", line)
        if heading:
            requirement = int(heading.group(1))
            continue
        item = re.match(r"(\d+)\. ", line)
        if item and requirement in CHECKED_REQUIREMENTS:
            criteria.add(f"{requirement}.{item.group(1)}")
    return criteria


def _test_functions():
    """[(文件名, 函数名, docstring 或 None)]：pytest 收集的模块级 test 函数和 Test 类中的 test 方法。"""
    found = []
    for path in sorted(TESTS_DIR.glob("test_*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        nodes = list(tree.body)
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
                nodes.extend(node.body)
        for node in nodes:
            if (isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and node.name.startswith("test")):
                found.append((path.name, node.name, ast.get_docstring(node)))
    return found


def test_every_test_names_its_criteria_and_all_criteria_are_covered():
    """验证 7.6：每个测试函数都有 docstring 并写出至少一个 `需求号.条号` 编号；
    全部编号的并集包含需求 1 至 5 和需求 8 的每一条验收标准（INTEGRATION_ONLY 中的除外）。

    docstring 中的编号是验收标准与测试之间唯一的对应关系。没有编号的测试，评审时不知道它保护哪条规则；
    某条验收标准没有任何测试时，改坏这条规则的修改不会被 pytest 发现。失败信息列出缺少的编号。
    """
    criteria = _criteria()
    # requirements.md 的格式变化会使上面的解析什么也读不到，这时检查会空洞地通过。
    assert {"1.1", "1.19", "2.15", "3.13", "4.15", "5.10", "8.7"} <= criteria
    assert INTEGRATION_ONLY <= criteria
    criteria -= INTEGRATION_ONLY
    functions = _test_functions()
    assert functions

    without_number = [f"{file}::{name}" for file, name, doc in functions
                      if not doc or not _CRITERION.search(doc)]
    assert without_number == [], "以下测试的 docstring 没有写出验收标准编号"

    covered = {f"{a}.{b}" for _, _, doc in functions if doc
               for a, b in _CRITERION.findall(doc)}
    missing = sorted(criteria - covered, key=lambda c: tuple(map(int, c.split("."))))
    assert missing == [], f"以下验收标准没有出现在任何测试的 docstring 中：{', '.join(missing)}"
