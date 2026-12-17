"""Prefect as the queue of remote jobs: pools, the runner, and starting a worker.

Prefect runs in its own environment (``uv tool install prefect``) on the server's machine and on each worker; portail
talks to its REST API (``PREFECT_API_URL``, basic auth from ``PREFECT_API_AUTH_STRING``) and never imports it.

- A POOL is a Prefect ``process`` work pool with the flow :data:`FLOW` and its deployment ``portail-job/<pool>``
  (:func:`create_pool`, ``portail pool create``), whose entrypoint ``portail_flow:run_job`` is the file in
  :data:`FLOW_FOLDER`. A worker reads it from there, so Prefect's environment needs nothing of portail.
- :class:`PrefectRunner` is :class:`portail.jobs.remote.Runner` over a pool and a :class:`Store`: a job is the folder
  ``runs/<id>/`` there (``portail.remote.worker``), and ``run.json`` says which flow run is its attempt.
- The LEASE is portail's own: a worker writes ``alive`` every few seconds; a run whose ``alive`` does not change for
  ``lease_s`` (by this machine's clock, so no two clocks are compared) is set ``CRASHED`` and submitted again, as a
  crashed one is, up to ``tries`` attempts. A worker that was given up finds another attempt in ``run.json`` and puts
  nothing back.
- :func:`start_worker` (``portail worker start``) checks the machine, then starts Prefect's process worker on a pool.
"""

import base64
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple
from urllib.parse import quote

from loggair import get_logger

from portail.jobs.remote import Progress
from portail.remote import RemoteError
from portail.remote import worker as job_files
from portail.remote.store import Store

logger = get_logger(__name__)

FLOW = "portail-job"
ENTRYPOINT = "portail_flow:run_job"
#: The folder of the flow file, put first on a worker's ``PYTHONPATH``.
FLOW_FOLDER = Path(__file__).resolve().parent / "flow"
#: What a job folder says of its attempt: ``{"flow_run": <id>, "attempt": <n>}``.
RUN = job_files.RUN
RUNS = "runs"
LEASE_S = 120.0
TRIES = 2
TIMEOUT_S = 20.0
WAITING = ("SCHEDULED", "PENDING", "PAUSED")


class PrefectApi:
    """Prefect's REST API at ``api`` (``http://host:4200/api``); a request that fails raises :class:`RemoteError`."""

    def __init__(self, api: str, *, auth: Optional[str] = None) -> None:
        self.api = api.rstrip("/")
        self._auth = auth if auth is not None else os.environ.get("PREFECT_API_AUTH_STRING")

    def call(self, method: str, path: str, body: Any = None, *, missing_ok: bool = False) -> Any:
        """The answer of ``method path``; ``None`` for a 404 when ``missing_ok``."""
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(f"{self.api}/{path.lstrip('/')}", data=data, method=method)
        request.add_header("content-type", "application/json")
        if self._auth:
            request.add_header("authorization", "Basic " + base64.b64encode(self._auth.encode("utf-8")).decode())
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_S) as answer:
                text = answer.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 404 and missing_ok:
                return None
            if exc.code == 409:
                raise _Exists(path) from exc
            detail = exc.read().decode("utf-8", errors="replace")[:300]
            raise RemoteError(f"Prefect at {self.api} answered {exc.code} to {method} {path}: {detail}") from exc
        except (urllib.error.URLError, OSError) as exc:
            raise RemoteError(f"Prefect at {self.api} cannot be reached: {exc}") from exc
        return json.loads(text) if text else None

    def healthy(self) -> None:
        """Raises :class:`RemoteError` naming the address unless the server answers."""
        self.call("GET", "health")

    def pool(self, pool: str) -> Optional[Dict[str, Any]]:
        return self.call("GET", f"work_pools/{quote(pool)}", missing_ok=True)  # type: ignore[no-any-return]

    def workers_online(self, pool: str) -> List[str]:
        found = self.call(
            "POST", f"work_pools/{quote(pool)}/workers/filter", {"workers": {"status": {"any_": ["ONLINE"]}}}
        )
        return [str(one["name"]) for one in found or []]

    def deployment(self, pool: str) -> Optional[Dict[str, Any]]:
        found = self.call("GET", f"deployments/name/{FLOW}/{quote(pool)}", missing_ok=True)
        return dict(found) if found is not None else None

    def flow_run(self, run: str) -> Dict[str, Any]:
        return self.call("GET", f"flow_runs/{run}")  # type: ignore[no-any-return]

    def set_state(self, run: str, state: str, message: str = "", *, force: bool = False) -> Dict[str, Any]:
        body = {"state": {"type": state, "message": message}, "force": force}
        return self.call("POST", f"flow_runs/{run}/set_state", body)  # type: ignore[no-any-return]


