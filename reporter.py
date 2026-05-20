"""Report generator for Code Sentinel scan results."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from .fixer import FixResult
from .scanner import ScanResult
from .validator import ValidationResult


def generate_markdown(
    scan_result: ScanResult,
    fix_result: FixResult | None = None,
    validation: ValidationResult | None = None,
) -> str:
    """Generate a Markdown report from scan/fix/validation results."""

    lines = []
    lines.append("# 🛡️ Code Sentinel 代码质量报告")
    lines.append("")
    lines.append(f"**生成时间**: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}")
    lines.append(f"**扫描文件**: {scan_result.files_scanned} 个")
    lines.append(f"**扫描行数**: {scan_result.lines_scanned} 行")
    lines.append(f"**发现问题**: {scan_result.total_count} 个")
    lines.append("")

    # Severity distribution
    lines.append("## 📊 问题严重度分布")
    lines.append("")
    lines.append("| 严重度 | 数量 | 占比 |")
    lines.append("|--------|------|------|")
    by_sev = scan_result.by_severity
    total = max(scan_result.total_count, 1)
    sev_order = ["critical", "high", "medium", "low"]
    sev_emoji = {"critical": "🔴", "high": "🟠", "medium": "🟡", "low": "🔵"}
    for sev in sev_order:
        count = len(by_sev.get(sev, []))
        pct = count / total * 100
        lines.append(f"| {sev_emoji.get(sev, '')} {sev} | {count} | {pct:.1f}% |")
    lines.append("")

    # Pattern breakdown
    lines.append("## 🔍 问题类型分布")
    lines.append("")
    lines.append("| 模式 | 数量 | 说明 |")
    lines.append("|------|------|------|")
    pattern_desc = {
        "long-function": "函数过长",
        "deep-nesting": "嵌套过深",
        "too-many-params": "参数过多",
        "bare-except": "裸except",
        "missing-docstring": "缺少文档",
        "complex-condition": "复杂条件",
        "magic-number": "魔法数字",
    }
    by_pat = scan_result.by_pattern
    for pat, desc in pattern_desc.items():
        count = len(by_pat.get(pat, []))
        if count > 0:
            lines.append(f"| `{pat}` | {count} | {desc} |")
    lines.append("")

    # Issues detail
    lines.append("## 📋 问题详情")
    lines.append("")
    for sev in sev_order:
        issues = by_sev.get(sev, [])
        if not issues:
            continue
        lines.append(f"### {sev_emoji.get(sev, '')} {sev.upper()} ({len(issues)} 个)")
        lines.append("")
        for i, issue in enumerate(issues, 1):
            lines.append(f"**{i}. [{issue.pattern}] {issue.file}:{issue.line}**")
            lines.append(f"")
            lines.append(f"> {issue.message}")
            lines.append(f"")
            lines.append(f"💡 **建议**: {issue.suggestion}")
            if issue.snippet:
                lines.append(f"")
                lines.append(f"```python")
                lines.append(issue.snippet)
                lines.append(f"```")
            lines.append("")
            lines.append("---")
            lines.append("")

    # Fix summary
    if fix_result:
        lines.append("## 🔧 自动修复结果")
        lines.append("")
        lines.append(f"- ✅ 已修复: {fix_result.total_fixed} 个文件")
        lines.append(f"- ⏭️ 已跳过: {fix_result.total_skipped} 个文件")
        lines.append(f"- ❌ 修复失败: {fix_result.total_failed} 个文件")
        lines.append("")
        if fix_result.failed:
            lines.append("### 失败详情")
            for filepath, reason in fix_result.failed:
                lines.append(f"- **{filepath}**: {reason}")
            lines.append("")

    # Validation summary
    if validation:
        lines.append("## ✅ 验证结果")
        lines.append("")
        if validation.error:
            lines.append(f"### 验证失败")
            lines.append(f"")
            lines.append(f"> {validation.error}")
        else:
            lines.append(f"| 指标 | 值 |")
            lines.append(f"|------|-----|")
            lines.append(f"| 测试通过 | {'✅' if validation.passed else '❌'} |")
            lines.append(f"| 测试总数 | {validation.tests_run} |")
            lines.append(f"| 通过 | {validation.tests_passed} |")
            lines.append(f"| 失败 | {validation.tests_failed} |")
            lines.append(f"| 耗时 | {validation.duration_seconds}s |")
        lines.append("")

    # Score
    lines.append("## 🏆 代码质量评分")
    lines.append("")
    score = _calculate_score(scan_result)
    grade = _score_to_grade(score)
    lines.append(f"**综合评分: {score}/100 ({grade})**")
    lines.append("")
    lines.append("| 维度 | 得分 | 说明 |")
    lines.append("|------|------|------|")
    dims = _score_dimensions(scan_result)
    for name, dim_score, note in dims:
        bar = "█" * (dim_score // 10) + "░" * (10 - dim_score // 10)
        lines.append(f"| {name} | {dim_score}/100 {bar} | {note} |")
    lines.append("")
    lines.append("---")
    lines.append(f"*Powered by Code Sentinel AI Agent*")

    return "\n".join(lines)


def generate_json(scan_result: ScanResult, fix_result: FixResult | None = None) -> str:
    """Generate JSON report."""
    data = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "scan": {
            "files_scanned": scan_result.files_scanned,
            "lines_scanned": scan_result.lines_scanned,
            "total_issues": scan_result.total_count,
            "fixable_issues": scan_result.fixable_count,
            "by_severity": {k: len(v) for k, v in scan_result.by_severity.items()},
            "by_pattern": {k: len(v) for k, v in scan_result.by_pattern.items()},
            "issues": [
                {
                    "pattern": i.pattern,
                    "severity": i.severity,
                    "file": i.file,
                    "line": i.line,
                    "message": i.message,
                    "suggestion": i.suggestion,
                    "fixable": i.fixable,
                }
                for i in scan_result.issues
            ],
        },
        "score": _calculate_score(scan_result),
    }
    if fix_result:
        data["fix"] = {
            "fixed": fix_result.total_fixed,
            "skipped": fix_result.total_skipped,
            "failed": fix_result.total_failed,
        }
    return json.dumps(data, ensure_ascii=False, indent=2)


def _calculate_score(sr: ScanResult) -> int:
    """Calculate a code quality score (0-100)."""
    if sr.files_scanned == 0:
        return 100

    # Issues per 100 lines
    density = sr.total_count / max(sr.lines_scanned, 1) * 100

    # Severity weights
    weights = {"critical": 10, "high": 5, "medium": 2, "low": 1}
    weighted = sum(len(sr.by_severity.get(s, [])) * weights.get(s, 1) for s in weights)

    # Score calculation
    file_penalty = weighted / max(sr.files_scanned, 1) * 3
    raw = 100 - file_penalty - density * 2
    return max(0, min(100, round(raw)))


def _score_to_grade(score: int) -> str:
    if score >= 90:
        return "A (优秀)"
    elif score >= 75:
        return "B (良好)"
    elif score >= 60:
        return "C (及格)"
    elif score >= 40:
        return "D (较差)"
    else:
        return "F (差)"


def _score_dimensions(sr: ScanResult) -> list[tuple[str, int, str]]:
    """Score individual dimensions."""
    by_pat = sr.by_pattern
    dims = []

    # Maintainability
    long_funcs = len(by_pat.get("long-function", []))
    deep_nest = len(by_pat.get("deep-nesting", []))
    maintain = max(0, 100 - (long_funcs * 5 + deep_nest * 8))
    dims.append(("可维护性", maintain, f"{long_funcs} 长函数, {deep_nest} 深嵌套"))

    # Safety
    bare_excepts = len(by_pat.get("bare-except", []))
    safety = max(0, 100 - bare_excepts * 20)
    dims.append(("安全性", safety, f"{bare_excepts} 裸except"))

    # Documentation
    missing_docs = len(by_pat.get("missing-docstring", []))
    docs = max(0, 100 - missing_docs * 3)
    dims.append(("文档完整度", docs, f"{missing_docs} 缺失docstring"))

    # Complexity
    complex_conds = len(by_pat.get("complex-condition", []))
    too_many = len(by_pat.get("too-many-params", []))
    complexity = max(0, 100 - (complex_conds * 10 + too_many * 5))
    dims.append(("复杂度控制", complexity, f"{complex_conds} 复杂条件, {too_many} 多参函数"))

    # Magic numbers
    magic = len(by_pat.get("magic-number", []))
    clean = max(0, 100 - magic * 4)
    dims.append(("代码整洁度", clean, f"{magic} 魔法数字"))

    return dims
