"""An app hosted inside another app's server (``portail.hosted``): ``Hosted``, the hosted app; ``HostTab``, the host's
hold on one that may not be installed."""

from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Tuple

import pytest

from portail.hosted import Hosted, HostTab


class Refused(ValueError):
    """The host's own error class."""


def hello(env: Dict[str, Any], start_response: Callable[..., Any]) -> Iterable[bytes]:
    start_response("200 OK", [("Content-Type", "text/plain")])
    return [f"{env['SCRIPT_NAME']}|{env['PATH_INFO']}".encode()]


class Demo(Hosted):
    FILE = "demo.{type}.workspace.yaml"

    def __init__(self, folder: Callable[[], Path], broken: bool = False) -> None:
        super().__init__(folder, lambda: "detection", "host", prefix="/demo", refusal=Refused)
        self.broken = broken
        self.said: List[str] = []

    def _open(self, chosen: str, file: Path) -> Tuple[Any, Any]:
        if self.broken:
            raise self.refusal(f"demo could not open {file}")
        self.said.append(f"open {file.name}")
        return f"workspace {chosen}", hello

    def _leave(self) -> None:
        self.said.append("leave")

    def _forget(self) -> None:
        self.said.append("forget")


def get(app: Callable[..., Iterable[bytes]], path: str) -> Tuple[str, str]:
    status: List[str] = []
    body = b"".join(app({"PATH_INFO": path, "SCRIPT_NAME": "/hub"}, lambda s, h: status.append(s)))
    return status[0], body.decode()


def outside(env: Dict[str, Any], start_response: Callable[..., Any]) -> Iterable[bytes]:
    start_response("200 OK", [])
    return [b"the host's own"]


class TestAHostedApp:
    def test_nothing_is_opened_until_asked_and_then_once(self, tmp_path: Path) -> None:
        demo = Demo(lambda: tmp_path)
        assert not demo.opened and demo.file("detection") == tmp_path / "demo.detection.workspace.yaml"

        assert demo.hosted() == ("workspace detection", hello) and demo.hosted()[0] == "workspace detection"

        assert demo.opened and demo.said == ["open demo.detection.workspace.yaml"]

    def test_a_request_under_its_prefix_is_its_with_the_prefix_carried_in_script_name(self, tmp_path: Path) -> None:
        app = Demo(lambda: tmp_path).mounted(outside)

        assert get(app, "/demo/api/x") == ("200 OK", "/hub/demo|/api/x")
        assert get(app, "/demo") == ("200 OK", "/hub/demo|/")
        assert get(app, "/demolition") == ("200 OK", "the host's own")

    def test_one_that_cannot_open_answers_404_in_the_refusals_words(self, tmp_path: Path) -> None:
        app = Demo(lambda: tmp_path, broken=True).mounted(outside)

        assert get(app, "/demo/") == ("404 NOT FOUND", f"demo could not open {tmp_path}/demo.detection.workspace.yaml")

    def test_leave_lets_go_of_an_open_one_only(self, tmp_path: Path) -> None:
        demo = Demo(lambda: tmp_path)
        demo.leave()
        demo.hosted()
        demo.leave()

        assert demo.said[1:] == ["leave"] and demo.opened

    def test_forget_lets_go_and_the_next_use_opens_it_from_where_the_folder_went(self, tmp_path: Path) -> None:
        folder = {"now": tmp_path / "a"}
        demo = Demo(lambda: folder["now"])
        demo.forget()
        demo.hosted()
        folder["now"] = tmp_path / "b"

        demo.forget()
        assert not demo.opened and demo.said == ["open demo.detection.workspace.yaml", "forget"]
        demo.hosted()
        assert demo.file("detection").parent == tmp_path / "b"


class TestAHostTab:
    def test_an_app_not_installed_is_refused_in_the_hosts_words(self) -> None:
        tab = HostTab("no_such_module_here", "install it to open a record in its tab", lambda: None, "/demo", Refused)

        with pytest.raises(Refused, match="install it to open a record in its tab"):
            tab.hosted()
        assert not tab.opened
        assert get(tab.mounted(outside), "/demo/x") == ("404 NOT FOUND", "install it to open a record in its tab")

    def test_a_request_outside_its_prefix_makes_nothing(self) -> None:
        made: List[int] = []
        tab = HostTab("pytest", "", lambda: made.append(1), "/demo", Refused)

        assert get(tab.mounted(outside), "/elsewhere") == ("200 OK", "the host's own") and made == []

    def test_it_makes_its_hosted_app_once_and_hands_it_the_requests_and_the_way_out(self, tmp_path: Path) -> None:
        demos: List[Demo] = []

        def make() -> Demo:
            demos.append(Demo(lambda: tmp_path))
            return demos[-1]

        tab = HostTab("pytest", "", make, "/demo", Refused)
        tab.leave()

        assert get(tab.mounted(outside), "/demo/a") == ("200 OK", "/hub/demo|/a")
        assert tab.hosting() is tab.hosting() and len(demos) == 1 and tab.opened
        tab.leave()
        tab.forget()
        assert demos[0].said[1:] == ["leave", "forget"] and not tab.opened
