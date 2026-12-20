from flask_migrate import upgrade

from staging import protect
from staging_journey import rehearse, rehearse_download


def test_staging_journey_and_restart(migration_app):
    with migration_app.app_context():
        upgrade()
    migration_app.config["WTF_CSRF_ENABLED"] = True
    migration_app.wsgi_app = protect(migration_app.wsgi_app, "test")
    for _ in range(2):
        rehearse(migration_app, "test")
        rehearse_download(migration_app)