class _Exists(RemoteError):
    """A 409: what was to be made is there already."""


def create_pool(api: PrefectApi, pool: str) -> Dict[str, Any]:
    """Pool ``pool``: a ``process`` work pool, the flow :data:`FLOW` and the deployment ``portail-job/<pool>``.

    Made again, it changes nothing. Raises :class:`RemoteError` for a pool of that name of another type.
    """
    try:
        api.call("POST", "work_pools/", {"name": pool, "type": "process"})
    except _Exists:
        found = api.pool(pool) or {}
        if found.get("type") != "process":
            raise RemoteError(f"{pool} is a {found.get('type')} pool — a portail pool is a process pool; name another")
    flow = api.call("POST", "flows/", {"name": FLOW})
    return api.call(  # type: ignore[no-any-return]
        "POST",
        "deployments/",
        {
            "name": pool,
            "flow_id": flow["id"],
            "work_pool_name": pool,
            "entrypoint": ENTRYPOINT,
            "enforce_parameter_schema": False,
            "description": "One portail job folder run by `portail worker run`.",
        },
    )


def pools_of(api: PrefectApi) -> List[Dict[str, Any]]:
    """Every pool: ``{pool, type, status, workers}`` (the workers online), by name."""
    found = sorted(api.call("POST", "work_pools/filter", {}) or [], key=lambda pool: str(pool["name"]))
    return [
        {
            "pool": pool["name"],
            "type": pool.get("type"),
            "status": (api.pool(pool["name"]) or pool).get("status"),
            "workers": api.workers_online(pool["name"]),
        }
        for pool in found
    ]


