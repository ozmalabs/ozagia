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


@pytest.mark.parametrize("cut,other", [("insert", "commit"), ("commit", "insert")])
def test_precommit_requires_rollback_then_exactly_one_write(monkeypatch, cut, other):
    args = sample(monkeypatch)
    data = args[2]["evidence"] = recovery.expected_cut(cut)
    result = recovery.verify(*args, cut=cut)
    assert result["verified"] and not result["bridge_qualified"]
    assert not recovery.verify(*args, cut=other)["verified"]
    data["retry"]["replayed"] = True
    assert not recovery.verify(*args, cut=cut)["verified"]
    data["retry"]["replayed"] = False
    data["before"]["receipts"] = data["after"]["receipts"]
    assert not recovery.verify(*args, cut=cut)["verified"]


def test_cut_jobs_keep_separate_results_and_hold_failed_review(monkeypatch):
    class Work:
        state = None

        def __init__(self):
            self.records = {}
            self.results = {"base": {}}

        def add(self, project, kind, scope, callback, **kwargs):
            key = str(len(self.records))
            self.records[key] = dict(status="observed")
            self.results[key] = callback()
            return key

    work = Work()
    monkeypatch.setattr(recovery, "exercise", lambda *args, cut: cut)
    monkeypatch.setattr(
        recovery, "verify", lambda m, g, record, b, cut: dict(verified=record == cut == "insert")
    )
    row = {}
    recovery.register_cuts(work, dict(revision="r"), None, row, "base", "check")
    assert row["stage"] == "verification_failed"
    assert row["sqlite_cuts"]["insert"]["status"] == "verified"
    assert row["sqlite_cuts"]["commit"]["status"] == "verification_failed"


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
