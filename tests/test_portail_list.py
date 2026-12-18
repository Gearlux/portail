"""``portail list``: every installed app built on portail, and the servers each runs right now.

An app names its :class:`~portail.spec.AppSpec` under the ``portail.apps`` entry points; ``portail list`` loads each
and asks it exactly as ``<name> list`` does (``serving.running_servers``), so it names no app itself.
"""

import sys
import tomllib
from importlib.metadata import EntryPoint
from pathlib import Path
from typing import Any, Dict, List

from portail import cli, serving

PROJECT = Path(__file__).resolve().parents[1]

DEMO = EntryPoint("demoapp", "tests.demo_cli:DEMO_SPEC", "portail.apps")
FOLDER = EntryPoint("folderapp", "tests.demo_folder_cli:FOLDER_SPEC", "portail.apps")


def installed(monkeypatch: Any, *entries: EntryPoint) -> None:
    """The ``portail.apps`` entry points the machine has: ``entries``, and nothing else."""

    def entry_points(*, group: str) -> List[EntryPoint]:
        assert group == "portail.apps"
        return list(entries)

    monkeypatch.setattr(cli, "entry_points", entry_points)


def running(monkeypatch: Any, servers: Dict[str, List[Dict[str, Any]]]) -> None:
    """What each app's live probe finds, by the app's name — none for an app not named."""
    monkeypatch.setattr(serving, "running_servers", lambda spec: servers.get(spec.name, []))


def portail_list(monkeypatch: Any) -> None:
    """Run ``portail list`` on its own command line."""
    from liquifai.context import set_context

    set_context(None)
    monkeypatch.setattr(sys, "argv", ["portail", "list"])
    cli.app.run()


def test_every_running_server_is_listed_under_its_app(monkeypatch: Any, capsys: Any) -> None:
    installed(monkeypatch, DEMO, FOLDER)
    running(
        monkeypatch,
        {
            "demoapp": [
                {"host": "127.0.0.1", "port": 8787, "label": "/home/me/first.workspace.yaml"},
                {"host": "127.0.0.1", "port": 8788, "label": "the detection type workspace"},
            ],
            "folderapp": [{"host": "127.0.0.1", "port": 8795, "label": "/home/me/graphs"}],
        },
    )
    portail_list(monkeypatch)
    assert capsys.readouterr().out == (
        "demoapp    8787  /home/me/first.workspace.yaml  http://127.0.0.1:8787\n"
        "demoapp    8788  the detection type workspace  http://127.0.0.1:8788\n"
        "folderapp  8795  /home/me/graphs  http://127.0.0.1:8795\n"
    )


def test_an_app_running_nothing_says_so(monkeypatch: Any, capsys: Any) -> None:
    installed(monkeypatch, DEMO, FOLDER)
    running(monkeypatch, {"folderapp": [{"host": "127.0.0.1", "port": 8795, "label": "/home/me/graphs"}]})
    portail_list(monkeypatch)
    assert capsys.readouterr().out == (
        "demoapp    not running\n" "folderapp  8795  /home/me/graphs  http://127.0.0.1:8795\n"
    )


def test_the_apps_are_listed_by_name_whatever_order_they_were_installed_in(monkeypatch: Any, capsys: Any) -> None:
    installed(monkeypatch, FOLDER, DEMO)
    running(monkeypatch, {})
    portail_list(monkeypatch)
    assert capsys.readouterr().out == "demoapp    not running\nfolderapp  not running\n"


def test_an_app_server_line_is_the_one_its_own_list_prints(monkeypatch: Any, capsys: Any) -> None:
    servers = {"demoapp": [{"host": "10.0.0.5", "port": 9001, "label": "the x type workspace"}]}
    running(monkeypatch, servers)
    from tests.conftest import run

    run(["list"], monkeypatch)
    own = capsys.readouterr().out
    installed(monkeypatch, DEMO)
    portail_list(monkeypatch)
    assert capsys.readouterr().out == f"demoapp  {own}"


def test_no_app_installed_says_how_an_app_is_found(monkeypatch: Any, capsys: Any) -> None:
    installed(monkeypatch)
    portail_list(monkeypatch)
    assert capsys.readouterr().out == (
        "no app built on portail is installed — an app names its AppSpec under the `portail.apps` entry points\n"
    )


def test_an_app_whose_spec_does_not_load_is_named_and_the_others_still_listed(monkeypatch: Any, capsys: Any) -> None:
    broken = EntryPoint("brokenapp", "tests.no_such_module:SPEC", "portail.apps")
    installed(monkeypatch, broken, DEMO)
    running(monkeypatch, {})
    portail_list(monkeypatch)
    assert capsys.readouterr().out == (
        "brokenapp  could not load tests.no_such_module:SPEC: No module named 'tests.no_such_module'\n"
        "demoapp    not running\n"
    )


def test_an_entry_point_that_is_no_app_spec_is_named_and_the_others_still_listed(monkeypatch: Any, capsys: Any) -> None:
    odd = EntryPoint("oddapp", "tests.demo_cli:DEMO_PORT", "portail.apps")
    installed(monkeypatch, DEMO, odd)
    running(monkeypatch, {})
    portail_list(monkeypatch)
    assert capsys.readouterr().out == ("demoapp  not running\n" "oddapp   tests.demo_cli:DEMO_PORT is no AppSpec\n")


def test_portail_s_commands_are_list_pools_and_the_worker_and_pool_groups() -> None:
    assert set(cli.app._commands) == {"list", "pools"}
    assert set(cli.app._sub_apps) == {"worker", "pool", "server"}
    assert set(cli.worker_app._commands) == {"run", "start", "install"} and set(cli.pool_app._commands) == {"create"}
    assert set(cli.server_app._commands) == {"install"}
    assert "Every running server of every installed app" in str(cli.app._commands["list"].__doc__)


def test_the_portail_command_is_installed_with_its_completion() -> None:
    project = tomllib.loads((PROJECT / "pyproject.toml").read_text())["project"]
    assert project["scripts"]["portail"] == "portail.cli:main"
    assert project["entry-points"]["liquifai.apps"]["portail"] == "portail.cli:app"


def test_an_app_reads_every_installed_apps_spec_by_name_one_that_does_not_load_left_out(monkeypatch: Any) -> None:
    broken = EntryPoint("broken", "tests.no_such_module:SPEC", "portail.apps")
    no_spec = EntryPoint("nospec", "tests.demo_cli:KEPT", "portail.apps")
    monkeypatch.setattr(serving, "entry_points", lambda *, group: [FOLDER, broken, no_spec, DEMO])

    assert [spec.name for spec in serving.app_specs()] == ["demoapp", "folderapp"]
