"""Behavior tests for the libcst-based patcher (logfix/patching/apply.py)."""

from logfix.patching.apply import apply_suggestion, apply_suggestions
from logfix.validation.ast_invariant import check_ast_invariant
from logfix.validation.models import Suggestion


def _suggestion(
    level: str = 'info',
    message_template: str = 'Entry: %s',
    variables: list[str] | None = None,
) -> Suggestion:
    return Suggestion(
        candidate_id='test-candidate',
        level=level,
        message_template=message_template,
        variables=variables or [],
        rationale='test',
        confidence=1.0,
    )


def _assert_log_position(patched: str, anchor_text: str, before: bool) -> None:
    log_idx = patched.index('logger.info')
    anchor_idx = patched.index(anchor_text)
    if before:
        assert log_idx < anchor_idx, 'log statement should appear before the anchor'
    else:
        assert log_idx > anchor_idx, 'log statement should appear after the anchor'


def test_insert_before_anchor_adds_boilerplate_and_log() -> None:
    source = 'def foo(x):\n    pass\n'
    patched, record = apply_suggestion(
        source, _suggestion(variables=['x']), anchor_line=1, position='before'
    )
    assert record.applied
    assert record.lines_added == [1, 2, 3]
    _assert_log_position(patched, 'def foo(x):', before=True)
    assert 'import logging\nlogger = logging.getLogger(__name__)' in patched
    assert check_ast_invariant(source, patched).passed


def test_insert_after_anchor() -> None:
    source = 'def foo(x):\n    pass\n'
    patched, record = apply_suggestion(
        source, _suggestion(variables=['x']), anchor_line=1, position='after'
    )
    assert record.applied
    assert record.lines_added == [1, 2, 5]
    _assert_log_position(patched, 'def foo(x):', before=False)
    assert check_ast_invariant(source, patched).passed


def test_existing_logger_skips_boilerplate() -> None:
    source = 'import logging\nlogger = logging.getLogger(__name__)\ndef foo(x):\n    pass\n'
    patched, record = apply_suggestion(
        source, _suggestion(variables=['x']), anchor_line=4, position='before'
    )
    assert record.applied
    assert patched.count('import logging') == 1
    assert patched.count('logger = logging.getLogger(__name__') == 1
    assert record.lines_added == [4]
    assert check_ast_invariant(source, patched).passed


def test_insert_inside_function_body() -> None:
    source = 'def foo(x):\n    y = 1\n    pass\n'
    patched, record = apply_suggestion(
        source, _suggestion(variables=['x', 'y']), anchor_line=3, position='after'
    )
    assert record.applied
    assert patched.index('    logger.info("Entry: %s", x, y)') > patched.index('    y = 1')
    assert check_ast_invariant(source, patched).passed


def test_no_trailing_newline() -> None:
    source = 'def foo(x):\n    pass'
    patched, record = apply_suggestion(
        source, _suggestion(variables=['x']), anchor_line=1, position='before'
    )
    assert record.applied
    assert not patched.endswith('\n')
    assert patched.endswith('    pass')
    assert check_ast_invariant(source, patched).passed


def test_crlf_line_endings() -> None:
    source = 'def foo(x):\r\n    pass\r\n'
    patched, record = apply_suggestion(
        source, _suggestion(variables=['x']), anchor_line=2, position='before'
    )
    assert record.applied
    assert 'logger.info("Entry: %s", x)' in patched
    assert check_ast_invariant(source, patched).passed


def test_decorated_function() -> None:
    source = '@decorator\ndef foo(x):\n    pass\n'
    patched, record = apply_suggestion(
        source, _suggestion(variables=['x']), anchor_line=2, position='before'
    )
    assert record.applied
    assert patched.index('logger.info("Entry: %s", x)') < patched.index('@decorator')
    assert check_ast_invariant(source, patched).passed


def test_async_function() -> None:
    source = 'async def foo(x):\n    pass\n'
    patched, record = apply_suggestion(
        source, _suggestion(variables=['x']), anchor_line=1, position='before'
    )
    assert record.applied
    assert 'async def foo(x):' in patched
    assert check_ast_invariant(source, patched).passed


def test_nested_function() -> None:
    source = 'def outer():\n    def inner(x):\n        pass\n'
    patched, record = apply_suggestion(
        source, _suggestion(variables=['x']), anchor_line=3, position='before'
    )
    assert record.applied
    inner_start = patched.index('    def inner(x):')
    log_idx = patched.index('logger.info("Entry: %s", x)')
    assert inner_start < log_idx < patched.index('        pass')
    assert check_ast_invariant(source, patched).passed


def test_match_statement() -> None:
    source = 'match x:\n    case 1:\n        pass\n'
    patched, record = apply_suggestion(
        source, _suggestion(variables=['x']), anchor_line=3, position='before'
    )
    assert record.applied
    assert patched.index('logger.info("Entry: %s", x)') > patched.index('    case 1:')
    assert check_ast_invariant(source, patched).passed


def test_docstring_only_module() -> None:
    source = '"""Module docstring."""\n'
    patched, record = apply_suggestion(
        source, _suggestion(variables=[]), anchor_line=1, position='before'
    )
    assert record.applied
    assert 'logger.info("Entry: %s")' in patched
    assert check_ast_invariant(source, patched).passed


def test_multiple_suggestions_bottom_to_top() -> None:
    source = 'def a(items):\n    pass\n\ndef b(items):\n    pass\n'
    first = _suggestion(message_template='A: %s', variables=['items'])
    second = _suggestion(message_template='B: %s', variables=['items'])
    patched, records = apply_suggestions(
        source, [(first, 1, 'before', None), (second, 5, 'before', None)]
    )
    assert len(records) == len([first, second])
    assert all(r.applied for r in records)
    a_idx = patched.index('logger.info("A: %s", items)')
    b_idx = patched.index('logger.info("B: %s", items)')
    da_idx = patched.index('def a(items):')
    db_idx = patched.index('def b(items):')
    assert a_idx < da_idx < db_idx < b_idx
    assert check_ast_invariant(source, patched).passed
