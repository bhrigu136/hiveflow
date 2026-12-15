"""Exercise the Google Calendar adapter without network or real credentials."""
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock

from app import google_calendar as calendar


def test_create_and_cancel_across_midnight(monkeypatch):
    build = Mock()
    monkeypatch.setattr(calendar, "build", build)
    user = SimpleNamespace(google_access_token="token", google_refresh_token="refresh")
    meeting = SimpleNamespace(title="Demo", description=None, scheduled_for=datetime(2026, 1, 1, 23, 50),
                              duration_minutes=30)
    events = build.return_value.events.return_value
    events.insert.return_value.execute.return_value = {"id": "event-id"}
    assert calendar.create_meeting_event(user, meeting, "https://example.org/room") == "event-id"
    body = events.insert.call_args.kwargs["body"]
    assert body["start"] == {"dateTime": "2026-01-01T23:50:00", "timeZone": "Asia/Kolkata"}
    assert body["end"]["dateTime"] == "2026-01-02T00:20:00"
    assert "https://example.org/room" in body["description"]
    calendar.delete_meeting_event(user, "event-id")
    events.delete.assert_called_once_with(calendarId="primary", eventId="event-id")
    events.delete.return_value.execute.assert_called_once()


def test_disconnected_or_unavailable_provider(monkeypatch):
    build = Mock(side_effect=TimeoutError())
    monkeypatch.setattr(calendar, "build", build)
    user = SimpleNamespace()
    assert calendar.create_meeting_event(user, None) is None
    calendar.delete_meeting_event(user, "event-id")
    calendar.delete_meeting_event(user, None)
    build.assert_not_called()
    user.google_access_token = user.google_refresh_token = "test"
    assert calendar.create_meeting_event(user, None) is None
    calendar.delete_meeting_event(user, "event-id")
    assert build.call_count == 2
