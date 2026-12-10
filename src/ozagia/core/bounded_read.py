"""Bounded, root-relative reads that never follow symlinks."""
from __future__ import annotations

import os
import stat
from pathlib import Path
from typing import BinaryIO


def open_regular(root: Path, path: Path) -> BinaryIO:
    """Open a regular file through non-following directory descriptors."""
    if (not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "O_DIRECTORY")
            or os.open not in os.supports_dir_fd):
        raise OSError("safe bounded read unavailable")
    root = Path(os.path.abspath(root))
    try:
        parts = path.absolute().relative_to(root).parts
    except ValueError as exc:
        raise OSError("path outside repository") from exc
    if not parts or ".." in parts:
        raise OSError("invalid repository path")
    dir_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(root.anchor, dir_flags)
    try:
        for component in (*root.parts[1:], *parts[:-1]):
            child = os.open(component, dir_flags, dir_fd=fd)
            os.close(fd)
            fd = child
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        child = os.open(parts[-1], flags, dir_fd=fd)
    finally:
        os.close(fd)
    stream = os.fdopen(child, "rb")
    try:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise OSError("not a regular file")
    except BaseException:
        stream.close()
        raise
    return stream


def read_bytes(root: Path, path: Path, limit: int) -> bytes:
    """Read a regular file up to limit bytes, refusing larger files."""
    if limit < 0:
        raise ValueError("negative read limit")
    with open_regular(root, path) as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("file exceeds read limit")
    return data
