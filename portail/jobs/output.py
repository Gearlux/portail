"""A job's OUTPUT — every line it says, kept in a file of its own, and read back for the Jobs page.

A job of a :class:`LoggedJobs` keeps what it says in the file its ``log`` names (``None``: nothing kept): the lines
its work hands :func:`say` (a command it follows, line by line), the log lines its own thread writes at ``INFO`` and
above, and how it ended — ``done``, ``stopped`` or ``failed`` with the traceback. A job that said nothing has no
file, unless it failed. A command an app hands a terminal is copied into a file by ``tee`` (:func:`teed`): the
terminal shows it, and the file holds what it showed.

:func:`read` reads a file back as the page shows it: the last :data:`TAIL` lines, then what came since a byte
offset; a progress bar (``\\r``) as its last state, colours taken out, the line still being written as ``partial``.
:func:`lines_in` counts a file's lines, only the new bytes of a file that grew since it was counted.
"""

import re
import shlex
import threading
import traceback
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, Mapping, Optional, TextIO, Tuple

from portail.jobs import Job, Jobs, JobStopped

#: The lines read back first, and the bytes at the end of a file they are looked for in.
TAIL = 200
TAIL_BYTES = 256 * 1024
#: The log lines of a job's own thread that are kept, and how each is written.
LEVEL = "INFO"
FORMAT = "{time:HH:mm:ss} {level: <7} {message}"
#: A terminal's colour and cursor codes, taken out of what is read back.
_CODES = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")

#: The file a job's work names for it: ``log(job)`` → the file, or ``None`` for a job whose output is not kept.
Log = Callable[[Job], Optional[Path]]


def started_of(job: Job) -> str:
    """The time ``job`` started, as its state says it — what names its file with its key."""
    return datetime.fromtimestamp(job.started).isoformat(timespec="seconds")


class Output:
    """The file one job's output is kept in, made on its first line; every line is written whole and flushed, so the
    page reads it as it comes."""

    def __init__(self, file: Path) -> None:
        self.file = file
        self.said = False
        self._lock = threading.Lock()
        self._handle: Optional[TextIO] = None

    def say(self, text: str) -> None:
        with self._lock:
            if self._handle is None:
                self.file.parent.mkdir(parents=True, exist_ok=True)
                self._handle = self.file.open("a", encoding="utf-8")
            self._handle.write(text if text.endswith("\n") else f"{text}\n")
            self._handle.flush()
            self.said = True

    def close(self) -> None:
        with self._lock:
            if self._handle is not None:
                self._handle.close()
                self._handle = None


_OUTPUTS: Dict[int, Output] = {}
_OUTPUTS_LOCK = threading.Lock()


def say(job: Any, text: str) -> None:
    """``text`` kept as a line of ``job``'s output — nothing where the job keeps none."""
    with _OUTPUTS_LOCK:
        held = _OUTPUTS.get(id(job))
    if held is not None:
        held.say(text)


def _log_sink(held: Output, thread: int) -> Optional[int]:
    """A loguru sink keeping the lines ``thread`` logs at :data:`LEVEL` and above in ``held``; ``None`` where loguru
    is not there (it comes with loggair)."""
    try:
        from loguru import logger
    except ImportError:  # pragma: no cover - loggair brings it
        return None
    sink: int = logger.add(
        lambda message: held.say(str(message)),
        level=LEVEL,
        format=FORMAT,
        colorize=False,
        filter=lambda record: record["thread"].id == thread,
        catch=True,
    )
    return sink


def _drop_sink(sink: Optional[int]) -> None:
    if sink is None:
        return
    from loguru import logger

    try:
        logger.remove(sink)
    except ValueError:  # removed already: every sink taken away by a reset of the logging
        pass


@contextmanager
def capture(job: Job, file: Path) -> Iterator[Output]:
    """Keep what ``job`` says in ``file`` while the block runs in its thread — :func:`say`'s lines and the thread's
    log lines — and how it ended: ``stopped``, or the traceback and ``failed: <why>``. ``done`` is the caller's."""
    held = Output(file)
    with _OUTPUTS_LOCK:
        _OUTPUTS[id(job)] = held
    sink = _log_sink(held, threading.get_ident())
    try:
        yield held
    except JobStopped as stop:
        held.say(f"stopped: {stop}" if str(stop) else "stopped")
        raise
    except Exception as exc:
        held.say(traceback.format_exc().rstrip())
        held.say(f"failed: {type(exc).__name__}: {exc}")
        raise
    finally:
        _drop_sink(sink)
        with _OUTPUTS_LOCK:
            _OUTPUTS.pop(id(job), None)
        held.close()


