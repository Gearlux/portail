"""An SFTP server for the suite, in this process: paramiko's server side over a folder, on a free port of 127.0.0.1.

It takes one user name and password, serves the whole file system as the user would see it (a test names its own
temporary folder in the URL), and writes its host key into a ``known_hosts`` file the client is pointed at — the
store never trusts a host it does not know. ``renames`` counts the renames, ``opened`` the files opened for reading.
"""

import os
import socket
import threading
from pathlib import Path
from typing import Any, List, Optional

import paramiko
from paramiko.sftp import SFTP_FAILURE, SFTP_NO_SUCH_FILE, SFTP_OK, SFTP_PERMISSION_DENIED

USER, PASSWORD = "tester", "not-a-secret"


def _status(error: OSError) -> int:
    if isinstance(error, FileNotFoundError):
        return SFTP_NO_SUCH_FILE
    if isinstance(error, PermissionError):
        return SFTP_PERMISSION_DENIED
    return SFTP_FAILURE


class _Server(paramiko.ServerInterface):
    def check_auth_password(self, username: str, password: str) -> int:
        ok = (username, password) == (USER, PASSWORD)
        return paramiko.AUTH_SUCCESSFUL if ok else paramiko.AUTH_FAILED

    def get_allowed_auths(self, username: str) -> str:
        return "password"

    def check_channel_request(self, kind: str, chanid: int) -> int:
        return paramiko.OPEN_SUCCEEDED if kind == "session" else paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED


class _Handle(paramiko.SFTPHandle):
    def stat(self) -> Any:
        try:
            return paramiko.SFTPAttributes.from_stat(os.fstat(self.readfile.fileno()))
        except OSError as error:
            return _status(error)

    def chattr(self, attr: Any) -> int:
        return SFTP_OK


class _Files(paramiko.SFTPServerInterface):
    served: Optional["SftpServer"] = None

    def list_folder(self, path: str) -> Any:
        try:
            out = []
            for name in os.listdir(path):
                attr = paramiko.SFTPAttributes.from_stat(os.lstat(os.path.join(path, name)))
                attr.filename = name
                out.append(attr)
            return out
        except OSError as error:
            return _status(error)

    def stat(self, path: str) -> Any:
        try:
            return paramiko.SFTPAttributes.from_stat(os.stat(path))
        except OSError as error:
            return _status(error)

    def lstat(self, path: str) -> Any:
        try:
            return paramiko.SFTPAttributes.from_stat(os.lstat(path))
        except OSError as error:
            return _status(error)

    def open(self, path: str, flags: int, attr: Any) -> Any:
        try:
            fd = os.open(path, flags | getattr(os, "O_BINARY", 0), 0o644)
        except OSError as error:
            return _status(error)
        if flags & os.O_WRONLY:
            mode = "ab" if flags & os.O_APPEND else "wb"
        elif flags & os.O_RDWR:
            mode = "a+b" if flags & os.O_APPEND else "r+b"
        else:
            mode = "rb"
            if self.served is not None:
                self.served.opened.append(path)
        held = os.fdopen(fd, mode)
        handle = _Handle(flags)
        handle.filename = path
        handle.readfile = held
        handle.writefile = held
        return handle

    def remove(self, path: str) -> int:
        try:
            os.remove(path)
        except OSError as error:
            return _status(error)
        return SFTP_OK

    def rename(self, oldpath: str, newpath: str) -> int:
        return self.posix_rename(oldpath, newpath)

    def posix_rename(self, oldpath: str, newpath: str) -> int:
        try:
            os.replace(oldpath, newpath)
        except OSError as error:
            return _status(error)
        if self.served is not None:
            self.served.renames += 1
        return SFTP_OK

    def mkdir(self, path: str, attr: Any) -> int:
        try:
            os.mkdir(path)
        except OSError as error:
            return _status(error)
        return SFTP_OK

    def rmdir(self, path: str) -> int:
        try:
            os.rmdir(path)
        except OSError as error:
            return _status(error)
        return SFTP_OK

    def chattr(self, path: str, attr: Any) -> int:
        try:
            if attr.atime is not None and attr.mtime is not None:
                os.utime(path, (attr.atime, attr.mtime))
        except OSError as error:
            return _status(error)
        return SFTP_OK

    def canonicalize(self, path: str) -> str:
        return os.path.normpath(path if os.path.isabs(path) else os.path.join("/", path))


class SftpServer:
    """The server, serving until :meth:`close`; ``url(folder)`` is the URL of a folder through it."""

    def __init__(self, folder: Path, *, port: int = 0, key: Optional[paramiko.PKey] = None) -> None:
        """``port`` and ``key`` serve again as a server closed before did (a restart)."""
        self.key = key or paramiko.RSAKey.generate(2048)
        Path(folder).mkdir(parents=True, exist_ok=True)
        self.known_hosts = Path(folder) / "known_hosts"
        self.renames = 0
        self.opened: List[str] = []
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._socket.bind(("127.0.0.1", port))
        self._socket.listen(8)
        self.port = self._socket.getsockname()[1]
        keys = paramiko.HostKeys()
        keys.add(f"[127.0.0.1]:{self.port}", self.key.get_name(), self.key)
        keys.save(str(self.known_hosts))
        self._transports: List[paramiko.Transport] = []
        self._closed = threading.Event()
        threading.Thread(target=self._serve, name="sftp-server", daemon=True).start()

    def url(self, folder: Path) -> str:
        return f"sftp://{USER}:{PASSWORD}@127.0.0.1:{self.port}{Path(folder).resolve()}"

    def _serve(self) -> None:
        while not self._closed.is_set():
            try:
                connection, _ = self._socket.accept()
            except OSError:
                return
            transport = paramiko.Transport(connection)
            transport.add_server_key(self.key)
            files = type("Files", (_Files,), {"served": self})
            transport.set_subsystem_handler("sftp", paramiko.SFTPServer, files)
            transport.start_server(server=_Server())
            self._transports.append(transport)

    def close(self) -> None:
        self._closed.set()
        self._socket.close()
        for transport in self._transports:
            transport.close()
