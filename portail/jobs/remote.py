"""REMOTE JOBS — a job whose work runs elsewhere: submitted to a RUNNER, followed, stopped, its result fetched.

A runner is anything that takes work and runs it on another machine — a queue with workers, a cluster, a cloud
launcher. :class:`Runner` is all a job asks of one: ``submit`` the work (a JSON-able mapping) and answer a HANDLE,
``poll`` how the run stands (:class:`Progress`), ``stop`` it, and ``fetch`` its result into a folder. portail ships
none; an app hands one in.

:meth:`portail.jobs.Jobs.start_remote` starts such a job: it is a job like any other on the page — its ``status``
stays ``running`` until it ended, so a page that tests ``running`` reads it as it reads a local one — and its
``phase`` says where the remote run stands: ``queued`` (no worker took it yet), ``fetching`` (its data is being
brought to the worker, or its result back), ``running``. ``""`` is a local job's.

The job's own thread follows the run (:func:`follow`): it polls every ``look_s``, steps the job with what the runner
says, asks the runner to stop once a stop was asked — the job is ``stopped`` only when the RUNNER says the run
stopped (§19: a job is stopped by its own work) —, and once the run is done fetches its result into ``into`` and
returns; ``finished`` then takes it from there. A runner that cannot be reached never ends the job: it keeps
running, saying since when. A failed run is a failed job, with the runner's words.

A running remote job is a line of :class:`Handles` (:data:`FILE`, in the workspace's folder), written as it is
submitted and dropped once it ended, however it ended. A server stopped while a run goes on leaves the line, and
the next one follows the run on from it (:meth:`portail.jobs.Jobs.reattach`): the run is never submitted twice.
"""

import json
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Protocol

from loggair import get_logger

from portail.jobs import Job, JobStopped

logger = get_logger(__name__)

#: The file a workspace's running remote jobs are lines of, in its folder.
FILE = "remote_jobs.jsonl"
#: How often a remote job asks its runner how the run stands, in seconds.
LOOK_S = 2.0
#: How many times a result is fetched before the job fails.
FETCH_TRIES = 3
#: Where a run that goes on stands: no worker took it yet, its data or its result is being moved, it works.
PHASES = ("queued", "fetching", "running")
#: How a run ended.
ENDINGS = ("done", "failed", "stopped")


@dataclass(frozen=True)
class Progress:
    """How a remote run stands, as its runner says it.

    Args:
        phase: One of :data:`PHASES` while it goes on, one of :data:`ENDINGS` once it ended.
        done: How many units it did, when it counts.
        total: How many there are, when known.
        message: What the page says; ``""`` keeps what it said before.
        error: Why it failed.
    """

    phase: str
    done: Optional[int] = None
    total: Optional[int] = None
    message: str = ""
    error: str = ""


class Runner(Protocol):
    """What a remote job asks of whatever runs its work elsewhere."""

    #: The runner's name: what a line of :class:`Handles` names it by, and what :meth:`Jobs.reattach` looks up.
    name: str

    def submit(self, work: Mapping[str, Any]) -> str:
        """Hand the run over and answer its handle — a string, kept in the handles file."""
        ...

    def poll(self, handle: str) -> Progress:
        """How the run stands; raises where the runner cannot be reached."""
        ...

    def stop(self, handle: str) -> None:
        """Ask the run to stop; it says it stopped through :meth:`poll`."""
        ...

    def fetch(self, handle: str, into: Path) -> None:
        """Bring the finished run's result into the folder ``into``."""
        ...


class RemoteFailed(RuntimeError):
    """A remote run that failed, could not be fetched or cannot be followed here: the job's error, in words."""


class Handles:
    """The running remote jobs of one workspace, a JSON line each in :data:`FILE`.

    Args:
        folder: Answers the workspace's folder, asked at each read and write (a never-saved workspace's folder moves
            once it is saved).
    """

    def __init__(self, folder: Callable[[], Path]) -> None:
        self._folder = folder
        self._lock = threading.Lock()

    @property
    def file(self) -> Path:
        return Path(self._folder()) / FILE

    def keep(self, line: Mapping[str, Any]) -> None:
        """Add a line: a remote job submitted."""
        with self._lock:
            file = self.file
            file.parent.mkdir(parents=True, exist_ok=True)
            with file.open("a", encoding="utf-8") as out:
                out.write(json.dumps(dict(line)) + "\n")

    def read(self) -> List[Dict[str, Any]]:
        """Every line, in the order kept; a line that does not read is logged and passed over."""
        with self._lock:
            return self._read()

    def drop(self, key: str, handle: str) -> None:
        """Take out the line of the run ``handle`` under ``key``: its job ended. A line already gone is no error."""
        with self._lock:
            lines = self._read()
            kept = [line for line in lines if not (line.get("key") == key and line.get("handle") == handle)]
            if len(kept) == len(lines):
                return
            file = self.file
            part = file.with_name(f".{file.name}.part")
            part.write_text("".join(json.dumps(line) + "\n" for line in kept), encoding="utf-8")
            part.replace(file)

    def _read(self) -> List[Dict[str, Any]]:
        try:
            text = self.file.read_text(encoding="utf-8")
        except FileNotFoundError:
            return []
        lines: List[Dict[str, Any]] = []
        for number, raw in enumerate(text.splitlines(), start=1):
            if not raw.strip():
                continue
            try:
                line = json.loads(raw)
            except ValueError:
                logger.warning(f"{self.file}: line {number} is no JSON and is passed over")
                continue
            if isinstance(line, dict):
                lines.append(line)
        return lines


