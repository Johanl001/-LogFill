# LogFix

Missing-log detection and repair for Python repositories.

## What it does

LogFix scans a Python repository, finds places where logging is missing
(swallowed exceptions, unlogged I/O, route handlers without outcome logs),
generates accurate log statements that match the repo's own conventions,
validates every suggestion with deterministic checks, and proposes a pull
request.

**Fewer correct logs beat many risky ones.**

The LLM never writes files directly — it returns structured JSON suggestions,
and the codebase inserts them only after every validator passes.

## Features

- **File discovery** — ingest Python files from a repository
- **AST indexing** — parse and index modules with parent mapping (stdlib `ast` + tree-sitter)
- **Convention detection** — detect logging library, logger variable, message style, capitalization, level histogram, and more
- **Candidate rules** — swallowed exceptions, unlogged IO failures, route handlers without outcome logs
- **Validation pipeline** — deterministic checks including parses, scope, no side effects, format, secrets/PII, level policy, style match, duplicates, noise, generic message, and the AST-diff invariant
- **Libcst-based patcher** — insert log statements before/after an anchor statement with optional logger boilerplate, preserving formatting and comments
- **CLI** — `scan`, `validate-suggestion`, `apply` (and `fix` skeleton)

## Installation

```bash
# Clone the repo
git clone https://github.com/Johanl001/-LogFill.git
cd -LogFill

# Install with dev dependencies
pip install -e ".[dev]"

# Verify everything is green
make check   # ruff, mypy --strict, pytest
```

Requires Python 3.11+.

## Usage

### `scan` — find missing-log candidates

```bash
python -m logfix scan <path> [--format text|json] [--rules <csv>] [--config <path>]
```

### `validate-suggestion` — run all deterministic validators on one suggestion

```bash
python -m logfix validate-suggestion <source_file> <suggestion.json|-> \
  --anchor-line <N> --pattern <name> \
  [--conventions <json>] [--format text|json]
```

### `apply` — apply a validated suggestion to a source file

```bash
python -m logfix apply <source_file> <suggestion.json|-> \
  --anchor-line <N> [--position before|after] \
  [--output <file>|--in-place] [--conventions <json>]
```

### `fix` — scan, suggest, validate, patch (skeleton, not implemented)

```bash
python -m logfix fix <path> [--llm fake|ollama|hosted] [--dry-run/--apply]
```

## How it works

1. **Ingest** — discover Python files in the target repository
2. **Index** — parse modules to AST/CST with parent mapping
3. **Conventions** — detect the repo's logging conventions
4. **Candidates** — run rules to find missing-log spots
5. **Validate** — every suggestion passes 11 deterministic checks including an AST-diff invariant
6. **Patch** — insert log statements with libcst, preserving formatting and comments, only when all checks pass

## Safety guarantees

- The LLM never writes files; it returns JSON matching the Suggestion schema.
- A suggestion becomes a patch only if every validator passes.
- AST-diff invariant: stripping logging from original and patched file yields identical syntax trees.
- No secrets or personal data are sent to an LLM or generated in logs.
- Scanned repos are untrusted — execute their code only in the sandbox.
- Lazy formatting for stdlib logging: `logger.error('x: %s', err)`.
- No silent exception swallowing anywhere in the codebase.
- Never push to a default branch; PRs come from new branches only.

## Project layout

```
logfix/
  ingest/        file discovery
  analysis/      AST indexing, convention detection, existing log detection
  candidates/    missing-log candidate rules
  ranking/       candidate ranking (planned)
  generation/    LLM log-statement generation (planned)
  validation/    deterministic validation pipeline
  patching/      libcst-based patcher
  sandbox/       untrusted code execution (planned)
  github/        PR creation (planned)
  api/           FastAPI layer (planned)
  workers/       Celery workers (planned)
  db/            PostgreSQL / SQLAlchemy / Alembic (planned)
  llm/           LLM client (planned)
tests/           mirrors logfix/
eval/            benchmark
docs/phases/     phase prompts
```

## Development

```bash
make install   # install dependencies + pre-commit hooks
make check     # ruff check, ruff format --check, mypy --strict, pytest
make lint      # ruff check + ruff format --check
make typecheck # mypy --strict logfix
make test      # pytest
```

CI runs `make check` and pre-commit on every push/PR to `main`.

## Roadmap

See `docs/phases/` — the project is built in phases 0–8. Phase 2 (validators,
patcher, and the `validate-suggestion` / `apply` CLI commands) is complete.
