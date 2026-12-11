"""An app HOSTED inside another app's server: no second server and no second process.

:class:`Hosted` is the hosted app, as its own package offers it to a host. The host mounts it under a prefix of its
own server (:meth:`Hosted.mounted`, a WSGI wrapper: the prefix stripped, ``SCRIPT_NAME`` carrying it — a page that
uses only relative addresses works under one). Its workspace lives in the host's folder, one file per type
(``FILE``), opened on its first use and kept across the host's restarts. What the host decides stays the host's: its
folder and the type are asked through callables (asked when the workspace opens, so a folder that moved is
followed), and every refusal is raised as the host's own error class (``refusal``).

An app says three things: how its workspace opens (:meth:`Hosted._open`), how it is left when the host stops
(:meth:`Hosted._leave`) and before the host's folder moves (:meth:`Hosted._forget`).

:class:`HostTab` is the host's hold on a hosted app it may not have: the app's package is optional to the host, so
the :class:`Hosted` is made on its first use, once the package is known installed, and refused in the host's words
when it is not.
"""

import importlib.util
import threading
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple, Type

WSGI = Callable[..., Iterable[bytes]]


def refused(start_response: Callable[..., Any], words: str) -> List[bytes]:
    """A request under the prefix the host cannot answer: 404 with ``words``."""
    start_response("404 NOT FOUND", [("Content-Type", "text/plain; charset=utf-8")])
    return [words.encode("utf-8")]


def _under(prefix: str, path: str) -> bool:
    return path == prefix or path.startswith(prefix + "/")


class Hosted:
    """One host's hosted app. Cheap to build: nothing is opened until :meth:`hosted` (or a request under the prefix)
    needs it.

    Args:
        folder: The host's folder, asked when the workspace opens — the hosted workspace's file lies in it.
        type_name: The type a NEW workspace is made of, asked when the workspace opens.
        host: What the hosted workspace's page is told hosts it.
        prefix: Where the host's server serves the app.
        refusal: The error class every refusal is raised as — the host's own.
    """

    #: The hosted workspace's file in the host's folder, ``{type}`` its type: a host whose type changes opens a
    #: workspace of the new type, never one made of the old type.
    FILE = "{type}.workspace.yaml"

    def __init__(
        self,
        folder: Callable[[], Path],
        type_name: Callable[[], str],
        host: str,
        prefix: str,
        refusal: Type[Exception],
    ) -> None:
        self._folder = folder
        self._type_name = type_name
        self.host = host
        self.prefix = "/" + prefix.strip("/")
        self.refusal = refusal
        self._lock = threading.RLock()
        self._workspace: Any = None
        self._app: Any = None

    # ------------------------------------------------------------------ what an app says

    def _open(self, chosen: str, file: Path) -> Tuple[Any, Any]:
        """The workspace of type ``chosen`` read from ``file`` (made and saved there the first time) and its WSGI app;
        a refusal raised as ``refusal``."""
        raise NotImplementedError

    def _leave(self) -> None:
        """On the host's stop: the open workspace left as the app's own stop leaves it. Never raises."""

    def _forget(self) -> None:
        """Before the host's folder moves: the open workspace left so that it opens again from where the folder went.
        Never raises."""

    # ------------------------------------------------------------------ the hosted workspace

    @property
    def opened(self) -> bool:
        """Whether the hosted workspace is open in this process."""
        return self._app is not None

    def file(self, type_name: str) -> Path:
        """The hosted workspace's file of type ``type_name`` in the host's folder."""
        return Path(self._folder()) / self.FILE.format(type=type_name)

    def hosted(self) -> Tuple[Any, Any]:
        """The hosted workspace and its app — opened (made the first time) on the first call."""
        with self._lock:
            if self._app is None:
                chosen = self._type_name()
                self._workspace, self._app = self._open(chosen, self.file(chosen))
            return self._workspace, self._app

    # ------------------------------------------------------------------ the host's server and its way out

    def under(self, path: str) -> bool:
        """Whether a request for ``path`` is the hosted app's."""
        return _under(self.prefix, path)

    def serve(self, wsgi_env: Dict[str, Any], start_response: Callable[..., Any]) -> Iterable[bytes]:
        """Answer a request under the prefix: the hosted app with the prefix stripped, ``SCRIPT_NAME`` carrying it; a
        workspace that cannot open answers 404 with the refusal's words."""
        try:
            _, hosted = self.hosted()
        except self.refusal as exc:
            return refused(start_response, str(exc))
        path = str(wsgi_env.get("PATH_INFO", ""))
        scoped = dict(wsgi_env)
        scoped["SCRIPT_NAME"] = str(wsgi_env.get("SCRIPT_NAME", "")) + self.prefix
        scoped["PATH_INFO"] = path[len(self.prefix) :] or "/"
        served: Iterable[bytes] = hosted(scoped, start_response)
        return served

    def mounted(self, inner: WSGI) -> WSGI:
        """``inner`` (the host's WSGI app) with the hosted app answering under the prefix."""

        def app(wsgi_env: Dict[str, Any], start_response: Callable[..., Any]) -> Iterable[bytes]:
            if not self.under(str(wsgi_env.get("PATH_INFO", ""))):
                return inner(wsgi_env, start_response)
            return self.serve(wsgi_env, start_response)

        return app

    def leave(self) -> None:
        """On the host's stop: the hosted workspace left as the app's own stop leaves it. Nothing when it was never
        opened; never raises."""
        with self._lock:
            if self._app is not None:
                self._leave()

    def forget(self) -> None:
        """Before the host's folder moves: the hosted workspace left and no longer held — the next use opens it again
        from where the folder went."""
        with self._lock:
            if self._app is None:
                return
            self._forget()
            self._workspace = None
            self._app = None


