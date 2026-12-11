"""A workspace's own folder (``serving.workspace_folder``): ``<file>.d`` beside a saved workspace, a temporary folder
(``serving.scratch_folder``) for a never-saved one."""

import tempfile
from pathlib import Path

from portail import serving


class TestAWorkspacesFolder:
    def test_a_saved_workspace_keeps_its_state_beside_its_file(self, tmp_path: Path) -> None:
        file = tmp_path / "mine.workspace.yaml"

        folder = serving.workspace_folder(str(file), None)

        assert folder == Path(str(file) + ".d") and folder.is_dir()

    def test_a_never_saved_workspace_keeps_it_in_its_scratch_folder(self, tmp_path: Path) -> None:
        scratch = tmp_path / "scratch"

        assert serving.workspace_folder("", scratch) == scratch and scratch.is_dir()

    def test_a_place_that_cannot_be_made_is_answered_all_the_same(self, tmp_path: Path) -> None:
        blocked = tmp_path / "file"
        blocked.write_text("")

        assert serving.workspace_folder("", blocked / "below") == blocked / "below"

    def test_a_scratch_folder_is_new_and_named_by_the_prefix(self) -> None:
        one, two = serving.scratch_folder("demoapp-"), serving.scratch_folder("demoapp-")

        assert one != two and one.name.startswith("demoapp-") and one.parent == Path(tempfile.gettempdir())
