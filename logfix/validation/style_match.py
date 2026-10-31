"""Validator: checks adherence to detected repository logging style and conventions."""

from logfix.analysis.conventions import RepoConventions
from logfix.validation.models import CheckResult, Suggestion

MIN_CONFIDENCE = 0.6


def _check_capitalization(template: str, conventions: RepoConventions) -> str | None:
    """Check capitalization convention. Returns reason if violated, else None."""
    first_letter = next((ch for ch in template if ch.isalpha()), None)
    if first_letter is None:
        return None
    is_capitalized = first_letter.isupper()
    if conventions.capitalization and not is_capitalized:
        return (
            f'Repository conventions require capitalized log messages, '
            f'but "{template}" starts with lowercase "{first_letter}".'
        )
    if not conventions.capitalization and is_capitalized:
        return (
            f'Repository conventions require lowercase log messages, '
            f'but "{template}" starts with uppercase "{first_letter}".'
        )
    return None


def _check_trailing_period(template: str, conventions: RepoConventions) -> str | None:
    """Check trailing period convention. Returns reason if violated, else None."""
    ends_with_period = template.endswith('.')
    if conventions.trailing_period and not ends_with_period:
        return (
            f'Repository conventions require trailing period in log messages, '
            f'but "{template}" does not end with a period.'
        )
    if not conventions.trailing_period and ends_with_period:
        return (
            f'Repository conventions disallow trailing periods in log messages, '
            f'but "{template}" ends with a period.'
        )
    return None


def check_style_match(
    suggestion: Suggestion,
    conventions: RepoConventions | None,
) -> CheckResult:
    """Verify that suggestion matches repository logging style conventions."""
    if conventions is None or conventions.confidence < MIN_CONFIDENCE:
        return CheckResult(check='style_match', passed=True)

    template = suggestion.message_template.strip()
    if not template:
        return CheckResult(
            check='style_match', passed=False, reason='Message template cannot be empty.'
        )

    if reason := _check_capitalization(template, conventions):
        return CheckResult(check='style_match', passed=False, reason=reason)

    if reason := _check_trailing_period(template, conventions):
        return CheckResult(check='style_match', passed=False, reason=reason)

    return CheckResult(check='style_match', passed=True)
