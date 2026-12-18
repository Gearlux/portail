"""PREFECT AS THE QUEUE (``portail.remote.prefect_queue``): a pool is a Prefect process work pool with the deployment
``portail-job/<pool>``; :class:`PrefectRunner` is step 1's ``Runner`` over Prefect's REST API and a store — a job's
folder holds the bundle and ``job.json`` it submits, the worker's ``progress.json``, ``alive`` and ``ended.json`` it
reads, and ``run.json`` (which flow run is the job's attempt). ``portail worker start`` checks the machine and starts
Prefect's worker. Prefect here is ``tests/fake_prefect.py``; the worker's side is files written by the test."""

import importlib.util
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, Iterator, List

import pytest

from portail.jobs.remote import Progress
from portail.remote import RemoteError, prefect_queue, worker
from portail.remote.cache import Cache
from portail.remote.prefect_queue import FLOW, PrefectApi, PrefectRunner, create_pool, pools_of
from portail.remote.store import Store
from tests.fake_prefect import FakePrefect
from tests.test_worker_run import COMMAND


@pytest.fixture
def prefect() -> Iterator[FakePrefect]:
    fake = FakePrefect()
    yield fake
    fake.close()


@pytest.fixture
def made(tmp_path: Path, prefect: FakePrefect) -> Dict[str, Any]:
    folder = tmp_path / "store"
    folder.mkdir()
    store = Store(folder.resolve().as_uri())
    create_pool(PrefectApi(prefect.api), "gpu")
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / "how.txt").write_text("run")
    work = {
        "bundle": str(bundle),
        "argv": ["tool", "{bundle}", "{out}"],
        "manifest": {"files": []},
        "last": "done.json",
    }
    runner = PrefectRunner(prefect.api, store, "gpu", lease_s=0.3)
    return {"folder": folder, "store": store, "runner": runner, "work": work}


def _run_of(made: Dict[str, Any], handle: str) -> Dict[str, Any]:
    return dict(json.loads((made["folder"] / handle / prefect_queue.RUN).read_text()))


def _write(made: Dict[str, Any], handle: str, name: str, said: Any) -> None:
    (made["folder"] / handle / name).write_text(json.dumps(said))


