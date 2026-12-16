"""Meeting capture, recovery and task conversion on real migrations."""
from datetime import datetime
from unittest.mock import Mock

import pytest
from flask_migrate import upgrade

from app.extensions import db
from app.models import Meeting, Task, TranscriptSegment
from app.routes import meeting_intel
from app import notes_worker
from app.models import NotesJob, OrgMember
from tests.factories import login, two_org_world

pytestmark = pytest.mark.integration


@pytest.fixture
def room(migration_app, monkeypatch):
    with migration_app.app_context():
        upgrade()
        ids = two_org_world()
        meeting = Meeting(org_id=ids["org_a"], created_by=ids["admin_a"],
                          title="Check-in", scheduled_for=datetime(2026, 1, 1))
        db.session.add(meeting)
        db.session.commit()
        ids["meeting"] = meeting.id
    monkeypatch.setattr(meeting_intel, "broadcast_event", Mock())
    monkeypatch.setattr(meeting_intel, "broadcast_batch", Mock())
    engine = Mock()
    engine.name = "test"
    engine.summarize.return_value = {
        "summary": "Ready", "decisions": ["Ship"], "action_items": [{"text": "Publish notes"}],
    }
    monkeypatch.setattr(notes_worker, "get_summarizer", lambda: engine)
    return ids, engine, login(migration_app.test_client(), "admin_a")


def test_meeting_to_task_and_retries(room, migration_app):
    ids, engine, owner = room
    mid = ids["meeting"]
    member = login(migration_app.test_client(), "member_a")
    outsider = login(migration_app.test_client(), "outsider")
    base = f"/api/meetings/{mid}"
    payload = {"segments": [{"seq": 1, "text": "Publish"}, {"seq": 2, "text": "notes"}]}
    assert outsider.post(base + "/segment", json=payload).status_code == 403
    assert member.post(base + "/segment", json={"segments": "bad"}).status_code == 400
    assert member.post(base + "/segment", json=payload).json["stored"] == 2
    assert member.post(base + "/segment", json=payload).json["stored"] == 0
    assert member.post(base + "/finalize").status_code == 403
    job = owner.post(base + "/finalize")
    assert job.status_code == 202 and job.json["status"] == "queued"
    assert owner.post(base + "/finalize").json["job_id"] == job.json["job_id"]
    assert owner.get(job.json["redirect"]).status_code == 200
    with migration_app.app_context():
        assert notes_worker.run_one()
        assert not notes_worker.run_one()
    assert owner.get(base + "/notes-status").json["status"] == "succeeded"
    assert owner.post(base + "/finalize").json["status"] == "succeeded"
    assert "member_a: Publish notes" in engine.summarize.call_args.args[0]
    url = f"/meetings/{mid}/action-items/a0/convert"
    form = {"project_id": ids["project_a"], "assigned_to": ids["member_a"],
            "deadline": "2027-02-01"}
    assert member.post(url, json=form).status_code == 403
    for invalid in ({"project_id": 0}, {"project_id": "x"}, {"project_id": 999},
                    {"assigned_to": ids["outsider"]}, {"assigned_to": "x"}, {"title": " "}):
        assert owner.post(url, json={**form, **invalid}).status_code == 400
    assert owner.get(f"/meetings/{mid}/review").status_code == 200
    task_id = owner.post(url, json=form).json["task_id"]
    duplicate = owner.post(url, json=form)
    assert duplicate.status_code == 409 and duplicate.json["task_id"] == task_id
    assert member.get(f"/meetings/{mid}/notes").status_code == 200
    assert outsider.get(f"/meetings/{mid}/notes").status_code == 403
    assert owner.get("/meetings/notes").status_code == 200
    with migration_app.app_context():
        task = Task.query.filter_by(source_meeting_id=mid).one()
        assert (task.id, task.title, task.assigned_to) == (task_id, "Publish notes", ids["member_a"])
        assert db.session.get(Meeting, mid).action_items[0]["task_id"] == task_id


def test_empty_meeting_and_provider_failure(room, migration_app):
    ids, engine, owner = room
    mid = ids["meeting"]
    base = f"/api/meetings/{mid}"
    assert owner.post(base + "/finalize").json["empty"]
    engine.summarize.assert_not_called()
    owner.post(base + "/segment", json={"segments": [{"text": "Publish notes", "seq": 1}]})
    engine.summarize.side_effect = TimeoutError()
    assert owner.post(base + "/finalize").status_code == 202
    with migration_app.app_context():
        for _ in range(3):
            NotesJob.query.update({"available": 0})
            db.session.commit()
            assert notes_worker.run_one()
        assert "Publish notes" in db.session.get(Meeting, mid).transcript_full
    assert owner.get(base + "/notes-status").json["status"] == "failed"
    assert owner.get(f"/projects/{ids['project_a']}").status_code == 200
    with migration_app.app_context():
        assert db.session.get(Meeting, mid).intel_status == "error"
        assert TranscriptSegment.query.one().text == "Publish notes"
    engine.summarize.side_effect = None
    job = owner.post(base + "/finalize")
    assert job.status_code == 202 and job.json["status"] == "queued"
    assert owner.post(base + "/finalize").json["job_id"] == job.json["job_id"]
    assert owner.get(job.json["redirect"]).status_code == 200
    with migration_app.app_context():
        assert notes_worker.run_one()
        assert not notes_worker.run_one()
    assert owner.get(base + "/notes-status").json["status"] == "succeeded"
    assert owner.post(base + "/finalize").json["status"] == "succeeded"


