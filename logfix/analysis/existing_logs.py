"""Detector for existing log statements in Python AST."""

import ast
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from logfix.analysis.conventions import RepoConventions

STANDARD_LOG_LEVELS = {
    'debug',
    'info',
    'warning',
    'warn',
    'error',
    'exception',
    'critical',
    'fatal',
    'log',
    'msg',
}

COMMON_LOGGER_NAMES = {
    'logger',
    'log',
    'logging',
    'LOGGER',
    'LOG',
    '_logger',
    '_log',
}


def _is_matching_base(
    base: ast.AST,
    target_names: set[str],
) -> bool:
    """Check if the base of an attribute call matches a known logger."""
    if isinstance(base, ast.Name):
        return base.id in target_names

    if isinstance(base, ast.Attribute):
        return base.attr in target_names

    if isinstance(base, ast.Call) and isinstance(base.func, ast.Attribute):
        return base.func.attr in {'get_logger', 'getLogger'}

    return False


def is_log_call(
    node: ast.AST,
    conventions: 'RepoConventions | None' = None,
) -> bool:
    """Check if an AST node is a logging call."""
    if not isinstance(node, ast.Call):
        return False

    func = node.func

    if isinstance(func, ast.Name):
        if func.id == 'print' and conventions is not None:
            return str(conventions.library.value) == 'print'
        return False

    if isinstance(func, ast.Attribute) and func.attr in STANDARD_LOG_LEVELS:
        target_names = set(COMMON_LOGGER_NAMES)
        if conventions is not None and conventions.logger_variable:
            target_names.add(conventions.logger_variable)
        return _is_matching_base(func.value, target_names)

    return False
