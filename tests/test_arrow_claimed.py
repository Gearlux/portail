"""A server loads Arrow on its own thread before it answers (``Server.serve``).

Arrow's bundled allocator binds to the thread that first loads it. A request thread is short-lived, so a dataset
first read in one would leave the allocator bound to a dead thread, and the next request crashes the server.
"""

import importlib.abc
import importlib.machinery
import sys
import threading
import types
from typing import Any, List, Optional, Sequence

import pytest

from portail import AppSpec, Hooks, serving
from portail.serving import Server
from tests.demo_cli import DemoWorkspace


class _Recorded(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """Stands in for pyarrow: notes the thread that imports it."""

    def __init__(self, order: List[str]) -> None:
        self.order = order

    def find_spec(self, name: str, path: Optional[Sequence[str]], target: Any = None) -> Any:
        if name != "pyarrow":
            return None
        return importlib.machinery.ModuleSpec(name, self)

    def create_module(self, spec: Any) -> types.ModuleType:
        return types.ModuleType(spec.name)

    def exec_module(self, module: types.ModuleType) -> None:
        here = threading.current_thread() is threading.main_thread()
        self.order.append("arrow on the main thread" if here else "arrow on another thread")


def _server(monkeypatch: pytest.MonkeyPatch, order: List[str]) -> Server:
    class FakeApp:
        def run(self, **kwargs: Any) -> None:
            order.append("answering")

    monkeypatch.setattr(serving, "port_in_use", lambda host, port: False)
    monkeypatch.setattr("portail.web.pages.tell_pages_leaving", lambda app, server: 0)
    spec = AppSpec(
        name="demoapp", cli_module="tests.demo_cli", hooks=Hooks(starting=lambda s: order.append("starting"))
    )
    make: Any = lambda s: FakeApp()  # noqa: E731 - a stand-in for the app's Flask app
    return Server(spec, DemoWorkspace(), create_app=make)


class TestArrowIsClaimedBeforeTheServerAnswers:
    def test_arrow_is_loaded_on_the_serving_thread_before_the_app_runs(self, monkeypatch: pytest.MonkeyPatch) -> None:
        order: List[str] = []
        monkeypatch.delitem(sys.modules, "pyarrow", raising=False)
        monkeypatch.setattr(sys, "meta_path", [_Recorded(order), *sys.meta_path])

        _server(monkeypatch, order).serve()

        assert order == ["arrow on the main thread", "starting", "answering"]

    def test_arrow_missing_is_no_error(self, monkeypatch: pytest.MonkeyPatch) -> None:
        order: List[str] = []
        monkeypatch.setitem(sys.modules, "pyarrow", None)  # an import of it raises ImportError

        _server(monkeypatch, order).serve()

        assert order == ["starting", "answering"]
