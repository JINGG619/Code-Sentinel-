"""Technical debt detection patterns for Code Sentinel.

Each pattern is a callable that takes an AST node and returns an Issue or None.
"""

from __future__ import annotations

import ast
import dataclasses
import hashlib
import tokenize
from pathlib import Path
from typing import Callable, Optional


@dataclasses.dataclass
class Issue:
    """A detected technical debt issue."""

    pattern: str
    severity: str  # "low", "medium", "high", "critical"
    file: str
    line: int
    col: int = 0
    message: str = ""
    suggestion: str = ""
    fixable: bool = False
    snippet: str = ""


# ── Pattern registry ──────────────────────────────────────────────

_PATTERNS: dict[str, Callable] = {}


def register(name: str):
    """Decorator to register a detection pattern."""

    def wrapper(fn):
        _PATTERNS[name] = fn
        return fn

    return wrapper


def get_patterns() -> dict[str, Callable]:
    return dict(_PATTERNS)


# ── Detection patterns ────────────────────────────────────────────


@register("long-function")
def detect_long_function(node: ast.AST, source_lines: list[str], filepath: str) -> Optional[Issue]:
    """Flag functions/methods longer than 50 lines."""
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return None
    if node.body and hasattr(node.body[-1], "end_lineno") and node.body[-1].end_lineno:
        length = node.body[-1].end_lineno - node.lineno + 1
    else:
        length = (node.body[-1].lineno if node.body else node.lineno) - node.lineno + 1

    if length <= 50:
        return None

    return Issue(
        pattern="long-function",
        severity="medium",
        file=filepath,
        line=node.lineno,
        col=node.col_offset,
        message=f"函数 '{node.name}' 长达 {length} 行（阈值 50 行）",
        suggestion=f"建议将 '{node.name}' 拆分为 {length // 25} 个子函数，每个负责单一职责",
        fixable=False,
        snippet=_get_snippet(source_lines, node.lineno, min(length, 8)),
    )


@register("deep-nesting")
def detect_deep_nesting(node: ast.AST, source_lines: list[str], filepath: str) -> Optional[Issue]:
    """Flag code blocks nested deeper than 3 levels."""
    if not isinstance(node, (ast.If, ast.For, ast.While, ast.Try, ast.With, ast.AsyncFor, ast.AsyncWith)):
        return None

    nesting = _count_nesting(node)
    if nesting <= 3:
        return None

    return Issue(
        pattern="deep-nesting",
        severity="medium",
        file=filepath,
        line=node.lineno,
        col=node.col_offset,
        message=f"嵌套深度为 {nesting} 层（阈值 3 层）",
        suggestion="使用早返回(early return)、提取方法(extract method)或卫语句(guard clause)降低嵌套",
        fixable=False,
        snippet=_get_snippet(source_lines, node.lineno, min(nesting + 2, 6)),
    )


@register("too-many-params")
def detect_too_many_params(node: ast.AST, source_lines: list[str], filepath: str) -> Optional[Issue]:
    """Flag functions with more than 5 parameters."""
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return None

    params = [p for p in node.args.args if p.arg != "self" and p.arg != "cls"]
    if len(params) <= 5:
        return None

    param_names = ", ".join(p.arg for p in params)
    return Issue(
        pattern="too-many-params",
        severity="low",
        file=filepath,
        line=node.lineno,
        col=node.col_offset,
        message=f"函数 '{node.name}' 有 {len(params)} 个参数（阈值 5 个）: {param_names}",
        suggestion=f"考虑将相关参数封装为数据类(dataclass)或使用构建器模式",
        fixable=False,
        snippet=_get_snippet(source_lines, node.lineno, 4),
    )


@register("bare-except")
def detect_bare_except(node: ast.AST, source_lines: list[str], filepath: str) -> Optional[Issue]:
    """Flag bare 'except:' clauses (should specify exception type)."""
    if not isinstance(node, ast.ExceptHandler):
        return None

    if node.type is not None:
        return None

    return Issue(
        pattern="bare-except",
        severity="high",
        file=filepath,
        line=node.lineno,
        col=node.col_offset,
        message="使用了裸 except（未指定异常类型），会吞掉 KeyboardInterrupt 和 SystemExit",
        suggestion="改为 'except Exception as e:' 并记录日志，让系统异常正常传播",
        fixable=True,
        snippet=_get_snippet(source_lines, node.lineno, 3),
    )


