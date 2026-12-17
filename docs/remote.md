# Work on another machine: the store, the cache, the worker and the queue

`portail.remote` holds what a run on another machine moves and the worker that runs it. Install it with the
`remote` extra (`pip install portail[remote]`: fsspec and paramiko, for SFTP). How the server follows such a run is
[a remote job](jobs.md#a-remote-job).

## The store

A store is a folder reached by URL: `file:///<folder>` on this machine, `sftp://[user@]host[:port]/<folder>` on
another. Names inside it are relative and `/`-separated.

```python
from portail.remote.store import Store

store = Store("sftp://me@files.local/srv/runs")
store.put_folder(Path("bundle"), "r1/bundle")
store.put_folder(Path("out"), "r1/result", last="done.json")   # done.json written after every other file
result = store.get_folder("r1/result", Path("result"), needs="done.json")
store.create("keys/k1/lease", "worker-a")                       # True for one caller only
```

- Every file is written under a temporary name (`….part`) and renamed: it is there whole or not at all.
- `put_folder(last=)` writes the named file last and takes an old one away first, so a reader that finds it finds
  the folder whole. `get_folder` fetches into staging beside `into` and renames it, replacing what was there; a folder
  without the file `needs` names is refused before anything is fetched.
- `write_text`, `read_text`, `exists`, `info` (`{size, mtime}`), `remove` (a folder with what it holds).
- An SFTP host is trusted only when its key is in `~/.ssh/known_hosts` or in the file `known_hosts=` names, never
  added on first sight; the login is the user's keys or agent, or a password in the URL.

## The cache

A worker keeps a copy of the files its jobs read, held by MANIFEST: each file named by its root,
`$NAME#<path under the root>`, with its size and its time in whole seconds.

```json
{"files": [{"file": "$DATA_ROOT#pictures/p0.png", "size": 596, "mtime": 1797518096}]}
```

```python
from portail.remote.cache import Cache, size_of

cache = Cache(Path("~/.cache/portail"), max_bytes=size_of("500G"))
origins = {"DATA_ROOT": Store("sftp://me@files.local/srv/data")}
with cache.holding(manifest, origins) as roots:                # {"DATA_ROOT": "~/.cache/portail/data/DATA_ROOT"}
    subprocess.run(argv, env={**os.environ, **roots})
```

- A file missing, or of another size or time, is fetched from its root's origin; its time is set to the origin's, so
  the next job finds it equal and fetches nothing.
- A file the origin holds otherwise than the manifest says fails the job before it starts, naming the file and both
  sizes or times. A root with no origin is refused by its name.
- The files a job holds are pinned until it lets go; the least recently used others are evicted down to `max_bytes`.
  A manifest larger than the whole cache is refused before anything is fetched.
- One job at a time fetches (a lock file other processes respect too), so two jobs needing the same files fetch
  them once. A fetch cut short leaves no file under its name.

## A job, and `portail worker run`

A job is a folder in a store: `job.json` and `bundle/`.

```json
{"argv": ["mytool", "embed", "{bundle}", "--out", "{out}"],
 "manifest": {"files": [{"file": "$DATA_ROOT#pictures/p0.png", "size": 596, "mtime": 1797518096}]},
 "last": "done.json"}
```

```bash
portail worker run sftp://me@files.local/srv/runs/r1 --cache ~/.cache/portail --cache-max 500G
```

The worker:

1. fetches `bundle/`;
2. holds the manifest in its cache, writing `progress.json` (`phase: fetching`) to the job folder as it fetches;
3. runs `argv`, `{bundle}` and `{out}` the local folders, each root of the manifest set to the cache's copy in its
   environment;
4. while it runs, copies the command's `out/progress.json` to the job folder and passes a `stop` mark from the job
   folder into `out/stop`, every 10 s;
5. puts `out` back as `result/`, `last` written last, when the command exits 0; `output.log` (what it printed)
   whatever the exit;
6. writes `ended.json` last of all: `{"exit": 0, "stop_asked": false, "error": "", "at": …}`.

A stop mark there before the command starts runs nothing (exit 3, `stopped before it ran`). A job that cannot start
— no `job.json`, a root with no origin, data that differs — ends with exit 1 and its reason in `error`. Any other
exit is the command's own: a command run by a worker exits 3 when a stop mark stopped it.

The machine's own settings are `~/.portail/compute.yaml` (`--settings` names another):

```yaml
origin:
  DATA_ROOT: sftp://me@files.local/srv/data
known_hosts: ~/.ssh/known_hosts_workers     # optional, read beside ~/.ssh/known_hosts
```

## Prefect as the queue

Prefect 3 is the queue and the registry of workers. It runs in an environment of its own — `uv tool install
prefect` — on the machine that serves it and on every worker; portail talks to its REST API and never imports it.

### The server

```bash
PREFECT_SERVER_ANALYTICS_ENABLED=false prefect server start --host 0.0.0.0 --port 4200
```

`PREFECT_SERVER_API_AUTH_STRING=user:password` makes it ask a login; portail sends `PREFECT_API_AUTH_STRING`.
Every machine names it in its settings:

```yaml
prefect:
  api: http://files.local:4200/api
```

### A pool

```bash
portail pool create gpu        # a process work pool, the flow portail-job and its deployment portail-job/gpu
portail pools                  # gpu  READY  2 workers online: studio, rig
```

Made again, a pool changes nothing; a Prefect pool of that name of another type is refused.

### A worker

```bash
portail worker start --pool gpu --name rig --limit 1 --cache ~/.cache/portail --cache-max 500G
```

It checks, naming what fails: the settings name Prefect, Prefect answers, the pool is made, every origin answers,
the cache's folder can be written, the `prefect` command is found (`--prefect` names another). Then it starts
`prefect worker start --pool gpu --type process --name rig --limit 1`, with the flow's folder first on `PYTHONPATH`:
the deployment's entrypoint, `portail_flow:run_job`, is a file of portail's that imports only Prefect, so Prefect's
environment needs nothing of portail. Each run of the flow is `portail worker run <job> --attempt <flow run id>` with
the cache and settings given here.

### The runner

```python
from portail.remote.prefect_queue import PrefectRunner

runner = PrefectRunner("http://files.local:4200/api", Store("sftp://me@files.local/srv/portail"), "gpu")
job = jobs.start_remote("embed:cifar", "embed cifar", runner,
                        {"bundle": "bundle", "argv": [...], "manifest": {...}, "last": "done.json"},
                        kind="embed", into=staging, finished=keep_it, handles=handles)
```

`PrefectRunner` is a [`Runner`](jobs.md#a-remote-job): `submit` writes `runs/<id>/` (the bundle and `job.json`) in
the store and starts a run of the pool's deployment on it, its handle `runs/<id>`; `run.json` says which flow run is
the job's attempt. `poll` reads Prefect's state and the job folder:

| Prefect, the job folder | the job |
|---|---|
| `ended.json` there | `done` (exit 0), `stopped` (exit 3), else `failed` with its `error` |
| SCHEDULED, PENDING, PAUSED | `queued`, saying whether any worker is online in the pool |
| RUNNING | the worker's `progress.json`: `fetching` or `running` |
| CANCELLED | `stopped` before a worker took it |
| CRASHED, or a worker silent for `lease_s` | submitted again, up to `tries` (2) attempts, then `failed` |
| FAILED, COMPLETED without `ended.json` | `failed`, naming the state |

A worker writes `alive` every 10 s while it runs; a run whose `alive` has not changed for `lease_s` (120 s, by the
server's own clock) is set CRASHED and submitted again. A worker that was given up finds another attempt in
`run.json` and puts nothing back. `stop` writes the `stop` mark: a run no worker took is cancelled, a running one
stops between records. `fetch` gets `result/` once its last file is there.