class TestAPool:
    def test_is_a_process_pool_with_the_flow_and_its_deployment(self, prefect: FakePrefect) -> None:
        create_pool(PrefectApi(prefect.api), "cpu")
        assert prefect.pools["cpu"]["type"] == "process"
        (deployment,) = [d for d in prefect.deployments.values() if d["name"] == "cpu"]
        assert prefect.flows[deployment["flow_id"]]["name"] == FLOW
        assert deployment["work_pool_name"] == "cpu" and deployment["entrypoint"] == "portail_flow:run_job"

    def test_made_again_changes_nothing(self, prefect: FakePrefect) -> None:
        api = PrefectApi(prefect.api)
        create_pool(api, "cpu")
        create_pool(api, "cpu")
        assert len(prefect.pools) == 1 and len([d for d in prefect.deployments.values() if d["name"] == "cpu"]) == 1

    def test_a_pool_of_another_type_is_refused(self, prefect: FakePrefect) -> None:
        prefect.pools["k8s"] = {"name": "k8s", "type": "kubernetes", "status": "READY"}
        with pytest.raises(RemoteError, match="k8s is a kubernetes pool"):
            create_pool(PrefectApi(prefect.api), "k8s")

    def test_pools_are_listed_with_their_workers_online(self, prefect: FakePrefect) -> None:
        api = PrefectApi(prefect.api)
        create_pool(api, "cpu")
        create_pool(api, "gpu")
        prefect.online("gpu", "studio", "ai04")
        assert pools_of(api) == [
            {"pool": "cpu", "type": "process", "status": "NOT_READY", "workers": []},
            {"pool": "gpu", "type": "process", "status": "READY", "workers": ["studio", "ai04"]},
        ]

    def test_a_server_that_asks_a_login_is_given_the_auth_string(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        fake = FakePrefect(auth="admin:pass")
        try:
            with pytest.raises(RemoteError, match="401"):
                create_pool(PrefectApi(fake.api), "cpu")
            monkeypatch.setenv("PREFECT_API_AUTH_STRING", "admin:pass")
            create_pool(PrefectApi(fake.api), "cpu")
        finally:
            fake.close()
        assert "cpu" in fake.pools


class TestSubmit:
    def test_puts_the_bundle_and_the_job_and_starts_a_run_of_the_pool_s_deployment(
        self, made: Dict[str, Any], prefect: FakePrefect
    ) -> None:
        handle = made["runner"].submit(made["work"])
        assert handle.startswith("runs/")
        folder = made["folder"] / handle
        assert (folder / "bundle" / "how.txt").read_text() == "run"
        job = json.loads((folder / worker.JOB).read_text())
        assert job == {"argv": ["tool", "{bundle}", "{out}"], "manifest": {"files": []}, "last": "done.json"}
        (run,) = prefect.runs_of("gpu")
        assert run["parameters"] == {"job": f"{made['store'].url}/{handle}"}
        assert _run_of(made, handle) == {"flow_run": run["id"], "attempt": 1}

    def test_a_pool_without_its_deployment_is_refused_naming_the_command_that_makes_it(
        self, made: Dict[str, Any], prefect: FakePrefect
    ) -> None:
        runner = PrefectRunner(prefect.api, made["store"], "cpu")
        with pytest.raises(RemoteError, match="portail pool create cpu"):
            runner.submit(made["work"])


class TestPoll:
    def test_a_run_no_worker_took_is_queued_saying_whether_any_is_online(
        self, made: Dict[str, Any], prefect: FakePrefect
    ) -> None:
        handle = made["runner"].submit(made["work"])
        assert made["runner"].poll(handle) == Progress("queued", message="queued — no worker online in gpu")
        prefect.online("gpu", "studio")
        assert made["runner"].poll(handle) == Progress("queued", message="queued in gpu (1 worker online)")

    def test_a_running_run_says_what_its_worker_says(self, made: Dict[str, Any], prefect: FakePrefect) -> None:
        handle = made["runner"].submit(made["work"])
        prefect.set(_run_of(made, handle)["flow_run"], "RUNNING")
        assert made["runner"].poll(handle).phase == "running"
        _write(made, handle, worker.PROGRESS, {"phase": "fetching", "done": 100, "total": 300, "message": "fetching"})
        assert made["runner"].poll(handle) == Progress("fetching", 100, 300, "fetching")

    @pytest.mark.parametrize(
        "ended, progress",
        [
            ({"exit": 0, "stop_asked": False, "error": ""}, Progress("done", message="done")),
            ({"exit": 3, "stop_asked": True, "error": "stopped"}, Progress("stopped", message="stopped")),
            ({"exit": 2, "stop_asked": False, "error": "it broke"}, Progress("failed", error="it broke")),
            (
                {"exit": 3, "stop_asked": True, "error": "stopped before it ran"},
                Progress("stopped", message="stopped before it ran"),
            ),
        ],
    )
    def test_an_ended_run_is_what_its_ended_json_says(
        self, made: Dict[str, Any], prefect: FakePrefect, ended: Dict[str, Any], progress: Progress
    ) -> None:
        handle = made["runner"].submit(made["work"])
        prefect.set(_run_of(made, handle)["flow_run"], "COMPLETED")
        _write(made, handle, worker.ENDED, ended)
        assert made["runner"].poll(handle) == progress

    def test_a_run_cancelled_before_a_worker_took_it_is_stopped(
        self, made: Dict[str, Any], prefect: FakePrefect
    ) -> None:
        handle = made["runner"].submit(made["work"])
        prefect.set(_run_of(made, handle)["flow_run"], "CANCELLED")
        assert made["runner"].poll(handle) == Progress("stopped", message="stopped before a worker took it")

    @pytest.mark.parametrize("state", ["FAILED", "COMPLETED"])
    def test_a_run_that_ended_without_ended_json_failed(
        self, made: Dict[str, Any], prefect: FakePrefect, state: str
    ) -> None:
        handle = made["runner"].submit(made["work"])
        prefect.set(_run_of(made, handle)["flow_run"], state, "the flow raised")
        found = made["runner"].poll(handle)
        assert found.phase == "failed" and state in found.error and "ended.json" in found.error

    def test_a_crashed_run_is_submitted_again_once_then_fails(self, made: Dict[str, Any], prefect: FakePrefect) -> None:
        handle = made["runner"].submit(made["work"])
        first = _run_of(made, handle)["flow_run"]
        prefect.set(first, "CRASHED", "the process was killed")
        again = made["runner"].poll(handle)
        assert again.phase == "queued" and "submitted again (attempt 2 of 2)" in again.message
        second = _run_of(made, handle)
        assert second["attempt"] == 2 and second["flow_run"] != first
        assert prefect.runs[second["flow_run"]]["parameters"] == {"job": f"{made['store'].url}/{handle}"}
        prefect.set(second["flow_run"], "CRASHED", "killed again")
        found = made["runner"].poll(handle)
        assert found.phase == "failed" and "killed again" in found.error and "2 attempts" in found.error

    def test_a_running_run_whose_worker_went_silent_is_crashed_and_submitted_again(
        self, made: Dict[str, Any], prefect: FakePrefect
    ) -> None:
        handle = made["runner"].submit(made["work"])
        first = _run_of(made, handle)["flow_run"]
        prefect.set(first, "RUNNING")
        _write(made, handle, worker.ALIVE, {"attempt": first, "beat": 1})
        assert made["runner"].poll(handle).phase == "running"
        time.sleep(0.4)
        again = made["runner"].poll(handle)
        assert again.phase == "queued" and "silent" in again.message
        assert prefect.runs[first]["state_type"] == "CRASHED"
        assert _run_of(made, handle)["attempt"] == 2
        assert not (made["folder"] / handle / worker.ALIVE).exists()

    def test_a_worker_that_keeps_beating_keeps_its_run(self, made: Dict[str, Any], prefect: FakePrefect) -> None:
        handle = made["runner"].submit(made["work"])
        first = _run_of(made, handle)["flow_run"]
        prefect.set(first, "RUNNING")
        for beat in range(6):
            _write(made, handle, worker.ALIVE, {"attempt": first, "beat": beat})
            assert made["runner"].poll(handle).phase == "running"
            time.sleep(0.1)
        assert _run_of(made, handle)["attempt"] == 1

    def test_prefect_busy_a_moment_is_asked_again(self, made: Dict[str, Any], prefect: FakePrefect) -> None:
        handle = made["runner"].submit(made["work"])
        prefect.busy = 2
        assert made["runner"].poll(handle).phase == "queued"
        assert prefect.busy == 0

    def test_prefect_out_of_reach_raises_so_the_job_keeps_running(
        self, made: Dict[str, Any], prefect: FakePrefect
    ) -> None:
        handle = made["runner"].submit(made["work"])
        prefect.down = True
        with pytest.raises(RemoteError, match="503"):
            made["runner"].poll(handle)


class TestStopAndFetch:
    def test_a_run_no_worker_took_is_cancelled(self, made: Dict[str, Any], prefect: FakePrefect) -> None:
        handle = made["runner"].submit(made["work"])
        made["runner"].stop(handle)
        assert (made["folder"] / handle / worker.STOP).exists()
        assert made["runner"].poll(handle).phase == "stopped"

    def test_a_running_run_is_left_to_stop_itself(self, made: Dict[str, Any], prefect: FakePrefect) -> None:
        handle = made["runner"].submit(made["work"])
        run = _run_of(made, handle)["flow_run"]
        prefect.set(run, "RUNNING")
        made["runner"].stop(handle)
        assert (made["folder"] / handle / worker.STOP).exists()
        assert prefect.runs[run]["state_type"] == "RUNNING", "the stop mark stops it between records"

    def test_the_result_is_fetched_once_its_last_file_is_there(self, made: Dict[str, Any], tmp_path: Path) -> None:
        handle = made["runner"].submit(made["work"])
        result = made["folder"] / handle / worker.RESULT
        result.mkdir()
        (result / "rows.json").write_text("{}")
        with pytest.raises(RemoteError, match="has no done.json"):
            made["runner"].fetch(handle, tmp_path / "into")
        (result / "done.json").write_text("{}")
        made["runner"].fetch(handle, tmp_path / "into")
        assert (tmp_path / "into" / "rows.json").is_file()


class TestTheWorkersAttempt:
    @pytest.fixture
    def job(self, tmp_path: Path) -> Dict[str, Any]:
        origin = tmp_path / "origin" / "pictures"
        origin.mkdir(parents=True)
        (origin / "p0.png").write_bytes(b"\1" * 10)
        script = tmp_path / "command.py"
        script.write_text(COMMAND)
        folder = tmp_path / "job"
        (folder / "bundle").mkdir(parents=True)
        (folder / "bundle" / "how.txt").write_text("run")
        stat = (origin / "p0.png").stat()
        files = [{"file": "$DATA_ROOT#pictures/p0.png", "size": stat.st_size, "mtime": int(stat.st_mtime)}]
        argv = [sys.executable, str(script), "{bundle}", "{out}"]
        (folder / worker.JOB).write_text(json.dumps({"argv": argv, "manifest": {"files": files}, "last": "done.json"}))
        return {
            "folder": folder,
            "store": Store(folder.resolve().as_uri()),
            "cache": Cache(tmp_path / "c", max_bytes=10**6),
            "origins": {"DATA_ROOT": Store(origin.parent.resolve().as_uri())},
        }

    def test_beats_while_it_runs(self, job: Dict[str, Any]) -> None:
        (job["folder"] / prefect_queue.RUN).write_text(json.dumps({"flow_run": "A", "attempt": 1}))
        assert worker.run(job["store"], job["cache"], job["origins"], look_s=0.05, attempt="A") == 0
        assert json.loads((job["folder"] / worker.ALIVE).read_text())["attempt"] == "A"
        assert (job["folder"] / "result" / "done.json").is_file()

    def test_one_given_up_puts_nothing_back(self, job: Dict[str, Any]) -> None:
        (job["folder"] / prefect_queue.RUN).write_text(json.dumps({"flow_run": "B", "attempt": 2}))
        assert worker.run(job["store"], job["cache"], job["origins"], look_s=0.05, attempt="A") == worker.REPLACED
        assert not (job["folder"] / "result").exists() and not (job["folder"] / worker.ENDED).exists()


class TestTheFlow:
    def test_runs_portail_worker_run_with_its_attempt(self) -> None:
        file = Path(prefect_queue.FLOW_FOLDER) / "portail_flow.py"
        spec = importlib.util.spec_from_file_location("portail_flow_under_test", file)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)  # Prefect is not installed here: the flow is not made, the command is
        environ = {
            "PORTAIL_WORKER": json.dumps({"command": ["/v/bin/portail", "worker", "run"], "options": ["--cache", "/c"]})
        }
        assert module.command("sftp://s/runs/r1", "run-7", environ) == [
            "/v/bin/portail",
            "worker",
            "run",
            "sftp://s/runs/r1",
            "--cache",
            "/c",
            "--attempt",
            "run-7",
        ]


