"""Resolve a report output within its selected project."""
from __future__ import annotations

import os
from pathlib import Path


def resolve_report_path(project_root: str | Path,
                        requested: str | Path | None = None) -> Path:
    root = Path(project_root).resolve()
    if requested is None:
        return root / "reports" / "summary.json"

    destination = Path(requested)
    candidate = destination if destination.is_absolute() else root / destination
    resolved = candidate.resolve()
    if not resolved.is_relative_to(root):
        raise ValueError("report destination must stay inside project root")
    return resolved
