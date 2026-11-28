"""A table's columns are resized by their headers, and a long value is cut at the end a click on its ellipsis picks.

A page hands ``Portail.columns(table, {key, saved, save, cut})`` its table and writes each cell that may be cut with
``Portail.cutText``. The behaviour lives in the page's JavaScript, so it is proven by driving a real page.
"""

import threading
from typing import Any, Dict, Iterator, Optional

import pytest
from flask import Flask

from portail.serving import Server
from portail.web import mount_shell
from tests.browsers import chromium_page
from tests.demo_cli import DEMO_SPEC, DemoWorkspace

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>columns</title>
<link rel="stylesheet" href="portail/shell.css">
<style>
  body { margin: 0; font: 13px sans-serif; }
  #wrap { width: 600px; }
  #rows { border-collapse: collapse; width: 100%; }  /* an id: stronger than any rule without one */
  th { position: sticky; top: 0; text-align: left; padding: 3px 6px; white-space: nowrap; }
  #rows td { padding: 2px 6px; white-space: nowrap; max-width: 12em; overflow: hidden; }
</style></head>
<body>
<header id="top"></header>
<div id="wrap"><table id="rows"><thead></thead><tbody></tbody></table></div>
<script src="portail/shell.js"></script>
<script src="portail/columns.js"></script>
<script>
  window.saved = []; window.sorted = []; window.opened = [];
  const long = "capture_".repeat(30) + "END";
  window.head = () => {
    document.querySelector("thead").innerHTML =
      `<tr><th></th><th data-column="name">name</th><th data-column="label">label</th></tr>`;
  };
  window.row = (i) => document.querySelector("tbody").insertAdjacentHTML("beforeend",
    `<tr><td>#${i}</td><td>${Portail.cutText(long + i)}</td><td>${Portail.cutText("ab")}</td></tr>`);
  window.make = (saved) => {
    head(); row(1); row(2);
    const inner = `<table><tbody><tr><td>x</td><td>${Portail.cutText(long)}</td></tr></tbody></table>`;
    const wide = `<tr class="wide"><td colspan="3">${inner}</td></tr>`;
    document.querySelector("tbody").insertAdjacentHTML("beforeend", wide);
    document.querySelector("thead").onclick = (e) => sorted.push(e.target.dataset.column);
    document.querySelector("tbody").onclick = (e) => opened.push(e.target.closest("tr").rowIndex);
    window.columns = Portail.columns(document.getElementById("rows"), {
      saved, save: (state) => window.saved.push(state), cut: (c) => (c === "name" ? "left" : "right"),
    });
  };
  Portail.start({ buttons: "#top" });
