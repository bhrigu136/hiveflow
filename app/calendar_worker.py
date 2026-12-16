"""Deliver calendar changes outside the booking transaction."""
import time
from uuid import uuid4

from flask import current_app

from app.extensions import db
from app.google_calendar import create_meeting_event, delete_meeting_event
from app.models import CalendarDelivery, Meeting, MeetingAttendee, OrgMember, User


def schedule(user, attendee, join_url):
    if user.google_access_token and user.google_refresh_token:
        attendee.google_event_id = uuid4().hex
        db.session.add(CalendarDelivery(id=uuid4().hex, user_id=user.id,
                                        meeting_id=attendee.meeting_id,
                                        event_id=attendee.google_event_id, cancel=False,
                                        join_url=join_url, available=time.time()))


def cancel(attendee):
    if not attendee.google_event_id:
        return
    task = CalendarDelivery.query.filter_by(user_id=attendee.user_id,
                                            event_id=attendee.google_event_id).with_for_update().first()
    if task is None:
        task = CalendarDelivery(id=uuid4().hex, user_id=attendee.user_id,
                                meeting_id=attendee.meeting_id, event_id=attendee.google_event_id)
        db.session.add(task)
    if not task.lease:
        task.available = time.time()
    task.cancel, task.attempt, task.lease, task.join_url = True, 0, None, None


def deliver_one():
    now = time.time()
    due = CalendarDelivery.query.filter(CalendarDelivery.available <= now)
    item = due.order_by(CalendarDelivery.available).with_for_update(skip_locked=True).first()
    if not item:
        db.session.rollback()
        return False
    key, lease = item.id, uuid4().hex
    if not due.filter_by(id=key).update(
        dict(lease=lease, attempt=CalendarDelivery.attempt + 1, available=now + 90),
        synchronize_session=False
    ):
        db.session.rollback()
        return False
    db.session.commit()
    item = CalendarDelivery.query.filter_by(id=key, lease=lease).first()
    if not item:
        db.session.rollback()
        return True
    user = db.session.get(User, item.user_id)
    meeting = db.session.get(Meeting, item.meeting_id)
    valid = user and user.google_access_token and user.google_refresh_token
    if not item.cancel:
        valid = (valid and meeting and
                 OrgMember.query.filter_by(org_id=meeting.org_id, user_id=item.user_id).first() and
                 MeetingAttendee.query.filter_by(meeting_id=item.meeting_id, user_id=item.user_id,
                                                 google_event_id=item.event_id).first())
    db.session.remove()
    ok = False
    try:
        if not valid:
            ok = True  # disconnected or no longer eligible, do not contact provider
        elif item.attempt <= 3:
            if item.cancel:
                delete_meeting_event(user, item.event_id, strict=True)
                ok = True
            else:
                ok = create_meeting_event(user, meeting, item.join_url,
                                          event_id=item.event_id) == item.event_id
    except Exception:
        current_app.logger.warning("calendar_provider unavailable")
    row = CalendarDelivery.query.filter_by(id=key, lease=lease).with_for_update().first()
    if row:
        if ok:
            db.session.delete(row)
        else:
            row.lease = None
            row.available = time.time() + 10 * row.attempt if row.attempt < 3 else None
            if row.available is None:
                current_app.logger.error("calendar_delivery failed")
    db.session.commit()
    return True
