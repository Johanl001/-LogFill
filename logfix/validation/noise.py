"""Validator: checks log noise caps and loop insertion restrictions."""

import ast

from logfix.analysis.index import ParsedModule
from logfix.validation.models import CheckResult, Suggestion

DEFAULT_MAX_LOGS_PER_FILE = 5
DEFAULT_MAX_LOGS_PER_PR = 40


def check_noise(
    suggestion: Suggestion,
    module: ParsedModule,
    anchor_line: int,
    pattern: str,
    file_suggestion_count: int = 0,
) -> CheckResult:
    """Verify that suggestion does not violate noise limits or hot-loop restrictions."""
    # 1. Per-file cap check
    if file_suggestion_count >= DEFAULT_MAX_LOGS_PER_FILE:
        return CheckResult(
            check='noise',
            passed=False,
            reason=(
                f'File logging cap reached: already has {file_suggestion_count} suggestions '
                f'(limit is {DEFAULT_MAX_LOGS_PER_FILE}).'
            ),
        )

    # 2. Hot-loop check
    if module.tree is not None:
        # Check if anchor_line is inside a loop
        for node in ast.walk(module.tree):
            if isinstance(node, (ast.For, ast.AsyncFor, ast.While)):
                loop_start = getattr(node, 'lineno', None)
                loop_end = getattr(node, 'end_lineno', loop_start)
                if loop_start is not None and loop_start <= anchor_line <= (loop_end or loop_start):
                    # It's inside a loop!
                    if pattern != 'retry_no_trace' and suggestion.level.lower() != 'debug':
                        return CheckResult(
                            check='noise',
                            passed=False,
                            reason=(
                                'Log insertion inside loops is forbidden to prevent noise and '
                                'performance overhead (permitted only for pattern "retry_no_trace" '
                                'or level "debug").'
                            ),
                        )

    return CheckResult(check='noise', passed=True)
