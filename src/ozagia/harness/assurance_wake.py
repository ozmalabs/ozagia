"""Bounded wait for changes to specifically pinned assurance evidence."""

from __future__ import annotations

import os
import select
import stat
import time
from pathlib import Path

from ozagia.studio_watch import JournalWatch


def stamp(path: Path) -> tuple[int, int, int, int, int, int] | None:
    """Return a stable, hashable filesystem snapshot, or None if unavailable."""
    try:
        info = Path(path).lstat()
    except (OSError, ValueError):
        return None
    if not stat.S_ISREG(info.st_mode):
        return None
    return (
        info.st_dev,
        info.st_ino,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
        info.st_mode,
    )


def wait_for_assurance(runner, subjects, timeout) -> bool:
    """Wait until any named assurance file differs from its pre-gate stamp.

    ``subjects`` maps 64-character lowercase SHA-256 subjects to snapshots
    produced by :func:`stamp`. Returns False on timeout or pause.
    """
    deadline = time.monotonic() + min(60.0, max(0.0, float(timeout)))
    directory = Path(runner.policy["assurance_directory"])
    paths = {
        directory / (subject + ".json"): before
        for subject, before in subjects.items()
        if len(subject) == 64 and all(c in "0123456789abcdef" for c in subject)
    }

    def changed():
        return any(stamp(path) != before for path, before in paths.items())

    if not paths or runner.is_paused():
        return False
    # JournalWatch registers the parent directory, so one descriptor covers all subjects.
    with JournalWatch(next(iter(paths))) as evidence, JournalWatch(runner.store.journal) as journal:
        while True:
            if runner.is_paused():
                return False
            if changed():
                return True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            # select on all watches, then recheck only the pinned evidence.
            fds = [watch.fd for watch in (evidence, journal) if watch.event_driven]
            if fds:
                try:
                    ready, _, _ = select.select(fds, [], [], min(remaining, 0.5))
                    for fd in ready:
                        os.read(fd, 65536)
                except (OSError, ValueError):
                    # A closed/invalid inotify descriptor degrades to bounded polling.
                    time.sleep(min(0.2, remaining))
            else:
                time.sleep(min(0.2, remaining))
