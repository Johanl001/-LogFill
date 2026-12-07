"""Unit tests for sound scope analysis (logfix/validation/scope.py)."""

from logfix.analysis.index import parse_module
from logfix.validation.models import Suggestion
from logfix.validation.scope import check_scope, get_definitely_bound_names


def _mod(source: str):
    return parse_module(source=source, path='test_module.py')


def _src(*lines: str) -> str:
    return '\n'.join(lines) + '\n'


def _sug(variables: list[str], level: str = 'info') -> Suggestion:
    return Suggestion(
        candidate_id='t',
        level=level,
        message_template='x: %s',
        variables=variables,
        rationale='t',
        confidence=1.0,
    )


def test_parameter_and_prior_assignment_are_bound() -> None:
    module = _mod(_src('def foo(x):', '    y = 1', '    pass'))
    names = get_definitely_bound_names(module, 3)
    assert 'x' in names
    assert 'y' in names


def test_undefined_variable_is_not_bound() -> None:
    module = _mod(_src('def foo():', '    pass'))
    names = get_definitely_bound_names(module, 2)
    assert 'nope' not in names


def test_scope_rejects_undefined_variable() -> None:
    module = _mod(_src('def foo():', '    pass'))
    result = check_scope(_sug(['nope']), module, anchor_line=2)
    assert result.passed is False
    assert result.check == 'scope'


def test_variable_only_in_if_then_branch_is_not_bound_after() -> None:
    module = _mod(_src('def foo(flag):', '    if flag:', '        x = 1', '    pass'))
    names = get_definitely_bound_names(module, 4)
    assert 'x' not in names


def test_variable_in_both_if_branches_is_bound_after() -> None:
    module = _mod(
        _src(
            'def foo(flag):',
            '    if flag:',
            '        x = 1',
            '    else:',
            '        x = 2',
            '    pass',
        )
    )
    names = get_definitely_bound_names(module, 6)
    assert 'x' in names


def test_scope_accepts_variable_in_both_branches() -> None:
    module = _mod(
        _src(
            'def foo(flag):',
            '    if flag:',
            '        x = 1',
            '    else:',
            '        x = 2',
            '    pass',
        )
    )
    result = check_scope(_sug(['x']), module, anchor_line=6)
    assert result.passed is True


def test_exception_variable_bound_in_handler() -> None:
    module = _mod(
        _src(
            'def foo():',
            '    try:',
            '        pass',
            '    except Exception as exc:',
            '        pass',
        )
    )
    names = get_definitely_bound_names(module, 5)
    assert 'exc' in names


def test_loop_variable_bound_inside_body() -> None:
    module = _mod(_src('def foo(items):', '    for item in items:', '        pass'))
    names = get_definitely_bound_names(module, 3)
    assert 'item' in names


def test_loop_variable_not_bound_after_loop() -> None:
    module = _mod(
        _src(
            'def foo(items):',
            '    for item in items:',
            '        pass',
            '    pass',
        )
    )
    names = get_definitely_bound_names(module, 4)
    assert 'item' not in names


def test_while_body_variable_not_bound_after() -> None:
    module = _mod(_src('def foo():', '    while True:', '        x = 1', '    pass'))
    names = get_definitely_bound_names(module, 4)
    assert 'x' not in names


def test_nested_function_parameter_does_not_leak() -> None:
    module = _mod(
        _src(
            'def outer():',
            '    def inner(inner_val):',
            '        pass',
            '    pass',
        )
    )
    names = get_definitely_bound_names(module, 5)
    assert 'inner_val' not in names


def test_global_declared_variable_is_bound() -> None:
    module = _mod(_src('def foo():', '    global g', '    g = 1', '    pass'))
    names = get_definitely_bound_names(module, 4)
    assert 'g' in names


def test_nested_function_parameter_is_bound_inside_inner() -> None:
    module = _mod(
        _src(
            'def outer():',
            '    def inner(inner_val):',
            '        return inner_val',
            '    pass',
        )
    )
    names = get_definitely_bound_names(module, 3)
    assert 'inner_val' in names


def test_variable_bound_on_later_loop_body_statement() -> None:
    module = _mod(
        _src(
            'def foo(items):',
            '    for item in items:',
            '        x = 1',
            '        y = item + x',
            '    pass',
        )
    )
    names = get_definitely_bound_names(module, 4)
    assert 'item' in names
    assert 'x' in names


def test_variable_assigned_in_while_body_is_bound_later_in_body() -> None:
    module = _mod(
        _src(
            'def foo():',
            '    while True:',
            '        x = 1',
            '        pass',
            '    pass',
        )
    )
    names = get_definitely_bound_names(module, 4)
    assert 'x' in names


def test_match_case_capture_bound_in_case_body() -> None:
    module = _mod(
        _src(
            'def foo(value):',
            '    match value:',
            '        case 1:',
            '            pass',
            '        case x:',
            '            use(x)',
            '    pass',
        )
    )
    names = get_definitely_bound_names(module, 6)
    assert 'x' in names


def test_match_case_capture_not_definite_after_match() -> None:
    module = _mod(
        _src(
            'def foo(value):',
            '    match value:',
            '        case 1:',
            '            pass',
            '        case x:',
            '            pass',
            '    pass',
        )
    )
    names = get_definitely_bound_names(module, 7)
    assert 'x' not in names


def test_scope_accepts_variable_bound_in_while_body() -> None:
    module = _mod(
        _src(
            'def foo():',
            '    while True:',
            '        x = 1',
            '        pass',
            '    pass',
        )
    )
    result = check_scope(_sug(['x']), module, anchor_line=4)
    assert result.passed is True
