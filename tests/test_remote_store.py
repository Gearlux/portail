"""THE STORE — a folder reached by URL (``file://`` or ``sftp://``), where a run's bundle goes out and its result comes
back: a file is written under a temporary name and renamed, a folder's named file goes LAST, a folder is fetched into
staging and renamed, and a mark is created by one caller only. Every case runs over a local folder and over SFTP (the
suite's own server, ``tests/sftp_server.py``)."""

import os
from pathlib import Path
from typing import Iterator, List

import pytest

from portail.remote import RemoteError
from portail.remote.store import Store
from tests.sftp_server import SftpServer


@pytest.fixture(scope="module")
def sftp(tmp_path_factory: pytest.TempPathFactory) -> Iterator[SftpServer]:
    server = SftpServer(tmp_path_factory.mktemp("sftp"))
    yield server
    server.close()


@pytest.fixture(params=["file", "sftp"])
def store(request: pytest.FixtureRequest, tmp_path: Path, sftp: SftpServer) -> Store:
    folder = tmp_path / "store"
    folder.mkdir()
    if request.param == "file":
        return Store(folder.resolve().as_uri())
    return Store(sftp.url(folder), known_hosts=sftp.known_hosts)


def _folder(root: Path) -> Path:
    (root / "embedded" / "a").mkdir(parents=True)
    (root / "embedded" / "a" / "rows.json").write_text("{}")
    (root / "vectors.npz").write_bytes(b"\0" * 1000)
    (root / "done.json").write_text('{"whole": true}')
    return root


def _on_disk(store: Store) -> Path:
    """The folder the store's URL names, on this machine."""
    return Path(store.root)


class TestAFolderPutAndGot:
    def test_comes_back_whole(self, store: Store, tmp_path: Path) -> None:
        sent = store.put_folder(_folder(tmp_path / "out"), "runs/r1/result", last="done.json")
        assert sent == ["embedded/a/rows.json", "vectors.npz", "done.json"], "the named file goes last"
        got = store.get_folder("runs/r1/result", tmp_path / "back", needs="done.json")
        assert sorted(str(p.relative_to(got)) for p in got.rglob("*") if p.is_file()) == [
            "done.json",
            "embedded/a/rows.json",
            "vectors.npz",
        ]
        assert (got / "vectors.npz").read_bytes() == b"\0" * 1000
        assert not list(_on_disk(store).rglob("*.part")), "no temporary name is left"

    def test_a_folder_without_the_file_it_needs_is_refused_and_nothing_is_left(
        self, store: Store, tmp_path: Path
    ) -> None:
        folder = _folder(tmp_path / "out")
        (folder / "done.json").unlink()
        store.put_folder(folder, "runs/r1/result")
        with pytest.raises(RemoteError, match="has no done.json"):
            store.get_folder("runs/r1/result", tmp_path / "back", needs="done.json")
        assert not (tmp_path / "back").exists() and not list(tmp_path.glob(".back*"))

    def test_a_folder_got_again_replaces_the_one_there(self, store: Store, tmp_path: Path) -> None:
        store.put_folder(_folder(tmp_path / "out"), "r")
        (tmp_path / "back").mkdir()
        (tmp_path / "back" / "old").write_text("")
        got = store.get_folder("r", tmp_path / "back")
        assert not (got / "old").exists() and (got / "vectors.npz").is_file()

    def test_a_missing_folder_is_refused_by_its_name(self, store: Store, tmp_path: Path) -> None:
        with pytest.raises(RemoteError, match="runs/none"):
            store.get_folder("runs/none", tmp_path / "back")


class TestAFileCutShort:
    def test_leaves_nothing_under_its_name(self, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        local = tmp_path / "big"
        local.write_bytes(b"x" * 5000)
        real = type(store.fs).put_file

        def broken(fs: object, lpath: str, rpath: str, *args: object, **kwargs: object) -> None:
            real(fs, lpath, rpath, *args, **kwargs)
            raise OSError("the connection dropped")

        monkeypatch.setattr(type(store.fs), "put_file", broken)
        with pytest.raises(OSError, match="the connection dropped"):
            store.put_file(local, "runs/r1/big")
        monkeypatch.undo()
        assert not store.exists("runs/r1/big")
        assert not [p for p in _on_disk(store).rglob("*") if p.is_file()], "the temporary file is taken away too"


class TestTexts:
    def test_written_and_read(self, store: Store) -> None:
        store.write_text("runs/r1/progress.json", '{"done": 3}')
        store.write_text("runs/r1/progress.json", '{"done": 4}')
        assert store.read_text("runs/r1/progress.json") == '{"done": 4}'
        assert store.exists("runs/r1/progress.json") and not store.exists("runs/r1/stop")

    def test_a_mark_is_created_by_one_caller_only(self, store: Store) -> None:
        assert store.create("keys/k1/lease", "first") is True
        assert store.create("keys/k1/lease", "second") is False
        assert store.read_text("keys/k1/lease") == "first"

    def test_a_file_s_size_and_time(self, store: Store) -> None:
        store.write_text("a.txt", "hello")
        file = _on_disk(store) / "a.txt"
        os.utime(file, (1_700_000_000, 1_700_000_000))
        assert store.info("a.txt") == {"size": 5, "mtime": 1_700_000_000.0}

    def test_removed_with_what_it_holds(self, store: Store, tmp_path: Path) -> None:
        store.put_folder(_folder(tmp_path / "out"), "runs/r1")
        store.remove("runs/r1")
        assert not store.exists("runs/r1")
        store.remove("runs/r1")  # gone already: no error


class TestAHostItDoesNotKnow:
    def test_is_refused(self, sftp: SftpServer, tmp_path: Path) -> None:
        unknown = tmp_path / "known_hosts"
        unknown.write_text("")
        store = Store(sftp.url(tmp_path), known_hosts=unknown, system_hosts=False)
        with pytest.raises(RemoteError, match="not a known host"):
            store.exists("anything")


def test_a_url_of_another_kind_is_refused() -> None:
    with pytest.raises(RemoteError, match="file:// or sftp://"):
        Store("s3://bucket/folder")


def _files(root: Path) -> List[str]:
    return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file())


class TestAFolderGotCutShort:
    def test_leaves_what_was_there_and_no_staging(
        self, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        store.put_folder(_folder(tmp_path / "out"), "r")
        into = tmp_path / "back"
        into.mkdir()
        (into / "kept").write_text("before")
        real = Store.get_file
        got: List[str] = []

        def broken(self: Store, name: str, local: Path) -> None:
            if got:
                raise OSError("the connection dropped")
            got.append(name)
            real(self, name, local)

        monkeypatch.setattr(Store, "get_file", broken)
        with pytest.raises(OSError, match="the connection dropped"):
            store.get_folder("r", into)
        assert _files(into) == ["kept"] and (into / "kept").read_text() == "before"
        assert [p.name for p in tmp_path.iterdir() if p.name.startswith(".back")] == []
