"""Database-backed notes queue. No open transaction during inference."""
import hashlib
import time
from datetime import datetime, timezone
from uuid import uuid4

from flask import current_app

from app.extensions import db
from app.models import Meeting, NotesJob, OrgMember
from app.summarizer import get_summarizer
from app.utils import create_notification

MAX_ATTEMPTS = 3


def version(text):
    return hashlib.sha256(text.encode()).hexdigest()


def permitted(meeting, actor):
    member = OrgMember.query.filter_by(org_id=meeting.org_id, user_id=actor).first()
    return member and (actor == meeting.created_by or member.role == "Admin")


def claim():
    now = time.time()
    due = NotesJob.query.filter(NotesJob.status.in_(("queued", "running")),
                               NotesJob.available <= now)
    row = due.order_by(NotesJob.available).with_for_update(skip_locked=True).first()
    if not row:
        db.session.rollback()
        return None
    lease = uuid4().hex
    key = row.id, row.meeting_id, lease
    # Conditional update also protects engines without SKIP LOCKED.
    if not due.filter_by(id=row.id).update(
        dict(status="running", lease=lease, available=now + 120,
             attempt=NotesJob.attempt + 1), synchronize_session=False
    ):
        db.session.rollback()
        return None
    db.session.commit()
    return key


def locked(key):
    jid, mid, lease = key
    meeting = Meeting.query.filter_by(id=mid).with_for_update().first()
    job = NotesJob.query.filter_by(id=jid, lease=lease, status="running").with_for_update().first()
    if not job or not meeting or meeting.intel_status != "processing" or (
        version(meeting.transcript_full or "") != job.version
    ):
        db.session.rollback()
        return None, None
    return meeting, job


def fail(meeting, job, permanent=False):
    job.lease = None
    if permanent or job.attempt >= MAX_ATTEMPTS:
        job.status = "failed"
        meeting.intel_status = "error"
    else:
        job.status = "queued"
        job.available = time.time() + 5 * job.attempt
    current_app.logger.error("notes_job status=%s attempt=%d age_seconds=%d",
                             job.status, job.attempt, time.time() - job.created)
    db.session.commit()


def run_one():
    from app.routes.meeting_intel import _member_choices
    key = claim()
    if not key:
        return False
    try:
        meeting, job = locked(key)
        if not job:
            return True
        if job.attempt > MAX_ATTEMPTS or not permitted(meeting, job.actor):
            fail(meeting, job, permanent=True)
            return True
        text, start = meeting.transcript_full, meeting.scheduled_for
        attendees = _member_choices(meeting.org_id)
        db.session.remove()
        engine = get_summarizer()
        result = engine.summarize(text, attendees=attendees, meeting_start=start)
        items = [dict(item, id=f"a{i}", task_id=None)
                 for i, item in enumerate(result.get("action_items", []))]
        meeting, job = locked(key)
        if not job:
            return True
        if not permitted(meeting, job.actor):
            fail(meeting, job, permanent=True)
            return True
        meeting.action_items = items
        meeting.summary = result.get("summary", "")
        meeting.decisions = result.get("decisions", [])
        meeting.summarizer_engine = engine.name
        meeting.summarized_at = datetime.now(timezone.utc)
        meeting.intel_status = "ready"
        job.status, job.lease = "succeeded", None
        create_notification(meeting.created_by, f"Meeting notes are ready for '{meeting.title}'",
                            f"/meetings/{meeting.id}/review")
        db.session.commit()
    except Exception:
        db.session.rollback()
        meeting, job = locked(key)
        if job:
            fail(meeting, job)
    return True


def report_queue():
    from app.models import CalendarDelivery
    oldest = db.session.query(db.func.min(NotesJob.created)).filter(
        NotesJob.status.in_(("running", "queued"))).scalar()
    age = max(0, int(time.time() - oldest)) if oldest else 0
    failed = NotesJob.query.filter_by(status="failed").count()
    pending = db.session.query(db.func.min(CalendarDelivery.available)).scalar()
    overdue = max(0, int(time.time() - pending)) if pending else 0
    undelivered = CalendarDelivery.query.filter_by(available=None).count()
    metrics = dict(event="queue", age_seconds=age, failed_notes=failed,
                   overdue_calendar_seconds=overdue, failed_calendar=undelivered)
    log = current_app.logger.error if failed or undelivered or max(age, overdue) >= 180 else current_app.logger.info
    log("queue", extra={"metrics": metrics})
    return metrics


def serve(app):
    from app.calendar_worker import deliver_one
    next_report = 0
    while True:
        try:
            with app.app_context():
                if time.monotonic() >= next_report:
                    next_report = time.monotonic() + 60
                    report_queue()
                    db.session.remove()
                worked = run_one()
                if deliver_one() or worked:
                    continue
        except Exception:
            app.logger.error("notes_worker unavailable")
        time.sleep(5)
