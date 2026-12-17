"""A folder reached by URL — ``file:///…`` on this machine, ``sftp://[user@]host[:port]/…`` on another — where a run's
bundle goes out and its result comes back.

Every file is written under a temporary name beside its own and renamed, so a file is there whole or not at all; a
folder's named file is written LAST (``put_folder(last=)``), so a reader that finds it finds the folder whole; a folder
is fetched into staging and renamed (``get_folder``). ``create`` makes a mark for one caller only.

An SFTP host is trusted only when its key is known — ``~/.ssh/known_hosts`` and the file ``known_hosts`` names —
never added on first sight; a user's keys and agent log in as ``ssh`` would.

Example::

    store = Store("sftp://gert@studio.local/Volumes/Store/portail")
    store.put_folder(Path("bundle"), "runs/r1/bundle")
    store.get_folder("runs/r1/result", Path("result"), needs="done.json")
"""

import os
import posixpath
import shutil
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import unquote, urlsplit

from portail.remote import RemoteError

PART = ".part"


class Unreachable(RemoteError):
    """A host that does not answer: asked again later, unlike a host refused or a file missing."""


def _sftp_class() -> Any:
    """fsspec's SFTP file system, refusing a host whose key is not known (fsspec's own adds any host it meets)."""
    import paramiko
    from fsspec.implementations.sftp import SFTPFileSystem

    class KnownHostsSFTP(SFTPFileSystem):
        def __init__(self, host: str, known_hosts: Optional[str], system_hosts: bool, **ssh_kwargs: Any) -> None:
            self._known_hosts, self._system_hosts = known_hosts, system_hosts
            super().__init__(host, **ssh_kwargs)

        def _connect(self) -> None:
            self.client = paramiko.SSHClient()
            if self._system_hosts:
                self.client.load_system_host_keys()
            if self._known_hosts:
                self.client.load_host_keys(self._known_hosts)
            self.client.set_missing_host_key_policy(paramiko.RejectPolicy())
            try:
                self.client.connect(self.host, **self.ssh_kwargs)
            except paramiko.AuthenticationException as exc:
                raise RemoteError(f"{self.host}: the login was refused ({exc})") from exc
            except paramiko.SSHException as exc:
                raise RemoteError(
                    f"{self.host} is not a known host ({exc}) — log in once with ssh to add its key to known_hosts"
                ) from exc
            except OSError as exc:
                raise Unreachable(f"{self.host} cannot be reached: {exc}") from exc
            self.ftp = self.client.open_sftp()

    return KnownHostsSFTP


