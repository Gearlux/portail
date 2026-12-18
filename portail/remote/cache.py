"""A worker's copy of the files its jobs read, held by MANIFEST.

A manifest names each file by its root, ``$NAME#<path under the root>`` (recordstream's rooted id), with its size and
its time in whole seconds: ``{"files": [{"file": "$DATA_ROOT#pictures/p0.png", "size": 596, "mtime": 1797518096}]}``.
A file is kept at ``<cache>/data/<NAME>/<path>``, so a job reads root ``NAME`` from ``<cache>/data/<NAME>``.

:meth:`Cache.holding` makes every file of a manifest present and checked before the job runs:

- a file missing, or of another size or time, is fetched from its root's ORIGIN (a :class:`Store`), after its size and
  time there are checked against the manifest; its time is set to the origin's, so the next job finds it equal;
- a file the origin holds otherwise fails the job before it starts, naming the file and both sizes or times;
- the files a job holds are PINNED until it lets go; the least recently used of the others are evicted down to the
  cache's size; a manifest larger than the whole cache is refused before anything is fetched;
- one job at a time fetches (a lock file, which other processes on the machine respect too), so two jobs needing the
  same files fetch them once; a fetch cut short leaves no file under its name.

Example::

    cache = Cache(Path("~/.cache/portail").expanduser(), max_bytes=size_of("500G"))
    with cache.holding(manifest, {"DATA_ROOT": Store("sftp://studio.local/Volumes/Store/data")}) as roots:
        subprocess.run(argv, env={**os.environ, **roots})
"""

import errno
import fcntl
import json
import os
import re
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Mapping, Optional, Tuple

from loggair import get_logger

from portail.remote import RemoteError
from portail.remote.store import Store, Unreachable

logger = get_logger(__name__)

DATA, PINS, INDEX, LOCK = "data", "pins", "index.json", "lock"
UNITS = {"": 1, "K": 2**10, "M": 2**20, "G": 2**30, "T": 2**40}
#: How long an origin out of reach is asked again before the job fails, and the first wait between two asks (it
#: doubles, to at most a minute).
ORIGIN_WAIT_S, BACKOFF_S, BACKOFF_MAX_S = 600.0, 2.0, 60.0
#: Errors of this machine's disk, never taken for an origin out of reach.
HERE = (errno.ENOSPC, errno.EDQUOT, errno.EROFS)

Told = Callable[[int, int, str], None]


def _as_sent(entry: Mapping[str, Any], origin: Store, path: str) -> None:
    """A file read where it is, checked against the manifest: there, its size and its time as the job was sent with.

    Raises:
        RemoteError: the file missing, or differing, named.
    """
    try:
        there = origin.info(path)
    except FileNotFoundError as exc:
        raise RemoteError(f"{entry['file']} is not at its origin") from exc
    if int(there["size"]) != int(entry["size"]):
        raise RemoteError(
            f"{entry['file']} is {int(there['size'])} bytes at its origin, {int(entry['size'])} bytes where the job "
            "was sent from"
        )
    if int(there["mtime"]) != int(entry["mtime"]):
        raise RemoteError(
            f"{entry['file']} was changed at {int(there['mtime'])} at its origin, at {int(entry['mtime'])} where the "
            "job was sent from"
        )


def size_of(said: str) -> int:
    """Bytes from ``500G``, ``64M``, ``2T`` or a plain number (units of 1024)."""
    found = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([KMGT]?)i?B?\s*", str(said), re.IGNORECASE)
    if not found:
        raise RemoteError(f"{said}: a size is a number with K, M, G or T after it (500G)")
    return int(float(found.group(1)) * UNITS[found.group(2).upper()])


def named(entry: Mapping[str, Any]) -> Tuple[str, str]:
    """``(root, path)`` of a manifest entry, ``$DATA_ROOT#pictures/p0.png`` → ``("DATA_ROOT", "pictures/p0.png")``."""
    found = re.fullmatch(r"\$(\w+)#(.+)", str(entry.get("file", "")))
    if not found or found.group(2).startswith("/") or ".." in found.group(2).split("/"):
        raise RemoteError(f"{entry.get('file')}: a manifest names a file as $ROOT#<path under the root>")
    return found.group(1), found.group(2)


