"""Rule: Swallowed exception detector."""

import ast
from pathlib import Path

from logfix.analysis.conventions import RepoConventions
from logfix.analysis.existing_logs import is_log_call
from logfix.analysis.index import FunctionInfo, ParsedModule
from logfix.candidates.models import Candidate, Pattern, generate_candidate_id

BENIGN_EXCEPTION_TYPES = {
    'ImportError',
    'ModuleNotFoundError',
    'StopIteration',
}

HIGH_SEVERITY_SCORE = 0.95
SUPPRESS_SCORE = 0.55
LOW_SCORE_THRESHOLD = 0.5
BENIGN_SCORE = 0.3
KEY_ERROR_SCORE = 0.4


def _is_terminal_or_logging(
    stmt: ast.stmt,
    conventions: RepoConventions | None,
) -> bool:
    """Check if statement re-raises, warns, exits, or logs."""
    if isinstance(stmt, ast.Raise):
        return True

    if isinstance(stmt, ast.Expr):
        if is_log_call(stmt.value, conventions):
            return True
        if isinstance(stmt.value, ast.Call):
            func = stmt.value.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, 'attr', '')
            if name in {'warn', 'exit'}:
                return True

    return False


def _is_empty_or_trivial(stmt: ast.stmt) -> bool:
    """Check if statement is pass, break, continue, Ellipsis, or bare/constant return."""
    if isinstance(stmt, (ast.Pass, ast.Break, ast.Continue)):
        return True

    if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant):
        return True

    if isinstance(stmt, ast.Return) and (
        stmt.value is None or isinstance(stmt.value, ast.Constant)
    ):
        return True

    return False


def _is_in_test_file(file_path: str) -> bool:
    """Check if the file is part of tests."""
    p = Path(file_path)
    return 'tests' in p.parts or p.name.startswith('test_')


def _get_exception_name(handler: ast.ExceptHandler) -> str:
    """Extract exception type name from handler."""
    if handler.type is None:
        return 'Exception'
    if isinstance(handler.type, ast.Name):
        return handler.type.id
    if isinstance(handler.type, ast.Attribute):
        return handler.type.attr
    return ''


def _evaluate_handler_score(exc_name: str, is_test: bool) -> float:
    """Compute candidate rule score for an except block."""
    if is_test or exc_name in BENIGN_EXCEPTION_TYPES:
        return BENIGN_SCORE
    if exc_name == 'KeyError':
        return KEY_ERROR_SCORE
    return HIGH_SEVERITY_SCORE


def _inspect_except_handler(
    node: ast.ExceptHandler,
    module: ParsedModule,
    fn_map: dict[ast.AST, FunctionInfo],
    conventions: RepoConventions | None,
    is_test: bool,
) -> Candidate | None:
    """Evaluate an except handler and return a Candidate if swallowed."""
    has_log_or_exit = any(_is_terminal_or_logging(s, conventions) for s in node.body)
    if has_log_or_exit:
        return None

    if not all(_is_empty_or_trivial(s) for s in node.body):
        return None

    exc_name = _get_exception_name(node)
    rule_score = _evaluate_handler_score(exc_name, is_test)
    if rule_score < LOW_SCORE_THRESHOLD:
        return None

    anchor_line = node.body[0].lineno if node.body else node.lineno
    enclosing_fn = fn_map.get(node)
    qname = enclosing_fn.qualified_name if enclosing_fn else module.path

    cand_id = generate_candidate_id(
        file=module.path,
        qualified_name=qname,
        pattern=Pattern.SWALLOWED_EXCEPTION,
        anchor_line=anchor_line,
        anchor_key=f'except:{exc_name}',
    )

    return Candidate(
        id=cand_id,
        file=module.path,
        qualified_name=qname,
        pattern=Pattern.SWALLOWED_EXCEPTION,
        anchor_line=anchor_line,
        position='before',
        rule_score=round(rule_score, 2),
    )


def _inspect_suppress_node(
    node: ast.With,
    module: ParsedModule,
    fn_map: dict[ast.AST, FunctionInfo],
    conventions: RepoConventions | None,
    is_test: bool,
) -> Candidate | None:
    """Inspect with contextlib.suppress statement."""
    if is_test or not node.body:
        return None

    for item in node.items:
        ctx = item.context_expr
        if not isinstance(ctx, ast.Call):
            continue
        func = ctx.func
        name = func.id if isinstance(func, ast.Name) else getattr(func, 'attr', '')
        if name != 'suppress':
            continue

        has_log = any(_is_terminal_or_logging(s, conventions) for s in node.body)
        if has_log:
            continue

        anchor_line = node.body[0].lineno
        enclosing_fn = fn_map.get(node)
        qname = enclosing_fn.qualified_name if enclosing_fn else module.path
        cand_id = generate_candidate_id(
            file=module.path,
            qualified_name=qname,
            pattern=Pattern.SWALLOWED_EXCEPTION,
            anchor_line=anchor_line,
            anchor_key='suppress',
        )
        return Candidate(
            id=cand_id,
            file=module.path,
            qualified_name=qname,
            pattern=Pattern.SWALLOWED_EXCEPTION,
            anchor_line=anchor_line,
            position='before',
            rule_score=SUPPRESS_SCORE,
        )

    return None


def find_swallowed_exceptions(
    module: ParsedModule,
    conventions: RepoConventions | None = None,
) -> list[Candidate]:
    """Find swallowed exceptions in a parsed module."""
    if module.tree is None:
        return []

    candidates: list[Candidate] = []
    is_test = _is_in_test_file(module.path)

    fn_map: dict[ast.AST, FunctionInfo] = {}
    for fn in module.functions:
        for inner in ast.walk(fn.node):
            fn_map[inner] = fn

    for node in ast.walk(module.tree):
        if isinstance(node, ast.ExceptHandler):
            cand = _inspect_except_handler(node, module, fn_map, conventions, is_test)
            if cand is not None:
                candidates.append(cand)
        elif isinstance(node, ast.With):
            suppress_cand = _inspect_suppress_node(node, module, fn_map, conventions, is_test)
            if suppress_cand is not None:
                candidates.append(suppress_cand)

    return candidates
