"""Release gate, health checks and low-cardinality request telemetry."""
import time

import sqlalchemy as sa
from alembic import command
from flask import g, request, has_request_context

from app.extensions import db, migrate

HEAD = "e84fb23ea954"


class TimedPool(sa.pool.QueuePool):
    def connect(self):
        start = time.monotonic()
        try:
            return super().connect()
        finally:
            if has_request_context():
                g.pool_ms = g.get("pool_ms", 0) + (time.monotonic() - start) * 1000


def _check_schema(connection):
    connection.execute(sa.text(
        "SELECT w.starts, w.due, p.points, p.sprint_id, p.milestone_id, d.requires_id "
        "FROM plan_window w CROSS JOIN task_plan p CROSS JOIN task_dependency d LIMIT 0"
    ))
    connection.execute(sa.text("SELECT id, recipient_id, decision FROM client_report LIMIT 0"))
    connection.execute(sa.text("SELECT p.restricted, g.membership_id FROM project p LEFT JOIN project_grant g ON p.id=g.project_id LIMIT 0"))
    connection.execute(sa.text("SELECT token, attachment_id, payload FROM private_attachment LIMIT 0"))
    # Resolve the same critical columns for readiness and release, without reading rows.
    connection.execute(sa.text(
        "SELECT n.id, n.lease, n.available, a.item, c.id FROM notes_job n "
        "CROSS JOIN action_conversion a CROSS JOIN calendar_delivery c LIMIT 0"
    ))


def release():
    with db.engine.begin() as conn:
        if conn.dialect.name == "postgresql":
            conn.execute(sa.text("SET LOCAL lock_timeout = '10s'"))
            conn.execute(sa.text("SELECT pg_advisory_xact_lock(42731604)"))
        revision = conn.scalar(sa.text("SELECT version_num FROM alembic_version"))
        if revision in ("f7b8c9d0e1f2", "a41c9e278d30", "b52da01cf731", "c62da01cf732"):
            config = migrate.get_config()
            config.attributes["connection"] = conn
            command.upgrade(config, HEAD)
        elif revision != HEAD:
            raise RuntimeError("Unexpected schema. Run the reviewed migration plan first.")
        _check_schema(conn)


def register_operations(app):
    @app.get("/health/live")
    def live():
        return {"status": "live"}

    @app.get("/health/ready")
    def ready():
        try:
            revision = db.session.scalar(sa.text("SELECT version_num FROM alembic_version"))
            if revision == HEAD:
                _check_schema(db.session)
                return {"status": "ready"}
        except sa.exc.SQLAlchemyError:
            db.session.rollback()
        return {"status": "unavailable"}, 503

    @app.before_request
    def timer():
        g.started = time.monotonic()

    @app.after_request
    def report(response):
        response.headers["X-Request-ID"] = g.get("request_id", "-")
        if request.endpoint in ("live", "ready"):
            response.headers["Cache-Control"] = "no-store"
        elapsed = round(1000 * (time.monotonic() - g.get("started", time.monotonic())), 2)
        if not app.testing and request.endpoint != "static":
            log = app.logger.error if response.status_code >= 500 else app.logger.info
            log("request", extra={"metrics": dict(event="request", status=response.status_code,
                                                  duration_ms=max(elapsed, 0),
                                                  pool_ms=round(g.get("pool_ms", 0), 2))})
        return response
