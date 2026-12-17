"""REMOTE JOBS — a job whose work runs elsewhere: submitted to a runner, followed, stopped, its result fetched.

``Jobs.start_remote`` is a job like any other on the page — ``status`` stays ``running`` until it ends — with a
``phase`` saying where the remote run stands (``queued``, ``fetching``, ``running``). A running remote job is a line
of ``Handles`` (``remote_jobs.jsonl``), so a restarted server re-attaches to it (``Jobs.reattach``) instead of
losing it. The runner here is scripted: each ``poll`` takes the next answer the test hands it, so every step is
waited on, never slept on.
"""

import json
import queue
import threading
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Union

import pytest

from portail.jobs import Job, Jobs
from portail.jobs.remote import FILE, Handles, Progress

#: Far longer than any step here takes; every wait is bounded so a hang is a failure, never a stuck suite.
A_WHILE = 10.0
#: How often a remote job asks its runner here: short, so a test waits on the runner, not on the clock.
QUICK = 0.005


class ScriptedRunner:
    """A runner whose every ``poll`` answers what the test hands it next (a ``Progress``, or an exception to raise),
    and which counts what it was asked."""

    name = "scripted"

    def __init__(self, fetch_failures: int = 0) -> None:
        self.answers: "queue.Queue[Union[Progress, Exception]]" = queue.Queue()
        self.submitted: List[Mapping[str, Any]] = []
        self.stopped: List[str] = []
        self.fetched: List[str] = []
        self.fetch_failures = fetch_failures
        self.polls = 0
        self._seen = threading.Condition()

    def submit(self, work: Mapping[str, Any]) -> str:
        self.submitted.append(dict(work))
        return f"h{len(self.submitted)}"

    def poll(self, handle: str) -> Progress:
        with self._seen:
            self.polls += 1
            self._seen.notify_all()
        answer = self.answers.get(timeout=A_WHILE)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def stop(self, handle: str) -> None:
        with self._seen:
            self.stopped.append(handle)
            self._seen.notify_all()

    def fetch(self, handle: str, into: Path) -> None:
        if self.fetch_failures > 0:
            self.fetch_failures -= 1
            raise OSError("the store is not reachable")
        into.mkdir(parents=True, exist_ok=True)
        (into / "rows.json").write_text(json.dumps({"handle": handle}))
        self.fetched.append(handle)

    def answer(self, *answers: Union[Progress, Exception]) -> None:
        for one in answers:
            self.answers.put(one)

    def wait_polls(self, count: int) -> None:
        """Wait until ``poll`` was entered ``count`` times — by then every answer before it was acted on."""
        with self._seen:
            assert self._seen.wait_for(lambda: self.polls >= count, A_WHILE), f"poll was never asked {count} times"

    def wait_stops(self, count: int) -> None:
        with self._seen:
            assert self._seen.wait_for(lambda: len(self.stopped) >= count, A_WHILE), "the runner was never stopped"


def _remote(jobs: Jobs, runner: ScriptedRunner, into: Path, handles: Optional[Handles] = None, **more: Any) -> Job:
    return jobs.start_remote(
        "embed:cifar",
        "embed cifar",
        runner,
        {"dataset": "cifar"},
        kind="test.embed",
        into=into,
        handles=handles,
        look_s=QUICK,
        **more,
    )


