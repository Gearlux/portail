"""A workspace's job history (``portail.jobs.history.History``): its ended jobs kept past a restart."""

import json
import time
from pathlib import Path
from typing import Any

import pytest

from portail.jobs import Job, Jobs, history
from portail.jobs.history import History


def ended_job(key: str = "write") -> Job:
    jobs = Jobs()
    job = jobs.start(key, "Write", lambda job: {"message": "written"})
    deadline = time.monotonic() + 10
    while job.running and time.monotonic() < deadline:
        time.sleep(0.01)
    return job


class TestTheFile:
    def test_nothing_is_written_before_the_first_line(self, tmp_path: Path) -> None:
        kept = History(lambda: tmp_path)

        assert kept.read() == [] and not kept.file.exists()

    def test_an_ended_job_is_kept_as_it_states_itself_with_its_part(self, tmp_path: Path) -> None:
        job = ended_job()
        kept = History(lambda: tmp_path, part="page")

        kept.keep(job, "first")

        [line] = kept.read()
        assert line["key"] == "write" and line["message"] == "written" and line["page"] == "first"
        assert kept.file == tmp_path / history.FILE

    def test_the_file_follows_the_folder_it_is_told(self, tmp_path: Path) -> None:
        where = {"now": tmp_path / "a"}
        kept = History(lambda: where["now"])
        where["now"].mkdir()
        kept.add({"key": "k", "started": "t"})
        where["now"] = tmp_path / "b"
        where["now"].mkdir()

        assert kept.read() == []

    def test_a_line_that_cannot_be_read_is_passed_over(self, tmp_path: Path) -> None:
        kept = History(lambda: tmp_path)
        kept.file.write_text('not json\n{"key": "k"}\n{"key": "k", "started": "t"}\n')

        assert kept.read() == [{"key": "k", "started": "t"}]

    def test_the_last_lines_are_kept_and_a_dropped_one_takes_its_output_along(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(history, "KEPT", 2)
        kept = History(lambda: tmp_path)
        first = kept.log_file("a", "t1")
        first.parent.mkdir(parents=True)
        first.write_text("said\n")

        for key in ("a", "b", "c"):
            kept.add({"key": key, "started": f"t{key == 'a' and 1 or 2}"})

        assert [line["key"] for line in kept.read()] == ["b", "c"] and not first.exists()


class TestOneJob:
    def test_its_output_file_is_under_its_part(self, tmp_path: Path) -> None:
        kept = History(lambda: tmp_path)

        assert (
            kept.log_file("model:a", "2026-12-11T10:00:00")
            == tmp_path / "jobs" / "model%3Aa@2026-12-11T10%3A00%3A00.log"
        )
        assert kept.log_file("k", "t", "my page").parent == tmp_path / "jobs" / "my%20page"

    def test_a_key_longer_than_a_file_name_may_be_still_has_a_file_of_its_own(self, tmp_path: Path) -> None:
        """A key may hold a whole path; two that differ only at their end are two files."""
        kept, started = History(lambda: tmp_path), "2026-12-11T10:00:00"
        path = "evaluate:file:///" + "a long folder/" * 20
        files = [kept.log_file(path + name, started) for name in ("one", "two", "one")]
        assert files[0] == files[2] != files[1]
        for file in files:
            file.parent.mkdir(exist_ok=True)
            file.write_text("said\n")
        assert kept.output({"key": path + "one", "started": started}) == {"file": str(files[0]), "lines": 1}

    def test_its_output_is_named_once_it_holds_a_line(self, tmp_path: Path) -> None:
        kept = History(lambda: tmp_path)
        line: Any = {"key": "k", "started": "t"}
        assert kept.output(line) is None

        file = kept.log_file("k", "t")
        file.parent.mkdir(parents=True)
        file.write_text("one\ntwo\n")

        assert kept.output(line) == {"file": str(file), "lines": 2}

    def test_it_is_taken_out_with_its_output_and_the_others_stay(self, tmp_path: Path) -> None:
        kept = History(lambda: tmp_path, part="page")
        kept.add({"key": "k", "started": "t", "page": "p"})
        kept.add({"key": "k", "started": "t", "page": ""})
        file = kept.log_file("k", "t", "p")
        file.parent.mkdir(parents=True)
        file.write_text("x\n")

        assert kept.forget("k", "t", "p") == 1
        assert [json.dumps(line) for line in kept.read()] == [json.dumps({"key": "k", "started": "t", "page": ""})]
        assert not file.exists()
