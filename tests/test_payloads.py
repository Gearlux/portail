"""A payload is drawn by the word it carries: a table, lines over one axis, or named points.

A page hands ``Portail.drawPayload(answer, {colour})`` the JSON form a server answered. The drawing lives in the
page's JavaScript, so it is proven on a real page: each known payload below is drawn and what it drew is read back.
"""

import threading
from typing import Any, Dict, Iterator

import pytest
from flask import Flask

from portail.serving import Server
from portail.web import mount_shell
from tests.browsers import chromium_page
from tests.demo_cli import DEMO_SPEC, DemoWorkspace

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>payloads</title>
<link rel="stylesheet" href="portail/shell.css"></head>
<body><header id="top"></header><div id="out" style="width: 480px"></div>
<script src="portail/shell.js"></script>
<script src="portail/payloads.js"></script>
<script>
  window.draw = (p, options) => { document.getElementById("out").innerHTML = Portail.drawPayload(p, options); };
  Portail.start({ buttons: "#top" });
</script>
</body></html>
"""

COLUMNS = {
    "payload": "table",
    "matrix": None,
    "columns": [{"name": "class", "values": ["cat", "dog"]}, {"name": "records", "values": [3, None]}],
}
MATRIX = {
    "payload": "table",
    "columns": [],
    "matrix": {
        "rows": {"title": "truth", "labels": ["cat", "dog"]},
        "columns": {"title": "found", "labels": ["cat", "dog"]},
        "values": [[5, 1], [0.25, 4]],
    },
}
BINS = {
    "payload": "series",
    "x": {"label": "width", "unit": "px", "values": [0, 10, 20], "step": 10},
    "lines": [{"name": "boxes", "values": [2, 8, 4]}],
}
# Falling x and a gap: still lines, never points; the gap breaks the line in two.
LINES = {
    "payload": "series",
    "x": {"label": "frequency", "unit": "Hz", "values": [40, 30, 20, 10], "step": None},
    "lines": [{"name": "power", "values": [1, 2, None, 4]}, {"name": "floor", "values": [0, 0, 0, 0]}],
}
# Four points on a line: still points, never a line.
POINTS = {
    "payload": "scatter",
    "ids": ["d#a", "d#b", "d#c", "d#d"],
    "x": {"label": "width", "unit": "", "values": [1, 2, 3, None]},
    "y": {"label": "height", "unit": "", "values": [1, 2, 3, 4]},
    "value": {"label": "class", "values": ["cat", "dog", "cat", "dog"]},
}


@pytest.fixture(scope="module")
def address() -> Iterator[str]:
    from werkzeug.serving import make_server

    app = Flask("payloads", static_folder=None)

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
def page(address: str) -> Iterator[Any]:
    with chromium_page(address) as opened:
        yield opened


def _drawn(page: Any, payload: Dict[str, Any], script: str, options: str = "undefined") -> Any:
    page.evaluate(f"(p) => draw(p, {options})", payload)
    return page.evaluate(script)


class TestATable:
    def test_columns_are_a_column_per_name_and_a_row_per_place(self, page: Any) -> None:
        cells = _drawn(page, COLUMNS, "[...document.querySelectorAll('#out tr')].map((r) => r.innerText.split('\\t'))")
        assert cells == [["class", "records"], ["cat", "3"], ["dog", "–"]]

    def test_a_matrix_names_its_rows_and_columns(self, page: Any) -> None:
        cells = _drawn(page, MATRIX, "[...document.querySelectorAll('#out tr')].map((r) => r.innerText.split('\\t'))")
        assert cells == [["truth", "cat", "dog"], ["cat", "5", "1"], ["dog", "0.2500", "4"]]


class TestASeries:
    def test_one_line_of_bins_is_a_bar_per_bin_as_tall_as_its_share_of_the_highest(self, page: Any) -> None:
        heights = _drawn(
            page,
            BINS,
            "[...document.querySelectorAll('#out .portail-payload-bars > span')]" ".map((s) => s.style.height)",
        )
        assert heights == ["25%", "100%", "50%"]
        assert page.evaluate("document.querySelector('#out .portail-payload-axis').innerText.split('\\n')") == [
            "0",
            "width (px)",
            "30",
        ]

    def test_falling_values_are_lines_and_a_missing_value_breaks_its_line(self, page: Any) -> None:
        drawn = _drawn(
            page,
            LINES,
            "({lines: document.querySelectorAll('#out polyline').length,"
            " points: document.querySelectorAll('#out circle').length,"
            " names: [...document.querySelectorAll('#out polyline title')].map((t) => t.textContent)})",
        )
        # power: [1, 2] then [4] alone (a dot); floor: one line
        assert drawn == {"lines": 2, "points": 1, "names": ["power", "floor"]}


class TestAScatter:
    def test_each_point_with_both_values_is_drawn_and_named_by_its_id(self, page: Any) -> None:
        ids = _drawn(page, POINTS, "[...document.querySelectorAll('#out circle')].map((c) => c.dataset.id)")
        assert ids == ["d#a", "d#b", "d#c"], "d#d has no x and is left out"
        assert page.evaluate("document.querySelector('#out circle title').textContent") == "d#a: 1 × 1 · cat"

    def test_points_are_coloured_by_their_value_and_the_page_may_choose_the_colours(self, page: Any) -> None:
        fills = _drawn(page, POINTS, "[...document.querySelectorAll('#out circle')].map((c) => c.getAttribute('fill'))")
        assert fills == ["#3987e5", "#d95926", "#3987e5"], "the palette in the order the values first appear"
        mine = _drawn(
            page,
            POINTS,
            "[...document.querySelectorAll('#out circle')].map((c) => c.getAttribute('fill'))",
            "{colour: (label, classes, value) => (value === 'dog' ? 'red' : 'blue')}",
        )
        assert mine == ["blue", "red", "blue"]


class TestWhatIsNoPayload:
    def test_an_answer_carrying_an_error_is_drawn_as_its_words(self, page: Any) -> None:
        assert _drawn(page, {"error": "the dataset has no class"}, "document.querySelector('#out').innerText") == (
            "the dataset has no class"
        )

    def test_an_unknown_word_is_said(self, page: Any) -> None:
        assert _drawn(page, {"payload": "raster"}, "document.querySelector('#out').innerText") == (
            "raster: a payload this page does not draw"
        )
