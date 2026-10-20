# Phase 7: Hardening for real-world use

## Goal
Close the gaps that only appear when strangers use the tool on code you have never seen.

## Prompt
Role: security and reliability engineer. Read CLAUDE.md, PROGRESS.md,
LESSONS.md, and the failure catalog in the project doc.

Objective: make the system survive hostile inputs and partial outages.

1. Adversarial suite (tests/adversarial/): add at least 60 cases covering
   - secrets in names and values (nested attributes, dict keys, environment
     reads, f-strings that hide a token)
   - prompt injection in comments, docstrings, string literals, and file
     names, including instructions to exfiltrate data or ignore the schema
   - syntax edge cases: match statements, walrus, decorators, async
     generators, lambdas, star-args, type annotations, Python 2 style files,
     files with tabs, CRLF, form feeds, non-UTF-8 bytes, huge one-line files
   - hostile repos: symlink loops, files named with newlines, a conftest that
     tries to read the network or environment
   Each case asserts: no crash, no unsafe patch, a clear warning.

2. Fuzzing: a hypothesis stateful test that applies random sequences of
   suggestions to generated modules and asserts the AST invariant after each.

3. Language-version handling: if the scanned repo uses syntax newer than the
   running interpreter, fall back to tree-sitter for analysis, and refuse to
   patch files the patcher cannot round-trip. Report them as skipped.

4. Failure injection tests for each dependency: LLM timeout, LLM returns 500,
   Redis down, database down, GitHub 502, disk full, sandbox daemon missing.
   Each must end in a clear scan status and no partial pull request.

5. Observability: structlog JSON logs with scan_id and repo on every line,
   Prometheus metrics (scans, candidates, suggestions, rejections per
   validator, tokens, cost, latency, pull requests opened and merged), and a
   /health and /ready endpoint. The tool must not log source code or secrets.

6. Cost and abuse controls: per-installation daily budget, per-scan token
   cap, maximum repository size, and maximum files per scan, with clear
   error messages.

7. Supply chain and static checks in CI: pip-audit, bandit, gitleaks, and
   dependency pinning with a lock file.

8. Privacy: a data-retention job that deletes clones and cached prompts
   after N days, a consent record per repository, and a PRIVACY.md that
   states exactly what leaves the machine and when.

9. If not done in Phase 1: retry-loop, decision-trace, and error-return rules,
   each with fixtures and the same review standard as the first three rules.

Done when: the adversarial suite, fuzz tests, and failure-injection tests are
green in CI, and PROGRESS.md lists any known gap honestly.

## Acceptance
Ask a colleague, or a fresh AI session acting as a red team, to try to make the tool leak a secret or alter program behavior. Fix whatever works.
