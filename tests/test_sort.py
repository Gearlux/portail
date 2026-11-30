"""A list's sort as one control: an entry per key, and ↓ ↑ random beside it.

A page hands ``Portail.sort(element, {keys, sort, apply})`` its keys and its own sort, written ``[-]<key>`` or
``?<seed>``. The control lives in the page's JavaScript, so it is proven on a real page: the fake page below keeps its
sort in ``window.state`` and records every sort the control applies.
"""

import threading
from typing import Any, Iterator, List

import pytest
from flask import Flask

from portail.serving import Server
from portail.web import mount_shell
from tests.browsers import chromium_page
from tests.demo_cli import DEMO_SPEC, DemoWorkspace

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>sort</title>
<link rel="stylesheet" href="portail/shell.css"></head>
<body><header id="top"></header><span id="sort"></span>
<script src="portail/shell.js"></script>
<script src="portail/sort.js"></script>
<script>
  window.reset = (keys, sort) => {
    window.state = { keys, sort, applied: [] };
    window.control = Portail.sort(document.getElementById("sort"), {
      keys: () => window.state.keys,
      sort: () => window.state.sort,
      apply: (text) => { window.state.applied.push(text); window.state.sort = text; },
    });
  };
  Portail.start({ buttons: "#top" });
</script>
</body></html>
"""

KEYS = [{"key": "", "label": "dataset order"}, {"key": "od.score", "label": "od score"}, {"key": "snr", "label": "snr"}]


@pytest.fixture(scope="module")
def address() -> Iterator[str]:
    from werkzeug.serving import make_server

    app = Flask("sort", static_folder=None)

    @app.get("/")
    def index() -> str:
        return PAGE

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


@pytest.fixture(scope="module")
def browser_page(address: str) -> Iterator[Any]:
    with chromium_page(address) as opened:
        opened.wait_for_function("() => window.Portail && Portail.sort")
        yield opened


def _opened(page: Any, sort: str, keys: Any = None) -> Any:
    page.evaluate("([keys, sort]) => reset(keys, sort)", [KEYS if keys is None else keys, sort])
    return page


@pytest.fixture
def page(browser_page: Any) -> Any:
    return _opened(browser_page, "")


def _entries(page: Any) -> List[List[str]]:
    entries: List[List[str]] = page.evaluate(
        "[...document.querySelectorAll('#sort option')].map((o) => [o.value, o.text])"
    )
    return entries


def _shown(page: Any) -> Any:
    """The key the list shows, whether it can be picked, and the order lit."""
    return page.evaluate(
        "() => { const s = document.querySelector('#sort select');"
        " const lit = [...document.querySelectorAll('#sort .portail-sort-order.lit')].map((b) => b.dataset.order);"
        " return [s.value, !s.disabled, lit]; }"
    )


def _press(page: Any, order: str) -> None:
    page.click(f"#sort .portail-sort-order[data-order='{order}']")


class TestOneEntryPerKey:
    def test_each_key_is_one_entry_in_its_order_with_the_three_orders_beside_it(self, page: Any) -> None:
        assert _entries(page) == [["", "dataset order"], ["od.score", "od score"], ["snr", "snr"]]
        assert page.evaluate(
            "[...document.querySelectorAll('#sort .portail-sort-order')].map((b) => b.textContent)"
        ) == [
            "↓",
            "↑",
            "random",
        ]

    def test_the_control_shows_the_sort_applied(self, browser_page: Any) -> None:
        assert _shown(_opened(browser_page, "")) == ["", True, ["up"]]
        assert _shown(_opened(browser_page, "-")) == ["", True, ["down"]]
        assert _shown(_opened(browser_page, "-od.score")) == ["od.score", True, ["down"]]
        assert _shown(_opened(browser_page, "snr")) == ["snr", True, ["up"]]

    def test_a_sort_by_a_key_not_offered_yet_gets_an_entry_of_its_own(self, browser_page: Any) -> None:
        page = _opened(browser_page, "-other.score")
        assert _entries(page)[-1] == ["other.score", "other.score"]
        assert _shown(page) == ["other.score", True, ["down"]]


class TestPickingAKeyAndAnOrder:
    def test_picking_a_key_keeps_the_direction_lit(self, browser_page: Any) -> None:
        page = _opened(browser_page, "-")
        page.select_option("#sort select", "od.score")
        page.evaluate("() => { window.state.sort = '' ; window.control.draw(); }")
        page.select_option("#sort select", "snr")
        assert page.evaluate("window.state.applied") == ["-od.score", "snr"]

    def test_down_and_up_sort_by_the_key_shown(self, browser_page: Any) -> None:
        page = _opened(browser_page, "od.score")
        _press(page, "down")
        _press(page, "up")
        assert page.evaluate("window.state.applied") == ["-od.score", "od.score"]
        assert _shown(page) == ["od.score", True, ["up"]]

    def test_the_order_lit_already_applies_nothing(self, page: Any) -> None:
        _press(page, "up")
        assert page.evaluate("window.state.applied") == []


class TestARandomOrder:
    def test_random_applies_a_seed_greys_the_keys_and_keeps_the_key_shown(self, browser_page: Any) -> None:
        page = _opened(browser_page, "-od.score")
        _press(page, "random")
        (applied,) = page.evaluate("window.state.applied")
        assert applied.startswith("?") and applied[1:].isdigit()
        assert _shown(page) == ["od.score", False, ["random"]]

    def test_random_again_is_another_order(self, page: Any) -> None:
        _press(page, "random")
        _press(page, "random")
        first, second = page.evaluate("window.state.applied")
        assert first != second and second.startswith("?")

    def test_down_or_up_leave_the_random_order_for_the_key_shown(self, browser_page: Any) -> None:
        page = _opened(browser_page, "snr")
        _press(page, "random")
        _press(page, "down")
        assert page.evaluate("window.state.applied")[-1] == "-snr"
        assert _shown(page) == ["snr", True, ["down"]]

    def test_a_random_sort_the_page_came_back_with_shows_the_first_key(self, browser_page: Any) -> None:
        page = _opened(browser_page, "?4821")
        assert _shown(page) == ["", False, ["random"]]
        _press(page, "up")
        assert page.evaluate("window.state.applied") == [""]


class TestTheSpelling:
    def test_a_sort_is_read_and_written_in_one_spelling(self, page: Any) -> None:
        read = page.evaluate("['', '-', 'snr', '-od.score', '?4821'].map((t) => Portail.sortOf(t))")
        assert read == [
            {"key": "", "order": "up", "seed": None},
            {"key": "", "order": "down", "seed": None},
            {"key": "snr", "order": "up", "seed": None},
            {"key": "od.score", "order": "down", "seed": None},
            {"key": None, "order": "random", "seed": "4821"},
        ]
        assert page.evaluate("(sorts) => sorts.map((s) => Portail.sortText(s))", read) == [
            "",
            "-",
            "snr",
            "-od.score",
            "?4821",
        ]

    def test_a_control_made_again_on_the_same_element_applies_each_press_once(self, page: Any) -> None:
        _opened(page, "")
        _press(page, "down")
        assert page.evaluate("window.state.applied") == ["-"]
