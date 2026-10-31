"""Tests for all Phase 2 deterministic validation modules."""

import pytest
from logfix.analysis.conventions import RepoConventions
from logfix.analysis.index import ParsedModule, parse_module
from logfix.validation.ast_invariant import check_ast_invariant
from logfix.validation.duplicates import check_duplicates
from logfix.validation.format import check_format
from logfix.validation.generic_message import check_generic_message
from logfix.validation.level_policy import check_level_policy
from logfix.validation.models import Suggestion, ValidationContext
from logfix.validation.no_side_effects import check_no_side_effects
from logfix.validation.noise import check_noise
from logfix.validation.parses import check_parses
from logfix.validation.pipeline import validate_suggestion
from logfix.validation.scope import check_scope
from logfix.validation.secrets_pii import check_secrets_pii
from logfix.validation.style_match import check_style_match

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _suggestion(  # noqa: PLR0913, PLR0917
    level: str = 'info',
    message_template: str = 'Processed item: %s',
    variables: list[str] | None = None,
    candidate_id: str = 'test-candidate',
    confidence: float = 1.0,
    rationale: str = 'test',
) -> Suggestion:
    return Suggestion(
        candidate_id=candidate_id,
        level=level,
        message_template=message_template,
        variables=variables or [],
        rationale=rationale,
        confidence=confidence,
    )


def _module(source: str, path: str = 'test_module.py') -> ParsedModule:
    return parse_module(source=source, path=path)


def _conv(**kwargs) -> RepoConventions:
    defaults = {'library': 'logging', 'confidence': 1.0}
    defaults.update(kwargs)
    return RepoConventions(**defaults)


# ---------------------------------------------------------------------------
# parses
# ---------------------------------------------------------------------------


def test_parses_accepts_valid_source() -> None:
    result = check_parses('x = 1\n')
    assert result.passed is True


def test_parses_accepts_empty_source() -> None:
    result = check_parses('')
    assert result.passed is True


def test_parses_rejects_syntax_error() -> None:
    result = check_parses('x = \n')
    assert result.passed is False
    assert result.check == 'parses'


def test_parses_rejects_unclosed_parenthesis() -> None:
    result = check_parses('def foo(a:\n')
    assert result.passed is False


def test_parses_rejects_invalid_token() -> None:
    result = check_parses('@invalid\n')
    assert result.passed is False


def test_parses_rejects_mismatched_indent() -> None:
    result = check_parses('def foo():\n  x = 1\n    y = 2\n')
    assert result.passed is False


def test_parses_rejects_invalid_syntax_at_eof() -> None:
    result = check_parses('x =\n')
    assert result.passed is False


def test_parses_rejects_unclosed_string() -> None:
    result = check_parses('x = "unterminated\n')
    assert result.passed is False


def test_parses_rejects_break_outside_loop() -> None:
    result = check_parses('break\n')
    assert result.passed is False


def test_parses_rejects_invalid_decorator() -> None:
    result = check_parses('@\ndef foo():\n    pass\n')
    assert result.passed is False


def test_parses_rejects_empty_class_body_without_pass() -> None:
    result = check_parses('class Foo:\n')
    assert result.passed is False


def test_parses_rejects_null_bytes() -> None:
    result = check_parses('x = 1\x00\n')
    assert result.passed is False


# ---------------------------------------------------------------------------
# no_side_effects
# ---------------------------------------------------------------------------


def test_no_side_effects_accepts_name() -> None:
    result = check_no_side_effects(_suggestion(variables=['user']))
    assert result.passed is True


def test_no_side_effects_accepts_attribute_chain_depth_3() -> None:
    result = check_no_side_effects(_suggestion(variables=['a.b.c']))
    assert result.passed is True


def test_no_side_effects_accepts_constant() -> None:
    result = check_no_side_effects(_suggestion(variables=['42', '"hello"', 'None', 'True']))
    assert result.passed is True


def test_no_side_effects_accepts_len_call() -> None:
    result = check_no_side_effects(_suggestion(variables=['len(items)']))
    assert result.passed is True


