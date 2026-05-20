"""AST-based code scanner that applies detection patterns to Python files."""

from __future__ import annotations

import ast
import tokenize
from pathlib import Path
from typing import Iterator

from .patterns import Issue, get_patterns, detect_magic_number


class ScanResult:
    """Result of a code scan."""

    def __init__(self):
        self.issues: list[Issue] = []
        self.files_scanned: int = 0
        self.lines_scanned: int = 0

    @property
    def by_severity(self) -> dict[str, list[Issue]]:
        result: dict[str, list[Issue]] = {"critical": [], "high": [], "medium": [], "low": []}
        for issue in self.issues:
            result.setdefault(issue.severity, []).append(issue)
        return result

    @property
    def by_pattern(self) -> dict[str, list[Issue]]:
        result: dict[str, list[Issue]] = {}
        for issue in self.issues:
            result.setdefault(issue.pattern, []).append(issue)
        return result

    @property
    def fixable_count(self) -> int:
        return sum(1 for i in self.issues if i.fixable)

    @property
    def total_count(self) -> int:
        return len(self.issues)


def scan_path(path: str | Path, ignore_patterns: list[str] | None = None) -> ScanResult:
    """Scan a file or directory for technical debt issues.

    Args:
        path: File or directory path to scan.
        ignore_patterns: Glob patterns for paths to ignore.

    Returns:
        ScanResult with all detected issues.
    """
    path = Path(path).resolve()
    ignore = set(ignore_patterns or [])
    ignore.update({"__pycache__", "*.pyc", ".git", ".tox", ".venv", "venv", "node_modules"})

    patterns = get_patterns()
    result = ScanResult()

    if path.is_file() and path.suffix == ".py":
        _scan_file(path, patterns, result)
        result.files_scanned = 1
    elif path.is_dir():
        py_files = _collect_python_files(path, ignore)
        for py_file in py_files:
            _scan_file(py_file, patterns, result)
            result.files_scanned += 1

    return result


def _collect_python_files(root: Path, ignore: set[str]) -> list[Path]:
    """Collect all .py files under root, respecting ignore patterns."""
    files: list[Path] = []
    for item in root.rglob("*.py"):
        if _should_ignore(item, ignore, root):
            continue
        files.append(item)
    return sorted(files)


def _should_ignore(path: Path, ignore_patterns: set[str], root: Path) -> bool:
    """Check if path should be ignored."""
    parts = path.relative_to(root).parts
    for part in parts:
        if part in ignore_patterns or part.startswith("."):
            return True
    return False


def _scan_file(filepath: Path, patterns: dict, result: ScanResult) -> None:
    """Scan a single Python file for issues."""
    try:
        source = filepath.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return

    source_lines = source.splitlines(keepends=True)
    result.lines_scanned += len(source_lines)

    try:
        tree = ast.parse(source, filename=str(filepath))
    except SyntaxError:
        result.issues.append(
            Issue(
                pattern="syntax-error",
                severity="critical",
                file=str(filepath),
                line=1,
                message="文件存在语法错误，无法解析AST",
                suggestion="修复语法错误后重新扫描",
                fixable=False,
            )
        )
        return

    # Apply detection patterns
    for node in ast.walk(tree):
        for name, pattern_fn in patterns.items():
            try:
                issue = pattern_fn(node, source_lines, str(filepath))
                if issue:
                    result.issues.append(issue)
            except Exception:
                pass  # Never let one pattern crash the scan

    # Magic-number needs special handling (pattern returns None, we collect here)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for child in ast.walk(node):
                if isinstance(child, ast.Constant) and isinstance(child.value, (int, float)):
                    val = child.value
                    if val in (0, 1, -1, True, False, None):
                        continue
                    if hasattr(child, "lineno"):
                        from .patterns import _get_snippet

                        result.issues.append(
                            Issue(
                                pattern="magic-number",
                                severity="low",
                                file=str(filepath),
                                line=child.lineno,
                                col=child.col_offset,
                                message=f"魔法数字 {val}",
                                suggestion=f"将 {val} 提取为有意义的命名常量",
                                fixable=False,
                                snippet=_get_snippet(source_lines, child.lineno, 1),
                            )
                        )
