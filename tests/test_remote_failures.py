"""EVERY FAILURE ON A REAL QUEUE (slow): a Prefect server, two ``portail worker start`` processes, and two SFTP servers
inside the test — the data's origin and the store — each started by the test on a free port. One test per row of the
failure table (``docs/remote.md``) that only a real queue can prove; the other rows are proven by the fast tests the
table names.

Prefect is never installed in the suite's environment: ``PORTAIL_TEST_PREFECT`` names the ``prefect`` command of an
environment of its own, and the module skips without it."""

import json
import os
import signal
import subprocess
import sys
import threading
import urllib.request
from pathlib import Path
from typing import Any, Dict, Iterator, List

import pytest

from portail.jobs import Job, Jobs
from portail.jobs.remote import Handles, line_of
from portail.remote.prefect_queue import PrefectApi, PrefectRunner, create_pool
from portail.remote.store import Store
from tests.sftp_server import SftpServer
from tests.test_prefect_real import PREFECT, _free_port, _stop, _until

pytestmark = pytest.mark.slow

#: The command a job runs: reads the file its bundle names under $DATA_ROOT, then works ``seconds`` seconds, saying
#: how far it is every second, then writes its result.
COMMAND = r"""
import json, os, pathlib, sys, time
bundle, out = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
said = json.loads((bundle / "how.json").read_text())
read = (pathlib.Path(os.environ["DATA_ROOT"]) / said["file"]).read_bytes()
for second in range(said["seconds"]):
    if (out / "stop").exists():
        sys.exit(3)
    (out / "progress.json").write_text(json.dumps(
        {"phase": "running", "done": second, "total": said["seconds"], "message": f"second {second}"}))
    time.sleep(1)
(out / "rows.json").write_text(json.dumps({"read": len(read)}))
(out / "done.json").write_text("{}")
"""
LEASE_S = 25.0


