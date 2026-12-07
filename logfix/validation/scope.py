"""Sound scope analysis: lexical scope + control-flow definite binding.

Tracks which names are definitely bound at each program point using
forward data-flow analysis. A name is definitely bound only if it is bound
on every execution path reaching the anchor line.

Handles function parameters, nested functions/classes (new scopes, no
leakage), if/else (intersection at joins), try/except/else/finally,
for/while (loop vars not definite after), with, match/case, and
global/nonlocal declarations. Unknown or conditionally-bound names are
conservatively rejected.
"""

import ast
import builtins

from logfix.analysis.index import FunctionInfo, ParsedModule
from logfix.validation.models import CheckResult, Suggestion

BUILTIN_NAMES = set(dir(builtins))
MODULE_LEVEL_NAMES = {'__name__', '__file__', '__doc__', '__package__'}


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
    elif isinstance(node, ast.MatchAs):
        # `case _:` binds nothing; `case x:` binds x.
        if node.name is not None:
            names.add(node.name)
    return names


def _get_root_variable(expr_str: str) -> str | None:
    """Extract root variable name from an expression string.

    Examples: ``'user.id'`` -> ``'user'``, ``'len(x)'`` -> ``'x'``.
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
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == 'len'
        and len(node.args) == 1
        and isinstance(node.args[0], ast.Name)
    ):
        return node.args[0].id
    return None


def _get_module_globals(tree: ast.Module) -> set[str]:
    """Extract top-level imports and global variables from a module AST."""
    globals_set: set[str] = set(BUILTIN_NAMES)
    globals_set.update(MODULE_LEVEL_NAMES)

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


# --- Simple statement effects ------------------------------------------------


def _handle_assign(stmt: ast.Assign, bound: set[str]) -> set[str]:
    new_bound = set(bound)
    for t in stmt.targets:
        new_bound.update(_extract_target_names(t))
    for sub in ast.walk(stmt.value):
        if isinstance(sub, ast.NamedExpr):
            new_bound.update(_extract_target_names(sub.target))
    return new_bound


def _handle_ann_assign(stmt: ast.AnnAssign, bound: set[str]) -> set[str]:
    new_bound = set(bound)
    if stmt.value is not None:
        new_bound.update(_extract_target_names(stmt.target))
    return new_bound


def _handle_aug_assign(stmt: ast.AugAssign, bound: set[str]) -> set[str]:
    new_bound = set(bound)
    new_bound.update(_extract_target_names(stmt.target))
    return new_bound


def _handle_import(stmt: ast.Import, bound: set[str]) -> set[str]:
    new_bound = set(bound)
    for alias in stmt.names:
        new_bound.add(alias.asname or alias.name.split('.')[0])
    return new_bound


def _handle_import_from(stmt: ast.ImportFrom, bound: set[str]) -> set[str]:
    new_bound = set(bound)
    for alias in stmt.names:
        new_bound.add(alias.asname or alias.name)
    return new_bound


def _handle_delete(stmt: ast.Delete, bound: set[str]) -> set[str]:
    new_bound = set(bound)
    for t in stmt.targets:
        new_bound.difference_update(_extract_target_names(t))
    return new_bound


def _simple_stmt_effect(stmt: ast.stmt, bound: set[str]) -> set[str]:
    """Return the bound after a simple statement fully executes."""
    if isinstance(stmt, ast.Assign):
        result = _handle_assign(stmt, bound)
    elif isinstance(stmt, ast.AnnAssign):
        result = _handle_ann_assign(stmt, bound)
    elif isinstance(stmt, ast.AugAssign):
        result = _handle_aug_assign(stmt, bound)
    elif isinstance(stmt, ast.Import):
        result = _handle_import(stmt, bound)
    elif isinstance(stmt, ast.ImportFrom):
        result = _handle_import_from(stmt, bound)
    elif isinstance(stmt, ast.Delete):
        result = _handle_delete(stmt, bound)
    else:
        result = bound
    return result


# --- Compound statement effects (anchor NOT in statement) --------------------


def _if_stmt_effect(stmt: ast.If, bound: set[str]) -> set[str]:
    then_bound = _apply_block_effect(stmt.body, set(bound))
    if stmt.orelse:
        else_bound = _apply_block_effect(stmt.orelse, set(bound))
    else:
        else_bound = set(bound)
    return bound | (then_bound & else_bound)


def _try_stmt_effect(stmt: ast.Try, bound: set[str]) -> set[str]:
    try_bound = _apply_block_effect(stmt.body, set(bound))

    handler_bounds: list[set[str]] = []
    for handler in stmt.handlers:
        h_bound = set(bound)
        if handler.name:
            h_bound.add(handler.name)
        handler_bounds.append(_apply_block_effect(handler.body, h_bound))

    if stmt.orelse:
        else_bound = _apply_block_effect(stmt.orelse, set(bound))
    else:
        else_bound = set(bound)
    if stmt.finalbody:
        finally_bound = _apply_block_effect(stmt.finalbody, set(bound))
    else:
        finally_bound = set(bound)

    post_try = set(bound)
    for path in (try_bound, *handler_bounds, else_bound):
        post_try &= path
    post_try |= finally_bound
    return post_try


def _for_stmt_effect(_stmt: ast.For | ast.AsyncFor, bound: set[str]) -> set[str]:
    # Loop variable may not be bound if the iterable is empty.
    return bound


def _while_stmt_effect(_stmt: ast.While, bound: set[str]) -> set[str]:
    # Body may execute zero times.
    return bound


def _with_stmt_effect(_stmt: ast.With, bound: set[str]) -> set[str]:
    # Context-manager targets are not definitely bound after the with block.
    return bound


def _match_stmt_effect(stmt: ast.Match, bound: set[str]) -> set[str]:
    case_bounds = [_apply_block_effect(case.body, set(bound)) for case in stmt.cases]
    if not case_bounds:
        return bound
    post_match = set(bound)
    for case_bound in case_bounds:
        post_match &= case_bound
    return post_match


def _def_stmt_effect(stmt: ast.stmt, bound: set[str]) -> set[str]:
    new_bound = set(bound)
    if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        new_bound.add(stmt.name)
    return new_bound


def _apply_stmt_effect(stmt: ast.stmt, bound: set[str]) -> set[str]:
    """Return bound after ``stmt`` fully executes (anchor not inside it)."""
    if isinstance(stmt, ast.If):
        result = _if_stmt_effect(stmt, bound)
    elif isinstance(stmt, ast.Try):
        result = _try_stmt_effect(stmt, bound)
    elif isinstance(stmt, (ast.For, ast.AsyncFor)):
        result = _for_stmt_effect(stmt, bound)
    elif isinstance(stmt, ast.While):
        result = _while_stmt_effect(stmt, bound)
    elif isinstance(stmt, ast.With):
        result = _with_stmt_effect(stmt, bound)
    elif isinstance(stmt, ast.Match):
        result = _match_stmt_effect(stmt, bound)
    elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        result = _def_stmt_effect(stmt, bound)
    else:
        result = _simple_stmt_effect(stmt, bound)
    return result


def _apply_block_effect(stmts: list[ast.stmt], bound: set[str]) -> set[str]:
    """Return the bound after all statements in ``stmts`` fully execute."""
    for stmt in stmts:
        bound = _apply_stmt_effect(stmt, bound)
    return bound


# --- Statement location -------------------------------------------------------


def _stmt_range(node: ast.AST) -> tuple[int, int]:
    """Return (start_line, end_line) for an AST node."""
    start = getattr(node, 'lineno', 0)
    end = getattr(node, 'end_lineno', start)
    return start, end


def _analyze_block(
    stmts: list[ast.stmt], bound: set[str], anchor_line: int
) -> tuple[set[str], bool] | None:
    """Walk ``stmts`` looking for ``anchor_line``.

    Returns ``(bound_at_anchor, True)`` when the anchor is inside a statement,
    else ``None`` (caller applies statement effects via :func:`_apply_block_effect`).
    """
    for stmt in stmts:
        start, end = _stmt_range(stmt)
        if start <= anchor_line <= end:
            result = _analyze_statement(stmt, bound, anchor_line)
            if result is not None:
                return result
        else:
            bound = _apply_stmt_effect(stmt, bound)
    return None


def _analyze_statement(
    stmt: ast.stmt, bound: set[str], anchor_line: int
) -> tuple[set[str], bool] | None:
    """Analyze a single statement known to contain ``anchor_line``.

    Returns ``(bound, True)`` once handled; ``None`` when the anchor is not in
    a computable sub-part (should not happen for statements matched by range).
    """
    if isinstance(stmt, ast.If):
        result = _analyze_if(stmt, bound, anchor_line)
    elif isinstance(stmt, ast.Try):
        result = _analyze_try(stmt, bound, anchor_line)
    elif isinstance(stmt, (ast.For, ast.AsyncFor)):
        result = _analyze_for(stmt, bound, anchor_line)
    elif isinstance(stmt, ast.While):
        result = _analyze_while(stmt, bound, anchor_line)
    elif isinstance(stmt, ast.With):
        result = _analyze_with(stmt, bound, anchor_line)
    elif isinstance(stmt, ast.Match):
        result = _analyze_match(stmt, bound, anchor_line)
    elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        # New scope: bindings inside do not leak out. Anchor at the def line
        # means the bound set is what we have before the function.
        result = bound, True
    elif isinstance(stmt, (ast.Global, ast.Nonlocal)):
        # global/nonlocal names refer to enclosing or module scope, so they
        # are valid references at this point.
        result = bound | set(stmt.names), True
    else:
        # Simple statement: anchor is here, return current bound.
        result = bound, True
    return result


def _analyze_if(stmt: ast.If, bound: set[str], anchor_line: int) -> tuple[set[str], bool] | None:
    test_start, test_end = _stmt_range(stmt.test)
    if test_start <= anchor_line <= test_end:
        return bound, True

    then_result = _analyze_block(stmt.body, set(bound), anchor_line)
    if then_result is not None:
        return then_result

    if stmt.orelse:
        else_result = _analyze_block(stmt.orelse, set(bound), anchor_line)
        if else_result is not None:
            return else_result
        else_bound = set(bound)
        if else_result is not None:
            else_bound = else_result[0]
    else:
        else_bound = set(bound)

    then_bound = set(bound)
    if then_result is not None:
        then_bound = then_result[0]
    return bound | (then_bound & else_bound), True


def _analyze_try(stmt: ast.Try, bound: set[str], anchor_line: int) -> tuple[set[str], bool] | None:
    # Anchor detection: check each sub-part, returning immediately when found.
    result = _analyze_block(stmt.body, set(bound), anchor_line)
    if result is not None:
        return result
    for handler in stmt.handlers:
        h_bound = set(bound)
        if handler.name:
            h_bound.add(handler.name)
        result = _analyze_block(handler.body, h_bound, anchor_line)
        if result is not None:
            return result
    if stmt.orelse:
        result = _analyze_block(stmt.orelse, set(bound), anchor_line)
        if result is not None:
            return result
    if stmt.finalbody:
        result = _analyze_block(stmt.finalbody, set(bound), anchor_line)
        if result is not None:
            return result
    # Anchor not in any sub-part: compute definite post-try bound.
    return _try_post_bound(stmt, bound), True


def _try_post_bound(stmt: ast.Try, bound: set[str]) -> set[str]:
    try_bound = _apply_block_effect(stmt.body, set(bound))
    handler_bounds = [
        _apply_block_effect(h.body, set(bound) | ({h.name} if h.name else set()))
        for h in stmt.handlers
    ]
    else_bound = _apply_block_effect(stmt.orelse, set(bound)) if stmt.orelse else set(bound)
    finally_bound = (
        _apply_block_effect(stmt.finalbody, set(bound)) if stmt.finalbody else set(bound)
    )
    post = set(bound)
    for p in (try_bound, *handler_bounds, else_bound):
        post &= p
    post |= finally_bound
    return post


def _analyze_for(
    stmt: ast.For | ast.AsyncFor, bound: set[str], anchor_line: int
) -> tuple[set[str], bool] | None:
    iter_start = getattr(stmt.iter, 'lineno', stmt.lineno)
    iter_end = getattr(stmt.iter, 'end_lineno', iter_start)
    if iter_start <= anchor_line <= iter_end:
        return bound, True

    if stmt.body:
        body_start = _stmt_range(stmt.body[0])[0]
        body_end = _stmt_range(stmt.body[-1])[1]
        if body_start <= anchor_line <= body_end:
            loop_bound = set(bound)
            loop_bound.update(_extract_target_names(stmt.target))
            result = _analyze_block(stmt.body, loop_bound, anchor_line)
            if result is not None:
                return result
    return bound, True


def _analyze_while(
    stmt: ast.While, bound: set[str], anchor_line: int
) -> tuple[set[str], bool] | None:
    test_start = getattr(stmt.test, 'lineno', stmt.lineno)
    test_end = getattr(stmt.test, 'end_lineno', test_start)
    if test_start <= anchor_line <= test_end:
        return bound, True
    if stmt.body:
        body_start = _stmt_range(stmt.body[0])[0]
        body_end = _stmt_range(stmt.body[-1])[1]
        if body_start <= anchor_line <= body_end:
            result = _analyze_block(stmt.body, set(bound), anchor_line)
            if result is not None:
                return result
    return bound, True


def _analyze_with(
    stmt: ast.With, bound: set[str], anchor_line: int
) -> tuple[set[str], bool] | None:
    with_bound = set(bound)
    for item in stmt.items:
        if item.optional_vars:
            with_bound.update(_extract_target_names(item.optional_vars))

    result = _analyze_block(stmt.body, with_bound, anchor_line)
    if result is not None:
        return result
    return bound, True


def _analyze_match(
    stmt: ast.Match, bound: set[str], anchor_line: int
) -> tuple[set[str], bool] | None:
    subject_start = getattr(stmt.subject, 'lineno', stmt.lineno)
    subject_end = getattr(stmt.subject, 'end_lineno', subject_start)
    if subject_start <= anchor_line <= subject_end:
        return bound, True

    case_bounds: list[set[str]] = []
    for case in stmt.cases:
        case_bound = set(bound)
        case_bound.update(_extract_target_names(case.pattern))
        result = _analyze_block(case.body, case_bound, anchor_line)
        if result is not None:
            return result
        case_bounds.append(case_bound)

    if case_bounds:
        post_match = set(bound)
        for case_bound in case_bounds:
            post_match &= case_bound
        return post_match, True
    return bound, True


def get_definitely_bound_names(module: ParsedModule, anchor_line: int) -> set[str]:
    """Compute names definitely bound at ``anchor_line`` in the module.

    Uses forward data-flow analysis over the module's AST. A name is
    definitely bound only if it is bound on every execution path reaching the
    anchor line.
    """
    if module.tree is None:
        return set(BUILTIN_NAMES) | MODULE_LEVEL_NAMES

    module_globals = _get_module_globals(module.tree)
    bound = set(module_globals)

    func_info: FunctionInfo | None = None
    func_span: int | None = None
    for f in module.functions:
        if f.start_line <= anchor_line <= f.end_line:
            span = f.end_line - f.start_line
            # Prefer the innermost (smallest-span) function containing the anchor,
            # since an outer function's range also encloses any nested functions.
            if func_span is None or span < func_span:
                func_info = f
                func_span = span

    if func_info is None:
        return bound

    # Function parameters are bound at function entry.
    for p in func_info.parameters:
        clean_p = p.lstrip('*').lstrip('*')
        if clean_p:
            bound.add(clean_p)

    result = _analyze_block(func_info.node.body, bound, anchor_line)
    if result is not None:
        return result[0]

    return bound


def check_scope(suggestion: Suggestion, module: ParsedModule, anchor_line: int) -> CheckResult:
    """Verify every variable referenced in suggestion is definitely bound at anchor_line."""
    bound_names = get_definitely_bound_names(module, anchor_line)

    for var_expr in suggestion.variables:
        root = _get_root_variable(var_expr)
        if root is None:
            # Constants have no root variable.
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
