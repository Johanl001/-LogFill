# Phase 1: Analysis and candidate rules (no AI yet)

## Goal
A command that reads a Python repository and reports places where logging is probably missing. It must be useful with zero machine learning, and it defines the ground truth every later stage builds on.

## Prompt
Role: static-analysis engineer. Read CLAUDE.md, PROGRESS.md, LESSONS.md.

Objective: implement stages 1 to 4 of the pipeline for Python only:
file discovery, parsing and indexing, convention detection, candidate rules.
No LLM and no network in this phase.

Step 1.1 File discovery (logfix/ingest/local.py)
- Walk a local path. Respect .gitignore, skip venv, .venv, node_modules,
  build, dist, .git, site-packages, __pycache__, files over 1 MB, and files
  that are not valid UTF-8 (record them as skipped with a reason).
- Apply exclude globs from an optional .logfix.yml.
- Return a list of SourceFile(path, relative_path, text, sha256).

Step 1.2 Parsing and indexing (logfix/analysis/index.py)
- Parse with stdlib ast. On SyntaxError record parse_error and continue.
- Build ParsedModule with: tree, source lines, a parent map (node -> parent),
  and a function table of FunctionInfo(qualified_name, node, class_name,
  is_async, decorators, start_line, end_line, parameters).
- Qualified names include nesting: module.Class.method.inner.
- Tests: nested functions, async functions, decorated methods, lambdas (ignored),
  files with only comments, empty files, and a file with a syntax error.

Step 1.3 Convention detection (logfix/analysis/conventions.py)
- Return RepoConventions: library (logging, structlog, loguru, print, none),
  logger_variable, uses_getlogger_name (bool), message_style (percent, fstring,
  format, structured), uses_exc_info, level_histogram, capitalization,
  trailing_period, confidence (0 to 1).
- Confidence is the share of the majority library and style.
- Tests with six fixture repos: stdlib, structlog, loguru, print-only,
  mixed, and no logging at all.

Step 1.4 Rule: swallowed exceptions (logfix/candidates/swallowed.py)
- Flag an except handler whose body contains only pass, continue, break,
  Ellipsis, or a bare return or return of a constant, and which contains no
  log call, raise, warnings.warn, or sys.exit.
- Lower the score (do not flag) for: ImportError or ModuleNotFoundError
  handlers guarding optional imports, StopIteration, KeyError inside lookups
  with a default, and handlers in test files.
- Treat contextlib.suppress as a separate lower-score variant.
- Anchor: first line of the handler body. Position: before.

Step 1.5 Rule: unlogged I/O failure (logfix/candidates/unlogged_io.py)
- Flag try blocks that contain a call to a known I/O API (requests, httpx,
  urllib, aiohttp, open, pathlib read and write methods, subprocess, socket,
  sqlalchemy session execute and commit, psycopg, redis, boto3, smtplib) whose
  handler has no log call.
- Keep the API list in a data file (logfix/candidates/io_apis.yml), not code.
- Also flag I/O calls with no surrounding try only when the function is a
  route handler or task and the call result status is ignored.

Step 1.6 Rule: route handlers without outcome logs
- Detect Flask, FastAPI, Django view and Celery task decorators.
- Flag functions that contain error branches (raise HTTPException, return
  status codes of 400 or higher, abort) with no log call anywhere in the
  function.

Step 1.7 Only after 1.4 to 1.6 are green and I have reviewed them: add rules
for retry loops, auth or permission decisions, and error-return paths.

Step 1.8 Existing-log detector (logfix/analysis/existing_logs.py)
- is_log_call(node, conventions) must recognise logger.x(...), logging.x(...),
  structlog and loguru calls, aliased loggers (log = logging.getLogger),
  self.logger.x(...), and print used as logging in print-only repos.
- Every candidate rule must call it so that already-logged code is never flagged.

Step 1.9 CLI
- `logfix scan <path> [--format json|text] [--rules a,b] [--config file]`.
- JSON output is a list of Candidate objects (schema from ARCHITECTURE.md).
- Exit code 0 on success even with findings, 2 on usage error, 3 on crash.
- A crash in one rule or one file is caught per file, logged with structlog,
  and reported in a `warnings` section. Never swallow silently.

Testing rules:
- Build fixtures under tests/fixtures/repos/<name>/ with an expected.json
  listing every expected candidate (file, function, pattern, line).
- Each rule needs: positive cases, negative cases, and tricky cases (nested
  try, handler that logs via a helper function, handler that re-raises).
- Golden test: scanning fixtures/repos/buggy_app must produce exactly the
  candidates in expected.json. Scanning clean_app must produce none.

Rules: write each test first and watch it fail. Commit after every step.
Do not add ML, LLM calls, or network access.

Done when: `logfix scan tests/fixtures/repos/buggy_app --format json` matches
expected.json exactly, `make check` is green, and PROGRESS.md is updated.

## Acceptance
Run the scan on two real open-source Python projects you know. Read twenty flagged candidates by hand. At least 15 of 20 should be places where you would genuinely want a log. If fewer, the rules are too noisy: fix them now, because every later stage inherits this quality.

## Traps
Rules that flag every `except: pass` including intentional ones. Missing aliased loggers, which makes the tool flag code that already logs. Treating `print` as logging in repos that use a logger.
