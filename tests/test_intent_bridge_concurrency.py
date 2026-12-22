from __future__ import annotations

import multiprocessing
import time

import pytest

from test_intent_bridge_recovery import event, make


def _writer(path, start, release, calls, delay):
    def commit(operation):
        calls.put(operation)
        release.wait(5)
        time.sleep(delay)
        return {"operation_id": operation, "record_id": "real"}

    bridge = make(path, commit, lambda _: None)
    try:
        start.wait(5)
        bridge.capture(event())
    except RuntimeError:
        pass


def test_process_overlap_serializes_and_reloads_committed_state(tmp_path):
    ctx = multiprocessing.get_context("spawn")
    start, release, calls = ctx.Event(), ctx.Event(), ctx.Queue()
    path = str(tmp_path / "capture.json")
    first = ctx.Process(target=_writer, args=(path, start, release, calls, .25))
    first.start()
    start.set()
    assert calls.get(timeout=3) == "op"
    # First has entered commit and holds the process lock.
    second = ctx.Process(target=_writer, args=(path, start, release, calls, 0))
    second.start()
    time.sleep(.1)
    release.set()
    first.join(5)
    second.join(5)
    assert first.exitcode == second.exitcode == 0
    with pytest.raises(Exception):
        calls.get(timeout=.2)
    assert make(path, lambda _: pytest.fail("already committed")).receipt["record_id"] == "real"


def test_lock_unavailable_fails_closed(tmp_path):
    path = tmp_path / "capture.json"
    bridge = make(path, lambda _: pytest.fail("writer called"))
    with bridge._durable_lock():
        with pytest.raises(RuntimeError, match="lock unavailable"):
            bridge.capture(event())