class Queue:
    """What the module started: Prefect, two workers, the origin's and the store's SFTP servers."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.port = _free_port()
        self.api = f"http://127.0.0.1:{self.port}/api"
        self.env = {
            **os.environ,
            "PREFECT_HOME": str(folder / "home"),
            "PREFECT_SERVER_ANALYTICS_ENABLED": "false",
            "DO_NOT_TRACK": "1",
            "PREFECT_API_URL": self.api,
            "PATH": f"{Path(PREFECT).parent}{os.pathsep}{os.environ.get('PATH', '')}",
        }
        self.origin_folder = folder / "origin"
        (self.origin_folder / "pictures").mkdir(parents=True)
        self.origin = SftpServer(folder / "origin-keys")
        self.store_server = SftpServer(folder / "store-keys")
        (folder / "store").mkdir()
        self.server: "subprocess.Popen[bytes]" = self._serve()
        self.workers: Dict[str, "subprocess.Popen[bytes]"] = {}
        self.script = folder / "command.py"
        self.script.write_text(COMMAND)

    # --- Prefect ---------------------------------------------------------------------------------------------

    def _serve(self) -> "subprocess.Popen[bytes]":
        server = subprocess.Popen(
            [PREFECT, "server", "start", "--host", "127.0.0.1", "--port", str(self.port)],
            env=self.env,
            stdout=open(self.folder / "server.log", "ab"),
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )

        def healthy() -> bool:
            try:
                with urllib.request.urlopen(f"{self.api}/health", timeout=2) as answer:
                    return bool(answer.status == 200)
            except OSError:
                return False

        _until(healthy, 90, "the Prefect server answering")
        return server

    def restart_prefect(self) -> None:
        _stop(self.server)
        self.server = self._serve()

    # --- workers ---------------------------------------------------------------------------------------------

    def settings(self) -> Path:
        file = self.folder / "compute.yaml"
        if not file.exists():
            file.write_text(
                f"prefect:\n  api: {self.api}\n"
                f"origin:\n  DATA_ROOT: {self.origin.url(self.origin_folder)}\n"
                f"known_hosts: {self.folder / 'known_hosts'}\n"
            )
            (self.folder / "known_hosts").write_text(
                self.origin.known_hosts.read_text() + self.store_server.known_hosts.read_text()
            )
        return file

    def start_worker(self, name: str) -> None:
        portail = Path(sys.executable).with_name("portail")
        self.workers[name] = subprocess.Popen(
            [str(portail), "worker", "start", "--pool", "test", "--name", name, "--settings", str(self.settings())]
            + ["--cache", str(self.folder / f"cache-{name}"), "--cache-max", "10M", "--prefect", PREFECT],
            env=self.env,
            stdout=open(self.folder / f"worker-{name}.log", "ab"),
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )

    def kill_worker_running(self, flow_run: str) -> str:
        """The worker running ``flow_run`` killed as a machine dies: SIGKILL to it and to the run's own processes.
        Answers its name."""
        pid = int(str(PrefectApi(self.api).flow_run(flow_run)["infrastructure_pid"]).rsplit(":", 1)[-1])
        name = self._worker_of(pid)
        for group in {os.getpgid(pid), self.workers[name].pid}:
            try:
                os.killpg(group, signal.SIGKILL)
            except ProcessLookupError:
                pass
        self.workers[name].wait(10)
        return name

    def _worker_of(self, pid: int) -> str:
        mine = {process.pid: name for name, process in self.workers.items()}
        while pid > 1:
            if pid in mine:
                return mine[pid]
            pid = int(subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True, text=True).stdout)
        raise AssertionError("the run's process is no worker's")

    # --- jobs ------------------------------------------------------------------------------------------------

    def runner(self, pool: str = "test", **kwargs: Any) -> PrefectRunner:
        store = Store(self.store_server.url(self.folder / "store"), known_hosts=self.folder / "known_hosts")
        return PrefectRunner(self.api, store, pool, lease_s=kwargs.pop("lease_s", LEASE_S), **kwargs)

    def work(self, name: str, seconds: int, size: int = 250, **extra: Any) -> Dict[str, Any]:
        """A job reading a file of its own (``pictures/<name>.png``, ``size`` bytes) for ``seconds`` seconds."""
        picture = self.origin_folder / "pictures" / f"{name}.png"
        picture.write_bytes(b"\1" * size)
        bundle = self.folder / f"bundle-{name}"
        bundle.mkdir()
        (bundle / "how.json").write_text(json.dumps({"file": f"pictures/{name}.png", "seconds": seconds}))
        stat = picture.stat()
        files = [{"file": f"$DATA_ROOT#pictures/{name}.png", "size": stat.st_size, "mtime": int(stat.st_mtime)}]
        argv = [sys.executable, str(self.script), "{bundle}", "{out}"]
        return {"bundle": str(bundle), "argv": argv, "manifest": {"files": files}, "last": "done.json", **extra}

    def close(self) -> None:
        for process in self.workers.values():
            _stop(process)
        _stop(self.server)
        self.origin.close()
        self.store_server.close()


@pytest.fixture(scope="module")
def queue(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Queue]:
    if not PREFECT or not Path(PREFECT).is_file():
        pytest.skip("PORTAIL_TEST_PREFECT names no prefect command")
    made = Queue(tmp_path_factory.mktemp("failures"))
    try:
        create_pool(PrefectApi(made.api), "test")
        create_pool(PrefectApi(made.api), "empty")
        made.start_worker("w1")
        made.start_worker("w2")
        _until(lambda: len(PrefectApi(made.api).workers_online("test")) == 2, 90, "both workers coming online")
        yield made
    finally:
        made.close()


def _ended(job: Job, seconds: float = 240) -> Dict[str, Any]:
    _until(lambda: not job.state()["running"], seconds, f"{job.title} ending")
    return dict(job.state())


def _flow_run(runner: PrefectRunner, handle: str) -> str:
    return str(json.loads(runner.store.read_text(f"{handle}/run.json"))["flow_run"])


def test_no_worker_online_is_said(queue: Queue) -> None:
    """Row 12."""
    jobs = Jobs()
    job = jobs.start_remote(
        "empty", "empty", queue.runner("empty"), queue.work("empty", 1), kind="t", into=queue.folder / "i-e", look_s=0.5
    )
    _until(lambda: job.state()["message"] == "queued — no worker online in empty", 30, "the queue saying so")
    assert job.state()["phase"] == "queued"
    jobs.stop(job.id)
    assert _ended(job, 60)["status"] == "stopped"


def test_two_submits_of_one_key_at_once_make_one_run(queue: Queue) -> None:
    """Row 2."""
    work = queue.work("key", 2, key="embed:pictures/key")
    runs = queue.folder / "store" / "runs"
    before = set(runs.iterdir()) if runs.is_dir() else set()
    handles: List[str] = []
    start = threading.Barrier(2)

    def submit() -> None:
        start.wait(10)
        handles.append(queue.runner().submit(work))

    threads = [threading.Thread(target=submit) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert len(handles) == 2 and handles[0] == handles[1]
    assert len(set(runs.iterdir()) - before) == 1
    runner = queue.runner()
    _until(lambda: runner.poll(handles[0]).phase == "done", 120, "the one run ending")


def test_an_origin_out_of_reach_is_said_and_waited_for(queue: Queue) -> None:
    """Row 5: the origin stops; the worker says since when and asks again until it is back."""
    port, key = queue.origin.port, queue.origin.key
    queue.origin.close()
    jobs = Jobs()
    job = jobs.start_remote(
        "origin", "origin", queue.runner(), queue.work("origin", 1), kind="t", into=queue.folder / "i-o", look_s=0.5
    )
    _until(lambda: "unreachable since" in job.state()["message"], 120, "the worker saying the origin is out of reach")
    queue.origin = SftpServer(queue.folder / "origin-keys", port=port, key=key)
    state = _ended(job)
    assert state["status"] == "done", state
    assert json.loads((queue.folder / "i-o" / "rows.json").read_text())["read"] == 250


def test_prefect_restarted_mid_run_loses_nothing(queue: Queue) -> None:
    """Row 7."""
    jobs = Jobs()
    job = jobs.start_remote(
        "prefect", "prefect", queue.runner(), queue.work("prefect", 20), kind="t", into=queue.folder / "i-p", look_s=0.5
    )
    _until(lambda: job.state()["message"].startswith("second"), 120, "the run going")
    queue.restart_prefect()
    state = _ended(job)
    assert state["status"] == "done", state
    assert (queue.folder / "i-p" / "rows.json").is_file()


def test_this_server_restarted_follows_the_run_on(queue: Queue) -> None:
    """Row 8: the run submitted by a server that went away is taken up by the next from its handles file."""
    runner = queue.runner()
    handles = Handles(lambda: queue.folder / "workspace")
    into = queue.folder / "i-r"
    handle = runner.submit(queue.work("restart", 10))
    handles.keep(line_of(Job("j1", "restart", "restart"), runner, handle, "t", into))
    finished: List[Path] = []
    again = Jobs()
    (job,) = again.reattach({runner.name: queue.runner()}, handles, {"t": lambda job: finished.append(into)})
    state = _ended(job)
    assert state["status"] == "done", state
    assert (into / "rows.json").is_file() and finished == [into]
    assert handles.read() == []


def test_a_worker_killed_mid_run_is_taken_over_by_the_other(queue: Queue) -> None:
    """Row 1: the worker dies as a machine does; its run's lease lapses and the run is submitted again, and the
    other worker finishes it."""
    runner = queue.runner()
    jobs = Jobs()
    job = jobs.start_remote(
        "kill", "kill", runner, queue.work("kill", 15), kind="t", into=queue.folder / "i-k", look_s=0.5
    )
    _until(lambda: job.state()["message"].startswith("second"), 120, "the run going")
    handle = str(sorted((queue.folder / "store" / "runs").iterdir())[-1].relative_to(queue.folder / "store"))
    killed = queue.kill_worker_running(_flow_run(runner, handle))
    try:
        _until(lambda: "silent" in job.state()["message"], LEASE_S + 60, "the lease lapsing")
        state = _ended(job, 300)
        assert state["status"] == "done", state
        assert json.loads(runner.store.read_text(f"{handle}/run.json"))["attempt"] == 2
        assert (queue.folder / "i-k" / "rows.json").is_file()
    finally:
        queue.start_worker(killed)