def test_no_side_effects_accepts_multiple_safe_vars() -> None:
    result = check_no_side_effects(_suggestion(variables=['user.id', 'len(items)', 'status']))
    assert result.passed is True


def test_no_side_effects_accepts_attribute_depth_1() -> None:
    result = check_no_side_effects(_suggestion(variables=['user.name']))
    assert result.passed is True


def test_no_side_effects_accepts_attribute_depth_2() -> None:
    result = check_no_side_effects(_suggestion(variables=['user.profile.name']))
    assert result.passed is True


def test_no_side_effects_accepts_mixed_expressions() -> None:
    result = check_no_side_effects(_suggestion(variables=['user', 'user.id', 'len(items)', '42']))
    assert result.passed is True


def test_no_side_effects_rejects_function_call() -> None:
    result = check_no_side_effects(_suggestion(variables=['foo()']))
    assert result.passed is False
    assert result.check == 'no_side_effects'


def test_no_side_effects_rejects_pop_call() -> None:
    result = check_no_side_effects(_suggestion(variables=['items.pop()']))
    assert result.passed is False


def test_no_side_effects_rejects_await() -> None:
    result = check_no_side_effects(_suggestion(variables=['await foo()']))
    assert result.passed is False


def test_no_side_effects_rejects_yield() -> None:
    result = check_no_side_effects(_suggestion(variables=['yield x']))
    assert result.passed is False


def test_no_side_effects_rejects_subscript_with_call() -> None:
    result = check_no_side_effects(_suggestion(variables=['items[foo()]']))
    assert result.passed is False


def test_no_side_effects_rejects_walrus() -> None:
    result = check_no_side_effects(_suggestion(variables=['(x := 1)']))
    assert result.passed is False


def test_no_side_effects_rejects_attribute_depth_4() -> None:
    result = check_no_side_effects(_suggestion(variables=['a.b.c.d']))
    assert result.passed is False


def test_no_side_effects_rejects_invalid_expression() -> None:
    result = check_no_side_effects(_suggestion(variables=['not valid syntax !!']))
    assert result.passed is False


# ---------------------------------------------------------------------------
# format
# ---------------------------------------------------------------------------


def test_format_accepts_percent_s_single() -> None:
    result = check_format(_suggestion(message_template='Hello %s', variables=['name']))
    assert result.passed is True


def test_format_accepts_percent_r_single() -> None:
    result = check_format(_suggestion(message_template='Value: %r', variables=['val']))
    assert result.passed is True


def test_format_accepts_only_s_and_r() -> None:
    result = check_format(_suggestion(message_template='%s and %r', variables=['a', 'b']))
    assert result.passed is True


def test_format_accepts_escaped_percent() -> None:
    result = check_format(_suggestion(message_template='100%% done', variables=[]))
    assert result.passed is True


def test_format_accepts_no_placeholders_no_vars() -> None:
    result = check_format(_suggestion(message_template='Static message', variables=[]))
    assert result.passed is True


def test_format_accepts_exactly_120_chars() -> None:
    template = 'a' * 118 + '%s'
    result = check_format(_suggestion(message_template=template, variables=['x']))
    assert result.passed is True


def test_format_accepts_percent_with_text() -> None:
    result = check_format(
        _suggestion(
            message_template='Error loading %s: %s',
            variables=['file', 'err'],
        )
    )
    assert result.passed is True


def test_format_rejects_f_string_braces() -> None:
    result = check_format(_suggestion(message_template='Hello {name}', variables=['name']))
    assert result.passed is False
    assert result.check == 'format'


def test_format_rejects_format_braces() -> None:
    result = check_format(_suggestion(message_template='Hello {}', variables=['name']))
    assert result.passed is False


def test_format_rejects_placeholder_count_mismatch() -> None:
    result = check_format(_suggestion(message_template='%s %s', variables=['only_one']))
    assert result.passed is False


def test_format_rejects_disallowed_specifier_percent_d() -> None:
    result = check_format(_suggestion(message_template='Count: %d', variables=['n']))
    assert result.passed is False


