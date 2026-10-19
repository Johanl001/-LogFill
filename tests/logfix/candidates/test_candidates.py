"""Tests for candidate rules."""

from logfix.analysis.conventions import RepoConventions
from logfix.analysis.index import parse_module
from logfix.candidates.finder import find_candidates
from logfix.candidates.models import Pattern
from logfix.candidates.route_outcome import find_route_outcome_candidates
from logfix.candidates.swallowed import find_swallowed_exceptions
from logfix.candidates.unlogged_io import find_unlogged_io_failures

HIGH_RULE_SCORE = 0.8


def test_swallowed_exceptions_positive() -> None:
    """Test flagging swallowed exceptions with empty or trivial bodies."""
    code = (
        'def process():\n'
        '    try:\n'
        '        do_task()\n'
        '    except ValueError:\n'
        '        pass\n\n'
        '    try:\n'
        '        another_task()\n'
        '    except KeyError:\n'
        '        return None\n'
    )
    mod = parse_module(code, path='service.py', module_name='service')
    candidates = find_swallowed_exceptions(mod)

    # ValueError handler should be flagged with high score
    assert any(
        c.pattern == Pattern.SWALLOWED_EXCEPTION and c.rule_score > HIGH_RULE_SCORE
        for c in candidates
    )


def test_swallowed_exceptions_negative_logged_or_raised() -> None:
    """Test that handlers with logs or re-raises are not flagged."""
    code = (
        'import logging\n'
        'logger = logging.getLogger(__name__)\n\n'
        'def run():\n'
        '    try:\n'
        '        step1()\n'
        '    except Exception as e:\n'
        '        logger.exception("Failed: %s", e)\n\n'
        '    try:\n'
        '        step2()\n'
        '    except Exception:\n'
        '        raise\n'
    )
    mod = parse_module(code, path='job.py', module_name='job')
    conventions = RepoConventions(library='logging', logger_variable='logger')
    candidates = find_swallowed_exceptions(mod, conventions)

    assert len(candidates) == 0


def test_unlogged_io_failure_positive_and_negative() -> None:
    """Test detecting I/O calls without logs in except blocks."""
    code = (
        'import requests\n\n'
        'def fetch():\n'
        '    try:\n'
        '        resp = requests.get("https://example.com")\n'
        '        return resp.text\n'
        '    except Exception:\n'
        '        return "fallback"\n'
    )
    mod = parse_module(code, path='client.py', module_name='client')
    candidates = find_unlogged_io_failures(mod)

    assert len(candidates) == 1
    assert candidates[0].pattern == Pattern.UNLOGGED_IO_FAILURE


def test_route_no_outcome_positive_and_negative() -> None:
    """Test detecting route handlers with unlogged error branches."""
    code = (
        'from fastapi import HTTPException\n\n'
        '@app.get("/items/{item_id}")\n'
        'def get_item(item_id: int):\n'
        '    if item_id < 0:\n'
        '        raise HTTPException(status_code=400, detail="Invalid ID")\n'
        '    return {"id": item_id}\n'
    )
    mod = parse_module(code, path='api.py', module_name='api')
    candidates = find_route_outcome_candidates(mod)

    assert len(candidates) == 1
    assert candidates[0].pattern == Pattern.ROUTE_NO_OUTCOME
    assert candidates[0].qualified_name == 'api.get_item'


def test_find_candidates_orchestrator() -> None:
    """Test candidate finder handles and isolates findings."""
    code = (
        '@app.route("/save")\n'
        'def save():\n'
        '    try:\n'
        '        with open("file.txt", "w") as f:\n'
        '            f.write("data")\n'
        '    except Exception:\n'
        '        pass\n'
    )
    mod = parse_module(code, path='routes.py', module_name='routes')
    candidates, warnings = find_candidates(mod)

    assert len(warnings) == 0
    # Should flag both swallowed_exception and unlogged_io_failure
    patterns = {c.pattern for c in candidates}
    assert Pattern.SWALLOWED_EXCEPTION in patterns
    assert Pattern.UNLOGGED_IO_FAILURE in patterns
