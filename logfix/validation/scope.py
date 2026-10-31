"""Validator: static scope analysis ensuring all logged variables are definitely bound."""

import ast
import builtins

from logfix.analysis.index import FunctionInfo, ParsedModule
from logfix.validation.models import CheckResult, Suggestion

BUILTIN_NAMES = set(dir(builtins))


def _extract_target_names(node: ast.AST) -> set[str]:
    """Recursively extract all variable names bound by an assignment or pattern target."""
    names: set[str] = set()
    if isinstance(node, ast.Name):
        names.add(node.id)
    elif isinstance(node, (ast.Tuple, ast.List)):
        for elt in node.elts:
            names.update(_extract_target_names(elt))
    elif isinstance(node, ast.Starred):
        names.update(_extract_target_names(node.value))
    elif isinstance(node, ast.NamedExpr):
        names.update(_extract_target_names(node.target))
    return names


def _get_root_variable(expr_str: str) -> str | None:
    """Extract root variable name from an expression string.

    Examples: 'user.id' -> 'user', 'len(x)' -> 'x'.
    """
    try:
        tree = ast.parse(expr_str.strip(), mode='eval')
    except SyntaxError:
        return None

    node = tree.body
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        curr: ast.AST = node
        while isinstance(curr, ast.Attribute):
            curr = curr.value
        if isinstance(curr, ast.Name):
            return curr.id
    if isinstance(node, ast.Call):
        if (
            isinstance(node.func, ast.Name)
            and node.func.id == 'len'
            and len(node.args) == 1
            and isinstance(node.args[0], ast.Name)
        ):
            return node.args[0].id
    return None


def _get_module_globals(tree: ast.Module) -> set[str]:
    """Extract top-level imports and global variables from a module AST."""
    globals_set: set[str] = set(BUILTIN_NAMES)
    globals_set.update({'__name__', '__file__', '__doc__', '__package__'})

    for stmt in tree.body:
        if isinstance(stmt, ast.Import):
            for alias in stmt.names:
                globals_set.add(alias.asname or alias.name.split('.')[0])
        elif isinstance(stmt, ast.ImportFrom):
            for alias in stmt.names:
                globals_set.add(alias.asname or alias.name)
        elif isinstance(stmt, ast.Assign):
            for t in stmt.targets:
                globals_set.update(_extract_target_names(t))
        elif isinstance(stmt, ast.AnnAssign):
            globals_set.update(_extract_target_names(stmt.target))
        elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            globals_set.add(stmt.name)

    return globals_set


def _process_simple_stmt(stmt: ast.stmt, bound: set[str]) -> set[str]:
    """Update bound set for a simple (non-compound) statement."""
    if isinstance(stmt, ast.Assign):
        for t in stmt.targets:
            bound.update(_extract_target_names(t))
        for sub in ast.walk(stmt.value):
            if isinstance(sub, ast.NamedExpr):
                bound.update(_extract_target_names(sub.target))
    elif isinstance(stmt, ast.AnnAssign):
        if stmt.value is not None:
            bound.update(_extract_target_names(stmt.target))
    elif isinstance(stmt, ast.AugAssign):
        bound.update(_extract_target_names(stmt.target))
    elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        bound.add(stmt.name)
    elif isinstance(stmt, ast.Delete):
        for t in stmt.targets:
            bound.difference_update(_extract_target_names(t))
    elif isinstance(stmt, ast.If):
        if stmt.orelse:
            names_then = _compute_block_bindings(stmt.body)
            names_else = _compute_block_bindings(stmt.orelse)
            bound.update(names_then & names_else)
    return bound


def _handle_for(stmt: ast.For | ast.AsyncFor, anchor_line: int, bound: set[str]) -> set[str]:
    """Handle For/AsyncFor statement containing anchor_line."""
    loop_bound = bound | _extract_target_names(stmt.target)
    if getattr(stmt, 'lineno', 0) < anchor_line:
        return _compute_bound_in_statements(stmt.body, anchor_line, loop_bound)
    return bound


def _handle_with(stmt: ast.With, anchor_line: int, bound: set[str]) -> set[str]:
    """Handle With statement containing anchor_line."""
    with_bound = set(bound)
    for item in stmt.items:
        if item.optional_vars:
            with_bound.update(_extract_target_names(item.optional_vars))
    return _compute_bound_in_statements(stmt.body, anchor_line, with_bound)


