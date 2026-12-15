"""CI-only seed and restore assertions for an isolated PostgreSQL service."""
import os
import sys

from sqlalchemy.engine import make_url

from app import create_app
from app.extensions import db
from test_migrations import seed_legacy, verify_restored


def main(action):
    database, operation = {
        "seed": ("migration_tests", seed_legacy),
        "verify": ("restored_tests", verify_restored),
    }[action]
    url = make_url(os.environ["MIGRATION_TEST_POSTGRES_URL"])
    if url.get_backend_name() != "postgresql" or url.host != "127.0.0.1" or url.database != "migration_tests":
        raise ValueError("Expected the local migration_tests service")
    os.environ["TEST_DATABASE_URL"] = url.set(database=database).render_as_string(hide_password=False)
    with create_app("testing").app_context():
        operation(db.engine)


if __name__ == "__main__":
    main(sys.argv[1])
