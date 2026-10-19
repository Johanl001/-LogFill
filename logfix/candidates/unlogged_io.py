"""Rule: Unlogged I/O failure detector."""

import ast
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

from logfix.analysis.conventions import RepoConventions
from logfix.analysis.existing_logs import is_log_call
from logfix.analysis.index import FunctionInfo, ParsedModule
from logfix.candidates.models import Candidate, Pattern, generate_candidate_id

_CONFIG_PATH = Path(__file__).parent / 'io_apis.yml'
DEFAULT_IO_TRY_SCORE = 0.90
DEFAULT_BARE_IO_SCORE = 0.70


def _load_io_apis() -> dict[str, set[str]]:
    """Load known I/O APIs from YAML configuration."""
    if not _CONFIG_PATH.exists():
        return {'modules': set(), 'functions': {'open'}, 'methods': set()}

    try:
        content = _CONFIG_PATH.read_text(encoding='utf-8')
        raw: dict[str, Any] = yaml.safe_load(content) or {}
        return {
            'modules': set(raw.get('modules', [])),
            'functions': set(raw.get('functions', [])),
            'methods': set(raw.get('methods', [])),
        }
    except Exception:
        return {'modules': set(), 'functions': {'open'}, 'methods': set()}


_IO_APIS = _load_io_apis()


def _is_io_call(call: ast.Call) -> bool:
    """Check if a call is an invocation of a known I/O API."""
    func = call.func

    if isinstance(func, ast.Name):
        return func.id in _IO_APIS['functions']

    if isinstance(func, ast.Attribute):
        if func.attr in _IO_APIS['methods']:
            return True

        if isinstance(func.value, ast.Name) and func.value.id in _IO_APIS['modules']:
            return True

    return False


def _contains_io_call(statements: list[ast.stmt]) -> bool:
    """Check if any statement in a block performs an I/O call."""
    for stmt in statements:
        for node in ast.walk(stmt):
            if isinstance(node, ast.Call) and _is_io_call(node):
                return True
    return False


def _handler_has_log(handler: ast.ExceptHandler, conventions: RepoConventions | None) -> bool:
    """Check if exception handler already contains a logging statement."""
    for stmt in handler.body:
        for node in ast.walk(stmt):
            if isinstance(node, ast.Call) and is_log_call(node, conventions):
                return True
    return False


def _is_route_or_task(fn: FunctionInfo) -> bool:
    """Check if function is decorated as a web route or background task."""
    route_keywords = {'route', 'get', 'post', 'put', 'delete', 'patch', 'api', 'task'}
    for dec in fn.decorators:
        dec_lower = dec.lower()
        if any(kw in dec_lower for kw in route_keywords):
            return True
    return False


def _find_try_io_candidates(
    module: ParsedModule,
    fn_map: dict[ast.AST, FunctionInfo],
    conventions: RepoConventions | None,
) -> list[Candidate]:
    """Find I/O calls in try blocks without logs in handlers."""
    candidates: list[Candidate] = []
    if module.tree is None:
        return candidates

    for node in ast.walk(module.tree):
        if not isinstance(node, ast.Try) or not _contains_io_call(node.body):
            continue

        for handler in node.handlers:
            if not _handler_has_log(handler, conventions):
                anchor_line = handler.body[0].lineno if handler.body else handler.lineno
                enclosing_fn = fn_map.get(handler)
                qname = enclosing_fn.qualified_name if enclosing_fn else module.path

                cand_id = generate_candidate_id(
                    file=module.path,
                    qualified_name=qname,
                    pattern=Pattern.UNLOGGED_IO_FAILURE,
                    anchor_line=anchor_line,
                    anchor_key='io_try_handler',
                )

                candidates.append(
                    Candidate(
                        id=cand_id,
                        file=module.path,
                        qualified_name=qname,
                        pattern=Pattern.UNLOGGED_IO_FAILURE,
                        anchor_line=anchor_line,
                        position='before',
                        rule_score=DEFAULT_IO_TRY_SCORE,
                    )
                )

    return candidates


def _find_bare_io_in_routes(module: ParsedModule) -> list[Candidate]:
    """Find unhandled I/O calls in route handlers or background tasks."""
    candidates: list[Candidate] = []
    for fn in module.functions:
        if not _is_route_or_task(fn):
            continue

        for stmt in fn.node.body:
            if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
                if _is_io_call(stmt.value):
                    anchor_line = stmt.lineno
                    cand_id = generate_candidate_id(
                        file=module.path,
                        qualified_name=fn.qualified_name,
                        pattern=Pattern.UNLOGGED_IO_FAILURE,
                        anchor_line=anchor_line,
                        anchor_key='bare_io_in_route',
                    )
                    candidates.append(
                        Candidate(
                            id=cand_id,
                            file=module.path,
                            qualified_name=fn.qualified_name,
                            pattern=Pattern.UNLOGGED_IO_FAILURE,
                            anchor_line=anchor_line,
                            position='after',
                            rule_score=DEFAULT_BARE_IO_SCORE,
                        )
                    )
    return candidates


def find_unlogged_io_failures(
    module: ParsedModule,
    conventions: RepoConventions | None = None,
) -> list[Candidate]:
    """Find unlogged I/O failures in a module."""
    if module.tree is None:
        return []

    fn_map: dict[ast.AST, FunctionInfo] = {}
    for fn in module.functions:
        for inner in ast.walk(fn.node):
            fn_map[inner] = fn

    candidates = _find_try_io_candidates(module, fn_map, conventions)
    candidates.extend(_find_bare_io_in_routes(module))
    return candidates
