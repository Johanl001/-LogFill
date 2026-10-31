"""Validator: checks if patched source code parses and compiles."""

import ast

from logfix.validation.models import CheckResult


def check_parses(patched_source: str, filename: str = '<patched>') -> CheckResult:
    """Verify that patched_source is valid Python syntax and compiles without error."""
    try:
        tree = ast.parse(patched_source, filename=filename)
        compile(tree, filename=filename, mode='exec')
    except SyntaxError as e:
        return CheckResult(
            check='parses',
            passed=False,
            reason=f'Syntax error at line {e.lineno}, col {e.offset}: {e.msg}',
        )
    except Exception as e:
        return CheckResult(
            check='parses',
            passed=False,
            reason=f'Compilation failed: {e}',
        )

    return CheckResult(check='parses', passed=True)
