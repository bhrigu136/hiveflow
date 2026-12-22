"""Project-scoped planning and delivery metrics."""
from collections import defaultdict
from datetime import date

from flask import abort

from app.extensions import db
from app.models import PlanWindow, Project, Task, TaskDependency, TaskPlan


def lock_project(pid):
    Project.query.filter_by(id=pid).with_for_update().one_or_404()


def validate_transition(task, status):
    lock_project(task.project_id)
    if status != "Pending" and Task.query.join(
        TaskDependency, TaskDependency.requires_id == Task.id
    ).filter(TaskDependency.task_id == task.id, Task.status != "Completed").first():
        abort(409, "Complete the prerequisites in Project plan first.")
    if status != "Completed" and Task.query.join(
        TaskDependency, TaskDependency.task_id == Task.id
    ).filter(TaskDependency.requires_id == task.id, Task.status != "Pending").first():
        abort(409, "Move dependent tasks to Pending before reopening this task.")


def remove_task_plan(task):
    lock_project(task.project_id)
    if TaskDependency.query.filter_by(requires_id=task.id).first():
        abort(409, "Remove dependencies in Project plan before deleting this task.")
    TaskDependency.query.filter_by(task_id=task.id).delete()
    TaskPlan.query.filter_by(task_id=task.id).delete()


def number(value):
    if not value or not value.isascii() or not value.isdigit() or len(value) > 9:
        abort(400, "Invalid planning value.")
    return int(value)


def dependencies(pid):
    graph = defaultdict(set)
    for edge in TaskDependency.query.join(Task, Task.id == TaskDependency.task_id).filter(
        Task.project_id == pid
    ):
        graph[edge.task_id].add(edge.requires_id)
    return graph


def save_plan(pid, form):
    lock_project(pid)
    windows = PlanWindow.query.filter_by(project_id=pid)
    action = form.get("action")
    if action in ("sprint", "milestone"):
        name = form.get("name", "").strip()
        try:
            due = date.fromisoformat(form.get("due", ""))
            start = date.fromisoformat(form.get("starts", "")) if action == "sprint" else None
        except ValueError:
            abort(400, "Enter valid dates.")
        if not 1 <= len(name) <= 100 or (start and start > due):
            abort(400, "Check the name and date range.")
        if form.get("window"):
            window = windows.filter_by(id=number(form["window"])).first_or_404()
            if bool(window.starts) != bool(start):
                abort(400)
        else:
            window = PlanWindow(project_id=pid)
            db.session.add(window)
        window.name, window.starts, window.due = name, start, due
        return
    if action == "remove":
        window = windows.filter_by(id=number(form.get("window"))).first_or_404()
        for field in (TaskPlan.sprint_id, TaskPlan.milestone_id):
            TaskPlan.query.filter(field == window.id).update({field: None})
        db.session.delete(window)
        return
    if action != "task":
        abort(400)
    tid = number(form.get("task"))
    tasks = Task.query.filter_by(project_id=pid)
    task = tasks.filter_by(id=tid).first_or_404()
    points = number(form.get("points"))
    if not 1 <= points <= 100:
        abort(400)
    refs = {number(x) for x in form.getlist("requires")}
    if refs:
        required = tasks.filter(Task.id.in_(refs)).all()
        if len(required) != len(refs):
            abort(404)
        if task.status != "Pending" and any(t.status != "Completed" for t in required):
            abort(409, "Move this task to Pending before adding unfinished prerequisites.")
        graph = dependencies(pid)
        seen, stack = set(), list(refs)
        while stack:
            node = stack.pop()
            if node == tid:
                abort(409, "This dependency would create a cycle.")
            if node not in seen:
                seen.add(node)
                stack.extend(graph[node])
    plan = db.session.get(TaskPlan, tid) or TaskPlan(task_id=tid)
    plan.points = points
    for key in ("sprint", "milestone"):
        value = form.get(key)
        win = windows.filter_by(id=number(value)).first_or_404() if value else None
        if win and bool(win.starts) != (key == "sprint"):
            abort(400)
        setattr(plan, key + "_id", win.id if win else None)
    db.session.add(plan)
    TaskDependency.query.filter_by(task_id=tid).delete()
    db.session.add_all(TaskDependency(task_id=tid, requires_id=i) for i in refs)


def snapshot(pid, roster, sprint):
    windows = PlanWindow.query.filter_by(project_id=pid).order_by(PlanWindow.due).all()
    lookup = {w.id: w for w in windows}
    if sprint is not None and (sprint not in lookup or not lookup[sprint].starts):
        abort(404)
    tasks = {t.id: t for t in Task.query.filter_by(project_id=pid).order_by(Task.id)}
    plans = {p.task_id: p for p in TaskPlan.query.join(Task).filter(Task.project_id == pid)}
    graph = dependencies(pid)
    today = date.today()
    groups = defaultdict(list)
    loads = {m.user_id: dict(name=m.user.name or m.user.username, count=0, points=0)
             for m in roster}
    loads[None] = dict(name="Unassigned", count=0, points=0)
    rows = []
    for t in tasks.values():
        p = plans.get(t.id) or TaskPlan(points=1)
        done = t.status == "Completed"
        refs = [tasks[i] for i in sorted(graph[t.id]) if i in tasks]
        row = dict(task=t, plan=p, refs=refs, done=done,
                   blocked=any(r.status != "Completed" for r in refs),
                   overdue=bool(not done and t.deadline and t.deadline < today))
        for wid in (p.sprint_id, p.milestone_id):
            if wid:
                groups[wid].append(row)
        if sprint is not None and p.sprint_id != sprint:
            continue
        rows.append(row)
        if not done:
            load = loads.get(t.assigned_to, loads[None])
            load["points"] += p.points
            load["count"] += 1

    def progress(items):
        total = sum(r["plan"].points for r in items)
        earned = sum(r["plan"].points for r in items if r["done"])
        return dict(total=total, earned=earned, percent=100 * earned // total if total else 0)

    stats = {w.id: progress(groups[w.id]) for w in windows}
    late = {w.id for w in windows if w.due < today and
            any(not r["done"] for r in groups[w.id])}
    overdue = sum(r["overdue"] for r in rows)
    blocked = sum(r["blocked"] for r in rows)
    missed = len(late if sprint is None else late.intersection({sprint}))
    health = ("Overdue" if overdue or missed else "At risk" if blocked else
              "No tasks" if not rows else "Complete" if all(r["done"] for r in rows)
              else "On track")
    return dict(rows=rows, tasks=tasks, windows=windows, lookup=lookup, stats=stats,
                late=late, sprint=sprint, loads=sorted(loads.values(), key=lambda x: -x["points"]),
                health=health, missed=missed, overdue=overdue, blocked=blocked, **progress(rows))
