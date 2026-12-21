# Operating HiveFlow

## Release procedure

Use dev-1 for CI and main for Render. A Git branch alone does not isolate a database. For hosted staging, provision a separate database, service secrets, bucket and provider test accounts. Use synthetic content, disable external delivery until isolated, and keep SUMMARIZER_ENGINE=extractive unless the configured provider has passed a rehearsal.

1. Check the database revision, take a protected snapshot and rehearse on a restore as described in [DATABASE.md](DATABASE.md). Record the deployed and rollback commit IDs.
2. Run Ruff, pytest, the PostgreSQL matrix and the CI startup rehearsal. Fast-forward main only after the required jobs succeed on the same commit.
3. Render builds with pip install -r requirements.txt and starts gunicorn run:app from the repository root. The live service did not specify the Procfile flags or a separate pre-deploy command at the Phase 4 review. Gunicorn loads gunicorn.conf.py with two workers, two request threads per worker and a 60 second timeout. Each process has a five-connection pool plus two overflow connections. Allow for old and new instances overlapping during rollout.
4. With RENDER=true the master verifies the revision under a PostgreSQL transaction lock before serving. The approved automatic sources are f7b8c9d0e1f2, a41c9e278d30 and b52da01cf731. Revision c62da01cf732 adds client_report with PostgreSQL row security. Failure aborts startup. New or older databases need a reviewed upgrade first. Downgrading drops report history. Preserve the table and use a compatible release for rollback.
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

## Staged release and pilot

Keep a private record per build. Pin the full commit, migration revision, previous working build, enabled features, release owner and verified backup identifier. Attach CI, access checks, restore, alert and capacity evidence. Assign an owner and due date to each gap before sign-off.

1. Verify staging has separate credentials, synthetic records, storage and providers. Deploy the pinned build, migrate once and check readiness. Sign in, create a project and task, assign it, comment, complete and sign out. Confirm another organization cannot read the task. Rehearse rollback and redeployment, then verify the same task and comment survived exactly once.
2. Hold invitations for any failed core flow, missing recovery evidence, untested migration, possible exposure or data loss. Require release-owner approval and participant consent. Monitor the first hour, then review daily.
3. Record aggregate counts outside Git. Each attempt ends in success after logout or one failure at the first step the participant could not finish. Count retries separately. Ask which step was confusing and summarize themes without names or task content. Use one row per observation period. The example below is synthetic.

```csv
attempts,completed,login,project,task,assignment,comment,completion,logout
4,3,0,0,0,1,0,0,0
```

Run `python scripts/pilot_counts.py PATH_TO_PRIVATE_CSV`. Compare counts with incident records. Investigate every failed journey at low volume. The report cannot authorize expansion.

Stop expansion immediately for suspected exposure, corruption or duplicate writes. Pause for unexpected 5xx above 1% for five minutes under meaningful traffic or sustained p95 above 1 second for core reads or 2 seconds for writes for ten minutes. Follow the incident procedure above. Require seven stable days, verified recovery, passing smoke checks and owner approval before expanding. Restart observation for affected flows after material fixes. Review support, costs, onboarding and incidents on day 30.

## Render dev-1 rehearsal

The staging Blueprint follows dev-1 at render-staging.yaml. Keep its database private and its generated credentials separate. Never attach a production environment group. The web service uses HTTP Basic username stage and a Render-generated STAGING_PASSWORD. Only the two health probes accept anonymous requests. Use synthetic data only. Check workspace usage and the free database expiry before each rehearsal.

The staging start command validates the branch and database target, upgrades the schema and runs an in-process HTTPS test-client journey on an empty database. It creates three synthetic accounts with random discarded passwords and one organization called Stage Rehearsal 6. Later boots verify the same completed task and comment exist exactly once. Preserve this organization. If verification fails, investigate the isolated database before retrying. Never reset a populated database to pass this check. Production continues to use run:app.

## Private attachments and rotation

Revision b52da01cf731 adds private_attachment with PostgreSQL row security and no client policies. The application owner handles downloads. Existing Supabase links and profile pictures retain their original permissions. Never assume that changing a database link revokes a public object URL. Inventory and copy old objects, verify bytes and access controls on a restored copy, then separately authorize retiring the originals.

The limit is 5 MiB per file and 64 MiB of private payloads per database. Monitor actual database space separately. Backups now include file contents and must be protected. Downloads always use attachment disposition. Files are not malware scanned. Rehearse restoration before accepting confidential data. Keep the new table on rollback and use a compatible release that recognizes the new revision. Older readiness checks require the previous head.

Rotate the staging SECRET_KEY only on hiveflow-dev1-staging. Redeploy and sign in again. Existing cookies and pending upload receipts become invalid. The staging HTTP password is separate. Never use production secrets on staging.

The Supabase password change requires a coordinated production window. Inventory all database clients, prepare a verified backup and update the hosting secret and local backup connection during the cutover. Confirm fresh connections and readiness, and verify the retired credential is invalid. Avoid copying credentials into logs or tickets.

## Private attachment checks after a release

Run the following command in an application environment connected to the intended
database after migrations. It reads metadata and byte lengths in one query.
It prints aggregate JSON only. It does not download files or change records.

```sh
python -m flask --app run:app attachment-audit
```

| Exit | Meaning | Operator action |
| --- | --- | --- |
| 0 | Consistent records and less than 80% of the application quota used | Record the result with the release. |
| 1 | Legacy links remain or usage is at least 80% | Review legacy links against CUTOVER.md and plan capacity before further uploads. |
| 2 | Missing or orphaned payloads, mismatched links or byte counts, empty payloads, or a full quota | Pause rollout and compare affected records against a verified backup. Never delete files to clear an alert. |

Treat command errors or missing JSON as an incomplete check. The report measures
the application quota only. A same-size file change needs separate checksum
verification. The audit cannot confirm whether old links still work on a CDN.

On dev-1, staging logs this report after schema upgrade. Critical results stop
startup. The staging rehearsal then checks the download view using a synthetic
project file, verifies member access and private response headers, rejects
outsiders and anonymous requests, and rolls back the probe. It runs again on
restart. The check uses local request contexts and does not send file content
to external services. Check the staging health endpoints and compare the
X-Staging-Revision header on /health/live with the expected commit separately.
