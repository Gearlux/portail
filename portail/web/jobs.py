"""The jobs' routes every app's page asks: ``GET api/jobs`` and ``DELETE api/jobs/<id>``.

``portail.jobs`` holds the jobs and knows no route; :func:`mount_jobs` gives them their two routes on an app's Flask
app, the same in every app — so a page, another app hosting this one, or a list of every app's jobs asks them alike.
"""

from typing import Any, Callable, TypeVar

from flask import Blueprint, Flask, jsonify

from portail.jobs import Jobs

Routes = TypeVar("Routes", Flask, Blueprint)


def mount_jobs(app: Routes, jobs: Callable[[], Jobs]) -> Routes:
    """Add the jobs' routes to ``app``: ``GET api/jobs`` → ``{jobs: [state…]}``, ``DELETE api/jobs/<id>`` → ``{job:
    state}`` (the stop asked), a 404 ``{error}`` naming the jobs there are for an id nobody has.

    Args:
        app: The app's Flask app, or the blueprint it serves its routes on.
        jobs: Answers the app's :class:`~portail.jobs.Jobs` now.
    """

    @app.get("/api/jobs")
    def portail_jobs() -> Any:
        return jsonify({"jobs": jobs().list()})

    @app.delete("/api/jobs/<job_id>")
    def portail_stop_job(job_id: str) -> Any:
        try:
            return jsonify({"job": jobs().stop(job_id).state()})
        except KeyError as unknown:
            return jsonify({"error": str(unknown.args[0])}), 404

    return app


__all__ = ["mount_jobs"]
