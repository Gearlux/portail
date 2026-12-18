"""INSTALLING THE QUEUE'S SERVER AND A WORKER as a service of this machine's user: a launchd agent on macOS, a systemd
user unit on Linux, each restarted when it ends and started at login. Only the unit's text and the commands that load it
are checked here: ``launchctl`` and ``systemctl`` are stand-ins that record what they were asked."""

import plistlib
import subprocess
from pathlib import Path
from typing import Any, List

import pytest

from portail.remote import RemoteError
from portail.remote import install as installing


@pytest.fixture
def asked(monkeypatch: pytest.MonkeyPatch) -> List[List[str]]:
    said: List[List[str]] = []

    def run(argv: List[str], **kwargs: Any) -> "subprocess.CompletedProcess[str]":
        said.append(list(argv))
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(installing.subprocess, "run", run)
    return said


@pytest.fixture
def prefect(tmp_path: Path) -> Path:
    command = tmp_path / "env" / "bin" / "prefect"
    command.parent.mkdir(parents=True)
    command.write_text("#!/bin/sh\n")
    command.chmod(0o755)
    return command


def _server(home: Path, prefect: Path, system: str) -> installing.Unit:
    return installing.server_unit(str(prefect), host="0.0.0.0", port=4200, home=home, system=system)


class TestTheServer:
    def test_on_macos_a_launchd_agent_kept_alive(self, tmp_path: Path, prefect: Path) -> None:
        unit = _server(tmp_path, prefect, "Darwin")
        assert unit.path == tmp_path / "Library" / "LaunchAgents" / "portail.prefect-server.plist"
        said = plistlib.loads(unit.text.encode())
        assert said["Label"] == "portail.prefect-server"
        assert said["ProgramArguments"] == [str(prefect), "server", "start", "--host", "0.0.0.0", "--port", "4200"]
        assert said["KeepAlive"] is True and said["RunAtLoad"] is True
        assert said["EnvironmentVariables"]["PREFECT_HOME"] == str(tmp_path / ".portail" / "prefect")
        assert said["EnvironmentVariables"]["PREFECT_SERVER_ANALYTICS_ENABLED"] == "false"
        assert said["StandardOutPath"] == str(tmp_path / ".portail" / "logs" / "portail.prefect-server.log")

    def test_on_linux_a_systemd_user_unit_restarted_always(self, tmp_path: Path, prefect: Path) -> None:
        unit = _server(tmp_path, prefect, "Linux")
        assert unit.path == tmp_path / ".config" / "systemd" / "user" / "portail-prefect-server.service"
        assert f"ExecStart={prefect} server start --host 0.0.0.0 --port 4200" in unit.text
        assert "Restart=always" in unit.text and "WantedBy=default.target" in unit.text
        assert f'Environment="PREFECT_HOME={tmp_path / ".portail" / "prefect"}"' in unit.text

    def test_windows_is_refused_in_words(self, tmp_path: Path, prefect: Path) -> None:
        with pytest.raises(RemoteError, match="Windows"):
            _server(tmp_path, prefect, "Windows")

    def test_a_prefect_command_not_found_is_refused_naming_how_to_install_it(self, tmp_path: Path) -> None:
        with pytest.raises(RemoteError, match="uv tool install prefect"):
            installing.server_unit("no-such-prefect", host="0.0.0.0", port=4200, home=tmp_path, system="Darwin")


class TestTheWorker:
    def test_runs_portail_worker_start_with_its_options(self, tmp_path: Path, prefect: Path) -> None:
        unit = installing.worker_unit(
            str(prefect),
            pool="gpu",
            name="box",
            limit=2,
            cache=tmp_path / "cache",
            cache_max="500G",
            settings=tmp_path / "compute.yaml",
            home=tmp_path,
            system="Darwin",
        )
        said = plistlib.loads(unit.text.encode())
        assert said["Label"] == "portail.worker.gpu"
        command = said["ProgramArguments"]
        assert command[1:] == [
            "worker",
            "start",
            "--pool",
            "gpu",
            "--name",
            "box",
            "--limit",
            "2",
            "--cache",
            str(tmp_path / "cache"),
            "--cache-max",
            "500G",
            "--settings",
            str(tmp_path / "compute.yaml"),
            "--prefect",
            str(prefect),
        ]
        assert Path(command[0]).name == "portail"
        assert said["ThrottleInterval"] >= 30, "a worker refused at start (Prefect not up yet) is not hammered"


class TestInstalling:
    def test_on_macos_the_agent_is_written_then_loaded_afresh(
        self, tmp_path: Path, prefect: Path, asked: List[List[str]]
    ) -> None:
        unit = _server(tmp_path, prefect, "Darwin")
        installing.install(unit)
        assert unit.path.read_text() == unit.text
        domain = f"gui/{installing.os.getuid()}"
        assert asked == [
            ["launchctl", "bootout", f"{domain}/portail.prefect-server"],
            ["launchctl", "bootstrap", domain, str(unit.path)],
        ]
        assert (tmp_path / ".portail" / "logs").is_dir()

    def test_on_linux_the_unit_is_enabled_and_restarted(
        self, tmp_path: Path, prefect: Path, asked: List[List[str]]
    ) -> None:
        unit = _server(tmp_path, prefect, "Linux")
        installing.install(unit)
        assert asked == [
            ["systemctl", "--user", "daemon-reload"],
            ["systemctl", "--user", "enable", "portail-prefect-server.service"],
            ["systemctl", "--user", "restart", "portail-prefect-server.service"],
        ]

    def test_a_load_that_fails_is_refused_with_what_it_said(
        self, tmp_path: Path, prefect: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def run(argv: List[str], **kwargs: Any) -> "subprocess.CompletedProcess[str]":
            failing = argv[1] == "bootstrap"
            return subprocess.CompletedProcess(argv, 5 if failing else 0, "", "Bootstrap failed: 5" if failing else "")

        monkeypatch.setattr(installing.subprocess, "run", run)
        with pytest.raises(RemoteError, match="Bootstrap failed: 5"):
            installing.install(_server(tmp_path, prefect, "Darwin"))


class TestTheCommands:
    def test_print_only_shows_the_unit_and_installs_nothing(
        self, tmp_path: Path, prefect: Path, asked: List[List[str]], monkeypatch: pytest.MonkeyPatch, capsys: Any
    ) -> None:
        from portail import cli

        monkeypatch.setenv("HOME", str(tmp_path))
        cli.server_install(prefect=str(prefect), print_only=True)
        out = capsys.readouterr().out
        assert "<string>portail.prefect-server</string>" in out and asked == []
        assert not (tmp_path / "Library").exists() and not (tmp_path / ".config").exists()

    def test_worker_install_needs_a_pool(self, prefect: Path) -> None:
        from portail import cli

        with pytest.raises(SystemExit, match="--pool"):
            cli.worker_install(prefect=str(prefect), print_only=True)
