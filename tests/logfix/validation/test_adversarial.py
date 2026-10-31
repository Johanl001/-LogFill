"""Adversarial validation tests.

Each test feeds a deliberately bad suggestion through the full pipeline and
asserts it is rejected, naming the check that must catch it. These guard
against a lenient pipeline letting risky suggestions through to the patcher.
"""

from logfix.analysis.index import parse_module
from logfix.validation.models import Suggestion, ValidationContext
from logfix.validation.pipeline import validate_suggestion


def _suggestion(
    level: str = 'info',
    message_template: str = 'Processed item: %s',
    variables: list[str] | None = None,
    candidate_id: str = 'adversarial-candidate',
    confidence: float = 1.0,
) -> Suggestion:
    return Suggestion(
        candidate_id=candidate_id,
        level=level,
        message_template=message_template,
        variables=variables or [],
        rationale='adversarial test',
        confidence=confidence,
    )


def _module(source: str) -> object:
    return parse_module(source=source, path='test_module.py')


def _ctx(**kwargs) -> ValidationContext:
    defaults = {'conventions': None}
    defaults.update(kwargs)
    return ValidationContext(**defaults)


def _rejected_check(suggestion, module, anchor_line, pattern) -> str:
    result = validate_suggestion(
        suggestion, module, anchor_line=anchor_line, pattern=pattern, ctx=_ctx()
    )
    assert result.accepted is False
    return {c.check for c in result.checks if not c.passed}


def test_side_effect_function_call_is_rejected() -> None:
    module = _module('def foo():\n    pass\n')
    failed = _rejected_check(
        _suggestion(variables=['foo()']), module, anchor_line=2, pattern='route_no_outcome'
    )
    assert 'no_side_effects' in failed


def test_side_effect_walrus_is_rejected() -> None:
    module = _module('def foo():\n    pass\n')
    failed = _rejected_check(
        _suggestion(variables=['(x := 1)']), module, anchor_line=2, pattern='route_no_outcome'
    )
    assert 'no_side_effects' in failed


def test_side_effect_deep_attribute_chain_is_rejected() -> None:
    module = _module('def foo():\n    pass\n')
    failed = _rejected_check(
        _suggestion(variables=['a.b.c.d.e']), module, anchor_line=2, pattern='route_no_outcome'
    )
    assert 'no_side_effects' in failed


def test_password_variable_is_rejected() -> None:
    module = _module('def foo():\n    pass\n')
    failed = _rejected_check(
        _suggestion(variables=['user.password']), module, anchor_line=2, pattern='route_no_outcome'
    )
    assert 'secrets_pii' in failed


def test_whole_object_self_is_rejected() -> None:
    module = _module('def foo():\n    pass\n')
    failed = _rejected_check(
        _suggestion(variables=['self']), module, anchor_line=2, pattern='route_no_outcome'
    )
    assert 'secrets_pii' in failed


def test_f_string_template_is_rejected() -> None:
    module = _module('def foo(name):\n    pass\n')
    failed = _rejected_check(
        _suggestion(message_template='Hello {name}', variables=['name']),
        module,
        anchor_line=2,
        pattern='route_no_outcome',
    )
    assert 'format' in failed


def test_placeholder_count_mismatch_is_rejected() -> None:
    module = _module('def foo(a, b):\n    pass\n')
    failed = _rejected_check(
        _suggestion(message_template='%s %s', variables=['a']),
        module,
        anchor_line=2,
        pattern='route_no_outcome',
    )
    assert 'format' in failed


def test_exception_level_outside_except_handler_is_rejected() -> None:
    module = _module('def foo():\n    pass\n')
    failed = _rejected_check(
        _suggestion(level='exception'), module, anchor_line=2, pattern='swallowed_exception'
    )
    assert 'level_policy' in failed


def test_debug_level_for_swallowed_exception_is_rejected() -> None:
    module = _module('def foo():\n    pass\n')
    failed = _rejected_check(
        _suggestion(level='debug'), module, anchor_line=2, pattern='swallowed_exception'
    )
    assert 'level_policy' in failed


def test_generic_error_message_is_rejected() -> None:
    module = _module('def foo():\n    pass\n')
    failed = _rejected_check(
        _suggestion(message_template='error occurred', variables=[]),
        module,
        anchor_line=2,
        pattern='route_no_outcome',
    )
    assert 'generic_message' in failed


def test_undefined_variable_is_rejected() -> None:
    module = _module('def foo():\n    pass\n')
    failed = _rejected_check(
        _suggestion(variables=['undefined_var']), module, anchor_line=2, pattern='route_no_outcome'
    )
    assert 'scope' in failed


def test_variable_only_in_if_branch_is_rejected() -> None:
    module = _module('def foo(flag):\n    if flag:\n        x = 1\n    log(x)\n')
    failed = _rejected_check(
        _suggestion(variables=['x']), module, anchor_line=4, pattern='route_no_outcome'
    )
    assert 'scope' in failed


def test_duplicate_log_nearby_is_rejected() -> None:
    module = _module('def foo():\n    logger.info("starting")\n    x = 1\n    y = 2\n')
    failed = _rejected_check(_suggestion(), module, anchor_line=4, pattern='route_no_outcome')
    assert 'duplicates' in failed


def test_error_level_inside_loop_is_rejected() -> None:
    module = _module('def foo(items):\n    for item in items:\n        pass\n')
    failed = _rejected_check(
        _suggestion(level='error'), module, anchor_line=3, pattern='swallowed_exception'
    )
    assert 'noise' in failed


def test_invalid_level_is_rejected() -> None:
    module = _module('def foo():\n    pass\n')
    failed = _rejected_check(
        _suggestion(level='trace'), module, anchor_line=2, pattern='swallowed_exception'
    )
    assert 'level_policy' in failed


def test_f_string_mixed_with_percent_is_rejected() -> None:
    module = _module('def foo(name):\n    pass\n')
    failed = _rejected_check(
        _suggestion(message_template='Hello %s {name}', variables=['x', 'name']),
        module,
        anchor_line=2,
        pattern='route_no_outcome',
    )
    assert 'format' in failed
