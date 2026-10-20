# Phase 8: Dashboard, deployment, documentation, and release

## Goal
A product people can try, a README that proves it works, and a demo that shows it.

## Prompt
Role: full-stack engineer and technical writer. Read CLAUDE.md,
PROGRESS.md, LESSONS.md, eval/RESULTS.md.

1. Dashboard (Next.js and TypeScript, calling the API)
   - Pages: repositories list, scan history, scan detail with a table of
     suggestions (file, function, level, message, status), a diff viewer,
     per-suggestion accept and reject buttons that call the feedback
     endpoint, and a logging coverage score over time.
   - Show the validation checks each suggestion passed.
   - Settings page for the .logfix.yml options with schema validation.
   - Accessible, responsive, and fast. No secrets in the client bundle.

2. Deployment
   - Dockerfiles for api, worker, and dashboard, multi-stage and non-root.
   - Deploy to one managed platform (Render, Railway, or Fly.io) with
     managed Postgres and Redis. Run migrations on release.
   - Separate staging and production, with different GitHub Apps.
   - Secrets via the platform secret store. Document the rotation procedure.
   - Backups for the database and a tested restore.

3. Documentation
   - README: one-paragraph pitch, a GIF or video of the flow, the benchmark
     table from eval/RESULTS.md (including baselines and honest limits),
     architecture diagram, quick start, configuration reference, and a
     section titled What this tool does not do.
   - SECURITY.md, PRIVACY.md, CONTRIBUTING.md, CHANGELOG.md.
   - A reproducibility guide: how to rerun the benchmark and what numbers to
     expect.

4. Release: tag v0.1.0, publish the CLI to PyPI (optional), and write a short
   post that explains the approach, the safety layer, and the results.

5. Pilot: open pull requests on 5 small repositories whose maintainers agreed
   in advance. Track merged, changed, and rejected suggestions in a table and
   add the lessons to LESSONS.md.

Done when: a stranger can follow the README to run a scan, the deployed app
works on a throwaway repository, and PROGRESS.md marks the project at v0.1.

## Acceptance
Give the README to one friend who has never seen the project and watch them try to run it. Every place they get stuck is a documentation bug.
