"""权限目录与后端校验点必须一一对应。

角色页的每个勾选框都来自 ``app.permissions.catalog``; 目录里的权限码必须在后端
某处被校验, 后端校验的权限码也必须在目录中声明 (否则无人能被授予) 。
"""

import ast
import re
from collections.abc import Iterable, Iterator
from pathlib import Path

from app.permissions.catalog import CATALOG_CODES

APP_ROOT = Path(__file__).resolve().parents[2] / "app"
CATALOG_FILE = APP_ROOT / "permissions" / "catalog.py"
CODE_PATTERN = re.compile(r"^[a-z_]+:[a-z_]+(:[a-z_]+)*$")
# 形如权限码但属于其他协议的字符串 (助手拒绝原因、提案类型、客户情报状态) 。
NON_PERMISSION_PREFIXES = ("refused:", "proposal:", "customer_intelligence:")
CHECK_CALLS = frozenset({"require_permission", "check_permission"})
SET_METHODS = frozenset({"intersection", "isdisjoint", "issubset", "issuperset"})


def _codes(node: ast.AST) -> Iterator[str]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        if CODE_PATTERN.match(node.value) and not node.value.startswith(NON_PERMISSION_PREFIXES):
            yield node.value
    elif isinstance(node, (ast.Set, ast.List, ast.Tuple)):
        for element in node.elts:
            yield from _codes(element)


def _call_name(node: ast.Call) -> str:
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return ""


def _checked_in_module(tree: ast.Module) -> Iterator[str]:
    for statement in tree.body:
        target = None
        if isinstance(statement, ast.AnnAssign) and isinstance(statement.target, ast.Name):
            target = statement.target.id
        elif isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            only = statement.targets[0]
            target = only.id if isinstance(only, ast.Name) else None
        if target and target.endswith("_PERMISSIONS") and isinstance(statement.value, ast.Dict):
            for value in statement.value.values:
                yield from _codes(value)

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = _call_name(node)
            if name in CHECK_CALLS or name in SET_METHODS:
                for arg in node.args:
                    yield from _codes(arg)
        elif isinstance(node, ast.Compare) and any(isinstance(op, (ast.In, ast.NotIn)) for op in node.ops):
            yield from _codes(node.left)
            for comparator in node.comparators:
                yield from _codes(comparator)
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitAnd):
            yield from _codes(node.left)
            yield from _codes(node.right)


def checked_codes(files: Iterable[Path]) -> set[str]:
    checked: set[str] = set()
    for path in files:
        checked.update(_checked_in_module(ast.parse(path.read_text(encoding="utf-8"))))
    return checked


def diff(catalog: Iterable[str], checked: Iterable[str]) -> tuple[list[str], list[str]]:
    """返回 (只在目录、后端未校验, 后端校验但目录未声明)。"""
    catalog_set, checked_set = set(catalog), set(checked)
    return sorted(catalog_set - checked_set), sorted(checked_set - catalog_set)


def _backend_files() -> list[Path]:
    return [path for path in APP_ROOT.rglob("*.py") if path != CATALOG_FILE]


def test_catalog_matches_backend_checks() -> None:
    catalog_only, checked_only = diff(CATALOG_CODES, checked_codes(_backend_files()))

    assert catalog_only == [], f"目录中的权限码在后端没有校验\uff1a{catalog_only}"
    assert checked_only == [], f"后端校验了目录未声明的权限码\uff1a{checked_only}"


def test_catalog_only_code_is_reported() -> None:
    injected = "customer:catalog_only_probe"

    catalog_only, checked_only = diff(
        CATALOG_CODES | {injected}, checked_codes(_backend_files())
    )

    assert injected in catalog_only
    assert checked_only == []
