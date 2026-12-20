"""Linux local round exclusion. No task grant, distributed lease or live authority."""

import os
from pathlib import Path
import stat


def check_lock(path, fd, *, pid=None):
    """Check the existing open file description without acquiring or converting a lock."""
    proc = Path("/proc") / ("self" if pid is None else str(pid))
    expected = path.lstat()
    actual = os.fstat(fd) if pid is None else (proc / "fd" / str(fd)).stat()
    if (
        not stat.S_ISREG(expected.st_mode)
        or expected.st_nlink != 1
        or not os.path.samestat(expected, actual)
    ):
        raise RuntimeError("watcher lock identity changed")
    locks = [
        line.split()
        for line in (proc / "fdinfo" / str(fd)).read_text().splitlines()
        if line.startswith("lock:")
    ]
    if not any(
        len(row) == 9
        and row[2:5] == ["FLOCK", "ADVISORY", "WRITE"]
        and row[6].endswith(":" + str(expected.st_ino))
        and row[7:] == ["0", "EOF"]
        for row in locks
    ):
        raise RuntimeError("missing exclusive watcher lock")


class RoundOwner:
    """Keep the inherited flock through parent exit, but stop admitting new work."""

    def __init__(self, state, fd, watcher):
        self.path = state / "event.lock"
        self.fd = fd
        self.watcher = watcher
        os.set_inheritable(fd, False)
        self.check()

    def check(self):
        check_lock(self.path, self.fd)
        if self.watcher <= 1 or os.getppid() != self.watcher:
            raise RuntimeError("round lost its watcher")
