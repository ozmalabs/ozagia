from hashlib import sha256
import json

import pytest

from ozagia.core.control_ledger import Controls
from ozagia.core.control_history import control_path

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
    path.write_text(json.dumps(row))
    history.finish(path)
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
    row[field] = "different"
    path.write_text(json.dumps(row))
    with pytest.raises(ValueError):
        history.finish(path)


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
