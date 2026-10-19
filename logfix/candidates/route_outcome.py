"""Rule: Route handlers without outcome logs."""

import ast

from logfix.analysis.conventions import RepoConventions
from logfix.analysis.existing_logs import is_log_call
from logfix.analysis.index import FunctionInfo, ParsedModule
from logfix.candidates.models import Candidate, Pattern, generate_candidate_id

ROUTE_DECORATOR_MARKERS = {
    'route',
    'get',
    'post',
    'put',
    'delete',
    'patch',
    'api_view',
    'view_config',
    'shared_task',
    'task',
}

HTTP_ERROR_EXCEPTIONS = {
    'HTTPException',
    'NotFound',
    'BadRequest',
    'Unauthorized',
    'Forbidden',
    'ValidationError',
    'PermissionDenied',
    'Http404',
}

MIN_ERROR_STATUS = 400
MIN_TUPLE_LEN = 2
DEFAULT_ROUTE_RULE_SCORE = 0.85


def _is_route_or_task(fn: FunctionInfo) -> bool:
    """Check if function is decorated as a route or task."""
    for dec in fn.decorators:
        dec_lower = dec.lower()
        if any(marker in dec_lower for marker in ROUTE_DECORATOR_MARKERS):
            return True
    return False


def _function_has_any_log(
    fn: FunctionInfo,
    conventions: RepoConventions | None,
) -> bool:
    """Check if the function body contains any logging call."""
    for node in ast.walk(fn.node):
        if isinstance(node, ast.Call) and is_log_call(node, conventions):
            return True
    return False


def _is_error_exception(exc: ast.AST | None) -> bool:
    """Check if raised exception is an HTTP error."""
    if exc is None:
        return False
    if isinstance(exc, ast.Call):
        func = exc.func
        name = func.id if isinstance(func, ast.Name) else getattr(func, 'attr', '')
        return name in HTTP_ERROR_EXCEPTIONS
    if isinstance(exc, ast.Name):
        return exc.id in HTTP_ERROR_EXCEPTIONS
    return False


def _is_error_return(stmt: ast.Return) -> bool:
    """Check if return statement returns an HTTP error code."""
    val = stmt.value
    if val is None:
        return False

    if isinstance(val, ast.Tuple) and len(val.elts) >= MIN_TUPLE_LEN:
        second = val.elts[1]
        if isinstance(second, ast.Constant) and isinstance(second.value, int):
            return second.value >= MIN_ERROR_STATUS

    if isinstance(val, ast.Call):
        for kw in val.keywords:
            if (
                kw.arg == 'status_code'
                and isinstance(kw.value, ast.Constant)
                and isinstance(kw.value.value, int)
            ):
                return kw.value.value >= MIN_ERROR_STATUS

    return False


def _is_abort_call(stmt: ast.stmt) -> bool:
    """Check if statement is a call to abort."""
    if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
        func = stmt.value.func
        name = func.id if isinstance(func, ast.Name) else getattr(func, 'attr', '')
        return name == 'abort'
    return False


def _is_error_branch(stmt: ast.stmt) -> bool:
    """Check if a statement represents an error outcome in a route."""
    if isinstance(stmt, ast.Raise):
        return _is_error_exception(stmt.exc)
    if isinstance(stmt, ast.Return):
        return _is_error_return(stmt)
    return _is_abort_call(stmt)


def find_route_outcome_candidates(
    module: ParsedModule,
    conventions: RepoConventions | None = None,
) -> list[Candidate]:
    """Find route handlers with unlogged error outcomes."""
    if module.tree is None:
        return []

    candidates: list[Candidate] = []

    for fn in module.functions:
        if not _is_route_or_task(fn) or _function_has_any_log(fn, conventions):
            continue

        for stmt in ast.walk(fn.node):
            if isinstance(stmt, ast.stmt) and _is_error_branch(stmt):
                cand_id = generate_candidate_id(
                    file=module.path,
                    qualified_name=fn.qualified_name,
                    pattern=Pattern.ROUTE_NO_OUTCOME,
                    anchor_line=stmt.lineno,
                    anchor_key=f'error_outcome_{stmt.lineno}',
                )

                candidates.append(
                    Candidate(
                        id=cand_id,
                        file=module.path,
                        qualified_name=fn.qualified_name,
                        pattern=Pattern.ROUTE_NO_OUTCOME,
                        anchor_line=stmt.lineno,
                        position='before',
                        rule_score=DEFAULT_ROUTE_RULE_SCORE,
                    )
                )

    return candidates
