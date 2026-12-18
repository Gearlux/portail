"""THE CACHE — a worker's copy of the files its jobs read, by MANIFEST: each file named ``$ROOT#path`` with its size and
time. A file missing or differing is fetched from its root's origin (a :class:`Store`), its time set to the origin's;
every file is checked before the job runs; the files a job holds are pinned; the least recently used are evicted down
to the cache's size. Here the origins are local folders, and the fetches are counted."""

import os
import threading
import time
from pathlib import Path
from typing import Any, Dict, List

import pytest

from portail.remote import RemoteError
from portail.remote.cache import Cache
from portail.remote.store import Store

MTIME = 1_700_000_000


@pytest.fixture
def origin(tmp_path: Path) -> Path:
    folder = tmp_path / "origin"
    for n in range(4):
        file = folder / "pictures" / f"p{n}.png"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(bytes([n]) * (100 * (n + 1)))
        os.utime(file, (MTIME + n, MTIME + n))
    return folder


@pytest.fixture
def fetched(monkeypatch: pytest.MonkeyPatch) -> List[str]:
    """The names every origin was asked for."""
    asked: List[str] = []
    real = Store.get_file

    def counted(self: Store, name: str, local: Path) -> None:
        asked.append(name)
        real(self, name, local)

    monkeypatch.setattr(Store, "get_file", counted)
    return asked


def _manifest(origin: Path, *numbers: int) -> Dict[str, Any]:
    files = []
    for n in numbers:
        stat = (origin / "pictures" / f"p{n}.png").stat()
        files.append({"file": f"$DATA_ROOT#pictures/p{n}.png", "size": stat.st_size, "mtime": int(stat.st_mtime)})
    return {"files": files}


def _origins(origin: Path) -> Dict[str, Store]:
    return {"DATA_ROOT": Store(origin.resolve().as_uri())}


