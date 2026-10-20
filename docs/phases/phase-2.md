# Phase 2: Validators, the invariant, and the patcher

## Goal
The safety layer, built and tested before any LLM exists. After this phase, a hand-written Suggestion can be validated and applied, and bad ones are provably rejected.

## Prompt
Role: correctness-focused engineer. Read CLAUDE.md, PROGRESS.md, LESSONS.md,
ARCHITECTURE.md (sections on validation and patching).

Objective: build logfix/validation/ and logfix/patching/. Everything here is
deterministic. No LLM.

Validators (one module each, each returns CheckResult with a precise reason):
1. parses: patched source compiles (ast.parse and compile()).
2. scope: every name in Suggestion.variables is definitely bound at the
   insertion point. A name bound on only some paths is rejected.
   Handle: parameters, assignments, augmented assignments, tuple unpacking,
   for targets, with-as, except-as (valid only inside that handler),
   comprehension variables (not visible outside), walrus, global and
   nonlocal, class bodies, nested function closures, and del.
3. no_side_effects: allowed argument expressions are names, attribute chains
   of depth up to 3 (a.b.c), constants, and len(name). Reject calls,
   awaits, yields, subscripts with calls, walrus, and anything that could
   raise or mutate.
4. format: message_template uses only %s or %r placeholders, the number of
   placeholders equals len(variables), no f-strings, no .format, no
   concatenation, length at most 120 characters.
5. secrets_pii: reject variable names or attribute paths matching
   password, passwd, secret, token, api_key, apikey, authorization, cookie,
   session, otp, ssn, cvv, card, private_key, credential, plus names from
   config sensitive_names. Reject logging whole objects named self, request,
   response, user, config, settings, env, headers, payload, body. Scan the
   message template for emails, phone numbers, long hex or base64 strings,
   and bearer tokens.
6. level_policy: allowed levels per pattern come from a table in
   logfix/validation/level_policy.yml. logger.exception is allowed only
   inside an except handler.
7. style_match: the generated call must use the repo's logger variable,
   library, message style and capitalization from RepoConventions.
8. duplicates: reject if the same block already logs within 3 statements, or
   if the callee already logs the same event (one level of call graph).
9. noise: per-file and per-pull-request caps from config. Reject insertion in
   loops unless the pattern is retry_no_trace or the level is debug.
10. generic_message: reject messages such as error occurred, something went
    wrong, failed, exception happened (maintain a list). Require the message
    to name the operation.
11. ast_invariant: strip logging statements from the original and patched
    modules and compare ast.dump output. Handle blocks that become empty by
    inserting Pass in both versions. This check is mandatory and can never be
    disabled by config.

Pipeline (logfix/validation/pipeline.py): run all checks, never stop at the
first failure, return every failure reason, accepted only if all pass.

Patcher (logfix/patching/apply.py):
- Use libcst, not string slicing, so formatting and comments are preserved.
- Insert statements only. Never delete or modify an existing statement.
- Infer indentation from siblings. Handle one-line bodies such as
  `except Exception: pass` by expanding them into a proper block.
- If the module has no logger, add `import logging` and
  `logger = logging.getLogger(__name__)` (or the library equivalent) after
  the module docstring, any `from __future__` imports, and existing imports.
- Produce a unified diff with difflib and a PatchRecord that stores the
  suggestion id and the line numbers added.
- Apply multiple suggestions per file bottom-to-top so line numbers stay valid.

Testing requirements:
- At least 8 accepting and 8 rejecting cases per validator, including
  adversarial ones: logger.info(user.password), logger.info('x %s', pop()),
  a variable defined after the log line, a variable defined only in an if
  branch, a name shadowed in a comprehension, an f-string, a 300 character
  message, a log in a hot loop.
- Property test with hypothesis: generate random small functions, insert a
  valid log statement at a random statement boundary, assert ast_invariant
  passes. Then mutate one non-logging token in the patched code and assert
  ast_invariant fails.
- Patcher tests: tabs, CRLF line endings, decorators, async def, nested
  functions, match statements, a file ending without newline, a file with only
  a docstring, and Windows-style paths.

Rules: never relax a validator to make a test pass. If a test and a validator
disagree, stop and ask me.

Done when: `logfix validate-suggestion <file> <suggestion.json>` accepts or
rejects hand-written suggestions with clear reasons, `logfix apply` writes a
diff, all tests pass, and PROGRESS.md is updated.

## Acceptance
Write ten bad suggestions by hand, trying to trick it (a secret in a nested attribute, a changed return statement hidden in the diff). Every one must be rejected with a sensible reason. If any slips through, the phase is not done.

## Traps
Scope analysis is where agents cut corners. Look for tests that cover branches and exception handlers. Another trap is making the invariant compare text instead of syntax trees.
