"""Opt-in Chromium rehearsal on a migrated, synthetic SQLite database."""

import os
from threading import Thread

from flask_migrate import upgrade
from playwright.sync_api import sync_playwright, expect
from werkzeug.serving import make_server

from app import create_app, extensions
from app.config import TestConfig
from app.extensions import db
from tests.factories import make_user


def test_tracker_browser(tmp_path, monkeypatch):
    config = TestConfig()
    config.SQLALCHEMY_DATABASE_URI = "sqlite:///" + (tmp_path / "tracker.db").as_posix()
    config.WTF_CSRF_ENABLED = True
    config.PUSHER_KEY = ""
    monkeypatch.setattr(extensions, "get_pusher", lambda: None)
    app = create_app(config)
    with app.app_context():
        upgrade()
        make_user("pilot")
        db.session.commit()

    server = make_server("127.0.0.1", 0, app)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    origin = f"http://127.0.0.1:{server.server_port}"
    try:
        with sync_playwright() as runner:
            options = {"channel": "msedge"} if os.name == "nt" else {}
            browser = runner.chromium.launch(**options)
            page = browser.new_page()
            page.route(
                "**/*",
                lambda route: (
                    route.continue_()
                    if route.request.url.startswith(origin + "/")
                    else route.abort()
                ),
            )
            page.goto(origin + "/auth/login")
            page.locator('input[name="email"]:visible').fill("pilot@example.com")
            page.locator('input[name="password"]').fill("Passw0rd")
            page.locator('form:has(input[name="password"]) button[type="submit"]').click()
            page.goto(origin + "/tracker/create")
            page.locator('[data-template="blank"]').click()
            page.locator("#name").fill("Pilot schedule")
            page.locator("#duration").fill("30")
            page.locator('form:has(#duration) button[type="submit"]').click()
            expect(page).to_have_url(origin + "/tracker/1/")
            for section in ("daily", "weekly", "goals", "planner?date=2024-02-29"):
                response = page.goto(origin + "/tracker/1/" + section)
                assert response.status == 200
                expect(page.locator("body")).to_contain_text("Pilot schedule")
            expect(page.locator("#reflectionForm")).to_have_count(1)
            browser.close()
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
        with app.app_context():
            db.engine.dispose()
