from test_access import Tests, settings, server, threading
import httpx
from unittest.mock import patch
from playwright.sync_api import sync_playwright


class Browser(Tests):
    def test_mobile(self):
        configure = self.enterContext(patch.object(settings.startup, "configure"))
        http, url = settings.panel(42, self.chats, mobile=True)
        threading.Thread(target=http.serve_forever, daemon=True).start()
        self.addCleanup(http.server_close)
        self.addCleanup(http.shutdown)
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width":360, "height":700})
            page.set_default_timeout(4000)
            page.goto(url)
            page.get_by_text("mobile-run", exact=False).wait_for()
            page.locator("#chat-1").check()
            page.locator("#dot-1").check()
            page.locator("#save").click()
            page.get_by_text("Сохранено", exact=False).wait_for()
            assert settings.dot_events.allowed()[1] == {"1"}
            assert page.evaluate("document.body.scrollWidth <= innerWidth")
            configure.assert_not_called()
            browser.close()

    def test_browser(self):
        configure=self.enterContext(patch.object(settings.startup,"configure"))
        self.chats["42"] = dict(title="Избранное",kind="Личный")
        http, url = settings.panel(42, self.chats)
        threading.Thread(target=http.serve_forever, daemon=True).start()
        self.addCleanup(http.server_close)
        self.addCleanup(http.shutdown)
        base, token = url.split("/#")
        headers = {"Origin":base,"Authorization":"Bearer "+token}
        with httpx.Client(trust_env=False) as client:
            assert client.post(base+"/state").status_code == 403
            assert client.post(base+"/save", headers=headers,json={"ids":["3"],"revision":0}).status_code == 400
            assert client.post(base+"/state", headers={**headers,"Origin":"http://evil.test"}).status_code == 403
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width":850,"height":780})
            page.set_default_timeout(4000)
            page.goto(url)
            assert page.locator("#auto").is_checked()
            assert "Избранное" in page.locator("#rows article").first.inner_text()
            for query in ("избранное","Saved Messages"):
                page.locator("#search").fill(query)
                assert page.locator("#rows article").count() == 1
                assert not page.locator("#chat-42").is_checked()
            page.locator("#search").fill("")
            assert page.locator("#dot-1").is_disabled()
            page.locator("#chat-1").check()
            page.locator("#dot-1").check()
            page.on("dialog", lambda dialog: dialog.accept())
            page.locator("#save").click()
            page.get_by_text("Сохранено",exact=False).wait_for()
            assert [x["chat_id"] for x in server.list_chats()] == ["1"]
            assert settings.dot_events.allowed()[1] == {"1"}
            configure.assert_called_once_with(True)
            page.screenshot(path="work/panel.png", full_page=True)
            page.set_viewport_size({"width":360,"height":700})
            assert page.evaluate("document.body.scrollWidth <= innerWidth")
            page.locator("#search").fill("банк")
            assert page.locator("#rows article").count() == 1
            page.locator("#shared").click()
            assert page.locator("#rows article").count() == 0
            page.locator("#clear").click()
            page.locator("#save").click()
            page.get_by_text("Сохранено",exact=False).wait_for()
            assert server.list_chats() == []
            configure.assert_called_with(False)
            assert not settings.dot_events.allowed()[1]
            browser.close()


if __name__ == "__main__":
    import unittest
    unittest.main(defaultTest=["Browser.test_browser", "Browser.test_mobile"])
