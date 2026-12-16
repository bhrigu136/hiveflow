"""Run the release gate in the Gunicorn master before accepting traffic."""
import os
from threading import Thread

workers = 2
threads = 2
timeout = 60


def on_starting(server):
    if os.environ.get("RENDER", "").lower() == "true":
        from run import app
        from app.operations import release
        from app.extensions import db
        with app.app_context():
            release()
            db.engine.dispose()


def post_worker_init(worker):
    from app.notes_worker import serve
    Thread(target=serve, args=(worker.wsgi,), name="notes", daemon=True).start()