def line_of(job: Job, runner: Runner, handle: str, kind: str, into: Path) -> Dict[str, Any]:
    """The line a running remote job is kept as: all a server started again needs to follow the run on."""
    return {
        "key": job.key,
        "title": job.title,
        "runner": runner.name,
        "handle": handle,
        "kind": kind,
        "into": str(into),
        "detail": dict(job.detail),
        "unit": job.unit,
        "total": job.total,
        "started": datetime.fromtimestamp(job.started).isoformat(timespec="seconds"),
    }


def follow(job: Job, runner: Runner, handle: str, into: Path, look_s: float = LOOK_S) -> Dict[str, Any]:
    """Follow the run ``handle`` until it ended — the work of a remote job, in the job's thread.

    Answers the job's result once the run is done and its result fetched into ``into``; raises :class:`JobStopped`
    once the runner says it stopped and :class:`RemoteFailed` once it says it failed or its result cannot be
    fetched. A stop asked of the job is passed on to the runner once.
    """
    asked = False
    unreachable: Optional[float] = None
    try:
        while True:
            if job.stop and not asked:
                try:
                    runner.stop(handle)
                    asked = True
                except Exception as exc:  # noqa: BLE001 - asked again at the next look
                    logger.warning(f"job {job.id} ({job.title}): {runner.name} was not told to stop: {exc}")
            try:
                progress = runner.poll(handle)
            except Exception as exc:  # noqa: BLE001 - a runner out of reach never ends the job
                if unreachable is None:
                    unreachable = time.time()
                since = datetime.fromtimestamp(unreachable).strftime("%H:%M")
                job.step(message=f"{runner.name} unreachable since {since} — {exc}")
                time.sleep(look_s)
                continue
            unreachable = None
            _told(job, progress)
            if progress.phase == "stopped":
                raise JobStopped(progress.message)
            if progress.phase == "failed":
                raise RemoteFailed(progress.error or progress.message or f"{runner.name} says the run failed")
            if progress.phase == "done":
                said = job.message
                job.phase = "fetching"
                _fetched(job, runner, handle, into, look_s)
                return {"message": progress.message or said or f"{job.title} done"}
            time.sleep(look_s)
    finally:
        job.phase = ""


def _told(job: Job, progress: Progress) -> None:
    """Step the job with what the runner said."""
    if progress.phase in PHASES:
        job.phase = progress.phase
    said: Dict[str, Any] = {}
    if progress.done is not None:
        said["done"] = progress.done
    if progress.total is not None:
        said["total"] = progress.total
    if progress.message:
        said["message"] = progress.message
    if said:
        job.step(**said)


def _fetched(job: Job, runner: Runner, handle: str, into: Path, look_s: float) -> None:
    """Fetch the result, :data:`FETCH_TRIES` times at most."""
    for tried in range(1, FETCH_TRIES + 1):
        try:
            runner.fetch(handle, into)
            return
        except Exception as exc:  # noqa: BLE001 - tried again, then the job's error
            logger.warning(f"job {job.id} ({job.title}): fetch {tried} of {FETCH_TRIES} failed: {exc}")
            if tried == FETCH_TRIES:
                raise RemoteFailed(f"the results could not be fetched: {exc}") from exc
            time.sleep(look_s)


def refused(why: str) -> Callable[[Job], Any]:
    """The work of a job that cannot be followed here: it fails at once, in words."""

    def work(job: Job) -> Any:
        raise RemoteFailed(why)

    return work


__all__ = [
    "ENDINGS",
    "FETCH_TRIES",
    "FILE",
    "Handles",
    "LOOK_S",
    "PHASES",
    "Progress",
    "RemoteFailed",
    "Runner",
    "follow",
    "line_of",
    "refused",
]