class LoggedJobs(Jobs):
    """portail's ``Jobs`` whose every job keeps its output in the file ``log`` names for it (:func:`capture`).

    Args:
        log: The file of a job (:data:`Log`); ``None``, or a ``None`` answer, keeps nothing. Set after the list is
            made where the folder is known only then.
    """

    def __init__(self, *args: Any, log: Optional[Log] = None, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.log = log

    def start(self, key: str, title: str, work: Callable[[Job], Any], **kwargs: Any) -> Job:
        def logged(job: Job) -> Any:
            file = self.log(job) if self.log is not None else None
            if file is None:
                return work(job)
            with capture(job, file) as held:
                result = work(job)
                if held.said:
                    if job.stopped:
                        held.say("stopped")
                    elif isinstance(result, Mapping) and isinstance(result.get("message"), str):
                        held.say(f"done: {result['message']}")
                    else:
                        held.say("done")
                return result

        return super().start(key, title, logged, **kwargs)


def teed(command: str, file: Path) -> str:
    """``command`` as a terminal runs it with its output copied into ``file`` (made ready here): Python's output
    unbuffered, so the copy follows the terminal line by line."""
    file.parent.mkdir(parents=True, exist_ok=True)
    return f"( export PYTHONUNBUFFERED=1; {command} ) 2>&1 | tee {shlex.quote(str(file))}"


def shown(text: str) -> str:
    """One line as a terminal leaves it: its colours out, a progress bar's last state (after its last ``\\r``)."""
    text = _CODES.sub("", text).rstrip("\r")
    return text.rpartition("\r")[2]


def read(file: Path, since: Optional[int] = None, most: int = TAIL) -> Dict[str, Any]:
    """What ``file`` holds as the page shows it: ``{lines, partial, next, skipped}`` — the whole lines from byte
    ``since`` on (none given, or past the file's end: its last ``most``), the line still being written, the offset to
    ask from next, and whether lines before were left out."""
    size = file.stat().st_size
    tail = since is None or since < 0 or since > size
    start = max(0, size - TAIL_BYTES) if tail else int(since or 0)
    with file.open("rb") as handle:
        handle.seek(start)
        data = handle.read(size - start)
    complete, sep, partial = data.rpartition(b"\n")
    lines = complete.decode("utf-8", errors="replace").split("\n") if sep else []
    skipped = False
    if tail and start > 0 and lines:
        lines, skipped = lines[1:], True  # the first is the end of a line begun before
    if tail and len(lines) > most:
        lines, skipped = lines[-most:], True
    return {
        "lines": [shown(line) for line in lines],
        "partial": shown(partial.decode("utf-8", errors="replace")),
        "next": start + len(complete) + len(sep),
        "skipped": skipped,
    }


_COUNTED: Dict[str, Tuple[int, int]] = {}
_COUNTED_LOCK = threading.Lock()


def lines_in(file: Path) -> Optional[int]:
    """How many lines ``file`` holds, a last one not ended counted too — ``None`` for no file. Only what it gained
    since it was counted last is read."""
    try:
        size = file.stat().st_size
    except OSError:
        return None
    with _COUNTED_LOCK:
        was, counted = _COUNTED.get(str(file), (0, 0))
    if size < was:
        was, counted = 0, 0
    if size > was:
        with file.open("rb") as handle:
            handle.seek(was)
            counted += handle.read(size - was).count(b"\n")
        with _COUNTED_LOCK:
            _COUNTED[str(file)] = (size, counted)
    if not size:
        return 0
    with file.open("rb") as handle:
        handle.seek(size - 1)
        ended = handle.read(1) == b"\n"
    return counted if ended else counted + 1


def forget(file: Path) -> None:
    """``file`` deleted, its count with it; one not there is nothing."""
    with _COUNTED_LOCK:
        _COUNTED.pop(str(file), None)
    try:
        file.unlink()
    except FileNotFoundError:
        pass


__all__ = [
    "FORMAT",
    "LEVEL",
    "TAIL",
    "TAIL_BYTES",
    "Log",
    "LoggedJobs",
    "Output",
    "capture",
    "forget",
    "lines_in",
    "read",
    "say",
    "shown",
    "started_of",
    "teed",
]