</script>
</body></html>
"""

_CELL = "#rows > tbody > tr:nth-child(%d) > td:nth-child(2)"


@pytest.fixture(scope="module")
def address() -> Iterator[str]:
    from werkzeug.serving import make_server

    app = Flask("columns", static_folder=None)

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


def _made(page: Any, saved: Optional[Dict[str, Any]] = None) -> Any:
    page.evaluate("(saved) => make(saved)", saved)
    return page


@pytest.fixture
def page(address: str) -> Iterator[Any]:
    with chromium_page(address) as opened:
        yield _made(opened)


def _width(page: Any, selector: str) -> float:
    return float(page.eval_on_selector(selector, "(e) => e.getBoundingClientRect().width"))


def _cut(page: Any, selector: str) -> str:
    return str(page.eval_on_selector(f"{selector} .portail-cut", "(e) => getComputedStyle(e).direction"))


def _drag(page: Any, column: str, by: float) -> None:
    box = page.locator(f"th[data-column='{column}'] .portail-grip").bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] / 2 + by, box["y"] + box["height"] / 2, steps=4)
    page.mouse.up()


def _click_edge(page: Any, selector: str, edge: str) -> None:
    box = page.locator(f"{selector} .portail-cut").bounding_box()
    page.mouse.click(box["x"] + 4 if edge == "left" else box["x"] + box["width"] - 4, box["y"] + box["height"] / 2)


class TestResizing:
    def test_a_drag_narrows_the_column_and_is_kept_once(self, page: Any) -> None:
        before = _width(page, "th[data-column='name']")
        _drag(page, "name", -60)
        after = _width(page, "th[data-column='name']")
        assert after == pytest.approx(before - 60, abs=1.5)
        assert _width(page, _CELL % 1) == pytest.approx(after, abs=1)
        assert page.evaluate("saved.length") == 1
        assert page.evaluate("saved[0].widths.name") == pytest.approx(after, abs=1)

    def test_a_drag_widens_past_the_pages_own_limit(self, page: Any) -> None:
        before = _width(page, "th[data-column='name']")
        _drag(page, "name", 200)
        assert _width(page, _CELL % 1) == pytest.approx(before + 200, abs=1.5)

    def test_no_drag_makes_a_column_narrower_than_the_floor(self, page: Any) -> None:
        _drag(page, "name", -600)
        assert _width(page, "th[data-column='name']") == pytest.approx(32, abs=1)

    def test_a_press_on_a_grip_is_not_the_headers_click(self, page: Any) -> None:
        _drag(page, "name", -20)
        page.locator("th[data-column='name'] .portail-grip").click()
        assert page.evaluate("sorted") == []

    def test_a_double_click_gives_the_column_its_own_width_back(self, page: Any) -> None:
        before = _width(page, "th[data-column='name']")
        _drag(page, "name", -60)
        page.locator("th[data-column='name'] .portail-grip").dblclick()
        assert _width(page, "th[data-column='name']") == pytest.approx(before, abs=1)
        assert page.evaluate("columns.state().widths") == {}

    def test_a_column_without_a_name_has_no_grip(self, page: Any) -> None:
        assert page.evaluate("document.querySelectorAll('.portail-grip').length") == 2

    def test_a_header_drawn_again_and_a_row_added_later_keep_the_width(self, page: Any) -> None:
        _drag(page, "name", -60)
        width = _width(page, "th[data-column='name']")
        page.evaluate("() => { head(); columns.refresh(); row(3); }")
        assert _width(page, "th[data-column='name']") == pytest.approx(width, abs=1)
        assert _width(page, _CELL % 4) == pytest.approx(width, abs=1)
        assert page.evaluate("document.querySelectorAll('.portail-grip').length") == 2

    def test_what_was_kept_is_drawn_and_nonsense_is_ignored(self, address: str) -> None:
        saved = {"widths": {"name": 90, "label": "wide"}, "cuts": {"name": "right", "label": "up"}}
        with chromium_page(address) as opened:
            _made(opened, saved)
            assert _width(opened, "th[data-column='name']") == pytest.approx(90, abs=1)
            assert _cut(opened, _CELL % 1) == "ltr"
            assert opened.evaluate("columns.state()") == {"widths": {"name": 90}, "cuts": {"name": "right"}}
            assert opened.evaluate("saved") == []


class TestTheCut:
    def test_a_column_is_cut_where_the_page_says_and_the_end_shows(self, page: Any) -> None:
        assert _cut(page, _CELL % 1) == "rtl"
        assert page.eval_on_selector(
            f"{_CELL % 1} .portail-cut",
            "(e) => e.scrollWidth > e.clientWidth && "
            "e.firstElementChild.getBoundingClientRect().right <= e.getBoundingClientRect().right + 1",
        )

    def test_a_click_on_the_ellipsis_moves_the_whole_column_and_back(self, page: Any) -> None:
        _click_edge(page, _CELL % 1, "left")
        assert [_cut(page, _CELL % 1), _cut(page, _CELL % 2)] == ["ltr", "ltr"]
        _click_edge(page, _CELL % 1, "right")
        assert [_cut(page, _CELL % 1), _cut(page, _CELL % 2)] == ["rtl", "rtl"]
        assert page.evaluate("saved.map((s) => s.cuts.name)") == ["right", "left"]
        assert page.evaluate("opened") == []

    def test_a_click_elsewhere_on_a_cut_value_is_the_rows(self, page: Any) -> None:
        page.locator(f"{_CELL % 1} .portail-cut").click()
        assert page.evaluate("opened") == [1] and _cut(page, _CELL % 1) == "rtl"

    def test_a_click_on_the_edge_of_a_value_that_fits_is_the_rows(self, page: Any) -> None:
        _click_edge(page, "#rows > tbody > tr:nth-child(1) > td:nth-child(3)", "right")
        assert page.evaluate("opened") == [1] and page.evaluate("saved") == []


class TestWhatTheRulesReach:
    def test_a_spanning_cell_and_a_nested_table_keep_their_own(self, page: Any) -> None:
        _drag(page, "name", -60)
        width = _width(page, "th[data-column='name']")
        nested = "tr.wide table td:nth-child(2)"
        assert _width(page, nested) != pytest.approx(width, abs=1)
        assert _cut(page, nested) == "ltr"
        assert _width(page, "tr.wide > td") > width


class TestAListThatIsNoTable:
    """A page's own list writes its values with ``cutText`` and asks ``onCutEnd`` where a click lands."""

    _ASK = """([side, from]) => {
      const box = document.querySelector("#plain .name");
      const at = box.getBoundingClientRect();
      return Portail.onCutEnd(box, from < 0 ? at.right + from : at.left + from, side); }"""

    def _listed(self, page: Any, text: str) -> None:
        page.evaluate(
            """(text) => document.body.insertAdjacentHTML("beforeend",
                 `<div id="plain" style="width:120px">${Portail.cutText(text, "name")}</div>`)""",
            text,
        )

    def test_only_the_cut_end_of_a_cut_value_is_its_ellipsis(self, page: Any) -> None:
        self._listed(page, "capture_" * 20)
        asked = [["left", 4], ["left", 60], ["left", -4], ["right", -4], ["right", 4]]
        assert [page.evaluate(self._ASK, one) for one in asked] == [True, False, False, True, False]

    def test_a_value_that_fits_has_none(self, page: Any) -> None:
        self._listed(page, "ab")
        assert page.evaluate(self._ASK, ["left", 4]) is False
