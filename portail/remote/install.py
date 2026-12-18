"""The queue's server and a worker installed as a SERVICE of this machine's user: a launchd agent on macOS, a systemd
user unit on Linux — started at login, started again when it ends (``portail server install``, ``portail worker
install``).

A unit names its commands by their full path, so it runs the same whatever the service's ``PATH``; Prefect's own folder
is put first on it, for the commands Prefect starts. Windows has neither and is refused in words."""

import os
import platform
import plistlib
import shlex
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import List, Mapping, Optional, Sequence

from loggair import get_logger

from portail.remote import RemoteError
from portail.remote.prefect_queue import portail_command

logger = get_logger(__name__)

#: The server's name as a launchd label and as a systemd unit; a worker's is ``portail.worker.<pool>``.
SERVER = "portail.prefect-server"
WORKER = "portail.worker"
#: How long a service that ended is waited for before it is started again (s): a worker refused because Prefect is
#: not up yet is not started again at once.
THROTTLE_S = 30


@dataclass(frozen=True)
class Unit:
    """One service: its label, the file it is written to, that file's text, the system it is for and the folder
    launchd writes its output to."""

    label: str
    path: Path
    text: str
    system: str
    logs: Path

    @property
    def name(self) -> str:
        """Its systemd name (``portail-prefect-server.service``)."""
        return f"{self.label.replace('.', '-')}.service"


def server_unit(
    prefect: str, *, host: str, port: int, home: Optional[Path] = None, system: Optional[str] = None
) -> Unit:
    """Prefect's server on ``host:port``, its database under ``~/.portail/prefect``, telemetry off."""
    home = Path(home) if home is not None else Path.home()
    command = _found(prefect)
    env = {
        "PREFECT_HOME": str(home / ".portail" / "prefect"),
        "PREFECT_SERVER_ANALYTICS_ENABLED": "false",
        "DO_NOT_TRACK": "1",
    }
    argv = [command, "server", "start", "--host", host, "--port", str(port)]
    return _unit(SERVER, "Prefect's server: the queue of portail's remote jobs", argv, env, command, home, system)


def worker_unit(
    prefect: str,
    *,
    pool: str,
    name: str,
    limit: int,
    cache: Path,
    cache_max: str,
    settings: Path,
    home: Optional[Path] = None,
    system: Optional[str] = None,
) -> Unit:
    """``portail worker start`` on ``pool`` with these options; Prefect's command by its full path."""
    home = Path(home) if home is not None else Path.home()
    command = _found(prefect)
    argv = [portail_command(), "worker", "start", "--pool", pool]
    argv += ["--name", name] if name else []
    argv += ["--limit", str(limit), "--cache", str(Path(cache).expanduser()), "--cache-max", cache_max]
    argv += ["--settings", str(Path(settings).expanduser()), "--prefect", command]
    return _unit(f"{WORKER}.{pool}", f"portail's worker in pool {pool}", argv, {}, command, home, system)


def install(unit: Unit) -> None:
    """``unit`` written and (re)started: launchd's agent booted out and in again, systemd's unit enabled and restarted.

    Raises:
        RemoteError: the load refused, with what it said.
    """
    unit.path.parent.mkdir(parents=True, exist_ok=True)
    unit.logs.mkdir(parents=True, exist_ok=True)
    unit.path.write_text(unit.text, encoding="utf-8")
    if unit.system == "Darwin":
        domain = f"gui/{os.getuid()}"
        subprocess.run(["launchctl", "bootout", f"{domain}/{unit.label}"], capture_output=True, text=True)
        _ran(["launchctl", "bootstrap", domain, str(unit.path)])
    else:
        _ran(["systemctl", "--user", "daemon-reload"])
        _ran(["systemctl", "--user", "enable", unit.name])
        _ran(["systemctl", "--user", "restart", unit.name])
    logger.info(f"{unit.label} installed: {unit.path}")


def removal(unit: Unit) -> str:
    """The commands that take ``unit`` away again, as one line to show."""
    if unit.system == "Darwin":
        return f"launchctl bootout gui/{os.getuid()}/{unit.label} && rm {shlex.quote(str(unit.path))}"
    return f"systemctl --user disable --now {unit.name} && rm {shlex.quote(str(unit.path))}"


# --- inside -----------------------------------------------------------------------------------------------------


def _found(prefect: str) -> str:
    command = shutil.which(prefect)
    if command is None:
        raise RemoteError(
            f"no `{prefect}` command here — install Prefect in its own environment (uv tool install prefect) and "
            "name its command with --prefect"
        )
    return str(Path(command).absolute())


def _unit(
    label: str,
    title: str,
    argv: Sequence[str],
    env: Mapping[str, str],
    prefect: str,
    home: Path,
    system: Optional[str],
) -> Unit:
    system = system or platform.system()
    logs = home / ".portail" / "logs"
    path_env = os.pathsep.join([str(Path(prefect).parent), "/usr/local/bin", "/usr/bin", "/bin"])
    every = {**env, "PATH": path_env}
    if system == "Darwin":
        log = str(logs / f"{label}.log")
        said = {
            "Label": label,
            "ProgramArguments": list(argv),
            "EnvironmentVariables": every,
            "RunAtLoad": True,
            "KeepAlive": True,
            "ThrottleInterval": THROTTLE_S,
            "StandardOutPath": log,
            "StandardErrorPath": log,
        }
        text = plistlib.dumps(said).decode("utf-8")
        return Unit(label, home / "Library" / "LaunchAgents" / f"{label}.plist", text, system, logs)
    if system == "Linux":
        lines = [
            "[Unit]",
            f"Description={title}",
            "After=network-online.target",
            "",
            "[Service]",
            f"ExecStart={shlex.join(argv)}",
            *(f'Environment="{key}={value}"' for key, value in every.items()),
            "Restart=always",
            f"RestartSec={THROTTLE_S}",
            "",
            "[Install]",
            "WantedBy=default.target",
            "",
        ]
        name = f"{label.replace('.', '-')}.service"
        return Unit(label, home / ".config" / "systemd" / "user" / name, "\n".join(lines), system, logs)
    raise RemoteError(
        f"installing a service on {system} is not supported yet (launchd on macOS, systemd on Linux); on Windows "
        "start it by hand"
    )


def _ran(argv: List[str]) -> None:
    done = subprocess.run(argv, capture_output=True, text=True)
    if done.returncode:
        said = (done.stderr or done.stdout or "").strip()
        raise RemoteError(f"`{shlex.join(argv)}` failed ({done.returncode}): {said}")


__all__ = ["SERVER", "THROTTLE_S", "Unit", "WORKER", "install", "removal", "server_unit", "worker_unit"]
