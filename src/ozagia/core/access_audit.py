"""Shared console and auto-gate audit writer on local POSIX storage."""
import fcntl
import json
import os
from pathlib import Path
import stat
from typing import Any, Mapping


def _check(path: Path, fd: int) -> None:
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not os.path.samestat(info, path.lstat()):
        raise OSError('invalid access audit file')


def append(path: Path, entry: Mapping[str, Any], limit: int) -> None:
    line = json.dumps(dict(entry), sort_keys=True, separators=(',', ':')) + '\n'
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # The data inode changes on rotation. Keep the lock inode stable across
    # the size check, rename, open, write and flush for every cooperating writer.
    lock = path.with_suffix('.lock')
    flags = os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(lock, flags, 0o600), 'wb') as guard:
        _check(lock, guard.fileno())
        fcntl.flock(guard, fcntl.LOCK_EX)
        _check(lock, guard.fileno())
        try:
            info = path.lstat()
        except FileNotFoundError:
            info = None
        if info is not None:
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise OSError('invalid access audit log')
            if info.st_size > limit:
                os.replace(path, path.with_suffix('.jsonl.1'))
        fd = os.open(path, flags | os.O_APPEND, 0o600)
        with os.fdopen(fd, 'a', encoding='utf-8') as stream:
            _check(path, fd)
            stream.write(line)
            stream.flush()
            os.fsync(fd)
        if info is None or info.st_size > limit:
            directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
