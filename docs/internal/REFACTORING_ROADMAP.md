# HiveFlow production readiness roadmap

> This is the original planning baseline. Its checklist and references describe the initial review. See [current operations](../../OPERATIONS.md), [database instructions](../../DATABASE.md) and [architecture](../../ARCHITECTURE.md) for the implemented behavior.

15 December 2026 · Proposed engineering plan · [Repository](https://github.com/bhrigu136/hiveflow)

**Release decision — hold broad production rollout until the P0 gates pass.** The first milestone is a repeatable installation and a safe upgrade for existing users. A successful demo or green SQLite suite alone cannot establish either.

## Scope and planning assumptions

Plan for one full-time maintainer, a small initial team pilot, Flask on Render, managed PostgreSQL and the existing server-rendered UI. Allow roughly 6–8 engineering weeks plus a seven-day pilot. Re-estimate after the database inventory. The schedule assumes access to staging, backups, deployment settings and a reviewer for data changes. One person can fill multiple roles.

Keep personal tasks, organization membership, project boards, assignments and comments as the launch scope. Keep existing user data intact. For meetings, AI, study tools, docs, attachments and calendar sync, either pass the relevant gates below or explicitly limit availability for the pilot. Communicate changes before affecting existing users. Enforce feature switches on the server and in the UI. Never drop data to disable a feature.

P0 blocks release for the affected scope. P1 improves maintainability and operational efficiency. Estimates are planning ranges. Targets below are proposed acceptance criteria, not measured performance.

| Window | Work | Lead | Exit evidence |
|---|---|---|---|
| Week 1 | DB-01, DOC-01, CI-01 | Backend | Schema inventory, restore rehearsal, reproducible failure |
| Week 2 | DB-02, CI-02 | Backend | Clean install and upgrade reports |
| Weeks 3–4 | QA-01, SEC-01, DATA-01 | Backend and reviewer | Critical workflow, isolation and privacy tests |
| Weeks 5–6 | JOB-01, OPS-01, PERF-01 | Backend and operations | Failure drills, staging release, load report |
| Weeks 7–8 | REF-01, DOC-02, REL-01 | Maintainer | Verified release candidate and runbooks |
| Following seven days | REL-02 | Release owner | Pilot report and go/no-go record |

## 1. Establish a reproducible database

### DB-01 · P0 · Inventory and recovery · 2–3 days

The [README](https://github.com/bhrigu136/hiveflow#readme) reports nine missing core table creations. Verify the exact list against the revision files before writing a migration. The [test fixtures](https://github.com/bhrigu136/hiveflow/blob/main/tests/conftest.py) use create_all, which bypasses Alembic.

- [ ] Record the candidate commit, Python and database versions, Alembic heads, history and current revision for each environment. Classify empty, migrated, manually created and stamped databases separately.
- [ ] Reproduce the first failure on disposable PostgreSQL and SQLite databases. Save the failing revision and sanitized error. Never run this experiment against production.
- [ ] Compare the earliest migration prerequisites, current model metadata and a sanitized deployed schema. Inventory tables, foreign keys, uniqueness, indexes, defaults, nullability, sequences and PostgreSQL search objects. Document intentional dialect differences.
- [ ] Restore a backup into an isolated environment with outbound integrations disabled. Record restore time, row counts and integrity checks. Include object storage in a separate recovery plan.

**Exit** — A reviewer can identify which schema states are supported, which require reconciliation and how to recover each one. Unknown drift blocks automatic upgrades.

### DB-02 · P0 · Repair the baseline · 3–5 days · Requires DB-01

- [ ] If a common starting schema can be reconstructed, add a reviewed predecessor to the earliest dependent revision. Create only the objects required at that point in history. Preserve deployed revision IDs and verify how Alembic traverses every supported starting point.
- [ ] If histories cannot be reconciled safely, build a versioned clean-install baseline and a separately tested legacy upgrade bridge. Document the cutover. A repair appended at head cannot fix an earlier failing migration.
- [ ] For already stamped databases, compare actual schema to the expected revision. Apply explicit corrective migrations for drift. Do not blindly stamp head, recreate tables or assume the new predecessor runs on existing installations.
- [ ] Exercise empty → head, previous release → head, stamped schema → verified head and head → head. Seed realistic related rows before upgrades. Assert IDs, ownership, task status, assignments, comments and search behavior survive.
- [ ] Prefer additive changes, deploy compatible readers and writers, backfill in bounded batches, then remove obsolete columns in a later release after the rollback window.

**Exit** — All supported paths converge on the intended schema without manual table creation. No unexplained schema differences, lost records or broken references. Document any intentionally irreversible migration and rehearse recovery.

## 2. Make CI test the release path

### CI-01 · P1 · Fast feedback · 1 day · Can start immediately

- [ ] Keep the existing SQLite pytest job. Align CI and deployed Python versions after verifying runtime support. Record the version in deployment configuration.
- [ ] Use the existing Ruff dependency. Inventory findings, initially block new errors in touched files, then enable repository-wide checks after cleanup. Keep mass formatting separate from behavior changes.
- [ ] Capture coverage by module. Require regression tests for fixes and prioritize missing critical paths over a single aggregate percentage.

### CI-02 · P0 · PostgreSQL integration · 2–3 days · Requires DB-02 to turn green

- [ ] Extend [ci.yml](https://github.com/bhrigu136/hiveflow/blob/main/.github/workflows/ci.yml) with an isolated PostgreSQL service matching the deployed major version. Wait for readiness. Use disposable credentials and a unique test database per job.
- [ ] Add a migration-only job that invokes Flask-Migrate on an empty database, checks the expected head and inspects schema parity. Run it on SQLite too while local SQLite setup is supported.
- [ ] Add a separate integration fixture that uses TEST_DATABASE_URL and migrated tables. Bypass create_all and drop_all entirely in this suite. Guard destructive cleanup so it only targets the disposable test database.
- [ ] Test PostgreSQL wiki search, revision history, date boundaries, concurrent updates and constraints. Keep upgrade fixtures for each supported legacy state. Stub external APIs in CI.
- [ ] Require the fast suite, migration matrix and PostgreSQL integration suite before merging. Prove the checks detect a deliberately omitted schema object in an isolated test.

**Exit** — A clean checkout can build and test both databases from committed migrations. CI exposes the exact failing revision when setup breaks.

## 3. Validate workflows, permissions and data handling

### QA-01 · P0 · Critical journeys · 2–3 days

Build a fixture with two organizations, a shared member, separate admins, a removed member and an outsider. Exercise both browser flows and direct route tests. Verify persisted state after refresh and check side effects.

| Journey | Required result |
|---|---|
| Sign up, sign in, reset, revoke device | Expired or reused codes fail. Revoked sessions lose access. Production never displays reset codes. |
| Personal tasks | Create, filter, edit, complete, export and delete. Another user cannot read or change the task. |
| Team board | Join, assign, change status and remove membership. Permissions match the documented role matrix. |
| Discussions | Comments arrive once. Polling works when Pusher is unavailable. |
| Study planner | Custom subjects, reflections and date navigation survive reload. Test midnight and time-zone boundaries. |
| Meetings | Finalize twice and convert an action twice. Exactly one intended task is created. |
| Docs and attachments | Search, revisions and downloads respect organization membership. |
| Calendar | Retry create, update and cancel. No duplicate event. Reconnect after revoked consent. |

### SEC-01 · P0 · Access and configuration review · 2–3 days

- [ ] Map every route, export, attachment, realtime subscription and background action to an owner or organization and allowed roles. Test denials as well as success. Verify denied requests create no notifications, writes or file links.
- [ ] Check production startup with missing settings. [Config](https://github.com/bhrigu136/hiveflow/blob/main/app/config.py) already requires a production secret key. Require an explicit production database and reject accidental local SQLite fallback for the hosted deployment.
- [ ] Verify HTTPS, secure cookies, CSRF coverage, trusted proxy configuration and consistent rate limits across Gunicorn workers. Use shared limiter storage if current counters are process-local. Review dependency findings and record remediation owners.
- [ ] Verify private storage, upload limits, short-lived access links, sanitized document rendering and safe CSV export. Review OAuth scopes and credential storage. Keep secrets out of source, logs and CI artifacts.

**Exit** — All critical journeys pass for enabled modules. No unresolved cross-account access, data-loss issue or critical dependency finding. Record evidence for each role and resource combination.

### DATA-01 · P0 for affected features · Privacy and recovery · 2 days

- [ ] Inventory transcripts, audio handling, meeting summaries, files, OAuth tokens and user identifiers. Document where each is processed, who can read it and how long it is kept.
- [ ] Show transcription status and provide a clear stop control. Verify actual browser speech processing before promising local-only audio. Document what external LLM mode sends and require explicit configuration.
- [ ] Test deletion across primary records, derived summaries, search indexes and stored files. Define backup expiry and how restored data will honor previous deletions.
- [ ] Propose a recovery point of 1 hour and recovery time of 4 hours. Verify actual provider capabilities and costs. Adjust the service commitment or infrastructure before launch if a restore drill misses either target.

## 4. Keep requests responsive and failures recoverable

### JOB-01 · P0 for meetings · Reliable finalization · 3–5 days

[Meeting finalization](https://github.com/bhrigu136/hiveflow/blob/main/app/routes/meeting_intel.py) invokes the summarizer within the request. The [Procfile](https://github.com/bhrigu136/hiveflow/blob/main/Procfile) configures two workers, two threads each and a 60-second timeout. Measure both summarizers with representative transcript sizes.

- [ ] Move slow or remote summarization to a durable job. Start with a PostgreSQL job table and separate worker if that fits hosting constraints. Evaluate a dedicated queue only if throughput demands it.
- [ ] Persist the finalized transcript and job atomically. Use a unique meeting and transcript version key. Return a job identifier and show queued, running, succeeded or failed status.
- [ ] Bound provider timeouts and retries. Recover abandoned jobs after a worker restart. Prevent stale results overwriting a newer transcript. Provide authorized manual retry and a visible failure state.
- [ ] Make task conversion idempotent at the database level. Recheck permissions at execution time. Test concurrent submissions, provider outages, worker crashes and replay.
- [ ] Profile calendar sync and email separately. Queue slow operations with the same delivery guarantees where justified.

**Exit** — Provider failure preserves the transcript and leaves core task routes usable. Duplicate submissions and worker restarts produce one intended result. Keep external summarization disabled if this gate fails.

### OPS-01 · P0 · Deployment and observability · 2–3 days

- [ ] Create staging with isolated secrets, database, storage and provider accounts. Use synthetic data. Verify actual Render settings against the Procfile and document differences.
- [ ] Add or verify lightweight liveness and database-backed readiness probes. Optional provider outages should degrade only dependent features. Configure structured logs with request IDs and redaction.
- [ ] Track request latency, unexpected 5xx responses, database pool waits, job age, failed jobs and provider errors. Configure error reporting. Trigger a test alert and confirm the assigned responder receives it.
- [ ] Build a versioned release. Run migrations once in a serialized release step before traffic switches. If the hosting plan lacks a pre-deploy hook, use a controlled one-off job. Abort rollout on migration failure.
- [ ] Rehearse rollback to the prior application version against the expanded schema. Stop incompatible workers. For data corruption, pause writes, preserve evidence, restore separately, validate and reconcile later writes before switching over.

### PERF-01 · P0 · Capacity check · 1–2 days

Run on staging with synthetic data. Start with 25 concurrent users for 15 minutes, then a short 50-user burst. Adjust to the pilot forecast. Exercise board reads, task edits, comments, dashboard and search while a meeting finishes. Measure warm traffic and cold starts separately.

| Proposed target | Evidence |
|---|---|
| 95th percentile core reads under 500 ms and writes under 1 s | Per-route latency report |
| Unexpected server errors below 0.5% | Request counts and error samples |
| No dropped writes, duplicate tasks or exhausted database connections | Integrity and pool metrics |
| Background failures visible within 5 minutes | Timed alert drill |

Inspect slow queries, pagination and repeated relationship loads before adding indexes. Budget database connections across all web and worker processes. Repeat the same test after each change. For an always-available service, budget for hosting that avoids idle sleep.

## 5. Reduce maintenance cost and clarify the product

### REF-01 · P1 · Tracker refactor · 3–5 days · Requires QA-01

- [ ] Snapshot the route map, endpoint names, template references and response contracts in [tracker.py](https://github.com/bhrigu136/hiveflow/blob/main/app/routes/tracker.py).
- [ ] Extract plan ownership checks and date calculations first. Keep shared authorization in one place.
- [ ] Move one feature per pull request into plans, planner, daily logs, career tracking and goals modules. Preserve the existing blueprint namespace, URLs and form fields. Separate statistics and persistence logic from request parsing.
- [ ] Compare route maps and run ownership, date and browser tests after each move. Defer unfinished refactoring during release stabilization.

### DOC-01 and DOC-02 · P1, with installation instructions required for release · 1–2 days

- [ ] Place this file at docs/internal/REFACTORING_ROADMAP.md to repair the current README reference. Add a short architecture map and a feature matrix covering required services, fallback behavior and cost.
- [ ] Once DB-02 passes, replace the fresh-install workaround with tested migration commands. Retain legacy recovery instructions separately. Verify setup from a clean Windows checkout and in Linux CI.
- [ ] Replace blanket environment copying instructions with a production allowlist. Document service versions, release steps, rollback, recovery, alert ownership and known limitations.
- [ ] Lead onboarding with one journey from creating a project to assigning and completing a task. Measure pilot completion and ask where users got stuck. Promote meeting automation once its reliability and privacy gates pass.

## 6. Ship in stages

### REL-01 · P0 · Release candidate

- [ ] Record commit, migration head, enabled features, owner, previous working build and backup identifier. Link CI, restoration, access-control, alert and capacity reports.
- [ ] Deploy that exact build to staging. Run migration, login, task creation, assignment, comment and sign-out smoke checks. Verify rollback and redeploy.
- [ ] Review outstanding defects. Block launch for data loss, unauthorized access, failed recovery, broken core flows or an untested migration path. Assign each remaining issue an owner and due date.

### REL-02 · P0 · Pilot and wider release

1. Invite a small internal group or one consenting organization. Monitor the first hour and review errors daily for seven days. Record attempts and failures alongside percentages for small samples.
2. Stop expansion immediately for suspected data exposure, corruption or duplicate writes. Pause rollout if unexpected 5xx exceeds 1% for five minutes with meaningful traffic, or core latency exceeds twice the target for ten minutes. At low volume, investigate each failed core journey.
3. Disable the affected optional feature or roll back the application when compatible. Follow the recovery runbook for data events. Verify service and data integrity before resuming.
4. Expand only after seven stable days, passing smoke checks, successful recovery evidence and release-owner sign-off. Restart observation for affected flows after a material fix.
5. Review incidents, support requests, onboarding completion, hosting costs and the P1 backlog after 30 days.

## First three pull requests

1. **Document and reproduce the database failure.** Add this roadmap, schema inventory and disposable reproduction test. Keep the known failure explicit until repaired.
2. **Repair and verify migrations.** Include the baseline, upgrade fixtures, schema comparisons, restore results and corrected installation instructions.
3. **Require PostgreSQL CI.** Add migrated fixtures, PostgreSQL search tests and merge checks. Keep the SQLite fast suite.

## Source review boundary

This plan draws on the linked main-branch files and [current CI configuration](https://github.com/bhrigu136/hiveflow/blob/main/.github/workflows/ci.yml). The README reports the migration failure. The live schema, provider settings, test results and traffic have not been independently verified. Checks listed here are proposed work, not confirmed defects or completed validations.
