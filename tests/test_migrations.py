"""Exercise real Alembic revisions independently of the create_all app fixture."""

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.util import CommandError
from flask_migrate import stamp, upgrade

from app.extensions import db, migrate


@pytest.fixture
def engine(migration_app):
    with migration_app.app_context():
        yield db.engine


def test_clean_install_and_repeat(engine):
    upgrade()
    upgrade()
    with engine.connect() as conn:
        assert conn.scalar(sa.text("SELECT version_num FROM alembic_version")) == "c62da01cf732"
        # Historical differences explained in docs/database.md. Fail on any new drift.
        differences = compare_metadata(MigrationContext.configure(conn), db.metadata)
        expected = {
            ("add_fk", "fk_task_source_meeting_id_meeting"),
            ("add_fk", "fk_file_attachment_document_id_document"),
            ("remove_constraint", "uq_project_repository_project_id"),
        }
        if engine.dialect.name == "postgresql":
            expected.add(("remove_index", "ix_document_search_vector"))
        assert all(isinstance(diff, tuple) for diff in differences), differences
        assert {(diff[0], diff[1].name) for diff in differences} == expected


def seed_legacy(engine):
    upgrade(revision="ed547c32fd6b")
    with engine.begin() as conn:
        for sql in [
            """INSERT INTO "user" (id, username, password_hash) VALUES (1,'owner','hash')""",
            """INSERT INTO organization (id,name,slug,invite_code,created_by)
               VALUES (2,'Team','team','invite',1)""",
            "INSERT INTO org_member (id,org_id,user_id) VALUES (3,2,1)",
            "INSERT INTO project (id,name,org_id,created_by) VALUES (4,'Launch',2,1)",
            """INSERT INTO task (id,title,user_id,assigned_to,project_id,status,created_at)
               VALUES (5,'Ship',1,1,4,'Completed','2026-01-01 10:00:00')""",
            "INSERT INTO task_comment (id,content,task_id,created_by) VALUES (6,'OK',5,1)",
            """INSERT INTO discussion (id,title,content,project_id,created_by)
               VALUES (7,'Plan','Keep me',4,1)""",
            """INSERT INTO discussion_comment (id,content,discussion_id,created_by)
               VALUES (8,'Agreed',7,1)""",
            "INSERT INTO notification (id,user_id,message) VALUES (9,1,'Done')",
        ]:
            conn.execute(sa.text(sql))
    upgrade(revision="f6a7b8c9d0e1")


def verify_restored(engine):
    with engine.connect() as conn:
        assert conn.scalar(sa.text("SELECT version_num FROM alembic_version")) == "f6a7b8c9d0e1"
    upgrade()
    upgrade()
    with engine.connect() as conn:
        row = conn.execute(sa.text("""
            SELECT u.username,u.password_hash,u.email_verified,o.slug,t.title,t.status,
                   t.completed_at=t.created_at,c.content,d.content,r.content,n.message,t.category
            FROM "user" u JOIN org_member m ON m.user_id=u.id
            JOIN organization o ON o.id=m.org_id JOIN project p ON p.org_id=o.id
            JOIN task t ON t.project_id=p.id AND t.assigned_to=u.id AND t.user_id=u.id
            JOIN task_comment c ON c.task_id=t.id JOIN discussion d ON d.project_id=p.id
            JOIN discussion_comment r ON r.discussion_id=d.id JOIN notification n ON n.user_id=u.id
            WHERE t.id=5 AND u.id=1
        """)).one()
        assert tuple(row) == ("owner", "hash", True, "team", "Ship", "Completed",
                              True, "OK", "Keep me", "Agreed", "Done", None)


def test_upgrade_retains_linked_rows(engine):
    seed_legacy(engine)
    verify_restored(engine)


def test_old_create_all_workaround(engine):
    db.create_all()
    stamp(revision="c62da01cf732")
    with engine.begin() as conn:
        conn.execute(sa.text("""INSERT INTO "user"
            (username,password_hash,email_verified,theme_preference)
            VALUES ('legacy','hash',true,'dark')"""))
    upgrade()
    with engine.connect() as conn:
        assert conn.scalar(sa.text('SELECT username FROM "user"')) == "legacy"


def test_unversioned_schema_stops_before_changes(engine):
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE discussion (due_date DATE)"))
        conn.execute(sa.text("INSERT INTO discussion VALUES ('2026-05-01')"))
    with pytest.raises(CommandError, match="Unversioned non-empty"):
        command.upgrade(migrate.get_config(), "head")
    assert set(sa.inspect(engine).get_table_names()) - {"alembic_version"} == {"discussion"}
    with engine.connect() as conn:
        assert str(conn.scalar(sa.text("SELECT due_date FROM discussion"))) == "2026-05-01"


def test_release_and_probes(engine, migration_app):
    from app.operations import release
    client = migration_app.test_client()
    assert client.get("/health/live").status_code == 200
    assert client.get("/health/ready").status_code == 503
    upgrade(revision="f7b8c9d0e1f2")
    release()
    release()
    response = client.get("/health/ready", headers={"X-Request-ID": "test-id"})
    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == "test-id"
    assert response.headers["Cache-Control"] == "no-store"
    db.session.remove()
    with engine.begin() as conn:
        conn.execute(sa.text("ALTER TABLE calendar_delivery RENAME TO paused_delivery"))
    response = client.get("/health/ready")
    assert response.status_code == 503
    assert response.json == {"status": "unavailable"}
    assert client.get("/health/live").status_code == 200


def test_release_fails_closed_on_unexpected_revision(engine):
    from app.operations import release
    upgrade(revision="f6a7b8c9d0e1")
    with pytest.raises(RuntimeError, match="Unexpected schema"):
        release()
    assert "notes_job" not in sa.inspect(engine).get_table_names()


def test_failed_release_rolls_back_ddl(engine, monkeypatch):
    from app.operations import release
    if engine.dialect.name != "postgresql":
        pytest.skip("Transactional DDL on PostgreSQL")
    upgrade(revision="f7b8c9d0e1f2")
    original = command.upgrade

    def interrupt(*args):
        original(*args)
        raise RuntimeError("synthetic failure")

    monkeypatch.setattr(command, "upgrade", interrupt)
    with pytest.raises(RuntimeError, match="synthetic failure"):
        release()
    assert "notes_job" not in sa.inspect(engine).get_table_names()
    with engine.connect() as conn:
        assert conn.scalar(sa.text("SELECT version_num FROM alembic_version")) == "f7b8c9d0e1f2"


def test_private_upgrade_preserves_legacy_links(engine):
    upgrade(revision="a41c9e278d30")
    with engine.begin() as conn:
        conn.execute(sa.text("""INSERT INTO "user" (id,username,password_hash,email_verified,theme_preference)
                             VALUES (42,'owner','hash',true,'dark')"""))
        conn.execute(sa.text("""INSERT INTO file_attachment (id,filename,file_url,uploaded_by)
                             VALUES (17,'old.txt','https://example.org/old',42)"""))
    upgrade()
    with engine.connect() as conn:
        assert conn.scalar(sa.text("SELECT file_url FROM file_attachment WHERE id=17")) == "https://example.org/old"
        assert conn.scalar(sa.text("SELECT count(*) FROM private_attachment")) == 0
        if engine.dialect.name == "postgresql":
            assert conn.scalar(sa.text("SELECT relrowsecurity FROM pg_class WHERE oid='private_attachment'::regclass"))
