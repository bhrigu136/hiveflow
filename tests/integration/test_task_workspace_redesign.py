"""Integration tests for the To-Do Workspace Redesign.

Covers:
- Adding tasks with category
- Editing task category
- Marking single task complete (/complete/<id>)
- Completing all personal tasks (/complete-all) without touching project tasks
- Clearing completed personal tasks (/clear-completed) without touching active or project tasks
- Archive view grouping completed tasks
- Progress bar and stats calculation reflecting completed tasks
- Authorization isolation preventing access to other users' tasks
"""
import pytest
from app.extensions import db
from app.models import Task, User
from tests.factories import login, make_user, make_org, make_project


@pytest.fixture
def workspace_world(app):
    with app.app_context():
        u1 = make_user("task_user1")
        u2 = make_user("task_user2")
        org = make_org("Workspace Org", u1)
        proj = make_project(org, u1, "Team Project")
        
        # Personal tasks for user 1
        t1 = Task(title="Personal Open", user_id=u1.id, priority="High", status="Pending", category="Work")
        t2 = Task(title="Personal Working", user_id=u1.id, priority="Medium", status="Working", category="Personal")
        t3 = Task(title="Personal Done", user_id=u1.id, priority="Low", status="Completed", category="Work")
        
        # Project task for user 1
        t_proj = Task(title="Project Task", user_id=u1.id, project_id=proj.id, status="Pending")

        # Personal task for user 2
        t_other = Task(title="Other User Task", user_id=u2.id, priority="High", status="Pending")

        db.session.add_all([t1, t2, t3, t_proj, t_other])
        db.session.commit()

        return {
            "u1_id": u1.id,
            "u2_id": u2.id,
            "t1_id": t1.id,
            "t2_id": t2.id,
            "t3_id": t3.id,
            "t_proj_id": t_proj.id,
            "t_other_id": t_other.id,
        }


@pytest.mark.integration
class TestWorkspaceRedesign:

    def test_add_task_with_category(self, app, client, workspace_world):
        login(client, "task_user1")
        r = client.post("/add", data={
            "title": "Category Task",
            "priority": "High",
            "category": "Engineering",
        })
        assert r.status_code in (200, 302)
        with app.app_context():
            task = Task.query.filter_by(title="Category Task").first()
            assert task is not None
            assert task.category == "Engineering"
            assert task.user_id == workspace_world["u1_id"]

    def test_edit_task_category(self, app, client, workspace_world):
        login(client, "task_user1")
        t1_id = workspace_world["t1_id"]
        r = client.post(f"/edit/{t1_id}", data={
            "title": "Updated Title",
            "priority": "Low",
            "category": "Updated Category",
        })
        assert r.status_code in (200, 302)
        with app.app_context():
            task = Task.query.get(t1_id)
            assert task.title == "Updated Title"
            assert task.category == "Updated Category"

    def test_mark_complete(self, app, client, workspace_world):
        login(client, "task_user1")
        t1_id = workspace_world["t1_id"]
        r = client.post(f"/complete/{t1_id}")
        assert r.status_code in (200, 302)
        with app.app_context():
            task = Task.query.get(t1_id)
            assert task.status == "Completed"
            assert task.completed_at is not None

    def test_complete_all_affects_only_personal_tasks(self, app, client, workspace_world):
        login(client, "task_user1")
        r = client.post("/complete-all")
        assert r.status_code in (200, 302)
        with app.app_context():
            t1 = Task.query.get(workspace_world["t1_id"])
            t2 = Task.query.get(workspace_world["t2_id"])
            t_proj = Task.query.get(workspace_world["t_proj_id"])
            t_other = Task.query.get(workspace_world["t_other_id"])

            assert t1.status == "Completed"
            assert t2.status == "Completed"
            # Project task must remain untouched
            assert t_proj.status == "Pending"
            # Other user's task must remain untouched
            assert t_other.status == "Pending"

    def test_clear_completed_affects_only_personal_completed(self, app, client, workspace_world):
        login(client, "task_user1")
        with app.app_context():
            # Add a completed project task to ensure it's not removed
            proj_done = Task(title="Proj Done", user_id=workspace_world["u1_id"],
                             project_id=workspace_world["t_proj_id"], status="Completed")
            db.session.add(proj_done)
            db.session.commit()
            proj_done_id = proj_done.id

        r = client.post("/clear-completed")
        assert r.status_code in (200, 302)

        with app.app_context():
            # Personal completed task was removed
            assert Task.query.get(workspace_world["t3_id"]) is None
            # Open personal tasks remain
            assert Task.query.get(workspace_world["t1_id"]) is not None
            assert Task.query.get(workspace_world["t2_id"]) is not None
            # Project completed task is untouched
            assert Task.query.get(proj_done_id) is not None

    def test_archive_view(self, app, client, workspace_world):
        login(client, "task_user1")
        r = client.get("/archive")
        assert r.status_code == 200
        html = r.get_data(as_text=True)
        assert "Archive" in html
        assert "Personal Done" in html
        assert "Personal Open" not in html

    def test_progress_bar_and_stats_in_view_tasks(self, app, client, workspace_world):
        login(client, "task_user1")
        r = client.get("/?date=all")
        assert r.status_code == 200
        html = r.get_data(as_text=True)
        # In workspace_world: 2 open tasks (Personal Open, Personal Working), 1 completed (Personal Done)
        # Total: 3 tasks -> completion_pct = 33%
        assert "2 open" in html
        assert "1 completed" in html
        assert "width:33%" in html

    def test_google_connect_button_shows_when_disconnected(self, client, workspace_world):
        login(client, "task_user1")
        response = client.get("/tasks")
        html = response.get_data(as_text=True)
        assert response.status_code == 200
        assert 'href="/google/connect"' in html
        assert "Connect Google" in html

    def test_google_connection_menu_shows_when_connected(self, app, client, workspace_world):
        with app.app_context():
            user = db.session.get(User, workspace_world["u1_id"])
            user.google_access_token = "access-token"
            user.google_refresh_token = "refresh-token"
            db.session.commit()

        login(client, "task_user1")
        response = client.get("/tasks")
        html = response.get_data(as_text=True)
        assert response.status_code == 200
        assert "Google Connected" in html
        assert 'action="/google/disconnect"' in html
        assert "Disconnect Google" in html

    def test_google_disconnect_clears_tokens_and_event_links(self, app, client, workspace_world):
        with app.app_context():
            user = db.session.get(User, workspace_world["u1_id"])
            user.google_access_token = "access-token"
            user.google_refresh_token = "refresh-token"
            task = db.session.get(Task, workspace_world["t1_id"])
            task.google_event_id = "event-123"
            db.session.commit()

        login(client, "task_user1")
        response = client.post("/google/disconnect")
        assert response.status_code == 302

        with app.app_context():
            user = db.session.get(User, workspace_world["u1_id"])
            task = db.session.get(Task, workspace_world["t1_id"])
            assert user.google_access_token is None
            assert user.google_refresh_token is None
            assert user.google_token_expiry is None
            assert task.google_event_id is None

    def test_unauthorized_cannot_complete_other_user_task(self, app, client, workspace_world):
        login(client, "task_user2")
        # task_user2 tries to complete task_user1's personal task
        r = client.post(f"/complete/{workspace_world['t1_id']}")
        assert r.status_code in (403, 404)
        with app.app_context():
            t1 = Task.query.get(workspace_world["t1_id"])
            assert t1.status == "Pending"