class TestARemoteJob:
    def test_its_phase_follows_the_runner_and_it_ends_done_only_after_fetch_and_finished(self, tmp_path: Path) -> None:
        runner = ScriptedRunner()
        finished: List[str] = []
        into = tmp_path / "into"
        job = _remote(Jobs(), runner, into, finished=lambda job: finished.append((into / "rows.json").read_text()))
        assert job.state()["status"] == "running" and job.state()["phase"] == ""
        steps = [
            (Progress("queued", message="queued — no worker online in gpu-l4"), "queued"),
            (Progress("fetching", message="fetching data: 1.2 of 40 GB"), "fetching"),
            (Progress("running", done=3, total=10, message="cifar: embedded record 3"), "running"),
        ]
        for n, (progress, phase) in enumerate(steps, start=1):
            runner.answer(progress)
            runner.wait_polls(n + 1)
            state = job.state()
            assert (state["status"], state["running"], state["phase"]) == ("running", True, phase)
            assert state["message"] == progress.message
        assert (job.done, job.total) == (3, 10)
        assert finished == [], "nothing is finished before the run is done"
        runner.answer(Progress("done", done=10, total=10, message="cifar: 10 records embedded"))
        assert job.wait(A_WHILE)
        assert job.status == "done" and job.message == "cifar: 10 records embedded"
        assert runner.fetched == ["h1"] and finished == ['{"handle": "h1"}'], "fetched into `into`, then finished"
        assert runner.submitted == [{"dataset": "cifar"}]

    def test_a_stop_asks_the_runner_once_and_the_job_ends_stopped_only_when_the_runner_says_so(
        self, tmp_path: Path
    ) -> None:
        runner = ScriptedRunner()
        finished: List[Job] = []
        jobs = Jobs()
        into = tmp_path / "into"
        job = _remote(jobs, runner, into, finished=finished.append)
        runner.answer(Progress("running", done=1, total=10))
        runner.wait_polls(2)
        jobs.stop(job.id)
        runner.answer(Progress("running", done=2, total=10))
        runner.wait_stops(1)
        runner.wait_polls(3)
        assert job.running and job.status == "running", "asked to stop, it runs until the runner says it stopped"
        runner.answer(Progress("running", done=3, total=10))
        runner.wait_polls(4)
        runner.answer(Progress("stopped", message="stopped at record 3"))
        assert job.wait(A_WHILE)
        assert job.status == "stopped" and job.message == "stopped at record 3"
        assert runner.stopped == ["h1"], "the runner is asked to stop once"
        assert finished == [] and not into.exists(), "a stopped run fetches nothing and finishes nothing"

    def test_a_run_the_runner_reports_failed_ends_the_job_failed_with_its_error(self, tmp_path: Path) -> None:
        runner = ScriptedRunner()
        finished: List[Job] = []
        job = _remote(Jobs(), runner, tmp_path / "into", finished=finished.append)
        runner.answer(Progress("failed", error="CUDA out of memory at record 12"))
        assert job.wait(A_WHILE)
        assert job.status == "failed"
        assert "CUDA out of memory at record 12" in job.error
        assert job.message == "embed cifar failed: CUDA out of memory at record 12"
        assert finished == [] and runner.fetched == []

    def test_a_runner_that_cannot_be_reached_keeps_the_job_running_and_saying_so(self, tmp_path: Path) -> None:
        runner = ScriptedRunner()
        job = _remote(Jobs(), runner, tmp_path / "into")
        runner.answer(Progress("running", done=1, total=4, message="record 1"))
        runner.wait_polls(2)
        runner.answer(ConnectionError("connection refused"))
        runner.wait_polls(3)
        state = job.state()
        assert (state["status"], state["phase"]) == ("running", "running")
        assert state["message"].startswith("scripted unreachable since ") and "connection refused" in state["message"]
        runner.answer(ConnectionError("connection refused"))
        runner.wait_polls(4)
        runner.answer(Progress("running", done=2, total=4, message="record 2"))
        runner.wait_polls(5)
        assert job.message == "record 2" and job.done == 2, "it goes on once the runner answers again"
        runner.answer(Progress("done"))
        assert job.wait(A_WHILE) and job.status == "done"

    def test_the_first_unreachable_moment_is_kept_while_it_stays_unreachable(self, tmp_path: Path) -> None:
        runner = ScriptedRunner()
        job = _remote(Jobs(), runner, tmp_path / "into")
        runner.answer(ConnectionError("down"))
        runner.wait_polls(2)
        first = job.message
        runner.answer(ConnectionError("still down"))
        runner.wait_polls(3)
        assert job.message.split(" — ")[0] == first.split(" — ")[0], "the time it became unreachable stays"
        assert job.message.endswith("still down"), "the latest reason is said"
        runner.answer(Progress("done"))
        assert job.wait(A_WHILE)

    def test_a_submit_that_fails_ends_the_job_failed_and_keeps_no_line(self, tmp_path: Path) -> None:
        class Refusing(ScriptedRunner):
            def submit(self, work: Mapping[str, Any]) -> str:
                raise PermissionError("the pool gpu-l4 does not exist")

        handles = Handles(lambda: tmp_path)
        job = _remote(Jobs(), Refusing(), tmp_path / "into", handles=handles)
        assert job.wait(A_WHILE)
        assert job.status == "failed" and "the pool gpu-l4 does not exist" in job.message
        assert handles.read() == []

    def test_a_second_start_under_a_running_key_answers_that_job_and_submits_nothing(self, tmp_path: Path) -> None:
        runner = ScriptedRunner()
        jobs = Jobs()
        first = _remote(jobs, runner, tmp_path / "into")
        runner.wait_polls(1)
        again = _remote(jobs, runner, tmp_path / "into")
        assert again is first and len(runner.submitted) == 1
        runner.answer(Progress("done"))
        assert first.wait(A_WHILE)

    def test_a_fetch_that_fails_three_times_fails_the_job(self, tmp_path: Path) -> None:
        runner = ScriptedRunner(fetch_failures=3)
        finished: List[Job] = []
        handles = Handles(lambda: tmp_path)
        job = _remote(Jobs(), runner, tmp_path / "into", handles=handles, finished=finished.append)
        runner.answer(Progress("done"))
        assert job.wait(A_WHILE)
        assert job.status == "failed" and "the results could not be fetched" in job.message
        assert "the store is not reachable" in job.message
        assert finished == [] and handles.read() == []

    def test_a_fetch_that_fails_twice_then_works_finishes_the_job(self, tmp_path: Path) -> None:
        runner = ScriptedRunner(fetch_failures=2)
        job = _remote(Jobs(), runner, tmp_path / "into")
        runner.answer(Progress("done"))
        assert job.wait(A_WHILE)
        assert job.status == "done" and runner.fetched == ["h1"]

    def test_the_ended_hook_is_told_of_a_remote_job_as_of_any_other(self, tmp_path: Path) -> None:
        seen: List[Any] = []
        runner = ScriptedRunner()
        job = _remote(Jobs(ended=lambda job: seen.append((job.key, job.status))), runner, tmp_path / "into")
        runner.answer(Progress("done"))
        assert job.wait(A_WHILE)
        assert seen == [("embed:cifar", "done")]

    def test_a_local_job_has_no_phase(self) -> None:
        job = Jobs().start("k", "t", lambda job: {"message": "ok"})
        assert job.wait(A_WHILE)
        assert job.state()["phase"] == ""