class Store:
    """The folder ``url`` names. Names inside it are relative, ``/``-separated (``runs/r1/job.json``).

    Args:
        url: ``file:///<folder>`` or ``sftp://[user[:password]@]host[:port]/<folder>``.
        known_hosts: A known-hosts file read beside the user's own (SFTP only).
        system_hosts: Read the user's ``~/.ssh/known_hosts`` too (SFTP only).

    Raises:
        RemoteError: a URL of another kind.
    """

    def __init__(self, url: str, *, known_hosts: Optional[Path] = None, system_hosts: bool = True) -> None:
        parts = urlsplit(url)
        if parts.scheme not in ("file", "sftp"):
            raise RemoteError(f"{url}: a store is a file:// or sftp:// URL")
        self.url = url
        self.kind = parts.scheme
        self.root = unquote(parts.path).rstrip("/") or "/"
        self.host = parts.hostname or ""
        self._parts = parts
        self._known_hosts = str(known_hosts) if known_hosts else None
        self._system_hosts = system_hosts
        self._fs: Any = None

    def __repr__(self) -> str:
        parts = self._parts
        shown = f"{parts.scheme}://{parts.username + '@' if parts.username else ''}{parts.hostname or ''}"
        return f"Store({shown}{':' + str(parts.port) if parts.port else ''}{self.root})"

    def copy(self) -> "Store":
        """The same folder through a connection of its own (one per thread)."""
        known = Path(self._known_hosts) if self._known_hosts else None
        return Store(self.url, known_hosts=known, system_hosts=self._system_hosts)

    def reconnect(self) -> None:
        """The connection dropped: the next use makes a new one."""
        found, self._fs = self._fs, None
        client = getattr(found, "client", None)
        if client is not None:
            try:
                client.close()
            except Exception:  # noqa: BLE001 - a connection that is gone already
                pass

    @property
    def fs(self) -> Any:
        """The fsspec file system, connected on first use."""
        if self._fs is None:
            if self.kind == "file":
                from fsspec.implementations.local import LocalFileSystem

                self._fs = LocalFileSystem()
            else:
                login: Dict[str, Any] = {}
                if self._parts.port:
                    login["port"] = self._parts.port
                if self._parts.username:
                    login["username"] = unquote(self._parts.username)
                if self._parts.password:
                    login["password"] = unquote(self._parts.password)
                self._fs = _sftp_class()(
                    self.host, self._known_hosts, self._system_hosts, skip_instance_cache=True, **login
                )
        return self._fs

    def path(self, name: str) -> str:
        """The path of ``name`` inside the store, as the store's host spells it."""
        parts = [part for part in name.split("/") if part not in ("", ".")]
        if ".." in parts:
            raise RemoteError(f"{name}: a name in a store never climbs out of it")
        return posixpath.join(self.root, *parts)

    # --- one file ---------------------------------------------------------------------------------------------

    def exists(self, name: str) -> bool:
        return bool(self.fs.exists(self.path(name)))

    def info(self, name: str) -> Dict[str, float]:
        """``{size, mtime}`` of file ``name``; ``FileNotFoundError`` for none."""
        found = os.stat(self.path(name)) if self.kind == "file" else self.fs.ftp.stat(self.path(name))
        return {"size": int(found.st_size), "mtime": float(found.st_mtime)}

    def put_file(self, local: Path, name: str) -> None:
        """File ``local`` written as ``name``: under a temporary name, then renamed; nothing left when cut short."""
        final = self.path(name)
        self.fs.makedirs(posixpath.dirname(final), exist_ok=True)
        temporary = f"{final}.{uuid.uuid4().hex[:8]}{PART}"
        try:
            self.fs.put_file(str(local), temporary)
            self._rename(temporary, final)
        except BaseException:
            self._remove_quietly(temporary)
            raise

    def get_file(self, name: str, local: Path) -> None:
        """File ``name`` copied to ``local`` (the caller renames it into place)."""
        self.fs.get_file(self.path(name), str(local))

    def write_text(self, name: str, text: str) -> None:
        """``text`` (UTF-8) written as ``name``, whole or not at all."""
        final = self.path(name)
        self.fs.makedirs(posixpath.dirname(final), exist_ok=True)
        temporary = f"{final}.{uuid.uuid4().hex[:8]}{PART}"
        try:
            with self.fs.open(temporary, "wb") as file:
                file.write(text.encode("utf-8"))
            self._rename(temporary, final)
        except BaseException:
            self._remove_quietly(temporary)
            raise

    def read_text(self, name: str) -> str:
        """File ``name`` read as UTF-8; ``RemoteError`` naming it when it is not there."""
        try:
            with self.fs.open(self.path(name), "rb") as file:
                return bytes(file.read()).decode("utf-8")
        except FileNotFoundError as exc:
            raise RemoteError(f"{self.url}: there is no {name}") from exc

    def create(self, name: str, text: str) -> bool:
        """File ``name`` made with ``text`` unless it is there already: ``True`` for the one caller that made it."""
        final = self.path(name)
        self.fs.makedirs(posixpath.dirname(final), exist_ok=True)
        try:
            if self.kind == "file":
                with open(final, "x", encoding="utf-8") as file:
                    file.write(text)
            else:
                with self.fs.ftp.open(final, "wx") as file:
                    file.write(text.encode("utf-8"))
        except FileExistsError:
            return False
        except OSError:
            if self.kind == "sftp" and self.exists(name):
                return False
            raise
        return True

    def remove(self, name: str) -> None:
        """File or folder ``name`` taken away with what it holds; nothing when it is not there."""
        if self.exists(name):
            self.fs.rm(self.path(name), recursive=True)

    # --- folders ----------------------------------------------------------------------------------------------

    def files(self, name: str) -> List[str]:
        """The files under folder ``name``, relative to it, in name order; none for a folder that is not there."""
        top = self.path(name)
        if not self.fs.isdir(top):
            return []
        found = [posixpath.relpath(self._bare(path), top) for path in self.fs.find(top)]
        return sorted(file for file in found if not file.endswith(PART))

    def put_folder(self, local: Path, name: str, *, last: Optional[str] = None) -> List[str]:
        """Folder ``local`` written as ``name``, file by file, ``last`` (relative to it) after every other.

        A ``last`` already there is taken away first, so a reader never finds it beside files of another put. Returns
        the names written, in order.
        """
        local = Path(local)
        sent = sorted(path.relative_to(local).as_posix() for path in local.rglob("*") if path.is_file())
        if last is not None and last in sent:
            sent.remove(last)
            sent.append(last)
            self.remove(f"{name}/{last}")
        for relative in sent:
            self.put_file(local / relative, f"{name}/{relative}")
        return sent

    def get_folder(self, name: str, into: Path, *, needs: Optional[str] = None) -> Path:
        """Folder ``name`` fetched into ``into``: into staging beside it, then renamed, replacing what was there.

        Raises:
            RemoteError: no such folder, or one without the file ``needs`` names (nothing is fetched then).
        """
        into = Path(into)
        found = self.files(name)
        if not found:
            raise RemoteError(f"{self.url}: there is no folder {name}")
        if needs is not None and needs not in found:
            raise RemoteError(f"{self.url}: {name} has no {needs} — it is not whole")
        staging = into.parent / f".{into.name}.{os.getpid()}.{uuid.uuid4().hex[:6]}"
        try:
            for relative in found:
                target = staging / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                self.get_file(f"{name}/{relative}", target)
            if into.exists():
                shutil.rmtree(into)
            staging.rename(into)
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise
        return into

    # --- inside -----------------------------------------------------------------------------------------------

    def _bare(self, path: str) -> str:
        return path if path.startswith("/") else "/" + path

    def _rename(self, old: str, new: str) -> None:
        if self.kind == "file":
            os.replace(old, new)
        else:
            self.fs.ftp.posix_rename(old, new)

    def _remove_quietly(self, path: str) -> None:
        try:
            if self.kind == "file":
                os.remove(path)
            else:
                self.fs.ftp.remove(path)
        except OSError:
            pass


__all__ = ["PART", "Store", "Unreachable"]
