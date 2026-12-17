"""ONE JOB RUN ON A WORKER (``portail worker run``): the job is a folder in a store — ``job.json`` (the command, the
manifest of what it reads, the file its result writes last) and ``bundle/``. The worker fetches the bundle, holds the
manifest in its cache, runs the command with each root set to the cache's copy, copies ``progress.json`` to the store
and a ``stop`` mark from the store to the command while it runs, puts the result back with that file last and writes
``ended.json``. The command here is a small script of the test's."""

import json
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, Iterator, List

import pytest

from portail.remote import worker
from portail.remote.cache import Cache
from portail.remote.store import Store
from tests.sftp_server import SftpServer

COMMAND = r"""
import json, os, pathlib, sys, time
bundle, out = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
data = pathlib.Path(os.environ["DATA_ROOT"])
how = (bundle / "how.txt").read_text()
read = (data / "pictures" / "p0.png").read_bytes()
(out / "progress.json").write_text(json.dumps({"phase": "running", "done": 1, "total": 2, "message": "halfway"}))
if how == "wait-for-stop":
    end = time.time() + 20
    while not (out / "stop").exists() and time.time() < end:
        time.sleep(0.02)
    sys.exit(3)
if how == "fail":
    print("it broke here", flush=True)
    sys.exit(2)
time.sleep(0.3)
(out / "rows.json").write_text(json.dumps({"read": len(read), "data": str(data)}))
(out / "done.json").write_text("{}")
"""


def _job(store_folder: Path, origin: Path, how: str, script: Path) -> None:
    """A job of the test's command, its bundle saying ``how`` it runs, reading p0 under ``$DATA_ROOT``."""
    (store_folder / "bundle").mkdir(parents=True)
    (store_folder / "bundle" / "how.txt").write_text(how)
    stat = (origin / "pictures" / "p0.png").stat()
    job = {
        "argv": [sys.executable, str(script), "{bundle}", "{out}"],
        "manifest": {
            "files": [{"file": "$DATA_ROOT#pictures/p0.png", "size": stat.st_size, "mtime": int(stat.st_mtime)}]
        },
        "last": "done.json",
    }
    (store_folder / "job.json").write_text(json.dumps(job))


@pytest.fixture
def made(tmp_path: Path) -> Dict[str, Path]:
    origin = tmp_path / "origin"
    (origin / "pictures").mkdir(parents=True)
    (origin / "pictures" / "p0.png").write_bytes(b"\1" * 250)
    script = tmp_path / "command.py"
    script.write_text(COMMAND)
    return {"origin": origin, "script": script, "store": tmp_path / "store", "cache": tmp_path / "cache"}


@pytest.fixture
def writes(monkeypatch: pytest.MonkeyPatch) -> List[Any]:
    """Every file the worker put in the store, in order: ``(name, text or None)``."""
    said: List[Any] = []
    put, write = Store.put_file, Store.write_text

    def put_file(self: Store, local: Path, name: str) -> None:
        said.append((name, None))
        put(self, local, name)

    def write_text(self: Store, name: str, text: str) -> None:
        said.append((name, text))
        write(self, name, text)

    monkeypatch.setattr(Store, "put_file", put_file)
    monkeypatch.setattr(Store, "write_text", write_text)
    return said


def _run(made: Dict[str, Path], **kwargs: Any) -> int:
    store = kwargs.pop("store", Store(made["store"].resolve().as_uri()))
    origins = kwargs.pop("origins", {"DATA_ROOT": Store(made["origin"].resolve().as_uri())})
    return worker.run(store, Cache(made["cache"], max_bytes=10_000), origins, look_s=0.05, **kwargs)


def _ended(made: Dict[str, Path]) -> Dict[str, Any]:
    return dict(json.loads((made["store"] / "ended.json").read_text()))


class TestAJobThatRuns:
    def test_reads_the_cache_s_copy_and_its_result_lands_with_done_last(
        self, made: Dict[str, Path], writes: List[Any]
    ) -> None:
        _job(made["store"], made["origin"], "run", made["script"])
        assert _run(made) == 0
        rows = json.loads((made["store"] / "result" / "rows.json").read_text())
        assert rows["read"] == 250
        assert Path(rows["data"]).resolve().is_relative_to(made["cache"].resolve()), "the cache's copy, not the origin"
        result = [name for name, _ in writes if name.startswith("result/")]
        assert result[-1] == "result/done.json" and "result/rows.json" in result
        assert _ended(made)["exit"] == 0 and _ended(made)["error"] == ""

    def test_its_progress_is_copied_to_the_store_fetching_first(self, made: Dict[str, Path], writes: List[Any]) -> None:
        _job(made["store"], made["origin"], "run", made["script"])
        _run(made)
        progress = [json.loads(text) for name, text in writes if name == worker.PROGRESS]
        assert progress[0]["phase"] == "fetching" and progress[0]["total"] == 250
        assert {"phase": "running", "done": 1, "total": 2, "message": "halfway"} in progress

    def test_the_same_over_sftp(self, made: Dict[str, Path], tmp_path: Path) -> None:
        server = SftpServer(tmp_path)
        try:
            _job(made["store"], made["origin"], "run", made["script"])
            store = Store(server.url(made["store"]), known_hosts=server.known_hosts)
            origins = {"DATA_ROOT": Store(server.url(made["origin"]), known_hosts=server.known_hosts)}
            assert _run(made, store=store, origins=origins) == 0
        finally:
            server.close()
        assert json.loads((made["store"] / "result" / "rows.json").read_text())["read"] == 250
        assert (made["store"] / "result" / "done.json").is_file() and _ended(made)["exit"] == 0