class TestHolding:
    def test_fetches_what_is_missing_with_its_time_and_nothing_twice(
        self, tmp_path: Path, origin: Path, fetched: List[str]
    ) -> None:
        cache = Cache(tmp_path / "cache", max_bytes=10_000)
        with cache.holding(_manifest(origin, 0, 1), _origins(origin)) as roots:
            local = Path(roots["DATA_ROOT"]) / "pictures" / "p1.png"
            assert local.read_bytes() == bytes([1]) * 200
            assert int(local.stat().st_mtime) == MTIME + 1, "the origin's time, so a manifest finds it equal"
        assert fetched == ["pictures/p0.png", "pictures/p1.png"]
        with cache.holding(_manifest(origin, 0, 1, 2), _origins(origin)):
            pass
        assert fetched == ["pictures/p0.png", "pictures/p1.png", "pictures/p2.png"], "only what was missing"

    def test_two_jobs_needing_the_same_files_at_once_fetch_them_once(
        self, tmp_path: Path, origin: Path, fetched: List[str]
    ) -> None:
        cache = Cache(tmp_path / "cache", max_bytes=10_000)
        start = threading.Barrier(2)
        errors: List[BaseException] = []

        def job() -> None:
            try:
                start.wait(5)
                with cache.holding(_manifest(origin, 0, 1, 2, 3), _origins(origin)):
                    time.sleep(0.05)
            except BaseException as exc:  # noqa: BLE001 - said by the test
                errors.append(exc)

        threads = [threading.Thread(target=job) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(10)
        assert errors == []
        assert sorted(fetched) == [f"pictures/p{n}.png" for n in range(4)]

    def test_a_cached_file_that_was_truncated_is_fetched_again(
        self, tmp_path: Path, origin: Path, fetched: List[str]
    ) -> None:
        cache = Cache(tmp_path / "cache", max_bytes=10_000)
        with cache.holding(_manifest(origin, 2), _origins(origin)) as roots:
            local = Path(roots["DATA_ROOT"]) / "pictures" / "p2.png"
        local.write_bytes(b"cut")
        with cache.holding(_manifest(origin, 2), _origins(origin)):
            assert local.read_bytes() == bytes([2]) * 300
        assert fetched == ["pictures/p2.png", "pictures/p2.png"]

    def test_a_file_the_origin_holds_otherwise_fails_before_the_job_naming_it(
        self, tmp_path: Path, origin: Path
    ) -> None:
        manifest = _manifest(origin, 0, 3)
        (origin / "pictures" / "p3.png").write_bytes(b"changed on the origin")
        cache = Cache(tmp_path / "cache", max_bytes=10_000)
        with pytest.raises(RemoteError, match=r"\$DATA_ROOT#pictures/p3.png") as refused:
            with cache.holding(manifest, _origins(origin)):
                pytest.fail("the job never runs")
        assert "21 bytes" in str(refused.value) and "400 bytes" in str(refused.value)

    def test_a_root_with_no_origin_is_refused_by_its_name(self, tmp_path: Path, origin: Path) -> None:
        cache = Cache(tmp_path / "cache", max_bytes=10_000)
        with pytest.raises(RemoteError, match=r"no origin for \$DATA_ROOT"):
            with cache.holding(_manifest(origin, 0), {}):
                pass

    def test_what_it_fetches_is_told(self, tmp_path: Path, origin: Path) -> None:
        told: List[Any] = []
        cache = Cache(tmp_path / "cache", max_bytes=10_000)
        with cache.holding(_manifest(origin, 0, 1), _origins(origin), told=lambda *said: told.append(said)):
            pass
        assert told[-1][:2] == (300, 300) and "fetching data" in told[-1][2]


class TestEviction:
    def test_the_least_recently_used_go_down_to_the_size_and_a_pinned_file_never(
        self, tmp_path: Path, origin: Path
    ) -> None:
        cache = Cache(tmp_path / "cache", max_bytes=700)
        with cache.holding(_manifest(origin, 0), _origins(origin)):  # 100 bytes, used first
            pass
        with cache.holding(_manifest(origin, 1), _origins(origin)):  # 200
            pass
        with cache.holding(_manifest(origin, 0), _origins(origin)) as roots:  # 0 used again, and held
            data = Path(roots["DATA_ROOT"]) / "pictures"
            with cache.holding(_manifest(origin, 3), _origins(origin)):  # 400: 700 in all, room for nothing more
                pass
            with cache.holding(_manifest(origin, 2), _origins(origin)):  # 300 more: 1 goes (oldest), then 3
                assert sorted(p.name for p in data.iterdir()) == ["p0.png", "p2.png"]

    def test_a_manifest_larger_than_the_cache_is_refused_before_anything_is_fetched(
        self, tmp_path: Path, origin: Path, fetched: List[str]
    ) -> None:
        cache = Cache(tmp_path / "cache", max_bytes=500)
        with pytest.raises(RemoteError, match="1000 bytes") as refused:
            with cache.holding(_manifest(origin, 0, 1, 2, 3), _origins(origin)):
                pass
        assert "500 bytes" in str(refused.value) and fetched == []


class TestAFetchCutShort:
    def test_leaves_no_file_under_its_name(self, tmp_path: Path, origin: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        def broken(self: Store, name: str, local: Path) -> None:
            Path(local).write_bytes(b"half")
            raise OSError("the connection dropped")

        monkeypatch.setattr(Store, "get_file", broken)
        cache = Cache(tmp_path / "cache", max_bytes=10_000, origin_wait_s=0)
        with pytest.raises(RemoteError, match="the connection dropped"):
            with cache.holding(_manifest(origin, 0), _origins(origin)):
                pass
        files = [p for p in (tmp_path / "cache").rglob("*.png*") if p.is_file()]
        assert files == [], "neither the file nor its temporary name"


@pytest.mark.parametrize(
    "said, size", [("500G", 500 * 2**30), ("2T", 2 * 2**40), ("64M", 64 * 2**20), ("1048576", 1048576)]
)
def test_a_size_is_read_with_its_unit(said: str, size: int) -> None:
    from portail.remote.cache import size_of

    assert size_of(said) == size


class TestAnOriginOutOfReach:
    """Row 5: an origin that cannot be reached is asked again, with a growing wait, and said; past ``origin_wait_s``
    the job fails naming the root and since when."""

    @staticmethod
    def _failing(monkeypatch: pytest.MonkeyPatch, times: int) -> List[str]:
        real = Store.get_file
        failed: List[str] = []

        def flaky(self: Store, name: str, local: Path) -> None:
            if len(failed) < times:
                failed.append(name)
                raise ConnectionResetError("the origin went away")
            real(self, name, local)

        monkeypatch.setattr(Store, "get_file", flaky)
        return failed

    def test_is_asked_again_and_said_until_it_answers(
        self, tmp_path: Path, origin: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        failed = self._failing(monkeypatch, 2)
        told: List[Any] = []
        cache = Cache(tmp_path / "cache", max_bytes=10_000, origin_wait_s=5, backoff_s=0.01)
        with cache.holding(_manifest(origin, 0), _origins(origin), told=lambda *said: told.append(said)) as roots:
            assert (Path(roots["DATA_ROOT"]) / "pictures" / "p0.png").stat().st_size == 100
        assert len(failed) == 2
        said = [message for _, _, message in told if "unreachable" in message]
        assert said and "origin of $DATA_ROOT unreachable since" in said[0] and "the origin went away" in said[0]

    def test_fails_past_its_wait_naming_the_root_and_since_when(
        self, tmp_path: Path, origin: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._failing(monkeypatch, 10**6)
        cache = Cache(tmp_path / "cache", max_bytes=10_000, origin_wait_s=0.2, backoff_s=0.01)
        with pytest.raises(RemoteError, match=r"the origin of \$DATA_ROOT has been unreachable since \d\d:\d\d"):
            with cache.holding(_manifest(origin, 0), _origins(origin)):
                pytest.fail("the job never runs")

    def test_a_file_the_origin_does_not_hold_is_never_asked_again(
        self, tmp_path: Path, origin: Path, fetched: List[str]
    ) -> None:
        manifest = _manifest(origin, 1)
        (origin / "pictures" / "p1.png").unlink()
        cache = Cache(tmp_path / "cache", max_bytes=10_000, origin_wait_s=60, backoff_s=0.01)
        with pytest.raises(RemoteError, match=r"\$DATA_ROOT#pictures/p1.png is not at its origin"):
            with cache.holding(manifest, _origins(origin)):
                pass
        assert fetched == []


class TestAnOriginOnThisMachine:
    """With ``in_place``, an origin that is a folder of this machine (``file://``) is read where it is: each file
    checked against the manifest, nothing copied, nothing counted against the cache's size."""

    def test_is_read_where_it_is_and_nothing_is_fetched(self, tmp_path: Path, origin: Path, fetched: List[str]) -> None:
        cache = Cache(tmp_path / "cache", max_bytes=1, in_place=True)
        with cache.holding(_manifest(origin, 0, 1), _origins(origin)) as roots:
            assert Path(roots["DATA_ROOT"]) == origin.resolve()
        assert fetched == [] and not (tmp_path / "cache" / "data").exists()

    def test_a_file_that_changed_there_is_refused_naming_it(self, tmp_path: Path, origin: Path) -> None:
        manifest = _manifest(origin, 0, 1)
        os.utime(origin / "pictures" / "p1.png", (MTIME + 99, MTIME + 99))
        cache = Cache(tmp_path / "cache", max_bytes=1, in_place=True)
        with pytest.raises(RemoteError, match=r"\$DATA_ROOT#pictures/p1.png was changed at"):
            with cache.holding(manifest, _origins(origin)):
                pytest.fail("the job never runs")

    def test_a_file_missing_there_is_refused_naming_it(self, tmp_path: Path, origin: Path) -> None:
        manifest = _manifest(origin, 0, 1)
        (origin / "pictures" / "p0.png").unlink()
        cache = Cache(tmp_path / "cache", max_bytes=1, in_place=True)
        with pytest.raises(RemoteError, match=r"\$DATA_ROOT#pictures/p0.png is not at its origin"):
            with cache.holding(manifest, _origins(origin)):
                pass

    def test_an_origin_over_sftp_is_still_fetched(self, tmp_path: Path, origin: Path, fetched: List[str]) -> None:
        from tests.sftp_server import SftpServer

        server = SftpServer(tmp_path / "keys")
        try:
            origins = {"DATA_ROOT": Store(server.url(origin), known_hosts=server.known_hosts)}
            cache = Cache(tmp_path / "cache", max_bytes=10_000, in_place=True)
            with cache.holding(_manifest(origin, 0), origins) as roots:
                assert Path(roots["DATA_ROOT"]) == tmp_path / "cache" / "data" / "DATA_ROOT"
            assert fetched == ["pictures/p0.png"]
        finally:
            server.close()
