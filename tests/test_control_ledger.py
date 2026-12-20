from hashlib import sha256
import json

import pytest

from ozagia.core.control_ledger import Controls
from ozagia.core.control_history import control_path
from ozagia.core.round_loop import save

SNAP = "a" * 64
PROBE = {"source": "tools/source.py", "line": 3}


def fixture(state, shared=False):
    row = dict(
        revision="r",
        snapshot=SNAP,
        probe=PROBE,
        outcome="error_review",
        approval=None,
        dispatch_authorized=False,
    )
    if shared:
        folder = state / ("shared-" + SNAP)
        folder.mkdir()
        path = folder / (sha256(json.dumps(PROBE, sort_keys=True).encode()).hexdigest() + ".json")
    else:
        row["task"] = "task"
        path = control_path(state, "task", "r", SNAP, PROBE)
    return path, row


@pytest.mark.parametrize("shared", [True, False])
def test_restart_preserves_outcome_and_rejects_lost_file(tmp_path, shared):
    path, row = fixture(tmp_path, shared)
    history = Controls(tmp_path, SNAP, "r")
    history.initialize()
    history.reserve(path)
    running = (
        dict(outcome="interrupted", probe=PROBE)
        if shared
        else dict(
            probe=PROBE,
            outcome="interrupted: inspect before retry",
            task="task",
            revision="r",
            snapshot=SNAP,
        )
    )
    save(path, running)
    history.complete(path, row, lambda: None)
    assert Controls(tmp_path, SNAP, "r").known(path)
    with pytest.raises(ValueError):
        history.reserve(path)
    path.unlink()
    with pytest.raises(ValueError):
        Controls(tmp_path, SNAP, "r")


@pytest.mark.parametrize(
    "field", ["revision", "snapshot", "outcome", "probe", "approval", "dispatch_authorized"]
)
def test_refuse_unbound_shared_record(tmp_path, field):
    path, row = fixture(tmp_path, True)
    history = Controls(tmp_path, SNAP, "r")
    history.reserve(path)
    save(path, dict(outcome="interrupted", probe=PROBE))
    row[field] = "different"
    with pytest.raises(ValueError):
        history.complete(path, row, lambda: None)


def test_unfinished_reservation_never_retried(tmp_path):
    path, row = fixture(tmp_path)
    history = Controls(tmp_path, SNAP, "r")
    history.reserve(path)
    with pytest.raises(ValueError):
        Controls(tmp_path, SNAP, "r")
    path.write_text(json.dumps(row))
    with pytest.raises(ValueError):
        Controls(tmp_path, SNAP, "r")


def test_enroll_existing_then_reject_changed_bytes(tmp_path):
    path, row = fixture(tmp_path)
    path.write_text(json.dumps(row))
    (tmp_path / "review.json").write_text(
        json.dumps(dict(snapshot=SNAP, coverage={path.name: row["outcome"]}, shared={}))
    )
    history = Controls(tmp_path, SNAP, "r")
    history.initialize()
    assert history.known(path)
    path.write_text(json.dumps(dict(row, outcome="detected")))
    with pytest.raises(ValueError):
        Controls(tmp_path, SNAP, "r")


def test_unindexed_file_never_borrowed(tmp_path):
    path, row = fixture(tmp_path)
    path.write_text(json.dumps(row))
    with pytest.raises(ValueError):
        Controls(tmp_path, SNAP, "r").known(path)


@pytest.mark.parametrize("kind", ["probe", "shared", "baseline"])
@pytest.mark.parametrize(
    "fault", ["prepared", "published", "tamper", "lost_owner", "authority", "missing"]
)
def test_prepared_control(tmp_path, monkeypatch, kind, fault):
    from ozagia.core import control_ledger as m

    path, row = fixture(tmp_path, kind != "probe")
    if kind == "baseline":
        path = path.parent / "storage-suite.json"
        row = dict(
            task="ozma-sdk:storage:baseline",
            snapshot=SNAP,
            revision="r",
            status="suite_passed",
            executed=True,
            dispatch_authorized=False,
            approval=None,
            result=dict(
                count=5, tests=list("abcde"), errors=[], failed_tests=[], failures=0, excluded=[]
            ),
        )
        running = dict(status="interrupted")
    elif kind == "shared":
        running = dict(outcome="interrupted", probe=PROBE)
    else:
        running = dict(
            probe=PROBE,
            outcome="interrupted: inspect before retry",
            task="task",
            revision="r",
            snapshot=SNAP,
        )
    history = Controls(tmp_path, SNAP, "r")
    history.reserve(path)
    save(path, running)

    def crash(target, result):
        save(target, result)
        if target == (path if fault == "published" else history.path):
            raise SystemExit(3)

    with monkeypatch.context() as patch:
        patch.setattr(m, "save", crash)
        with pytest.raises(SystemExit):
            history.complete(path, row, lambda: None)
    before = path.read_bytes(), history.path.read_bytes()
    with pytest.raises(ValueError):
        Controls(tmp_path, SNAP, "r")
    assert before == (path.read_bytes(), history.path.read_bytes())
    if fault == "tamper":
        path.write_bytes(before[0] + b" ")
    if fault == "missing":
        path.unlink()
    if fault == "authority":
        doc = json.loads(before[1])
        doc["prepared"]["result"]["dispatch_authorized"] = 0
        save(history.path, doc)
    if fault in ("tamper", "missing", "authority"):
        with pytest.raises(ValueError):
            Controls(tmp_path, SNAP, "r", allow_prepared=True)
        return
    recovery = Controls(tmp_path, SNAP, "r", allow_prepared=True)
    if fault == "lost_owner":

        def lost():
            raise RuntimeError("lost")

        with pytest.raises(RuntimeError):
            recovery.publish(lost)
        assert before == (path.read_bytes(), history.path.read_bytes())
        return
    recovery.publish(lambda: None)
    assert Controls(tmp_path, SNAP, "r").known(path)
    assert json.loads(path.read_bytes()) == row
    assert "prepared" not in json.loads(history.path.read_bytes())
