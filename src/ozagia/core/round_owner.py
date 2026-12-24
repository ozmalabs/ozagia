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


def audit_failure(result):
    """Describe a failed offline audit without recording model text, paths or stderr."""
    from hashlib import sha256
    import re

    if type(result.returncode) is not int or result.returncode in (0, 75):
        raise ValueError('expected a failed audit')
    stderr = result.stderr or b''
    stdout = result.stdout or b''
    tail = stderr[-4096:].splitlines()
    last = tail[-1] if tail else b''
    reasons = {
        b'ValueError: saved portfolio and fresh queue disagree': 'queue mismatch',
        b'ValueError: round ledger snapshot mismatch': 'ledger mismatch',
        b'ValueError: portfolio changed during audit': 'source changed',
        b'ValueError: invalid packet': 'invalid packet',
        b'ValueError: invalid case ID': 'invalid case',
        b'ValueError: input digest mismatch': 'input mismatch',
        b'ValueError: unexpected route or incomplete reply': 'route or reply mismatch',
        b'ValueError: ambiguous citation line': 'ambiguous citation',
    }
    category = reasons.get(last, 'unclassified' if stderr else 'no stderr')
    frames = re.findall(rb'File "[^"\n]*/offline_round_audit[.]py", line ([0-9]{1,6}),', stderr[-16384:])
    return dict(exit_code=result.returncode, category=category,
                audit_line=int(frames[-1]) if frames else None,
                stderr_bytes=len(stderr), stderr_sha256=sha256(stderr).hexdigest(),
                stdout_bytes=len(stdout), stdout_sha256=sha256(stdout).hexdigest())
