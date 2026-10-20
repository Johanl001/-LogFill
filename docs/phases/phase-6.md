# Phase 6: API, queue, database, and the GitHub App

## Goal
Run scans as background jobs for real repositories and deliver results as pull requests, safely.

## Prompt
Role: backend engineer. Read CLAUDE.md, PROGRESS.md, LESSONS.md,
ARCHITECTURE.md (database tables and security model).

Objective: build logfix/db, logfix/api, logfix/workers, logfix/github.

1. Database: SQLAlchemy 2 models and Alembic migrations for the tables in
   ARCHITECTURE.md. Every query that returns repository data is filtered by
   installation_id. Add a repository layer so API code never writes raw SQL.

2. GitHub App integration (logfix/github/)
   - App authentication: sign a JWT (RS256) with the app private key, then
     exchange it for a short-lived installation access token. Cache the token
     until shortly before expiry. Never log tokens.
   - Webhook endpoint: verify X-Hub-Signature-256 with a constant-time
     compare before parsing the body. Reject with 401 otherwise. Handle
     events: installation, installation_repositories, pull_request (closed and
     merged, for feedback), pull_request_review_comment (for feedback).
   - Required permissions only: metadata read, contents read and write,
     pull requests write. Document why each is needed in SECURITY.md.
   - Clone using the installation token over HTTPS into a per-scan temp
     directory that is deleted in a finally block.

3. PR publisher (logfix/github/publish.py)
   - Create a branch named logfix/add-missing-logs-<short-sha> from the
     scanned commit. Never push to the default branch and never force push.
   - Create one commit through the Git Data API (blobs, tree, commit, ref).
   - Open the pull request with a body that has: a summary, a table of
     patterns found, the validation checks every log passed, test results
     before and after (or tests_unavailable), the config used, and a link on
     how to opt out.
   - Post one review comment per added log on the exact line with the
     rationale and the level choice.
   - Cap the pull request at max_logs_per_pr. Prefer higher-score candidates.
   - Skip the repo if a LogFix pull request is already open for the same
     base commit (idempotency).
   - Honor `enabled: false` in .logfix.yml and a repository-level opt-out.

4. API (FastAPI)
   - POST /scans (start a scan), GET /scans/{id}, GET /repos,
     GET /repos/{id}/scans, POST /suggestions/{id}/feedback.
   - Auth for the dashboard via GitHub OAuth login, with sessions stored
     server-side. Rate limit per user.
   - Pydantic models for every request and response. OpenAPI docs enabled.

5. Workers (Celery)
   - Task scan_repository(scan_id) runs the full pipeline, updates status
     (queued, running, succeeded, failed, budget_exceeded), and stores
     metrics. Retries only on transient errors (network, GitHub 5xx).
     Dead-letter failed scans with the error.
   - Time limit per scan and a global concurrency cap.

6. Local stack: docker-compose.yml with api, worker, redis, postgres, and a
   mock LLM service for development.

7. Feedback loop: when a LogFix pull request is merged, mark its suggestions
   merged. When a review comment is resolved as not wanted or the pull
   request is closed without merging, mark the suggestions rejected_by_user.
   Store this for later training and prompt improvement.

Testing requirements: contract tests using recorded GitHub responses,
webhook signature tests (valid, invalid, missing, replayed), an idempotency
test (the same scan twice creates one pull request), a tenant isolation test
(installation A cannot read installation B), migration tests (upgrade and
downgrade), and a test that tokens never appear in logs.

Manual end-to-end test: install the app on a throwaway repository you own
and verify the full flow.

Done when: the manual end-to-end test produces a correct pull request, all
automated tests pass, and PROGRESS.md is updated.

## Acceptance
Install the app on a repository you own, trigger a scan, and read the pull request as if a stranger had sent it to you. Would you merge it? Would you trust the explanations? If not, the PR body and comments need work before anyone else sees it.

## Traps
Cloning with a token embedded in a URL that then appears in logs. Forgetting that webhooks are retried by GitHub, which causes duplicate scans without idempotency.
