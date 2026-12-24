"""Resolve the latest confirmed receipt-refresh portfolio for a host review."""

from __future__ import annotations

import re
from pathlib import Path

from ozagia.core import connected_fixture, receipt_refresh


def sdk_snapshot(root: Path) -> str:
    """Resolve the independently bound SDK evidence scope for the current publication."""
    folder = current_portfolio(root)
    version = int(folder.name.removeprefix('portfolio-v'))
    if version < 79:
        raise ValueError("stale portfolio")
    return connected_fixture.TRACKING_VERSIONS[version]


def current_portfolio(root: str | Path, *, expected_changes: int | None = None) -> Path:
    """Return the latest confirmed portfolio, rejecting uncertain state."""
    root = Path(root)
    if not root.is_absolute() or root != root.resolve(strict=True):
        raise ValueError("root must be an absolute canonical directory")
    if not root.is_dir():
        raise ValueError("root must be a directory")

    def inventory() -> tuple[int, Path]:
        versions: list[tuple[int, Path]] = []
        for path in root.iterdir():
            if path.is_symlink():
                if re.fullmatch(r"portfolio-v[0-9]+", path.name):
                    raise ValueError("portfolio aliases may not be symlinks")
                continue
            match = re.fullmatch(r"portfolio-v([0-9]+)", path.name)
            if match:
                digits = match.group(1)
                version = int(digits)
                if digits != str(version):
                    raise ValueError("ambiguous portfolio version alias")
                if not path.is_dir():
                    raise ValueError("numbered portfolio is not a directory")
                versions.append((version, path))
        if not versions:
            raise ValueError("no numbered portfolio")
        return max(versions, key=lambda item: item[0])

    version, folder = inventory()
    expected = connected_fixture.TRACKING_VERSIONS
    if version not in expected:
        raise ValueError("latest portfolio is not a supported review version")
    manifest = folder / "portfolio.json"
    if manifest.is_symlink() or not manifest.is_file():
        raise ValueError("latest portfolio manifest is missing or unsafe")

    def identity():
        return [(s.st_dev, s.st_ino, s.st_ctime_ns) for s in (folder.lstat(), manifest.lstat())]

    original = identity()
    changed = receipt_refresh.confirm_publication(folder, expected[version])
    if expected_changes is not None and changed != expected_changes:
        raise ValueError('unexpected receipt refresh count')
    if inventory() != (version, folder) or identity() != original:
        raise ValueError("portfolio publication changed during resolution")
    return folder


__all__ = ["current_portfolio"]
