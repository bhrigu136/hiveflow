"""Recent project work only. Do not expose user security logs or private task content."""
from sqlalchemy import literal, select, union_all

from app.extensions import db
from app.models import Task, TaskComment, Discussion, DiscussionComment, User


def project_events(project_id):
    def event(label, stamp, source, parent, actor):
        discussion = parent is Discussion
        # PostgreSQL otherwise resolves the first two untyped NULLs as text.
        target = parent.id if discussion else literal(None).cast(db.Integer)
        query = select(stamp.label("stamp"), literal(label).label("kind"),
                       parent.title.label("title"), User.username.label("actor"),
                       target.label("discussion_id"), source.id.label("event_id")).select_from(source)
        if source is not parent:
            fk = source.discussion_id if discussion else source.task_id
            query = query.join(parent, parent.id == fk)
        return query.outerjoin(User, User.id == actor).where(
            parent.project_id == project_id, stamp.is_not(None))

    stream = union_all(
        event("Task added", Task.created_at, Task, Task, db.func.coalesce(Task.created_by, Task.user_id)),
        event("Task completed", Task.completed_at, Task, Task, literal(None, type_=db.Integer))
        .where(Task.status == "Completed"),
        event("Task comment", TaskComment.created_at, TaskComment, Task, TaskComment.created_by),
        event("Discussion started", Discussion.created_at, Discussion, Discussion, Discussion.created_by),
        event("Discussion reply", DiscussionComment.created_at, DiscussionComment, Discussion,
              DiscussionComment.created_by),
    ).subquery()
    return db.session.execute(select(stream).order_by(
        stream.c.stamp.desc(), stream.c.kind, stream.c.event_id.desc()).limit(30)).all()
