"""Exercise the visitor experience against the isolated test application."""
import os
from pathlib import Path
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server


def test_landing_browser(app, tmp_path):
    server = make_server('127.0.0.1', 0, app)
    origin = f'http://127.0.0.1:{server.server_port}'
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as runner:
            browser = runner.chromium.launch(**({'channel': 'msedge'} if os.name == 'nt' else {}))
            page = browser.new_page()
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.route('**/*', lambda route: route.continue_()
                       if route.request.url.startswith(origin + '/') else route.abort())
            requests = []
            page.on('request', lambda req: requests.append(req.url))
            for width, name in [(1440, 'desktop'), (375, 'mobile'), (320, 'compact')]:
                page.set_viewport_size({'width': width, 'height': 930})
                page.goto(origin + '/')
                expect(page.locator('output')).to_have_text('2 of 6 completed')
                page.screenshot(path=Path(os.getenv('HIVEFLOW_PREVIEWS', tmp_path)) / (name + '.png'))
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                page.get_by_text('Try live demo').click()
                requests.clear()
                page.locator('#lanes button').first.click()
                for action, count in [('Finish', 3), ('Reopen', 2)]:
                    page.get_by_role('button', name=action).filter(
                        has_text=action).first.click()
                    expect(page.locator('output')).to_have_text(f'{count} of 6 completed')
                page.locator('#notes').click()
                page.locator('#convert').click()
                expect(page.locator('output')).to_have_text('2 of 8 completed')
                page.locator('#notes').click()
                expect(page.locator('#convert')).to_be_disabled()
                page.locator('#add').click()
                page.locator('#title').fill('<b>Sample</b>')
                page.locator('#title').press('Enter')
                expect(page.locator('h4').first).to_have_text('<b>Sample</b>')
                page.locator('#reset').click()
                expect(page.locator('output')).to_have_text('2 of 6 completed')
                # Edge can request the favicon again after fragment navigation.
                assert all(url == origin + '/static/img/hiveflow-mark.svg' for url in requests)
            page.goto(origin + '/demo')
            expect(page.locator('#lanes h4')).to_have_count(6)
            for name, task in [('Client onboarding', 'Share the brief'),
                               ('Product release', 'Verify final build')]:
                page.select_option('#sample', label=name)
                expect(page.locator('output')).to_have_text('2 of 6 completed')
                page.locator('#notes').click()
                page.locator('#convert').click()
                expect(page.locator('h4').first).to_have_text(task)
                page.locator('#lanes button').first.click()
                page.locator('#lanes section').nth(1).locator('button').first.click()
                expect(page.locator('output')).to_have_text('3 of 8 completed')
            for width in (320, 1440):
                page.set_viewport_size({'width': width, 'height': 950})
                for path in ('guide', 'pricing', 'contact'):
                    page.goto(origin + '/' + path)
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                    page.screenshot(path=Path(os.getenv('HIVEFLOW_PREVIEWS', tmp_path))
                                    / f'{path}-{width}.png', full_page=True)
                page.locator('#message').fill('   ')
                page.locator('#draft').click()
                assert page.locator('#message').evaluate('el => !el.validity.valid')
            from scripts.export_pitch import render_pitch

            pitch = tmp_path / 'pitch.html'
            pitch.write_text(render_pitch(), encoding='utf-8')
            for offline in (False, True):
                if offline:
                    page.route(pitch.as_uri(), lambda route: route.continue_())
                page.context.set_offline(offline)
                page.goto(pitch.as_uri() if offline else origin + '/examples')
                for width in (320, 820, 1440):
                    page.set_viewport_size({'width': width, 'height': 940})
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                if offline:
                    page.screenshot(path=Path(os.getenv('HIVEFLOW_PREVIEWS', tmp_path))
                                    / 'pitch.png')
                for index, task in enumerate(('Share the brief', 'Check mobile layout',
                                              'Verify final build')):
                    page.locator('[data-scenario]').nth(index).click()
                    expect(page.locator('#convert')).to_be_visible()
                    page.locator('#convert').click()
                    expect(page.locator('h4').first).to_have_text(task)
                    expect(page.locator('output')).to_have_text('2 of 8 completed')
                page.locator('header a[href="#pilot"]').click()
                expect(page.locator('#pilot')).to_be_in_viewport()
            assert not errors
            browser.close()
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
