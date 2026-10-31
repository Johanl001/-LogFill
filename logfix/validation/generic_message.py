"""Validator: checks that log messages are informative and not generic placeholders."""

import re

from logfix.validation.models import CheckResult, Suggestion

GENERIC_PHRASES = [
    'error occurred',
    'an error occurred',
    'something went wrong',
    'failed',
    'operation failed',
    'exception happened',
    'exception occurred',
    'caught exception',
    'unexpected error',
    'unknown error',
    'failure',
    'got an error',
    'there was an error',
    'bad request',
]

MIN_DESCRIPTIVE_WORDS = 2
ERROR_KEYWORDS = {'error', 'failed', 'exception', 'failure', 'warn'}


def check_generic_message(suggestion: Suggestion) -> CheckResult:
    """Verify that message_template is descriptive and does not use generic error clichés."""
    template = suggestion.message_template.strip()
    # Strip %s/%r placeholders, punctuation, and lowercase
    cleaned = re.sub(r'%[sr%]', '', template).strip(' :;.-_!?\t\n').lower()

    # Exact or near-exact match against generic phrases
    for phrase in GENERIC_PHRASES:
        if cleaned == phrase or cleaned.startswith(f'{phrase}:') or cleaned.endswith(f': {phrase}'):
            return CheckResult(
                check='generic_message',
                passed=False,
                reason=(
                    f'Message template "{suggestion.message_template}" is too generic. '
                    'Log statements must describe the specific operation being performed.'
                ),
            )

    # Word count check on cleaned text: should have at least 2 descriptive words
    words = [w for w in re.split(r'\W+', cleaned) if w]
    if len(words) < MIN_DESCRIPTIVE_WORDS and any(w in ERROR_KEYWORDS for w in words):
        return CheckResult(
            check='generic_message',
            passed=False,
            reason=(
                f'Message template "{suggestion.message_template}" does not name '
                'the specific operation. Provide contextual details about what was attempted.'
            ),
        )

    return CheckResult(check='generic_message', passed=True)
