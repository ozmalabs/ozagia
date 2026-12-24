"""Private local storage for explicitly named demo views only."""

import json
import os
import secrets
import stat
from contextlib import contextmanager
from pathlib import Path

from ozagia.native_projects_views import GROUPS, Settings, valid_text

_FILE = 'demo-projects-views.json'
_MAX_BYTES = 160 * 1024  # Includes JSON escapes for 32 maximal names and queries.


def _private(info, mode):
    if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != mode:
        raise ValueError(f'Projects preferences require owner-only mode {mode:04o}')


@contextmanager
def _locked(path):
    # Lock the directory: replacing the data file changes its inode.
    try:
        import fcntl

        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        fd = os.open('/', flags)
        try:
            for component in path.parts[1:]:
                parent, fd = fd, os.open(component, flags, dir_fd=fd)
                os.close(parent)
            fcntl.flock(fd, fcntl.LOCK_EX)
            info = os.fstat(fd)
            _private(info, 0o700)
            yield fd, (info.st_dev, info.st_ino)
        finally:
            os.close(fd)
    except (ImportError, OSError) as exc:
        raise ValueError('Projects preferences unavailable or unsafe') from exc


def _read(directory):
    try:
        fd = os.open(_FILE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    except FileNotFoundError:
        return None
    try:
        info = os.fstat(fd)
        _private(info, 0o600)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > _MAX_BYTES:
            raise ValueError('Unsafe Projects preferences file')
        with os.fdopen(fd, 'rb', closefd=False) as stream:
            return stream.read(_MAX_BYTES + 1)
    finally:
        os.close(fd)


def _replace(directory, data):
    temp = f'.views-{secrets.token_hex(16)}'
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=directory)
    try:
        with os.fdopen(fd, 'wb') as stream:
            os.fchmod(fd, 0o600)
            stream.write(data)
            stream.flush()
            os.fsync(fd)
        os.replace(temp, _FILE, src_dir_fd=directory, dst_dir_fd=directory)
    except BaseException:
        os.unlink(temp, dir_fd=directory)
        raise
    os.fsync(directory)


class Preferences:
    def __init__(self, path, project):
        if not isinstance(path, Path) or not path.is_absolute() or '..' in path.parts:
            raise ValueError('Projects preferences require an absolute directory path')
        self.path = path
        self.project = project

    def _encode(self, serial, saved):
        rows = [[int(key), name, s.group, s.query, s.blocked] for key, (name, s) in saved.items()]
        return json.dumps(dict(version=1, project=self.project, serial=serial, views=rows)).encode()

    def load(self, limit):
        with _locked(self.path) as (directory, self.identity):
            self.original = _read(directory)
        if self.original is None:
            return 0, {}
        try:
            document = json.loads(self.original)
            serial, rows = document['serial'], document['views']
            if type(serial) is not int or not 0 <= serial < 2**63 or len(rows) > limit:
                raise ValueError
            saved = {}
            names = set()
            for key, name, group, query, blocked in rows:
                if (type(key) is not int or not 1 <= key <= serial or group not in GROUPS
                        or not valid_text(name, saving=True) or name.casefold() in names
                        or not valid_text(query, saving=False) or type(blocked) not in (bool, type(None))):
                    raise ValueError
                names.add(name.casefold())
                saved[str(key)] = name, Settings(group, query, blocked)
            # Require our exact format and scope, rejecting extra fields and duplicate keys.
            if self.original != self._encode(serial, saved):
                raise ValueError
            return serial, saved
        except (ValueError, TypeError, KeyError, RecursionError) as exc:
            raise ValueError('Invalid Projects preferences') from exc

    def write(self, serial, saved):
        if serial >= 2**63:
            raise ValueError('Projects preferences ID limit reached')
        data = self._encode(serial, saved)
        with _locked(self.path) as (directory, identity):
            if identity != self.identity or _read(directory) != self.original:
                raise ValueError('Projects preferences changed; reopen the demo')
            _replace(directory, data)
            self.original = data
