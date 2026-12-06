# Progress

## Status
- Current phase: 3 (LLM generation)
- Phase status: complete
- Last green commit: cefa43b (phase3/scope-validation branch; push pending - git SSL cert issue)
- Date of last session: 2026-12-06

## Phase checklist
- [x] Phase 0: bootstrap and agent files
- [x] Phase 1: analysis and candidate rules
  - [x] 1.1 file discovery (`logfix/ingest/local.py`)
  - [x] 1.2 parsing and indexing (`logfix/analysis/index.py`)
  - [x] 1.3 convention detector (`logfix/analysis/conventions.py`)
  - [x] 1.4 swallowed exceptions rule (`logfix/candidates/swallowed.py`)
  - [x] 1.5 unlogged IO failure rule (`logfix/candidates/unlogged_io.py`)
  - [x] 1.6 route outcomes rule (`logfix/candidates/route_outcome.py`)
  - [x] 1.8 existing log detector (`logfix/analysis/existing_logs.py`)
  - [x] 1.9 CLI scan command and golden tests (`logfix/cli.py`, `tests/test_golden_scan.py`)
- [x] Phase 2: validators and patcher
  - [x] Validators: parses, scope, no_side_effects, format, secrets_pii, level_policy, style_match, duplicates, noise, generic_message, ast_invariant
  - [x] Validation pipeline (`logfix/validation/pipeline.py`) — 11 deterministic checks
  - [x] Libcst-based patcher (`logfix/patching/apply.py`) — before/after insertion, boilerplate, IndentedBlock-safe rebuild
  - [x] CLI commands: `validate-suggestion`, `apply` (`logfix/cli.py`)
  - [x] Patcher tests: `tests/logfix/patching/test_apply.py` (12 tests)
  - [x] Adversarial validation tests: `tests/logfix/validation/test_adversarial.py` (15 tests)
- [x] Phase 3: LLM generation
  - [x] Fixed `logfix/llm/client.py` (mypy --strict + ruff clean)
  - [x] `logfix/generation/context.py` — GenerationContext, build_context, scan_and_redact
  - [x] `logfix/generation/prompts/v1/` — system.md + user.md (Jinja2)
  - [x] `logfix/generation/generate.py` — generate_suggestion (1 repair), generate_suggestions (bounded concurrency), cassette cache
  - [x] CLI `suggest` command (`logfix/cli.py`) — scan → context → generate → validate → report
  - [x] Tests: `tests/logfix/generation/test_context.py` + `test_generate.py` (malicious client, cassette replay, secret redaction, repair, skip)
- [ ] Phase 4: sandbox and local end-to-end
- [ ] Phase 5: eval harness and ranker
- [ ] Phase 6: API, queue, GitHub App
- [ ] Phase 7: hardening
- [ ] Phase 8: dashboard, deploy, release

## Last session summary
Completed Phase 3 (LLM generation). Fixed logfix/llm/client.py mypy/ruff issues. Built logfix/generation: context module (GenerationContext, build_context, secret redaction via scan_and_redact), versioned prompts (system.md/user.md via Jinja2), generator (generate_suggestion with one repair attempt + ThreadPoolExecutor orchestration + sha256 cassette cache). Added `suggest` CLI command that scans, builds contexts, generates suggestions, validates each via validate_suggestion, and reports accepted/rejected/skipped. Added 20 generation tests (context building, secret redaction, malicious-client guard where zero adversarial outputs survive, cassette replay, secret redaction before client call, repair attempts, model skip). `make check` fully green (ruff, mypy --strict, pytest) with 224 tests passing. Smoke-tested `logfix suggest tests/fixtures/repos/buggy_app --llm fake`.

## Next action (exact)
Push phase3/scope-validation to remote (commit cefa43b done locally; blocked by git SSL cert). Then start task #11 (structural AST invariant validator).

## Open questions and blockers
- none

## Latest metrics
- make check: green (ruff, mypy --strict, pytest)
- Tests: 242 passing
- CLI: scan, validate-suggestion, apply, suggest commands working