class PrefectRunner:
    """:class:`portail.jobs.remote.Runner` over Prefect pool ``pool`` and the store its job folders are in.

    Args:
        api: Prefect's REST API (``http://studio.local:4200/api``).
        store: Where ``runs/<id>/`` are written — the same URL every worker reaches.
        pool: The pool, made by :func:`create_pool`.
        name: The runner's name in the handles file.
        lease_s: How long a running run's worker may stay silent before it is taken as lost.
        tries: How many attempts a run is given.
    """

    def __init__(
        self,
        api: str,
        store: Store,
        pool: str,
        *,
        name: str = "prefect",
        lease_s: float = LEASE_S,
        tries: int = TRIES,
        auth: Optional[str] = None,
    ) -> None:
        self.api = PrefectApi(api, auth=auth)
        self.store = store
        self.pool = pool
        self.name = name
        self.lease_s = lease_s
        self.tries = tries
        self._heard: Dict[str, Tuple[str, float]] = {}

    # --- the Runner -----------------------------------------------------------------------------------------

    def submit(self, work: Mapping[str, Any]) -> str:
        """``work`` = ``{bundle: <folder>, argv, manifest, last}``: the bundle and ``job.json`` put in a new job folder,
        and a run of the pool's deployment started on it. Answers the folder's name in the store (``runs/<id>``)."""
        deployment = self._deployment()
        handle = f"{RUNS}/{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:8]}"
        self.store.put_folder(Path(work["bundle"]), f"{handle}/{job_files.BUNDLE}")
        job = {key: work[key] for key in ("argv", "manifest", "last") if key in work}
        self.store.write_text(f"{handle}/{job_files.JOB}", json.dumps(job))
        self._start(deployment, handle, 1)
        logger.info(f"{self.name}: {handle} submitted to {self.pool}")
        return handle

    def poll(self, handle: str) -> Progress:
        """How the run stands, from Prefect's state and the job folder; raises where either cannot be reached."""
        ended = self._read(handle, job_files.ENDED)
        if ended is not None:
            return _ending(ended)
        said = self._run(handle)
        state = self.api.flow_run(said["flow_run"])
        kind = str(state.get("state_type") or "SCHEDULED")
        why = str((state.get("state") or {}).get("message") or "")
        if kind in WAITING:
            online = self.api.workers_online(self.pool)
            if not online:
                return Progress("queued", message=f"queued — no worker online in {self.pool}")
            return Progress(
                "queued", message=f"queued in {self.pool} ({len(online)} worker{'s' * (len(online) > 1)} online)"
            )
        if kind in ("RUNNING", "CANCELLING"):
            if self._silent(handle, said):
                self.api.set_state(said["flow_run"], "CRASHED", "its worker went silent", force=True)
                return self._again(handle, said, f"its worker went silent for {self.lease_s:.0f} s")
            progress = self._read(handle, job_files.PROGRESS) or {}
            phase = str(progress.get("phase") or "running")
            return Progress(
                phase if phase in ("fetching", "running") else "running",
                progress.get("done"),
                progress.get("total"),
                str(progress.get("message") or ""),
            )
        if kind == "CANCELLED":
            return Progress("stopped", message="stopped before a worker took it")
        if kind == "CRASHED":
            return self._again(handle, said, f"its run crashed: {why}" if why else "its run crashed")
        return Progress("failed", error=f"the run ended {kind} without {job_files.ENDED}{': ' + why if why else ''}")

    def stop(self, handle: str) -> None:
        """The stop mark written; a run no worker took yet is cancelled, a running one stops between records."""
        self.store.write_text(f"{handle}/{job_files.STOP}", "")
        said = self._run(handle)
        if str(self.api.flow_run(said["flow_run"]).get("state_type")) in WAITING:
            self.api.set_state(said["flow_run"], "CANCELLING", "stopped")

    def fetch(self, handle: str, into: Path) -> None:
        """The result folder, fetched once its last file is there."""
        job = json.loads(self.store.read_text(f"{handle}/{job_files.JOB}"))
        self.store.get_folder(f"{handle}/{job_files.RESULT}", into, needs=job.get("last"))

    # --- inside ---------------------------------------------------------------------------------------------

    def _deployment(self) -> Dict[str, Any]:
        found = self.api.deployment(self.pool)
        if found is None:
            raise RemoteError(f"Prefect has no pool {self.pool} — make it with `portail pool create {self.pool}`")
        return found

    def _start(self, deployment: Mapping[str, Any], handle: str, attempt: int) -> None:
        run = self.api.call(
            "POST",
            f"deployments/{deployment['id']}/create_flow_run",
            {"parameters": {"job": f"{self.store.url}/{handle}"}, "name": f"{handle.split('/')[-1]}-{attempt}"},
        )
        self.store.write_text(f"{handle}/{RUN}", json.dumps({"flow_run": run["id"], "attempt": attempt}))
        self._heard.pop(handle, None)

    def _again(self, handle: str, said: Mapping[str, Any], why: str) -> Progress:
        attempt = int(said.get("attempt", 1))
        if attempt >= self.tries:
            return Progress("failed", error=f"{why} — given up after {attempt} attempts")
        for name in (job_files.ALIVE, job_files.PROGRESS):
            self.store.remove(f"{handle}/{name}")
        self._start(self._deployment(), handle, attempt + 1)
        logger.warning(f"{self.name}: {handle}: {why}; submitted again")
        return Progress("queued", message=f"{why} — submitted again (attempt {attempt + 1} of {self.tries})")

    def _silent(self, handle: str, said: Mapping[str, Any]) -> bool:
        """Whether the worker's ``alive`` has not changed for ``lease_s`` by this machine's clock."""
        beat = self._text(handle, job_files.ALIVE) or ""
        heard = self._heard.get(handle)
        now = time.monotonic()
        if heard is None or heard[0] != beat:
            self._heard[handle] = (beat, now)
            return False
        return now - heard[1] > self.lease_s

    def _run(self, handle: str) -> Dict[str, Any]:
        found = self._read(handle, RUN)
        if found is None:
            raise RemoteError(f"{self.store.url}/{handle} has no {RUN}")
        return found

    def _text(self, handle: str, name: str) -> Optional[str]:
        try:
            return self.store.read_text(f"{handle}/{name}")
        except RemoteError:
            return None

    def _read(self, handle: str, name: str) -> Optional[Dict[str, Any]]:
        text = self._text(handle, name)
        if text is None:
            return None
        try:
            found = json.loads(text)
        except ValueError:
            return None
        return found if isinstance(found, dict) else None