class TestWorkerStart:
    @pytest.fixture
    def settings(self, tmp_path: Path, prefect: FakePrefect) -> Path:
        origin = tmp_path / "data"
        origin.mkdir()
        file = tmp_path / "compute.yaml"
        file.write_text(f"prefect:\n  api: {prefect.api}\norigin:\n  DATA_ROOT: {origin.resolve().as_uri()}\n")
        create_pool(PrefectApi(prefect.api), "gpu")
        return file

    @pytest.fixture
    def started(self, monkeypatch: pytest.MonkeyPatch) -> List[Dict[str, Any]]:
        calls: List[Dict[str, Any]] = []

        def run(argv: List[str], **kwargs: Any) -> Any:
            calls.append({"argv": argv, **kwargs})
            return type("Done", (), {"returncode": 0})()

        monkeypatch.setattr(prefect_queue.subprocess, "run", run)
        monkeypatch.setattr(prefect_queue.shutil, "which", lambda name: f"/tools/{name}")
        return calls

    def _start(self, settings: Path, tmp_path: Path, **kwargs: Any) -> int:
        return prefect_queue.start_worker(
            settings, "gpu", name="studio", limit=1, cache=tmp_path / "cache", cache_max="1G", **kwargs
        )

    def test_starts_prefect_s_worker_on_the_pool_with_the_flow_on_its_path(
        self, settings: Path, tmp_path: Path, started: List[Dict[str, Any]]
    ) -> None:
        assert self._start(settings, tmp_path) == 0
        (call,) = started
        assert call["argv"] == [
            "/tools/prefect",
            "worker",
            "start",
            "--pool",
            "gpu",
            "--type",
            "process",
            "--name",
            "studio",
            "--limit",
            "1",
        ]
        env = call["env"]
        assert env["PREFECT_API_URL"].endswith("/api") and env["DO_NOT_TRACK"] == "1"
        assert env["PYTHONPATH"].split(":")[0] == str(prefect_queue.FLOW_FOLDER)
        worker_run = json.loads(env["PORTAIL_WORKER"])
        assert worker_run["command"][1:] == ["worker", "run"]
        assert "--cache" in worker_run["options"] and str(settings) in worker_run["options"]

    def test_settings_without_prefect_s_address_are_refused_naming_the_key(
        self, tmp_path: Path, started: List[Dict[str, Any]]
    ) -> None:
        file = tmp_path / "compute.yaml"
        file.write_text("origin: {}\n")
        with pytest.raises(RemoteError, match="prefect: api:"):
            self._start(file, tmp_path)
        assert started == []

    def test_prefect_out_of_reach_is_refused_naming_its_address(
        self, settings: Path, tmp_path: Path, prefect: FakePrefect, started: List[Dict[str, Any]]
    ) -> None:
        prefect.down = True
        with pytest.raises(RemoteError, match=prefect.api):
            self._start(settings, tmp_path)

    def test_a_pool_not_made_is_refused_naming_the_command_that_makes_it(
        self, settings: Path, tmp_path: Path, started: List[Dict[str, Any]]
    ) -> None:
        with pytest.raises(RemoteError, match="portail pool create cpu"):
            prefect_queue.start_worker(settings, "cpu", name="w", limit=1, cache=tmp_path / "c", cache_max="1G")

    def test_an_origin_out_of_reach_is_refused_by_its_root(
        self, settings: Path, tmp_path: Path, started: List[Dict[str, Any]]
    ) -> None:
        (tmp_path / "data").rmdir()
        with pytest.raises(RemoteError, match=r"\$DATA_ROOT"):
            self._start(settings, tmp_path)

    def test_no_prefect_command_is_refused(
        self, settings: Path, tmp_path: Path, started: List[Dict[str, Any]], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(prefect_queue.shutil, "which", lambda name: None)
        with pytest.raises(RemoteError, match="uv tool install prefect"):
            self._start(settings, tmp_path)


class TestTheCommands:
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
            return int(exit.code) if isinstance(exit.code, int) else 1
        finally:
            set_context(None)
        return 0

    def test_pool_create_and_pools(
        self, prefect: FakePrefect, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
    ) -> None:
        file = tmp_path / "compute.yaml"
        file.write_text(f"prefect:\n  api: {prefect.api}\n")
        assert self._portail(["pool", "create", "gpu", "--settings", str(file)], monkeypatch) == 0
        prefect.online("gpu", "studio")
        assert self._portail(["pools", "--settings", str(file)], monkeypatch) == 0
        assert "gpu  READY  1 worker online: studio" in capsys.readouterr().out


class TestOneRunPerKey:
    """Row 2: work with a ``key`` holds ``keys/<key>.json`` in the store while its run goes on; a second submit of the
    key follows that run, submitting nothing."""

    def test_a_second_submit_of_a_key_follows_the_first_run(self, made: Dict[str, Any], prefect: FakePrefect) -> None:
        work = {**made["work"], "key": "embed:pictures/0cadcd84"}
        first = made["runner"].submit(work)
        other = PrefectRunner(prefect.api, made["store"], "gpu")
        assert other.submit(work) == first
        assert len(prefect.runs_of("gpu")) == 1
        assert len(list((made["folder"] / "runs").iterdir())) == 1, "nothing put for the second"

    def test_a_key_whose_run_ended_runs_again(self, made: Dict[str, Any], prefect: FakePrefect) -> None:
        work = {**made["work"], "key": "k1"}
        first = made["runner"].submit(work)
        _write(made, first, worker.ENDED, {"exit": 0, "stop_asked": False, "error": ""})
        second = made["runner"].submit(work)
        assert second != first and len(prefect.runs_of("gpu")) == 2

    def test_two_submits_at_once_make_one_run(self, made: Dict[str, Any], prefect: FakePrefect) -> None:
        import threading

        work = {**made["work"], "key": "k2"}
        handles: List[str] = []
        start = threading.Barrier(4)

        def submit() -> None:
            start.wait(5)
            handles.append(PrefectRunner(prefect.api, made["store"], "gpu").submit(work))

        threads = [threading.Thread(target=submit) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(20)
        assert len(set(handles)) == 1 and len(prefect.runs_of("gpu")) == 1


class TestAStopIgnored:
    def test_is_cancelled_in_prefect_after_its_grace(self, made: Dict[str, Any], prefect: FakePrefect) -> None:
        """Row 11: a run still running ``stop_grace_s`` after its stop is cancelled; Prefect ends its process."""
        runner = PrefectRunner(prefect.api, made["store"], "gpu", stop_grace_s=0.2)
        handle = runner.submit(made["work"])
        run = _run_of(made, handle)["flow_run"]
        prefect.set(run, "RUNNING")
        runner.stop(handle)
        assert runner.poll(handle).phase == "running" and prefect.runs[run]["state_type"] == "RUNNING"
        time.sleep(0.3)
        runner.poll(handle)
        assert prefect.runs[run]["state_type"] == "CANCELLING"
        prefect.set(run, "CANCELLED")
        assert runner.poll(handle) == Progress(
            "stopped", message="stopped — cancelled in Prefect, the stop not taken up in time"
        )


class TestFromTheSettings:
    """``runner_from`` and ``compute_status``: an app reads ``compute.yaml`` through these, never on its own."""

    @staticmethod
    def _settings(tmp_path: Path, text: str) -> Path:
        file = tmp_path / "compute.yaml"
        file.write_text(text)
        return file

    def test_a_runner_on_the_named_store_and_pool(self, tmp_path: Path, prefect: FakePrefect) -> None:
        store = tmp_path / "store"
        file = self._settings(tmp_path, f"prefect: {{api: {prefect.api}}}\nstore: {store.as_uri()}\n")
        runner = prefect_queue.runner_from(file, "gpu")
        assert (runner.pool, runner.store.root, runner.api.api) == ("gpu", str(store), prefect.api)

    def test_settings_without_a_store_are_refused_naming_the_key(self, tmp_path: Path, prefect: FakePrefect) -> None:
        file = self._settings(tmp_path, f"prefect: {{api: {prefect.api}}}\n")
        with pytest.raises(RemoteError, match="store:"):
            prefect_queue.runner_from(file, "gpu")

    def test_the_status_lists_the_pools(self, tmp_path: Path, prefect: FakePrefect) -> None:
        create_pool(PrefectApi(prefect.api), "gpu")
        file = self._settings(tmp_path, f"prefect: {{api: {prefect.api}}}\nstore: {tmp_path.as_uri()}\n")
        said = prefect_queue.compute_status(file)
        assert said["configured"] is True and said["error"] == ""
        assert [pool["pool"] for pool in said["pools"]] == ["gpu"]

    def test_no_settings_is_said_never_raised(self, tmp_path: Path) -> None:
        said = prefect_queue.compute_status(tmp_path / "none.yaml")
        assert said == {"settings": str(tmp_path / "none.yaml"), "configured": False, "pools": [], "error": ""}

    def test_prefect_out_of_reach_is_said_never_raised(self, tmp_path: Path, prefect: FakePrefect) -> None:
        prefect.down = True
        file = self._settings(tmp_path, f"prefect: {{api: {prefect.api}}}\nstore: {tmp_path.as_uri()}\n")
        said = prefect_queue.compute_status(file)
        assert said["configured"] is True and said["pools"] == [] and "503" in said["error"]
