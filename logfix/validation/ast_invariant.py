"""Validator: AST-diff invariant proving that stripping logging yields identical syntax trees."""

import ast

from logfix.analysis.conventions import RepoConventions
from logfix.analysis.existing_logs import is_log_call
from logfix.validation.models import CheckResult


def _fix_empty_bodies(tree: ast.AST) -> None:
    """Ensure any statement block that became empty has an ast.Pass node."""
    for node in ast.walk(tree):
        for field in ('body', 'orelse', 'finalbody'):
            body_list = getattr(node, field, None)
            if isinstance(body_list, list) and len(body_list) == 0:
                body_list.append(ast.Pass())


class StripLoggingTransformer(ast.NodeTransformer):
    """AST transformer that removes log calls and newly introduced logger boilerplate."""

    def __init__(self, conventions: RepoConventions | None = None) -> None:
        super().__init__()
        self.conventions = conventions
        self.logger_name = conventions.logger_variable if conventions else 'logger'

    def visit_Expr(self, node: ast.Expr) -> ast.AST | None:
        """Strip expression statements that are logging calls."""
        if isinstance(node.value, ast.Call) and is_log_call(node.value, self.conventions):
            return None
        return self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign) -> ast.AST | None:
        """Strip logger assignment (e.g., logger = logging.getLogger(__name__))."""
        if (
            len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id == self.logger_name
            and isinstance(node.value, ast.Call)
        ):
            func = node.value.func
            if (
                isinstance(func, ast.Attribute)
                and func.attr in {'getLogger', 'get_logger', 'logger'}
            ) or (isinstance(func, ast.Name) and func.id in {'getLogger', 'get_logger'}):
                return None
        return self.generic_visit(node)

    @staticmethod
    def visit_Import(node: ast.Import) -> ast.AST | None:
        """Strip logging imports if solely logging library."""
        filtered_names = [
            alias for alias in node.names if alias.name not in {'logging', 'structlog', 'loguru'}
        ]
        if not filtered_names:
            return None
        node.names = filtered_names
        return node

    def visit_ImportFrom(self, node: ast.ImportFrom) -> ast.AST | None:
        """Strip logging imports brought in via ``from X import ...``."""
        if node.module in {'logging', 'structlog', 'loguru'}:
            return None
        return self.generic_visit(node)


def check_ast_invariant(
    original_source: str,
    patched_source: str,
    conventions: RepoConventions | None = None,
) -> CheckResult:
    """Verify that stripping logging from both sources yields identical syntax trees."""
    try:
        orig_tree = ast.parse(original_source)
    except SyntaxError as e:
        return CheckResult(
            check='ast_invariant',
            passed=False,
            reason=f'Original source failed to parse: {e.msg}',
        )

    try:
        patched_tree = ast.parse(patched_source)
    except SyntaxError as e:
        return CheckResult(
            check='ast_invariant',
            passed=False,
            reason=f'Patched source failed to parse: {e.msg}',
        )

    transformer = StripLoggingTransformer(conventions)
    orig_clean = transformer.visit(orig_tree)
    patched_clean = transformer.visit(patched_tree)

    _fix_empty_bodies(orig_clean)
    _fix_empty_bodies(patched_clean)

    orig_dump = ast.dump(orig_clean, include_attributes=False)
    patched_dump = ast.dump(patched_clean, include_attributes=False)

    if orig_dump != patched_dump:
        return CheckResult(
            check='ast_invariant',
            passed=False,
            reason=(
                'AST-diff invariant violation: stripping logging yielded different syntax trees. '
                'Non-logging statements or semantics were altered.'
            ),
        )

    return CheckResult(check='ast_invariant', passed=True)
