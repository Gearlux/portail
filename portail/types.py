"""Workspace types: the ones an app ships and the ones other packages ship it, found by an entry-point group.

A type is ``<type>.yaml`` beside the folder ``<type>/`` of its graphs. The app's own folder is read first, so a type
of one name is the app's. Another package ships types by naming, under the app's group, a module whose folder holds
them (``[project.entry-points."<app>.workspaces"] mypkg = "mypkg.types"``).
"""

from importlib.metadata import entry_points
from pathlib import Path
from typing import List, Optional

from loggair import get_logger

logger = get_logger(__name__)


class Types:
    """The workspace types of one app.

    Args:
        group: The entry-point group other packages ship types through (``<app>.workspaces``).
        own: The app's own folder of types.

    Cheap to build: the entry points are read on the first question, once per instance (an install changes them,
    never a running app).
    """

    def __init__(self, group: str, own: Path) -> None:
        self.group = group
        self.own = own
        self._packages: Optional[List[Path]] = None

    def packages(self) -> List[Path]:
        """The folders other packages ship types from, in entry-point name order. An entry that does not load is
        skipped and logged."""
        if self._packages is None:
            folders: List[Path] = []
            for entry in sorted(entry_points(group=self.group), key=lambda e: e.name):
                try:
                    module = entry.load()
                except Exception as exc:  # noqa: BLE001 - a package that does not import ships nothing here
                    logger.debug(f"workspace types of {entry.name!r} skipped: {exc}")
                    continue
                file = getattr(module, "__file__", None)
                if file:
                    folders.append(Path(file).resolve().parent)
            self._packages = folders
        return list(self._packages)

    def folders(self) -> List[Path]:
        """Where types are read: the app's own folder, then every package's."""
        return [self.own, *self.packages()]

    def file(self, name: str) -> Optional[Path]:
        """The ``<type>.yaml`` of type ``name``, from the first folder that ships it — ``None`` when none does."""
        for folder in self.folders():
            file = folder / f"{name}.yaml"
            if file.is_file() and (folder / name).is_dir():
                return file
        return None

    def names(self) -> List[str]:
        """Every type there is, by name."""
        return sorted(
            {path.stem for folder in self.folders() for path in folder.glob("*.yaml") if (folder / path.stem).is_dir()}
        )

    def description(self, name: str) -> str:
        """What type ``name`` is for, in one line: its file's first line after the dash (``# Type workspace:
        DETECTION — …``); ``""`` when it says nothing or there is no such type."""
        try:
            file = self.file(name)
            first = file.read_text().splitlines()[0] if file is not None else ""
        except (OSError, IndexError):
            return ""
        return first.split("—", 1)[1].strip() if "—" in first else ""
