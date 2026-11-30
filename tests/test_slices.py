"""Slices as a row of chips beside a page's filter: a chip applies its filter, `+ slice` keeps the one applied.

A page hands ``Portail.slices(element, {slices, filter, apply, save, ask})`` its own filter and its own save. The
row lives in the page's JavaScript, so it is proven on a real page: the fake page below keeps its filter and its
slices in ``window.state`` and answers each question the row asks from ``window.answers``.
"""

import threading
from typing import Any, Iterator, List, Optional

import pytest
from flask import Flask

from portail.serving import Server
from portail.web import mount_shell
from tests.browsers import chromium_page
from tests.demo_cli import DEMO_SPEC, DemoWorkspace

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>slices</title>
<link rel="stylesheet" href="portail/shell.css"></head>
<body><header id="top"></header><div id="row"></div>
<script src="portail/shell.js"></script>
<script src="portail/slices.js"></script>
<script>
  window.reset = (slices, filter) => {
    document.querySelectorAll('.portail-toast').forEach((toast) => toast.remove());
    window.state = { slices, filter, applied: [], saved: [], asked: [] };
    window.answers = [];
    window.row = Portail.slices(document.getElementById("row"), {
      slices: () => window.state.slices,
      filter: () => window.state.filter,
      apply: (text) => { window.state.applied.push(text); window.state.filter = text; },
      save: async (slices) => {
        if (Object.keys(slices).includes("refused")) throw new Error("the slice 'refused': no value after =");
        window.state.saved.push(slices);
        window.state.slices = slices;
      },
      ask: async (question, suggested) => {
        window.state.asked.push([question, suggested]);
        return window.answers.shift();
      },
    });
  };
  Portail.start({ buttons: "#top" });
</script>
</body></html>
"""

SLICES = {"val": "split = val", "cats": "class = cat"}


@pytest.fixture(scope="module")
def address() -> Iterator[str]:
    from werkzeug.serving import make_server

    app = Flask("slices", static_folder=None)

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
        opened.wait_for_function("() => window.Portail && Portail.slices")
        yield opened


@pytest.fixture
def page(browser_page: Any) -> Any:
    browser_page.evaluate("([slices, filter]) => reset(slices, filter)", [SLICES, ""])
    return browser_page


def _chips(page: Any) -> List[List[Any]]:
    """Each chip's name, whether it is lit, and its title (the filter it applies)."""
    chips: List[List[Any]] = page.evaluate(
        "[...document.querySelectorAll('#row .portail-slice')]"
        ".map((b) => [b.textContent, b.classList.contains('lit'), b.title])"
    )
    return chips


def _answer(page: Any, *answers: Optional[str]) -> None:
    page.evaluate("(given) => { window.answers = given; }", list(answers))


class TestAChipAppliesItsSlice:
    def test_each_slice_is_a_chip_in_its_order_titled_by_its_filter(self, page: Any) -> None:
        assert _chips(page) == [["val", False, "split = val"], ["cats", False, "class = cat"]]

    def test_a_click_applies_the_slice_and_lights_its_chip(self, page: Any) -> None:
        page.click("#row .portail-slice[data-slice='cats']")
        assert page.evaluate("window.state.applied") == ["class = cat"]
        assert _chips(page) == [["val", False, "split = val"], ["cats", True, "class = cat"]]

    def test_a_click_on_the_lit_chip_clears_the_filter(self, page: Any) -> None:
        page.click("#row .portail-slice[data-slice='val']")
        page.click("#row .portail-slice[data-slice='val']")
        assert page.evaluate("window.state.applied") == ["split = val", ""]
        assert not any(lit for _, lit, _ in _chips(page))

    def test_a_chip_is_lit_while_the_filter_applied_is_its_own_however_it_got_there(self, page: Any) -> None:
        page.evaluate("() => { window.state.filter = '  class = cat '; window.row.draw(); }")
        assert [lit for _, lit, _ in _chips(page)] == [False, True]


class TestAddingASlice:
    def test_the_filter_applied_is_kept_under_the_name_asked_for(self, page: Any) -> None:
        page.evaluate("() => { window.state.filter = 'score > 0.5'; window.row.draw(); }")
        _answer(page, " sure ")
        page.click("#row .portail-slice-add")
        page.wait_for_function("() => window.state.saved.length === 1")
        assert page.evaluate("window.state.saved") == [{**SLICES, "sure": "score > 0.5"}]
        assert _chips(page)[-1] == ["sure", True, "score > 0.5"]

    def test_with_no_filter_applied_there_is_nothing_to_keep(self, page: Any) -> None:
        assert page.evaluate("document.querySelector('#row .portail-slice-add').disabled") is True

    def test_a_question_left_unanswered_or_a_name_taken_keeps_nothing(self, page: Any) -> None:
        page.evaluate("() => { window.state.filter = 'score > 0.5'; window.row.draw(); }")
        _answer(page, None)
        page.click("#row .portail-slice-add")
        _answer(page, "val")
        page.click("#row .portail-slice-add")
        page.wait_for_function("() => window.state.asked.length === 2")
        page.wait_for_selector(".toast-error, .portail-toast", timeout=5000)
        assert page.evaluate("window.state.saved") == []
        assert "a slice named 'val' is there already" in page.inner_text("body")

    def test_a_save_the_app_refuses_is_said_in_its_words_and_changes_no_chip(self, page: Any) -> None:
        page.evaluate("() => { window.state.filter = 'class ='; window.row.draw(); }")
        _answer(page, "refused")
        page.click("#row .portail-slice-add")
        page.wait_for_function("() => document.body.innerText.includes('no value after =')")
        assert [name for name, _, _ in _chips(page)] == ["val", "cats"]


class TestRenamingAndDeleting:
    def test_a_right_click_renames_the_slice_in_its_place(self, page: Any) -> None:
        _answer(page, "validation")
        page.click("#row .portail-slice[data-slice='val']", button="right")
        page.wait_for_function("() => window.state.saved.length === 1")
        assert page.evaluate("window.state.asked") == [["rename the slice 'val' — an empty name deletes it", "val"]]
        assert page.evaluate("Object.entries(window.state.saved[0])") == [
            ["validation", "split = val"],
            ["cats", "class = cat"],
        ]

    def test_an_empty_name_deletes_it_and_no_answer_keeps_it(self, page: Any) -> None:
        _answer(page, None)
        page.click("#row .portail-slice[data-slice='val']", button="right")
        _answer(page, "")
        page.click("#row .portail-slice[data-slice='cats']", button="right")
        page.wait_for_function("() => window.state.saved.length === 1")
        assert page.evaluate("window.state.saved") == [{"val": "split = val"}]
        assert [name for name, _, _ in _chips(page)] == ["val"]

    def test_a_name_another_slice_has_is_refused(self, page: Any) -> None:
        _answer(page, "cats")
        page.click("#row .portail-slice[data-slice='val']", button="right")
        page.wait_for_function("() => document.body.innerText.includes(\"a slice named 'cats' is there already\")")
        assert page.evaluate("window.state.saved") == []
