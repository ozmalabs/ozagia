"""Single-flight recording refresh. Only the workspace thread publishes pages."""
import os
import sys
from concurrent.futures import Future, wait
from dataclasses import replace
from struct import Struct
from threading import Thread
from time import monotonic
from types import SimpleNamespace
from weakref import finalize, ref

from .native_code import _Controller, _PAGE, _selected_file


_EVENT = Struct('=iIII')  # Linux inotify_event, followed by a padded basename
_CHANGES = 0x002 | 0x004 | 0x008 | 0x040 | 0x080 | 0x100 | 0x200
_SELF = 0x400 | 0x800  # IN_DELETE_SELF, IN_MOVE_SELF
_LOST = _SELF | 0x2000 | 0x4000 | 0x8000  # unmount, overflow, ignored


class _Subscription:
    """One nonblocking directory watch. Event names never become read paths."""

    def __init__(self, recording):
        import ctypes

        libc = ctypes.CDLL(None, use_errno=True)
        add = libc.inotify_add_watch
        add.argtypes = ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32
        with _selected_file(recording) as (parent, path, _):
            self.name = os.fsencode(path.name)
            self.fd = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
            if self.fd < 0:
                raise OSError(ctypes.get_errno(), 'inotify unavailable')
            self.close = finalize(self, os.close, self.fd)
            # Pin the validated parent across rename; never resolve user components again.
            if add(self.fd, f'/proc/self/fd/{parent}'.encode(), _CHANGES | _SELF) < 0:
                self.close()
                raise OSError(ctypes.get_errno(), 'watch unavailable')
        self.recheck = monotonic() + 30

    def changed(self):
        try:
            data = os.read(self.fd, 65536)
        except BlockingIOError:
            return False
        offset = 0
        dirty = False
        while offset < len(data):
            _, mask, _, size = _EVENT.unpack_from(data, offset)
            offset += _EVENT.size
            if mask & _LOST:
                raise OSError('watch lost')
            if data[offset:offset + size].rstrip(b'\0') == self.name:
                dirty = True
            offset += size
        return dirty


def _read(result, snapshot, manual, force):
    # Keep polling semantics even when a discarded stamp requires a full read.
    if force:
        load = snapshot.load_activity
        snapshot.load_activity = lambda **_: load(polling=False)
    try:
        changed = _Controller._refresh_activity(snapshot, polling=not manual)
        result.set_result((changed, snapshot.activity, snapshot.activity_notice, snapshot.activity_refused))
    except Exception as exc:
        result.set_exception(exc)


class TimelineWorker:
    """One slot across reloads and discarded controllers; no queued reads."""

    def __init__(self, recording=None):
        self.recording = recording
        self.owner = None
        self.subscription = None
        self.job = self.binding = None
        self.force = self.closed = False

    def attach(self, owner):
        self.invalidate()
        # Dropping a revoked selection releases its watch even though the workspace
        # retains this shared worker. Replacing the reference retires the callback.
        self.owner = ref(owner, self._detach)

    def _detach(self, owner):
        if self.owner is owner:
            self.invalidate()
            self.owner = None

    def invalidate(self):
        self._unsubscribe()
        if self.job is not None:
            # A discarded read may have advanced the loader's last-check stamp.
            self.force = True
            self.binding = None

    def close(self):
        self._unsubscribe()
        self.owner = None
        self.closed = True
        self.job = self.binding = None

    def _unsubscribe(self):
        if self.subscription is not None:
            self.subscription.close()
            self.subscription = None

    def _due(self):
        if self.recording is None or sys.platform != 'linux':
            return True
        try:
            if self.subscription and monotonic() < self.subscription.recheck:
                if not self.subscription.changed():
                    return False
                # Same-size rewrites can share timestamps on coarse filesystems.
                self.force = True
                return True
            # Rebind periodically in case an ancestor was moved or events were missed.
            if self.subscription:
                self.force = True
            self._unsubscribe()
            self.subscription = _Subscription(self.recording)
        except (AttributeError, ImportError, OSError, ValueError):
            if self.subscription:
                self.force = True  # overflow, parent move or invalidated watch
            self._unsubscribe()
        # Check immediately after subscribing, and poll normally if unavailable.
        return True

    def poll(self, controller, *, manual=False, timeout=0):
        if self.closed:
            return None
        binding = (ref(controller), controller.generation, manual)
        if self.job is not None and self.binding != binding:
            self.invalidate()
            if not self.job.done():
                return None
            self.job = None
        if self.job is None:
            if not manual and not self._due():
                return None
            self.job = Future()
            self.binding = binding
            # Pass only the loader and frozen recording data, never source or UI state.
            snapshot = SimpleNamespace(load_activity=controller.load_activity, activity=controller.activity,
                                       activity_notice=controller.activity_notice,
                                       activity_refused=controller.activity_refused)
            Thread(target=_read, args=(self.job, snapshot, manual, self.force),
                   name='ozagia-timeline', daemon=True).start()
            self.force = False
            if not timeout:
                return None
            wait([self.job], timeout=timeout)
        if not self.job.done():
            return None
        job = self.job
        self.job = self.binding = None
        changed, activity, notice, refused = job.result()
        if not changed and not manual:
            return None
        controller.activity = activity
        controller.activity_notice = notice
        controller.activity_refused = refused
        last = max(0, len(activity.samples) - 1) // _PAGE * _PAGE
        return controller._show(replace(controller.request, offset=min(controller.request.offset, last)))
