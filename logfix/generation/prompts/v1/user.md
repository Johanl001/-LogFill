# User prompt — LogFix log-suggestion generator (v1)

You are generating a log statement for a missing-log candidate. Use only the
context below.

## Candidate

- candidate_id: {{candidate_id}}
- file: {{file}}
- qualified_name: {{qualified_name}}
- pattern: {{pattern}}
- anchor_line: {{anchor_line}}
- position: {{position}}

## Function source

<code>
{{function_source}}
</code>

{% if class_name %}
- enclosing class: {{class_name}}
{% endif %}

## Callee signatures (resolved within repo)

{% for sig in callee_signatures %}
- {{sig}}
{% endfor %}

## Callee docstrings

{% for doc in callee_docstrings %}
- {{doc}}
{% endfor %}

## Anchor context (lines around the insertion point)

<code>
{{anchor_context}}
</code>

## Repository conventions

- library: {{library}}
- logger variable: {{logger_variable}}
- message style: {{message_style}}
- uses exc_info: {{uses_exc_info}}
- capitalization: {{capitalization}}
- trailing period: {{trailing_period}}

## Allowed levels

{{allowed_levels}}

## In-scope variables (only these may be used)

{{in_scope_variables}}

## Similar existing log statements (for style reference)

{% for log in similar_logs %}
- {{log}}
{% endfor %}

## Instructions

Propose one log statement as a JSON object matching the system-prompt schema.
Use only variables from `in_scope_variables`. If no log is warranted, answer
with {"skip": true, "reason": "..."}.
