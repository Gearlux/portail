"""The workspaces an app served, kept as a list — and the page part that opens one of them.

Every workspace FILE a command serves is put at the head of ``<state>/recent-workspaces.json``. The shell answers the
list (``GET /api/recent``) and serves one of them in place of the workspace it shows (``POST /api/open``): the answer
goes out first, then ``<name> restart <file> --port <its port> --background`` is launched — the command a person types.
A file another server of the app already shows answers that server's address instead, and nothing is launched.
``Portail.mountRecent`` draws the list with a field for a file that is not in it.

A page may also ask for a NEW empty workspace (``POST /api/open {"empty": true}``, ``Portail.openEmpty``): the answer
goes out first, then ``<name> restart --empty --port <its port> --background`` is launched — the restart stops the
server on that port and serves what a bare ``<name>`` serves, never a never-saved workspace continued.

The tab that goes to the server showing a file leaves its own server with no tab: the answer says whether that server
can stop itself (``can_stop``), and the page asks — stop it, keep it running, or stay (Esc) — unless the person's
choice is kept (``GET/POST /api/open-elsewhere``, ``<state>/open-elsewhere.json``: ``stop``, ``keep`` or ``ask``).
"""

import http.client
import json
import os
import sys
import threading
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Tuple

import pytest

from portail import serving
from portail.errors import ServeError
from portail.serving import Server
from portail.web import create_shell
from tests.browsers import chromium_page, served, serving_app
from tests.demo_cli import DEMO_PORT, DEMO_SPEC, DemoWorkspace, lifecycle
from tests.test_continue_unsaved import Servers, _capture_serve, _folder, _left_behind, _served_last
from tests.test_exit import stopped  # noqa: F401 - the fixture
from tests.test_restart_button import _meta, _until, real_server  # noqa: F401 - the fixture


def _file(folder: Path, name: str, title: str = "") -> str:
    path = folder / name
    path.write_text(f"workspace:\n  title: {title}\n" if title else "workspace: {}\n")
    return str(path.resolve())


@pytest.fixture()
def launches(monkeypatch: pytest.MonkeyPatch) -> List[Dict[str, Any]]:
    """Every process the serving module would launch, recorded instead of started."""
    started: List[Dict[str, Any]] = []

    def popen(argv: List[str], **kwargs: Any) -> None:
        started.append({"argv": argv, **kwargs})

    monkeypatch.setattr(serving.subprocess, "Popen", popen)
    return started


@pytest.fixture()
def running(monkeypatch: pytest.MonkeyPatch) -> List[Dict[str, Any]]:
    """The servers of the app that run — none, unless the test names some."""
    servers: List[Dict[str, Any]] = []
    monkeypatch.setattr(serving, "running_servers", lambda spec: list(servers))
    return servers


def _server(monkeypatch: pytest.MonkeyPatch, owns_its_stop: bool = True, **fields: Any) -> Server:
    server = Server(DEMO_SPEC, DemoWorkspace(port=8710, **fields))
    monkeypatch.setattr(server, "_ends_on_sigterm", owns_its_stop)
    return server


class TestTheList:
    def test_nothing_served_yet_is_an_empty_list(self) -> None:
        assert serving.recent_workspaces(DEMO_SPEC) == []

    def test_a_served_file_is_listed_with_when_it_was_opened(self, tmp_path: Path) -> None:
        one = _file(tmp_path, "one.yaml")
        serving.remember(DEMO_SPEC, f"file:{one}")
        (entry,) = serving.recent_workspaces(DEMO_SPEC)
        assert entry["path"] == one and entry["opened"]

    def test_the_file_served_last_is_first_and_a_file_is_listed_once(self, tmp_path: Path) -> None:
        one, two = _file(tmp_path, "one.yaml"), _file(tmp_path, "two.yaml")
        for path in (one, two, one):
            serving.remember(DEMO_SPEC, f"file:{path}")
        assert [entry["path"] for entry in serving.recent_workspaces(DEMO_SPEC)] == [one, two]

    def test_an_empty_or_a_type_workspace_is_no_file_to_list(self) -> None:
        serving.remember(DEMO_SPEC, "empty")
        serving.remember(DEMO_SPEC, "type:detection")
        assert serving.recent_workspaces(DEMO_SPEC) == []

    def test_a_file_that_is_gone_is_left_out(self, tmp_path: Path) -> None:
        one, two = _file(tmp_path, "one.yaml"), _file(tmp_path, "two.yaml")
        serving.remember(DEMO_SPEC, f"file:{one}")
        serving.remember(DEMO_SPEC, f"file:{two}")
        Path(two).unlink()
        assert [entry["path"] for entry in serving.recent_workspaces(DEMO_SPEC)] == [one]

    def test_a_workspace_that_is_a_folder_is_listed_too(self, tmp_path: Path) -> None:
        serving.remember(DEMO_SPEC, f"file:{tmp_path}")
        assert [entry["path"] for entry in serving.recent_workspaces(DEMO_SPEC)] == [str(tmp_path)]

    def test_no_more_than_twenty_are_kept(self, tmp_path: Path) -> None:
        paths = [_file(tmp_path, f"w{place}.yaml") for place in range(23)]
        for path in paths:
            serving.remember(DEMO_SPEC, f"file:{path}")
        listed = [entry["path"] for entry in serving.recent_workspaces(DEMO_SPEC)]
        assert listed == list(reversed(paths))[:20]

    def test_a_record_that_cannot_be_read_is_an_empty_list(self, state: Path, tmp_path: Path) -> None:
        state.mkdir(parents=True, exist_ok=True)
        (state / "recent-workspaces.json").write_text("{not json")
        assert serving.recent_workspaces(DEMO_SPEC) == []
        one = _file(tmp_path, "one.yaml")
        serving.remember(DEMO_SPEC, f"file:{one}")  # and the next served file starts it again
        assert [entry["path"] for entry in serving.recent_workspaces(DEMO_SPEC)] == [one]
        assert isinstance(json.loads((state / "recent-workspaces.json").read_text()), list)


