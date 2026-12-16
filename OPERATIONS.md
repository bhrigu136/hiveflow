# Operating HiveFlow

## Release procedure

Use dev-1 for CI and main for Render. A Git branch alone does not isolate a database. For hosted staging, provision a separate database, service secrets, bucket and provider test accounts. Use synthetic content, disable external delivery until isolated, and keep SUMMARIZER_ENGINE=extractive unless the configured provider has passed a rehearsal.

1. Check the database revision, take a protected snapshot and rehearse on a restore as described in [DATABASE.md](DATABASE.md). Record the deployed and rollback commit IDs.
2. Run Ruff, pytest, the PostgreSQL matrix and the CI startup rehearsal. Fast-forward main only after the required jobs succeed on the same commit.
3. Render builds with pip install -r requirements.txt and starts gunicorn run:app from the repository root. The live service did not specify the Procfile flags or a separate pre-deploy command at the Phase 4 review. Gunicorn loads gunicorn.conf.py with two workers, two request threads per worker and a 60 second timeout. Each process has a five-connection pool plus two overflow connections. Allow for old and new instances overlapping during rollout.
4. With RENDER=true the master verifies the revision under a PostgreSQL transaction lock before serving. Only the transition from f7b8c9d0e1f2 to a41c9e278d30 is automatic. Failure aborts startup. New or older databases need a reviewed upgrade first. Keep later releases explicit about the expected revision.
5. Check the live commit, GET /health/live for process liveness, GET /health/ready for database and schema readiness and GET /auth/login for page rendering. Configure the readiness path in the host after rollout. Check request and queue events and compare representative record counts.

## Jobs and recovery

Each Gunicorn worker starts a background thread. Local python run.py does the same. There is no independent always-on worker. Jobs survive restarts but pause while the instance sleeps. Use continuously running compute before promising completion times. The development Flask CLI alone does not run a consumer.

Notes jobs persist the transcript and work item in one transaction. The latest transcript version and lease fence stale writers. Notes leases last 120 seconds. Three attempts are allowed, then the organizer or admin can retry from the notes page. A successful nonempty transcript closes capture. Clearing notes cancels pending work. A provider that has already received data may still process it. The database prevents duplicate conversions. A provider call can repeat after a crash.

Meeting calendar deliveries use a stable event ID and a 90 second lease. Cancellation survives local meeting deletion. After three unsuccessful attempts, inspect failed deliveries with null available time. Confirm the account still has permission and reconcile the external event before retrying. Task calendar actions and transactional email remain synchronous. Retrying emails could send duplicate or expired codes. Measure those calls separately before moving them to a queue.

## Monitoring and incident response

Request logs contain a correlation ID, endpoint, response status, latency and pool checkout time including connection validation. Use the X-Request-ID response header for correlation. Queue events report oldest pending notes age, overdue calendar work and failed counts every minute while workers run. Alert on missing worker events, failed jobs, age over 180 seconds, sustained 5xx rates above 0.5 percent or pool exhaustion. Keep alert bodies free of customer data. SENTRY_DSN is optional. Verify routing with a synthetic failure in staging and confirm human acknowledgement within five minutes.

For application rollback, pause new jobs and writes, stop incompatible workers and redeploy the prior working commit against the expanded schema. Keep queue records and reconcile pending external deliveries before resuming. Never downgrade away queue tables. For suspected corruption, preserve evidence, restore separately, compare hashes and reconcile newer writes before switching traffic.

## Capacity rehearsal

Set MIGRATION_TEST_POSTGRES_URL to a disposable PostgreSQL service on 127.0.0.1 only. Run python -m pytest -s tests/capacity.py. The fixture creates and removes a unique schema. It exercises 25 independent sessions for 15 minutes, then 50 for 30 seconds with two seconds of think time. It checks response statuses, final edits, comment totals and notes completion. This in-process Flask test shares a synthetic account and bypasses TLS, provider calls and Render scheduling. Measure cold starts and repeat against isolated hosted staging before using the numbers for capacity planning.
