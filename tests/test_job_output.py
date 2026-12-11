"""A job's output (``portail.jobs.output``): what a job says, kept in a file, and read back as a page shows it."""

import time
from pathlib import Path
from typing import Any, Dict

from loggair import get_logger

from portail.jobs import Job, JobStopped, output
from portail.jobs.output import LoggedJobs

logger = get_logger(__name__)


def ended(jobs: LoggedJobs, job: Job) -> Dict[str, Any]:
    deadline = time.monotonic() + 10
    while job.running and time.monotonic() < deadline:
        time.sleep(0.01)
    state: Dict[str, Any] = job.state()
    return state


class TestWhatAJobSays:
    def test_its_lines_and_how_it_ended_are_kept_in_its_file(self, tmp_path: Path) -> None:
        jobs = LoggedJobs(log=lambda job: tmp_path / f"{job.key}.log")

        def work(job: Job) -> Dict[str, str]:
            output.say(job, "first")
            return {"message": "all written"}

        ended(jobs, jobs.start("write", "Write", work))

        assert (tmp_path / "write.log").read_text().splitlines() == ["first", "done: all written"]

    def test_a_job_that_said_nothing_has_no_file(self, tmp_path: Path) -> None:
        jobs = LoggedJobs(log=lambda job: tmp_path / "quiet.log")

        ended(jobs, jobs.start("quiet", "Quiet", lambda job: None))

        assert not (tmp_path / "quiet.log").exists()

    def test_a_failed_job_ends_its_file_with_why(self, tmp_path: Path) -> None:
        jobs = LoggedJobs(log=lambda job: tmp_path / "fail.log")

        def work(job: Job) -> None:
            raise RuntimeError("no disk")

        ended(jobs, jobs.start("fail", "Fail", work))

        assert (tmp_path / "fail.log").read_text().splitlines()[-1] == "failed: RuntimeError: no disk"

    def test_a_stopped_job_says_so(self, tmp_path: Path) -> None:
        jobs = LoggedJobs(log=lambda job: tmp_path / "stop.log")

        def work(job: Job) -> None:
            output.say(job, "one")
            raise JobStopped("stopped at one")

        ended(jobs, jobs.start("stop", "Stop", work))

        assert (tmp_path / "stop.log").read_text().splitlines() == ["one", "stopped: stopped at one"]

    def test_what_its_own_thread_logs_is_kept(self, tmp_path: Path) -> None:
        jobs = LoggedJobs(log=lambda job: tmp_path / "log.log")

        def work(job: Job) -> None:
            logger.info("read 3 records")
            logger.debug("not kept")

        ended(jobs, jobs.start("log", "Log", work))

        held = (tmp_path / "log.log").read_text()
        assert "read 3 records" in held and "not kept" not in held

    def test_a_job_whose_file_is_none_runs_as_any_job(self, tmp_path: Path) -> None:
        jobs = LoggedJobs(log=lambda job: None)

        def work(job: Job) -> None:
            output.say(job, "lost")

        assert ended(jobs, jobs.start("none", "None", work))["status"] == "done"


class TestReadingItBack:
    def test_the_last_lines_then_only_what_came_since(self, tmp_path: Path) -> None:
        file = tmp_path / "out.log"
        file.write_text("".join(f"line {n}\n" for n in range(5)))

        first = output.read(file, most=2)
        with file.open("a") as handle:
            handle.write("line 5\nhalf")
        since = output.read(file, first["next"])

        assert first["lines"] == ["line 3", "line 4"] and first["skipped"]
        assert since["lines"] == ["line 5"] and since["partial"] == "half"

    def test_a_progress_bar_is_its_last_state_and_colours_are_taken_out(self) -> None:
        assert output.shown("\x1b[32m10%\r50%\r100%\x1b[0m") == "100%"

    def test_lines_are_counted_and_a_file_not_there_has_none(self, tmp_path: Path) -> None:
        file = tmp_path / "count.log"
        assert output.lines_in(file) is None
        file.write_text("a\nb")
        assert output.lines_in(file) == 2
        output.forget(file)
        assert not file.exists() and output.lines_in(file) is None

    def test_a_command_is_teed_into_its_file(self, tmp_path: Path) -> None:
        file = tmp_path / "run" / "train.log"

        command = output.teed("echo hi", file)

        assert file.parent.is_dir() and command.endswith(f"| tee {file}")
