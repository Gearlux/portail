"""THE WHOLE QUEUE ON A REAL PREFECT (slow): a Prefect server and ``portail worker start`` started by the test on a
free port with their own ``PREFECT_HOME``, a pool made by ``create_pool``, and remote jobs of :class:`Jobs` run
through :class:`PrefectRunner` — one to its result, one stopped while it runs.

Prefect is never installed in the suite's environment: ``PORTAIL_TEST_PREFECT`` names the ``prefect`` command of an
environment of its own (``uv tool install prefect``), and the test skips without it."""

import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, Iterator

import pytest

from portail.jobs import Jobs
from portail.remote.prefect_queue import PrefectApi, PrefectRunner, create_pool
from portail.remote.store import Store
from tests.test_worker_run import COMMAND

pytestmark = pytest.mark.slow

PREFECT = os.environ.get("PORTAIL_TEST_PREFECT", "")


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _stop(process: "subprocess.Popen[bytes]") -> None:
    """The process and everything it started (its own session) ended."""
    try:
        os.killpg(process.pid, signal.SIGTERM)
        process.wait(20)
    except (ProcessLookupError, subprocess.TimeoutExpired):
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def _until(check: Any, seconds: float, what: str) -> Any:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        found = check()
        if found:
            return found
        time.sleep(0.5)
    pytest.fail(f"{what} did not happen in {seconds:.0f} s")


@pytest.fixture(scope="module")
def queue(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Dict[str, Any]]:
    if not PREFECT or not Path(PREFECT).is_file():
        pytest.skip("PORTAIL_TEST_PREFECT names no prefect command")
    folder = tmp_path_factory.mktemp("prefect")
    port = _free_port()
    api = f"http://127.0.0.1:{port}/api"
    env = {
        **os.environ,
        "PREFECT_HOME": str(folder / "home"),
        "PREFECT_SERVER_ANALYTICS_ENABLED": "false",
        "DO_NOT_TRACK": "1",
        "PREFECT_API_URL": api,
    }
    server = subprocess.Popen(
        [PREFECT, "server", "start", "--host", "127.0.0.1", "--port", str(port)],
        env=env,
        stdout=open(folder / "server.log", "wb"),
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    started = []
    try:

        def healthy() -> bool:
            try:
                with urllib.request.urlopen(f"{api}/health", timeout=2) as answer:
                    return bool(answer.status == 200)
            except OSError:
                return False

        _until(healthy, 90, "the Prefect server answering")
        create_pool(PrefectApi(api), "test")
        origin = folder / "origin"
        (origin / "pictures").mkdir(parents=True)
        (origin / "pictures" / "p0.png").write_bytes(b"\1" * 250)
        settings = folder / "compute.yaml"
        settings.write_text(f"prefect:\n  api: {api}\norigin:\n  DATA_ROOT: {origin.resolve().as_uri()}\n")
        portail = Path(sys.executable).with_name("portail")
        worker = subprocess.Popen(
            [str(portail), "worker", "start", "--pool", "test", "--name", "suite", "--settings", str(settings)]
            + ["--cache", str(folder / "cache"), "--cache-max", "10M", "--prefect", PREFECT],
            env={**env, "PATH": f"{Path(PREFECT).parent}{os.pathsep}{env.get('PATH', '')}"},
            stdout=open(folder / "worker.log", "wb"),
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        started.append(worker)
        _until(lambda: PrefectApi(api).workers_online("test"), 90, "the worker coming online")
        script = folder / "command.py"
        script.write_text(COMMAND)
        store = folder / "store"
        store.mkdir()
        yield {"api": api, "folder": folder, "origin": origin, "script": script, "store": store}
    finally:
        for process in started:
            _stop(process)
        _stop(server)


def _work(queue: Dict[str, Any], how: str, name: str) -> Dict[str, Any]:
    bundle = queue["folder"] / f"bundle-{name}"
    bundle.mkdir()
    (bundle / "how.txt").write_text(how)
    stat = (queue["origin"] / "pictures" / "p0.png").stat()
    files = [{"file": "$DATA_ROOT#pictures/p0.png", "size": stat.st_size, "mtime": int(stat.st_mtime)}]
    argv = [sys.executable, str(queue["script"]), "{bundle}", "{out}"]
    return {"bundle": str(bundle), "argv": argv, "manifest": {"files": files}, "last": "done.json"}


def _runner(queue: Dict[str, Any]) -> PrefectRunner:
    return PrefectRunner(queue["api"], Store(queue["store"].resolve().as_uri()), "test", lease_s=60)


def test_a_job_runs_on_the_worker_and_its_result_is_fetched(queue: Dict[str, Any]) -> None:
    jobs = Jobs()
    into = queue["folder"] / "into-done"
    job = jobs.start_remote(
        "done", "done", _runner(queue), _work(queue, "run", "done"), kind="t", into=into, look_s=0.5
    )
    _until(lambda: not job.state()["running"], 180, "the job ending")
    assert job.state()["status"] == "done", job.state()
    assert json.loads((into / "rows.json").read_text())["read"] == 250


def test_a_job_stopped_while_it_runs_ends_stopped(queue: Dict[str, Any]) -> None:
    jobs = Jobs()
    into = queue["folder"] / "into-stop"
    job = jobs.start_remote(
        "stop", "stop", _runner(queue), _work(queue, "wait-for-stop", "stop"), kind="t", into=into, look_s=0.5
    )
    _until(lambda: job.state()["message"] == "halfway" or not job.state()["running"], 180, "the run going")
    assert job.state()["running"], job.state()
    jobs.stop(job.id)
    _until(lambda: not job.state()["running"], 120, "the job ending")
    assert job.state()["status"] == "stopped", job.state()
    assert not into.exists()
