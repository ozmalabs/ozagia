from pathlib import Path

import pytest

from src.report_path import resolve_report_path


def test_default_destination_is_under_project_root(tmp_path: Path):
    root = tmp_path / "project"
    assert resolve_report_path(root) == root.resolve() / "reports" / "summary.json"


def test_explicit_relative_destination_is_preserved(tmp_path: Path):
    root = tmp_path / "project"
    assert resolve_report_path(root, "reports/custom.json") == (
        root.resolve() / "reports" / "custom.json")


def test_explicit_absolute_destination_inside_root_is_preserved(tmp_path: Path):
    root = tmp_path / "project"
    destination = root / "reports" / "custom.json"
    assert resolve_report_path(root, destination) == destination.resolve()


def test_parent_traversal_is_rejected(tmp_path: Path):
    root = tmp_path / "project"
    with pytest.raises(ValueError, match="inside project root"):
        resolve_report_path(root, "../outside/report.json")


def test_absolute_destination_outside_root_is_rejected(tmp_path: Path):
    root = tmp_path / "project"
    outside = tmp_path / "outside" / "report.json"
    with pytest.raises(ValueError, match="inside project root"):
        resolve_report_path(root, outside)
