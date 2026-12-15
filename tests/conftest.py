"""Shared pytest fixtures.

⚠️ SESSION-ISOLATION CONTRACT — read before adding fixtures.

Holding a single app context open across test-client requests makes those
requests reuse the outer Flask-SQLAlchemy scoped session instead of getting a
fresh one per request. Combined with Flask-Login's identity-map-backed
user_loader, `current_user` then sticks to whichever user logged in first, and
every authorization result becomes wrong — an outsider silently executes as the
owner. This was discovered while fixing SEC-004.

Therefore:
  * Use short-lived app contexts for setup and assertions.
  * Client requests are made with NO app context held, so each request gets its
    own — exactly as in production, where db.session.remove() runs at teardown.
  * Verify the signed-in user before testing cross-tenant access.

The fast suite uses a private in-memory SQLite database. The migration_app
fixture instead provides an empty isolated database for Alembic upgrades.
"""
import os
from uuid import uuid4

import pytest
import sqlalchemy as sa

from app import create_app
from app.config import TestConfig
from app.extensions import db as _db


@pytest.fixture
def app():
    """A fresh application on an in-memory database, torn down per test."""
    cfg = TestConfig()
    cfg.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    application = create_app(cfg)
    with application.app_context():
        _db.create_all()
    yield application
    with application.app_context():
        _db.session.remove()
        # Disposing the SQLite memory engine closes and discards this test database.
        _db.engine.dispose()


@pytest.fixture
def db(app):
    """The SQLAlchemy handle. Use inside `with app.app_context()` for queries."""
    return _db


@pytest.fixture
def client(app):
    """A test client. Requests run OUTSIDE any app context — see the contract."""
    return app.test_client()


@pytest.fixture
def make_client(app):
    """Factory for additional independent clients (distinct sessions)."""
    def _make():
        return app.test_client()
    return _make


@pytest.fixture(params=["sqlite", "postgresql"] if os.getenv("MIGRATION_TEST_POSTGRES_URL")
                else ["sqlite"])
def migration_app(request, tmp_path):
    cfg = TestConfig()
    cfg.SQLALCHEMY_DATABASE_URI = f"sqlite:///{tmp_path / 'migration.db'}"
    admin = None
    if request.param == "postgresql":
        url = sa.engine.make_url(os.environ["MIGRATION_TEST_POSTGRES_URL"])
        assert url.get_backend_name() == "postgresql"
        admin = sa.create_engine(url)
        schema = "migration_" + uuid4().hex
        with admin.begin() as conn:
            conn.execute(sa.schema.CreateSchema(schema))
        cfg.SQLALCHEMY_DATABASE_URI = url.update_query_dict(
            {"options": f"-csearch_path={schema}"}
        ).render_as_string(hide_password=False)
    try:
        application = create_app(cfg)
        with application.app_context():
            if admin is not None:
                assert sa.inspect(_db.engine).default_schema_name == schema
        try:
            yield application
        finally:
            with application.app_context():
                _db.session.remove()
                _db.engine.dispose()
    finally:
        if admin is not None:
            with admin.begin() as conn:
                conn.execute(sa.schema.DropSchema(schema, cascade=True))
            admin.dispose()
