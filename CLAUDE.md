# LogFix: missing-log detection and repair for Python repositories

## Goal
Given a Python repo, find places where logging is missing, generate accurate
log statements that match the repo's conventions, validate them with
deterministic checks, and open a pull request. Fewer correct logs beat many
risky ones.

## Read first, every session
1. PROGRESS.md (where we are, what is next)
2. The current phase file in docs/phases/
3. LESSONS.md (do not repeat past mistakes)
4. DECISIONS.md only when a design question comes up

## Hard rules (never break these)
1. The LLM never writes files. It returns JSON that matches the Suggestion
   schema. Our code inserts lines.
2. A suggestion becomes a patch only if every validator passes.
3. AST-diff invariant: stripping logging from original and patched file must
   give identical syntax trees.
4. Never send secrets to an LLM. Never generate logs containing secrets or
   personal data. Scan before sending and after generating.
5. Never push to a default branch. Pull requests come from new branches only.
6. Scanned repos are untrusted. Execute their code only in the sandbox.
7. Lazy formatting for stdlib logging: logger.error('x: %s', err).
8. No silent exception swallowing anywhere in this codebase.
9. Never loosen a validator, delete a test, or edit held-out eval data to
   make something pass. Stop and ask instead.

## Stack
Python 3.11, FastAPI, Celery, Redis, PostgreSQL, SQLAlchemy, Alembic,
Pydantic v2, tree-sitter and stdlib ast, pytest, hypothesis, ruff, mypy,
Docker. All LLM calls go through logfix/llm/client.py.

## Layout
logfix/{ingest,analysis,candidates,ranking,generation,validation,patching,
sandbox,github,api,workers,db,llm}
tests/ mirrors logfix/. eval/ holds the benchmark. docs/phases/ holds prompts.

## Working method
- One step at a time. Tests first. Run `make check` (ruff, mypy, pytest)
  before declaring any step done.
- Commit after every green step: `phaseN: <what changed>`.
- If a requirement is unclear, ask. Do not guess.
- At the end of every session follow the end-of-session protocol below.

## End-of-session protocol
Update PROGRESS.md (checkboxes, session summary, exact next action, blockers,
metrics). Add any new decision to DECISIONS.md and any new gotcha to
LESSONS.md. Commit. Print a 5 line summary.