def _ending(ended: Mapping[str, Any]) -> Progress:
    code = int(ended.get("exit", 1))
    error = str(ended.get("error") or "")
    if code == 0:
        return Progress("done", message="done")
    if code == job_files.STOPPED:
        return Progress("stopped", message=error or "stopped")
    return Progress("failed", error=error or f"the command exited {code}")


# --- a worker -------------------------------------------------------------------------------------------------


def start_worker(
    settings: Path,
    pool: str,
    *,
    name: str = "",
    limit: int = 1,
    cache: Path,
    cache_max: str,
    prefect: str = "prefect",
) -> int:
    """This machine checked, then Prefect's process worker started on ``pool``; its exit code.

    Checked, each refusal naming what is wrong: the settings name Prefect's address (``prefect: api:``), Prefect
    answers, the pool is made, every origin answers, the cache's folder can be written, the ``prefect`` command is
    found. The flow runs ``portail worker run`` with ``--cache``, ``--cache-max`` and ``--settings`` as given here.
    """
    from portail.remote.cache import size_of

    said = job_files.compute_config(settings)
    address = str((said.get("prefect") or {}).get("api") or "")
    if not address:
        raise RemoteError(f"{settings}: name Prefect's address under `prefect: api:` (http://<host>:4200/api)")
    api = PrefectApi(address)
    api.healthy()
    if api.deployment(pool) is None:
        raise RemoteError(f"Prefect has no pool {pool} — make it with `portail pool create {pool}`")
    known_hosts = Path(said["known_hosts"]).expanduser() if said.get("known_hosts") else None
    for root, url in (said.get("origin") or {}).items():
        try:
            if not Store(str(url), known_hosts=known_hosts).exists(""):
                raise RemoteError(f"{url} is no folder")
        except (RemoteError, OSError) as exc:
            raise RemoteError(f"the origin of ${root} cannot be read: {exc}") from exc
    size_of(cache_max)
    folder = Path(cache).expanduser()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        probe = folder / f".written-{os.getpid()}"
        probe.write_text("", encoding="utf-8")
        probe.unlink()
    except OSError as exc:
        raise RemoteError(f"the cache's folder {folder} cannot be written: {exc}") from exc
    command = shutil.which(prefect)
    if command is None:
        raise RemoteError(
            f"no `{prefect}` command here — install Prefect in its own environment: uv tool install prefect"
        )
    beside = Path(sys.executable).with_name("portail")
    portail = str(beside) if beside.is_file() else shutil.which("portail") or "portail"
    options = ["--cache", str(folder), "--cache-max", cache_max, "--settings", str(settings)]
    worker_run = {"command": [portail, "worker", "run"], "options": options}
    env = {
        **os.environ,
        "PREFECT_API_URL": api.api,
        "PYTHONPATH": os.pathsep.join(part for part in (str(FLOW_FOLDER), os.environ.get("PYTHONPATH", "")) if part),
        "PORTAIL_WORKER": json.dumps(worker_run),
        "DO_NOT_TRACK": "1",
    }
    argv = [command, "worker", "start", "--pool", pool, "--type", "process"]
    argv += ["--name", name or socket.gethostname(), "--limit", str(limit)]
    logger.info(f"starting Prefect's worker on {pool} at {api.api}")
    return int(subprocess.run(argv, env=env, check=False).returncode)


__all__ = [
    "ENTRYPOINT",
    "FLOW",
    "FLOW_FOLDER",
    "LEASE_S",
    "RUN",
    "TRIES",
    "PrefectApi",
    "PrefectRunner",
    "create_pool",
    "pools_of",
    "start_worker",
]