class TestAWorkspaceDeleted:
    """An app that deletes a workspace takes it off the list (``forget_recent``): a file that is gone is only left out
    while it is gone, so a file made again at its path would be listed as opened — and, had it been served last, served
    by a bare restart."""

    def test_a_forgotten_file_leaves_the_list(self, tmp_path: Path) -> None:
        one, two = _file(tmp_path, "one.yaml"), _file(tmp_path, "two.yaml")
        serving.remember(DEMO_SPEC, f"file:{one}")
        serving.remember(DEMO_SPEC, f"file:{two}")
        serving.forget_recent(DEMO_SPEC, two)
        assert [entry["path"] for entry in serving.recent_workspaces(DEMO_SPEC)] == [one]

    def test_a_forgotten_folder_takes_every_workspace_inside_it(self, tmp_path: Path) -> None:
        (tmp_path / "lab" / "projects").mkdir(parents=True)
        (tmp_path / "other").mkdir()
        inside = [_file(tmp_path / "lab", "lab.yaml"), _file(tmp_path / "lab" / "projects", "alpha.yaml")]
        outside = _file(tmp_path / "other", "lab.yaml")
        for path in (outside, *inside):
            serving.remember(DEMO_SPEC, f"file:{path}")
        serving.forget_recent(DEMO_SPEC, tmp_path / "lab")
        assert [entry["path"] for entry in serving.recent_workspaces(DEMO_SPEC)] == [outside]

    def test_a_file_made_again_where_a_forgotten_one_was_is_not_listed(self, tmp_path: Path) -> None:
        one = _file(tmp_path, "alpha.yaml")
        serving.remember(DEMO_SPEC, f"file:{one}")
        Path(one).unlink()
        serving.forget_recent(DEMO_SPEC, one)
        _file(tmp_path, "alpha.yaml")  # a new workspace of the same name, never served
        assert serving.recent_workspaces(DEMO_SPEC) == []

    def test_nothing_listed_yet_writes_no_list(self, state: Path, tmp_path: Path) -> None:
        serving.forget_recent(DEMO_SPEC, _file(tmp_path, "one.yaml"))
        assert not (state / "recent-workspaces.json").exists()

    def test_a_forgotten_file_served_last_is_not_what_a_bare_restart_serves(self, tmp_path: Path) -> None:
        one = _file(tmp_path, "alpha.yaml")
        serving.remember(DEMO_SPEC, f"file:{one}")
        Path(one).unlink()
        serving.forget_recent(DEMO_SPEC, one)
        _file(tmp_path, "alpha.yaml")  # a new workspace of the same name, never served
        assert serving.last_spec(DEMO_SPEC) == "", "a bare restart serves an empty workspace, as on a first run"

    def test_a_workspace_served_last_inside_a_forgotten_folder_is_forgotten_too(self, tmp_path: Path) -> None:
        (tmp_path / "lab" / "projects").mkdir(parents=True)
        serving.remember(DEMO_SPEC, f"file:{_file(tmp_path / 'lab' / 'projects', 'alpha.yaml')}")
        serving.forget_recent(DEMO_SPEC, tmp_path / "lab")
        assert serving.last_spec(DEMO_SPEC) == ""

    def test_what_was_served_last_stays_when_it_is_not_forgotten(self, tmp_path: Path) -> None:
        one, two = _file(tmp_path, "one.yaml"), _file(tmp_path, "two.yaml")
        serving.remember(DEMO_SPEC, f"file:{one}")
        serving.remember(DEMO_SPEC, f"file:{two}")
        serving.forget_recent(DEMO_SPEC, one)
        assert serving.last_spec(DEMO_SPEC) == f"file:{two}"
        serving.remember(DEMO_SPEC, "type:detection")
        serving.forget_recent(DEMO_SPEC, tmp_path)
        assert serving.last_spec(DEMO_SPEC) == "type:detection"


