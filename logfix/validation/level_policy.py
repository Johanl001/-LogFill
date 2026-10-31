"""Validator: checks log levels against pattern policy and exception handler rules."""

from pathlib import Path
from typing import Any

import yaml

from logfix.validation.models import CheckResult, Suggestion

DEFAULT_POLICY_PATH = Path(__file__).parent / 'level_policy.yml'


def load_level_policy(policy_path: Path | None = None) -> dict[str, list[str]]:
    """Load pattern to allowed levels mapping."""
    path = policy_path or DEFAULT_POLICY_PATH
    if not path.exists():
        # Fallback defaults if file missing
        return {
            'swallowed_exception': ['error', 'exception', 'warning'],
            'unlogged_io_failure': ['error', 'exception', 'warning'],
            'route_no_outcome': ['info', 'warning', 'error'],
            'retry_no_trace': ['warning', 'info', 'debug'],
            'decision_no_trace': ['info', 'debug'],
            'error_return_no_reason': ['warning', 'error', 'debug'],
        }

    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding='utf-8')) or {}
    patterns = data.get('patterns', {})
    res: dict[str, list[str]] = {}
    for pat, config in patterns.items():
        res[pat] = config.get('allowed_levels', [])
    return res


def check_level_policy(
    suggestion: Suggestion,
    pattern: str,
    inside_except_handler: bool = False,
    policy_path: Path | None = None,
) -> CheckResult:
    """Verify that suggestion level conforms to pattern policy and handler context."""
    level = suggestion.level.lower()

    if level == 'exception' and not inside_except_handler:
        return CheckResult(
            check='level_policy',
            passed=False,
            reason='Level "exception" is only permitted inside an except handler block.',
        )

    policy = load_level_policy(policy_path)
    allowed = policy.get(pattern)

    if allowed is None:
        # If pattern is unknown, require standard levels
        allowed = ['debug', 'info', 'warning', 'error', 'exception']

    if level not in allowed:
        return CheckResult(
            check='level_policy',
            passed=False,
            reason=(
                f'Level "{level}" is not permitted for pattern "{pattern}". '
                f'Allowed levels: {", ".join(allowed)}.'
            ),
        )

    return CheckResult(check='level_policy', passed=True)