class TestTheHandlesFile:
    def test_a_running_remote_job_is_a_line_and_it_goes_once_the_job_ended(self, tmp_path: Path) -> None:
        handles = Handles(lambda: tmp_path)
        runner = ScriptedRunner()
        into = tmp_path / "into"
        job = _remote(Jobs(), runner, into, handles=handles, detail={"dataset": "cifar"}, unit="records")
        runner.answer(Progress("queued"))
        runner.wait_polls(2)
        (line,) = handles.read()
        assert handles.file == tmp_path / FILE
        assert {k: line[k] for k in ("key", "title", "runner", "handle", "kind", "into", "detail", "unit")} == {
            "key": "embed:cifar",
            "title": "embed cifar",
            "runner": "scripted",
            "handle": "h1",
            "kind": "test.embed",
            "into": str(into),
            "detail": {"dataset": "cifar"},
            "unit": "records",
        }
        assert isinstance(line["started"], str)
        runner.answer(Progress("done"))
        assert job.wait(A_WHILE)
        assert handles.read() == []

    @pytest.mark.parametrize("ending", ["failed", "stopped"])
    def test_the_line_goes_however_the_job_ended(self, tmp_path: Path, ending: str) -> None:
        handles = Handles(lambda: tmp_path)
        runner = ScriptedRunner()
        job = _remote(Jobs(), runner, tmp_path / "into", handles=handles)
        runner.wait_polls(1)
        assert len(handles.read()) == 1
        runner.answer(Progress(ending, error="it broke"))
        assert job.wait(A_WHILE) and job.status == ending
        assert handles.read() == []

    def test_a_missing_file_holds_no_line_and_a_broken_line_is_passed_over(self, tmp_path: Path) -> None:
        handles = Handles(lambda: tmp_path / "not made yet")
        assert handles.read() == []
        handles = Handles(lambda: tmp_path)
        handles.keep({"key": "a", "handle": "h1"})
        with handles.file.open("a", encoding="utf-8") as out:
            out.write("{not json\n")
        handles.keep({"key": "b", "handle": "h2"})
        assert [line["key"] for line in handles.read()] == ["a", "b"]
        handles.drop("a", "h1")
        assert [line["key"] for line in handles.read()] == ["b"]
        handles.drop("a", "h1")  # a line already gone is no error
        assert [line["key"] for line in handles.read()] == ["b"]


