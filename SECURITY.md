# HiveFlow security

Report suspected problems privately to the contact on the privacy page. Include the affected feature and a sanitized example. Omit credentials, recovery links and customer records.

## Access and retention

- Organization membership gates discussion and meeting subscriptions at connection time. Existing subscriptions can persist until the client disconnects. Test with two organizations before changing channel authorization.
- Uploads require a current session and scope checks at signing and registration. The receipt expires after 15 minutes. Registration checks object metadata against a 10 MB ceiling. This does not scan file contents or prevent unregistered objects consuming storage.
- Public links remain readable by anyone who obtains them. For confidential files, plan a private bucket, short-lived downloads authorized on each request, and a migration of existing links before accepting uploads.
- Meeting transcription requires participant opt-in. Check browser speech services and the configured summarizer before sharing sensitive information. Organizers and admins can clear stored meeting notes and segments. Existing tasks, provider copies and backups have separate lifecycles.
- Password resets revoke existing sessions. A missing or revoked session record requires a new login. Google Calendar tokens remain readable to database operators. Restrict database and backup access and revoke grants when retiring integrations.

## Operating checks

### Account and team recovery

Change email from Profile using the current password and the eight-digit code sent to the new inbox. The code expires after ten minutes and must be confirmed in the same signed-in session. If mail delivery fails, the existing address stays active. Password and verified address changes rotate the current device token and sign out other devices.

An admin can replace an invite code under Invite teammates. Share the replacement privately. Existing members keep their access. Replacing an invite does not revoke membership or invalidate shared file links.

### Restore rehearsal

Use a new destination for every recovery attempt. For SQLite, run `python scripts/backup_sqlite.py source.db snapshot.db` and then `python scripts/backup_sqlite.py snapshot.db recovered.db`. Both operations check integrity and foreign keys. Inspect the recovered copy before switching any service. Keep the original if checks fail.

The migrations workflow creates a populated PostgreSQL test database, dumps it, restores to a separate database, applies migrations twice, and checks relationships and values. Check the restore step as well as the overall job result. This exercise uses synthetic rows. It does not create a production backup. Keep real dumps encrypted and outside the checkout. Rehearse recovery on an isolated instance with outbound integrations disabled.

Readiness checks the schema revision and required queue, conversion and calendar columns. If readiness returns 503 while liveness returns 200, stop the rollout and check database connectivity and the migration job before resuming. Do not stamp the schema to bypass a mismatch.

Keep production secrets outside Git and rotate exposed values across clients. On Render, verify the trusted proxy hop and HTTPS configuration. Fixed-window limits use a shared SQLite file for workers on one instance. Replacement instances can lose counters. Use a shared limiter backend before scaling across hosts.

Run Ruff and pytest against disposable databases. The migrations job exercises SQLite and PostgreSQL. Provider mocks cover application decisions only. In staging, test an upload and download, a denied subscription from a second organization, Google Calendar consent and disconnect, and clearing a synthetic transcript. Verify the deployed commit and login page after rollout.