class TestTheRoutes:
    def test_the_list_is_answered(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        one = _file(tmp_path, "one.yaml")
        serving.remember(DEMO_SPEC, f"file:{one}")
        answer = create_shell(_server(monkeypatch)).test_client().get("/api/recent").get_json()
        assert [entry["path"] for entry in answer["recent"]] == [one]

    @pytest.mark.parametrize(
        ("text", "title"),
        [
            ("workspace: !class:no.such.Workspace\n  title: rfuav\n", "rfuav"),  # read without building anything
            ("workspace: {}\n", ""),
            ("workspace: [not closed\n", ""),
        ],
    )
    def test_each_is_answered_with_the_title_its_file_gives_it(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, text: str, title: str
    ) -> None:
        one = tmp_path / "workspace.yaml"
        one.write_text(text)
        serving.remember(DEMO_SPEC, f"file:{one}")
        (entry,) = create_shell(_server(monkeypatch)).test_client().get("/api/recent").get_json()["recent"]
        assert entry["title"] == title

    def test_a_workspace_that_is_a_folder_is_answered_with_no_title(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        serving.remember(DEMO_SPEC, f"file:{tmp_path}")
        (entry,) = create_shell(_server(monkeypatch)).test_client().get("/api/recent").get_json()["recent"]
        assert entry["title"] == ""

    def test_opening_answers_the_title_its_file_gives_it(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, launches: List[Dict[str, Any]], running: List[Any]
    ) -> None:
        one = _file(tmp_path, "workspace.yaml", title="rfuav")
        response = create_shell(_server(monkeypatch)).test_client().post("/api/open", json={"path": one})
        response.close()
        assert response.get_json()["title"] == "rfuav"
        running.append({"host": "127.0.0.1", "port": 8722, "path": one})
        response = create_shell(_server(monkeypatch)).test_client().post("/api/open", json={"path": one})
        response.close()
        assert response.get_json() == {"path": one, "title": "rfuav", "url": "http://127.0.0.1:8722/", "can_stop": True}

    def test_opening_answers_first_and_then_launches_the_restart_of_that_file_on_this_port(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, launches: List[Dict[str, Any]], running: List[Any]
    ) -> None:
        one = _file(tmp_path, "one.yaml")
        response = create_shell(_server(monkeypatch)).test_client().post("/api/open", json={"path": one})
        assert response.status_code == 200, response.get_json()
        said = response.get_json()
        assert said["pid"] == os.getpid() and said["path"] == one and said["log"].endswith("demoapp-restart.log")
        assert launches == [], "the launch must wait until the answer has been sent"
        response.close()
        (launch,) = launches
        assert launch["argv"] == [
            sys.executable,
            "-m",
            "tests.demo_cli",
            "restart",
            one,
            "--port",
            "8710",
            "--background",
        ]
        assert launch["start_new_session"] is True

    def test_a_home_relative_path_is_read_from_the_home_folder(
        self, monkeypatch: pytest.MonkeyPatch, home: Path, launches: List[Dict[str, Any]], running: List[Any]
    ) -> None:
        monkeypatch.setenv("HOME", str(home))
        one = _file(home, "one.yaml")
        response = create_shell(_server(monkeypatch)).test_client().post("/api/open", json={"path": "~/one.yaml"})
        assert response.get_json()["path"] == one
        response.close()

    @pytest.mark.parametrize(
        ("path", "said"),
        [
            ("", "name the workspace to open"),
            ("one.yaml", "one.yaml is not a whole path — write it from the root folder (/…) or from home (~/…)"),
        ],
    )
    def test_a_path_that_names_no_file_is_refused(
        self, monkeypatch: pytest.MonkeyPatch, launches: List[Dict[str, Any]], path: str, said: str
    ) -> None:
        response = create_shell(_server(monkeypatch)).test_client().post("/api/open", json={"path": path})
        response.close()
        assert response.status_code == 400 and response.get_json() == {"error": said}
        assert launches == []

    def test_a_file_that_does_not_exist_is_refused(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, launches: List[Dict[str, Any]]
    ) -> None:
        gone = tmp_path / "gone.yaml"
        response = create_shell(_server(monkeypatch)).test_client().post("/api/open", json={"path": str(gone)})
        response.close()
        assert response.status_code == 400 and response.get_json() == {"error": f"{gone} does not exist"}
        assert launches == []

    def test_a_file_another_server_shows_answers_its_address_and_launches_nothing(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, launches: List[Dict[str, Any]], running: List[Any]
    ) -> None:
        one = _file(tmp_path, "one.yaml")
        running.append({"host": "127.0.0.1", "port": 8722, "path": one})
        response = create_shell(_server(monkeypatch)).test_client().post("/api/open", json={"path": one})
        response.close()
        assert response.get_json() == {"path": one, "title": "", "url": "http://127.0.0.1:8722/", "can_stop": True}
        assert launches == []

    def test_a_server_that_does_not_own_its_stop_answers_the_address_and_that_it_cannot_stop(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, launches: List[Dict[str, Any]], running: List[Any]
    ) -> None:
        one = _file(tmp_path, "one.yaml")
        running.append({"host": "127.0.0.1", "port": 8722, "path": one})
        server = _server(monkeypatch, owns_its_stop=False)
        response = create_shell(server).test_client().post("/api/open", json={"path": one})
        response.close()
        assert response.get_json() == {"path": one, "title": "", "url": "http://127.0.0.1:8722/", "can_stop": False}
        assert launches == []

    def test_the_file_this_server_shows_is_refused(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, launches: List[Dict[str, Any]], running: List[Any]
    ) -> None:
        one = _file(tmp_path, "one.yaml")
        server = _server(monkeypatch, path=one)
        response = create_shell(server).test_client().post("/api/open", json={"path": one})
        response.close()
        assert response.status_code == 400 and response.get_json() == {"error": f"{one} is the workspace shown here"}
        assert launches == []

    def test_a_server_that_does_not_own_its_stop_refuses(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, launches: List[Dict[str, Any]], running: List[Any]
    ) -> None:
        one = _file(tmp_path, "one.yaml")
        server = _server(monkeypatch, owns_its_stop=False)
        response = create_shell(server).test_client().post("/api/open", json={"path": one})
        response.close()
        assert response.status_code == 400
        assert response.get_json() == {"error": "this demoapp runs inside another program — it stops with that program"}
        assert launches == []

    def test_a_new_empty_workspace_answers_first_and_then_launches_the_restart_of_an_empty_one_on_this_port(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, launches: List[Dict[str, Any]]
    ) -> None:
        server = _server(monkeypatch, path=_file(tmp_path, "one.yaml"))
        response = create_shell(server).test_client().post("/api/open", json={"empty": True})
        assert response.status_code == 200, response.get_json()
        said = response.get_json()
        assert said["pid"] == os.getpid() and said["log"].endswith("demoapp-restart.log") and "path" not in said
        assert launches == [], "the launch must wait until the answer has been sent"
        response.close()
        (launch,) = launches
        assert launch["argv"] == [
            sys.executable,
            "-m",
            "tests.demo_cli",
            "restart",
            "--empty",
            "--port",
            "8710",
            "--background",
        ]
        assert launch["start_new_session"] is True

    def test_a_path_and_a_new_empty_workspace_at_once_are_refused(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, launches: List[Dict[str, Any]]
    ) -> None:
        one = _file(tmp_path, "one.yaml")
        response = create_shell(_server(monkeypatch)).test_client().post("/api/open", json={"path": one, "empty": True})
        response.close()
        assert response.status_code == 400
        assert response.get_json() == {"error": "name a workspace to open, or ask for a new empty one — not both"}
        assert launches == []

    def test_a_server_that_does_not_own_its_stop_opens_no_new_empty_workspace(
        self, monkeypatch: pytest.MonkeyPatch, launches: List[Dict[str, Any]]
    ) -> None:
        response = (
            create_shell(_server(monkeypatch, owns_its_stop=False))
            .test_client()
            .post("/api/open", json={"empty": True})
        )
        response.close()
        assert response.status_code == 400
        assert response.get_json() == {"error": "this demoapp runs inside another program — it stops with that program"}
        assert launches == []


class TestThePagePart:
    def test_the_minimal_page_of_a_workspace_without_a_file_lists_them(self, tmp_path: Path) -> None:
        one, two = _file(tmp_path, "one.yaml"), _file(tmp_path, "two.yaml")
        serving.remember(DEMO_SPEC, f"file:{one}")
        serving.remember(DEMO_SPEC, f"file:{two}")
        with served(DemoWorkspace()) as url, chromium_page(url) as page:
            page.wait_for_selector(".portail-recent-item")
            names = page.eval_on_selector_all(".portail-recent-name", "els => els.map((el) => el.textContent)")
            paths = page.eval_on_selector_all(".portail-recent-path", "els => els.map((el) => el.textContent)")
            assert names == ["two", "one"] and paths == [two, one]
            assert page.inner_text(".portail-recent-when").startswith("today ")

    def test_each_is_named_by_its_title_else_by_its_file(self, tmp_path: Path) -> None:
        titled, untitled = _file(tmp_path, "workspace.yaml", title="rfuav"), _file(tmp_path, "one.yaml")
        serving.remember(DEMO_SPEC, f"file:{titled}")
        serving.remember(DEMO_SPEC, f"file:{untitled}")
        with served(DemoWorkspace()) as url, chromium_page(url) as page:
            page.wait_for_selector(".portail-recent-item")
            names = page.eval_on_selector_all(".portail-recent-name", "els => els.map((el) => el.textContent)")
            assert names == ["one", "rfuav"]

    def test_none_served_yet_is_said(self) -> None:
        with served(DemoWorkspace()) as url, chromium_page(url) as page:
            page.wait_for_selector(".portail-recent-none")
            assert page.inner_text(".portail-recent-none") == "No workspace was opened yet."

    def test_the_page_of_a_saved_workspace_shows_no_list(self, tmp_path: Path) -> None:
        one = _file(tmp_path, "one.yaml")
        serving.remember(DEMO_SPEC, f"file:{one}")
        with served(DemoWorkspace(path=one)) as url, chromium_page(url) as page:
            page.wait_for_function("() => document.getElementById('info').textContent")
            assert page.query_selector(".portail-recent") is None

    def test_a_click_on_one_asks_for_it_and_waits_for_its_server(
        self, tmp_path: Path, launches: List[Dict[str, Any]], running: List[Any]
    ) -> None:
        one = _file(tmp_path, "workspace.yaml", title="rfuav")
        serving.remember(DEMO_SPEC, f"file:{one}")
        with serving_app(DemoWorkspace()) as (_app, socket_server, server):
            server._ends_on_sigterm = True  # as a server started by the command: the launch is recorded, not run
            with chromium_page(f"http://127.0.0.1:{socket_server.server_port}/") as page:
                page.wait_for_selector(".portail-recent-item")
                page.evaluate("() => { Portail.RESTART_WAIT_MS = 300; }")
                page.click(".portail-recent-item")
                page.wait_for_selector("#restarting")
                assert page.inner_text("#restarting h1").startswith("demoapp is opening rfuav…")
        (launch,) = launches
        assert launch["argv"][3:] == ["restart", one, "--port", "8710", "--background"]  # the workspace's port

    def test_a_refusal_is_said_on_the_page_and_the_list_stays(self, tmp_path: Path, running: List[Any]) -> None:
        one = _file(tmp_path, "one.yaml")
        serving.remember(DEMO_SPEC, f"file:{one}")
        with served(DemoWorkspace()) as url, chromium_page(url) as page:  # a server on a thread owns no stop
            page.wait_for_selector(".portail-recent-item")
            page.click(".portail-recent-item")
            page.wait_for_selector(".portail-toast.error")
            said = page.inner_text(".portail-toast.error")
            assert said == "this demoapp runs inside another program — it stops with that program"
            assert page.query_selector(".portail-recent-item") is not None

    def test_a_path_typed_in_the_field_is_asked_for(self, tmp_path: Path, running: List[Any]) -> None:
        one = _file(tmp_path, "one.yaml")
        running.append({"host": "127.0.0.1", "port": 8722, "path": one})
        with served(DemoWorkspace()) as url, chromium_page(url) as page:
            page.wait_for_selector(".portail-recent-open")
            page.route("http://127.0.0.1:8722/", lambda route: route.fulfill(body="<title>the other server</title>"))
            page.fill(".portail-recent-path-field", one)
            page.click(".portail-recent-open")
            page.wait_for_url("http://127.0.0.1:8722/")  # the file is shown by another server: the tab goes there

    def test_a_new_empty_workspace_is_asked_for_and_the_tab_waits_for_its_server(
        self, tmp_path: Path, launches: List[Dict[str, Any]]
    ) -> None:
        with serving_app(DemoWorkspace(path=_file(tmp_path, "one.yaml"))) as (_app, socket_server, server):
            server._ends_on_sigterm = True  # as a server started by the command: the launch is recorded, not run
            with chromium_page(f"http://127.0.0.1:{socket_server.server_port}/") as page:
                page.wait_for_function("() => document.getElementById('info').textContent")
                page.evaluate("() => { Portail.RESTART_WAIT_MS = 300; Portail.openEmpty(); }")
                page.wait_for_selector("#restarting")
                assert page.inner_text("#restarting h1").startswith("demoapp is opening a new workspace…")
        (launch,) = launches
        assert launch["argv"][3:] == ["restart", "--empty", "--port", "8710", "--background"]

    def test_a_refused_new_empty_workspace_is_said_on_the_page(self, tmp_path: Path) -> None:
        with served(DemoWorkspace(path=_file(tmp_path, "one.yaml"))) as url, chromium_page(url) as page:
            page.wait_for_function("() => document.getElementById('info').textContent")
            page.evaluate("() => { Portail.openEmpty(); }")  # a server on a thread owns no stop
            page.wait_for_selector(".portail-toast.error")
            said = page.inner_text(".portail-toast.error")
            assert said == "this demoapp runs inside another program — it stops with that program"
            assert page.query_selector("#restarting") is None


class TestRestartEmpty:
    """``<name> restart --empty --port N``: the server on N stopped, a NEW empty workspace served there."""

    def test_the_server_on_the_port_is_stopped_and_an_empty_workspace_served_there(
        self, state: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        one = _file(tmp_path, "one.yaml")
        servers = Servers(monkeypatch, alive={8193: {"path": one}})
        served_now = _capture_serve(monkeypatch)
        lifecycle.restart(port=8193, empty=True, background=True)
        assert servers.stopped == [8193]
        ((workspace, kwargs),) = served_now
        assert not workspace.path and not workspace.template and workspace.port == 8193
        assert kwargs["background"] is True
        assert serving.last_spec(DEMO_SPEC) == "empty"

    def test_no_port_named_is_the_apps_default_port(self, state: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        servers = Servers(monkeypatch, alive={DEMO_PORT: {}})
        served_now = _capture_serve(monkeypatch)
        lifecycle.restart(empty=True)
        assert servers.stopped == [DEMO_PORT]
        ((workspace, _kwargs),) = served_now
        assert workspace.port == DEMO_PORT

    def test_a_never_saved_workspace_with_work_is_not_continued(
        self, state: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """What a bare restart would continue — the empty one asked for is a NEW workspace, in another folder."""
        folder = _folder()
        _left_behind(folder, template="")
        _served_last(folder, template="", port=8193)
        Servers(monkeypatch, alive={8193: {"state_dir": str(folder)}})
        served_now = _capture_serve(monkeypatch)
        lifecycle.restart(port=8193, empty=True)
        ((workspace, _kwargs),) = served_now
        assert workspace.state_dir() != folder

    def test_a_workspace_named_with_it_is_refused_and_nothing_is_stopped(
        self, state: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        one = _file(tmp_path, "one.yaml")
        servers = Servers(monkeypatch, alive={8193: {}})
        served_now = _capture_serve(monkeypatch)
        with pytest.raises(ServeError, match=r"--empty serves a new empty workspace, not .*one\.yaml"):
            lifecycle.restart(one, port=8193, empty=True)
        assert servers.stopped == [] and served_now == []


class TestARealServerOpensAnotherWorkspace:
    def test_a_fresh_process_serves_the_file_on_the_same_port_and_it_is_listed(
        self, real_server: Any, tmp_path: Path  # noqa: F811 - the fixture imported above
    ) -> None:
        child, port, logs, errors = real_server
        mine = tmp_path / "mine.yaml"
        mine.write_text("workspace: {title: mine}\n")
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        body = json.dumps({"path": str(mine)})
        connection.request("POST", "/api/open", body=body, headers={"Content-Type": "application/json"})
        answer = connection.getresponse()
        assert answer.status == 200
        said = json.loads(answer.read())
        connection.close()
        assert said["pid"] == child.pid and said["path"] == str(mine.resolve())

        assert child.wait(timeout=60) == 0, "the server of the empty workspace stops the way the stop command stops it"
        assert _until(lambda: (_meta(port) or {}).get("pid") not in (None, child.pid), 60), Path(
            said["log"]
        ).read_text()
        after = _meta(port)
        assert after is not None and after["title"] == "mine"
        assert after["workspace"]["path"] == str(mine.resolve())
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/recent", timeout=30) as response:
            assert [entry["path"] for entry in json.loads(response.read())["recent"]] == [str(mine.resolve())]

    def test_a_fresh_process_serves_a_new_empty_workspace_on_the_same_port(
        self, real_server: Any, tmp_path: Path  # noqa: F811 - the fixture imported above
    ) -> None:
        child, port, logs, errors = real_server
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        body = json.dumps({"empty": True})
        connection.request("POST", "/api/open", body=body, headers={"Content-Type": "application/json"})
        answer = connection.getresponse()
        assert answer.status == 200
        said = json.loads(answer.read())
        connection.close()
        assert said["pid"] == child.pid

        assert child.wait(timeout=60) == 0, "the server stops the way the stop command stops it"
        assert _until(lambda: (_meta(port) or {}).get("pid") not in (None, child.pid), 60), Path(
            said["log"]
        ).read_text()
        after = _meta(port)
        assert after is not None and not after["workspace"]["path"] and not after["workspace"]["template"]


# -- a workspace another server shows: the server the tab leaves, stopped or kept ----------------------------------

OTHER = "http://127.0.0.1:8722/"


class TestTheKeptChoice:
    def test_none_kept_asks(self, monkeypatch: pytest.MonkeyPatch) -> None:
        client = create_shell(_server(monkeypatch)).test_client()
        assert client.get("/api/open-elsewhere").get_json() == {"choice": "ask"}

    @pytest.mark.parametrize("choice", ["stop", "keep", "ask"])
    def test_a_choice_is_kept_in_the_state_folder(
        self, monkeypatch: pytest.MonkeyPatch, state: Path, choice: str
    ) -> None:
        client = create_shell(_server(monkeypatch)).test_client()
        assert client.post("/api/open-elsewhere", json={"choice": choice}).get_json() == {"choice": choice}
        assert client.get("/api/open-elsewhere").get_json() == {"choice": choice}
        assert json.loads((state / "open-elsewhere.json").read_text()) == {"choice": choice}

    def test_another_word_is_refused_and_nothing_is_kept(self, monkeypatch: pytest.MonkeyPatch, state: Path) -> None:
        response = (
            create_shell(_server(monkeypatch)).test_client().post("/api/open-elsewhere", json={"choice": "maybe"})
        )
        assert response.status_code == 400
        assert response.get_json() == {"error": "the choice is stop, keep or ask — got 'maybe'"}
        assert not (state / "open-elsewhere.json").exists()

    @pytest.mark.parametrize("kept", ["{not json", '["stop"]', '{"choice": "maybe"}'])
    def test_a_record_that_cannot_be_read_asks(self, monkeypatch: pytest.MonkeyPatch, state: Path, kept: str) -> None:
        state.mkdir(parents=True, exist_ok=True)
        (state / "open-elsewhere.json").write_text(kept)
        assert create_shell(_server(monkeypatch)).test_client().get("/api/open-elsewhere").get_json() == {
            "choice": "ask"
        }


@contextmanager
def _page_on_the_list(
    tmp_path: Path, running: List[Dict[str, Any]], owns_its_stop: bool = True
) -> Iterator[Tuple[Any, int]]:
    """A page of a server with no file, its list holding ``workspace.yaml`` titled ``rfuav`` — which the server on
    8722 shows — and that server's page answered by the test."""
    one = _file(tmp_path, "workspace.yaml", title="rfuav")
    serving.remember(DEMO_SPEC, f"file:{one}")
    running.append({"host": "127.0.0.1", "port": 8722, "path": one})
    with serving_app(DemoWorkspace()) as (_app, socket_server, server):
        server._ends_on_sigterm = owns_its_stop
        with chromium_page(f"http://127.0.0.1:{socket_server.server_port}/") as page:
            page.route(OTHER, lambda route: route.fulfill(body="<title>the other server</title>"))
            page.wait_for_selector(".portail-recent-item")
            yield page, socket_server.server_port


class TestLeavingForTheServerThatShowsIt:
    def test_the_question_names_the_workspace_the_other_server_and_this_one(
        self, tmp_path: Path, running: List[Any], stopped: threading.Event  # noqa: F811 - the fixture imported above
    ) -> None:
        with _page_on_the_list(tmp_path, running) as (page, port):
            page.click(".portail-recent-item")
            page.wait_for_selector("dialog.portail-elsewhere[open]")
            text = page.inner_text("dialog.portail-elsewhere")
            assert "rfuav is already open in another demoapp" in text
            assert OTHER in text
            assert f"Stop this demoapp (port {port}) when you go there?" in text
            assert "Remember my choice" in text

    def test_keep_goes_there_and_stops_nothing(
        self,
        tmp_path: Path,
        running: List[Any],
        stopped: threading.Event,  # noqa: F811 - the fixture imported above
        state: Path,
    ) -> None:
        with _page_on_the_list(tmp_path, running) as (page, _port):
            page.click(".portail-recent-item")
            page.click(".portail-elsewhere-keep")
            page.wait_for_url(OTHER)
        assert not stopped.is_set()
        assert not (state / "open-elsewhere.json").exists(), "nothing is kept unless asked"

    def test_stop_stops_this_server_and_goes_there(
        self, tmp_path: Path, running: List[Any], stopped: threading.Event  # noqa: F811 - the fixture imported above
    ) -> None:
        with _page_on_the_list(tmp_path, running) as (page, _port):
            page.click(".portail-recent-item")
            page.click(".portail-elsewhere-stop")
            page.wait_for_url(OTHER)
            assert stopped.wait(timeout=10)

    def test_esc_stays_here_and_stops_nothing(
        self, tmp_path: Path, running: List[Any], stopped: threading.Event  # noqa: F811 - the fixture imported above
    ) -> None:
        with _page_on_the_list(tmp_path, running) as (page, port):
            page.click(".portail-recent-item")
            page.wait_for_selector("dialog.portail-elsewhere[open]")
            page.keyboard.press("Escape")
            page.wait_for_selector("dialog.portail-elsewhere", state="detached")
            assert page.url == f"http://127.0.0.1:{port}/"
            assert page.query_selector(".portail-recent-item") is not None
        assert not stopped.is_set()

    @pytest.mark.parametrize(
        ("button", "kept"), [(".portail-elsewhere-stop", "stop"), (".portail-elsewhere-keep", "keep")]
    )
    def test_remember_keeps_the_choice(
        self,
        tmp_path: Path,
        running: List[Any],
        stopped: threading.Event,  # noqa: F811 - the fixture imported above
        state: Path,
        button: str,
        kept: str,
    ) -> None:
        with _page_on_the_list(tmp_path, running) as (page, _port):
            page.click(".portail-recent-item")
            page.check(".portail-elsewhere-remember")
            page.click(button)
            page.wait_for_url(OTHER)
        assert json.loads((state / "open-elsewhere.json").read_text()) == {"choice": kept}

    def test_a_kept_stop_goes_without_asking_and_stops_this_server(
        self, tmp_path: Path, running: List[Any], stopped: threading.Event  # noqa: F811 - the fixture imported above
    ) -> None:
        serving.keep_open_elsewhere_choice(DEMO_SPEC, "stop")
        with _page_on_the_list(tmp_path, running) as (page, _port):
            page.click(".portail-recent-item")
            page.wait_for_url(OTHER)  # no question: nothing is clicked after the item
            assert stopped.wait(timeout=10)

    def test_a_kept_keep_goes_without_asking_and_stops_nothing(
        self, tmp_path: Path, running: List[Any], stopped: threading.Event  # noqa: F811 - the fixture imported above
    ) -> None:
        serving.keep_open_elsewhere_choice(DEMO_SPEC, "keep")
        with _page_on_the_list(tmp_path, running) as (page, _port):
            page.click(".portail-recent-item")
            page.wait_for_url(OTHER)
        assert not stopped.is_set()

    def test_a_server_that_cannot_stop_itself_asks_nothing_and_goes_there(
        self, tmp_path: Path, running: List[Any], stopped: threading.Event  # noqa: F811 - the fixture imported above
    ) -> None:
        serving.keep_open_elsewhere_choice(DEMO_SPEC, "stop")
        with _page_on_the_list(tmp_path, running, owns_its_stop=False) as (page, _port):
            page.click(".portail-recent-item")
            page.wait_for_url(OTHER)
        assert not stopped.is_set()

    def test_nothing_kept_says_nothing_under_the_list(self, tmp_path: Path, running: List[Any]) -> None:
        with _page_on_the_list(tmp_path, running) as (page, _port):
            assert page.query_selector(".portail-recent-elsewhere") is None

    @pytest.mark.parametrize(("kept", "said"), [("stop", "this one stops"), ("keep", "this one keeps running")])
    def test_a_kept_choice_is_said_under_the_list_and_ask_me_again_forgets_it(
        self, tmp_path: Path, running: List[Any], state: Path, kept: str, said: str
    ) -> None:
        serving.keep_open_elsewhere_choice(DEMO_SPEC, kept)
        with _page_on_the_list(tmp_path, running) as (page, _port):
            line = page.wait_for_selector(".portail-recent-elsewhere")
            assert line.inner_text().startswith(f"A workspace open in another demoapp: {said} when you go there")
            page.click(".portail-recent-ask-again")
            page.wait_for_selector(".portail-recent-elsewhere", state="detached")
        assert json.loads((state / "open-elsewhere.json").read_text()) == {"choice": "ask"}
