"""Auto-fix engine for safe, reversible code fixes."""

from __future__ import annotations

import ast
import difflib
import shutil
from pathlib import Path
from typing import Optional

from .patterns import Issue


class FixResult:
    """Result of applying fixes."""

    def __init__(self):
        self.fixed: list[str] = []
        self.skipped: list[str] = []
        self.failed: list[tuple[str, str]] = []
        self.backups: dict[str, str] = {}

    @property
    def total_fixed(self) -> int:
        return len(self.fixed)

    @property
    def total_skipped(self) -> int:
        return len(self.skipped)

    @property
    def total_failed(self) -> int:
        return len(self.failed)


def apply_fixes(issues: list[Issue], max_severity: str = "high", dry_run: bool = False) -> FixResult:
    """Apply auto-fixes for eligible issues.

    Args:
        issues: List of detected issues.
        max_severity: Maximum severity level to auto-fix (low < medium < high < critical).
        dry_run: If True, do not actually modify files.

    Returns:
        FixResult with details of what was fixed, skipped, or failed.
    """
    severity_order = {"low": 0, "medium": 1, "high": 2, "critical": 3}
    max_level = severity_order.get(max_severity, 1)

    result = FixResult()

    # Group fixable issues by file
    fixable = [
        i for i in issues if i.fixable and severity_order.get(i.severity, 99) <= max_level
    ]

    if not fixable:
        return result

    # Group by file
    by_file: dict[str, list[Issue]] = {}
    for issue in fixable:
        by_file.setdefault(issue.file, []).append(issue)

    for filepath, file_issues in by_file.items():
        _fix_file(filepath, file_issues, result, dry_run)

    return result


def _fix_file(filepath: str, issues: list[Issue], result: FixResult, dry_run: bool) -> None:
    """Apply fixes to a single file."""
    path = Path(filepath)
    if not path.exists():
        result.failed.append((filepath, "文件不存在"))
        return

    try:
        source = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        result.failed.append((filepath, str(e)))
        return

    # Create backup
    if not dry_run:
        backup_path = path.with_suffix(path.suffix + ".bak")
        shutil.copy2(path, backup_path)
        result.backups[filepath] = str(backup_path)

    lines = source.splitlines(keepends=True)

    try:
        for issue in sorted(issues, key=lambda i: i.line, reverse=True):
            lines = _apply_fix(lines, issue)
    except Exception as e:
        result.failed.append((filepath, f"修复异常: {e}"))
        return

    new_source = "".join(lines)

    if new_source == source:
        result.skipped.append(filepath)
        return

    if not dry_run:
        try:
            # Validate syntax
            ast.parse(new_source, filename=filepath)
            path.write_text(new_source, encoding="utf-8")
            result.fixed.append(filepath)
        except SyntaxError as e:
            result.failed.append((filepath, f"修复后语法错误: {e}"))
            # Restore from backup
            backup = result.backups.get(filepath)
            if backup and Path(backup).exists():
                shutil.copy2(backup, filepath)
    else:
        result.fixed.append(filepath)  # dry-run counts as "would fix"


def _apply_fix(lines: list[str], issue: Issue) -> list[str]:
    """Apply a single fix to source lines. Returns modified lines."""
    if issue.pattern == "bare-except":
        return _fix_bare_except(lines, issue)
    elif issue.pattern == "missing-docstring":
        return _fix_missing_docstring(lines, issue)
    return lines


def _fix_bare_except(lines: list[str], issue: Issue) -> list[str]:
    """Convert bare 'except:' to 'except Exception:'."""
    idx = issue.line - 1
    if idx < len(lines):
        stripped = lines[idx].strip()
        if stripped == "except:" or stripped.startswith("except:"):
            indent = lines[idx][: len(lines[idx]) - len(lines[idx].lstrip())]
            lines[idx] = f"{indent}except Exception:\n"
    return lines


def _fix_missing_docstring(lines: list[str], issue: Issue) -> list[str]:
    """Insert a template docstring after function/class definition."""
    idx = issue.line - 1
    if idx >= len(lines):
        return lines

    # Determine indentation from the first line of the definition
    original_line = lines[idx]
    indent = original_line[: len(original_line) - len(original_line.lstrip())]
    inner_indent = indent + "    "

    # Find the end of the function/class signature (where ':' is)
    # For multi-line signatures, the ':' may be on a later line
    sig_end = idx
    for i in range(idx, min(idx + 20, len(lines))):
        if ":" in lines[i]:
            sig_end = i
            break

    # Parse the definition to extract params (use first line for name)
    doc_lines = _generate_docstring(original_line, indent, inner_indent)
    if not doc_lines:
        return lines

    # Insert after the signature end line
    insert_idx = sig_end + 1
    new_lines = lines[:insert_idx] + doc_lines + lines[insert_idx:]
    return new_lines


def _generate_docstring(def_line: str, indent: str, inner_indent: str) -> list[str]:
    """Generate a template docstring for a function/class definition."""
    import re

    is_class = def_line.strip().startswith("class ")
    is_async = def_line.strip().startswith("async def ")
    is_def = def_line.strip().startswith("def ") or is_async

    if is_class:
        name = re.search(r"class\s+(\w+)", def_line)
        name_str = name.group(1) if name else "Unknown"
        return [
            f'{inner_indent}"""\n',
            f"{inner_indent}{name_str}\n",
            f"{inner_indent}\n",
            f'{inner_indent}"""\n',
        ]
    elif is_def:
        name = re.search(r"(?:async\s+)?def\s+(\w+)", def_line)
        name_str = name.group(1) if name else "Unknown"

        # Try to extract parameters
        params = re.findall(r"(\w+)(?:\s*[:=])", def_line)
        params = [p for p in params if p not in ("def", "async")]

        doc_parts = [f'{inner_indent}"""\n', f"{inner_indent}{name_str}\n"]
        if params:
            doc_parts.append(f"{inner_indent}\n")
            doc_parts.append(f"{inner_indent}Args:\n")
            for p in params[:5]:  # Max 5 params in template
                doc_parts.append(f"{inner_indent}    {p}: \n")
        doc_parts.append(f"{inner_indent}\n")
        doc_parts.append(f"{inner_indent}Returns:\n")
        doc_parts.append(f"{inner_indent}    \n")
        doc_parts.append(f'{inner_indent}"""\n')
        return doc_parts

    return []


def generate_diff(original: str, modified: str, filepath: str = "") -> str:
    """Generate a unified diff between original and modified source."""
    original_lines = original.splitlines(keepends=True)
    modified_lines = modified.splitlines(keepends=True)
    diff = difflib.unified_diff(
        original_lines,
        modified_lines,
        fromfile=f"a/{filepath}" if filepath else "a/original",
        tofile=f"b/{filepath}" if filepath else "b/modified",
    )
    return "".join(diff)