@register("missing-docstring")
def detect_missing_docstring(node: ast.AST, source_lines: list[str], filepath: str) -> Optional[Issue]:
    """Flag public functions/classes without docstrings."""
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return None

    # Skip private/dunder except __init__
    if node.name.startswith("_") and node.name != "__init__":
        return None

    # Check if first statement is a docstring
    if (
        node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
        and isinstance(node.body[0].value.value, str)
    ):
        return None

    kind = "类" if isinstance(node, ast.ClassDef) else "函数"
    return Issue(
        pattern="missing-docstring",
        severity="low",
        file=filepath,
        line=node.lineno,
        col=node.col_offset,
        message=f"{kind} '{node.name}' 缺少文档字符串",
        suggestion=f"添加 docstring 描述{kind}的用途、参数和返回值",
        fixable=True,
        snippet=_get_snippet(source_lines, node.lineno, 3),
    )


@register("complex-condition")
def detect_complex_condition(node: ast.AST, source_lines: list[str], filepath: str) -> Optional[Issue]:
    """Flag if/while conditions with more than 3 boolean operators."""
    if not isinstance(node, (ast.If, ast.While)):
        return None

    ops = _count_bool_ops(node.test)
    if ops <= 3:
        return None

    return Issue(
        pattern="complex-condition",
        severity="medium",
        file=filepath,
        line=node.lineno,
        col=node.col_offset,
        message=f"条件表达式包含 {ops} 个布尔运算符，难以理解和测试",
        suggestion="将复杂条件提取为命名的布尔函数或变量，例如 is_eligible = ...",
        fixable=False,
        snippet=_get_snippet(source_lines, node.lineno, 3),
    )


@register("magic-number")
def detect_magic_number(node: ast.AST, source_lines: list[str], filepath: str) -> Optional[Issue]:
    """Flag unexplained numeric literals in function bodies."""
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return None

    issues = []
    for child in ast.walk(node):
        if isinstance(child, ast.Constant) and isinstance(child.value, (int, float)):
            val = child.value
            # Skip 0, 1, -1, True, False, None
            if val in (0, 1, -1, True, False, None):
                continue
            if hasattr(child, "lineno"):
                issues.append(
                    Issue(
                        pattern="magic-number",
                        severity="low",
                        file=filepath,
                        line=child.lineno,
                        col=child.col_offset,
                        message=f"魔法数字 {val} 出现在 '{node.name}' 函数中",
                        suggestion=f"将 {val} 提取为有意义的命名常量",
                        fixable=False,
                        snippet=_get_snippet(source_lines, child.lineno, 1),
                    )
                )

    # Return first issue found (scanner collects all by recursive walk)
    return None  # Handled via special walk in scanner


# ── Helpers ───────────────────────────────────────────────────────


def _count_nesting(node: ast.AST) -> int:
    """Count maximum nesting depth starting from node."""
    depth = 1
    max_child_depth = 1
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.If, ast.For, ast.While, ast.Try, ast.With, ast.AsyncFor, ast.AsyncWith)):
            child_depth = _count_nesting(child)
            max_child_depth = max(max_child_depth, 1 + child_depth)
    return max(depth, max_child_depth)


def _count_bool_ops(node: ast.AST) -> int:
    """Count boolean operators in an AST expression."""
    count = 0
    for child in ast.walk(node):
        if isinstance(child, (ast.BoolOp, ast.BinOp)):
            if isinstance(child, ast.BoolOp):
                count += len(child.values) - 1
            elif isinstance(child.op, (ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.Is, ast.IsNot, ast.In, ast.NotIn)):
                count += 1
    return count


def _get_snippet(lines: list[str], start: int, count: int) -> str:
    """Get a code snippet from source lines (1-indexed)."""
    if not lines:
        return ""
    end = min(start + count, len(lines) + 1)
    result = []
    for i in range(start, end):
        if 1 <= i <= len(lines):
            result.append(f"  {i:4d} | {lines[i - 1].rstrip()}")
    return "\n".join(result)
