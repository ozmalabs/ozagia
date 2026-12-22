from datetime import datetime, timezone
import json
from hashlib import sha256

import pytest

from ozagia.core import expiry_restart


def test_inspect_restart_rejects_relative_root(tmp_path):
    with pytest.raises(ValueError, match="root"):
        expiry_restart.inspect_restart(
            "relative",
            previous="a" * 64,
            snapshot="b" * 64,
            marker=(),
            pid=123,
            load=lambda _: {},
            project=lambda _: {},
            clock=lambda: datetime.now(timezone.utc),
        )


def test_inspect_restart_requires_pinned_digests(tmp_path):
    with pytest.raises(ValueError, match="digest pins"):
        expiry_restart.inspect_restart(
            tmp_path.resolve(),
            previous="bad",
            snapshot="b" * 64,
            marker=(),
            pid=123,
            load=lambda _: {},
            project=lambda _: {},
            clock=lambda: datetime.now(timezone.utc),
        )


@pytest.mark.parametrize(
    "fault", ["none", "event", "journal", "stop", "prior", "owner", "projection", "marker"]
)
def test_expiry_handoff_fences(tmp_path, monkeypatch, fault):
    r = expiry_restart
    prior, folder, state = (
        tmp_path / n for n in ("portfolio-v78", "portfolio-v79", "ozagia-rounds")
    )
    for path in (prior, folder, state):
        path.mkdir()
    prev, snap = "a" * 64, "b" * 64

    def save(path, data):
        raw = json.dumps(data).encode()
        path.write_bytes(raw)
        return sha256(raw).hexdigest()

    pin = save(prior / "portfolio.json", dict(ci=[dict(task="t", at=1)]))
    pair = (
        save(
            prior / "graph.json",
            dict(snapshot_digest=prev, manifest_digest=pin, manifest=str(prior / "portfolio.json")),
        ),
        save(prior / "queue.json", dict(snapshot_digest=prev)),
    )
    monkeypatch.setitem(r.BINDINGS, prev, pair)
    graph = dict(snapshot_digest=snap)
    save(folder / "portfolio.json", dict(ci=[dict(task="t", at=2)]))
    for name in ("graph.json", "queue.json"):
        save(folder / name, graph)
    save(state / "event-status.json", dict(pid=123, phase="paused", owner_fd=3))
    save(state / "stream-events.jsonl", dict(snapshot=prev))
    monkeypatch.setattr(r, "current_portfolio", lambda _: folder)
    monkeypatch.setattr(r, "confirm_publication", lambda *_: 1)
    locks = []
    monkeypatch.setattr(r, "check_lock", lambda path, fd, pid: locks.append((fd, pid)))
    marker = [("original",)]
    monkeypatch.setattr(r, "expiry_marker", lambda *_: marker[0])

    def project(value):
        if fault == "event":
            save(state / "stream-events.jsonl", dict(snapshot=snap))
        if fault == "journal":
            (state / ("generated-" + snap)).mkdir()
        if fault == "stop":
            (state / "STOP").symlink_to("missing")
        if fault == "prior":
            save(prior / "graph.json", {})
        if fault == "owner":
            save(state / "event-status.json", {})
        if fault == "marker":
            marker[0] = ("new",)
        return {} if fault == "projection" else value

    def check():
        return r.inspect_restart(
            tmp_path,
            previous=prev,
            snapshot=snap,
            pid=123,
            marker=("original",),
            clock=lambda: datetime.now(timezone.utc),
            load=lambda _: graph,
            project=project,
        )

    if fault == "none":
        assert check() == dict(
            previous=prev,
            snapshot=snap,
            pid=123,
            changes=1,
            approval=None,
            dispatch_authorized=False,
            live_handover=False,
        )
        assert locks == [(3, 123)] * 2
    else:
        with pytest.raises(ValueError):
            check()
