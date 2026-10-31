"""Validator: checks for secrets, PII, whole sensitive objects, and credentials."""

import ast
import re

from logfix.validation.models import CheckResult, Suggestion

DEFAULT_SENSITIVE_PATTERNS = {
    'password',
    'passwd',
    'secret',
    'token',
    'api_key',
    'apikey',
    'authorization',
    'cookie',
    'session',
    'otp',
    'ssn',
    'cvv',
    'card',
    'private_key',
    'credential',
}

DISALLOWED_WHOLE_OBJECTS = {
    'self',
    'request',
    'response',
    'user',
    'config',
    'settings',
    'env',
    'headers',
    'payload',
    'body',
}

EMAIL_REGEX = re.compile(r'[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+')
PHONE_REGEX = re.compile(r'(\+?\d{1,3}[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}')
BEARER_REGEX = re.compile(r'(?i)bearer\s+[a-zA-Z0-9_\-\.=:_+/]+')
HEX_REGEX = re.compile(r'(?i)\b[0-9a-f]{32,}\b')
BASE64_REGEX = re.compile(r'\b[A-Za-z0-9+/]{32,}={0,2}\b')


def _extract_identifiers(node: ast.AST) -> list[str]:
    """Extract all identifier names and attribute names from an expression."""
    names: list[str] = []
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name):
            names.append(sub.id)
        elif isinstance(sub, ast.Attribute):
            names.append(sub.attr)
    return names


def _check_template_for_pii(template: str) -> str | None:
    """Check template for PII/tokens. Returns reason string if found, else None."""
    if EMAIL_REGEX.search(template):
        return 'Message template appears to contain an email address.'
    if PHONE_REGEX.search(template):
        return 'Message template appears to contain a phone number.'
    if BEARER_REGEX.search(template):
        return 'Message template appears to contain a Bearer token.'
    if HEX_REGEX.search(template):
        return 'Message template contains a suspicious long hexadecimal secret/key string.'
    if BASE64_REGEX.search(template):
        return 'Message template contains a suspicious long base64 secret/token string.'
    return None


def _check_whole_object_ban(tree: ast.Expression) -> str | None:
    """Check for forbidden whole object logging. Returns reason if found, else None."""
    if isinstance(tree.body, ast.Name):
        if tree.body.id.lower() in DISALLOWED_WHOLE_OBJECTS:
            return (
                f'Logging entire object "{tree.body.id}" is forbidden due to safety and leak risks.'
            )
    return None


def _check_sensitive_identifiers(tree: ast.Expression, all_sensitive: set[str]) -> str | None:
    """Check variable identifiers for sensitive terms. Returns reason if found, else None."""
    identifiers = _extract_identifiers(tree.body)
    for ident in identifiers:
        ident_lower = ident.lower()
        for sensitive in all_sensitive:
            if sensitive in ident_lower:
                return f'Variable or attribute "{ident}" matches sensitive pattern "{sensitive}".'
    return None


def check_secrets_pii(
    suggestion: Suggestion,
    sensitive_names: set[str] | None = None,
) -> CheckResult:
    """Verify that suggestion logs no secrets, PII, or forbidden whole objects."""
    all_sensitive = set(DEFAULT_SENSITIVE_PATTERNS)
    if sensitive_names:
        all_sensitive.update(s.lower() for s in sensitive_names)

    # 1. Check template for PII / tokens
    template_reason = _check_template_for_pii(suggestion.message_template)
    if template_reason:
        return CheckResult(check='secrets_pii', passed=False, reason=template_reason)

    # 2. Check variable expressions
    for var_expr_raw in suggestion.variables:
        var_expr = var_expr_raw.strip()
        try:
            tree = ast.parse(var_expr, mode='eval')
        except SyntaxError:
            return CheckResult(
                check='secrets_pii',
                passed=False,
                reason=f'Invalid variable expression: {var_expr}',
            )

        whole_obj_reason = _check_whole_object_ban(tree)
        if whole_obj_reason:
            return CheckResult(check='secrets_pii', passed=False, reason=whole_obj_reason)

        sensitive_reason = _check_sensitive_identifiers(tree, all_sensitive)
        if sensitive_reason:
            return CheckResult(check='secrets_pii', passed=False, reason=sensitive_reason)

    return CheckResult(check='secrets_pii', passed=True)
