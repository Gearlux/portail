# Jobs

A run that walks every record, or simply takes long, does not belong inside a request: the page waits with nothing
to show, and nobody can stop it. `portail.jobs` runs such work in a thread of its own, counts it, and stops it when
asked.

## Start one

An app keeps one `Jobs` on its workspace:

```python
from portail.jobs import Job, Jobs

jobs = Jobs()

def export(job: Job) -> dict:
    job.step(0, total=len(records))
    for n, record in enumerate(records, start=1):
        if job.stop_asked:          # read between records
            break
        write(record)
        job.step(n)
    return {"message": f"exported {job.done} of {job.total} record(s)"}

job = jobs.start("export", "exporting the records", export)
```

`start` answers at once. The work gets the job, steps it, and returns its result; a result's `message` becomes the
job's message.

| argument | meaning |
| --- | --- |
| `key` | what the job runs under. One job per key runs at a time: a second `start` under a running key starts nothing and answers the job that runs. `jobs.running(key)` tells an app that would rather refuse. |
| `title` | what the page prints |
| `unit`, `total` | what `done` of `total` count (`records` by default); `unit=""` for a run with no count |
| `detail` | whatever the surface that started the job needs to show it |
| `finished` | called with the job after the work SUCCEEDED, in the job's thread, before the job is reported ended |

`Jobs(ended=callback)` tells an app every job once it ended — done, failed or stopped alike — in the job's thread,
after the job is reported ended: what an app writes down to keep its jobs' endings past a restart (the list itself
is the server's memory). A callback that raises is logged and changes nothing of the job.

## Progress

- `job.step()` is one more; `job.step(7)` sets the count; `total=` and `message=` replace theirs.
- `job.step(checked=3, refused=1)` merges per-kind counts (`job.counts`); a step never drops another's.
- `job.report` has the shape of a `(value, total, desc)` progress callback, so a processor that takes one reports
  per record with no change of its own.

## Stop

A stop is cooperative. `jobs.stop(job_id)` sets the flag and answers at once; the work reads it between items, and
what it did is kept. A job never interrupts an op. The work reads the flag one of two ways:

| the work calls | what happens once a stop was asked |
| --- | --- |
| `if job.stop_asked: break` | the work finishes the item in hand, returns its result and message, and the job is `stopped` |
| `job.check_stop()` | `JobStopped` is raised out of its loops; the job is `stopped`, with no result. Its message is `<title> stopped`, or the words given: `job.check_stop("stopped — nothing was written")` |

A stop asked after the last item was never read: the job ran to the end and is `done`.

## What the page reads

`jobs.list()` answers every job's state: the running ones in the order they started, then the last 20 ended ones,
newest first. `job.state()` is one of them:

```json
{"id": "j3", "key": "export", "title": "exporting the records", "unit": "records",
 "done": 40, "total": 120, "message": "", "counts": {}, "detail": {},
 "status": "running", "running": true, "stop": false, "stopped": false,
 "error": "", "result": null,
 "started": "2026-11-24T16:02:11", "ended": null, "elapsed_s": 3.2}
```

`status` is one word: `running`, then `done`, `stopped` or `failed`. A work that raises ends its job `failed`:
`error` is `ValueError: the text`, and `message` is `<title> failed: the text`.

The page asks two routes, the same in every app: `portail.web.mount_jobs(app, lambda: jobs)` adds `GET api/jobs`
(`{"jobs": [state…]}`) and `DELETE api/jobs/<id>` (the stop: `{"job": state}`, a 404 `{"error"}` for an id nobody
has). `portail.jobs` itself imports no Flask. `jobs.get(id)` and `jobs.stop(id)` raise a `KeyError` naming the jobs there are for an id nobody has.
`jobs.forget(id)` takes an ended job out of the list (a page's "remove it"); a job still running is a `ValueError`
— it is stopped first.

Jobs live in the server's memory. A restart empties the list; what the jobs did stays.

## What a job says

`portail.jobs.output.LoggedJobs(log=...)` is a `Jobs` whose every job keeps what it says in the file `log(job)`
names (`None`: nothing kept): the lines its work hands `output.say(job, text)`, the log lines its own thread writes
at `INFO` and above, and how it ended (`done: <message>`, `stopped`, or the traceback and `failed: <why>`). A job
that said nothing has no file, unless it failed.

```python
from portail.jobs import output

jobs = output.LoggedJobs(log=lambda job: folder / f"{job.key}.log")
jobs.start("export", "exporting", lambda job: output.say(job, "40 written"))
```

`output.read(file, since)` reads a file back as a page shows it: `{lines, partial, next, skipped}` — its last
`TAIL` lines, or the lines after byte `since`; a progress bar is its last state, colours taken out.
`output.lines_in(file)` counts its lines; `output.teed(command, file)` is `command` as a terminal runs it with its
output copied into `file`.

## Kept past a restart

`portail.jobs.history.History(folder, part=...)` is one file in the workspace's folder, `jobs.jsonl`: hand
`History.keep` to `Jobs(ended=...)` and every job that ended is a line of it (the last 500). `History.add(line)`
keeps a line of the app's own (anything with a `key` and a `started`); `read()` answers them, `forget(key,
started)` takes one out with its output, `log_file(key, started)` names the file a job's output is kept in, and
`output(line)` says `{file, lines}` once it holds a line. A workspace whose jobs are of several parts names the
field a line keeps its part in (`part="page"`): a part's outputs are kept in `jobs/<part>/`.

## A slow answer

A request whose work takes long holds a connection while it works, and a browser opens six per server for all its
tabs. `portail.jobs.slow.Slow(jobs).answer(key, title, work, detail)` runs `work` in a thread of its own and waits
half a second: `(True, answer)` when it answered, else `(False, state)` — the state of the job that follows it,
which the route answers with a 202 while the page asks again. One work runs per key; the first ask once it ended
takes its answer (or its refusal, raised again), and the job leaves the list. A following job's key starts with
`slow.KEY`, so an app keeps it in no history.