def test_format_rejects_disallowed_specifier_percent_f() -> None:
    result = check_format(_suggestion(message_template='Price: %f', variables=['p']))
    assert result.passed is False


def test_format_rejects_over_120_chars() -> None:
    template = 'a' * 121
    result = check_format(_suggestion(message_template=template, variables=[]))
    assert result.passed is False


def test_format_rejects_mixed_percent_and_braces() -> None:
    result = check_format(
        _suggestion(
            message_template='Hello %s {name}',
            variables=['x', 'name'],
        )
    )
    assert result.passed is False


def test_format_rejects_percent_s_with_no_vars() -> None:
    result = check_format(_suggestion(message_template='Hello %s', variables=[]))
    assert result.passed is False


# ---------------------------------------------------------------------------
# secrets_pii
# ---------------------------------------------------------------------------


def test_secrets_pii_accepts_safe_variable() -> None:
    result = check_secrets_pii(_suggestion(variables=['user_id', 'order_count']))
    assert result.passed is True


def test_secrets_pii_accepts_safe_attribute_chain() -> None:
    result = check_secrets_pii(_suggestion(variables=['order.id', 'request.status_code']))
    assert result.passed is True


def test_secrets_pii_accepts_len_expression() -> None:
    result = check_secrets_pii(_suggestion(variables=['len(items)']))
    assert result.passed is True


def test_secrets_pii_accepts_constant_only() -> None:
    result = check_secrets_pii(_suggestion(message_template='Operation completed', variables=[]))
    assert result.passed is True


def test_secrets_pii_accepts_non_sensitive_attribute() -> None:
    result = check_secrets_pii(_suggestion(variables=['config.debug_mode']))
    assert result.passed is True


def test_secrets_pii_accepts_attribute_not_whole_object() -> None:
    result = check_secrets_pii(_suggestion(variables=['self.id']))
    assert result.passed is True


def test_secrets_pii_accepts_safe_message_template() -> None:
    result = check_secrets_pii(
        _suggestion(
            message_template='Payment processed for order: %s',
            variables=['order_id'],
        )
    )
    assert result.passed is True


def test_secrets_pii_accepts_sensitive_names_from_config() -> None:
    result = check_secrets_pii(
        _suggestion(variables=['user_name']),
        sensitive_names={'internal_id'},
    )
    assert result.passed is True


def test_secrets_pii_rejects_password_variable() -> None:
    result = check_secrets_pii(_suggestion(variables=['user.password']))
    assert result.passed is False
    assert result.check == 'secrets_pii'


def test_secrets_pii_rejects_token_variable() -> None:
    result = check_secrets_pii(_suggestion(variables=['api_token']))
    assert result.passed is False


def test_secrets_pii_rejects_secret_variable() -> None:
    result = check_secrets_pii(_suggestion(variables=['session_secret']))
    assert result.passed is False


def test_secrets_pii_rejects_whole_object_self() -> None:
    result = check_secrets_pii(_suggestion(variables=['self']))
    assert result.passed is False


def test_secrets_pii_rejects_whole_object_request() -> None:
    result = check_secrets_pii(_suggestion(variables=['request']))
    assert result.passed is False


def test_secrets_pii_rejects_whole_object_user() -> None:
    result = check_secrets_pii(_suggestion(variables=['user']))
    assert result.passed is False


def test_secrets_pii_rejects_email_in_template() -> None:
    result = check_secrets_pii(
        _suggestion(message_template='Contact admin@example.com', variables=[])
    )
    assert result.passed is False


def test_secrets_pii_rejects_bearer_token_in_template() -> None:
    result = check_secrets_pii(_suggestion(message_template='Bearer abc123token', variables=[]))
    assert result.passed is False


# ---------------------------------------------------------------------------
# level_policy
# ---------------------------------------------------------------------------


def test_level_policy_accepts_error_for_swallowed_exception() -> None:
    result = check_level_policy(_suggestion(level='error'), pattern='swallowed_exception')
    assert result.passed is True


def test_level_policy_accepts_exception_in_except_handler() -> None:
    result = check_level_policy(
        _suggestion(level='exception'),
        pattern='swallowed_exception',
        inside_except_handler=True,
    )
    assert result.passed is True


