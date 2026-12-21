"""Responsive workspace checks on synthetic SQLite.

Set HIVEFLOW_BROWSER_ASSETS to a folder with alpine.js and lucide.js
to exercise the task editor without contacting third-party services.
"""

import os
import re
from unittest.mock import Mock
from pathlib import Path
from threading import Thread

from flask_migrate import upgrade
from playwright.sync_api import sync_playwright, expect
from werkzeug.serving import make_server

from app import create_app, extensions
from app.config import TestConfig
from app.extensions import db
from tests.factories import make_discussion, make_org, make_project, make_task, make_user


def test_workspace_browser(tmp_path, monkeypatch):
    config = TestConfig()
    config.SQLALCHEMY_DATABASE_URI = "sqlite:///" + (tmp_path / "tracker.db").as_posix()
    config.WTF_CSRF_ENABLED = True
    config.PUSHER_KEY = ""
    monkeypatch.setattr(extensions, "get_pusher", lambda: None)
    mail = Mock(return_value="sent")
    monkeypatch.setattr("app.routes.auth.send_via_brevo", mail)
    app = create_app(config)
    with app.app_context():
        upgrade()
        make_user("beginner")
        user = make_user("pilot")
        title = 'Review "Launch" & confirm the project timeline'
        make_task(user, title=title)
        make_task(user, title="x" * 90)
        project = make_project(make_org("Alpha", user), user)
        make_task(user, project=project, title=title)
        discussion_id = make_discussion(project, user).id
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
            assets = os.getenv("HIVEFLOW_BROWSER_ASSETS")

            def intercept(route):
                url = route.request.url
                if url.startswith(origin + "/"):
                    route.continue_()
                elif assets and url.startswith(("https://unpkg.com/lucide@", "https://unpkg.com/alpinejs@")):
                    name = "lucide.js" if "/lucide@" in url else "alpine.js"
                    route.fulfill(path=Path(assets) / name, content_type="application/javascript")
                else:
                    route.abort()

            page.route("**/*", intercept)

            def sign_in(name):
                page.goto(origin + "/auth/login")
                page.locator('input[name="email"]:visible').fill(name + "@example.com")
                page.locator('input[name="password"]').fill("Passw0rd")
                page.locator('form:has(input[name="password"]) button[type="submit"]').click()

            page.set_viewport_size({"width": 360, "height": 800})
            sign_in("beginner")
            guide = page.locator(".start-guide")
            expect(guide.get_by_text("Welcome to HiveFlow")).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.screenshot(path=str(tmp_path / "welcome.png"))
            guide.locator("[data-next]").click()
            expect(guide.get_by_text("Create a plan")).to_be_visible()
            guide.locator("[data-next]").click()
            expect(guide.get_by_text("Join with a code")).to_be_visible()
            guide.locator("[data-back]").click()
            guide.locator("[data-skip]").click()
            page.reload()
            expect(guide.locator(".start-body")).to_be_hidden()
            guide.locator("summary").click()
            guide.get_by_text("Add a task", exact=True).click()
            expect(page.locator("#new-task input[name=title]")).to_be_focused()
            page.goto(origin + "/orgs/")
            page.locator("input[name=invite_code]").fill("ALPHA")
            page.locator(".join-card-form button").click()
            page.locator(".team-invite summary").click()
            page.evaluate("""Object.defineProperty(navigator, 'clipboard', {
                configurable: true, value: {writeText: async text => {window.copied = text}}
            })""")
            page.locator("[data-copy-code]").click()
            expect(page.locator(".team-invite [role=status]")).to_have_text("Invite code copied.")
            assert page.evaluate("window.copied") == "ALPHA"
            page.evaluate("Object.defineProperty(navigator, 'clipboard', {value: undefined})")
            page.locator("[data-copy-invite]").click()
            expect(page.locator(".team-invite textarea")).to_have_value(
                "Join Alpha on HiveFlow. Sign in, open Teams and paste this code under Join an existing team.\nALPHA"
            )
            page.screenshot(path=str(tmp_path / "invite.png"))
            page.locator('a[href="/orgs/alpha/pilot"]').click()
            expect(page.locator(".pilot progress")).to_have_attribute("value", "3")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.locator(".pilot").get_by_text("Give pilot feedback", exact=False).click()
            expect(page.locator("#topic")).to_have_value("Product feedback")
            assert "ALPHA" not in page.locator("#message").input_value()
            page.goto(origin + "/tasks")
            expect(guide.locator(".start-count")).to_have_text("1 of 3")
            # Isolate the second user from late session cookies on the first page.
            page.close()
            page = browser.new_page()
            page.route("**/*", intercept)
            guide = page.locator(".start-guide")
            sign_in("pilot")
            expect(guide.locator(".start-count")).to_have_text("2 of 3")
            page.goto(f"{origin}/discussions/{discussion_id}")
            page.locator("#fileInput").set_input_files({
                "name": "notes.txt", "mimeType": "text/plain", "buffer": b"sample content"
            })
            comment = page.locator('textarea[name="content"]')
            expect(comment).to_have_value(re.compile(r"^\[notes\.txt\]\(/api/files/[0-9a-f]{48}\)$"))
            link = comment.input_value().split("(")[1][:-1]
            result = page.request.get(origin + link, max_redirects=0)
            assert result.status == 200 and result.body() == b"sample content"
            page.goto(origin + "/notifications/")
            page.locator(".updates summary").click()
            page.locator(".updates select[name=days]").select_option("off")
            page.get_by_text("Save preferences", exact=True).click()
            expect(page.get_by_text("Reminders are off on this browser.")).to_be_visible()
            page.goto(origin + "/notifications/projects/1/activity")
            page.locator(".update-fields input[name=title]").fill("Demo review")
            page.locator(".update-fields textarea").fill("Please check the sample.")
            page.get_by_text("Post announcement", exact=True).click()
            expect(page.get_by_text("Please check the sample.", exact=True)).to_be_visible()
            page.goto(origin + "/notifications/projects/1/activity")
            page.get_by_text("Client portal", exact=True).click()
            page.locator("[name=email]").fill("pilot@example.com")
            page.locator("[name=milestone]").fill("Launch review")
            page.locator("[name=summary]").fill("Ready to deliver")
            page.get_by_text("Share for review", exact=True).click()
            link = page.get_by_label("Private report link").input_value()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.goto(link)
            page.get_by_text("Approve milestone").click()
            expect(page.get_by_text("Your decision", exact=False)).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.goto(origin + "/notifications/projects/1/activity")
            page.get_by_text("View project brief", exact=False).click()
            page.locator("summary").click()
            page.locator("#brand").fill("Example Studio")
            page.locator("#accent").select_option("ocean")
            page.locator("#update").fill("<b>Ready</b>")
            expect(page.locator("#name")).to_have_text("Example Studio")
            expect(page.locator("#note")).to_have_text("<b>Ready</b>")
            page.locator("#logo").set_input_files({
                "name": "sample.png", "mimeType": "image/png", "buffer": page.screenshot()
            })
            expect(page.locator("#mark")).to_be_visible()
            page.emulate_media(media="print")
            expect(page.locator("details")).to_be_hidden()
            expect(page.locator("main")).to_be_visible()
            page.emulate_media(media="screen")
            page.get_by_text("Reset preview").click()
            expect(page.locator("#mark")).to_be_hidden()
            expect(page.locator("#name")).to_have_text("Alpha")
            for width in (320, 390, 768, 1024, 1440):
                page.set_viewport_size({"width": width, "height": 740})
                page.goto(origin + "/notifications/projects/1/brief")
                page.locator("summary").click()
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.emulate_media(color_scheme="dark" if width in (320, 768) else "light")
                for path in ("/tasks?date=all", "/projects/1", "/orgs/alpha", "/orgs/alpha/weekly?project=1",
                             "/notifications/", "/notifications/projects/1/activity"):
                    assert page.goto(origin + path).status == 200
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (width, path)
                    if width == 390:
                        page.screenshot(path=str(tmp_path / (path.split("/")[1].split("?")[0]+".png")))
                    if width <= 960:
                        menu = page.locator(".mobile-menu-btn")
                        menu.click(timeout=4000)
                        expect(page.locator(".drawer-close")).to_be_focused()
                        expect(menu).to_have_attribute("aria-expanded", "true")
                        page.keyboard.press("Escape")
                        expect(menu).to_be_focused()
                        expect(menu).to_have_attribute("aria-expanded", "false")
                        if path.startswith("/projects"):
                            assert page.locator(".lane-links a").first.evaluate(
                                "el => parseFloat(getComputedStyle(el).fontSize) >= 12"
                            )
                            page.locator('.lane-links a[href="#done"]').click(timeout=4000)
                            expect(page.locator("#done")).to_be_in_viewport()
                    if path.startswith("/tasks"):
                        expect(page.locator(".task-filter-row select")).to_be_visible()
                        expect(page.locator(".quick-task-form input[type=date]")).to_be_visible()
                        if assets:
                            page.locator(".task-copy").filter(has_text=title).click(timeout=4000)
                            expect(page.locator(".task-edit-panel input[name=title]")).to_have_value(title)
                            page.keyboard.press("Escape")
            if assets:
                page.goto(origin + "/tasks?date=all")
                page.locator(".task-copy").filter(has_text=title).click()
                page.locator(".task-edit-panel input[name=title]").fill("Approve launch")
                page.get_by_role("button", name="Save changes", exact=True).click()
                page.goto(origin + "/tasks?date=all")
                expect(page.locator(".task-title").filter(has_text="Approve launch")).to_be_visible()
            page.goto(origin + "/tasks?date=all&q=missing")
            expect(page.get_by_text("Clear filters")).to_be_visible()
            page.set_viewport_size({"width": 390, "height": 820})
            page.goto(origin + "/orgs/alpha")
            page.locator(".team-invite summary").click()
            page.get_by_role("button", name="Replace invite code").click()
            expect(page.locator("#confirmOk")).to_have_text("Replace code")
            page.locator("#confirmOk").click()
            expect(page.locator(".invite-chip-code")).not_to_have_text("ALPHA")
            page.goto(origin + "/auth/profile#change-email")
            form = page.locator("#change-email")
            form.locator("[name=address]").fill("updated@example.invalid")
            form.locator("[name=password]").fill("Passw0rd")
            form.locator("[value=send]").click()
            expect(form.locator("[name=code]")).to_be_visible()
            code = re.search(r"[0-9]{8}", mail.call_args.args[2]).group()
            form.locator("[name=code]").fill(code)
            form.locator("[value=confirm]").click()
            expect(page.locator("#profile_email")).to_have_value("updated@example.invalid")
            browser.close()
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
        with app.app_context():
            db.engine.dispose()
