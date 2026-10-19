# Architecture Summary

Condensed from the project plan. Keep in sync with the code.

## Pipeline Stages

1. **Fetch** — shallow clone at pinned commit SHA
2. **Index** — AST + scopes + function table per file
3. **Conventions** — which logger, style, structured fields
4. **Candidates** — AST rules flag likely missing logs
5. **Rank** — ML model orders and filters candidates
6. **Context** — function + callee signatures + similar logs
7. **Generate** — LLM returns JSON only (Suggestion schema)
8. **Validate** — deterministic gate, no LLM involved
9. **Patch** — our code inserts the lines (libcst)
10. **Test** — before/after in network-less sandbox
11. **Publish** — branch + pull request with explanations

## Core Data Contracts

```python
class Pattern(str, Enum):
    SWALLOWED_EXCEPTION = 'swallowed_exception'
    UNLOGGED_IO_FAILURE = 'unlogged_io_failure'
    ROUTE_NO_OUTCOME = 'route_no_outcome'
    RETRY_NO_TRACE = 'retry_no_trace'
    DECISION_NO_TRACE = 'decision_no_trace'
    ERROR_RETURN_NO_REASON = 'error_return_no_reason'

class Candidate(BaseModel):
    id: str
    file: str
    qualified_name: str
    pattern: Pattern
    anchor_line: int
    position: str  # 'before' | 'after' | 'first_in_block'
    rule_score: float

class Suggestion(BaseModel):
    candidate_id: str 
    level: str  # debug | info | warning | error | exception
    message_template: str  # %s placeholders only, max 120 chars
    variables: list[str]
    rationale: str  # max 200 chars
    confidence: float

class CheckResult(BaseModel):
    check: str
    passed: bool
    reason: str = ''

class ValidationResult(BaseModel):
    suggestion_id: str
    checks: list[CheckResult]
    accepted: bool
```

## Validators (all must pass)

1. parses — patched source compiles
2. scope — every variable definitely bound at insertion point
3. no_side_effects — only names, short attr chains, constants, len()
4. format — %s/%r placeholders only, count matches variables, ≤120 chars
5. secrets_pii — reject secrets, PII, whole objects (self, request, etc.)
6. level_policy — allowed levels per pattern
7. style_match — matches repo conventions
8. duplicates — no existing log within 3 statements or in callee
9. noise — per-file/PR caps, no logs in hot loops (except debug/retry)
10. generic_message — reject "error occurred", "failed", etc.
11. ast_invariant — strip logging from original and patched, compare ASTs

## The AST-Diff Invariant

```python
def only_logs_added(original_src: str, patched_src: str, names: set[str]) -> bool:
    a = StripLogging(names).visit(ast.parse(original_src))
    b = StripLogging(names).visit(ast.parse(patched_src))
    fix_empty_bodies(a)
    fix_empty_bodies(b)
    return ast.dump(a) == ast.dump(b)
```

Patcher only inserts statements. The invariant proves no behavior change.

## Database Tables

- repositories, scans, candidates, suggestions, validation_results, pull_requests, feedback

## Configuration (.logfix.yml)

```yaml
version: 1
logger:
  library: auto
  variable: log
  style: structured
limits:
  max_logs_per_file: 5
  max_logs_per_pr: 40
exclude:
  - tests/**
patterns:
  swallowed_exception: true
  unlogged_io_failure: true
  route_no_outcome: true
  retry_no_trace: false
sensitive_names:
  - ssn
  - card_number
  - otp
```

## Security Model

- Sandbox: Docker, no network, non-root, read-only FS, CPU/memory limits
- No code retention, explicit consent, secret scan before LLM calls
- GitHub App with minimal permissions, short-lived tokens
- Per-scan budgets, tenant isolation via installation_id