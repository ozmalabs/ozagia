"""Resolve canonical state paths for an owner and registered projects."""
from __future__ import annotations

from pathlib import Path


def resolve_project_state_dir(
        project_root: str | Path, owner_root: str | Path, *,
        owner_state_dir: str | Path | None = None,
        explicit_state_dir: str | Path | None = None) -> Path:
    """Resolve a project's outcomes path with an optional owner override."""
    project = Path(project_root).expanduser()
    owner = Path(owner_root).expanduser()
    if explicit_state_dir is not None:
        return Path(explicit_state_dir).expanduser()
    if (owner_state_dir is not None
            and project.resolve() == owner.resolve()):
        return Path(owner_state_dir).expanduser()
    return project / ".ozagia" / "outcomes"
