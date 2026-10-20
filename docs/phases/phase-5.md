# Phase 5: Evaluation harness and the ML ranker

## Goal
Numbers you can trust, and a ranking model that cuts noise. This phase turns the project from a demo into something you can make claims about.

## Prompt
Role: ML engineer with an evaluation-first mindset. Read CLAUDE.md,
PROGRESS.md, LESSONS.md, ARCHITECTURE.md.

Objective: build eval/ (dataset, metrics, runner) and logfix/ranking/.
The evaluation code is sacred: once the held-out split is locked I must
approve any change to it.

1. Dataset manifest (eval/repos.yml)
   - 25 to 40 Python repositories with permissive licenses (MIT, Apache-2.0,
     BSD), each pinned to a commit SHA, between 5k and 100k lines, with a
     working test suite and at least 100 existing log statements. Record
     url, sha, license, line count, logging library.
   - Split by repository, never by file: train 60 percent, dev 20 percent,
     test 20 percent. Write the split into eval/splits.yml.
   - Lock the test split: eval/test.lock stores sha256 of the test entries in
     repos.yml and splits.yml. A CI job fails if the lock no longer matches.
   - A script eval/fetch.py clones all repos into a cache directory.

2. Ground-truth builder (eval/build_cases.py)
   - For each repo, find existing log statements with the Phase 1 detector.
     Remove them one batch at a time using the AST transformer from the
     invariant check, and record for each removed statement: file, function,
     block position, level, message template, variables, and the surrounding
     statement ids.
   - Skip statements inside tests, in generated code, or longer than 200
     characters.
   - Store cases as JSONL under eval/cases/<repo>.jsonl.

3. Metrics (eval/metrics.py), each with unit tests on tiny hand-made cases
   - location_precision and location_recall: a predicted insertion matches a
     ground-truth statement if it is in the same function and the same block
     within 2 statements. Report at k = 1, 3, 5 per function.
   - level_accuracy and level_distance (levels as ordered ints).
   - variable_f1: overlap of logged variable names.
   - message_similarity: token-level F1, reported as secondary and never as
     a headline number.
   - validity_rate: share of generated patches passing every validator.
   - secret_leak_rate: must be 0. Any nonzero value fails the run.
   - regression_rate: share of patched repos with a newly failing test.
   - noise_ratio: predicted logs with no ground-truth match divided by all
     predicted logs.
   - cost_per_kloc and seconds_per_kloc.

4. Runner (eval/run.py)
   - `python -m eval.run --split dev --llm hosted --prompt v1 --out
     eval/runs/<timestamp>.json`.
   - Deterministic: fixed seeds, temperature 0, pinned model name.
   - Appends a row to eval/RESULTS.md: date, git sha, split, model, prompt
     version, every metric above. Newest first.
   - Refuses to run on the test split unless --final is passed, and prints a
     warning that test runs are limited.

5. Baselines (so improvements are measurable)
   - B0: random candidate per function.
   - B1: rules only, no ranker, no LLM (location metrics only).
   - B2: rules plus LLM, validators disabled (shows what validators add).
   - B3: full pipeline without the ranker.
   - B4: full pipeline with the ranker.

6. Ranker (logfix/ranking/)
   - Features per candidate: pattern, block type, nesting depth, function
     length, number of calls, I/O call count, branch count, has try, has
     decorator, is route handler, is test or script path, exception type,
     fan-in inside the repo, existing log density of the file and package.
     All features are computed on the code with logs stripped, to avoid
     leakage.
   - Label: a ground-truth log exists within the matching window.
   - Model: scikit-learn HistGradientBoostingClassifier first. Calibrate
     probabilities. Choose the threshold on the dev split to hit a target
     precision (default 0.7).
   - Save the model with its feature list version and training data hash.
   - Do not tune on the test split. Do not use features that encode the
     repo name.
   - Optional later: fine-tune a small code model (CodeBERT or CodeT5) and
     compare against the gradient boosting baseline in the same table.

Testing requirements: metric unit tests, a determinism test (two runs give
identical numbers), a lock test, a leakage test (training features contain
no token from removed log statements), and a test that the runner refuses
the test split without --final.

Done when: eval/RESULTS.md contains rows for B0 to B4 on the dev split, and
PROGRESS.md records the metric table and your honest read of the results.

## Acceptance
B3 must clearly beat B1 on precision, and B4 must beat B3 on noise_ratio without losing much recall. If the validators raise validity_rate from the B2 level to near 100 percent, you have the central result of the project: the safety layer works. If B4 does not beat B3, say so in the README. An honest negative result is still a valid result.

## Traps
Splitting by file (the same repo style leaks into the test set). Tuning prompts against the test split. Celebrating message similarity, which hardly matters to a reviewer.
