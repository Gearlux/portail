"""The Prefect flow a portail pool's deployment runs: ``portail_flow:run_job``.

It runs in Prefect's OWN environment on the worker, found through ``PYTHONPATH`` (``portail worker start`` puts this
folder first on it), so it imports Prefect and the standard library only — nothing of portail. It starts
``portail worker run <job> <options> --attempt <this flow run's id>`` as ``PORTAIL_WORKER`` says it (JSON
``{"command": [...], "options": [...]}``, written by ``portail worker start``), and always completes: how the job
ended is the job folder's ``ended.json``.
"""

import json
import os
import subprocess
from typing import List, Mapping

FLOW = "portail-job"


def command(job: str, attempt: str, environ: Mapping[str, str]) -> List[str]:
    """The command that runs job folder ``job`` as attempt ``attempt``."""
    said = environ.get("PORTAIL_WORKER")
    if not said:
        raise RuntimeError("PORTAIL_WORKER is not set — start this worker with `portail worker start`")
    found = json.loads(said)
    return [*found["command"], job, *found["options"], "--attempt", attempt]


def run(job: str, attempt: str) -> int:
    """Job folder ``job`` run here; its exit code."""
    return subprocess.run(command(job, attempt, os.environ), check=False).returncode


try:
    from prefect import flow
    from prefect.runtime import flow_run
except ImportError:  # read without Prefect (portail's own tests): the command is, the flow is not
    pass
else:

    @flow(name=FLOW, log_prints=True)
    def run_job(job: str) -> int:
        code = run(job, str(flow_run.id))
        print(f"{job}: portail worker run exited {code}")
        return code
