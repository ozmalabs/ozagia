from __future__ import annotations

import pytest

from ozagia.core.intent_bridge import Binding, IntentBridge


def make(path, commit, reconcile=None):
    intent = {"schema": "ozagia.interface_intent.project_decision.v1", "application": "app",
              "target": "target", "revision": "1", "task": "project.decision.record",
              "guards": ["pending_current_gate", "active_project_link"],
              "context": [{"role": r, "required": True} for r in
                          ("scope", "target", "decision", "consequences")]}
    binding = Binding("app", "target", "1", "scope", 1, "op")
    host = {"stable_identity": True, "accessible_context": True,
            "controls_visible": True, "keyboard_path": True}
    return IntentBridge(intent, host, binding, commit, state_path=path, reconcile=reconcile)


def event():
    return {"kind": "confirm", "generation": 1, "operation_id": "op",
            "target": "target", "revision": "1"}


def test_unknown_survives_restart_and_reconciles_receipt(tmp_path):
    path = tmp_path / "decision.json"
    def fail(_):
        raise ConnectionError("reply uncertain")
    with pytest.raises(ConnectionError):
        make(path, fail).capture(event())
    calls = []
    bridge = make(path, lambda _: calls.append(1), lambda op: {"operation_id": op, "record_id": "real"})
    assert bridge.capture(event()) == {"operation_id": "op", "record_id": "real"}
    assert calls == []
    assert make(path, lambda _: pytest.fail("must not dispatch")).receipt["record_id"] == "real"


def test_unknown_requires_reconciliation_before_retry(tmp_path):
    path = tmp_path / "decision.json"
    with pytest.raises(ConnectionError):
        make(path, lambda _: (_ for _ in ()).throw(ConnectionError())).capture(event())
    bridge = make(path, lambda op: {"operation_id": op}, lambda _: None)
    assert bridge.capture(event())["operation_id"] == "op"


def test_corrupt_reconciled_identity_fails_closed(tmp_path):
    path = tmp_path / "decision.json"
    with pytest.raises(ConnectionError):
        make(path, lambda _: (_ for _ in ()).throw(ConnectionError())).capture(event())
    bridge = make(path, lambda _: None, lambda _: {"operation_id": "wrong"})
    with pytest.raises(ValueError, match="receipt"):
        bridge.capture(event())


@pytest.mark.parametrize("durable", [True, False])
def test_bad_commit_receipt_does_not_rearm_writer(tmp_path, durable):
    calls = []
    bridge = make(tmp_path / "decision.json" if durable else None, lambda op: calls.append(op) or {})
    with pytest.raises(ValueError, match="receipt"):
        bridge.capture(event())
    assert bridge.capture(event()) is None
    assert calls == ["op"]
