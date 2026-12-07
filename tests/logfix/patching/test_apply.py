"""Behavior tests for the libcst-based patcher (logfix/patching/apply.py)."""

from logfix.analysis.conventions import LoggingLibrary, RepoConventions
from logfix.patching.apply import (
    ApplyResult,
    _apply_suggestion,  # noqa: PLC2701 - testing private patcher API directly
    apply_suggestions,
    validate_and_apply,
)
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
    patched, record = _apply_suggestion(
        source, _suggestion(variables=['x']), anchor_line=1, position='before'
    )
    assert record.applied
    assert record.lines_added == [1, 2, 3]
    _assert_log_position(patched, 'def foo(x):', before=True)
    assert 'import logging\nlogger = logging.getLogger(__name__)' in patched
    assert check_ast_invariant(source, patched).passed


def test_insert_after_anchor() -> None:
    source = 'def foo(x):\n    pass\n'
    patched, record = _apply_suggestion(
        source, _suggestion(variables=['x']), anchor_line=1, position='after'
    )
    assert record.applied
    assert record.lines_added == [1, 2, 5]
    _assert_log_position(patched, 'def foo(x):', before=False)
    assert check_ast_invariant(source, patched).passed


def test_existing_logger_skips_boilerplate() -> None:
    source = 'import logging\nlogger = logging.getLogger(__name__)\ndef foo(x):\n    pass\n'
    patched, record = _apply_suggestion(
        source, _suggestion(variables=['x']), anchor_line=4, position='before'
    )
    assert record.applied
    assert patched.count('import logging') == 1
    assert patched.count('logger = logging.getLogger(__name__') == 1
    assert record.lines_added == [4]
    assert check_ast_invariant(source, patched).passed


def test_insert_inside_function_body() -> None:
    source = 'def foo(x):\n    y = 1\n    pass\n'
    patched, record = _apply_suggestion(
        source, _suggestion(variables=['x', 'y']), anchor_line=3, position='after'
    )
    assert record.applied
    assert patched.index('    logger.info("Entry: %s", x, y)') > patched.index('    y = 1')
    assert check_ast_invariant(source, patched).passed


def test_no_trailing_newline() -> None:
    source = 'def foo(x):\n    pass'
    patched, record = _apply_suggestion(
        source, _suggestion(variables=['x']), anchor_line=1, position='before'
    )
    assert record.applied
    assert not patched.endswith('\n')
    assert patched.endswith('    pass')
    assert check_ast_invariant(source, patched).passed


def test_crlf_line_endings() -> None:
    source = 'def foo(x):\r\n    pass\r\n'
    patched, record = _apply_suggestion(
        source, _suggestion(variables=['x']), anchor_line=2, position='before'
    )
    assert record.applied
    assert 'logger.info("Entry: %s", x)' in patched
    assert check_ast_invariant(source, patched).passed


def test_decorated_function() -> None:
    source = '@decorator\ndef foo(x):\n    pass\n'
    patched, record = _apply_suggestion(
        source, _suggestion(variables=['x']), anchor_line=2, position='before'
    )
    assert record.applied
    assert patched.index('logger.info("Entry: %s", x)') < patched.index('@decorator')
    assert check_ast_invariant(source, patched).passed


def test_async_function() -> None:
    source = 'async def foo(x):\n    pass\n'
    patched, record = _apply_suggestion(
        source, _suggestion(variables=['x']), anchor_line=1, position='before'
    )
    assert record.applied
    assert 'async def foo(x):' in patched
    assert check_ast_invariant(source, patched).passed


def test_nested_function() -> None:
    source = 'def outer():\n    def inner(x):\n        pass\n'
    patched, record = _apply_suggestion(
        source, _suggestion(variables=['x']), anchor_line=3, position='before'
    )
    assert record.applied
    inner_start = patched.index('    def inner(x):')
    log_idx = patched.index('logger.info("Entry: %s", x)')
    assert inner_start < log_idx < patched.index('        pass')
    assert check_ast_invariant(source, patched).passed


def test_match_statement() -> None:
    source = 'match x:\n    case 1:\n        pass\n'
    patched, record = _apply_suggestion(
        source, _suggestion(variables=['x']), anchor_line=3, position='before'
    )
    assert record.applied
    assert patched.index('logger.info("Entry: %s", x)') > patched.index('    case 1:')
    assert check_ast_invariant(source, patched).passed


def test_docstring_only_module() -> None:
    source = '"""Module docstring."""\n'
    patched, record = _apply_suggestion(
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
        source,
        [
            (first, 1, 'before', None, 'route_no_outcome'),
            (second, 5, 'before', None, 'route_no_outcome'),
        ],
    )
    assert len(records) == len([first, second])
    assert all(r.applied for r in records)
    a_idx = patched.index('logger.info("A: %s", items)')
    b_idx = patched.index('logger.info("B: %s", items)')
    da_idx = patched.index('def a(items):')
    db_idx = patched.index('def b(items):')
    assert a_idx < da_idx < db_idx < b_idx
    assert check_ast_invariant(source, patched).passed


def test_apply_suggestions_rejects_invalid_suggestion() -> None:
    source = 'def foo(x):\n    pass\n'
    valid = _suggestion(message_template='OK: %s', variables=['x'])
    invalid = _suggestion(message_template='error occurred', variables=[])
    patched, records = apply_suggestions(
        source,
        [
            (valid, 1, 'before', None, 'route_no_outcome'),
            (invalid, 1, 'before', None, 'swallowed_exception'),
        ],
    )
    assert len(records) == len([valid, invalid])
    assert records[0].applied
    assert not records[1].applied
    assert records[1].rejection_reason is not None
    assert 'logger.info("OK: %s", x)' in patched
    assert check_ast_invariant(source, patched).passed


