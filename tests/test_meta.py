"""测试覆盖检查（需求 7.6）。

从 requirements.md 读取需求 1 至 5 和需求 8 的全部验收标准编号，用 ast 读取
tests/test_*.py 中全部测试函数的 docstring，只从 docstring 开头的「验证 需求号.条号、…：」读取编号，
检查每条验收标准都至少出现在一个测试的这一部分中。
"""

import ast
import re

from tests.conftest import PROJECT_ROOT

REQUIREMENTS = PROJECT_ROOT / ".kiro" / "specs" / "llm-execution-framework" / "requirements.md"
TESTS_DIR = PROJECT_ROOT / "tests"
# 需求 6 的 README 内容和需求 7 的测试结构不全由单个测试函数覆盖（设计「覆盖矩阵」）。
CHECKED_REQUIREMENTS = (1, 2, 3, 4, 5, 8)
# 测试 docstring 的开头部分，例如「验证 3.4、3.5：」。只从这里读取编号（原因见测试的 docstring）。
_LEAD = re.compile(r"验证 (\d+\.\d+(?:、\d+\.\d+)*)：")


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
    """验证 7.6：每个测试函数的 docstring 都以「验证 需求号.条号、…：」开头（例如「验证 3.4、3.5：」），
    这一部分写出它验证的全部验收标准编号；全部测试的这些编号的并集包含需求 1 至 5 和需求 8 的每一条
    验收标准。只能用外网验证的 1.5 由 tests/test_integration.py 覆盖（7.6 允许），它的 docstring 也在
    检查范围内。

    docstring 中的编号是验收标准与测试之间唯一的对应关系。没有编号的测试，评审时不知道它保护哪条规则；
    某条验收标准没有任何测试时，改坏这条规则的修改不会被 pytest 发现。失败信息列出缺少的编号。

    版本号不能算作编号：两段式的版本号（例如 Python 3.14）与 `需求号.条号` 的写法相同，只看数字不能
    区分它们。docstring 开头之后说明原因的文字中有版本号，也有对其他验收标准的引用。把这些数字算作
    编号时，没有测试的验收标准也被当作已覆盖，这个检查就发现不了缺少的测试。例如
    test_start_script.py 的 docstring 中有 Python 版本范围「3.11 至 3.14」，按整个 docstring 读取编号时，
    3.14 在还没有测试时就被当作已覆盖。所以只从开头这一部分读取编号，这一部分只能有编号和「、」。
    """
    criteria = _criteria()
    # requirements.md 的格式变化会使上面的解析什么也读不到，这时检查会空洞地通过。
    assert {"1.1", "1.19", "2.15", "3.13", "4.15", "5.10", "8.7"} <= criteria
    functions = _test_functions()
    assert functions

    leads = [(f"{file}::{name}", _LEAD.match(doc or "")) for file, name, doc in functions]
    without_lead = [test for test, lead in leads if not lead]
    assert without_lead == [], "以下测试的 docstring 不以「验证 需求号.条号、…：」开头"

    covered = {number for _, lead in leads for number in lead.group(1).split("、")}
    missing = sorted(criteria - covered, key=lambda c: tuple(map(int, c.split("."))))
    assert missing == [], ("以下验收标准没有出现在任何测试 docstring 开头的「验证 …：」中："
                           f"{', '.join(missing)}")
