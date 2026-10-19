"""Candidate data models and identifiers."""

import hashlib
import sys
from enum import Enum

from pydantic import BaseModel, Field

if sys.version_info >= (3, 11):  # noqa: UP036
    from enum import StrEnum
else:

    class StrEnum(str, Enum):  # noqa: UP042
        """Fallback StrEnum for Python < 3.11."""


class Pattern(StrEnum):
    """Missing log pattern categories."""

    SWALLOWED_EXCEPTION = 'swallowed_exception'
    UNLOGGED_IO_FAILURE = 'unlogged_io_failure'
    ROUTE_NO_OUTCOME = 'route_no_outcome'
    RETRY_NO_TRACE = 'retry_no_trace'
    DECISION_NO_TRACE = 'decision_no_trace'
    ERROR_RETURN_NO_REASON = 'error_return_no_reason'


class Candidate(BaseModel):
    """Represents a location where a log statement is likely missing."""

    id: str
    file: str
    qualified_name: str
    pattern: Pattern
    anchor_line: int
    position: str = 'before'  # 'before' | 'after' | 'first_in_block'
    rule_score: float = Field(ge=0.0, le=1.0)


def generate_candidate_id(
    file: str,
    qualified_name: str,
    pattern: Pattern,
    anchor_line: int,
    anchor_key: str = '',
) -> str:
    """Generate a deterministic SHA-1 candidate ID."""
    token = f'{file}:{qualified_name}:{pattern.value}:{anchor_line}:{anchor_key}'
    return hashlib.sha1(token.encode('utf-8')).hexdigest()
