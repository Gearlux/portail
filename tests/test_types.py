"""Workspace types: the app's own and every package's, found by an entry-point group (``portail.types.Types``).

A type is ``<type>.yaml`` beside the folder ``<type>/`` of its graphs. The app's own folder is read first, so a type
of one name is the app's; another package ships types by naming, under the group, a module whose folder holds them.
"""

from pathlib import Path
from types import SimpleNamespace
from typing import Any, List

import pytest

from portail import types as types_module
from portail.types import Types


def shipped(folder: Path, name: str, first_line: str = "") -> Path:
    """Make the type ``name`` in ``folder``: its file and its folder of graphs."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).mkdir()
    file = folder / f"{name}.yaml"
    file.write_text(f"{first_line}\nworkspace: {{}}\n")
    return file


class Entry:
    """An entry point whose module lives in ``folder`` — or that does not import."""

    def __init__(self, name: str, folder: Path, loads: bool = True) -> None:
        self.name, self._folder, self._loads = name, folder, loads

    def load(self) -> Any:
        if not self._loads:
            raise ImportError("broken")
        return SimpleNamespace(__file__=str(self._folder / "__init__.py"))


@pytest.fixture
def entries(monkeypatch: pytest.MonkeyPatch) -> List[Entry]:
    held: List[Entry] = []
    monkeypatch.setattr(types_module, "entry_points", lambda group: held if group == "demo.workspaces" else [])
    return held


class TestTheTypesThereAre:
    def test_own_and_shipped_types_are_listed_by_name(self, tmp_path: Path, entries: List[Entry]) -> None:
        shipped(tmp_path / "own", "detection")
        shipped(tmp_path / "pkg", "signal")
        entries.append(Entry("pkg", tmp_path / "pkg"))

        found = Types("demo.workspaces", tmp_path / "own")

        assert found.folders() == [tmp_path / "own", (tmp_path / "pkg").resolve()]
        assert found.names() == ["detection", "signal"]
        assert found.file("signal") == (tmp_path / "pkg").resolve() / "signal.yaml"

    def test_a_type_of_one_name_is_the_apps_own(self, tmp_path: Path, entries: List[Entry]) -> None:
        own = shipped(tmp_path / "own", "detection")
        shipped(tmp_path / "pkg", "detection")
        entries.append(Entry("pkg", tmp_path / "pkg"))

        assert Types("demo.workspaces", tmp_path / "own").file("detection") == own

    def test_a_file_without_its_folder_of_graphs_is_no_type(self, tmp_path: Path, entries: List[Entry]) -> None:
        (tmp_path / "own").mkdir()
        (tmp_path / "own" / "notes.yaml").write_text("x: 1\n")

        found = Types("demo.workspaces", tmp_path / "own")

        assert found.names() == [] and found.file("notes") is None

    def test_a_package_that_does_not_import_ships_nothing(self, tmp_path: Path, entries: List[Entry]) -> None:
        shipped(tmp_path / "own", "detection")
        entries.append(Entry("broken", tmp_path / "nowhere", loads=False))

        assert Types("demo.workspaces", tmp_path / "own").names() == ["detection"]

    def test_the_packages_are_read_once(self, tmp_path: Path, entries: List[Entry]) -> None:
        found = Types("demo.workspaces", tmp_path / "own")
        assert found.packages() == []

        shipped(tmp_path / "pkg", "signal")
        entries.append(Entry("pkg", tmp_path / "pkg"))

        assert found.packages() == [], "an install changes them, never a running app"


class TestWhatATypeIsFor:
    def test_the_first_line_after_the_dash(self, tmp_path: Path, entries: List[Entry]) -> None:
        shipped(tmp_path / "own", "detection", "# Type workspace: DETECTION — boxes on pictures")

        assert Types("demo.workspaces", tmp_path / "own").description("detection") == "boxes on pictures"

    def test_no_dash_or_no_type_says_nothing(self, tmp_path: Path, entries: List[Entry]) -> None:
        shipped(tmp_path / "own", "detection", "# a type")
        found = Types("demo.workspaces", tmp_path / "own")

        assert found.description("detection") == "" and found.description("missing") == ""