def test_lease_recovery_and_newer_transcript(room, migration_app):
    ids, engine, owner = room
    base = f"/api/meetings/{ids['meeting']}"
    owner.post(base + "/segment", json={"segments": [{"seq": 1, "text": "First"}]})
    original = owner.post(base + "/finalize").json
    with migration_app.app_context():
        stale = notes_worker.claim()
        assert not notes_worker.claim()
        NotesJob.query.update({"available": 0})
        db.session.commit()
        next_key = notes_worker.claim()
        assert notes_worker.locked(stale) == (None, None)
    owner.post(base + "/segment", json={"segments": [{"seq": 2, "text": "Later"}]})
    assert owner.get(base + "/notes-status").json["job_id"] != original["job_id"]
    with migration_app.app_context():
        assert notes_worker.locked(next_key) == (None, None)
        assert notes_worker.run_one()
        assert "Later" in engine.summarize.call_args.args[0]


def test_revoked_organizer_cannot_process(room, migration_app):
    ids, engine, owner = room
    base = f"/api/meetings/{ids['meeting']}"
    owner.post(base + "/segment", json={"segments": [{"seq": 1, "text": "Private"}]})
    owner.post(base + "/finalize")
    with migration_app.app_context():
        OrgMember.query.filter_by(user_id=ids["admin_a"]).delete()
        db.session.commit()
        assert notes_worker.run_one()
        assert NotesJob.query.one().status == "failed"
        engine.summarize.assert_not_called()


def test_concurrent_requests_use_one_job_and_one_task(room, migration_app):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    ids, engine, owner = room
    with migration_app.app_context():
        if db.engine.dialect.name != "postgresql":
            pytest.skip("PostgreSQL row locking")
    mid = ids["meeting"]
    base = f"/api/meetings/{mid}"
    owner.post(base + "/segment", json={"segments": [{"seq": 1, "text": "Publish"}]})
    clients = [owner, login(migration_app.test_client(), "admin_a")]

    def race(path, data):
        ready = Barrier(2)

        def post(client):
            ready.wait(timeout=10)
            return client.post(path, json=data)

        with ThreadPoolExecutor(2) as pool:
            return list(pool.map(post, clients))

    jobs = race(base + "/finalize", {})
    assert all(r.status_code == 202 for r in jobs)
    assert jobs[0].json["job_id"] == jobs[1].json["job_id"]
    with migration_app.app_context():
        assert notes_worker.run_one()
        assert NotesJob.query.count() == 1
    tasks = race(f"/meetings/{mid}/action-items/a0/convert", {"project_id": ids["project_a"]})
    assert sorted(r.status_code for r in tasks) == [200, 409]
    assert tasks[0].json["task_id"] == tasks[1].json["task_id"]
    with migration_app.app_context():
        assert Task.query.filter_by(source_meeting_id=mid).count() == 1


def test_calendar_replay_and_cancel(room, migration_app, monkeypatch):
    from app import calendar_worker
    from app.models import CalendarDelivery, MeetingAttendee, User
    ids, _, owner = room
    with migration_app.app_context():
        user = db.session.get(User, ids["admin_a"])
        user.google_access_token = "synthetic"
        user.google_refresh_token = "synthetic"
        db.session.commit()
    create, delete = Mock(), Mock()
    monkeypatch.setattr(calendar_worker, "create_meeting_event", create)
    monkeypatch.setattr(calendar_worker, "delete_meeting_event", delete)
    assert owner.post("/calendar/book", data={
        "team": "org-a", "title": "Release", "date": "2030-01-15", "time": "10:00"
    }).status_code == 302
    create.assert_not_called()
    with migration_app.app_context():
        mid = Meeting.query.filter_by(title="Release").one().id
        event = MeetingAttendee.query.filter_by(meeting_id=mid).one().google_event_id
        create.side_effect = [TimeoutError(), event]
        assert calendar_worker.deliver_one()
        assert CalendarDelivery.query.one().attempt == 1
        CalendarDelivery.query.update({"available": 0})
        db.session.commit()
        assert calendar_worker.deliver_one()
        assert [call.kwargs["event_id"] for call in create.call_args_list] == [event, event]
        assert not calendar_worker.deliver_one()
    assert owner.post(f"/meetings/{mid}/cancel").status_code == 302
    with migration_app.app_context():
        assert calendar_worker.deliver_one()
        assert delete.call_args.args[1] == event
        assert not calendar_worker.deliver_one()


def test_clear_fences_inflight_result(room, migration_app):
    ids, _, owner = room
    mid = ids["meeting"]
    base = f"/api/meetings/{mid}"
    owner.post(base + "/segment", json={"segments": [{"seq": 1, "text": "Private"}]})
    owner.post(base + "/finalize")
    outsider = login(migration_app.test_client(), "outsider")
    assert outsider.get(base + "/notes-status").status_code == 403
    with migration_app.app_context():
        stale = notes_worker.claim()
    assert owner.post(f"/meetings/{mid}/notes/clear", data={"confirm": "clear"}).status_code == 302
    with migration_app.app_context():
        assert notes_worker.locked(stale) == (None, None)
        assert not NotesJob.query.count()
        assert not db.session.get(Meeting, mid).transcript_full


def test_local_queue_alert(room, migration_app, monkeypatch):
    ids, _, owner = room
    base = f"/api/meetings/{ids['meeting']}"
    owner.post(base + "/segment", json={"segments": [{"seq": 1, "text": "Private"}]})
    owner.post(base + "/finalize")
    alert = Mock()
    monkeypatch.setattr(migration_app.logger, "error", alert)
    with migration_app.app_context():
        assert notes_worker.report_queue()["failed_notes"] == 0
        alert.assert_not_called()
        job = NotesJob.query.one()
        job.created -= 181
        db.session.commit()
        notes_worker.report_queue()
        assert alert.call_args.kwargs["extra"]["metrics"]["age_seconds"] >= 180
        assert "Private" not in str(alert.call_args)
