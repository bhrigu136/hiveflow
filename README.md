# HiveFlow 🐝

HiveFlow helps teams assign work, discuss it and track completion. [Open the demo](https://hiveflow-nadp.onrender.com) or [run a local copy](#setting-up-locally). The demo can take time to wake up after an idle period.

## Finish your first team task

1. Open **Teams**, create an organization and share its invite code privately with a teammate. Have them join before assigning work.
2. Create a project from the organization dashboard and open its board.
3. Add a task with a short title, choose your teammate as assignee and save. Check that their name appears on the pending card.
4. Have the assignee open the project, add a comment and use **Start working**, then **Mark completed**.
5. Confirm the card appears in **Completed** with the comment intact.

Open **Teams → your team → First team task** to check a handoff. The newest project is selected first. Choose another and select **Check progress** to switch. The six steps reflect current team membership and project data. Assignment, the assignee’s comment and completion must all belong to the same task. If several tasks qualify, the guide shows the furthest along, breaking ties by newest task ID. Reopening or reassigning a task can change the result.

**Give pilot feedback** starts an editable draft. Review it in your email app before sending. HiveFlow does not automatically send the draft or include team details. The checklist does not collect individual analytics.

For a pilot, record how many people start and finish this journey, elapsed time and the first step where anyone needs help. Ask participants which step was unclear. Use synthetic content and keep identifying information out of the report. The [release roadmap](docs/internal/REFACTORING_ROADMAP.md) lists the remaining rollout checks.

## Follow team updates

- Open **Inbox & deadlines** in the sidebar to browse updates, filter unread items or mark them read. The bell still shows the latest ten updates.
- Open **Notification preferences** to select the default inbox view and reminder window. Preferences are stored separately per account on this browser for up to 180 days. Deadline reminders are calculated when you open the inbox. They show up to ten open personal or assigned team tasks, earliest deadline first, using UTC dates. They do not send email or push notifications.
- Select **Activity** on a project board for the latest 30 task, completion, comment and discussion events. The timeline reflects current records, so reopened tasks no longer show as completed.
- Admins can post a **Team announcement** from Activity. Other team members receive the title in their inbox and can open the discussion to reply. Use a title suitable for everyone on the team. Notifications already delivered can remain in recipients’ inboxes even if they later lose project access.

## Share a weekly client update

Team admins can open **Teams → your team → Weekly report**. The overview covers all team projects. Select one project and choose **View report** to enable **Download client CSV**. Check the project name and totals before sharing the file. HiveFlow sends nothing automatically.

- Activity covers the last seven UTC calendar days, including today so far. The comparison covers the preceding seven full days. Counts reflect current records, so reopening a task removes it from its previous completion period.
- Open, due today and overdue are current counts. Overdue means an unfinished task with a deadline before today. The dashboard links the five oldest overdue items and five most recent completions to their boards.
- The CSV includes the selected project name, dates and counts. Task titles, comment text, member details and other projects stay out of the file.

## What's in it

### For yourself

- **Accounts.** Sign in with email or username. Passwords are hashed with Werkzeug (scrypt). Forgot yours? You'll get a 6-digit code by email that's good for 10 minutes.
- **Profile page.** Upload a picture, change your name or email, swap your password (you have to type the old one first). A small dashboard at the top shows how many tasks you have, how many you've finished, what's due today, and how many teams you're in — plus a contribution heatmap of the last year.
- **Adding tasks.** One bar at the top of the tasks page. Type the title, tab into priority/date/time if you want, hit enter.
- **Status.** Every task cycles Pending → Working → Completed. One click on the arrow advances it.
- **Filtering.** Search box, status dropdown, priority dropdown, day-by-day arrows, a "Today" button, a date picker, and "Show All".
- **CSV export.** Last 7, 15, 30 days, all tasks, or a custom date range.
- **Google Calendar (optional).** Connect your Google account and any task with a deadline becomes a calendar event with email and popup reminders. Edit the task and the event updates; delete it and the event goes away.
- **Themes.** Light, dark, or follow your system setting.
- **Device security.** A "Your devices" page showing every browser signed into your account — where from, what device, when it was last active — and a button to sign any of them out remotely. You get an email when a new device signs in.

### For teams

- **Organizations.** Create one, share the invite code, people join. You can be in more than one.
- **Projects with a Kanban board.** Pending, In Progress, Completed — each column with its own accent colour and an empty state.
- **Assigning work.** Pick a member, assign a task. They can move it through the columns; admins handle edits and deletes.
- **Discussions.** Threads at the project level, plus comments on individual tasks. Updates arrive live over WebSockets when Pusher is configured, and fall back to polling when it isn't.
- **Notifications.** Bell icon with an unread count. Joining a team, being assigned a task, or getting a reply all fire one off.
- **File attachments.** Drag files into discussions or docs. They upload straight to Supabase Storage — the file bytes never pass through the app server.
- **Analytics.** Per-organization and per-project dashboards: status breakdown, overdue counts, an eight-week velocity chart, and per-member completion rates. Exportable as CSV.

### Meetings

- **Shared calendar.** Book a meeting with teammates, see everyone's meetings and task deadlines in one month/week/day view.
- **Video rooms.** Each meeting gets a private Jitsi room. No separate account needed.
- **Google Calendar sync.** Each attendee gets their own calendar event, created and removed with the booking.
- **AI meeting notes.** During a call, participants can opt into browser transcription that may use a remote speech service (Web Speech API) and posts finalized snippets to the server, which stitches them into one speaker-labelled transcript. Afterwards you get a summary, a list of decisions, and extracted action items — and any action item can be turned into a real task with one click.
  - Summarization runs **fully offline by default** using a built-in extractive engine. No API key, no cost, no data leaving the server.
  - If you'd rather use an LLM, point `LLM_BASE_URL` at any OpenAI-compatible endpoint (Ollama locally, Groq, whatever) and set `SUMMARIZER_ENGINE=llm`.

### Team docs

- **A nested wiki.** Markdown pages that nest into a tree, per organization. Written in a rich editor, stored as Markdown, rendered to sanitized HTML on save.
- **Revision history.** Every save snapshots the previous version; the last 50 are kept.
- **Search.** Real full-text search on Postgres, with a simpler substring fallback on SQLite.

### Growth plans & Study Planner

- **Home Dashboard (`/home`).** Central command center featuring KPI cards (tasks due today, completion rate, active study goals, upcoming team meetings), quick task creation with custom categories and datalists, and active growth plan preview.
- **Categorized Sidebar.** Modern sidebar cleanly organized into `LEARNING` (Home, Study Planner, My Tasks, Growth Plans, Calendar) and `ENGAGE` (Organizations, Projects, Discussions, Meetings, Docs) sections with live indicator dots and inline theme switcher.
- **Interactive Study Planner (`/tracker/<id>/planner`).** Full ZenAlpha-inspired daily study planner:
  - **Month calendar & day selector:** Visual grid of the active month with activity indicators and quick-day navigation.
  - **Daily study task checklist:** Add tasks with customizable subjects (pre-loaded with Core CS / GATE topics plus user-typed custom subjects like "Networking" that auto-persist for your plan), start time, duration, question targets (PYQ/Questions/DPP), link attachments, and test references.
  - **Daily reflection prompts:** Log what you learned today, what was difficult, and what to improve tomorrow.
  - **Target countdown:** Set milestone or exam target date with live days-remaining counter.
  - **Copy yesterday:** One-click task rollover from the previous day.
  - **AI Study Tutor:** Instant personalized revision strategies, active recall tips, and spaced repetition guidance.
- **Personal tracker.** Build a multi-week plan with daily logs, checkboxes, custom metrics, weekly targets, and goals. Track streaks and completion percentages.
- **Templates.** Ships with a 90-day career-prep template (DSA/SQL topics, job applications, interview records, a skills matrix) plus custom plans.

---

## What it's built with

| Layer | Tool |
|---|---|
| Backend | Flask 3.1 |
| Database | SQLAlchemy 2.0 — SQLite locally, PostgreSQL in production |
| Migrations | Flask-Migrate (Alembic) |
| Auth | Flask-Login + Werkzeug password hashing |
| CSRF | Flask-WTF (`CSRFProtect` — no form classes; forms are hand-written HTML) |
| Rate limiting | Flask-Limiter |
| Real-time | Pusher (hosted WebSockets) |
| File storage | Supabase Storage, via presigned direct upload |
| Email | **Brevo HTTP API** — not SMTP. Most PaaS hosts block outbound SMTP, so mail goes over HTTPS |
| Google | google-auth, google-api-python-client, google-auth-oauthlib |
| Video | Jitsi Meet (embedded iframe) |
| Markdown | `markdown` for rendering, `nh3` for sanitization |
| Errors | Sentry (optional) |
| Frontend | Plain JavaScript + Alpine.js for local state. Lucide icons, Manrope font (Inter on auth pages), hand-written CSS |
| Hosting | Gunicorn on Render, configured in gunicorn.conf.py |

No frontend framework and no build step. I wanted to keep the page weight low and didn't need React for what this does.

---

## How the files are laid out

```
hiveflow/
├── app/
│   ├── __init__.py             # App factory. Config, extensions, hooks, blueprints.
│   ├── extensions.py           # SQLAlchemy, LoginManager, CSRF, Migrate, Limiter, Pusher.
│   ├── models.py               # 17 models: User, Task, Project, Organization, OrgMember,
│   │                           # Discussion, DiscussionComment, TaskComment, Meeting,
│   │                           # MeetingAttendee, TranscriptSegment, Notification,
│   │                           # LoginSession, ActivityLog, FileAttachment,
│   │                           # Document, DocumentRevision.
│   ├── tracker_models.py       # 6 growth-plan models.
│   ├── utils.py                # create_notification() helper.
│   ├── security_utils.py       # Device sessions, IP/UA parsing, activity logging.
│   ├── docs_render.py          # Markdown → sanitized HTML. The XSS trust boundary.
│   ├── google_calendar.py      # Per-attendee meeting calendar events.
│   ├── routes/                 # 13 blueprints
│   │   ├── auth.py             # Login, register, password reset, profile, devices.
│   │   ├── tasks.py            # Personal + project tasks. CRUD, toggle, CSV export.
│   │   ├── google.py           # OAuth connect, callback, disconnect.
│   │   ├── orgs.py             # Create/join orgs, dashboard, analytics.
│   │   ├── projects.py         # Projects, Kanban board, analytics.
│   │   ├── discussions.py      # Threads, task comments, polling APIs.
│   │   ├── notifications.py    # Read / read-all.
│   │   ├── files.py            # Presigned upload + attachment registration.
│   │   ├── meetings.py         # Jitsi room entry.
│   │   ├── calendar.py         # Calendar view, booking, cancel.
│   │   ├── meeting_intel.py    # Transcripts, summarization, action items.
│   │   ├── docs.py             # Team wiki: tree, editor, revisions, search.
│   │   └── tracker.py          # Registers handlers from routes/growth/ on one blueprint.
│   ├── services/analytics.py   # Cached analytics aggregates.
│   ├── summarizer/             # Pluggable meeting summarization.
│   │   ├── base.py             # Abstract engine interface.
│   │   ├── extractive.py       # Offline default. Pure stdlib, no API key.
│   │   ├── llm.py              # Optional OpenAI-compatible HTTP client.
│   │   └── common.py           # Shared transcript/name/date parsing.
│   ├── templates/              # 46 Jinja templates
│   │   ├── base.html           # The shell most pages extend.
│   │   ├── auth_base.html      # Split-screen shell for login/register/reset.
│   │   ├── components/ui.html  # Reusable macros (buttons, cards, modals…).
│   │   ├── tasks.html · profile.html · privacy.html · terms.html
│   │   ├── orgs/ · projects/ · discussions/ · calendar/
│   │   ├── docs/ · meeting_intel/ · security/ · tracker/
│   │   └── errors/             # 404 and 500.
│   └── static/
│       ├── css/tokens.css      # Design tokens (colours, spacing, radii).
│       ├── css/components.css  # Component layer.
│       ├── css/style.css       # The main stylesheet.
│       ├── css/authx.css       # The split-screen auth layout.
│       ├── css/tracker.css · calendar.css · docs.css
│       ├── js/script.js        # Flash dismiss, confirm/toast helpers, local time.
│       ├── js/meeting_intel.js # Web Speech capture during meetings.
│       └── uploads/profiles/   # Local avatar fallback when Supabase is unset.
├── migrations/                 # Alembic migration files.
├── docs/                       # Published roadmap. Private reviews remain ignored.
├── Procfile                    # Example Gunicorn launch command.
├── requirements.txt            # Pinned dependencies.
├── .env.example                # Template for your env file.
└── run.py                      # Entry point.
```

> **Note:** `app/static/css/auth.css` still exists but is no longer used — `authx.css` replaced it. It's queued for deletion.

---

## Setting up locally

### 1. Clone

```bash
git clone https://github.com/bhrigu136/hiveflow.git
cd hiveflow
```

### 2. Create a virtual environment

Windows PowerShell with Python 3.13

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

Linux or macOS

```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 3. Install dependencies

```bash
python -m pip install -r requirements.txt
python -m pip check
```

### 4. Configure local development

Create an untracked `.env` in the checkout root. Set `FLASK_ENV=development` and set `SECRET_KEY` to a fresh random value generated with `python -c "import secrets; print(secrets.token_hex(32))"`. Leave `DATABASE_URL` unset for a new local SQLite database. Check for inherited environment variables before running migrations.

When email delivery is unavailable, development mode shows a registration verification link. Password recovery requires configured email delivery. Keep development mode on your own machine.

### 5. Create the database

For an empty database, run this from the repository root with your environment configured.

```bash
python -m flask --app run db upgrade
python -m flask --app run db current
```

For existing data, read [Database upgrades and recovery](DATABASE.md) first.
Keep the existing revision marker. Do not run create_all or stamp head to repair a failed upgrade.

### 6. Start it

```bash
python run.py
```

Open `http://127.0.0.1:5000`.

The migration creates `instance/todo.db` when using the default local SQLite configuration.

---

## Putting it on Render

The live demo runs at [hiveflow-nadp.onrender.com](https://hiveflow-nadp.onrender.com). For your own copy:

1. Spin up a PostgreSQL database on your platform.
2. Set only the [production allowlist](ARCHITECTURE.md#production-configuration) for enabled features. Keep test database URLs, development flags and local secrets out of Render.
3. Set `FLASK_ENV=production`. Configure Brevo for password recovery. Reset codes are never displayed in the browser.
4. Run the [database upgrade](DATABASE.md) for a new database. Keep staging credentials and storage separate.
5. Build with `pip install -r requirements.txt` and start with `gunicorn run:app` from the repository root. See [release operations](OPERATIONS.md).

Render requires PostgreSQL. Local development can use SQLite.

> **Easy to forget:** update your Google OAuth redirect URI to the production domain in Google Cloud Console, or the connect flow breaks.

**Free-tier caveats worth knowing:**
- The service spins down when idle, so the first request takes ~30 seconds.
- The filesystem is ephemeral. Anything written to `app/static/uploads/` is **lost on every deploy and restart** — so configure Supabase in production if you want profile pictures to survive.

---

## Environment variables

### Required

| Variable | What it does |
|---|---|
| `SECRET_KEY` | Signs sessions and CSRF tokens. **The app refuses to start in production without it.** |

### Database

| Variable | What it does |
|---|---|
| `DATABASE_URL` | Postgres connection string. Falls back to local SQLite (`todo.db`) when unset. `postgres://` URLs are rewritten to `postgresql://` automatically |

### Environment

| Variable | What it does |
|---|---|
| `FLASK_ENV` | `production` or `development`. **Defaults to `production`.** Set to `development` for auto-reload |

### Email — Brevo (optional)

| Variable | What it does |
|---|---|
| `BREVO_API_KEY` | Brevo API key for verification and recovery messages |
| `MAIL_SENDER` | Your verified sender address |

> **Note:** older log messages in the code mention `MAIL_USERNAME` and `MAIL_PASSWORD`. Those are stale — the app does not read them. Use the two variables above.

### Google Calendar (optional)

| Variable | What it does |
|---|---|
| `GOOGLE_CLIENT_ID` | OAuth client ID |
| `GOOGLE_CLIENT_SECRET` | OAuth client secret |

Create credentials at [Google Cloud Console](https://console.cloud.google.com) as an OAuth 2.0 Web Application, with `http://127.0.0.1:5000/google/callback` as an authorized redirect URI locally.

### Real-time — Pusher (optional)

| Variable | What it does |
|---|---|
| `PUSHER_APP_ID` · `PUSHER_KEY` · `PUSHER_SECRET` | Credentials from [pusher.com](https://pusher.com) |
| `PUSHER_CLUSTER` | Defaults to `ap2` |

Without these, discussions fall back to polling.

### File storage — Supabase (optional)

| Variable | What it does |
|---|---|
| `SUPABASE_URL` · `SUPABASE_KEY` | Project URL and key |
| `SUPABASE_STORAGE_BUCKET` | Bucket name. Defaults to `project-assets` |

> **Note:** profile-picture uploads currently default to a *different* bucket (`HiveFlow-assets`) than file attachments. That's a known inconsistency, not intentional.

### Meeting summarization (optional)

| Variable | What it does |
|---|---|
| `SUMMARIZER_ENGINE` | `extractive` (default, offline, free) or `llm` |
| `LLM_BASE_URL` | OpenAI-compatible endpoint, e.g. `http://localhost:11434/v1` for Ollama |
| `LLM_MODEL` | Model name, e.g. `llama3.2:3b` |
| `LLM_API_KEY` | Optional — not needed for local Ollama |

If the LLM engine is unconfigured, the extractive engine runs locally. Configured provider errors trigger bounded background retries. The notes page shows job progress and lets organizers or admins retry failures. Both Gunicorn and `python run.py` start the queue consumer.

### Monitoring (optional)

| Variable | What it does |
|---|---|
| `SENTRY_DSN` | Enables Sentry error tracking and 10% performance sampling. Silently skipped when unset |

---

## Security

What's in place:

- Passwords hashed with Werkzeug (scrypt). Plaintext never touches the database.
- CSRF protection on every state-changing request, application-wide, with no exemptions.
- Session cookies are `Secure`, `HttpOnly`, and `SameSite=Lax`, with a 7-day lifetime.
- Security headers on every response: `X-Content-Type-Options`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`, and HSTS outside debug.
- Discussion uploads require a signed receipt and a size check at registration. Public links remain accessible outside the organization.
- Wiki HTML is sanitized with `nh3` against an explicit allowlist of tags, attributes, and URL schemes.
- Device sessions can be revoked remotely, and revocation takes effect on that device's very next request.
- Reset codes expire after 10 minutes. Email verification tokens are 256-bit and expire after 24 hours.
- Rate limiting on registration, login, password reset, and org joining.
- `.env` is gitignored. Don't commit it.

Being honest about what isn't:

- **Google OAuth tokens are stored unencrypted** in the database.
- There's **no Content-Security-Policy** yet — the amount of inline JavaScript makes a useful one impractical until that's extracted.
- Rate counters are shared across workers on one Render instance.

See [security and release checks](SECURITY.md) for operational limits and tests.

## Project documentation

- [Architecture, service requirements and costs](ARCHITECTURE.md)
- [Database setup and legacy recovery](DATABASE.md)
- [Deployment, monitoring and rollback](OPERATIONS.md)
- [Security and privacy limits](SECURITY.md)
- [Production readiness roadmap](docs/internal/REFACTORING_ROADMAP.md)

## Contributing

Start from `dev-1`, keep each feature change focused and run `python -m pip install -r requirements-dev.txt`, `ruff check app tests scripts gunicorn.conf.py` and `python -m pytest -q`. Use disposable databases only. CI runs Chromium and PostgreSQL checks. Promote the tested commit to `main` only after both required jobs pass. See [operations](OPERATIONS.md) for launch checks.

## License

> **TODO:** The previous README stated MIT, but **no `LICENSE` file exists in the repository**. Either add one or remove the claim. Until a license file is present, no license is actually granted.

---

<p align="center">
  Built with ☕ and Flask &nbsp;|&nbsp; <strong>HiveFlow</strong>
</p>
## Client portal

Project admins can open Activity → Client portal to share a milestone with a
verified HiveFlow account. Choose a display name and color, then enter the
milestone and delivery summary. The last report supplies the next branding
defaults for that project. Check the recipient and summary before sharing.

The recipient gets an in-app notification and can open Inbox → Shared with me.
The link requires that account. Sharing grants no new team membership. Only
the published text, branding, date, progress counts and review appear in the
snapshot. No email is sent. Use the browser print menu for a PDF.

Each snapshot accepts one decision. Requesting changes requires feedback.
Publish a new snapshot for another review. Revoking stops future access and
keeps the response in project history while the project and recipient exist.
It cannot withdraw copies already saved. On restricted staging, share with
your own verified address to test the flow. Self-reviews are labeled.

## Client project briefs

Open a project, choose Activity, then View project brief. Current team members can
print a delivery snapshot grouped by UTC due date. Only completed tasks count
toward progress. Unscheduled tasks count toward the total and cannot be overdue.
The report excludes task titles, people, comments and attachments.

Admins can customize the display name, accent, logo and client update for the
current preview. The browser keeps these edits local. Save a PDF before leaving.
Check the project name and note, and switch off browser headers and footers to
keep the internal URL off the PDF. Share the reviewed file privately. The link
requires team access and does not include preview edits.
