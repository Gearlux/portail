"""One job run on a worker, end to end (``portail worker run <job folder URL>``).

A JOB is a folder in a store: ``job.json`` and ``bundle/``. ``job.json`` says::

    {"argv": ["<command>", "{bundle}", "--out", "{out}"],     # {bundle} and {out}: the local folders
     "manifest": {"files": [{"file": "$DATA_ROOT#…", "size": …, "mtime": …}]},
     "last": "done.json"}                                      # the result's file written last

:func:`run` fetches the bundle, holds the manifest in the worker's :class:`Cache` (each root set to the cache's copy in
the command's environment), runs the command, and while it runs copies the command's ``progress.json`` to the job
folder and a ``stop`` mark from the job folder into the command's ``out`` folder. It puts ``out`` back as ``result/``
(``last`` written last) when the command exits 0, and ``output.log`` (what the command printed) whatever the exit;
``ended.json`` (``exit``, ``stop_asked``, ``error``) is written last of all.

The exit codes are the command's own; :data:`REFUSED` (1) is a job that could not start, :data:`STOPPED` (3) one a
stop ended — a command a worker runs exits 3 when a ``stop`` mark stopped it.
"""

import json
import os
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from loggair import get_logger

from portail.remote import RemoteError
from portail.remote.cache import Cache, named
from portail.remote.store import Store

logger = get_logger(__name__)

JOB, BUNDLE, RESULT = "job.json", "bundle", "result"
PROGRESS, STOP, ENDED, OUTPUT = "progress.json", "stop", "ended.json", "output.log"
#: The worker's beat while it runs an attempt: ``{"attempt": <id>, "beat": <n>}``, written every ``look_s``.
ALIVE = "alive"
#: Which attempt the job folder is run as: ``{"flow_run": <id>, …}``, written by whoever submitted it.
RUN = "run.json"
REFUSED, STOPPED, REPLACED = 1, 3, 4
LOOK_S = 10.0
LAST_LINES = 20


def run(
    job: Store,
    cache: Cache,
    origins: Mapping[str, Store],
    *,
    look_s: float = LOOK_S,
    scratch: Optional[Path] = None,
    origins_from: str = "",
    attempt: Optional[str] = None,
) -> int:
    """The job in folder ``job`` run here; returns the exit it ended with (also kept in ``ended.json``).

    Args:
        job: The job's folder.
        cache: This worker's cache.
        origins: Each root's origin, ``{"DATA_ROOT": Store(...)}``.
        look_s: How often the progress and a stop mark are looked at while the command runs.
        scratch: Where the bundle and ``out`` are kept; a temporary folder, taken away after, when ``None``.
        origins_from: Where ``origins`` were read, named when a root has none.
        attempt: The attempt this run is (a queue's run id): it beats in ``alive`` while it runs, and once ``run.json``
            names another attempt it was given up — it puts nothing back and answers :data:`REPLACED`.
    """
    work = Path(scratch) if scratch is not None else Path(tempfile.mkdtemp(prefix="portail-job-"))
    beating = _Beat(job, attempt, look_s) if attempt is not None else None
    before = _on_sigterm()
    try:
        return _run(job, cache, origins, look_s, work, origins_from, attempt)
    except _Replaced as exc:
        logger.warning(f"{job!r}: {exc}; nothing is put back")
        return REPLACED
    except _Ended:
        logger.warning(f"{job!r}: ended by SIGTERM (the queue cancelled it)")
        _ended(job, STOPPED, "stopped: ended by the queue", stop_asked=True)
        return STOPPED
    except RemoteError as exc:
        logger.error(f"{job!r}: {exc}")
        _ended(job, REFUSED, str(exc), stop_asked=False)
        return REFUSED
    except Exception as exc:  # noqa: BLE001 - a job never ends without its ended.json
        logger.exception(f"{job!r}: {exc}")
        _ended(job, REFUSED, f"{type(exc).__name__}: {exc}", stop_asked=False)
        return REFUSED
    finally:
        if before is not None:
            signal.signal(signal.SIGTERM, before)
        if beating is not None:
            beating.end()
        if scratch is None:
            shutil.rmtree(work, ignore_errors=True)


class _Ended(BaseException):
    """SIGTERM: the queue ended this run (a cancel); raised where the run stands."""


def _on_sigterm() -> Any:
    """SIGTERM raises :class:`_Ended` in this thread while a job runs; answers the handler it replaced (``None``
    off the main thread, where no handler can be set)."""
    if threading.current_thread() is not threading.main_thread():
        return None

    def ended(number: int, frame: Any) -> None:
        raise _Ended()

    return signal.signal(signal.SIGTERM, ended)


class _Replaced(RemoteError):
    """The job folder is run as another attempt now."""


class _Beat:
    """``alive`` written every ``look_s`` from a thread of its own, through a store of its own."""

    def __init__(self, job: Store, attempt: str, look_s: float) -> None:
        self._job, self._attempt, self._look_s = job.copy(), attempt, look_s
        self._ended = threading.Event()
        self._beat()
        self._thread = threading.Thread(target=self._go, name="portail-worker-alive", daemon=True)
        self._thread.start()

    def _beat(self, number: int = 0) -> None:
        try:
            self._job.write_text(ALIVE, json.dumps({"attempt": self._attempt, "beat": number}))
        except (OSError, RemoteError) as exc:
            logger.warning(f"{self._job!r}: {ALIVE} could not be written ({exc})")

    def _go(self) -> None:
        number = 0
        while not self._ended.wait(self._look_s):
            number += 1
            self._beat(number)

    def end(self) -> None:
        self._ended.set()
        self._thread.join(self._look_s + 30)