def test_level_policy_accepts_warning_for_route_no_outcome() -> None:
    result = check_level_policy(_suggestion(level='warning'), pattern='route_no_outcome')
    assert result.passed is True


def test_level_policy_accepts_info_for_route_no_outcome() -> None:
    result = check_level_policy(_suggestion(level='info'), pattern='route_no_outcome')
    assert result.passed is True


def test_level_policy_accepts_debug_for_decision_no_trace() -> None:
    result = check_level_policy(_suggestion(level='debug'), pattern='decision_no_trace')
    assert result.passed is True


def test_level_policy_accepts_warning_for_retry_no_trace() -> None:
    result = check_level_policy(_suggestion(level='warning'), pattern='retry_no_trace')
    assert result.passed is True


def test_level_policy_accepts_unknown_pattern_standard_levels() -> None:
    result = check_level_policy(_suggestion(level='info'), pattern='unknown_pattern')
    assert result.passed is True


def test_level_policy_accepts_error_for_unlogged_io_failure() -> None:
    result = check_level_policy(_suggestion(level='error'), pattern='unlogged_io_failure')
    assert result.passed is True


def test_level_policy_rejects_exception_outside_except_handler() -> None:
    result = check_level_policy(_suggestion(level='exception'), pattern='swallowed_exception')
    assert result.passed is False
    assert result.check == 'level_policy'


def test_level_policy_rejects_debug_for_swallowed_exception() -> None:
    result = check_level_policy(_suggestion(level='debug'), pattern='swallowed_exception')
    assert result.passed is False


def test_level_policy_rejects_critical_for_route_no_outcome() -> None:
    result = check_level_policy(_suggestion(level='critical'), pattern='route_no_outcome')
    assert result.passed is False


def test_level_policy_rejects_error_for_decision_no_trace() -> None:
    result = check_level_policy(_suggestion(level='error'), pattern='decision_no_trace')
    assert result.passed is False


def test_level_policy_rejects_info_for_unlogged_io_failure() -> None:
    result = check_level_policy(_suggestion(level='info'), pattern='unlogged_io_failure')
    assert result.passed is False


def test_level_policy_rejects_invalid_level() -> None:
    result = check_level_policy(_suggestion(level='trace'), pattern='swallowed_exception')
    assert result.passed is False


# ---------------------------------------------------------------------------
# style_match
# ---------------------------------------------------------------------------


def test_style_match_accepts_no_conventions() -> None:
    result = check_style_match(_suggestion(message_template='hello world'), conventions=None)
    assert result.passed is True


def test_style_match_accepts_low_confidence_conventions() -> None:
    conventions = RepoConventions(library='logging', confidence=0.5)
    result = check_style_match(_suggestion(message_template='hello world'), conventions=conventions)
    assert result.passed is True


def test_style_match_accepts_capitalized_message() -> None:
    conventions = _conv(capitalization=True)
    result = check_style_match(_suggestion(message_template='Hello world'), conventions=conventions)
    assert result.passed is True


def test_style_match_accepts_lowercase_message_when_not_capitalized() -> None:
    conventions = _conv(capitalization=False)
    result = check_style_match(_suggestion(message_template='hello world'), conventions=conventions)
    assert result.passed is True


def test_style_match_accepts_trailing_period() -> None:
    conventions = _conv(trailing_period=True)
    result = check_style_match(
        _suggestion(message_template='Hello world.'), conventions=conventions
    )
    assert result.passed is True


def test_style_match_accepts_no_trailing_period() -> None:
    conventions = _conv(trailing_period=False)
    result = check_style_match(_suggestion(message_template='Hello world'), conventions=conventions)
    assert result.passed is True


def test_style_match_accepts_both_conventions_met() -> None:
    conventions = _conv(capitalization=True, trailing_period=True)
    result = check_style_match(
        _suggestion(message_template='Hello world.'), conventions=conventions
    )
    assert result.passed is True


def test_style_match_accepts_empty_template_rejected() -> None:
    conventions = _conv()
    result = check_style_match(_suggestion(message_template=''), conventions=conventions)
    assert result.passed is False


