"""A Prefect server for the suite, in this process: the REST endpoints portail asks of Prefect 3 (checked against
3.9.8), answering as Prefect does, on a free port of 127.0.0.1. A test sets a run's state (``set``) and the workers
online (``workers``); ``asked`` lists every request as ``(method, path, body)``. ``auth`` makes it answer 401 to a
request without that basic-auth string, as ``PREFECT_SERVER_API_AUTH_STRING`` does."""

import base64
import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Tuple

ENDED = ("COMPLETED", "FAILED", "CANCELLED", "CRASHED")


class FakePrefect:
    def __init__(self, auth: Optional[str] = None) -> None:
        self.auth = auth
        self.pools: Dict[str, Dict[str, Any]] = {}
        self.flows: Dict[str, Dict[str, Any]] = {}
        self.deployments: Dict[str, Dict[str, Any]] = {}
        self.runs: Dict[str, Dict[str, Any]] = {}
        self.workers: Dict[str, List[Dict[str, Any]]] = {}
        self.asked: List[Tuple[str, str, Any]] = []
        self.down = False
        #: How many requests to come are answered 503, as a busy server does.
        self.busy = 0
        self._lock = threading.Lock()
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def _answer(self, code: int, body: Any) -> None:
                data = json.dumps(body).encode("utf-8")
                self.send_response(code)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _handle(self, method: str) -> None:
                length = int(self.headers.get("content-length") or 0)
                body = json.loads(self.rfile.read(length) or b"null") if length else None
                if fake.down or fake.busy > 0:
                    fake.busy -= 1
                    self._answer(503, {"detail": "down"})
                    return
                if fake.auth is not None:
                    want = "Basic " + base64.b64encode(fake.auth.encode()).decode()
                    if self.headers.get("authorization") != want:
                        self._answer(401, {"detail": "Unauthorized"})
                        return
                with fake._lock:
                    fake.asked.append((method, self.path, body))
                    code, answer = fake.route(method, self.path, body)
                self._answer(code, answer)

            def do_GET(self) -> None:
                self._handle("GET")

            def do_POST(self) -> None:
                self._handle("POST")

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._server.server_address[1]
        self.api = f"http://127.0.0.1:{self.port}/api"
        threading.Thread(target=self._server.serve_forever, name="fake-prefect", daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    # --- what a test sets ---------------------------------------------------------------------------------------

    def set(self, run: str, state: str, message: str = "") -> None:
        self.runs[run]["state_type"] = state
        self.runs[run]["state"] = {"type": state, "name": state.title(), "message": message}

    def online(self, pool: str, *names: str) -> None:
        self.workers[pool] = [{"name": name, "status": "ONLINE", "last_heartbeat_time": "now"} for name in names]

    def runs_of(self, deployment_name: str) -> List[Dict[str, Any]]:
        ids = {d["id"] for d in self.deployments.values() if d["name"] == deployment_name}
        return [run for run in self.runs.values() if run["deployment_id"] in ids]

    # --- the routes -----------------------------------------------------------------------------------------------

    def route(self, method: str, path: str, body: Any) -> Tuple[int, Any]:
        parts = [part for part in path.split("?")[0].split("/") if part][1:]  # after "api"
        if method == "GET" and parts == ["health"]:
            return 200, True
        if method == "POST" and parts == ["work_pools"]:
            if body["name"] in self.pools:
                return 409, {"detail": "Work pool already exists."}
            self.pools[body["name"]] = {"name": body["name"], "type": body.get("type"), "status": "NOT_READY"}
            return 201, self.pools[body["name"]]
        if method == "POST" and parts == ["work_pools", "filter"]:
            return 200, list(self.pools.values())
        if method == "GET" and parts[:1] == ["work_pools"] and len(parts) == 2:
            pool = self.pools.get(parts[1])
            if pool is None:
                return 404, {"detail": "Work pool not found."}
            return 200, {**pool, "status": "READY" if self.workers.get(parts[1]) else "NOT_READY"}
        if method == "POST" and parts[:1] == ["work_pools"] and parts[2:] == ["workers", "filter"]:
            if parts[1] not in self.pools:
                return 404, {"detail": "Work pool not found."}
            wanted = (((body or {}).get("workers") or {}).get("status") or {}).get("any_")
            found = self.workers.get(parts[1], [])
            return 200, [w for w in found if not wanted or w["status"] in wanted]
        if method == "POST" and parts == ["flows"]:
            for flow in self.flows.values():
                if flow["name"] == body["name"]:
                    return 200, flow
            flow = {"id": str(uuid.uuid4()), "name": body["name"]}
            self.flows[flow["id"]] = flow
            return 201, flow
        if method == "POST" and parts == ["deployments"]:
            for found in self.deployments.values():
                if (found["name"], found["flow_id"]) == (body["name"], body["flow_id"]):
                    found.update(body)
                    return 200, found
            deployment = {"id": str(uuid.uuid4()), **body}
            self.deployments[deployment["id"]] = deployment
            return 201, deployment
        if method == "GET" and parts[:2] == ["deployments", "name"]:
            flow_name, name = parts[2], parts[3]
            for found in self.deployments.values():
                if found["name"] == name and self.flows[found["flow_id"]]["name"] == flow_name:
                    return 200, found
            return 404, {"detail": "Deployment not found"}
        if method == "POST" and parts[:1] == ["deployments"] and parts[2:] == ["create_flow_run"]:
            if parts[1] not in self.deployments:
                return 404, {"detail": "Deployment not found"}
            run = {"id": str(uuid.uuid4()), "deployment_id": parts[1], "parameters": body.get("parameters", {})}
            self.runs[run["id"]] = run
            self.set(run["id"], "SCHEDULED")
            return 201, run
        if method == "GET" and parts[:1] == ["flow_runs"] and len(parts) == 2:
            run = self.runs.get(parts[1])
            return (200, run) if run else (404, {"detail": "Flow run not found"})
        if method == "POST" and parts[:1] == ["flow_runs"] and parts[2:] == ["set_state"]:
            run = self.runs[parts[1]]
            wanted = body["state"]["type"]
            if run["state_type"] in ENDED and not body.get("force"):
                return 200, {"status": "ABORT", "state": run["state"]}
            if wanted == "CANCELLING" and run["state_type"] in ("SCHEDULED", "PENDING", "PAUSED"):
                self.set(run["id"], "CANCELLED")  # as Prefect does: nothing runs, so nothing to wait for
                return 200, {"status": "REJECT", "state": run["state"]}
            self.set(run["id"], wanted, body["state"].get("message", ""))
            return 200, {"status": "ACCEPT", "state": run["state"]}
        return 404, {"detail": f"no route {method} {path}"}
