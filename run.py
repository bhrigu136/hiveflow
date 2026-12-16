import os

os.environ.setdefault('TZ', 'UTC')

from app import create_app
app = create_app()


if __name__ == "__main__":
    # Explicitly read the environment. Default to 'production' so that a
    # missing env var never accidentally enables the Werkzeug debugger.
    # Set FLASK_ENV=development in your local .env to get auto-reload.
    flask_env = os.environ.get("FLASK_ENV", "production")
    debug_mode = flask_env == "development"
    if not debug_mode or os.getenv("WERKZEUG_RUN_MAIN") == "true":
        from threading import Thread
        from app.notes_worker import serve
        Thread(target=serve, args=(app,), daemon=True).start()
    app.run(debug=debug_mode)