def test_style_match_rejects_lowercase_when_capitalization_required() -> None:
    conventions = _conv(capitalization=True)
    result = check_style_match(_suggestion(message_template='hello world'), conventions=conventions)
    assert result.passed is False
    assert result.check == 'style_match'


def test_style_match_rejects_uppercase_when_lowercase_required() -> None:
    conventions = _conv(capitalization=False)
    result = check_style_match(_suggestion(message_template='Hello world'), conventions=conventions)
    assert result.passed is False


def test_style_match_rejects_missing_period_when_required() -> None:
    conventions = _conv(trailing_period=True)
    result = check_style_match(_suggestion(message_template='Hello world'), conventions=conventions)
    assert result.passed is False


def test_style_match_rejects_period_when_not_allowed() -> None:
    conventions = _conv(trailing_period=False)
    result = check_style_match(
        _suggestion(message_template='Hello world.'), conventions=conventions
    )
    assert result.passed is False


# ---------------------------------------------------------------------------
# generic_message
# ---------------------------------------------------------------------------


def test_generic_message_accepts_descriptive_message() -> None:
    result = check_generic_message(
        _suggestion(message_template='Failed to fetch user %s', variables=['user_id'])
    )
    assert result.passed is True


def test_generic_message_accepts_operation_specific_message() -> None:
    result = check_generic_message(
        _suggestion(
            message_template='Processed payment for order: %s',
            variables=['order_id'],
        )
    )
    assert result.passed is True


def test_generic_message_accepts_warning_with_context() -> None:
    result = check_generic_message(
        _suggestion(message_template='Retrying connection to %s', variables=['host'])
    )
    assert result.passed is True


def test_generic_message_accepts_debug_with_detail() -> None:
    result = check_generic_message(
        _suggestion(message_template='Cache miss for key: %s', variables=['key'])
    )
    assert result.passed is True


def test_generic_message_accepts_info_with_context() -> None:
    result = check_generic_message(
        _suggestion(
            message_template='User %s logged in from %s',
            variables=['user_id', 'ip'],
        )
    )
    assert result.passed is True


def test_generic_message_accepts_error_with_operation() -> None:
    result = check_generic_message(
        _suggestion(message_template='Failed to write file %s', variables=['path'])
    )
    assert result.passed is True


def test_generic_message_accepts_longer_non_generic_message() -> None:
    result = check_generic_message(
        _suggestion(message_template='Could not parse config file %s', variables=['path'])
    )
    assert result.passed is True


def test_generic_message_accepts_non_error_generic_words() -> None:
    result = check_generic_message(
        _suggestion(message_template='Processing batch %s', variables=['batch_id'])
    )
    assert result.passed is True


def test_generic_message_rejects_error_occurred() -> None:
    result = check_generic_message(_suggestion(message_template='error occurred', variables=[]))
    assert result.passed is False
    assert result.check == 'generic_message'


def test_generic_message_rejects_something_went_wrong() -> None:
    result = check_generic_message(
        _suggestion(message_template='Something went wrong', variables=[])
    )
    assert result.passed is False


def test_generic_message_rejects_failed() -> None:
    result = check_generic_message(_suggestion(message_template='failed', variables=[]))
    assert result.passed is False


def test_generic_message_rejects_exception_happened() -> None:
    result = check_generic_message(_suggestion(message_template='exception happened', variables=[]))
    assert result.passed is False


def test_generic_message_rejects_unknown_error() -> None:
    result = check_generic_message(_suggestion(message_template='unknown error', variables=[]))
    assert result.passed is False


def test_generic_message_rejects_failure() -> None:
    result = check_generic_message(_suggestion(message_template='failure', variables=[]))
    assert result.passed is False


def test_generic_message_rejects_operation_failed() -> None:
    result = check_generic_message(_suggestion(message_template='operation failed', variables=[]))
    assert result.passed is False


def test_generic_message_rejects_got_an_error() -> None:
    result = check_generic_message(_suggestion(message_template='got an error', variables=[]))
    assert result.passed is False


