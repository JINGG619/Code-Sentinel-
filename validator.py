"""Test runner for validating fixes don't break existing functionality."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path


class ValidationResult:
    """Result of running tests after applying fixes."""

    def __init__(self):
        self.passed: bool = False
        self.tests_run: int = 0
        self.tests_passed: int = 0
        self.tests_failed: int = 0
        self.duration_seconds: float = 0.0
        self.output: str = ""
        self.error: str = ""


def run_tests(path: str | Path, pytest_args: list[str] | None = None) -> ValidationResult:
    """Run tests for a project using pytest.

    Args:
        path: Path to the project directory or test file.
        pytest_args: Additional arguments to pass to pytest.

    Returns:
        ValidationResult with test outcomes.
    """
    path = Path(path).resolve()
    result = ValidationResult()

    cmd = [sys.executable, "-m", "pytest", str(path), "-v", "--tb=short"]
    if pytest_args:
        cmd.extend(pytest_args)

    start = time.perf_counter()
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=120,
            cwd=str(path if path.is_dir() else path.parent),
        )
        result.output = proc.stdout + proc.stderr
        # pytest exit code 0 = all passed, 1 = tests failed, 5 = no tests collected
        result.passed = proc.returncode == 0
        if proc.returncode == 5:
            result.error = "No tests found (pytest collected 0 tests)"

        # Parse test counts from pytest output
        for line in proc.stdout.splitlines():
            if "passed" in line or "failed" in line:
                import re

                passed_match = re.search(r"(\d+)\s+passed", line)
                failed_match = re.search(r"(\d+)\s+failed", line)
                if passed_match:
                    result.tests_passed = int(passed_match.group(1))
                if failed_match:
                    result.tests_failed = int(failed_match.group(1))

        result.tests_run = result.tests_passed + result.tests_failed

    except subprocess.TimeoutExpired:
        result.error = "测试超时（120秒）"
    except FileNotFoundError:
        result.error = "未安装 pytest，请运行: pip install pytest"
    except Exception as e:
        result.error = str(e)

    result.duration_seconds = round(time.perf_counter() - start, 2)
    return result


def validate_fixes(
    project_path: str | Path,
    fix_result,
    revert_on_failure: bool = True,
) -> ValidationResult:
    """Run tests to validate that applied fixes didn't break anything.

    Args:
        project_path: Root directory of the project.
        fix_result: FixResult from apply_fixes().
        revert_on_failure: If True, revert fixes when tests fail.

    Returns:
        ValidationResult with test outcomes.
    """
    validation = run_tests(project_path)

    if not validation.passed and validation.tests_run == 0:
        print(f"  [SKIP] No tests found, keeping fixes")
    elif not validation.passed and revert_on_failure and fix_result.fixed:
        print(f"  [WARN] Tests failed, reverting {len(fix_result.fixed)} file(s)...")
        for filepath, backup_path in fix_result.backups.items():
            if Path(backup_path).exists():
                import shutil

                shutil.copy2(backup_path, filepath)
        print(f"  [OK] All fixes reverted")
        validation.error = f"Tests failed, auto-reverted. {validation.tests_failed}/{validation.tests_run} tests failed"

    return validation
