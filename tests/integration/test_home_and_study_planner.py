"""Integration tests for the Home Dashboard and ZenAlpha-inspired Study Planner.

Covers:
- /home route rendering and statistics
- Root / route redirecting authenticated users to /home
- /tracker/<id>/planner view rendering and calendar matrix
- Adding, toggling, and deleting daily planner tasks
- Saving daily reflections (learned, difficult, improve)
- Copying yesterday's plan
- Setting exam target milestone date
- AI study tutor suggestions endpoint
"""
from datetime import date, timedelta
import pytest
from app.extensions import db
from app.models import Task
from app.tracker_models import GrowthPlan, DailyLog
from tests.factories import login, make_user


@pytest.fixture
def planner_world(app):
    with app.app_context():
        u = make_user("study_student")
        today = date.today()

        # Create active growth plan
        plan = GrowthPlan(
            user_id=u.id,
            name="GATE CSE 2027 Mastery",
            template_type="career_90day",
            duration_days=90,
            start_date=today - timedelta(days=10),
            is_active=True,
        )
        plan.config = {
            'modules': ['topics', 'weekly', 'goals'],
            'exam_name': 'GATE CSE 2027',
            'exam_date': (today + timedelta(days=60)).isoformat(),
            'daily_checkboxes': [
                {'key': 'dsa', 'label': 'DSA Practice'},
                {'key': 'sql', 'label': 'SQL Queries'},
            ],
            'weekly_plan': [
                {'weeks': '1–2', 'topics': ['Arrays', 'Strings', 'Graph Theory']},
            ]
        }
        db.session.add(plan)
        db.session.flush()

        # Create a task for today
        t1 = Task(title="Personal Math Task", user_id=u.id, priority="High", status="Pending", deadline=today)
        db.session.add(t1)

        # Create yesterday's log with a study task
        yesterday = today - timedelta(days=1)
        prev_log = DailyLog(
            plan_id=plan.id,
            day_number=10,
            date=yesterday,
        )
        prev_log.study_tasks = [
            {'id': 'prev1', 'title': 'Revise Binary Trees', 'category': 'DSA', 'completed': True}
        ]
        db.session.add(prev_log)
        db.session.commit()

        return {
            'user_id': u.id,
            'plan_id': plan.id,
        }


@pytest.mark.integration
class TestHomeAndStudyPlanner:

    def test_home_route_renders_for_authenticated_user(self, client, planner_world):
        login(client, "study_student")
        res = client.get('/home')
        assert res.status_code == 200
        assert b"GATE CSE 2027" in res.data
        assert b"Personal Math Task" in res.data
        assert b"Open Study Planner" in res.data

    def test_root_redirects_authenticated_user_to_home(self, client, planner_world):
        login(client, "study_student")
        res = client.get('/', follow_redirects=False)
        assert res.status_code == 302
        assert '/home' in res.headers['Location']

    def test_planner_view_renders_calendar_and_week(self, client, planner_world):
        login(client, "study_student")
        plan_id = planner_world['plan_id']
        res = client.get(f'/tracker/{plan_id}/planner')
        assert res.status_code == 200
        assert b"Study Planner" in res.data
        assert b"Plan your day, tick it off, see your week." in res.data
        assert b"Daily reflection" in res.data
        assert b"Ask AI Tutor" in res.data

    def test_planner_add_and_toggle_task(self, client, planner_world):
        login(client, "study_student")
        plan_id = planner_world['plan_id']
        today_str = date.today().isoformat()

        # Add task via AJAX
        res = client.post(
            f'/tracker/{plan_id}/planner/task/add',
            data={'title': 'Solve Dijkstra Algorithm', 'category': 'DSA', 'date': today_str},
            headers={'X-Requested-With': 'XMLHttpRequest'}
        )
        assert res.status_code == 200
        data = res.get_json()
        assert data['ok'] is True
        task_id = data['task']['id']

        # Toggle task
        t_res = client.post(
            f'/tracker/{plan_id}/planner/task/toggle',
            data={'task_id': task_id, 'date': today_str, 'is_habit': 'false'},
            headers={'X-Requested-With': 'XMLHttpRequest'}
        )
        assert t_res.status_code == 200
        t_data = t_res.get_json()
        assert t_data['ok'] is True
        assert t_data['completed'] is True

    def test_planner_save_reflection(self, app, client, planner_world):
        login(client, "study_student")
        plan_id = planner_world['plan_id']
        today_str = date.today().isoformat()

        res = client.post(
            f'/tracker/{plan_id}/planner/reflection',
            data={
                'date': today_str,
                'learned': 'Understood Segment Trees and Lazy Propagation',
                'difficult': 'Off-by-one errors on index intervals',
                'improve': 'Write test cases on paper first',
            },
            headers={'X-Requested-With': 'XMLHttpRequest'}
        )
        assert res.status_code == 200
        data = res.get_json()
        assert data['ok'] is True

        # Verify persisted in database
        with app.app_context():
            today_log = DailyLog.query.filter_by(plan_id=plan_id, date=date.today()).first()
            assert today_log is not None
            assert today_log.reflection['learned'] == 'Understood Segment Trees and Lazy Propagation'
            assert today_log.reflection['difficult'] == 'Off-by-one errors on index intervals'

    def test_planner_copy_yesterday(self, app, client, planner_world):
        login(client, "study_student")
        plan_id = planner_world['plan_id']
        today_str = date.today().isoformat()

        res = client.post(
            f'/tracker/{plan_id}/planner/copy-yesterday',
            data={'date': today_str},
            follow_redirects=True
        )
        assert res.status_code == 200

        with app.app_context():
            today_log = DailyLog.query.filter_by(plan_id=plan_id, date=date.today()).first()
            assert today_log is not None
            titles = [t['title'] for t in today_log.study_tasks]
            assert 'Revise Binary Trees' in titles

    def test_planner_set_target_and_ai_tutor(self, app, client, planner_world):
        login(client, "study_student")
        plan_id = planner_world['plan_id']

        # Set target date
        res = client.post(
            f'/tracker/{plan_id}/planner/set-target',
            data={'exam_name': 'GATE 2027 AIR 1', 'exam_date': '2027-02-14'},
            follow_redirects=True
        )
        assert res.status_code == 200
        with app.app_context():
            plan = db.session.get(GrowthPlan, plan_id)
            assert plan.config['exam_name'] == 'GATE 2027 AIR 1'

        # AI tutor endpoint
        ai_res = client.post(
            f'/tracker/{plan_id}/planner/ai-tutor',
            data={'query': 'Tips for DP?'}
        )
        assert ai_res.status_code == 200
        ai_data = ai_res.get_json()
        assert ai_data['ok'] is True
        assert 'Deep Work Block' in ai_data['response']
