"""Candidate finder orchestrator across all rule modules."""

import structlog

from logfix.analysis.conventions import RepoConventions
from logfix.analysis.index import ParsedModule
from logfix.candidates.models import Candidate
from logfix.candidates.route_outcome import find_route_outcome_candidates
from logfix.candidates.swallowed import find_swallowed_exceptions
from logfix.candidates.unlogged_io import find_unlogged_io_failures

logger = structlog.get_logger()


def find_candidates(
    module: ParsedModule,
    conventions: RepoConventions | None = None,
    rules: set[str] | None = None,
) -> tuple[list[Candidate], list[str]]:
    """Find all candidate locations in a single parsed module.

    Isolates rule crashes so a failure in one rule does not abort analysis.

    Returns:
        Tuple of (list of Candidate, list of warning strings).
    """
    candidates: list[Candidate] = []
    warnings: list[str] = []

    if module.tree is None:
        if module.parse_error:
            warnings.append(f'Parse error in {module.path}: {module.parse_error}')
        return candidates, warnings

    active_rules = rules or {'swallowed_exception', 'unlogged_io_failure', 'route_no_outcome'}

    if 'swallowed_exception' in active_rules:
        try:
            candidates.extend(find_swallowed_exceptions(module, conventions))
        except Exception as e:
            msg = f'Error running swallowed_exception rule on {module.path}: {e}'
            logger.error(msg, exc_info=True)
            warnings.append(msg)

    if 'unlogged_io_failure' in active_rules:
        try:
            candidates.extend(find_unlogged_io_failures(module, conventions))
        except Exception as e:
            msg = f'Error running unlogged_io_failure rule on {module.path}: {e}'
            logger.error(msg, exc_info=True)
            warnings.append(msg)

    if 'route_no_outcome' in active_rules:
        try:
            candidates.extend(find_route_outcome_candidates(module, conventions))
        except Exception as e:
            msg = f'Error running route_no_outcome rule on {module.path}: {e}'
            logger.error(msg, exc_info=True)
            warnings.append(msg)

    return candidates, warnings
