# How HiveFlow fits together

## Request and data flow

Gunicorn loads run.py and the Flask factory in app/__init__.py. Blueprints authenticate users and validate forms. Organization permissions live in app/authz.py. The personal growth tracker uses its own owner check in app/routes/growth/access.py. SQLAlchemy persists team data in app/models.py and personal plans in app/tracker_models.py. Alembic owns schema changes.

The tracker entry point app/routes/tracker.py loads plans, planner, daily, career and goals handlers onto one blueprint. Dates, calendar presentation, plan defaults, statistics and log persistence live beside those handlers. [The contract fixture](tests/integration/tracker_contract.json) records the 26 endpoints, methods, templates, request keys and response types. Update it deliberately when changing the public interface.

The browser renders Jinja templates with progressive JavaScript. The wiki stores Markdown and sanitizes rendered content. Meeting and calendar jobs commit to PostgreSQL before a worker calls providers. Read [operations](OPERATIONS.md) for retry and rollback behavior.

## Runtime versions

Windows checks use Python 3.13 and Linux CI uses Python 3.14 with PostgreSQL 17. Local development defaults to SQLite. The pinned stack includes Flask 3.1.3, SQLAlchemy 2.0.45, Alembic 1.18.4, psycopg2-binary 2.9.12 and Gunicorn 25.1.0. See [requirements](requirements.txt) for exact dependencies. Managed services have independent versions and quotas.

## Feature matrix

| Feature | Required service | When unavailable | Cost consideration |
| --- | --- | --- | --- |
| Projects, tasks, tracker and wiki | Flask and database | Database failure makes the service unready | Compute, database and backup storage |
| Registration and recovery | Brevo for production | New users may remain unverified. Recovery requires delivery | Transactional email quota |
| Live board updates | Pusher | Polling where available, otherwise refresh | Connections and messages |
| Calendar sync | Google OAuth and Calendar API | HiveFlow meetings still work. Sync may be delayed | API quotas and worker time |
| Files | Supabase Storage | Attachments unavailable. Local profile files may disappear on redeploy | Storage and bandwidth |
| Calls and captions | Jitsi and browser speech recognition | Browsers without speech support cannot capture captions | Video traffic and speech provider terms |
| Notes | Local extractive engine, optional compatible LLM | No configured LLM uses local extraction. Provider failures retry | Worker CPU or provider token charges |
| Repository links | GitHub API and optional webhook | Team task features remain available | API quotas |
| Error reports | Optional Sentry | Structured application logs remain | Event volume and retention |

## Production configuration

Set only these application variables for enabled features, separately per environment. Keep values in the host secret manager. Render supplies RENDER and PORT. Leave TEST_DATABASE_URL, MIGRATION_TEST_POSTGRES_URL and development settings off hosted services.

| Use | Allowed settings |
| --- | --- |
| Core | FLASK_ENV=production, SECRET_KEY, DATABASE_URL |
| Account mail | BREVO_API_KEY, MAIL_SENDER |
| Monitoring | LOG_LEVEL, SENTRY_DSN |
| Calendar | GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET |
| Live updates | PUSHER_APP_ID, PUSHER_KEY, PUSHER_SECRET, PUSHER_CLUSTER |
| File storage | SUPABASE_URL, SUPABASE_KEY, SUPABASE_STORAGE_BUCKET |
| Repository integration | GITHUB_WEBHOOK_SECRET, GITHUB_APP_INSTALLATION_TOKEN |
| Summaries | SUMMARIZER_ENGINE, LLM_BASE_URL, LLM_MODEL, LLM_API_KEY |

Public attachment links and database-readable OAuth tokens are documented in [security](SECURITY.md). Keep confidential content out of the demo. Use the local summarizer until provider privacy and recovery checks pass.

## Release responsibilities

The release maintainer records the previous commit and verified backup, checks CI on dev-1, promotes the same commit to main and verifies readiness and sign-in. The assigned on-call maintainer handles alerts, records acknowledgement and coordinates rollback with the database operator. Assign a named responder and verify delivery before any customer pilot. During incidents follow [the release procedure](OPERATIONS.md) and [recovery instructions](DATABASE.md).
