"""A workspace's JOB HISTORY — what is kept of its jobs past a restart.

portail's :class:`~portail.jobs.Jobs` live in the server's memory. :class:`History` is one file in the workspace's
folder (``jobs.jsonl``, a JSON line each, the last :data:`KEPT`): every job once it ENDED, as it states itself — hand
:meth:`History.keep` to ``Jobs(ended=...)``. An app may add lines of its own (:meth:`History.add`): anything with a
``key`` and a ``started``.

What a job SAYS is kept beside it, a file per job in ``jobs/`` (:meth:`History.log_file`) — written by
:mod:`portail.jobs.output` while the job runs. A line dropped or taken out takes its output along.

A workspace whose jobs are of several PARTS (a page each) names the field a line keeps its part in (``History(folder,
part="page")``): a part's outputs are kept in ``jobs/<part>/``, and a line is told from another by its part, its key
and when it started.
"""

import hashlib
import json
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple
from urllib.parse import quote

from portail.jobs import Job, output

#: The history's file in the workspace's folder, and the folder beside it holding each job's output.
FILE = "jobs.jsonl"
LOGS = "jobs"
#: The lines the file keeps; the oldest are dropped.
KEPT = 500
#: The longest name a file may have on the disks in use, in characters of an output's name (all of them ASCII).
NAME_MOST = 255


class History:
    """What a workspace keeps of its jobs past a restart: ``<folder>/jobs.jsonl``. Nothing is read or written before
    the first line is.

    Args:
        folder: Answers the workspace's folder now — it moves when the workspace is saved or moved.
        part: The field a line keeps the part of the workspace its job is of (``""``: the workspace's own).
    """

    def __init__(self, folder: Callable[[], Path], part: str = "part") -> None:
        self._folder = folder
        self.part = part
        self._lock = threading.Lock()

    @property
    def file(self) -> Path:
        return self._folder() / FILE

    def same(self, line: Mapping[str, Any]) -> Tuple[str, str, str]:
        """What tells a job from another: its part, its key and when it started — a list numbers its jobs anew after a
        restart, so never its id."""
        return str(line.get(self.part) or ""), str(line.get("key") or ""), str(line.get("started") or "")

    def keep(self, job: Job, part: str = "") -> None:
        """The ended ``job`` of ``part`` (``""``: the workspace's own), as it states itself."""
        self.add({**job.state(), self.part: part})

    def add(self, line: Mapping[str, Any]) -> None:
        """One line of the app's own: anything with a ``key`` and a ``started``."""
        with self._lock:
            lines = self._lines()
            lines.append(json.dumps(line, default=str))
            self.file.write_text("\n".join(lines[-KEPT:]) + "\n")
        for text in lines[:-KEPT]:  # a line dropped takes its output along
            try:
                dropped = json.loads(text)
            except ValueError:
                continue
            if isinstance(dropped, dict):
                output.forget(self.log_file(*self._named(dropped)))

    def log_file(self, key: str, started: str, part: str = "") -> Path:
        """The file the job ``key`` of ``part``, started at ``started``, keeps its output in — whether it holds any or
        not. A key too long for a file's name is cut, a digest of the whole of it in its place."""
        folder = self._folder() / LOGS
        if part:
            folder = folder / quote(part, safe="")
        name, ending = quote(key, safe="-_."), f"@{quote(started, safe='-_.')}.log"
        if len(name) + len(ending) > NAME_MOST:
            digest = f"~{hashlib.sha256(key.encode('utf-8')).hexdigest()[:16]}"
            name = name[: NAME_MOST - len(ending) - len(digest)] + digest
        return folder / f"{name}{ending}"

    def forget(self, key: str, started: str, part: str = "") -> int:
        """Take out every line of the job ``key`` of ``part`` started at ``started``, and its output; answer how many
        lines there were. The other lines stay as they are."""
        with self._lock:
            lines = self._lines()
            kept = []
            for text in lines:
                try:
                    line = json.loads(text)
                except ValueError:
                    line = None
                if isinstance(line, dict) and self.same(line) == (part, key, started):
                    continue
                kept.append(text)
            gone = len(lines) - len(kept)
            if gone:
                self.file.write_text("".join(f"{text}\n" for text in kept))
        output.forget(self.log_file(key, started, part))
        return gone

    def output(self, line: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
        """``{file, lines}``: the output the job of ``line`` (as a list or this file holds it) kept — ``None`` while
        it holds no line."""
        file = self.log_file(*self._named(line))
        lines = output.lines_in(file)
        return {"file": str(file), "lines": lines} if lines else None

    def read(self) -> List[Dict[str, Any]]:
        """Every line kept, the oldest first; a line that is no JSON object with a ``key`` and a ``started`` is passed
        over."""
        with self._lock:
            lines = self._lines()
        found: List[Dict[str, Any]] = []
        for text in lines:
            try:
                line = json.loads(text)
            except ValueError:
                continue
            if isinstance(line, dict) and "key" in line and "started" in line:
                found.append(line)
        return found

    def _named(self, line: Mapping[str, Any]) -> Tuple[str, str, str]:
        part, key, started = self.same(line)
        return key, started, part

    def _lines(self) -> List[str]:
        try:
            return self.file.read_text().splitlines()
        except OSError:
            return []


__all__ = ["FILE", "KEPT", "LOGS", "History"]
