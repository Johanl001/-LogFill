# Phase 0: Bootstrap the repository and the agent files

## Goal
A green, empty skeleton with the tooling and memory files in place, so every later phase starts from a clean base.

## Prompt
Role: senior Python engineer setting up a production-grade repository.

Context: this repo will become LogFix, a tool that finds missing log
statements in Python repositories and proposes validated fixes. I will paste
CLAUDE.md, PROGRESS.md and the phase files myself. Do not rewrite them.

Tasks:
1. Create the package layout: logfix/{ingest,analysis,candidates,ranking,
   generation,validation,patching,sandbox,github,api,workers,db,llm}, each with
   an __init__.py, and tests/ mirroring it. Also create eval/, docs/phases/,
   tests/fixtures/.
2. pyproject.toml: Python 3.11, dependencies pinned with compatible ranges,
   dev group with pytest, pytest-cov, hypothesis, ruff, mypy, pre-commit.
   Runtime deps for now: pydantic>=2, typer, libcst, tree-sitter,
   tree-sitter-python, pyyaml, structlog.
3. Makefile targets: install, lint (ruff check and ruff format --check),
   typecheck (mypy --strict on logfix/), test (pytest -q), check (all three),
   eval (placeholder that prints not implemented).
4. Pre-commit config running ruff and mypy.
5. GitHub Actions workflow running `make check` on every push and pull request.
6. Empty but typed stubs: logfix/cli.py using typer with a `scan` command that
   prints not implemented, plus logfix/__main__.py.
7. Create DECISIONS.md and LESSONS.md with a one-paragraph header each.
8. Create ARCHITECTURE.md as a condensed copy of the architecture I will paste.
9. Add one trivial passing test so `make check` is green.

Rules: do not add features beyond this list. Do not install packages that are
not used. Keep the repo clean enough that `git status` is empty after commit.

Done when: `make check` passes locally and in CI, and the end-of-session
protocol is complete.

## Acceptance
`make install && make check` passes on a fresh clone. CI badge is green. `PROGRESS.md` shows Phase 0 ticked and names the first step of Phase 1.

## Traps
Agents love adding frameworks you did not ask for. Reject any dependency you cannot explain.
