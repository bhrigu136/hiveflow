"""Read-only private attachment inventory. Never emit paths, tokens or contents."""
import json

import click
import sqlalchemy as sa

from app.extensions import db
from app.models import FileAttachment as File, PrivateAttachment as Blob
from app.routes.files import TOTAL_BYTES


def storage_report():
    size = sa.func.length(Blob.payload)
    # Use actual bytes, not the declared size used when registering an upload.
    missing = sa.select(sa.func.count()).select_from(File).outerjoin(Blob).where(
        Blob.token.is_(None)).correlate(None)
    private_link = File.file_url.startswith("/api/files/")
    used, count, orphaned, invalid, broken, legacy = db.session.execute(
        sa.select(
            sa.func.coalesce(sa.func.sum(size), 0),
            sa.func.count(Blob.token),
            sa.func.count().filter(File.id.is_(None)),
            sa.func.count().filter(File.id.is_not(None), sa.or_(
                File.file_url != sa.literal("/api/files/") + Blob.token,
                File.file_size.is_(None), File.file_size != size, size == 0,
            )),
            missing.where(private_link).scalar_subquery(),
            missing.where(~private_link).scalar_subquery(),
        ).select_from(Blob).outerjoin(File, File.id == Blob.attachment_id)
    ).one()
    status = "ok"
    if legacy or used * 5 >= TOTAL_BYTES * 4:
        status = "warning"
    if broken or invalid or orphaned or used >= TOTAL_BYTES:
        status = "critical"
    return dict(status=status, private_files=count, used_bytes=used, limit_bytes=TOTAL_BYTES,
                remaining_bytes=max(0, TOTAL_BYTES - used), legacy_files=legacy,
                missing_payloads=broken, invalid_records=invalid, orphaned_payloads=orphaned)


def register_storage_check(app):
    @app.cli.command("attachment-audit")
    def audit():
        """Report private file capacity and metadata consistency without modifying records."""
        report = storage_report()
        click.echo(json.dumps(report, sort_keys=True))
        if report["status"] != "ok":
            raise click.exceptions.Exit(2 if report["status"] == "critical" else 1)
