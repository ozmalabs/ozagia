"""Small Linux inotify adapter for OutcomeStore journal freshness."""
from __future__ import annotations

import ctypes
import os
import select
import struct
import time
from pathlib import Path


class JournalWatch:
    """Wait for journal append/replacement, or fall back to bounded polling."""

    def __init__(self, journal: Path, *, poll_interval: float = 0.25):
        self.journal = Path(journal)
        self.poll_interval = poll_interval
        self.fd = -1
        self.wd = -1
        if os.name == 'posix' and hasattr(os, 'O_CLOEXEC'):
            try:
                libc = ctypes.CDLL(None, use_errno=True)
                init = libc.inotify_init1
                init.argtypes = [ctypes.c_int]
                init.restype = ctypes.c_int
                add = libc.inotify_add_watch
                add.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32]
                add.restype = ctypes.c_int
                self.fd = init(os.O_NONBLOCK | os.O_CLOEXEC)
                if self.fd >= 0:
                    self.wd = add(self.fd, os.fsencode(self.journal.parent), 0x00000002 | 0x00000004 | 0x00000008 | 0x00000080 | 0x00000100 | 0x00000400)
                    if self.wd < 0:
                        os.close(self.fd)
                        self.fd = -1
            except (AttributeError, OSError):
                self.close()

    @property
    def event_driven(self) -> bool:
        return self.fd >= 0

    def wait(self, timeout: float) -> bool:
        """Return true on a relevant wake; timeout always bounds freshness."""
        deadline = time.monotonic() + timeout
        if self.fd >= 0:
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                try:
                    ready, _, _ = select.select([self.fd], [], [], remaining)
                    if not ready:
                        return False
                    data = os.read(self.fd, 65536)
                    while data:
                        if len(data) < 16:
                            break
                        _, mask, _, size = struct.unpack_from('iIII', data)
                        name = data[16:16 + size].split(b'\0', 1)[0]
                        if name == os.fsencode(self.journal.name) and mask & (0x00000002 | 0x00000004 | 0x00000008 | 0x00000080 | 0x00000100 | 0x00000400):
                            return True
                        data = data[16 + size:]
                except (OSError, ValueError):
                    self.close()
                    break
        time.sleep(min(self.poll_interval, max(0, deadline - time.monotonic())))
        return False

    def close(self) -> None:
        if self.fd >= 0:
            os.close(self.fd)
        self.fd = -1
        self.wd = -1

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
