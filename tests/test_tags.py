"""Tags beside a page's records: a row of a thing's tags with `+ tag`, and a menu that writes the filter's tag terms.

A page hands ``Portail.tagRow(element, {tags, offered, add, remove})`` and ``Portail.tagMenu(button, {offered, filter,
apply})`` its own tags and its own filter. Both live in the page's JavaScript, so they are proven on a real page: the
fake page below keeps a thing's tags and the filter in ``window.state``.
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
<html lang="en"><head><meta charset="utf-8"><title>tags</title>
<link rel="stylesheet" href="portail/shell.css"></head>
<body><header id="top"></header><div id="row"></div><button type="button" id="menu">tags ▾</button>
<script src="portail/shell.js"></script>
<script src="portail/tags.js"></script>
<script>
  window.reset = (tags, offered, filter) => {
    document.querySelectorAll('.portail-toast').forEach((toast) => toast.remove());
    window.state = { tags, offered, filter, added: [], removed: [], applied: [] };
    window.row = Portail.tagRow(document.getElementById("row"), {
      tags: () => window.state.tags,
      offered: () => window.state.offered,
      add: async (word) => {
        if (word !== word.toLowerCase()) throw new Error(`'${word}' is no tag — a tag is lowercase`);
        window.state.added.push(word);
        window.state.tags = [...window.state.tags, word];
      },
      remove: async (word) => {
        window.state.removed.push(word);
        window.state.tags = window.state.tags.filter((tag) => tag !== word);
      },
    });
    window.row.draw();
    window.menu = Portail.tagMenu(document.getElementById("menu"), {
      offered: () => window.state.offered,
      filter: () => window.state.filter,
      apply: (text) => { window.state.applied.push(text); window.state.filter = text; },
    });
    window.menu.draw();
  };
  Portail.start({ buttons: "#top" });
</script>
</body></html>
"""

OFFERED = [{"tag": "suspect", "count": 37}, {"tag": "hard", "count": 12}, {"tag": "ambiguous", "count": 5}]


@pytest.fixture(scope="module")
def address() -> Iterator[str]:
    from werkzeug.serving import make_server

    app = Flask("tags", static_folder=None)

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
        opened.wait_for_function("() => window.Portail && Portail.tagRow && Portail.tagMenu")
        yield opened


@pytest.fixture
def page(browser_page: Any) -> Any:
    browser_page.evaluate("([tags, offered, filter]) => reset(tags, offered, filter)", [["suspect"], OFFERED, ""])
    return browser_page


def _terms(page: Any, filter_text: str, word: str, how: str, key: str = "tags") -> str:
    text: str = page.evaluate("([f, w, h, k]) => Portail.tagTerms(f, w, h, k)", [filter_text, word, how, key])
    return text


def _chips(page: Any) -> List[str]:
    chips: List[str] = page.evaluate(
        "() => [...document.querySelectorAll('#row .portail-tag')].map((chip) => chip.dataset.tag)"
    )
    return chips


def _offers(page: Any) -> List[str]:
    offers: List[str] = page.evaluate(
        "() => [...document.querySelectorAll('#row .portail-tag-offer')].map((line) => line.dataset.tag)"
    )
    return offers


class TestTheTermsAFilterGets:
    @pytest.mark.parametrize(
        "before, word, how, after",
        [
            ("", "a", "has", "tags has a"),
            ("tags has a", "b", "has", "tags has a, b"),
            ("tags has a, b", "a", "has", "tags has b"),
            ("tags has a", "a", "has", ""),
            ("score > 0.5", "c", "not", "score > 0.5 and tags != c"),
            ("tags != c and score > 0.5", "c", "not", "score > 0.5"),
            ("tags has a", "a", "not", "tags != a"),
            ("tags != a", "a", "has", "tags has a"),
            ('name ~ "x and y" and tags has a', "b", "has", 'name ~ "x and y" and tags has a, b'),
            ("TAGS HAS a", "b", "has", "tags has a, b"),
        ],
    )
    def test_a_word_is_written_into_the_one_term_of_its_kind(
        self, page: Any, before: str, word: str, how: str, after: str
    ) -> None:
        assert _terms(page, before, word, how) == after

    def test_another_entrys_terms_are_its_own(self, page: Any) -> None:
        assert _terms(page, "tags has a", "x", "has", key="dataset_tags") == "tags has a and dataset_tags has x"


