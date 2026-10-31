"""Validator: checks that log arguments have no side effects and cannot raise or mutate."""

import ast

from logfix.validation.models import CheckResult, Suggestion

MAX_ATTR_DEPTH = 3


def _is_allowed_expr(node: ast.AST) -> tuple[bool, str]:
    """Check whether an AST expression is free of side effects and within allowed forms.

    Allowed:
    - ast.Name: simple identifier
    - ast.Constant: literals (int, str, bool, None)
    - ast.Attribute: attribute chains of depth up to 3 (e.g. a.b.c) rooted at a Name
    - ast.Call: only len(name) where func is Name('len') and arg is Name
    """
    allowed = False
    reason = ''

    if isinstance(node, ast.Name):
        allowed = True
    elif isinstance(node, ast.Constant):
        allowed = True
    elif isinstance(node, ast.Attribute):
        # Unwind attribute chain
        curr: ast.AST = node
        chain: list[str] = []
        while isinstance(curr, ast.Attribute):
            chain.append(curr.attr)
            curr = curr.value

        if not isinstance(curr, ast.Name):
            reason = (
                f'Attribute chain must be rooted in a variable name, got {type(curr).__name__}.'
            )
        else:
            # Total depth: len(chain) + 1 for the base name. E.g. a.b.c has len 3
            total_parts = len(chain) + 1
            if total_parts > MAX_ATTR_DEPTH:
                reason = (
                    f'Attribute chain depth exceeds limit of {MAX_ATTR_DEPTH} '
                    f'(got {total_parts}): {curr.id}.{".".join(reversed(chain))}.'
                )
            else:
                allowed = True
    elif isinstance(node, ast.Call):
        if (
            isinstance(node.func, ast.Name)
            and node.func.id == 'len'
            and len(node.args) == 1
            and not node.keywords
            and isinstance(node.args[0], ast.Name)
        ):
            allowed = True
        else:
            reason = 'Function calls other than len(<name>) are forbidden in log arguments.'
    else:
        reason = f'Expression type {type(node).__name__} is not allowed in log arguments.'

    return allowed, reason


def check_no_side_effects(suggestion: Suggestion) -> CheckResult:
    """Verify that all variable expressions in suggestion have no side effects."""
    for var_expr_raw in suggestion.variables:
        var_expr = var_expr_raw.strip()
        try:
            parsed = ast.parse(var_expr, mode='eval')
        except SyntaxError as e:
            return CheckResult(
                check='no_side_effects',
                passed=False,
                reason=f'Invalid variable expression "{var_expr}": {e.msg}',
            )

        allowed, reason = _is_allowed_expr(parsed.body)
        if not allowed:
            return CheckResult(
                check='no_side_effects',
                passed=False,
                reason=f'Argument "{var_expr}" rejected: {reason}',
            )

    return CheckResult(check='no_side_effects', passed=True)
