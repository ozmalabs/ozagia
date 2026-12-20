import json

import pytest

from ozagia.core.completion_checkpoint import observed, checkpoint
from ozagia.core.work_generation import Worklist


def test_large_queue_requires_progress_at_each_boundary(tmp_path):
    from ozagia.core.completion_checkpoint import CompletionGuard

    snap = "1" * 64
    guard = CompletionGuard(tmp_path, snap, "2" * 40)

    def allocate(jobs, done):
        return dict(selected=[jobs[0]["id"]], deferred={}, next_ms=None, dispatch_authorized=False)

    q = Worklist(tmp_path, snap, allocate)
    for n in range(129):
        q.add("a", "inspect", n, lambda: dict(observed=True))
        assert q.execute()
        assert guard.completed(snap) == (n == 127)
    assert guard.batches == 1 and guard.count == 1
    restarted = CompletionGuard(tmp_path, snap, "2" * 40)
    assert len(restarted.before) == 129
    with pytest.raises(ValueError, match="progress"):
        for _ in range(128):
            restarted.completed(snap)
    with pytest.raises(ValueError, match="changed portfolio"):
        guard.completed("3" * 64)


def test_completion_guard_requires_new_observations_and_preserves_old(tmp_path):
    snapshot = "a" * 64

    def select(jobs, done):
        return dict(
            selected=[j["id"] for j in jobs], dispatch_authorized=False, deferred={}, next_ms=None
        )

    before = observed(tmp_path, snapshot)
    work = Worklist(tmp_path, snapshot, select)
    first = work.add("a", "inspect", {}, lambda: dict(count=1))
    assert work.execute()
    current = checkpoint(tmp_path, snapshot, before, "1" * 40)
    assert list(current) == [first]
    with pytest.raises(ValueError):
        checkpoint(tmp_path, snapshot, before, "1" * 40)
    work.add("b", "inspect", {}, lambda: dict(count=2))
    assert work.execute()
    assert len(checkpoint(tmp_path, snapshot, current, "1" * 40)) == 2
    path = work.folder / (first + ".json")
    path.write_text(json.dumps(dict(json.loads(path.read_bytes()), result=dict(count=9))))
    with pytest.raises(ValueError):
        observed(tmp_path, snapshot)


def test_no_batch_for_missing_progress_or_another_snapshot(tmp_path):
    with pytest.raises(ValueError):
        checkpoint(tmp_path, "b" * 64, {}, "1" * 40)
    with pytest.raises(ValueError):
        observed(tmp_path, "../")


@pytest.mark.parametrize("stage", ["startup", "checkpoint", "drain"])
def test_evidence_failure_pauses_without_overwriting_operator(tmp_path, stage):
    from ozagia.core.completion_checkpoint import guarded

    path = tmp_path / "worklist.json"
    marker = tmp_path / "PAUSE"
    assert guarded(tmp_path, stage, lambda: False) is False
    assert not marker.exists()
    path.write_text("{")
    assert guarded(tmp_path, stage, lambda: observed(tmp_path, "a" * 64)) is None
    assert stage in marker.read_text()
    marker.write_text("operator hold")
    path.write_text("{}")
    assert guarded(tmp_path, stage, lambda: observed(tmp_path, "a" * 64)) is None
    assert marker.read_text() == "operator hold"


def test_escalations_are_snapshot_scoped_and_read_only(tmp_path):
    from ozagia.core.completion_checkpoint import escalations

    path = tmp_path / "worklist.json"
    raw = json.dumps(
        dict(
            snapshot="s",
            attention="no allocation",
            jobs={k: dict(status=k) for k in ("observed", "pending", "blocked", "interrupted")},
        )
    )
    path.write_text(raw)
    assert not escalations(tmp_path, "other")
    assert escalations(tmp_path, "s") == dict(
        blocked="blocked", interrupted="interrupted", allocation="stalled"
    )
    assert path.read_text() == raw


@pytest.mark.parametrize("change", ["omit", "replace"])
def test_drain_refuses_broken_lineage_even_with_individually_valid_records(tmp_path, change):
    from ozagia.core.completion_checkpoint import CompletionGuard
    from ozagia.core.work_generation import digest

    snap = "a" * 64

    def select(jobs, done):
        return dict(
            selected=[j["id"] for j in jobs], dispatch_authorized=False, deferred={}, next_ms=None
        )

    work = Worklist(tmp_path, snap, select)
    parent = work.add("a", "source", {}, lambda: dict(count=1))
    assert work.execute()
    child = work.add("a", "review", {}, lambda: dict(ok=True), parents=[parent])
    assert work.execute()
    guard = CompletionGuard(tmp_path, snap, "b" * 40)
    assert set(guard.drained()) == {parent, child}
    if change == "omit":
        path = tmp_path / "worklist.json"
        row = json.loads(path.read_bytes())
        del row["jobs"][parent]
    else:
        path = work.folder / (parent + ".json")
        row = json.loads(path.read_bytes())
        row["result"]["count"] = 2
        row["digest"] = digest(row["result"])
    path.write_text(json.dumps(row))
    with pytest.raises(ValueError, match="parent|changed terminal record"):
        guard.drained()
    with pytest.raises(ValueError, match="parent|changed terminal record"):
        CompletionGuard(tmp_path, snap, "b" * 40)


@pytest.mark.parametrize("state", ["reservation", "observed", "blocked"])
def test_lost_record_cannot_reenter_queue_even_without_summary(tmp_path, state):
    from ozagia.core.completion_checkpoint import CompletionGuard

    snap = "e" * 64

    def allocate(items, done):
        return dict(
            selected=[i["id"] for i in items], dispatch_authorized=False, deferred={}, next_ms=None
        )

    q = Worklist(tmp_path, snap, allocate)
    key = q.add("p", "sample", {}, lambda: {} if state == "blocked" else {"count": 1})
    if state == "reservation":
        q.history.reserve(key)
    else:
        assert q.execute()
        (tmp_path / "worklist.json").unlink()
        (q.folder / (key + ".json")).unlink()
    with pytest.raises(ValueError, match="missing previously started"):
        CompletionGuard(tmp_path, snap, "a" * 40)
    with pytest.raises(ValueError, match="missing previously started"):
        Worklist(tmp_path, snap, allocate).add("p", "sample", {}, lambda: pytest.fail("replayed"))
