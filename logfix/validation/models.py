"""Data models for validation and suggestions."""

from dataclasses import dataclass

from pydantic import BaseModel, Field

from logfix.analysis.conventions import RepoConventions


class Suggestion(BaseModel):
    """LLM-generated log suggestion schema."""

    candidate_id: str
    level: str  # debug | info | warning | error | exception
    message_template: str  # %s / %r placeholders only, max 120 chars
    variables: list[str] = Field(default_factory=list)  # variable names / expressions
    rationale: str  # max 200 chars; displayed in PR comment
    confidence: float = Field(ge=0.0, le=1.0)


class CheckResult(BaseModel):
    """Result of an individual validation check."""

    check: str
    passed: bool
    reason: str = ''


class ValidationResult(BaseModel):
    """Aggregated validation output for a suggestion."""

    suggestion_id: str
    checks: list[CheckResult]
    accepted: bool


@dataclass
class ValidationContext:
    """Optional context for suggestion validation.

    Groups the parameters that are only needed for a subset of checks
    (parses, ast_invariant, level_policy, style_match, noise, secrets_pii).
    """

    original_source: str | None = None
    patched_source: str | None = None
    conventions: RepoConventions | None = None
    file_suggestion_count: int = 0
    sensitive_names: set[str] | None = None