def _line(tmp_path: Path, runner: str = "scripted", kind: str = "test.embed") -> Dict[str, Any]:
    return {
        "key": "embed:cifar",
        "title": "embed cifar",
        "runner": runner,
        "handle": "h7",
        "kind": kind,
        "into": str(tmp_path / "into"),
        "detail": {"dataset": "cifar"},
        "unit": "records",
        "total": None,
        "started": "2026-12-17T15:02:11",
    }


class TestReattach:
    """A server started again finds the lines a run it followed left, and follows those runs on."""

    def test_a_restarted_server_follows_the_run_on_the_same_handle_and_submits_nothing(self, tmp_path: Path) -> None:
        handles = Handles(lambda: tmp_path)
        handles.keep(_line(tmp_path))
        runner = ScriptedRunner()
        finished: List[str] = []
        jobs = Jobs()
        (job,) = jobs.reattach(
            {"scripted": runner},
            handles,
            {"test.embed": lambda job: finished.append(job.key)},
            look_s=QUICK,
        )
        runner.answer(Progress("running", done=4, total=10))
        runner.wait_polls(2)
        state = job.state()
        assert (state["key"], state["status"], state["phase"], state["done"]) == (
            "embed:cifar",
            "running",
            "running",
            4,
        )
        assert state["detail"] == {"dataset": "cifar"} and state["started"] == "2026-12-17T15:02:11"
        assert runner.submitted == [], "a run re-attached to is never submitted again"
        runner.answer(Progress("done"))
        assert job.wait(A_WHILE)
        assert job.status == "done" and runner.fetched == ["h7"] and finished == ["embed:cifar"]
        assert handles.read() == []

    def test_a_runner_this_machine_does_not_have_fails_the_job_and_keeps_its_line(self, tmp_path: Path) -> None:
        handles = Handles(lambda: tmp_path)
        handles.keep(_line(tmp_path, runner="prefect"))
        (job,) = Jobs().reattach({"scripted": ScriptedRunner()}, handles, {"test.embed": lambda job: None})
        assert job.wait(A_WHILE)
        assert job.status == "failed"
        assert job.message == (
            "embed cifar failed: runner 'prefect' is not configured here — the run goes on there; "
            "configure it to follow the run"
        )
        assert len(handles.read()) == 1, "the line stays for a server that has the runner"

    def test_a_kind_nothing_here_finishes_fails_the_job_and_keeps_its_line(self, tmp_path: Path) -> None:
        handles = Handles(lambda: tmp_path)
        handles.keep(_line(tmp_path, kind="other.kind"))
        (job,) = Jobs().reattach({"scripted": ScriptedRunner()}, handles, {"test.embed": lambda job: None})
        assert job.wait(A_WHILE)
        assert job.status == "failed" and "nothing here finishes a 'other.kind' job" in job.message
        assert len(handles.read()) == 1

    def test_no_line_re_attaches_nothing(self, tmp_path: Path) -> None:
        assert Jobs().reattach({"scripted": ScriptedRunner()}, Handles(lambda: tmp_path), {}) == []