class TestTheMenu:
    def _open(self, page: Any) -> None:
        page.click("#menu")
        page.wait_for_selector(".portail-tag-menu .portail-tag-line")

    def test_it_lists_every_tag_offered_with_its_count(self, page: Any) -> None:
        self._open(page)
        lines = page.evaluate(
            "() => [...document.querySelectorAll('.portail-tag-menu .portail-tag-line')]"
            ".map((line) => [line.dataset.tag, line.querySelector('.portail-tag-count').textContent])"
        )
        assert lines == [["suspect", "37"], ["hard", "12"], ["ambiguous", "5"]]

    def test_plus_and_minus_write_into_the_filter_and_light_the_line(self, page: Any) -> None:
        self._open(page)
        page.click('.portail-tag-line[data-tag="hard"] [data-how="has"]')
        assert page.evaluate("() => state.filter") == "tags has hard"
        page.click('.portail-tag-line[data-tag="ambiguous"] [data-how="not"]')
        assert page.evaluate("() => state.filter") == "tags has hard and tags != ambiguous"
        lit = page.evaluate(
            "() => [...document.querySelectorAll('.portail-tag-menu .lit')]"
            ".map((b) => b.closest('.portail-tag-line').dataset.tag + ' ' + b.dataset.how)"
        )
        assert lit == ["hard has", "ambiguous not"]
        assert page.evaluate("() => document.getElementById('menu').classList.contains('lit')")

    def test_a_click_on_a_lit_sign_takes_the_word_out(self, page: Any) -> None:
        page.evaluate("() => { state.filter = 'tags has hard'; menu.draw(); }")
        self._open(page)
        page.click('.portail-tag-line[data-tag="hard"] [data-how="has"]')
        assert page.evaluate("() => state.filter") == ""
        assert not page.evaluate("() => document.getElementById('menu').classList.contains('lit')")

    def test_no_tag_offered_says_so(self, page: Any) -> None:
        page.evaluate("() => { state.offered = []; }")
        page.click("#menu")
        page.wait_for_selector(".portail-tag-menu")
        assert "no tags" in page.inner_text(".portail-tag-menu")


class TestTheRow:
    def test_it_shows_the_things_tags_and_a_cross_takes_one_away(self, page: Any) -> None:
        assert _chips(page) == ["suspect"]
        page.click('#row .portail-tag[data-tag="suspect"] .portail-tag-x')
        page.wait_for_function("() => state.removed.length === 1")
        assert page.evaluate("() => state.removed") == ["suspect"]
        assert _chips(page) == []

    def test_typing_offers_the_tags_in_use_the_thing_lacks_most_used_first(self, page: Any) -> None:
        page.evaluate("() => row.focus()")
        assert _offers(page) == ["hard", "ambiguous"], "suspect is the thing's already"
        page.keyboard.type("am")
        assert _offers(page) == ["ambiguous"]

    def test_enter_adds_the_offer_chosen_or_the_word_typed(self, page: Any) -> None:
        page.evaluate("() => row.focus()")
        page.keyboard.press("ArrowDown")
        page.keyboard.press("Enter")
        page.wait_for_function("() => state.added.length === 1")
        assert page.evaluate("() => state.added") == ["hard"]
        page.keyboard.type("review-later")
        page.keyboard.press("Enter")
        page.wait_for_function("() => state.added.length === 2")
        assert _chips(page) == ["suspect", "hard", "review-later"]
        assert page.evaluate("() => document.activeElement.classList.contains('portail-tag-add')"), "ready for the next"

    def test_a_refused_word_is_said_and_kept_in_the_field(self, page: Any) -> None:
        page.evaluate("() => row.focus()")
        page.keyboard.type("Hard")
        page.keyboard.press("Enter")
        page.wait_for_selector(".portail-toast")
        assert "is no tag" in page.inner_text(".portail-toast")
        assert page.input_value("#row .portail-tag-add") == "Hard"
        assert _chips(page) == ["suspect"]
