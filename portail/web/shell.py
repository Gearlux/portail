"""The page's shell: the routes every app's page needs to know its server, stop it, restart it and hear it go.

``mount_shell(app, server)`` adds to an app's own Flask app:

* ``GET /api/meta`` — ``{"app": spec.name, "title", "workspace": served.info(), "pid"}``: the IDENTITY every
  discovery reads (a server is the app's when ``app`` is its name), and the process id a restarting page waits to
  change;
* ``GET /api/workspace`` — ``served.info()``, read fresh by the page before it asks about unsaved changes;
* ``POST /api/exit`` / ``POST /api/restart`` — the page's ⏻ and ↻: the answer goes out FIRST, then the server stops
  itself with the signal ``<name> stop`` sends, or launches ``<name> restart <port> --background``;
* ``GET /api/recent`` / ``POST /api/open`` — the workspace files served before (``{"recent": [{path, opened,
  title}]}``, ``title`` what each file calls its workspace, ``""`` for none), and ``{"path"}`` served in place of the
  workspace shown (its answer carries ``title`` too): the answer goes out FIRST, then ``<name> restart <path>
  --port <this port> --background`` is launched; a file another server shows answers that server's ``url`` instead;
  ``{"empty": true}`` serves a NEW empty workspace there (``<name> restart --empty --port <this port> --background``);
* ``GET /api/open-elsewhere`` / ``POST /api/open-elsewhere`` — ``{"choice"}``: what a tab that goes to the server
  showing the file asked for does with this server, the one it leaves — ``stop``, ``keep`` or ``ask`` — kept in the
  app's state folder;
* ``GET /api/events`` — the server-sent event stream every page listens to (``portail.web.pages``);
* ``POST /api/leaving`` — ``{"why": "restart"}``, what ``<name> restart`` says before its stop;
* ``GET /portail/<file>`` — the shell's own scripts and styles (``shell.js``, ``layout.js``, ``columns.js``,
  ``payloads.js``, ``slices.js``, ``sort.js``, ``tags.js``, ``shell.css``, ``theme.js``, ``server-events.js``),
  under a path no app's ``/static`` collides with;
* ``GET /`` — a minimal page, only when the app routes nothing there yet (a bare app and the tests have a page).

Every address the page uses is RELATIVE (``api/meta``, ``portail/shell.js``), so a path proxy serving the app under a
prefix keeps working.
"""

from pathlib import Path
from typing import Any, Callable, Dict, Optional

from flask import Flask, Response, jsonify, request, send_from_directory

from portail.errors import ServeError
from portail.serving import (
    Server,
    keep_open_elsewhere_choice,
    open_elsewhere_choice,
    recent_workspaces,
    workspace_title,
)
from portail.web.pages import channel_of, mount_pages

#: The shell's static files, shipped in the package.
STATIC = Path(__file__).resolve().parent / "static"

#: Where the Flask app keeps its :class:`~portail.serving.Server`.
_EXTENSION = "portail.server"


def server_of(app: Flask) -> Server:
    """The :class:`~portail.serving.Server` :func:`mount_shell` mounted on ``app``."""
    server: Server = app.extensions[_EXTENSION]
    return server


def _refused(exc: Exception) -> Any:
    return jsonify({"error": str(exc)}), 400


def _first_then(answer: Callable[[], Any], then: Callable[[], None]) -> Any:
    """The answer goes out FIRST; ``then`` runs once it has been sent (werkzeug closes the response after writing it),
    so the page always learns what happens rather than seeing its request cut off. A refusal is a 400 naming it."""
    try:
        response = jsonify(answer())
    except ServeError as exc:
        return _refused(exc)
    response.call_on_close(then)
    return response


def mount_shell(app: Flask, server: Server, *, index: Optional[bool] = None) -> Flask:
    """Add the shell's routes to ``app`` for ``server`` and answer ``app``.

    Args:
        app: The app's own Flask app — its page and API stay its own.
        server: What the routes stop, restart and describe.
        index: Serve the shell's minimal page at ``/``. Unset → only when ``app`` routes nothing at ``/`` yet (mount
            the shell AFTER the app's own routes for that check to see them).
    """
    mount_pages(app)
    app.extensions[_EXTENSION] = server

    @app.get("/api/meta")
    def portail_meta() -> Any:
        return jsonify(server.meta())

    # An app that answers ``/api/workspace`` itself keeps it (mount the shell AFTER the app's own routes).
    if not any(rule.rule == "/api/workspace" for rule in app.url_map.iter_rules()):

        @app.get("/api/workspace")
        def portail_workspace() -> Any:
            return jsonify(server.served.info())

    @app.post("/api/exit")
    def portail_exit() -> Any:
        return _first_then(server.exiting, server.stop_serving)

    @app.post("/api/restart")
    def portail_restart() -> Any:
        return _first_then(server.restarting, server.restart_serving)

    @app.get("/api/recent")
    def portail_recent() -> Any:
        titled = [
            {**entry, "title": workspace_title(server.spec, entry["path"])} for entry in recent_workspaces(server.spec)
        ]
        return jsonify({"recent": titled})

    @app.post("/api/open")
    def portail_open() -> Any:
        asked = request.get_json(silent=True) or {}
        if asked.get("empty") is True:
            if asked.get("path"):
                return _refused(ServeError("name a workspace to open, or ask for a new empty one — not both"))
            return _first_then(server.opening_empty, server.open_serving_empty)
        said: Dict[str, Any] = {}

        def answer() -> Dict[str, Any]:
            said.update(server.opening(str(asked.get("path") or "")))
            return said

        def then() -> None:
            if not said.get("url"):  # another server shows it already: the page goes there, nothing is launched
                server.open_serving(str(said["path"]))

        return _first_then(answer, then)

    @app.get("/api/open-elsewhere")
    def portail_open_elsewhere() -> Any:
        return jsonify({"choice": open_elsewhere_choice(server.spec)})

    @app.post("/api/open-elsewhere")
    def portail_keep_open_elsewhere() -> Any:
        choice = str((request.get_json(silent=True) or {}).get("choice") or "")
        try:
            keep_open_elsewhere_choice(server.spec, choice)
        except ServeError as exc:
            return _refused(exc)
        return jsonify({"choice": choice})

    @app.get("/api/events")
    def portail_events() -> Any:
        # One stream per browser (the page's shared worker), held open until the server goes.
        return Response(
            channel_of(app).stream(),
            mimetype="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.post("/api/leaving")
    def portail_leaving() -> Any:
        body = request.get_json(silent=True) or {}
        try:
            channel_of(app).why = str(body.get("why", ""))
        except ValueError as exc:
            return _refused(exc)
        return jsonify({"why": channel_of(app).why})

    @app.get("/portail/<path:name>")
    def portail_static(name: str) -> Any:
        response = send_from_directory(str(STATIC), name)
        response.headers["Cache-Control"] = "no-cache"  # a restarted server's code reaches the next reload
        return response

    if index is None:
        index = not any(rule.rule == "/" for rule in app.url_map.iter_rules())
    if index:

        @app.get("/")
        def portail_index() -> Any:
            return send_from_directory(str(STATIC), "index.html")

    return app


def create_shell(server: Server) -> Flask:
    """A Flask app holding only the shell (and its minimal page) for ``server`` — what a :class:`Server` without an app
    of its own serves."""
    app = Flask(server.spec.name, static_folder=None)
    return mount_shell(app, server)


__all__ = ["STATIC", "create_shell", "mount_shell", "server_of"]
