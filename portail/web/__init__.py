"""The page's shell: ``/api/meta``, ⏻ and ↻, and every open page told when its server goes.

- :func:`mount_shell` adds the shell's routes to an app's own Flask app; :func:`create_shell` is a Flask app holding
  only the shell (what a server without an app of its own serves);
- :func:`mount_jobs` adds the jobs' two routes (``api/jobs``), the same in every app;
- :mod:`portail.web.pages` is the server's word to its pages: ``leaving``, and an app's own events (``publish``);
- ``portail/web/static/`` holds the page side, vanilla JavaScript with no build step: ``shell.js`` (the
  ``Portail`` namespace), ``layout.js`` (``Portail.layout``, the panes' layout), ``shell.css``, ``theme.js``,
  ``server-events.js`` (the shared worker) and a minimal ``index.html``.
"""

from portail.web.jobs import mount_jobs
from portail.web.pages import PageChannel, channel_of, mount_pages, publish, tell_pages_leaving
from portail.web.shell import STATIC, create_shell, mount_shell, server_of

__all__ = [
    "PageChannel",
    "STATIC",
    "channel_of",
    "create_shell",
    "mount_jobs",
    "mount_pages",
    "mount_shell",
    "publish",
    "server_of",
    "tell_pages_leaving",
]
