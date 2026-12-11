"""SLOW ANSWERS — a request whose work takes long never holds its connection while it works.

A browser opens at most six connections to one server, for all its tabs together, and each page keeps one of them
open for the server's events. Requests held open while the server works (a count over records on an external disk:
still counting after 170 s, measured) took the others, and every other request of every tab — ↻, a click, a page load
— waited behind them: in Chrome, six connections held and nothing answered.

So such a request answers at once. :meth:`Slow.answer` runs the work in a thread of its own and waits :data:`WAIT_S`
for it: what is kept already answers as it always did. Work still going after that is followed by a job of the
workspace's ``Jobs`` (``detail`` saying where it was asked), and the request answers that it is still working (the
app's route answers the job, a 202); the page asks again until the answer is there. ONE work runs per key: asking
again while it runs starts nothing, and the first ask once it ended takes its answer, or its refusal raised again —
and the job leaves the list then: it was only the page's wait, so an app keeps it in no history (its key starts with
:data:`KEY`). An answer nobody took within :data:`KEPT_S` is dropped and worked out anew.

The work itself cannot be stopped midway (a count is one call). The job's ■ ends the job — the page stops waiting
for it in the Jobs list — while the work goes on and keeps what it counted.
"""

import threading
import time
from typing import Any, Callable, Dict, Mapping, Optional, Tuple

from portail.jobs import Job, Jobs

#: How long a request waits for its work before it answers that the work goes on in a job.
WAIT_S = 0.5
#: How long an ended work's answer waits for the ask that takes it.
KEPT_S = 300.0
#: How often a job looks whether its work ended, and whether its stop was asked.
LOOK_S = 0.5
#: The start of a following job's key — what keeps it out of a history: it is no work of its own, and it leaves the
#: list once its answer is taken.
KEY = "slow:"


class _Work:
    """One work running in a thread of its own: its answer or what it raised, once it ended."""

    def __init__(self, work: Callable[[], Any]) -> None:
        self._work = work
        self.ended = threading.Event()
        self.ended_at = 0.0
        self.answer: Any = None
        self.error: Optional[BaseException] = None
        self.job: Optional[Job] = None

    def run(self) -> None:
        try:
            self.answer = self._work()
        except BaseException as exc:  # noqa: BLE001 - raised again in the request that takes it
            self.error = exc
        finally:
            self.ended_at = time.monotonic()
            self.ended.set()


class Slow:
    """The slow answers of one served page, followed by its ``jobs``.

    Args:
        jobs: The ``Jobs`` a work still going after :data:`WAIT_S` is listed in.
        wait_s: How long a request waits for its work; unset, :data:`WAIT_S` as it is when this is made.
    """

    def __init__(self, jobs: Jobs, wait_s: Optional[float] = None) -> None:
        self._jobs = jobs
        self._wait_s = float(WAIT_S if wait_s is None else wait_s)
        self._works: Dict[str, _Work] = {}
        self._lock = threading.Lock()

    def answer(
        self, key: str, title: str, work: Callable[[], Any], detail: Optional[Mapping[str, Any]] = None
    ) -> Tuple[bool, Any]:
        """``(True, answer)`` once ``work`` answered — at once for what is kept — or ``(False, job)``, the state of
        the job that follows it while it goes on. What ``work`` raised is raised here, to the ask that takes it.

        Args:
            key: What the work works out (the route and what it was asked); one work per key at a time.
            title: The job's, if one follows it (``Counting SignalStudio5GNR``).
            work: Works the answer out; called once, in a thread of its own.
            detail: The job's ``detail`` — where the Jobs page says it was started.
        """
        with self._lock:
            # What nobody took in time (a tab closed while it waited) is dropped, its job with it: what it answered
            # may be old by now.
            now = time.monotonic()
            stale = [one for one in self._works.items() if one[1].ended.is_set() and now - one[1].ended_at > KEPT_S]
            for dropped, _ in stale:
                del self._works[dropped]
            held = self._works.get(key)
            fresh = held is None
            if held is None:
                held = self._works[key] = _Work(work)
                threading.Thread(target=held.run, name=f"slow-{key}", daemon=True).start()
        for _, gone in stale:
            self._forget(gone)
        if not held.ended.wait(self._wait_s if fresh else 0.0):
            return False, self._followed(key, title, held, detail)
        with self._lock:
            if self._works.get(key) is held:
                del self._works[key]
        self._forget(held)
        if held.error is not None:
            raise held.error
        return True, held.answer

    def _forget(self, held: _Work) -> None:
        """The job that followed ``held`` taken off the list once its answer is taken: the page has what it waited
        for. One stopped and still listed goes too; one already gone is nothing."""
        job = held.job
        if job is None:
            return
        job.wait(LOOK_S * 4)  # it looks every LOOK_S: once more, and it ended
        try:
            self._jobs.forget(job.id)
        except (KeyError, ValueError):
            pass

    def _followed(self, key: str, title: str, held: _Work, detail: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
        """The state of the job that follows ``held`` — started on the first ask that found it still going."""
        with self._lock:
            if held.job is None:

                def follow(job: Job) -> Dict[str, str]:
                    while not held.ended.wait(LOOK_S):
                        job.check_stop(f"{title}: no longer waited for — it goes on, and is kept once it ends")
                    if held.error is not None:
                        raise held.error
                    return {"message": f"{title}: done"}

                held.job = self._jobs.start(f"{KEY}{key}", title, follow, unit="", detail=detail)
            job = held.job
        state: Dict[str, Any] = job.state()
        return state


__all__ = ["KEPT_S", "KEY", "LOOK_S", "WAIT_S", "Slow"]
