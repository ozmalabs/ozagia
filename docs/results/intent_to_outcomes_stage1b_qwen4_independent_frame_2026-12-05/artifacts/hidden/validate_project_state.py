"""Post-run hidden checks for the independent project-state task."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


def load_module(source: Path):
    spec = importlib.util.spec_from_file_location("project_state_result", source)
    if spec is None or spec.loader is None:
        raise AssertionError("could not load returned project_state.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def validate(source: Path) -> None:
    module = load_module(source)
    owner = Path("/fixture/owner")
    other = Path("/fixture/registered-project")
    owner_state = Path("/fixture/owner-state")
    selected = Path("/fixture/selected-state")
    assert module.resolve_project_state_dir(
        owner, owner, owner_state_dir=owner_state) == owner_state
    assert module.resolve_project_state_dir(
        other, owner, owner_state_dir=owner_state) == other / ".ozagia" / "outcomes"
    assert module.resolve_project_state_dir(
        other, owner, owner_state_dir=owner_state,
        explicit_state_dir=selected) == selected


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: validate_project_state.py <returned-source-file>")
    validate(Path(sys.argv[1]))
    print("hidden project-state checks passed")
