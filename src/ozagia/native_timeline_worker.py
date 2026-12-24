"""Single-flight recording refresh. Only the workspace thread publishes pages."""
from concurrent.futures import Future, wait
from dataclasses import replace
from threading import Thread
from types import SimpleNamespace
from weakref import ref

from .native_code import _Controller, _PAGE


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

    def __init__(self):
        self.job = self.binding = None
        self.force = self.closed = False

    def invalidate(self):
        if self.job is not None:
            # A discarded read may have advanced the loader's last-check stamp.
            self.force = True
            self.binding = None

    def close(self):
        self.closed = True
        self.job = self.binding = None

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