# ---------------------------------------------------------------------------
# scope
# ---------------------------------------------------------------------------


def test_scope_accepts_function_parameter() -> None:
    source = 'def foo(x):\n    pass\n'
    mod = _module(source)
    result = check_scope(_suggestion(variables=['x']), mod, anchor_line=2)
    assert result.passed is True


def test_scope_accepts_assigned_variable() -> None:
    source = 'def foo():\n    x = 1\n    y = x\n    z = y\n'
    mod = _module(source)
    result = check_scope(_suggestion(variables=['x', 'y']), mod, anchor_line=4)
    assert result.passed is True


def test_scope_accepts_for_target() -> None:
    source = 'def foo(items):\n    for item in items:\n        pass\n'
    mod = _module(source)
    result = check_scope(_suggestion(variables=['item']), mod, anchor_line=3)
    assert result.passed is True


def test_scope_accepts_with_target() -> None:
    source = 'def foo():\n    with open("f") as f:\n        pass\n'
    mod = _module(source)
    result = check_scope(_suggestion(variables=['f']), mod, anchor_line=3)
    assert result.passed is True


def test_scope_accepts_except_handler_target() -> None:
    source = 'def foo():\n    try:\n        pass\n    except Exception as e:\n        pass\n'
    mod = _module(source)
    result = check_scope(_suggestion(variables=['e']), mod, anchor_line=5)
    assert result.passed is True


def test_scope_accepts_builtin_name() -> None:
    source = 'def foo():\n    pass\n'
    mod = _module(source)
    result = check_scope(_suggestion(variables=['len', 'str', 'int']), mod, anchor_line=2)
    assert result.passed is True


def test_scope_accepts_module_level_import() -> None:
    source = 'import os\ndef foo():\n    pass\n'
    mod = _module(source)
    result = check_scope(_suggestion(variables=['os']), mod, anchor_line=3)
    assert result.passed is True


def test_scope_accepts_variable_bound_on_all_if_branches() -> None:
    source = 'def foo(flag):\n    if flag:\n        x = 1\n    else:\n        x = 2\n    log(x)\n'
    mod = _module(source)
    result = check_scope(_suggestion(variables=['x']), mod, anchor_line=6)
    assert result.passed is True


def test_scope_rejects_variable_defined_after_log() -> None:
    source = 'def foo():\n    log(x)\n    x = 1\n'
    mod = _module(source)
    result = check_scope(_suggestion(variables=['x']), mod, anchor_line=2)
    assert result.passed is False
    assert result.check == 'scope'


def test_scope_rejects_variable_only_in_if_branch() -> None:
    source = 'def foo(flag):\n    if flag:\n        x = 1\n    log(x)\n'
    mod = _module(source)
    result = check_scope(_suggestion(variables=['x']), mod, anchor_line=4)
    assert result.passed is False


def test_scope_rejects_undefined_variable() -> None:
    source = 'def foo():\n    pass\n'
    mod = _module(source)
    result = check_scope(_suggestion(variables=['undefined_var']), mod, anchor_line=2)
    assert result.passed is False


def test_scope_rejects_comprehension_variable_outside() -> None:
    source = 'def foo(items):\n    result = [x for x in items]\n    log(x)\n'
    mod = _module(source)
    result = check_scope(_suggestion(variables=['x']), mod, anchor_line=3)
    assert result.passed is False


def test_scope_rejects_del_variable() -> None:
    source = 'def foo():\n    x = 1\n    del x\n    log(x)\n'
    mod = _module(source)
    result = check_scope(_suggestion(variables=['x']), mod, anchor_line=4)
    assert result.passed is False


# ---------------------------------------------------------------------------
# duplicates
# ---------------------------------------------------------------------------


def test_duplicates_accepts_no_nearby_log() -> None:
    source = 'def foo():\n    x = 1\n    y = 2\n    z = 3\n'
    mod = _module(source)
    result = check_duplicates(_suggestion(), mod, anchor_line=4)
    assert result.passed is True


