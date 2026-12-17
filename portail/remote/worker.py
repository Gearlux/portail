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
import subprocess
import tempfile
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
REFUSED, STOPPED = 1, 3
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
) -> int:
    """The job in folder ``job`` run here; returns the exit it ended with (also kept in ``ended.json``).

    Args:
        job: The job's folder.
        cache: This worker's cache.
        origins: Each root's origin, ``{"DATA_ROOT": Store(...)}``.
        look_s: How often the progress and a stop mark are looked at while the command runs.
        scratch: Where the bundle and ``out`` are kept; a temporary folder, taken away after, when ``None``.
        origins_from: Where ``origins`` were read, named when a root has none.
    """
    work = Path(scratch) if scratch is not None else Path(tempfile.mkdtemp(prefix="portail-job-"))
    try:
        return _run(job, cache, origins, look_s, work, origins_from)
    except RemoteError as exc:
        logger.error(f"{job!r}: {exc}")
        _ended(job, REFUSED, str(exc), stop_asked=False)
        return REFUSED
    finally:
        if scratch is None:
            shutil.rmtree(work, ignore_errors=True)


def _run(job: Store, cache: Cache, origins: Mapping[str, Store], look_s: float, work: Path, origins_from: str) -> int:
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
            stop_asked = _follow(job, process, out, look_s)
        code = int(process.returncode)
    _copy_progress(job, out, [None])
    if code == 0:
        job.put_folder(out, RESULT, last=said.get("last"))
    job.put_file(log, OUTPUT)
    error = "" if code == 0 else _last_lines(log) or f"the command exited {code}"
    _ended(job, code, error, stop_asked=stop_asked)
    return code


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