class Cache:
    """The files kept under ``folder``, at most ``max_bytes`` of them."""

    def __init__(
        self,
        folder: Path,
        *,
        max_bytes: int,
        origin_wait_s: float = ORIGIN_WAIT_S,
        backoff_s: float = BACKOFF_S,
        in_place: bool = False,
    ) -> None:
        self.folder = Path(folder).expanduser()
        self.max_bytes = int(max_bytes)
        self.in_place = bool(in_place)
        self.origin_wait_s = float(origin_wait_s)
        self.backoff_s = float(backoff_s)

    def root(self, name: str) -> Path:
        """The folder root ``name`` is read from."""
        return self.folder / DATA / name

    @contextmanager
    def holding(
        self, manifest: Mapping[str, Any], origins: Mapping[str, Store], *, told: Optional[Told] = None
    ) -> Iterator[Dict[str, str]]:
        """Every file of ``manifest`` present, checked and pinned while the ``with`` block runs.

        Yields ``{root: folder}`` for each root the manifest reads. ``told(done, total, message)`` hears the bytes
        fetched so far.

        Raises:
            RemoteError: a root with no origin, a manifest larger than the cache, a file its origin holds otherwise, or
                a file that is still not as the manifest says once fetched.
        """
        wanted = [(entry, *named(entry)) for entry in manifest.get("files", []) if entry.get("size") is not None]
        roots = sorted({root for _, root, _ in wanted})
        for root in roots:
            if root not in origins:
                raise RemoteError(f"no origin for ${root} — the worker cannot fetch its files")
        here = {root for root in roots if self.in_place and origins[root].kind == "file"}
        for entry, root, path in wanted:
            if root in here:
                _as_sent(entry, origins[root], path)
        wanted = [(entry, root, path) for entry, root, path in wanted if root not in here]
        total = sum(int(entry["size"]) for entry, _, _ in wanted)
        if total > self.max_bytes:
            raise RemoteError(f"the job reads {total} bytes, more than the cache's whole {self.max_bytes} bytes")
        self.folder.mkdir(parents=True, exist_ok=True)
        pin = self.folder / PINS / f"{os.getpid()}-{uuid.uuid4().hex[:8]}.json"
        keys = [f"{root}/{path}" for _, root, path in wanted]
        try:
            with self._locked():
                pin.parent.mkdir(exist_ok=True)
                pin.write_text(json.dumps({"pid": os.getpid(), "files": keys}), encoding="utf-8")
                index = self._index()
                missing = [(entry, root, path) for entry, root, path in wanted if not self._equal(entry, root, path)]
                self._make_room(index, sum(int(entry["size"]) for entry, _, _ in missing), set(keys))
                self._fetch(missing, origins, index, told)
                for entry, root, path in wanted:
                    if not self._equal(entry, root, path):
                        raise RemoteError(f"{entry['file']} is still not as the job's manifest says once fetched")
                for key in keys:
                    index["files"][key]["used"] = self._tick(index)
                self._keep(index)
            yield {root: origins[root].root if root in here else str(self.root(root)) for root in roots}
        finally:
            pin.unlink(missing_ok=True)

    # --- inside -----------------------------------------------------------------------------------------------

    def _equal(self, entry: Mapping[str, Any], root: str, path: str) -> bool:
        try:
            found = (self.root(root) / path).stat()
        except OSError:
            return False
        return found.st_size == int(entry["size"]) and int(found.st_mtime) == int(entry["mtime"])

    def _fetch(
        self, missing: List[Tuple[Any, str, str]], origins: Mapping[str, Store], index: Dict[str, Any], told: Any
    ) -> None:
        total = sum(int(entry["size"]) for entry, _, _ in missing)
        done = 0
        if missing and told is not None:
            told(0, total, f"fetching data: 0 of {len(missing)} file(s)")
        for number, (entry, root, path) in enumerate(missing, 1):
            origin = origins[root]

            def say(message: str) -> None:
                if told is not None:
                    told(done, total, f"fetching data: {message}")

            try:
                there = self._reaching(origin, root, lambda: origin.info(path), say)
            except FileNotFoundError as exc:
                raise RemoteError(f"{entry['file']} is not at its origin") from exc
            if int(there["size"]) != int(entry["size"]):
                raise RemoteError(
                    f"{entry['file']} is {int(there['size'])} bytes at its origin, {int(entry['size'])} bytes where "
                    "the job was sent from"
                )
            if int(there["mtime"]) != int(entry["mtime"]):
                raise RemoteError(
                    f"{entry['file']} was changed at {int(there['mtime'])} at its origin, at {int(entry['mtime'])} "
                    "where the job was sent from"
                )
            local = self.root(root) / path
            local.parent.mkdir(parents=True, exist_ok=True)
            temporary = local.with_name(f"{local.name}.{os.getpid()}.{uuid.uuid4().hex[:6]}.part")
            try:
                self._reaching(origin, root, lambda: origin.get_file(path, temporary), say)
                os.utime(temporary, (there["mtime"], there["mtime"]))
                os.replace(temporary, local)
            finally:
                temporary.unlink(missing_ok=True)
            index["files"][f"{root}/{path}"] = {"size": int(entry["size"]), "used": self._tick(index)}
            self._keep(index)
            done += int(entry["size"])
            if told is not None:
                told(done, total, f"fetching data: {number} of {len(missing)} file(s)")

    def _reaching(self, origin: Store, root: str, call: Callable[[], Any], say: Callable[[str], None]) -> Any:
        """``call()``, asked again while the origin is out of reach — a growing wait, said — until ``origin_wait_s``.

        A file missing, a refusal (a host not known, a login refused) or an error of the data is no reach: raised."""
        since: Optional[float] = None
        wait = self.backoff_s
        while True:
            try:
                return call()
            except (FileNotFoundError, PermissionError):
                raise
            except Exception as exc:  # noqa: BLE001 - which of the transport's errors is "out of reach" varies
                if isinstance(exc, RemoteError) and not isinstance(exc, Unreachable):
                    raise
                if isinstance(exc, OSError) and exc.errno in HERE:
                    raise  # this machine's disk, not the origin
                now = time.time()
                since = since if since is not None else now
                at = time.strftime("%H:%M", time.localtime(since))
                if now - since >= self.origin_wait_s:
                    raise RemoteError(
                        f"the origin of ${root} has been unreachable since {at} ({now - since:.0f} s): {exc}"
                    ) from exc
                say(f"origin of ${root} unreachable since {at} — {exc}")
                logger.warning(f"cache: the origin of ${root} is out of reach ({exc}); asked again in {wait:.0f} s")
                origin.reconnect()
                time.sleep(wait)
                wait = min(wait * 2, BACKOFF_MAX_S)

    def _make_room(self, index: Dict[str, Any], needed: int, held: set) -> None:
        """Least recently used files not pinned by any live job evicted until ``needed`` more bytes fit."""
        if not needed:
            return
        files: Dict[str, Any] = index["files"]
        for key in [key for key in files if not (self.folder / DATA / key).is_file()]:
            del files[key]
        used = sum(int(found["size"]) for found in files.values())
        if used + needed <= self.max_bytes:
            return
        pinned = held | self._pinned()
        for key in sorted((key for key in files if key not in pinned), key=lambda key: files[key]["used"]):
            (self.folder / DATA / key).unlink(missing_ok=True)
            used -= int(files.pop(key)["size"])
            logger.info(f"cache: {key} evicted")
            if used + needed <= self.max_bytes:
                break
        self._keep(index)
        if used + needed > self.max_bytes:
            raise RemoteError(
                f"the cache cannot make room for {needed} bytes: {used} of its {self.max_bytes} bytes are held by "
                "running jobs"
            )

    def _pinned(self) -> set:
        found: set = set()
        for pin in (self.folder / PINS).glob("*.json"):
            try:
                held = json.loads(pin.read_text(encoding="utf-8"))
                os.kill(int(held["pid"]), 0)
            except (OSError, ValueError, KeyError):
                pin.unlink(missing_ok=True)  # a job that is gone
                continue
            found.update(held["files"])
        return found

    def _index(self) -> Dict[str, Any]:
        try:
            index = json.loads((self.folder / INDEX).read_text(encoding="utf-8"))
            if isinstance(index, dict) and isinstance(index.get("files"), dict):
                return index
        except (OSError, ValueError):
            pass
        return {"next": 0, "files": {}}

    def _tick(self, index: Dict[str, Any]) -> int:
        index["next"] = int(index.get("next", 0)) + 1
        return int(index["next"])

    def _keep(self, index: Dict[str, Any]) -> None:
        temporary = self.folder / f"{INDEX}.{os.getpid()}.part"
        temporary.write_text(json.dumps(index), encoding="utf-8")
        os.replace(temporary, self.folder / INDEX)

    @contextmanager
    def _locked(self) -> Iterator[None]:
        """The cache's lock: one holder at a time, in this process (each open is its own lock) and in others."""
        with open(self.folder / LOCK, "a", encoding="utf-8") as file:
            fcntl.flock(file, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(file, fcntl.LOCK_UN)


__all__ = ["Cache", "named", "size_of"]