def _handle_try(stmt: ast.Try, anchor_line: int, bound: set[str]) -> set[str]:
    """Handle Try statement containing anchor_line."""
    for h in stmt.handlers:
        h_start = getattr(h, 'lineno', 0)
        h_end = getattr(h, 'end_lineno', h_start)
        if h_start <= anchor_line <= h_end:
            handler_bound = set(bound)
            if h.name:
                handler_bound.add(h.name)
            return _compute_bound_in_statements(h.body, anchor_line, handler_bound)
    if stmt.finalbody:
        f_start = getattr(stmt.finalbody[0], 'lineno', 0)
        f_end = getattr(stmt.finalbody[-1], 'end_lineno', f_start)
        if f_start <= anchor_line <= f_end:
            return _compute_bound_in_statements(stmt.finalbody, anchor_line, bound)
    return _compute_bound_in_statements(stmt.body, anchor_line, bound)


def _handle_if(stmt: ast.If, anchor_line: int, bound: set[str]) -> set[str]:
    """Handle If statement containing anchor_line."""
    then_end = getattr(stmt.body[-1], 'end_lineno', getattr(stmt, 'lineno', 0))
    if anchor_line <= then_end:
        return _compute_bound_in_statements(stmt.body, anchor_line, bound)
    if stmt.orelse:
        return _compute_bound_in_statements(stmt.orelse, anchor_line, bound)
    return bound


def _compute_bound_in_statements(
    stmts: list[ast.stmt],
    anchor_line: int,
    initial_bound: set[str],
) -> set[str]:
    """Track variables bound strictly before anchor_line along all execution paths."""
    bound = set(initial_bound)

    for stmt in stmts:
        stmt_start = getattr(stmt, 'lineno', 0)
        stmt_end = getattr(stmt, 'end_lineno', stmt_start)

        # If the statement is entirely before the anchor line
        if stmt_end < anchor_line:
            bound = _process_simple_stmt(stmt, bound)
            continue

        # If anchor_line is inside this compound statement:
        if stmt_start <= anchor_line <= stmt_end:
            if isinstance(stmt, (ast.For, ast.AsyncFor)):
                return _handle_for(stmt, anchor_line, bound)
            if isinstance(stmt, ast.With):
                return _handle_with(stmt, anchor_line, bound)
            if isinstance(stmt, ast.Try):
                return _handle_try(stmt, anchor_line, bound)
            if isinstance(stmt, ast.If):
                return _handle_if(stmt, anchor_line, bound)

        # If statement starts at or after anchor line, we stop
        if stmt_start >= anchor_line:
            break

    return bound


def _compute_block_bindings(stmts: list[ast.stmt]) -> set[str]:
    """Compute names bound on all paths through a block."""
    bound: set[str] = set()
    for stmt in stmts:
        if isinstance(stmt, ast.Assign):
            for t in stmt.targets:
                bound.update(_extract_target_names(t))
        elif isinstance(stmt, ast.AnnAssign):
            if stmt.value is not None:
                bound.update(_extract_target_names(stmt.target))
        elif isinstance(stmt, ast.AugAssign):
            bound.update(_extract_target_names(stmt.target))
    return bound


def get_definitely_bound_names(
    module: ParsedModule,
    anchor_line: int,
) -> set[str]:
    """Compute the set of names definitely bound at anchor_line in the module."""
    if module.tree is None:
        return set(BUILTIN_NAMES)

    bound = _get_module_globals(module.tree)

    # Find the function enclosing anchor_line
    func_info: FunctionInfo | None = None
    for f in module.functions:
        if f.start_line <= anchor_line <= f.end_line:
            func_info = f
            break

    if func_info is None:
        return bound

    # Add function parameters
    for p in func_info.parameters:
        clean_p = p.lstrip('*')
        if clean_p:
            bound.add(clean_p)

    # Walk function statements up to anchor_line
    fn_body = func_info.node.body
    fn_bound = _compute_bound_in_statements(fn_body, anchor_line, bound)
    return fn_bound


def check_scope(
    suggestion: Suggestion,
    module: ParsedModule,
    anchor_line: int,
) -> CheckResult:
    """Verify that every variable referenced in suggestion is definitely bound at anchor_line."""
    bound_names = get_definitely_bound_names(module, anchor_line)

    for var_expr in suggestion.variables:
        root = _get_root_variable(var_expr)
        if root is None:
            # Constants like '42' or '"hello"' have no root variable
            continue

        if root not in bound_names:
            return CheckResult(
                check='scope',
                passed=False,
                reason=(
                    f'Variable "{root}" in argument "{var_expr}" is not definitely bound '
                    f'at line {anchor_line}.'
                ),
            )

    return CheckResult(check='scope', passed=True)