class TestAStop:
    def test_a_stop_mark_in_the_store_reaches_the_command(self, made: Dict[str, Path]) -> None:
        _job(made["store"], made["origin"], "wait-for-stop", made["script"])

        def stop_once_running() -> None:
            progress = made["store"] / worker.PROGRESS
            end = time.time() + 20
            while time.time() < end:
                if progress.is_file() and "halfway" in progress.read_text():
                    (made["store"] / worker.STOP).write_text("")
                    return
                time.sleep(0.02)

        threading.Thread(target=stop_once_running, daemon=True).start()
        assert _run(made) == worker.STOPPED
        assert _ended(made)["exit"] == worker.STOPPED and _ended(made)["stop_asked"] is True
        assert not (made["store"] / "result").exists()

    def test_a_stop_mark_there_before_it_runs_runs_nothing(self, made: Dict[str, Path]) -> None:
        _job(made["store"], made["origin"], "run", made["script"])
        (made["store"] / worker.STOP).write_text("")
        assert _run(made) == worker.STOPPED
        assert _ended(made)["error"] == "stopped before it ran"
        assert "halfway" not in (made["store"] / worker.PROGRESS).read_text()


class TestAJobThatFails:
    def test_its_exit_and_its_last_words_are_kept_and_no_result_is_put(self, made: Dict[str, Path]) -> None:
        _job(made["store"], made["origin"], "fail", made["script"])
        assert _run(made) == 2
        assert _ended(made)["exit"] == 2 and "it broke here" in _ended(made)["error"]
        assert "it broke here" in (made["store"] / worker.OUTPUT).read_text()
        assert not (made["store"] / "result").exists()

    def test_data_that_differs_fails_before_the_command_naming_the_file(self, made: Dict[str, Path]) -> None:
        _job(made["store"], made["origin"], "run", made["script"])
        (made["origin"] / "pictures" / "p0.png").write_bytes(b"other")
        assert _run(made) == worker.REFUSED
        assert "$DATA_ROOT#pictures/p0.png" in _ended(made)["error"]
        assert not (made["store"] / worker.OUTPUT).exists(), "the command never ran"

    def test_a_job_folder_without_job_json_is_refused(self, made: Dict[str, Path]) -> None:
        made["store"].mkdir()
        assert _run(made) == worker.REFUSED
        assert "job.json" in _ended(made)["error"]


class TestTheCommand:
    @pytest.fixture
    def config(self, made: Dict[str, Path], tmp_path: Path) -> Iterator[Path]:
        file = tmp_path / "compute.yaml"
        file.write_text(f"origin:\n  DATA_ROOT: {made['origin'].resolve().as_uri()}\n")
        yield file

    def _portail(self, argv: List[str], monkeypatch: pytest.MonkeyPatch) -> int:
        from liquifai import host
        from liquifai.context import set_context

        from portail import cli

        monkeypatch.setattr(host, "detect_device", lambda: "cpu")
        set_context(None)
        monkeypatch.setattr(sys, "argv", ["portail", *argv])
        try:
            cli.app.run()
        except SystemExit as exit:
            return int(exit.code or 0)
        finally:
            set_context(None)
        return 0

    def test_portail_worker_run_runs_a_job(
        self, made: Dict[str, Path], config: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _job(made["store"], made["origin"], "run", made["script"])
        argv = ["worker", "run", made["store"].resolve().as_uri(), "--cache", str(made["cache"]), "--cache-max", "1M"]
        assert self._portail([*argv, "--settings", str(config)], monkeypatch) == 0
        assert (made["store"] / "result" / "done.json").is_file()

    def test_a_root_the_config_gives_no_origin_is_named_with_the_config(
        self, made: Dict[str, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _job(made["store"], made["origin"], "run", made["script"])
        empty = tmp_path / "none.yaml"
        argv = ["worker", "run", made["store"].resolve().as_uri(), "--cache", str(made["cache"])]
        assert self._portail([*argv, "--settings", str(empty)], monkeypatch) == worker.REFUSED
        error = _ended(made)["error"]
        assert "no origin for $DATA_ROOT" in error and str(empty) in error


class TestAnyError:
    def test_ends_the_job_in_ended_json_naming_it(self, made: Dict[str, Path], monkeypatch: pytest.MonkeyPatch) -> None:
        """Row 6: a disk that fills while fetching is no RemoteError, and still never leaves the job without its end."""
        _job(made["store"], made["origin"], "run", made["script"])

        def full(self: Store, name: str, local: Path) -> None:
            raise OSError(28, "No space left on device")

        monkeypatch.setattr(Store, "get_file", full)
        assert _run(made) == worker.REFUSED
        assert "No space left on device" in _ended(made)["error"]


class TestEndedByTheQueue:
    def test_sigterm_ends_the_command_and_the_job_as_stopped(self, made: Dict[str, Path]) -> None:
        """Row 11: Prefect's cancel is SIGTERM to the run's process group; the job still ends in its ended.json."""
        import os
        import signal

        _job(made["store"], made["origin"], "wait-for-stop", made["script"])

        def cancel_once_running() -> None:
            progress = made["store"] / worker.PROGRESS
            end = time.time() + 20
            while time.time() < end:
                if progress.is_file() and "halfway" in progress.read_text():
                    os.kill(os.getpid(), signal.SIGTERM)
                    return
                time.sleep(0.02)

        threading.Thread(target=cancel_once_running, daemon=True).start()
        started = time.time()
        assert _run(made) == worker.STOPPED
        assert time.time() - started < 15, "the command was ended, not waited for"
        assert _ended(made) | {"at": 0} == {
            "exit": 3,
            "stop_asked": True,
            "error": "stopped: ended by the queue",
            "at": 0,
        }
        assert not (made["store"] / "result").exists()
        assert signal.getsignal(signal.SIGTERM) is not None
