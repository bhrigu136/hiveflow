"""Import reviewed, offline discussion attachments. No HTTP or storage credentials."""
from dataclasses import dataclass
from hashlib import sha256
import re
import secrets

from app.extensions import db
from app.models import Discussion, DiscussionComment, FileAttachment, PrivateAttachment
from app.routes.files import TOTAL_BYTES


@dataclass(frozen=True)
class Copy:
    attachment_id: int
    project_id: int
    discussion_id: int
    uploader_id: int
    source: str
    digest: str
    payload: bytes


def legacy_count():
    return (FileAttachment.query.outerjoin(PrivateAttachment)
            .filter(PrivateAttachment.token.is_(None)).count())


def rewrite(text, source, link):
    # Private images must download like other files. Never rewrite a URL prefix.
    pattern = r"!?\[([^\]\n]*)\]\(" + re.escape(source) + r"\)"
    updated = re.sub(pattern, lambda m: f"[{m[1]}]({link})", text)
    if source in updated:
        raise ValueError("Unrecognized reference requires manual review")
    return updated


def import_copies(copies, *, apply=False):
    """Own a fresh transaction. Default to a full rehearsal followed by rollback."""
    if db.session().in_transaction():
        raise RuntimeError("Use an isolated session")
    converted = skipped = 0
    try:
        if db.engine.dialect.name == "postgresql":
            db.session.execute(db.text("SET LOCAL lock_timeout = '10s'"))
            db.session.execute(db.text("SELECT pg_advisory_xact_lock(42731605)"))
        used = db.session.query(db.func.sum(FileAttachment.file_size)).join(PrivateAttachment).scalar() or 0
        for item in copies:
            row = FileAttachment.query.filter_by(id=item.attachment_id).with_for_update().one()
            if ((row.project_id, row.discussion_id, row.uploaded_by) !=
                    (item.project_id, item.discussion_id, item.uploader_id)
                    or row.task_id or row.document_id or not row.project_id or not row.discussion_id
                    or not item.payload or row.file_size != len(item.payload)
                    or sha256(item.payload).hexdigest() != item.digest):
                raise ValueError("Scope or content mismatch")
            existing = PrivateAttachment.query.filter_by(attachment_id=row.id).one_or_none()
            if existing:
                if existing.payload != item.payload or row.file_url != f"/api/files/{existing.token}":
                    raise ValueError("Conflicting private copy")
                skipped += 1
                continue
            if (row.file_url != item.source or not item.source.startswith("https://")
                    or "/storage/v1/object/public/" not in item.source
                    or FileAttachment.query.filter_by(file_url=item.source).count() != 1):
                raise ValueError("Unexpected or ambiguous source")
            used += len(item.payload)
            if used > TOTAL_BYTES:
                raise ValueError("Private storage quota exceeded")
            discussion = Discussion.query.filter_by(
                id=row.discussion_id, project_id=row.project_id).with_for_update().one()
            token = secrets.token_hex(24)
            link = f"/api/files/{token}"
            comments = DiscussionComment.query.filter(
                DiscussionComment.content.contains(item.source, autoescape=True)
            ).with_for_update().all()
            for comment in comments:
                if comment.discussion_id != row.discussion_id:
                    raise ValueError("Shared link requires manual review")
                comment.content = rewrite(comment.content, item.source, link)
            discussion.content = rewrite(discussion.content, item.source, link)
            row.file_url = link
            db.session.add(PrivateAttachment(token=token, attachment_id=row.id, payload=item.payload))
            db.session.flush()
            stored = db.session.query(PrivateAttachment.payload).filter_by(token=token).scalar()
            if stored != item.payload:
                raise ValueError("Stored bytes differ")
            converted += 1
        if apply:
            db.session.commit()
        return converted, skipped
    finally:
        db.session.rollback()
