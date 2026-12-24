"""Private, scoped notification settings for a local project inbox."""

import hashlib
import json
import os
import re
import secrets
import stat
from pathlib import Path

from ozagia.config import state_dir
from ozagia.core.outcomes import OutcomeStore
from ozagia.core.project_registry import read_registry
from ozagia.native_projects_preferences import _locked, _private

LIMIT = 50
CATEGORIES = {
    "assignments": "Assignments",
    "blockers": "Blockers",
    "comments": "Comments",
    "planning": "Planning and organization",
    "evidence": "Evidence and approvals",
    "state": "Task state",
    "gates": "Gates and decisions",
}
_MAX_BYTES = 32 * 1024


def _read(directory, name):
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    except FileNotFoundError:
        return None
    try:
        info = os.fstat(fd)
        _private(info, 0o600)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > _MAX_BYTES:
            raise ValueError("Unsafe notification preferences file")
        with os.fdopen(fd, "rb", closefd=False) as stream:
            return stream.read(_MAX_BYTES + 1)
    finally:
        os.close(fd)


def _replace(directory, name, data):
    temp = f".notifications-{secrets.token_hex(16)}"
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=directory)
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(fd, 0o600)
            stream.write(data)
            stream.flush()
            os.fsync(fd)
        os.replace(temp, name, src_dir_fd=directory, dst_dir_fd=directory)
    except BaseException:
        os.unlink(temp, dir_fd=directory)
        raise
    os.fsync(directory)


class Preferences:
    def __init__(self, path, owner, registration):
        if not isinstance(path, Path) or not path.is_absolute() or ".." in path.parts:
            raise ValueError("Notification preferences require an absolute directory path")
        self.path, self.owner = path, owner
        store = OutcomeStore(registration.root, state_dir=registration.state_dir)
        scope = [str(owner), registration.project_id, str(store.root), str(store.directory)]
        self.scope = hashlib.sha256(json.dumps(scope).encode()).hexdigest()
        self.name = f"notifications-{self.scope}.json"

    def _check_location(self):
        # Include archived repositories and external journal directories too.
        path = self.path.resolve()
        for row in read_registry(self.owner)["projects"]:
            root = Path(row["root"]).resolve()
            state = Path(row["state_dir"]) if row["state_dir"] else state_dir(root)
            if path.is_relative_to(root) or path.is_relative_to(state.resolve()):
                raise ValueError("Keep notification preferences outside projects and their state")

    def _encode(self, serial, muted, read):
        return json.dumps(dict(version=1, scope=self.scope, serial=serial,
                               muted=sorted(muted), read=sorted(read))).encode()

    def load(self):
        with _locked(self.path) as (directory, self.identity):
            self._check_location()
            self.original = _read(directory, self.name)
        if self.original is None:
            self.serial = 0
            return set(), set()
        try:
            doc = json.loads(self.original)
            serial, muted, read = doc["serial"], set(doc["muted"]), set(doc["read"])
            if (
                type(serial) is not int or not 1 <= serial < 2**63
                or not muted.issubset(CATEGORIES)
                or len(read) > LIMIT * len(CATEGORIES)
                or any(not re.fullmatch("[0-9a-f]{64}", key) for key in read)
                or self.original != self._encode(serial, muted, read)
            ):
                raise ValueError
        except (ValueError, TypeError, KeyError, RecursionError) as exc:
            raise ValueError("Invalid notification preferences") from exc
        self.serial = serial
        return muted, read

    def write(self, muted, read):
        if self.serial + 1 >= 2**63:
            raise ValueError("Notification preferences revision limit reached")
        data = self._encode(self.serial + 1, muted, read)
        with _locked(self.path) as (directory, identity):
            self._check_location()
            if identity != self.identity or _read(directory, self.name) != self.original:
                raise ValueError("Notification preferences changed; reopen the inbox")
            _replace(directory, self.name, data)
            self.original = data
            self.serial += 1