def test_duplicates_accepts_empty_module() -> None:
    mod = _module('')
    result = check_duplicates(_suggestion(), mod, anchor_line=1)
    assert result.passed is True


def test_duplicates_rejects_log_within_3_statements() -> None:
    source = 'def foo():\n    logger.info("starting")\n    x = 1\n    log_here\n'
    mod = _module(source)
    result = check_duplicates(_suggestion(), mod, anchor_line=4)
    assert result.passed is False
    assert result.check == 'duplicates'


# ---------------------------------------------------------------------------
# noise
# ---------------------------------------------------------------------------


def test_noise_accepts_under_file_cap() -> None:
    mod = _module('def foo():\n    pass\n')
    result = check_noise(
        _suggestion(), mod, anchor_line=2, pattern='route_no_outcome', file_suggestion_count=3
    )
    assert result.passed is True


def test_noise_accepts_debug_in_loop() -> None:
    source = 'def foo(items):\n    for item in items:\n        pass\n'
    mod = _module(source)
    result = check_noise(_suggestion(level='debug'), mod, anchor_line=3, pattern='route_no_outcome')
    assert result.passed is True


def test_noise_accepts_retry_no_trace_in_loop() -> None:
    source = 'def foo(items):\n    for item in items:\n        pass\n'
    mod = _module(source)
    result = check_noise(_suggestion(level='warning'), mod, anchor_line=3, pattern='retry_no_trace')
    assert result.passed is True


def test_noise_accepts_not_in_loop() -> None:
    source = 'def foo():\n    pass\n'
    mod = _module(source)
    result = check_noise(
        _suggestion(level='error'), mod, anchor_line=2, pattern='swallowed_exception'
    )
    assert result.passed is True


def test_noise_rejects_at_file_cap() -> None:
    mod = _module('def foo():\n    pass\n')
    result = check_noise(
        _suggestion(), mod, anchor_line=2, pattern='route_no_outcome', file_suggestion_count=5
    )
    assert result.passed is False
    assert result.check == 'noise'


def test_noise_rejects_over_file_cap() -> None:
    mod = _module('def foo():\n    pass\n')
    result = check_noise(
        _suggestion(), mod, anchor_line=2, pattern='route_no_outcome', file_suggestion_count=6
    )
    assert result.passed is False


def test_noise_rejects_non_debug_in_loop() -> None:
    source = 'def foo(items):\n    for item in items:\n        pass\n'
    mod = _module(source)
    result = check_noise(_suggestion(level='info'), mod, anchor_line=3, pattern='route_no_outcome')
    assert result.passed is False


def test_noise_rejects_error_in_loop() -> None:
    source = 'def foo(items):\n    for item in items:\n        pass\n'
    mod = _module(source)
    result = check_noise(
        _suggestion(level='error'), mod, anchor_line=3, pattern='swallowed_exception'
    )
    assert result.passed is False


# ---------------------------------------------------------------------------
# ast_invariant
# ---------------------------------------------------------------------------


def test_ast_invariant_accepts_identical_after_strip() -> None:
    original = 'import logging\nlogger = logging.getLogger(__name__)\ndef foo():\n    pass\n'
    patched = (
        'import logging\nlogger = logging.getLogger(__name__)\ndef foo():\n'
        '    logger.info("start: %s", x)\n    pass\n'
    )
    result = check_ast_invariant(original, patched)
    assert result.passed is True


def test_ast_invariant_accepts_multiple_logs_stripped() -> None:
    original = 'def foo():\n    pass\n'
    patched = 'def foo():\n    logger.info("a: %s", x)\n    logger.warning("b: %s", y)\n    pass\n'
    result = check_ast_invariant(original, patched)
    assert result.passed is True


def test_ast_invariant_accepts_added_import_and_logger() -> None:
    original = 'def foo():\n    pass\n'
    patched = (
        'import logging\nlogger = logging.getLogger(__name__)\ndef foo():\n'
        '    logger.info("start")\n    pass\n'
    )
    result = check_ast_invariant(original, patched)
    assert result.passed is True


