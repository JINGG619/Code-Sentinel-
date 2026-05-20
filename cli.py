"""Command-line interface for Code Sentinel."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .fixer import apply_fixes
from .reporter import generate_json, generate_markdown
from .scanner import scan_path
from .validator import run_tests, validate_fixes


def main(argv: list[str] | None = None) -> int:
    """Main entry point."""
    parser = argparse.ArgumentParser(
        prog="sentinel",
        description="Code Sentinel - AI-Powered Code Quality Sentinel",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  sentinel scan ./src                    # Scan directory
  sentinel scan ./src --format json      # JSON output
  sentinel fix ./src                     # Scan and auto-fix
  sentinel fix ./src --dry-run           # Preview fixes
  sentinel report ./src                  # Generate Markdown report
  sentinel check ./src                   # Full pipeline: scan + fix + validate
        """,
    )

    subparsers = parser.add_subparsers(dest="command", help="Subcommand")

    # scan
    scan_parser = subparsers.add_parser("scan", help="Scan for technical debt")
    scan_parser.add_argument("path", help="File or directory path")
    scan_parser.add_argument("--format", choices=["text", "json", "markdown"], default="text")
    scan_parser.add_argument("--severity", default="low", help="Minimum severity to report")
    scan_parser.add_argument("-o", "--output", help="Output file path")

    # fix
    fix_parser = subparsers.add_parser("fix", help="Scan and auto-fix")
    fix_parser.add_argument("path", help="File or directory path")
    fix_parser.add_argument("--dry-run", action="store_true", help="Preview mode, no actual changes")
    fix_parser.add_argument("--max-severity", default="high", help="Max severity to auto-fix")
    fix_parser.add_argument("--no-backup", action="store_true", help="Do not create backup files")
    fix_parser.add_argument("-o", "--output", help="Output report path")

    # report
    report_parser = subparsers.add_parser("report", help="Generate full report")
    report_parser.add_argument("path", help="File or directory path")
    report_parser.add_argument("--format", choices=["markdown", "json"], default="markdown")
    report_parser.add_argument("--fix", action="store_true", help="Include auto-fix in report")
    report_parser.add_argument("-o", "--output", help="Output file path")

    # check (full pipeline)
    check_parser = subparsers.add_parser("check", help="Full scan+fix+validate pipeline")
    check_parser.add_argument("path", help="File or directory path")
    check_parser.add_argument("--no-fix", action="store_true", help="Scan only, no fix")
    check_parser.add_argument("--no-validate", action="store_true", help="Skip test validation")
    check_parser.add_argument("-o", "--output", help="Output report path")

    args = parser.parse_args(argv)

    if not args.command:
        parser.print_help()
        return 1

    if args.command == "scan":
        return _cmd_scan(args)
    elif args.command == "fix":
        return _cmd_fix(args)
    elif args.command == "report":
        return _cmd_report(args)
    elif args.command == "check":
        return _cmd_check(args)

    return 0


def _cmd_scan(args) -> int:
    """Handle scan command."""
    target = _resolve_path(args.path)
    print(f"[SCAN] Scanning: {target}")
    print()

    result = scan_path(target)

    if args.format == "json":
        output = generate_json(result)
    elif args.format == "markdown":
        output = generate_markdown(result)
    else:
        output = _format_text_output(result)

    if args.output:
        Path(args.output).write_text(output, encoding="utf-8")
        print(f"[OK] Report saved: {args.output}")
    else:
        print(output)

    _print_summary(result)
    return 0 if result.total_count == 0 else 1


def _cmd_fix(args) -> int:
    """Handle fix command."""
    target = _resolve_path(args.path)
    tag = " [DRY-RUN]" if args.dry_run else ""

    print(f"[SCAN] Scanning: {target}")
    scan_result = scan_path(target)
    print(f"      Found {scan_result.total_count} issues, {scan_result.fixable_count} fixable")

    if scan_result.fixable_count == 0:
        print("[OK] No auto-fixable issues found")
        return 0

    print(f"[FIX] Applying fixes{tag}...")
    fix_result = apply_fixes(scan_result.issues, max_severity=args.max_severity, dry_run=args.dry_run)

    print(f"      Fixed: {fix_result.total_fixed} | Skipped: {fix_result.total_skipped} | Failed: {fix_result.total_failed}")
    if fix_result.total_failed:
        for f, reason in fix_result.failed:
            print(f"      FAILED - {f}: {reason}")

    report = generate_markdown(scan_result, fix_result)
    if args.output:
        Path(args.output).write_text(report, encoding="utf-8")
        print(f"[OK] Report saved: {args.output}")

    return 0


