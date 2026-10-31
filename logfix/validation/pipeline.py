"""Validation pipeline orchestrating all deterministic checks on a Suggestion."""

import ast

from logfix.analysis.index import ParsedModule
from logfix.validation.ast_invariant import check_ast_invariant
from logfix.validation.duplicates import check_duplicates
from logfix.validation.format import check_format
from logfix.validation.generic_message import check_generic_message
from logfix.validation.level_policy import check_level_policy
from logfix.validation.models import CheckResult, Suggestion, ValidationContext, ValidationResult
from logfix.validation.no_side_effects import check_no_side_effects
from logfix.validation.noise import check_noise
from logfix.validation.parses import check_parses
from logfix.validation.scope import check_scope
from logfix.validation.secrets_pii import check_secrets_pii
from logfix.validation.style_match import check_style_match


def is_inside_except_handler(module: ParsedModule, anchor_line: int) -> bool:
    """Check if anchor_line is within an except handler block."""
    if module.tree is None:
        return False
    for node in ast.walk(module.tree):
        if isinstance(node, ast.ExceptHandler):
            start = getattr(node, 'lineno', 0)
            end = getattr(node, 'end_lineno', start)
            if start <= anchor_line <= end:
                return True
    return False


def validate_suggestion(
    suggestion: Suggestion,
    module: ParsedModule,
    anchor_line: int,
    pattern: str,
    ctx: ValidationContext | None = None,
) -> ValidationResult:
    """Run all validation checks on a Suggestion without short-circuiting."""
    context = ctx or ValidationContext()
    checks: list[CheckResult] = []

    # 1. format check
    checks.append(check_format(suggestion))

    # 2. no_side_effects check
    checks.append(check_no_side_effects(suggestion))

    # 3. secrets_pii check
    checks.append(check_secrets_pii(suggestion, sensitive_names=context.sensitive_names))

    # 4. level_policy check
    in_except = is_inside_except_handler(module, anchor_line)
    checks.append(check_level_policy(suggestion, pattern, inside_except_handler=in_except))

    # 5. style_match check
    checks.append(check_style_match(suggestion, conventions=context.conventions))

    # 6. generic_message check
    checks.append(check_generic_message(suggestion))

    # 7. scope check
    checks.append(check_scope(suggestion, module, anchor_line=anchor_line))

    # 8. duplicates check
    checks.append(
        check_duplicates(
            suggestion, module, anchor_line=anchor_line, conventions=context.conventions
        )
    )

    # 9. noise check
    checks.append(
        check_noise(
            suggestion,
            module,
            anchor_line=anchor_line,
            pattern=pattern,
            file_suggestion_count=context.file_suggestion_count,
        )
    )

    # 10. parses check (if patched source available)
    if context.patched_source is not None:
        checks.append(check_parses(context.patched_source, filename=module.path))

    # 11. ast_invariant check (if both original and patched source available)
    if context.original_source is not None and context.patched_source is not None:
        checks.append(
            check_ast_invariant(
                original_source=context.original_source,
                patched_source=context.patched_source,
                conventions=context.conventions,
            )
        )

    all_passed = all(c.passed for c in checks)
    return ValidationResult(
        suggestion_id=suggestion.candidate_id,
        checks=checks,
        accepted=all_passed,
    )
