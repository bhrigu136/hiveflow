# HiveFlow security

Report suspected problems privately to the contact on the privacy page. Include the affected feature and a sanitized example. Omit credentials, recovery links and customer records.

## Access and retention

- Organization membership gates discussion and meeting subscriptions at connection time. Existing subscriptions can persist until the client disconnects. Test with two organizations before changing channel authorization.
- Uploads require a current session and scope checks at signing and registration. The receipt expires after 15 minutes. Registration checks object metadata against a 10 MB ceiling. This does not scan file contents or prevent unregistered objects consuming storage.
- Public links remain readable by anyone who obtains them. For confidential files, plan a private bucket, short-lived downloads authorized on each request, and a migration of existing links before accepting uploads.
- Meeting transcription requires participant opt-in. Check browser speech services and the configured summarizer before sharing sensitive information. Organizers and admins can clear stored meeting notes and segments. Existing tasks, provider copies and backups have separate lifecycles.
- Password resets revoke existing sessions. A missing or revoked session record requires a new login. Google Calendar tokens remain readable to database operators. Restrict database and backup access and revoke grants when retiring integrations.

## Operating checks

Keep production secrets outside Git and rotate exposed values across clients. On Render, verify the trusted proxy hop and HTTPS configuration. Fixed-window limits use a shared SQLite file for workers on one instance. Replacement instances can lose counters. Use a shared limiter backend before scaling across hosts.

Run Ruff and pytest against disposable databases. The migrations job exercises SQLite and PostgreSQL. Provider mocks cover application decisions only. In staging, test an upload and download, a denied subscription from a second organization, Google Calendar consent and disconnect, and clearing a synthetic transcript. Verify the deployed commit and login page after rollout.
