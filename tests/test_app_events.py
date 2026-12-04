"""An app tells its open pages that something changed — on the same stream that says the server is leaving.

``publish(app, name, data)`` sends ``event: app`` down every open page's stream; the page hands ``data`` to every
``Portail.onServer(name, fn)``. A page not connected at that moment does not hear it: an event says something CHANGED,
and a page asks again.
"""

from typing import Any, List

import pytest

from portail.web.pages import PageChannel, channel_of, publish
from tests.browsers import chromium_page, serving_app
from tests.demo_cli import DemoWorkspace
from tests.test_pages_told_when_leaving import _event, _listening, _url, _wait_for_pages


class TestTheChannel:
    def test_an_event_reaches_every_page_and_the_stream_goes_on(self) -> None:
        channel = PageChannel()
        streams = [channel.stream() for _ in range(2)]
        for stream in streams:
            next(stream)
        assert channel.publish("run-changed", {"id": "a"}) == 2
        assert channel.publish("run-changed", {"id": "b"}) == 2
        for stream in streams:
            assert _event(next(stream)) == ("app", {"name": "run-changed", "data": {"id": "a"}})
            assert _event(next(stream)) == ("app", {"name": "run-changed", "data": {"id": "b"}})
        assert channel.pages == 2, "an app's event does not end the stream"
        channel.announce({"why": "exit"}, wait_s=0)
        assert [_event(chunk)[0] for chunk in streams[0]] == ["leaving"], "leaving is still the last word"

    def test_an_event_carries_nothing_when_given_nothing(self) -> None:
        channel = PageChannel()
        stream = channel.stream()
        next(stream)
        channel.publish("listed")
        assert _event(next(stream)) == ("app", {"name": "listed", "data": {}})
        stream.close()

    @pytest.mark.parametrize("name", ["", "Run", "run changed", "run_changed", "-run", "run-"])
    def test_a_name_that_is_no_word_is_refused(self, name: str) -> None:
        with pytest.raises(ValueError, match="lower-case word"):
            PageChannel().publish(name)

    def test_data_that_is_no_json_is_refused_where_it_is_sent(self) -> None:
        with pytest.raises(TypeError):
            PageChannel().publish("run-changed", {"when": object()})

    def test_with_no_page_open_nobody_hears_it(self) -> None:
        assert PageChannel().publish("run-changed") == 0

    def test_an_app_without_pages_tells_nobody(self) -> None:
        assert publish(object(), "run-changed") == 0


class TestThePage:
    def test_a_handler_hears_what_the_app_published(self) -> None:
        with serving_app(DemoWorkspace()) as (app, socket_server, _s), chromium_page(_url(socket_server)) as page:
            page.evaluate(
                "() => { window.heard = []; Portail.onServer('run-changed', (data) => heard.push(data.id));"
                " Portail.onServer('run-changed', () => { throw new Error('one handler fails'); });"
                " Portail.onServer('run-changed', (data) => heard.push(`again ${data.id}`)); }"
            )
            _listening(page)
            _wait_for_pages(app, 1)
            publish(app, "other-thing", {"id": "x"})
            publish(app, "run-changed", {"id": "a"})
            page.wait_for_function("() => window.heard.length === 2")
            assert page.evaluate("() => window.heard") == ["a", "again a"]

    def test_every_tab_hears_it_through_its_one_connection(self) -> None:
        with serving_app(DemoWorkspace()) as (app, socket_server, _s), chromium_page(_url(socket_server)) as page:
            with page.context.expect_page() as opened:
                page.evaluate("() => window.open(location.href)")
            tabs: List[Any] = [page, opened.value]
            for tab in tabs:
                _listening(tab)
                tab.evaluate("() => { window.heard = 0; Portail.onServer('run-changed', () => { heard += 1; }); }")
            _wait_for_pages(app, 1)
            publish(app, "run-changed")
            for tab in tabs:
                tab.wait_for_function("() => window.heard === 1")
            assert channel_of(app).pages == 1
