"""U2 test-only event bridge against disposable canonical owner state."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from ozagia import console
from ozagia.core.intent_bridge import Binding, IntentBridge
from ozagia.core.outcomes import OutcomeStore


def test_u2_fixture_is_explicitly_isolated():
    data = json.loads((Path(__file__).parent / "fixtures/intent_u2.json").read_text())
    assert data["schema"] == "ozagia.intent_u2.test.v1"
    assert "No production route" in data["boundary"]


def _setup(tmp_path: Path):
    root = tmp_path / "project"
    root.mkdir()
    server = console.create_server(root, port=0)
    store = OutcomeStore(root)
    submitted = store.submit_intent("Disposable U2 decision", criteria=["one record"],
                                    intent_id="u2-intent", idempotency_key="u2-submit")
    intent = store.materialize().intent(submitted["intent_id"])
    store.link_project(intent.intent_id, "local", idempotency_key="u2-link")
    gate = store.record_gate(intent.intent_id, "u2-gate", required=False,
                             revision_hash=intent.revision_hash, target="u2-target",
                             policy_version="u2.v1", detail="U2 fixture")
    spec = {"schema": "ozagia.interface_intent.project_decision.v1",
            "application": "ozagia.project", "task": "project.decision.record",
            "target": gate["gate_id"], "revision": "1",
            "guards": ["pending_current_gate", "active_project_link", "authorized_approver", "exact_review_binding"],
            "context": [{"role": r, "required": True} for r in
                        ("scope", "target", "decision", "consequences")]}
    operation_id = "u2-operation-0001"
    binding = Binding("ozagia.project", gate["gate_id"], "1", "local", 1, operation_id)
    monkeypatch_actor = "u2-test-operator"
    payload = {"project_id": "local", "intent_id": intent.intent_id,
               "gate_id": gate["gate_id"], "revision_hash": intent.revision_hash,
               "decision": "rejected", "detail": "Disposable test decision",
               "idempotency_key": "u2-decision-key"}
    def commit(op_id: str):
        assert op_id == operation_id
        token = console._ACTOR.set(monkeypatch_actor)
        try:
            # This test adapter represents an already explicit Svelte confirm.
            # The normal local owner TTY prompt cannot be used from a browser.
            from ozagia.core.outcomes.gates import decide_gate
            store_now = OutcomeStore(root)
            result = decide_gate(store_now, intent.intent_id, gate["gate_id"], "rejected",
                                 revision_hash=intent.revision_hash,
                                 detail=payload["detail"], actor=monkeypatch_actor,
                                 idempotency_key=payload["idempotency_key"])
        finally:
            console._ACTOR.reset(token)
        return {"operation_id": op_id, "record_id": result["decision_ref"],
                "decision_ref": result["decision_ref"]}
    bridge = IntentBridge(spec, {"stable_identity": True, "accessible_context": True,
                                 "controls_visible": True, "keyboard_path": True},
                          binding, commit)
    return server, store, intent, gate, bridge, operation_id


def _event(operation_id: str, **updates):
    event = {"kind": "confirm", "generation": 1, "operation_id": operation_id,
             "target": "u2-gate", "revision": "1"}
    event.update(updates)
    return event


def test_explicit_event_records_exactly_one_owner_decision(tmp_path: Path):
    server, store, _, _, bridge, operation_id = _setup(tmp_path)
    try:
        receipt = bridge.capture(_event(operation_id))
        assert receipt and receipt["record_id"] == receipt["decision_ref"]
        assert bridge.capture(_event(operation_id)) is None
        state = store.materialize()
        assert len(state.decisions) == 1
        assert state.decisions[receipt["record_id"]].payload["decision"] == "rejected"
    finally:
        server.server_close()


def test_stale_events_and_revocation_have_zero_effects(tmp_path: Path):
    server, store, _, _, bridge, operation_id = _setup(tmp_path)
    try:
        assert bridge.capture(_event(operation_id, generation=0)) is None
        assert bridge.capture(_event(operation_id, revision="0")) is None
        bridge.revoke()
        assert bridge.capture(_event(operation_id)) is None
        assert not store.materialize().decisions
    finally:
        server.server_close()


@pytest.mark.parametrize("commit_first", [False, True], ids=["lost-before-commit", "lost-after-commit"])
def test_lost_reply_is_not_success_and_retry_is_owner_idempotent(tmp_path: Path, commit_first: bool):
    server, store, intent, gate, bridge, operation_id = _setup(tmp_path)
    try:
        if commit_first:
            assert bridge.capture(_event(operation_id))
            # Re-present after remount: the owner already committed exactly once.
            bridge = IntentBridge(bridge.intent,
                                  {"stable_identity": True, "accessible_context": True,
                                   "controls_visible": True, "keyboard_path": True},
                                  bridge.binding, bridge._commit)
        # Reconcile only through the real canonical gate state; no guessed UI success.
        state = store.materialize()
        if commit_first:
            assert gate["gate_id"] in state.gates
            assert len(state.decisions) == 1
        else:
            assert not state.decisions
            # Simulate lost reply before any call reached owner; no effect exists.
            bridge._commit = lambda _: (_ for _ in ()).throw(ConnectionError("reply lost before owner"))
            with pytest.raises(ConnectionError):
                bridge.capture(_event(operation_id))
            assert not store.materialize().decisions
            bridge = IntentBridge(bridge.intent,
                                  {"stable_identity": True, "accessible_context": True,
                                   "controls_visible": True, "keyboard_path": True},
                                  bridge.binding, lambda _: _setup_commit(store, intent, gate, operation_id))
            # Retry only after direct journal reconciliation proves absence.
            assert bridge.capture(_event(operation_id))
            assert len(store.materialize().decisions) == 1
    finally:
        server.server_close()


def _setup_commit(store, intent, gate, operation_id):
    from ozagia.core.outcomes.gates import decide_gate
    result = decide_gate(store, intent.intent_id, gate["gate_id"], "rejected",
                         revision_hash=intent.revision_hash, detail="Disposable test decision",
                         actor="u2-test-operator", idempotency_key="u2-decision-key")
    return {"operation_id": operation_id, "record_id": result["decision_ref"],
            "decision_ref": result["decision_ref"]}
