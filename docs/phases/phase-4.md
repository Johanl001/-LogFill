# Phase 4: Sandbox and local end-to-end pipeline

## Goal
One command that scans a local repo, suggests, validates, patches, runs tests before and after, and writes a report.

## Prompt
Role: infrastructure and reliability engineer. Read CLAUDE.md, PROGRESS.md,
LESSONS.md, ARCHITECTURE.md.

Objective: build logfix/sandbox/ and logfix/pipeline.py, and a `logfix fix`
command.

1. Sandbox runner (logfix/sandbox/docker_runner.py)
   - Detect how to run tests: pytest config, tox.ini, Makefile test target.
   - Two-step approach: (a) a dependency step that may use the network only
     to install dependencies into an image layer, (b) the test step run with
     network disabled (`--network none`), non-root user, read-only root
     filesystem except /tmp and the workdir, CPU and memory limits, a hard
     timeout, no environment variables passed in.
   - Return TestRun(passed: set[str], failed: set[str], errors: set[str],
     duration, status) where status is one of ok, no_tests, install_failed,
     timeout, crashed.

2. Before/after comparison (logfix/sandbox/compare.py)
   - Run the baseline twice to detect flaky tests. Flaky tests are excluded
     from the comparison and listed in the report.
   - Run the patched tree once. Any test that passed in the baseline and
     does not pass now is a regression. A regression discards the patch for
     that file (bisect by file, then by suggestion if needed).
   - If status is not ok, do not claim test coverage. The report states
     tests_unavailable and the pull request gets a lower confidence label.
     Fall back to: compileall on all patched files, an import smoke test of
     each patched module inside the sandbox, and the AST invariant.

3. Pipeline (logfix/pipeline.py)
   - Orchestrate stages 1 to 10, passing typed objects, collecting metrics:
     candidates found, suggestions generated, rejected per validator, patched,
     tokens, cost, duration.
   - Every stage is wrapped so an exception is recorded with the file and
     candidate id and the pipeline continues.

4. CLI: `logfix fix <path> --llm fake|ollama|hosted [--dry-run]
   [--max-logs-per-file N] [--report report.md]` writes a unified diff and a
   Markdown report with: summary numbers, every accepted log with its
   rationale, every rejected suggestion with the failing check, test results
   before and after, and a coverage estimate (functions with at least one log
   divided by functions with risky patterns).

5. Never modify the user's working tree unless --apply is passed. Default is
   to write the patch to a file.

Testing requirements:
- Sandbox tests with fixture repos: one whose tests pass, one that already
  fails, one with no tests, one with a sleeping test that triggers the
  timeout, one that tries to open a network socket (must fail inside the
  sandbox), and one that tries to read an environment variable (must be empty).
- A regression test: inject a suggestion that breaks behavior in a way the
  validators miss (use a test-only validator bypass) and assert the test
  comparison catches and discards it.
- End-to-end test on fixtures/repos/buggy_app with FakeClient asserting the
  final diff equals a stored golden diff.

Done when: `logfix fix tests/fixtures/repos/buggy_app --llm fake --dry-run`
produces the golden diff and report, sandbox tests pass, and PROGRESS.md is
updated.

## Acceptance
Run `logfix fix` on one of your own repositories with a real model. Review the diff line by line. Run your own tests. This is the first moment the project is genuinely useful, so treat the review as a real code review.

## Traps
Running untrusted tests on your host machine instead of in the container. Trusting test results when zero tests ran. Reporting a coverage number that rewards noise.