def test_ast_invariant_rejects_changed_statement() -> None:
    original = 'def foo():\n    x = 1\n    pass\n'
    patched = 'def foo():\n    x = 2\n    pass\n'
    result = check_ast_invariant(original, patched)
    assert result.passed is False
    assert result.check == 'ast_invariant'


def test_ast_invariant_rejects_removed_statement() -> None:
    original = 'def foo():\n    x = 1\n    y = 2\n    pass\n'
    patched = 'def foo():\n    y = 2\n    pass\n'
    result = check_ast_invariant(original, patched)
    assert result.passed is False


def test_ast_invariant_rejects_non_logging_expression_added() -> None:
    original = 'def foo():\n    pass\n'
    patched = 'def foo():\n    x = 1\n    pass\n'
    result = check_ast_invariant(original, patched)
    assert result.passed is False


def test_ast_invariant_rejects_modified_return() -> None:
    original = 'def foo():\n    return 1\n'
    patched = 'def foo():\n    logger.info("x: %s", x)\n    return 2\n'
    result = check_ast_invariant(original, patched)
    assert result.passed is False


@pytest.mark.parametrize(
    'body_stmt',
    [
        'pass',
        'x = 1',
        'y = x + 1',
        'return x',
    ],
)
def test_ast_invariant_valid_insertion_preserves_invariant(body_stmt: str) -> None:
    source = f'def foo(x):\n    {body_stmt}\n'
    patched = source.replace('\n    ', '\n    logger.info("entry: %s", x)\n    ', 1)
    result = check_ast_invariant(source, patched)
    assert result.passed is True


@pytest.mark.parametrize(
    'body_stmt',
    [
        'pass',
        'x = 1',
        'y = x + 1',
        'return x',
    ],
)
def test_ast_invariant_mutation_breaks_invariant(body_stmt: str) -> None:
    source = f'def foo(x):\n    {body_stmt}\n'
    patched = source.replace('\n    ', '\n    logger.info("entry: %s", x)\n    ', 1)
    if 'x = 1' in body_stmt:
        mutated = patched.replace('x = 1', 'x = 2', 1)
    elif 'x + 1' in body_stmt:
        mutated = patched.replace('x + 1', 'x + 2', 1)
    elif 'return x' in body_stmt:
        mutated = patched.replace('return x', 'return y', 1)
    else:
        mutated = patched.replace('pass', 'pass\n    z = 1', 1)
    if mutated != patched:
        result = check_ast_invariant(source, mutated)
        assert result.passed is False


# ---------------------------------------------------------------------------
# pipeline
# ---------------------------------------------------------------------------


def test_pipeline_accepts_when_all_pass() -> None:
    source = 'def foo(x):\n    pass\n'
    mod = _module(source)
    suggestion = _suggestion(message_template='Processing: %s', variables=['x'])
    ctx = ValidationContext(conventions=_conv(confidence=0.0))
    result = validate_suggestion(
        suggestion, mod, anchor_line=2, pattern='route_no_outcome', ctx=ctx
    )
    assert result.accepted is True
    assert all(c.passed for c in result.checks)


def test_pipeline_rejects_when_any_fails() -> None:
    source = 'def foo():\n    pass\n'
    mod = _module(source)
    suggestion = _suggestion(message_template='error occurred', variables=[])
    ctx = ValidationContext(conventions=_conv(confidence=0.0))
    result = validate_suggestion(
        suggestion, mod, anchor_line=2, pattern='route_no_outcome', ctx=ctx
    )
    assert result.accepted is False


def test_pipeline_returns_all_failures_not_just_first() -> None:
    source = 'def foo():\n    pass\n'
    mod = _module(source)
    suggestion = _suggestion(
        message_template='error occurred {}',
        variables=['undefined_var'],
    )
    ctx = ValidationContext(conventions=_conv(confidence=0.0))
    result = validate_suggestion(
        suggestion, mod, anchor_line=2, pattern='route_no_outcome', ctx=ctx
    )
    assert result.accepted is False
    failed_checks = [c.check for c in result.checks if not c.passed]
    assert len(failed_checks) > 1


def test_pipeline_import() -> None:
    assert validate_suggestion is not None
