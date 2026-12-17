"""Work run on another machine: the folders a run moves and the worker that runs it.

- :mod:`portail.remote.store` — :class:`~portail.remote.store.Store`, a folder reached by URL (``file://`` or
  ``sftp://``): a run's bundle goes out there and its result comes back, each file whole or not at all.
- :mod:`portail.remote.cache` — :class:`~portail.remote.cache.Cache`, a worker's copy of the files its jobs read, by
  manifest: fetched once from each root's origin, checked, pinned while held, the least recently used evicted.
- :mod:`portail.remote.worker` — :func:`~portail.remote.worker.run`, one job run end to end (``portail worker run``).

How a job's run is followed from the server is :mod:`portail.jobs.remote`.
"""

from portail.errors import PortailError


class RemoteError(PortailError):
    """A run that cannot go on, in words naming what is wrong: a folder or file missing, data that differs, a host not
    known."""


__all__ = ["RemoteError"]
