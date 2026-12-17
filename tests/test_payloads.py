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
  window.saved = [];
  Portail.dragRows(document.getElementById("out"), (key, names) => window.saved.push([key, names]));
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
# A recording's spectrum as recordstream's payload_json writes it: what the lines measure under `y`.
SPECTRUM = {
    "payload": "series",
    "x": {"label": "frequency", "unit": "Hz", "values": [1928750000, 1935000000, 1941237792.96875], "step": None},
    "y": {"label": "PSD", "unit": "dBm/Hz"},
    "lines": [{"name": "PSD", "values": [-110.4, -60.2, -95.0]}],
}
POWER = {
    "payload": "series",
    "x": {"label": "time", "unit": "s", "values": [0.00000976, 0.01, 0.01997872], "step": None},
    "y": {"label": "power", "unit": "dBm"},
    "lines": [{"name": "power", "values": [-80.0, -40.5, -60.0]}],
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


RECTANGLE = {
    "payload": "table",
    "columns": [],
    "matrix": {
        "rows": {"title": "truth", "labels": ["cat", "dog", "bird"]},
        "columns": {"title": "found", "labels": ["cat", "dog"]},
        "values": [[5, 1], [0, 4], [2, 2]],
    },
}
CELLS = "[...document.querySelectorAll('#out tr')].map((r) => r.innerText.split('\\t'))"


class TestATablesRowsInAnotherOrder:
    def test_without_rows_nothing_is_marked_to_be_dragged(self, page: Any) -> None:
        assert _drawn(page, MATRIX, "document.querySelectorAll('#out [draggable], #out [data-row-order]').length") == 0

    def test_the_rows_it_names_come_first_in_its_order_then_the_others_as_they_come(self, page: Any) -> None:
        cells = _drawn(page, RECTANGLE, CELLS, '{rows: {key: "confusion", order: ["bird"]}}')
        assert cells == [["truth", "cat", "dog"], ["bird", "2", "2"], ["cat", "5", "1"], ["dog", "0", "4"]]

    def test_a_square_matrix_takes_its_columns_in_the_same_order(self, page: Any) -> None:
        cells = _drawn(page, MATRIX, CELLS, '{rows: {key: "confusion", order: ["dog", "cat"]}}')
        assert cells == [["truth", "dog", "cat"], ["dog", "4", "0.2500"], ["cat", "1", "5"]]

    def test_a_table_of_columns_is_ordered_by_its_first_column(self, page: Any) -> None:
        cells = _drawn(page, COLUMNS, CELLS, '{rows: {key: "counts", order: ["dog"]}}')
        assert cells == [["class", "records"], ["dog", "–"], ["cat", "3"]]

    def test_a_row_dragged_below_another_is_saved_in_its_new_place(self, page: Any) -> None:
        _drawn(page, RECTANGLE, "0", '{rows: {key: "confusion", order: []}}')
        page.evaluate("window.saved = []")
        target = page.locator('#out tr[data-row="bird"]')
        box = target.bounding_box()
        page.locator('#out tr[data-row="cat"] th').drag_to(
            target, target_position={"x": box["width"] / 2, "y": box["height"] - 2}
        )
        assert page.evaluate("window.saved") == [["confusion", ["dog", "bird", "cat"]]]

    def test_a_row_dragged_above_another_goes_before_it(self, page: Any) -> None:
        _drawn(page, RECTANGLE, "0", '{rows: {key: "confusion", order: []}}')
        page.evaluate("window.saved = []")
        page.locator('#out tr[data-row="bird"] th').drag_to(
            page.locator('#out tr[data-row="cat"]'), target_position={"x": 10, "y": 2}
        )
        assert page.evaluate("window.saved") == [["confusion", ["bird", "cat", "dog"]]]


# Distances between three groups: lower is closer; the diagonal (each against itself) holds the smallest numbers.
DISTANCES = {
    "payload": "table",
    "columns": [],
    "matrix": {
        "rows": {"title": "distance", "labels": ["a", "b", "c"]},
        "columns": {"title": "distance", "labels": ["a", "b", "c"]},
        "values": [[0.0, 0.2, 0.9], [0.3, 0.01, 0.5], [0.8, 0.4, 0.02]],
        "ends": {"better": "lower", "best": "closest", "worst": "farthest"},
    },
}
ENDS = """[...document.querySelectorAll('#out td')].filter((td) => td.dataset.end || td.dataset.rowEnd)
  .map((td) => [td.parentElement.dataset.row || td.parentElement.querySelector('th').textContent,
                td.textContent, td.dataset.end || '', td.dataset.rowEnd || ''])"""


class TestAMatrixsEnds:
    def test_the_highest_and_lowest_off_the_diagonal_and_each_rows_ends_are_marked(self, page: Any) -> None:
        assert _drawn(page, DISTANCES, ENDS) == [
            ["a", "▼0.2000", "lowest", "best"],
            ["a", "▲0.9000", "highest", "worst"],
            ["b", "0.3000", "", "best"],
            ["b", "0.5000", "", "worst"],
            ["c", "0.8000", "", "worst"],
            ["c", "0.4000", "", "best"],
        ], "the diagonal's 0.01 and 0.02 are no row's end and no lowest"

    def test_the_line_under_it_names_both_ends_and_the_rows_words(self, page: Any) -> None:
        said = _drawn(page, DISTANCES, "document.querySelector('#out .portail-matrix-ends').innerText")
        assert said.splitlines() == [
            "▲ highest a → c: 0.9000",
            "▼ lowest a → b: 0.2000",
            "in each row: closest underlined, farthest dotted",
        ]

    def test_higher_better_turns_each_rows_best_around(self, page: Any) -> None:
        similar = {**DISTANCES, "matrix": {**DISTANCES["matrix"], "ends": {"better": "higher"}}}
        rows = _drawn(page, similar, ENDS)
        assert [one[3] for one in rows if one[0] == "a"] == ["worst", "best"]

    def test_the_row_and_column_of_an_end_are_lit(self, page: Any) -> None:
        lit = _drawn(page, DISTANCES, "[...document.querySelectorAll('#out th.portail-end-marked')].map((th) => th.textContent)")
        assert sorted(lit) == ["a", "b", "c"]  # a → c and a → b: row a, columns b and c

    def test_without_ends_a_matrix_marks_nothing(self, page: Any) -> None:
        marks = "document.querySelectorAll('#out [data-end], #out [data-row-end], #out .portail-matrix-ends, #out td[style]').length"
        assert _drawn(page, MATRIX, marks) == 0

    def test_ends_that_are_alike_mark_nothing(self, page: Any) -> None:
        flat = {**DISTANCES, "matrix": {**DISTANCES["matrix"], "values": [[0, 1, 1], [1, 0, 1], [1, 1, 0]]}}
        assert _drawn(page, flat, "document.querySelectorAll('#out [data-end], #out [data-row-end], #out .portail-matrix-ends').length") == 0


class TestASeries:
    def test_one_line_of_bins_is_a_bar_per_bin_as_tall_as_its_share_of_the_highest(self, page: Any) -> None:
        heights = _drawn(
            page,
            BINS,
            "[...document.querySelectorAll('#out .portail-payload-bars > span')]" ".map((s) => s.style.height)",
        )
        assert heights == ["25%", "100%", "50%"]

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

    def test_the_classes_it_names_keep_their_colours_while_the_points_take_another_order(self, page: Any) -> None:
        # the dogs first, so the cats are drawn over them: the cat still has the first colour, and the legend says so
        reordered = {
            **POINTS,
            "ids": ["d#b", "d#d", "d#a", "d#c"],
            "x": {"label": "width", "unit": "", "values": [2, 4, 1, 3]},
            "value": {"label": "class", "values": ["dog", "dog", "cat", "cat"], "classes": ["cat", "dog"]},
        }
        drawn = _drawn(
            page,
            reordered,
            "({ids: [...document.querySelectorAll('#out circle')].map((c) => c.dataset.id),"
            " fills: [...document.querySelectorAll('#out circle')].map((c) => c.getAttribute('fill')),"
            " keys: document.querySelector('#out .portail-payload-legend').innerText})",
        )
        assert drawn["ids"] == ["d#b", "d#d", "d#a", "d#c"], "drawn in their order, the last on top"
        assert drawn["fills"] == ["#d95926", "#d95926", "#3987e5", "#3987e5"]
        assert drawn["keys"].split() == ["cat", "dog"]

    def test_lines_lie_over_the_points_and_a_band_behind_them_each_named(self, page: Any) -> None:
        both = {
            **POINTS,
            "lines": [{"name": "middle", "x": [0, 2, 4, 6, 8], "y": [1, 2, None, 3, 4]}],
            "bands": [{"low": 4, "high": 6, "label": "not measured"}],
        }
        drawn = _drawn(
            page,
            both,
            "({order: [...document.querySelectorAll('#out svg > :is(rect, circle, polyline)')].map((e) => e.tagName),"
            " keys: [...document.querySelectorAll('#out .portail-payload-key')].map((k) => k.textContent),"
            " band: ['x', 'width'].map((a) => Number(document.querySelector('#out rect').getAttribute(a)))})",
        )
        assert drawn["order"] == [
            "rect",
            "circle",
            "circle",
            "circle",
            "polyline",
            "polyline",
        ], "the gap breaks the line"
        assert drawn["keys"] == ["cat", "dog", "middle", "not measured"]
        assert drawn["band"] == [150, 71], "x runs 0…8 over the 284 units between the plot's edges"

    def test_scatters_side_by_side_share_their_axes_and_a_colour_per_name(self, page: Any) -> None:
        one = {**POINTS, "lines": [{"name": "middle", "x": [0, 10], "y": [0, 20]}]}
        other = {**POINTS, "value": {"label": "class", "values": ["bird"] * len(POINTS["ids"])}}
        drawn = page.evaluate(
            """([one, other]) => {
              const shared = Portail.sharedByScatters([one, other]);
              return [one, other].map((plot) => {
                const box = document.createElement("div");
                box.innerHTML = Portail.drawPayload(plot, { shared });
                return {ticks: box.querySelector(".portail-payload-yticks").textContent
                          + box.querySelector(".portail-payload-xticks").textContent,
                        places: [...box.querySelectorAll("circle")].map((c) => c.getAttribute("cx")
                          + " " + c.getAttribute("cy")),
                        colours: [...new Set([...box.querySelectorAll("circle")].map((c) => c.getAttribute("fill")))]};
              });
            }""",
            [one, other],
        )
        assert drawn[0]["ticks"] == drawn[1]["ticks"] and drawn[0]["places"] == drawn[1]["places"]
        assert not set(drawn[0]["colours"]) & set(drawn[1]["colours"]), "bird is neither cat nor dog"


#: What a drawing writes along its axes: the y axis' name over the plot, its tick values at its left (bottom up), the
#: x axis' tick values under it (left to right) and its name under those.
AXES = (
    "(() => { const q = (s) => document.querySelector(`#out ${s}`);"
    " const texts = (s) => [...document.querySelectorAll(`#out ${s}`)].map((e) => e.textContent);"
    " return {title: q('.portail-payload-ytitle') ? q('.portail-payload-ytitle').textContent : null,"
    " y: texts('.portail-payload-yticks span'), x: texts('.portail-payload-xticks span'),"
    " xtitle: q('.portail-payload-xtitle').textContent}; })()"
)
IQ = {
    "payload": "scatter",
    "ids": ["a", "b", "c"],
    "x": {"label": "I", "unit": "", "values": [-0.00001, 0.00002, 0.00004]},
    "y": {"label": "Q", "unit": "", "values": [-0.00001, 0.0, 0.00001]},
    "value": None,
}


class TestTheAxes:
    """Both axes are drawn: tick values at round numbers along each, a grid line through each tick, and each axis
    named with its unit — a large or small unit taking its SI prefix, so the ticks stay short (user report
    2026-12-01: "I don't see any units in the psd and power plots ... I want axis")."""

    def test_a_spectrum_has_ticks_along_both_axes_and_both_names_with_their_units(self, page: Any) -> None:
        assert _drawn(page, SPECTRUM, AXES) == {
            "title": "PSD (dBm/Hz)",
            "y": ["-110", "-100", "-90", "-80", "-70"],
            "x": ["1930", "1935", "1940"],
            "xtitle": "frequency (MHz)",
        }

    def test_a_small_unit_takes_its_prefix(self, page: Any) -> None:
        assert _drawn(page, POWER, AXES) == {
            "title": "power (dBm)",
            "y": ["-80", "-70", "-60", "-50"],
            "x": ["5", "10", "15"],
            "xtitle": "time (ms)",
        }

    def test_an_axis_without_a_unit_writes_the_prefix_on_each_value(self, page: Any) -> None:
        drawn = _drawn(page, IQ, AXES)
        assert (drawn["x"], drawn["y"], drawn["xtitle"]) == (
            ["0", "20µ", "40µ"],
            ["-10µ", "-5µ", "0", "5µ", "10µ"],
            "I",
        )

    def test_an_axis_without_a_name_has_no_title_and_still_its_ticks(self, page: Any) -> None:
        assert _drawn(page, LINES, AXES) == {
            "title": None,
            "y": ["0", "1", "2", "3", "4"],
            "x": ["10", "20", "30", "40"],
            "xtitle": "frequency (Hz)",
        }

    def test_bins_count_from_zero(self, page: Any) -> None:
        drawn = _drawn(page, BINS, AXES)
        assert (drawn["y"], drawn["x"], drawn["xtitle"]) == (
            ["0", "2", "4", "6", "8"],
            ["0", "10", "20", "30"],
            "width (px)",
        )

    def test_points_have_ticks_along_both_axes(self, page: Any) -> None:
        assert _drawn(page, POINTS, AXES) == {
            "title": "height",
            "y": ["1", "2", "3", "4"],
            "x": ["1.0", "1.5", "2.0", "2.5", "3.0"],
            "xtitle": "width",
        }

    def test_each_tick_value_stands_at_its_grid_line(self, page: Any) -> None:
        """The values are written beside the plot and the grid lines drawn in it: each pair must meet."""
        apart = _drawn(
            page,
            SPECTRUM,
            "(() => { const mid = (r) => [(r.left + r.right) / 2, (r.top + r.bottom) / 2];"
            " const all = (s) => [...document.querySelectorAll(`#out ${s}`)]"
            ".map((e) => mid(e.getBoundingClientRect()));"
            " const [ys, xs] = [all('.portail-payload-yticks span'), all('.portail-payload-xticks span')];"
            " const [hs, vs] = [all('line.portail-payload-grid.h'), all('line.portail-payload-grid.v')];"
            " return {y: ys.map((t, i) => Math.round(Math.abs(t[1] - hs[i][1]))),"
            " x: xs.map((t, i) => Math.round(Math.abs(t[0] - vs[i][0])))}; })()",
        )
        assert len(apart["y"]) == 5 and len(apart["x"]) == 3
        assert max(apart["y"] + apart["x"]) <= 1, apart

    def test_the_values_stand_beside_the_plot_never_on_it(self, page: Any) -> None:
        boxes = _drawn(
            page,
            SPECTRUM,
            "(() => { const at = (s) => document.querySelector(`#out ${s}`).getBoundingClientRect();"
            " const [ys, plot, xs] = [at('.portail-payload-yticks'), at('svg'), at('.portail-payload-xticks')];"
            " return {left: ys.right <= plot.left, under: xs.top >= plot.bottom - 1}; })()",
        )
        assert boxes == {"left": True, "under": True}


class TestWhatIsNoPayload:
    def test_an_answer_carrying_an_error_is_drawn_as_its_words(self, page: Any) -> None:
        assert _drawn(page, {"error": "the dataset has no class"}, "document.querySelector('#out').innerText") == (
            "the dataset has no class"
        )

    def test_an_unknown_word_is_said(self, page: Any) -> None:
        assert _drawn(page, {"payload": "raster"}, "document.querySelector('#out').innerText") == (
            "raster: a payload this page does not draw"
        )
