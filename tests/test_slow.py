"""Slow answers (``portail.jobs.slow.Slow``): a request whose work takes long answers at once, followed by a job."""

import threading
import time
from typing import Any, Dict, List

import pytest

from portail.jobs import Jobs, slow
from portail.jobs.slow import Slow


class Refused(ValueError):
    """An app's refusal, raised by the work."""


@pytest.fixture(autouse=True)
def _short_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(slow, "WAIT_S", 0.2)
    monkeypatch.setattr(slow, "LOOK_S", 0.05)


def _held(answer: Any, release: threading.Event, calls: List[int]) -> Any:
    def work() -> Any:
        calls.append(1)
        release.wait(30)
        if isinstance(answer, Exception):
            raise answer
        return answer

    return work


def _ended(jobs: Jobs) -> Dict[str, Any]:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        listed: List[Dict[str, Any]] = jobs.list()
        if listed and not listed[0]["running"]:
            return listed[0]
        time.sleep(0.05)
    raise AssertionError(f"the job did not end: {jobs.list()}")


class TestSlow:
    def test_what_answers_at_once_is_answered_and_starts_no_job(self) -> None:
        jobs = Jobs()
        assert Slow(jobs).answer("a", "Counting a", lambda: {"records": 3}) == (True, {"records": 3})
        assert jobs.list() == []

    def test_work_still_going_is_a_job_and_asking_again_starts_nothing(self) -> None:
        jobs, release = Jobs(), threading.Event()
        calls: List[int] = []
        answers = Slow(jobs)
        work = _held({"records": 3}, release, calls)
        try:
            ready, job = answers.answer("a", "Counting a", work, {"dataset": "a"})
            assert not ready and job["title"] == "Counting a" and job["running"] and job["detail"] == {"dataset": "a"}
            ready, again = answers.answer("a", "Counting a", work, {"dataset": "a"})
            assert not ready and again["id"] == job["id"] and len(jobs.list()) == 1
        finally:
            release.set()
        assert _ended(jobs)["status"] == "done"
        assert answers.answer("a", "Counting a", work) == (True, {"records": 3})
        assert calls == [1] and jobs.list() == []  # taken: the job was only the page's wait
        answers.answer("a", "Counting a", work)  # taken: the next ask works it out again
        assert calls == [1, 1]

    def test_a_refusal_is_raised_to_the_ask_that_takes_it_and_fails_the_job(self) -> None:
        jobs, release = Jobs(), threading.Event()
        calls: List[int] = []
        answers = Slow(jobs)
        work = _held(Refused("texts: no folder there"), release, calls)
        assert not answers.answer("a", "Counting a", work)[0]
        release.set()
        assert _ended(jobs)["status"] == "failed"
        with pytest.raises(Refused, match="no folder there"):
            answers.answer("a", "Counting a", work)

    def test_a_stopped_job_ends_while_its_work_goes_on_and_is_kept(self) -> None:
        jobs, release = Jobs(), threading.Event()
        calls: List[int] = []
        answers = Slow(jobs)
        work = _held({"records": 3}, release, calls)
        _, job = answers.answer("a", "Counting a", work)
        jobs.stop(job["id"])
        assert _ended(jobs)["status"] == "stopped"
        assert answers.answer("a", "Counting a", work)[0] is False  # still going: nothing started again
        release.set()
        deadline = time.monotonic() + 10
        while not (said := answers.answer("a", "Counting a", work))[0] and time.monotonic() < deadline:
            time.sleep(0.05)
        assert said == (True, {"records": 3}) and calls == [1]

    def test_an_answer_nobody_took_in_time_is_dropped_with_its_job(self, monkeypatch: pytest.MonkeyPatch) -> None:
        jobs, release = Jobs(), threading.Event()
        calls: List[int] = []
        answers = Slow(jobs)
        work = _held({"records": 3}, release, calls)
        assert not answers.answer("a", "Counting a", work)[0]  # its tab closes: nobody asks again
        release.set()
        assert _ended(jobs)["status"] == "done"
        monkeypatch.setattr(slow, "KEPT_S", 0.0)
        time.sleep(0.01)
        assert answers.answer("b", "Counting b", lambda: {"records": 1}) == (True, {"records": 1})
        assert jobs.list() == [] and calls == [1]
        answers.answer("a", "Counting a", work)  # asked later: counted anew, never the old answer
        assert calls == [1, 1]
