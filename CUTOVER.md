# Supabase rotation and private attachment cutover

These are separate maintenance operations. Do not replace a live database with a rehearsal dump. Keep production data, dumps, object manifests and credentials off GitHub and off staging. The staging service uses its own Render PostgreSQL database. Its startup logs only the count of attachment records without private payloads.

## Credential rotation checklist

1. Confirm the affected Supabase project, role and connection mode with the owner. Inventory production Render DATABASE_URL, scheduled jobs, local backup clients and any other consumers. Record owners and a maintenance window. Keep the staging database URL and staging password separate.
2. Take a fresh encrypted backup including object bytes and test a restore. Check the current schema against the version actually deployed. A database dump alone does not contain external object bytes. Check the current production readiness baseline and pause writers before the switch.
3. During the approved window, generate a unique password in a password manager and reset the database password in Supabase. Preserve the host, port, pooler username, TLS options and database name. Percent-encode reserved characters in the password component exactly once. Update every affected connection secret, including backup jobs. Never put a connection string on a command line or in a ticket.
4. Restart affected clients to open fresh connections. Verify a fresh authenticated read, readiness, a synthetic sign-in, and a new backup. Confirm the retired credential no longer authenticates. Review recent database access. Remove stale local copies only after verifying replacement access.
5. If any check fails, keep writes paused, check the username and encoding, and repair client configuration. If necessary issue another fresh password. Never restore a compromised password. Resume traffic only when all required clients pass.

See [Supabase connection guidance](https://supabase.com/docs/guides/database/connecting-to-postgres) and [database roles](https://supabase.com/docs/guides/database/postgres/roles).

## Private file migration

1. Inventory an up-to-date restored copy. Record the exact source URL, project, discussion, uploader, attachment ID, byte size and SHA-256 of each independently verified file in a protected manifest. Fetch only reviewed objects from the expected storage project and bucket. Reject redirects. Never fetch arbitrary URLs supplied by database rows. Review orphaned files and objects shared with avatars or other scopes.
2. Check that the application recognizes revision b52da01cf731 and has enough capacity for bytes, indexes, backup and transaction overhead. The shared private payload quota is 64 MiB. The importer permits verified historical files larger than the 5 MiB new-upload cap. Keep any unsupported records for manual review.
3. In a fresh application context on the restored database, build app.legacy_attachments.Copy objects from the reviewed manifest and bytes. Run import_copies(copies) for a rollback rehearsal. Run import_copies(copies, apply=True) only against the reviewed target. The importer owns its transaction and never removes source objects. A second pass should skip all matching private files.
4. Verify all source digests against the private bytes after a second restore. Compare original row counts, permission checks for members and outsiders, and discussion downloads. Search other tables and external references for public URLs, including encoded variants. Investigate any remaining references individually.
5. For a separately approved production cutover, deploy compatible code, quiesce writes, refresh the snapshot, and repeat the reviewed import against current records. Confirm both attachment counts and permissions before resuming. If verification fails before commit, roll back. After commit, retain the private files and repair forward using the protected manifest.
6. Public URLs still work until the source objects are restricted or retired. Only after approval and verified recovery, restrict the individual originals, check old unauthenticated URLs and cache behavior, and confirm unrelated avatars remain available. Never change visibility for the whole shared bucket as part of this procedure.
