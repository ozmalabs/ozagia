from hashlib import sha256

import pytest

from ozagia.core import sqlite_recovery as recovery


def sample(monkeypatch):
    files = {recovery.SOURCE: b"source", recovery.VECTOR: b"vector"}
    monkeypatch.setattr(recovery, "project_files", lambda *_: files)
    pins = {name: sha256(data).hexdigest() for name, data in files.items()}
    base = dict(revision="r", baseline={"passed": 6}, digests=pins)
    observation = dict(
        task=recovery.TASK,
        revision="r",
        inputs=pins,
        approval=None,
        dispatch_authorized=False,
        evidence=recovery.expected(),
    )
    return dict(revision="r"), None, observation, base


def test_recovery_scope_and_original_binding(monkeypatch):
    args = sample(monkeypatch)
    result = recovery.verify(*args)
    assert result["verified"] and not result["bridge_qualified"] and result["acceptance"] is None
    args[-1]["revision"] = "other"
    with pytest.raises(ValueError):
        recovery.verify(*args)


@pytest.mark.parametrize(
    "fault", ["duplicate", "lost", "changed", "stale", "boolean", "receipt", "integrity"]
)
def test_corrupt_recovery_evidence_fails(monkeypatch, fault):
    args = sample(monkeypatch)
    data = args[2]["evidence"]
    if fault == "duplicate":
        data["after"]["revisions"].append(data["after"]["revisions"][0])
    elif fault == "lost":
        data["lost"] = 0
    elif fault == "changed":
        data["after"]["revisions"][0][3] = "FF"
    elif fault == "stale":
        data["retry"]["conflict"] = 2
    elif fault == "boolean":
        data["retry"]["replayed"] = 1
    elif fault == "receipt":
        data["before"]["receipts"].clear()
    else:
        data["after"]["integrity"] = [["bad"]]
    assert not recovery.verify(*args)["verified"]
