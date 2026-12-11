"""The jobs' two routes (``portail.web.mount_jobs``): the same in every app."""

import time

from flask import Blueprint, Flask

from portail.jobs import Job, Jobs
from portail.web import mount_jobs


def held(job: Job) -> None:
    while not job.stop_asked:
        time.sleep(0.01)


class TestTheJobsRoutes:
    def test_the_list_and_a_stop(self) -> None:
        jobs = Jobs()
        client = mount_jobs(Flask("demo"), lambda: jobs).test_client()
        job = jobs.start("export", "Exporting", held)

        listed = client.get("/api/jobs").get_json()
        stopped = client.delete(f"/api/jobs/{job.id}").get_json()

        assert [one["id"] for one in listed["jobs"]] == [job.id]
        assert stopped["job"]["id"] == job.id and stopped["job"]["stop"] is True
        assert job.wait(5)

    def test_a_job_nobody_has_is_a_404_naming_the_jobs_there_are(self) -> None:
        jobs = Jobs()
        client = mount_jobs(Flask("demo"), lambda: jobs).test_client()

        answer = client.delete("/api/jobs/j9")

        assert answer.status_code == 404 and answer.get_json() == {"error": "no job 'j9' — the jobs are: none"}

    def test_the_jobs_are_asked_each_time(self) -> None:
        held_now = {"jobs": Jobs()}
        client = mount_jobs(Flask("demo"), lambda: held_now["jobs"]).test_client()
        held_now["jobs"] = Jobs()
        held_now["jobs"].start("k", "K", lambda job: None).wait(5)

        assert len(client.get("/api/jobs").get_json()["jobs"]) == 1

    def test_a_blueprint_takes_them_as_an_app_does(self) -> None:
        jobs = Jobs()
        blueprint = Blueprint("studio", "demo")
        app = Flask("demo")
        app.register_blueprint(mount_jobs(blueprint, lambda: jobs), url_prefix="/studio")
        jobs.start("k", "K", lambda job: None).wait(5)

        assert len(app.test_client().get("/studio/api/jobs").get_json()["jobs"]) == 1