def _cmd_report(args) -> int:
    """Handle report command."""
    target = _resolve_path(args.path)

    print(f"[REPORT] Generating: {target}")
    scan_result = scan_path(target)

    fix_result = None
    if args.fix:
        print("[FIX] Applying auto-fixes...")
        fix_result = apply_fixes(scan_result.issues)
        print(f"      Fixed {fix_result.total_fixed} files")

    if args.format == "json":
        output = generate_json(scan_result, fix_result)
    else:
        output = generate_markdown(scan_result, fix_result)

    if args.output:
        Path(args.output).write_text(output, encoding="utf-8")
        print(f"[OK] Saved: {args.output}")
    else:
        print(output)

    return 0


def _cmd_check(args) -> int:
    """Handle check command - full pipeline."""
    target = _resolve_path(args.path)

    print("=" * 60)
    print("  Code Sentinel - Full Pipeline Check")
    print("=" * 60)
    print()

    # Step 1: Scan
    print("[1/3] Scanning for technical debt...")
    scan_result = scan_path(target)
    print(f"      Files: {scan_result.files_scanned} | Lines: {scan_result.lines_scanned} | Issues: {scan_result.total_count}")
    print()

    # Step 2: Fix (if enabled)
    fix_result = None
    validation = None
    if not args.no_fix:
        print("[2/3] Auto-fixing...")
        fix_result = apply_fixes(scan_result.issues)
        print(f"      Fixed: {fix_result.total_fixed} | Skipped: {fix_result.total_skipped} | Failed: {fix_result.total_failed}")
        print()

        # Step 3: Validate
        if not args.no_validate and fix_result.total_fixed > 0:
            print("[3/3] Validating fixes...")
            validation = validate_fixes(str(target), fix_result)
            if validation.passed:
                print(f"      PASS ({validation.tests_passed}/{validation.tests_run})")
            elif validation.error:
                print(f"      FAIL - {validation.error}")
            else:
                print(f"      WARN - {validation.tests_passed}/{validation.tests_run} passed")
            print()
        else:
            print("[3/3] Skipping validation (no fixes or no tests)")
            print()
    else:
        print("[2/3] Skipping fixes")
        print("[3/3] Skipping validation")
        print()

    # Generate report
    report = generate_markdown(scan_result, fix_result, validation)
    if args.output:
        Path(args.output).write_text(report, encoding="utf-8")
        print(f"[OK] Full report: {args.output}")
    else:
        score = 0
        if scan_result.files_scanned > 0:
            from .reporter import _calculate_score, _score_to_grade
            score = _calculate_score(scan_result)
            grade = _score_to_grade(score)
            print(f"[SCORE] Code Quality: {score}/100 - {grade}")
        print()

    _print_summary(scan_result)
    return 0


def _resolve_path(path_str: str) -> Path:
    """Resolve and validate a path."""
    p = Path(path_str).expanduser().resolve()
    if not p.exists():
        print(f"[ERROR] Path not found: {p}")
        sys.exit(1)
    return p


def _print_summary(result) -> None:
    """Print a short summary line."""
    sev = result.by_severity
    parts = []
    for s in ["critical", "high", "medium", "low"]:
        c = len(sev.get(s, []))
        if c:
            parts.append(f"{s}={c}")
    print(f"\n[SUMMARY] Total: {result.total_count} issues ({', '.join(parts)}) | {result.fixable_count} fixable")


def _format_text_output(scan_result) -> str:
    """Format scan results as text."""
    lines = []
    lines.append(f"Files scanned: {scan_result.files_scanned} | Lines: {scan_result.lines_scanned}")
    lines.append(f"Issues found: {scan_result.total_count}")
    lines.append("")

    sev_labels = {"critical": "CRIT", "high": "HIGH", "medium": "MED ", "low": "LOW "}
    for issue in scan_result.issues:
        label = sev_labels.get(issue.severity, "???")
        tag = " [FIXABLE]" if issue.fixable else ""
        lines.append(f"[{label}] {issue.file}:{issue.line} [{issue.pattern}] {issue.message}{tag}")

    return "\n".join(lines)