def _conventions() -> RepoConventions:
    return RepoConventions(library=LoggingLibrary.LOGGING, logger_variable='logger')


def test_validate_and_apply_accepts_valid_suggestion() -> None:
    source = 'def foo(x):\n    pass\n'
    suggestion = _suggestion(level='error', variables=['x'])
    result = validate_and_apply(
        source,
        suggestion,
        anchor_line=2,
        pattern='swallowed_exception',
        position='before',
        conventions=_conventions(),
    )
    assert isinstance(result, ApplyResult)
    assert result.accepted is True
    assert result.patched_source is not None
    assert result.record is not None
    assert result.record.applied
    assert 'logger.error("Entry: %s", x)' in result.patched_source


def test_validate_and_apply_rejects_invalid_level() -> None:
    source = 'def foo(x):\n    pass\n'
    suggestion = _suggestion(level='trace')
    result = validate_and_apply(
        source,
        suggestion,
        anchor_line=2,
        pattern='swallowed_exception',
        position='before',
        conventions=_conventions(),
    )
    assert result.accepted is False
    assert result.rejection_reasons is not None
    assert len(result.rejection_reasons) > 0


def test_validate_and_apply_rejects_placeholder_mismatch() -> None:
    source = 'def foo(x):\n    pass\n'
    suggestion = _suggestion(level='error', message_template='Entry: %s %s', variables=['x'])
    result = validate_and_apply(
        source,
        suggestion,
        anchor_line=2,
        pattern='swallowed_exception',
        position='before',
        conventions=_conventions(),
    )
    assert result.accepted is False
    assert result.rejection_reasons is not None
    assert 'Placeholder count mismatch' in result.rejection_reasons[0]


def test_validate_and_apply_rejects_secret_variable() -> None:
    source = 'def foo(password):\n    pass\n'
    suggestion = _suggestion(level='error', variables=['password'])
    result = validate_and_apply(
        source,
        suggestion,
        anchor_line=2,
        pattern='swallowed_exception',
        position='before',
        conventions=_conventions(),
    )
    assert result.accepted is False
    assert result.rejection_reasons is not None


def test_validate_and_apply_rejects_unbound_variable() -> None:
    source = 'def foo(x):\n    pass\n'
    suggestion = _suggestion(level='error', variables=['undefined_var'])
    result = validate_and_apply(
        source,
        suggestion,
        anchor_line=2,
        pattern='swallowed_exception',
        position='before',
        conventions=_conventions(),
    )
    assert result.accepted is False
    assert result.rejection_reasons is not None


def test_validate_and_apply_returns_validation_result() -> None:
    source = 'def foo(x):\n    pass\n'
    suggestion = _suggestion(level='error', variables=['x'])
    result = validate_and_apply(
        source,
        suggestion,
        anchor_line=2,
        pattern='swallowed_exception',
        position='before',
        conventions=_conventions(),
    )
    assert result.validation_result is not None
    assert result.validation_result.accepted is True
    assert len(result.validation_result.checks) > 0


def test_insert_uses_configured_logger_variable() -> None:
    source = 'def foo(x):\n    pass\n'
    conventions = RepoConventions(library=LoggingLibrary.LOGGING, logger_variable='log')
    patched, record = _apply_suggestion(
        source,
        _suggestion(variables=['x']),
        anchor_line=1,
        position='before',
        conventions=conventions,
    )
    assert record.applied
    assert 'log.info("Entry: %s", x)' in patched
    assert 'import logging\nlog = logging.getLogger(__name__)' in patched
    assert check_ast_invariant(source, patched, conventions=conventions).passed


def test_local_logger_does_not_suppress_boilerplate() -> None:
    source = 'def foo(x):\n    logger = logging.getLogger(__name__)\n    pass\n'
    patched, record = _apply_suggestion(
        source, _suggestion(variables=['x']), anchor_line=1, position='before'
    )
    assert record.applied
    # The logger is local to the function, so module-level boilerplate is still required.
    assert patched.count('import logging') == 1
    assert 'logger = logging.getLogger(__name__)' in patched
    assert check_ast_invariant(source, patched).passed


def test_boilerplate_for_structlog() -> None:
    source = 'def foo(x):\n    pass\n'
    conventions = RepoConventions(library=LoggingLibrary.STRUCTLOG, logger_variable='logger')
    patched, record = _apply_suggestion(
        source, _suggestion(), anchor_line=1, position='before', conventions=conventions
    )
    assert record.applied
    assert 'import structlog' in patched
    assert 'logger = structlog.get_logger()' in patched
    assert check_ast_invariant(source, patched, conventions=conventions).passed


def test_boilerplate_for_loguru() -> None:
    source = 'def foo(x):\n    pass\n'
    conventions = RepoConventions(library=LoggingLibrary.LOGURU, logger_variable='logger')
    patched, record = _apply_suggestion(
        source, _suggestion(), anchor_line=1, position='before', conventions=conventions
    )
    assert record.applied
    assert 'from loguru import logger' in patched
    assert check_ast_invariant(source, patched, conventions=conventions).passed
