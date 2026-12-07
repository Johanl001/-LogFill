"""Tests for logfix.generation.context."""

from logfix.analysis.conventions import LoggingLibrary, RepoConventions
from logfix.analysis.index import parse_module
from logfix.candidates.models import Candidate, Pattern
from logfix.generation.context import build_context, scan_and_redact


def _candidate(anchor_line: int = 5, pattern: Pattern = Pattern.SWALLOWED_EXCEPTION) -> Candidate:
    return Candidate(
        id='c1',
        file='mod.py',
        qualified_name='mod.process',
        pattern=pattern,
        anchor_line=anchor_line,
        position='before',
        rule_score=0.9,
    )


def _module(source: str):
    return parse_module(source=source, path='mod.py', module_name='mod')


def _conventions() -> RepoConventions:
    return RepoConventions(library=LoggingLibrary.LOGGING, logger_variable='logger')


def test_build_context_happy_path() -> None:
    source = 'def process():\n    try:\n        do_task()\n    except ValueError:\n        pass'
    mod = _module(source)
    ctx = build_context(_candidate(anchor_line=5), mod, _conventions())

    assert ctx is not None
    assert ctx.function_source == source
    assert ctx.class_name is None
    assert ctx.candidate.id == 'c1'
    assert ctx.candidate.file == 'mod.py'
    assert 'error' in ctx.allowed_levels
    assert 'exception' in ctx.allowed_levels
    assert 'warning' in ctx.allowed_levels
    assert 'debug' not in ctx.allowed_levels
    assert isinstance(ctx.in_scope_variables, list)
    assert 'do_task' not in ctx.in_scope_variables
    assert ctx.prompt_version == 'v1'


def test_build_context_skips_when_no_enclosing_function() -> None:
    source = 'x = 1\n'
    mod = _module(source)
    ctx = build_context(_candidate(anchor_line=1), mod, _conventions())
    assert ctx is None


def test_build_context_includes_in_scope_variables() -> None:
    source = (
        'def process(item):\n'
        '    try:\n'
        '        do_task(item)\n'
        '    except ValueError:\n'
        '        pass\n'
    )
    mod = _module(source)
    ctx = build_context(_candidate(anchor_line=5), mod, _conventions())
    assert ctx is not None
    assert 'item' in ctx.in_scope_variables


def test_build_context_redacts_secret_and_skips() -> None:
    source = (
        'def process():\n'
        '    try:\n'
        '        password = "s3cret"\n'
        '        do_task(password)\n'
        '    except ValueError:\n'
        '        pass\n'
    )
    mod = _module(source)
    ctx = build_context(_candidate(anchor_line=6), mod, _conventions())
    assert ctx is None


def test_build_context_trims_docstrings_under_token_budget() -> None:
    source = (
        'def helper():\n'
        '    """A very long docstring with many words that should be trimmed under budget."""\n'
        '    return 1\n'
        '\n'
        'def process():\n'
        '    try:\n'
        '        helper()\n'
        '    except ValueError:\n'
        '        pass\n'
    )
    mod = _module(source)
    ctx = build_context(_candidate(anchor_line=9), mod, _conventions(), token_budget=10)
    assert ctx is not None
    assert ctx.callee_docstrings == []


def test_build_context_keeps_callee_signatures() -> None:
    source = (
        'def helper(x: int) -> int:\n'
        '    return x\n'
        '\n'
        'def process():\n'
        '    try:\n'
        '        helper(1)\n'
        '    except ValueError:\n'
        '        pass\n'
    )
    mod = _module(source)
    ctx = build_context(_candidate(anchor_line=8), mod, _conventions())
    assert ctx is not None
    assert any('helper' in sig for sig in ctx.callee_signatures)


def test_build_context_uses_conventions() -> None:
    source = 'def process():\n    try:\n        do_task()\n    except ValueError:\n        pass\n'
    mod = _module(source)
    ctx = build_context(_candidate(anchor_line=5), mod, _conventions())
    assert ctx is not None
    assert ctx.conventions.library.value == 'logging'
    assert ctx.conventions.logger_variable == 'logger'


def test_build_context_skips_when_callee_docstring_has_secret() -> None:
    source = (
        'def helper():\n'
        '    """Connect with token=abc123secret"""\n'
        '    return 1\n'
        '\n'
        'def process():\n'
        '    try:\n'
        '        helper()\n'
        '    except ValueError:\n'
        '        pass\n'
    )
    mod = _module(source)
    ctx = build_context(_candidate(anchor_line=7), mod, _conventions())
    assert ctx is None


def test_build_context_skips_when_similar_log_has_secret() -> None:
    source = (
        'def process():\n'
        '    try:\n'
        '        do_task()\n'
        '    except ValueError:\n'
        '        logger.error("task failed with token=abc123secret")\n'
        '        pass\n'
    )
    mod = _module(source)
    ctx = build_context(_candidate(anchor_line=3), mod, _conventions())
    assert ctx is None


def test_scan_and_redact_redacts_email() -> None:
    redacted, had = scan_and_redact('Contact admin@example.com for help')
    assert had is True
    assert 'admin@example.com' not in redacted
    assert '[REDACTED]' in redacted


def test_scan_and_redact_redacts_bearer_token() -> None:
    redacted, had = scan_and_redact('Authorization: Bearer abc123def456')
    assert had is True
    assert 'Bearer' not in redacted


def test_scan_and_redact_redacts_long_hex() -> None:
    redacted, had = scan_and_redact('hash = deadbeefdeadbeefdeadbeefdeadbeef')
    assert had is True
    assert 'deadbeef' not in redacted


def test_scan_and_redact_redacts_long_base64() -> None:
    redacted, had = scan_and_redact('data = ' + 'A' * 40)
    assert had is True
    assert 'A' * 40 not in redacted


def test_scan_and_redact_no_redaction_when_clean() -> None:
    redacted, had = scan_and_redact('x = 1 + 2')
    assert had is False
    assert redacted == 'x = 1 + 2'


def test_scan_and_redact_redacts_sensitive_names() -> None:
    redacted, had = scan_and_redact('session_id = 123')
    assert had is True
    assert 'session_id' not in redacted
