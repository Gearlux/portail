"""The page's theme: automatic, light or dark, chosen by the switch and kept in the browser per app.

A page loads ``portail/theme.js`` in its head with ``data-app``; the theme in force is ``<html data-theme>``. A page in a
frame of a same-origin page that has a theme follows THAT page's theme and hides its own switch. The script lives in the
page, so it is proven in a real one: a demo page with a switch, and a host page framing it.
"""

import threading
from typing import Any, Iterator

import pytest
from flask import Flask

from portail.serving import Server
from portail.web import mount_shell
from tests.browsers import chromium_page

from tests.demo_cli import DEMO_SPEC, DemoWorkspace

SWITCH = """<span class="portail-theme"><button type="button" data-theme="auto">auto</button>\
<button type="button" data-theme="light">light</button><button type="button" data-theme="dark">dark</button></span>"""


def _page(app: str, body: str = "", shell: bool = True) -> str:
    """A page of ``app`` with the switch; ``shell``: the page starts portail's shell (a page in a frame, or one the
    test goes to after the first, needs none)."""
    start = '<script src="portail/shell.js"></script><script>Portail.start({ buttons: "#top" });</script>'
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>theme</title>
<link rel="stylesheet" href="portail/shell.css">
<style>:root {{ --bg: #111111; }} :root[data-theme="light"] {{ --bg: #fafafa; }} body {{ background: var(--bg); }}</style>
<script src="portail/theme.js" data-app="{app}"></script></head>
<body><header id="top">{SWITCH}</header>{body}
{start if shell else ""}
</body></html>
"""


@pytest.fixture(scope="module")
def address() -> Iterator[str]:
    from werkzeug.serving import make_server

    app = Flask("theme", static_folder=None)

    @app.get("/")
    def index() -> str:
        return _page("demo")

    @app.get("/other/")
    def other() -> str:
        return _page("other", shell=False)

    @app.get("/host")  # no slash: its relative addresses are the root's, where the shell answers
    def host() -> str:
        return _page("host", '<iframe id="framed" src="framed/"></iframe>')

    @app.get("/framed/")
    def framed() -> str:
        return _page("demo", shell=False)

    @app.get("/framed/portail/<path:name>")
    @app.get("/other/portail/<path:name>")
    def nested_shell(name: str) -> Any:
        from flask import send_from_directory

        from portail.web import STATIC

        return send_from_directory(str(STATIC), name)

    server = Server(DEMO_SPEC, DemoWorkspace())
    mount_shell(app, server)
    socket_server = make_server("127.0.0.1", 0, app, threaded=True)
    thread = threading.Thread(target=socket_server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{socket_server.server_port}/"
    finally:
        socket_server.shutdown()
        thread.join()


def _theme(page: Any) -> str:
    return str(page.evaluate("() => document.documentElement.dataset.theme"))


def _lit(page: Any) -> str:
    return str(page.locator(".portail-theme button.lit").get_attribute("data-theme"))


def _background(page: Any) -> str:
    return str(page.evaluate("() => getComputedStyle(document.body).backgroundColor"))


class TestTheChoice:
    def test_the_theme_is_automatic_at_first_and_follows_the_browser(self, address: str) -> None:
        with chromium_page(address) as page:
            assert _lit(page) == "auto"
            page.emulate_media(color_scheme="dark")
            page.wait_for_function("() => document.documentElement.dataset.theme === 'dark'", timeout=5000)
            page.emulate_media(color_scheme="light")
            page.wait_for_function("() => document.documentElement.dataset.theme === 'light'", timeout=5000)

    def test_a_theme_chosen_holds_against_the_browser_and_over_a_reload(self, address: str) -> None:
        with chromium_page(address) as page:
            page.emulate_media(color_scheme="light")
            page.locator('.portail-theme [data-theme="dark"]').click()
            assert (_lit(page), _theme(page), _background(page)) == ("dark", "dark", "rgb(17, 17, 17)")
            page.reload()
            page.wait_for_function("() => !!document.querySelector('.portail-theme button.lit')")
            assert (_lit(page), _theme(page)) == ("dark", "dark")
            page.locator('.portail-theme [data-theme="light"]').click()
            assert (_theme(page), _background(page)) == ("light", "rgb(250, 250, 250)")
            assert page.evaluate("() => getComputedStyle(document.documentElement).colorScheme") == "light"
            page.locator('.portail-theme [data-theme="auto"]').click()
            assert (_lit(page), _theme(page)) == ("auto", "light")

    def test_the_choice_is_the_apps_own(self, address: str) -> None:
        with chromium_page(address) as page:
            page.emulate_media(color_scheme="light")
            page.locator('.portail-theme [data-theme="dark"]').click()
            page.goto(address + "other/")
            page.wait_for_function("() => !!document.querySelector('.portail-theme button.lit')")
            assert (_lit(page), _theme(page)) == ("auto", "light")


class TestAPageInAHostsFrame:
    def test_it_follows_the_hosts_theme_and_hides_its_own_switch(self, address: str) -> None:
        with chromium_page(address + "host") as page:
            page.emulate_media(color_scheme="light")
            page.locator('.portail-theme [data-theme="dark"]').click()  # the host's switch
            framed = page.frame_locator("#framed")
            page.wait_for_function(
                "() => { const d = document.getElementById('framed').contentDocument;"
                " return d && d.documentElement.dataset.theme === 'dark'; }",
                timeout=5000,
            )
            assert framed.locator(".portail-theme").is_hidden()
            page.locator('.portail-theme [data-theme="light"]').click()
            page.wait_for_function(
                "() => document.getElementById('framed').contentDocument.documentElement.dataset.theme === 'light'",
                timeout=5000,
            )

    def test_the_same_page_on_its_own_keeps_its_own_choice(self, address: str) -> None:
        with chromium_page(address + "host") as page:
            page.emulate_media(color_scheme="light")
            page.locator('.portail-theme [data-theme="dark"]').click()
            page.goto(address + "framed/")
            page.wait_for_function("() => !!document.querySelector('.portail-theme button.lit')")
            assert (_lit(page), _theme(page)) == ("auto", "light")
            assert page.locator(".portail-theme").is_visible()