class HostTab:
    """The host's hold on a hosted app whose package may not be installed. Cheap to build: the :class:`Hosted` is made
    on its first use.

    Args:
        module: The hosted app's package, looked for before the first use.
        missing: What the refusal says when it is not installed — the host's words, naming what to install.
        make: Makes the :class:`Hosted`, called once the package is known installed.
        prefix: Where the host's server serves the app.
        refusal: The error class every refusal is raised as — the host's own.
    """

    def __init__(
        self, module: str, missing: str, make: Callable[[], Any], prefix: str, refusal: Type[Exception]
    ) -> None:
        self._module = module
        self._missing = missing
        self._make = make
        self.prefix = "/" + prefix.strip("/")
        self.refusal = refusal
        self._lock = threading.RLock()
        self._host: Optional[Any] = None

    @property
    def opened(self) -> bool:
        """Whether the hosted workspace is open in this process."""
        return self._host is not None and bool(self._host.opened)

    def hosting(self) -> Any:
        """The :class:`Hosted` — made on the first call, refused in the host's words when its package is missing."""
        with self._lock:
            if self._host is None:
                if importlib.util.find_spec(self._module) is None:
                    raise self.refusal(self._missing)
                self._host = self._make()
            return self._host

    def hosted(self) -> Tuple[Any, Any]:
        """The hosted workspace and its app — opened (made the first time) on the first call."""
        hosted: Tuple[Any, Any] = self.hosting().hosted()
        return hosted

    def mounted(self, inner: WSGI) -> WSGI:
        """``inner`` (the host's WSGI app) with the hosted app answering under the prefix; a request outside it makes
        nothing."""

        def app(wsgi_env: Dict[str, Any], start_response: Callable[..., Any]) -> Iterable[bytes]:
            if not _under(self.prefix, str(wsgi_env.get("PATH_INFO", ""))):
                return inner(wsgi_env, start_response)
            try:
                hosting = self.hosting()
            except self.refusal as exc:
                return refused(start_response, str(exc))
            served: Iterable[bytes] = hosting.serve(wsgi_env, start_response)
            return served

        return app

    def leave(self) -> None:
        """On the host's stop: the hosted app's own way out. Nothing when it was never made; never raises."""
        if self._host is not None:
            self._host.leave()

    def forget(self) -> None:
        """Before the host's folder moves: the hosted app let go, opened again from where the folder went."""
        if self._host is not None:
            self._host.forget()


__all__ = ["HostTab", "Hosted", "refused"]
