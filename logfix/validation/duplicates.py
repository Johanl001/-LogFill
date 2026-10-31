"""Validator: checks for duplicate logging within adjacent statements in the same block."""

import ast

from logfix.analysis.conventions import RepoConventions
from logfix.analysis.existing_logs import is_log_call
from logfix.analysis.index import ParsedModule
from logfix.validation.models import CheckResult, Suggestion

PROXIMITY_LIMIT = 3


def _find_enclosing_body(tree: ast.AST, anchor_line: int) -> list[ast.stmt] | None:
    """Find the innermost statement list containing anchor_line.

    Returns the body list whose smallest enclosing statement has the
    tightest span around anchor_line, so nested blocks (e.g. a function
    inside a module) resolve to their own body rather than the module's.
    """
    best_body: list[ast.stmt] | None = None
    best_span = float('inf')

    for node in ast.walk(tree):
        for field in ('body', 'orelse', 'finalbody'):
            body_list = getattr(node, field, None)
            if not isinstance(body_list, list) or not body_list:
                continue
            for stmt in body_list:
                start = getattr(stmt, 'lineno', None)
                end = getattr(stmt, 'end_lineno', start)
                if start is None:
                    continue
                if start <= anchor_line <= (end or start):
                    span = (end or start) - start
                    if span < best_span:
                        best_span = span
                        best_body = body_list
                    break

    return best_body


def _has_log_call_near(
    body_list: list[ast.stmt], anchor_idx: int, conventions: RepoConventions | None
) -> tuple[bool, int]:
    """Check for log calls within PROXIMITY_LIMIT of anchor_idx."""
    start_idx = max(0, anchor_idx - PROXIMITY_LIMIT)
    end_idx = min(len(body_list), anchor_idx + PROXIMITY_LIMIT + 1)
    for check_idx in range(start_idx, end_idx):
        cand_stmt = body_list[check_idx]
        for sub in ast.walk(cand_stmt):
            if isinstance(sub, ast.Call) and is_log_call(sub, conventions):
                return True, getattr(sub, 'lineno', 0)
    return False, 0


def check_duplicates(
    _suggestion: Suggestion,
    module: ParsedModule,
    anchor_line: int,
    conventions: RepoConventions | None = None,
) -> CheckResult:
    """Verify that there is no existing log statement within 3 statements in the same block."""
    if module.tree is None:
        return CheckResult(check='duplicates', passed=True)

    body_list = _find_enclosing_body(module.tree, anchor_line)
    if body_list is None:
        return CheckResult(check='duplicates', passed=True)

    # Find the index of the statement at anchor_line
    anchor_idx = 0
    for idx, stmt in enumerate(body_list):
        start = getattr(stmt, 'lineno', None)
        end = getattr(stmt, 'end_lineno', start)
        if start is not None and start <= anchor_line <= (end or start):
            anchor_idx = idx
            break

    has_log, line_no = _has_log_call_near(body_list, anchor_idx, conventions)
    if has_log:
        return CheckResult(
            check='duplicates',
            passed=False,
            reason=(
                f'Duplicate logging: an existing log call was found '
                f'at line {line_no} within {PROXIMITY_LIMIT} statements.'
            ),
        )

    return CheckResult(check='duplicates', passed=True)
