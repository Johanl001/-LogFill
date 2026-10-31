"""Validator: checks message template format, length, and placeholder counts."""

import re

from logfix.validation.models import CheckResult, Suggestion

MAX_TEMPLATE_LENGTH = 120
PLACEHOLDER_REGEX = re.compile(r'(?<!%)%([a-zA-Z%])')


def check_format(suggestion: Suggestion) -> CheckResult:
    """Verify that message_template uses lazy %s/%r formatting and matches variable count."""
    template = suggestion.message_template

    if len(template) > MAX_TEMPLATE_LENGTH:
        return CheckResult(
            check='format',
            passed=False,
            reason=(
                f'Message template exceeds maximum length of {MAX_TEMPLATE_LENGTH} characters '
                f'(got {len(template)}).'
            ),
        )

    # Check for disallowed formatting styles: f-string or str.format braces
    # e.g., "Hello {user}" or "{}"
    if re.search(r'(?<!\{)\{[^{}]*\}(?!\})', template):
        return CheckResult(
            check='format',
            passed=False,
            reason=(
                'Message template contains {}-style placeholders. Use %s or %r for lazy formatting.'
            ),
        )

    # Find percent placeholders
    raw_specs = PLACEHOLDER_REGEX.findall(template)
    # Filter out escaped %%
    specs = [s for s in raw_specs if s != '%']

    disallowed = [s for s in specs if s not in {'s', 'r'}]
    if disallowed:
        return CheckResult(
            check='format',
            passed=False,
            reason=(
                'Message template uses disallowed format specifiers: '
                f'%{", %".join(disallowed)}. Only %s and %r are allowed.'
            ),
        )

    if len(specs) != len(suggestion.variables):
        return CheckResult(
            check='format',
            passed=False,
            reason=(
                f'Placeholder count mismatch: template has {len(specs)} placeholder(s) '
                f'(%s/%r), but {len(suggestion.variables)} variable(s) provided.'
            ),
        )

    return CheckResult(check='format', passed=True)