def _still(job: Store, attempt: Optional[str]) -> None:
    """Raises :class:`_Replaced` once ``run.json`` names an attempt other than ``attempt``."""
    if attempt is None or not job.exists(RUN):
        return
    named = str(json.loads(job.read_text(RUN)).get("flow_run", ""))
    if named != attempt:
        raise _Replaced(f"this was attempt {attempt}, and the job is run as {named} now")


def _run(
    job: Store,
    cache: Cache,
    origins: Mapping[str, Store],
    look_s: float,
    work: Path,
    origins_from: str,
    attempt: Optional[str],
) -> int:
    _still(job, attempt)
    try:
        said = json.loads(job.read_text(JOB))
    except ValueError as exc:
        raise RemoteError(f"{job.url}: {JOB} is no JSON ({exc})") from exc
    argv = said.get("argv")
    if not isinstance(argv, list) or not argv:
        raise RemoteError(f"{job.url}: {JOB} names no command (argv)")
    manifest = said.get("manifest") or {}
    for root in sorted({named(entry)[0] for entry in manifest.get("files", []) if entry.get("size") is not None}):
        if root not in origins:
            where = f" — name one under `origin:` in {origins_from}" if origins_from else ""
            raise RemoteError(f"no origin for ${root}{where}")
    bundle = job.get_folder(BUNDLE, work / "bundle")
    out = work / "out"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    looked = [0.0]

    def fetching(done: int, total: int, message: str) -> None:
        if done in (0, total) or time.monotonic() - looked[0] >= look_s:
            looked[0] = time.monotonic()
            job.write_text(
                PROGRESS, json.dumps({"phase": "fetching", "done": done, "total": total, "message": message})
            )

    with cache.holding(manifest, origins, told=fetching) as roots:
        if job.exists(STOP):
            _ended(job, STOPPED, "stopped before it ran", stop_asked=True)
            return STOPPED
        command = [str(word).replace("{bundle}", str(bundle)).replace("{out}", str(out)) for word in argv]
        log = work / OUTPUT
        logger.info(f"{job!r}: running {command[0]}")
        with open(log, "wb") as output:
            process = subprocess.Popen(command, env={**os.environ, **roots}, stdout=output, stderr=subprocess.STDOUT)
            try:
                stop_asked = _follow(job, process, out, look_s)
            except _Ended:
                _end(process)
                job.put_file(log, OUTPUT)
                raise
        code = int(process.returncode)
    _still(job, attempt)
    _copy_progress(job, out, [None])
    if code == 0:
        job.put_folder(out, RESULT, last=said.get("last"))
    job.put_file(log, OUTPUT)
    error = "" if code == 0 else _last_lines(log) or f"the command exited {code}"
    _ended(job, code, error, stop_asked=stop_asked)
    return code


def _end(process: "subprocess.Popen[bytes]") -> None:
    """The command ended: SIGTERM, then SIGKILL after a while."""
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def _follow(job: Store, process: "subprocess.Popen[bytes]", out: Path, look_s: float) -> bool:
    """The command waited for, its progress copied and a stop passed on every ``look_s``; whether a stop was asked."""
    copied: List[Optional[str]] = [None]
    stop_asked = False
    while True:
        try:
            process.wait(timeout=look_s)
            return stop_asked
        except subprocess.TimeoutExpired:
            pass
        try:
            _copy_progress(job, out, copied)
            if not stop_asked and job.exists(STOP):
                stop_asked = True
                (out / STOP).write_text("", encoding="utf-8")
                logger.info(f"{job!r}: a stop was asked")
        except (OSError, RemoteError) as exc:  # the store out of reach a while: the command goes on
            logger.warning(f"{job!r}: the job folder cannot be reached ({exc})")


def _copy_progress(job: Store, out: Path, copied: List[Optional[str]]) -> None:
    try:
        text = (out / PROGRESS).read_text(encoding="utf-8")
    except OSError:
        return
    if text != copied[0]:
        job.write_text(PROGRESS, text)
        copied[0] = text


def _last_lines(log: Path) -> str:
    try:
        lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    return "\n".join(line for line in lines[-LAST_LINES:] if line.strip())


def _ended(job: Store, code: int, error: str, *, stop_asked: bool) -> None:
    try:
        job.write_text(ENDED, json.dumps({"exit": code, "stop_asked": stop_asked, "error": error, "at": time.time()}))
    except (OSError, RemoteError) as exc:
        logger.error(f"{job!r}: {ENDED} could not be written ({exc})")


def compute_config(path: Path) -> Dict[str, Any]:
    """A worker's settings (``~/.portail/compute.yaml``): ``origin: {ROOT: url}`` and ``known_hosts: <file>``; none
    for a file that is not there."""
    import yaml

    try:
        said = yaml.safe_load(Path(path).expanduser().read_text(encoding="utf-8")) or {}
    except FileNotFoundError:
        return {}
    if not isinstance(said, dict):
        raise RemoteError(f"{path}: a worker's settings are a mapping (origin:, known_hosts:)")
    return said


__all__ = [
    "ALIVE",
    "REPLACED",
    "RUN",
    "ENDED",
    "JOB",
    "LOOK_S",
    "OUTPUT",
    "PROGRESS",
    "REFUSED",
    "RESULT",
    "STOP",
    "STOPPED",
    "compute_config",
    "run",
]
