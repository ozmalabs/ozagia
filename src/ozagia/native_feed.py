"""Receive-only Linux Studio snapshot stream for an explicit Code selection."""

import json
import os
import re
import socket
import stat
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from select import select
from struct import Struct
from time import monotonic

from .native_code_capture import Activity, read_activity

MAX_LINE = 256 * 1024
MAX_FRAMES = 128
MAX_SAMPLES = 4096
_CREDENTIALS = Struct('3i')


class _Pending(Activity):
    @property
    def revision(self):
        return '?'


@dataclass(frozen=True)
class Feed:
    path: Path
    project: str

    def __post_init__(self):
        if (sys.platform != 'linux' or not self.path.is_absolute() or '..' in self.path.parts
                or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}', self.project or '')):
            raise ValueError('invalid local feed')

    def prepare(self, controller):
        controller.activity = _Pending('project:' + self.project, (), ())
        controller.activity_notice = 'Local feed · waiting for first snapshot'
        controller._show(controller.request)

    @contextmanager
    def endpoint(self):
        # Walk without following links, then connect via the pinned socket inode.
        uid = os.geteuid()
        flags = os.O_PATH | os.O_NOFOLLOW | os.O_DIRECTORY
        directory = os.open('/', flags)
        try:
            for part in self.path.parts[1:-1]:
                child = os.open(part, flags, dir_fd=directory)
                os.close(directory)
                directory = child
            parent = os.fstat(directory)
            if parent.st_uid != uid or parent.st_mode & 0o077:
                raise PermissionError
            fd = os.open(self.path.name, os.O_PATH | os.O_NOFOLLOW, dir_fd=directory)
            try:
                info = os.fstat(fd)
                if not stat.S_ISSOCK(info.st_mode) or info.st_uid != uid or info.st_mode & 0o077:
                    raise PermissionError
                yield fd, info
            finally:
                os.close(fd)
        finally:
            os.close(directory)


def _append(old, fresh, project):
    if fresh.scope.split(' · ', 1)[0] != 'project:' + project:
        return old, 'project mismatch'
    if old.frames:
        reason = old.conflict(fresh)
        if reason or fresh.revision == old.revision:
            return old, reason
    frames = (old.frames + fresh.frames)[-MAX_FRAMES:]
    samples = tuple(s for s in old.samples if s.revision >= frames[0][0]) + fresh.samples
    if len(samples) > MAX_SAMPLES:
        # Evict complete revisions only, including all samples at the cutoff.
        cutoff = samples[-MAX_SAMPLES - 1].revision
        frames = tuple(f for f in frames if f[0] > cutoff)
        samples = tuple(s for s in samples if s.revision > cutoff)
        if not frames:
            raise ValueError
    return Activity(fresh.scope, samples, frames), ''


class Stream:
    """One connection per watch. Only a single background job may consume it."""

    def __init__(self, feed):
        self.feed = feed
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.setblocking(False)
        self.bound = None
        self.failed = False
        self.buffer = bytearray()
        self.partial_since = None

    def close(self):
        self.sock.close()

    def _check(self):
        with self.feed.endpoint() as (fd, info):
            if self.bound is not None:
                if not os.path.samestat(info, self.bound):
                    raise PermissionError
                return
            self.sock.connect(f'/proc/self/fd/{fd}')
            creds = self.sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, _CREDENTIALS.size)
            if _CREDENTIALS.unpack(creds)[1] != os.geteuid():
                raise PermissionError
            self.bound = info

    def read(self, snapshot, manual):
        old = activity = snapshot.activity
        reason = ''
        try:
            connecting = self.bound is None
            self._check()
            deadline = monotonic() + 0.5
            while b'\n' not in self.buffer:
                if self.partial_since and monotonic() - self.partial_since > 5:
                    raise TimeoutError
                timeout = max(0, deadline - monotonic()) if manual else (0.1 if connecting else 0)
                if select([self.sock], [], [], timeout)[0]:
                    chunk = self.sock.recv(min(65536, MAX_LINE + 1 - len(self.buffer)))
                    if not chunk:
                        raise ConnectionError
                    self.buffer.extend(chunk)
                    if self.partial_since is None:
                        self.partial_since = monotonic()
                else:
                    break
                if not manual or monotonic() >= deadline:
                    break
            if b'\n' not in self.buffer:
                if len(self.buffer) > MAX_LINE or manual:
                    raise ValueError
                return False, old, snapshot.activity_notice, snapshot.activity_refused
            for _ in range(16):
                end = self.buffer.find(b'\n')
                if end < 0:
                    break
                line = self.buffer[:end].decode('utf-8')
                del self.buffer[:end + 1]
                self.partial_since = monotonic() if self.buffer else None
                doc = json.loads(line)
                if not isinstance(doc, dict) or 'graph' not in doc:
                    raise ValueError
                fresh = read_activity(line)
                if len(fresh.frames) != 1:
                    raise ValueError
                activity, reason = _append(activity, fresh, self.feed.project)
                if reason:
                    break
            self._check()
        except (OSError, ValueError, OverflowError, RecursionError):
            reason = 'invalid or unavailable local feed'
        if reason:
            self.failed = True
            activity = old
            notice = f'Refresh refused: {reason} · cached'
        else:
            notice = 'Local feed · recent'
        changed = activity != old or notice != snapshot.activity_notice
        return changed, activity, notice, bool(reason)
