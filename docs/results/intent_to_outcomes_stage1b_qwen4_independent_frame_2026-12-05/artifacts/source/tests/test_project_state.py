from pathlib import Path

from project_state import resolve_project_state_dir


def test_explicit_project_path_is_preserved(tmp_path: Path) -> None:
    owner = tmp_path / "owner"
    project = tmp_path / "project"
    selected = tmp_path / "selected-outcomes"
    assert resolve_project_state_dir(
        project, owner, owner_state_dir=tmp_path / "owner-outcomes",
        explicit_state_dir=selected) == selected


def test_owner_override_is_used_for_owner_project(tmp_path: Path) -> None:
    owner = tmp_path / "owner"
    selected = tmp_path / "owner-outcomes"
    assert resolve_project_state_dir(
        owner, owner, owner_state_dir=selected) == selected
