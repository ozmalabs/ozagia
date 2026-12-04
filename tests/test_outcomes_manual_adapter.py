from __future__ import annotations

import pytest

from ozagia.core.outcomes import OutcomeStore
from ozagia.core.outcomes.errors import (
    OutcomeNotFoundError,
    OutcomeStaleError,
    OutcomeTransitionError,
    OutcomeValidationError,
)
from ozagia.core.outcomes.consultations import record_consultation_response
from ozagia.core.outcomes.workflow_contracts import EDGE_SCHEMA, NODE_SCHEMA
from ozagia.integrations.outcomes.manual import ManualOutcomesAdapter


def test_manual_adapter_exposes_read_only_resume_and_forecast_projections(
        tmp_path) -> None:
    from ozagia.core.outcomes.forecast import record_forecast

    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root)
    intent = store.submit_intent("Resume and inspect", intent_id="manual-read")
    work = store.add_work(intent["intent_id"], "Wait", work_id="wait")
    store.transition_work(intent["intent_id"], work["work_id"], "running")
    store.transition_work(intent["intent_id"], work["work_id"], "waiting",
                          reason="review")
    revision = store.materialize().intent(intent["intent_id"]).revision_hash
    for forecast_id, run_id in (("f1", "r1"), ("f2", "r2")):
        record_forecast(
            store, intent["intent_id"], forecast_id=forecast_id,
            revision_hash=revision,
            observations=[{"run_id": run_id, "status": "verified",
                           "elapsed_ms": 10}],
            deadline_ms=20, minimum_sample_size=1)
    adapter = ManualOutcomesAdapter(store)
    cursor = store.materialize().cursor

    resume = adapter.return_to_work(intent["intent_id"])
    forecasts = adapter.forecasts(intent["intent_id"], limit=1)

    assert resume["schema"] == "ozagia.outcomes.return_to_work.v1"
    assert resume["blocked_steps"][0]["state"] == "waiting"
    assert forecasts["schema"] == "ozagia.outcomes.forecast_projection.v1"
    assert forecasts["more"] is True
    assert forecasts["forecasts"][0]["forecast_id"] == "f1"
    assert store.materialize().cursor == cursor


def _branch_store(root):
    root.mkdir()
    store = OutcomeStore(root)
    submitted = store.submit_intent("Complete a reviewed change",
                                    intent_id="intent-manual")
    intent_id = submitted["intent_id"]
    store.add_work(intent_id, "Choose a route", work_id="branch")
    store.add_work(intent_id, "Verify", work_id="verify")
    store.add_work(intent_id, "Revise", work_id="revise")
    store.set_workflow_graph(intent_id, {
        "branch": {
            "schema": NODE_SCHEMA, "node_type": "branch",
            "branch_group": "review-route",
            "branch_outcomes": ["verify", "revise"],
            "children_by_outcome": {
                "verify": ["verify"], "revise": ["revise"],
            },
        },
        "verify": {"schema": NODE_SCHEMA, "node_type": "task"},
        "revise": {"schema": NODE_SCHEMA, "node_type": "task"},
    }, [
        {"schema": EDGE_SCHEMA, "parent_id": "branch", "child_id": "verify",
         "edge_type": "branch_outcome", "branch_outcome": "verify"},
        {"schema": EDGE_SCHEMA, "parent_id": "branch", "child_id": "revise",
         "edge_type": "branch_outcome", "branch_outcome": "revise"},
    ])
    return store, intent_id


def test_manual_adapter_runs_gated_branch_sequence_on_canonical_store(
        tmp_path) -> None:
    root = tmp_path / "repo"
    store, intent_id = _branch_store(root)
    adapter = ManualOutcomesAdapter(store)

    gate = adapter.branch_gate(
        intent_id, "branch", "verify", "gate-verify",
        idempotency_key="manual-gate-verify", actor="operator-label")
    cursor_before_decision = store.materialize().cursor
    with pytest.raises(OutcomeValidationError, match="cannot record approvals"):
        adapter.record_decision(
            intent_id, "gate-verify", "approved",
            idempotency_key="manual-decision-verify", actor="operator-label")
    assert store.materialize().cursor == cursor_before_decision
    decision = store.record_decision(
        intent_id, "gate-verify", "approved",
        revision_hash=gate["revision_hash"],
        action_digest=gate["action_digest"], target=gate["target"],
        idempotency_key="trusted-decision-verify")
    selected = adapter.select_branch(
        intent_id, "branch", "verify",
        decision_ref=decision["decision_ref"],
        idempotency_key="manual-select-verify", actor="operator-label")

    assert gate["required"] is True
    assert gate["action_digest"] == decision["record"]["payload"]["action_digest"]
    assert selected["selected_children"] == ["verify"]
    assert selected["skipped_children"] == ["revise"]
    assert adapter.show(intent_id)["schema"] == "ozagia.outcomes.view.v1"
    replayed = OutcomeStore(root).materialize()
    assert replayed.branch_selections["branch"].payload["outcome"] == "verify"


def test_manual_adapter_cannot_gate_an_undeclared_or_stale_branch_choice(
        tmp_path) -> None:
    store, intent_id = _branch_store(tmp_path / "repo")
    adapter = ManualOutcomesAdapter(store)

    with pytest.raises(OutcomeValidationError, match="not declared"):
        adapter.branch_gate(
            intent_id, "branch", "merge", "gate-invalid",
            idempotency_key="manual-gate-invalid")
    assert not store.materialize().gates

    store.revise_intent(intent_id, "Complete a reviewed change v2")
    with pytest.raises(OutcomeValidationError, match="no persisted workflow graph"):
        adapter.branch_gate(
            intent_id, "branch", "verify", "gate-stale",
            idempotency_key="manual-gate-stale")


def test_manual_adapter_exposes_canonical_list_events_and_workflow_writes(
        tmp_path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root)
    intent_id = store.submit_intent(
        "Complete a reviewed change", intent_id="intent-manual-ops"
    )["intent_id"]
    adapter = ManualOutcomesAdapter(store)

    before_read = store.materialize().cursor
    listing = adapter.list()
    events = adapter.events(intent_id)
    assert listing["schema"] == "ozagia.outcomes.view.v1"
    assert listing["kind"] == "list"
    assert [row["intent_id"] for row in listing["intents"]] == [intent_id]
    assert events["schema"] == "ozagia.outcomes.view.v1"
    assert events["kind"] == "events"
    assert events["cursor"] == before_read
    assert store.materialize().cursor == before_read

    added = adapter.add_work(
        intent_id, "Implement", work_id="implement",
        idempotency_key="manual-add-implement")
    graph = adapter.set_workflow(
        intent_id,
        {"implement": {"schema": NODE_SCHEMA, "node_type": "task"}},
        [], idempotency_key="manual-set-graph")
    assert added["schema"] == "ozagia.outcomes.work_result.v1"
    assert added["work_id"] == "implement"
    assert graph["schema"] == "ozagia.outcomes.workflow_graph.v1"
    revision_hash = graph["record"]["payload"]["revision_hash"]
    assert revision_hash == store.materialize().intent(intent_id).revision_hash
    reopened = OutcomeStore(root)
    assert reopened.materialize().workflow_revision_hash[intent_id] == (
        revision_hash)
    assert reopened.materialize().work["implement"].title == "Implement"


def test_manual_adapter_refuses_unauthenticated_evidence_claims(
        tmp_path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root)
    intent_id = "intent-manual-evidence"
    submitted = store.submit_intent(
        "Verify the reviewed change", intent_id=intent_id)
    revision_hash = submitted["revision_hash"]
    store.add_work(intent_id, "Verify", work_id="verify")
    attempt = store.start_attempt(
        intent_id, "verify", attempt_id="manual-evidence-attempt")
    adapter = ManualOutcomesAdapter(store)
    args = {
        "source": "operator-verification",
        "evidence_id": "acceptance-evidence",
        "artifact_digest": "a" * 64,
        "method": "acceptance-check",
        "coverage": "required-criteria",
        "freshness": "current",
        "refs": ["test-run:acceptance-1"],
        "detail": "All required checks passed.",
        "revision_hash": revision_hash,
        "require_current_revision": True,
        "actor": "operator-label",
        "idempotency_key": "manual-evidence-once",
        "now_ms": 100,
    }

    before = store.materialize().cursor
    with pytest.raises(OutcomeValidationError,
                       match="cannot authenticate evidence provenance"):
        adapter.record_evidence(
            intent_id, **args)
    with pytest.raises(OutcomeNotFoundError, match="evidence"):
        adapter.finish_attempt(
            intent_id, attempt["attempt_id"], "succeeded",
            evidence_refs=["forged-evidence-ref"],
            idempotency_key="manual-forged-evidence-finish")
    assert store.materialize().cursor == before
    assert not store.materialize().evidence
    assert store.materialize().attempts[
        attempt["attempt_id"]].outcome is None


def test_manual_adapter_exposes_distinct_effect_cancellation_lifecycle(
        tmp_path, monkeypatch) -> None:
    root = tmp_path / "manual-cancel-request"
    root.mkdir()
    store = OutcomeStore(root)
    calls = []
    monkeypatch.setattr(store, "request_work_cancellation",
                        lambda *args, **kwargs: calls.append((args, kwargs))
                        or {"request_ref": "manual-request", "state": "pending"},
                        raising=False)
    monkeypatch.setattr(store, "finalize_work_cancellation",
                        lambda *args, **kwargs: calls.append((args, kwargs))
                        or {"request_ref": args[1], "state": "cancelled"},
                        raising=False)
    adapter = ManualOutcomesAdapter(store)

    request = adapter.request_work_cancellation(
        "intent-manual", "work-manual", "attempt-manual",
        cause="operator_stop", effect_ref="effect-record-manual",
        reason="operator requested stop",
        expected_revision_hash="a" * 64,
        lease_generation=11,
        idempotency_key="manual-cancel-once", actor="operator-label",
        now_ms=123)
    assert request == {
        "schema": "ozagia.outcomes.cancellation_request_result.v1",
        "request_ref": "manual-request", "state": "pending",
    }
    assert calls[0] == (("intent-manual", "work-manual", "attempt-manual"), {
        "cause": "operator_stop", "effect_ref": "effect-record-manual",
        "reason": "operator requested stop",
        "expected_revision_hash": "a" * 64, "lease_generation": 11,
        "actor": "operator-label", "idempotency_key": "manual-cancel-once",
        "now_ms": 123,
    })

    finalized = adapter.finalize_work_cancellation(
        "intent-manual", "manual-request", actor="operator-label", now_ms=124)
    assert finalized == {
        "schema": "ozagia.outcomes.cancellation_finalization_result.v1",
        "request_ref": "manual-request", "state": "cancelled",
    }
    assert calls[1] == (("intent-manual", "manual-request"), {
        "actor": "operator-label", "now_ms": 124,
    })


def test_manual_attempt_adapter_preserves_readiness_and_effect_fences(
        tmp_path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root)
    intent_id = "intent-manual-attempt-fences"
    store.submit_intent("Complete prerequisite first", intent_id=intent_id)
    store.add_work(intent_id, "Prerequisite", work_id="prepare")
    store.add_work(intent_id, "Dependent", work_id="deliver",
                   depends_on=["prepare"])
    adapter = ManualOutcomesAdapter(store)
    cursor_before_refusal = store.materialize().cursor

    with pytest.raises(OutcomeTransitionError):
        adapter.start_attempt(intent_id, "deliver", attempt_id="early-attempt")
    assert store.materialize().cursor == cursor_before_refusal
    assert "early-attempt" not in store.materialize().attempts

    started = adapter.start_attempt(
        intent_id, "prepare", attempt_id="prepare-attempt",
        worker_ref="local-worker", lease_generation=4,
        idempotency_key="start-prepare", now_ms=10)
    store.record_effect(
        intent_id, started["attempt_id"], "pending-effect",
        state_name="intended", target="src/example.py",
        expected_base="a" * 64, observed_receipt={},
        lease_generation=started["lease_generation"], now_ms=11)
    evidence = store.record_evidence(
        intent_id, source="operator-verification",
        evidence_id="prepare-evidence", artifact_digest="d" * 64,
        freshness="current", revision_hash=started["revision_hash"],
        require_current_revision=True, idempotency_key="prepare-evidence-key",
        now_ms=12)
    with pytest.raises(OutcomeTransitionError, match="reconcile it"):
        adapter.finish_attempt(
            intent_id, started["attempt_id"], "succeeded",
            evidence_refs=[evidence["evidence_ref"]],
            lease_generation=started["lease_generation"], now_ms=12)


def test_manual_attempt_adapter_finishes_and_replays_canonical_lifecycle(
        tmp_path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root)
    intent_id = "intent-manual-attempt-replay"
    store.submit_intent("Complete one verified work item", intent_id=intent_id)
    store.add_work(intent_id, "Implement", work_id="implement")
    adapter = ManualOutcomesAdapter(store)

    started = adapter.start_attempt(
        intent_id, "implement", attempt_id="manual-attempt",
        worker_ref="local-worker", lease_generation=3,
        actor="operator-label", idempotency_key="manual-start", now_ms=10)
    cursor_before_missing_evidence = store.materialize().cursor
    with pytest.raises(OutcomeValidationError, match="requires current-revision"):
        adapter.finish_attempt(
            intent_id, started["attempt_id"], "succeeded",
            lease_generation=3, now_ms=12)
    assert store.materialize().cursor == cursor_before_missing_evidence

    stale_evidence = store.record_evidence(
        intent_id, source="operator-verification",
        evidence_id="stale-attempt-evidence", artifact_digest="b" * 64,
        method="acceptance-check", freshness="stale",
        refs=[started["record_id"]], revision_hash=started["revision_hash"],
        require_current_revision=True, idempotency_key="stale-evidence-key",
        now_ms=14)
    cursor_before_stale_evidence = store.materialize().cursor
    with pytest.raises(OutcomeStaleError, match="stale or not current"):
        adapter.finish_attempt(
            intent_id, started["attempt_id"], "succeeded",
            evidence_refs=[stale_evidence["evidence_ref"]],
            lease_generation=3, now_ms=14)
    assert store.materialize().cursor == cursor_before_stale_evidence

    evidence = store.record_evidence(
        intent_id, source="operator-verification",
        evidence_id="manual-attempt-evidence", artifact_digest="c" * 64,
        method="acceptance-check", refs=[started["record_id"]],
        revision_hash=started["revision_hash"],
        require_current_revision=True, actor="operator-label",
        idempotency_key="manual-attempt-evidence-key", now_ms=15)
    cursor_before_stale_finish = store.materialize().cursor
    with pytest.raises(OutcomeStaleError, match="lease generation"):
        adapter.finish_attempt(
            intent_id, started["attempt_id"], "succeeded",
            evidence_refs=[evidence["evidence_ref"]],
            lease_generation=2, now_ms=18)
    assert store.materialize().cursor == cursor_before_stale_finish
    finished = adapter.finish_attempt(
        intent_id, started["attempt_id"], "succeeded",
        detail="Checks passed.", evidence_refs=[evidence["evidence_ref"]],
        lease_generation=3,
        actor="operator-label", idempotency_key="manual-finish", now_ms=20)

    assert started["state"] == "running"
    assert started["lease_generation"] == 3
    assert finished["state"] == "terminal"
    assert finished["outcome"] == "succeeded"
    reopened = OutcomeStore(root).materialize()
    attempt = reopened.attempts["manual-attempt"]
    assert attempt.state == "terminal"
    assert attempt.outcome == "succeeded"
    assert attempt.lease_generation == 3
    assert attempt.evidence_refs == [evidence["evidence_ref"]]
    assert reopened.work["implement"].state == "completed"
    assert reopened.records[-1].actor == "operator-label"


def test_manual_adapter_resolves_consultation_only_through_existing_decision(
        tmp_path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root)
    intent_id = store.submit_intent(
        "Review then proceed", intent_id="intent-manual-consult")["intent_id"]
    store.add_work(intent_id, "Review", work_id="consult")
    store.add_work(intent_id, "Proceed", work_id="next",
                   depends_on=["consult"])
    policy = {
        "schema": "ozagia.outcomes.consultation_policy.v1",
        "policy_ref": "review-policy",
        "required_responses": 2,
        "outcomes": ["accept", "revise"],
    }
    store.set_workflow_graph(intent_id, {
        "consult": {"schema": NODE_SCHEMA, "node_type": "consultation",
                    "consultation_policy_ref": "review-policy"},
        "next": {"schema": NODE_SCHEMA, "node_type": "task"},
    }, [{"schema": EDGE_SCHEMA, "parent_id": "consult",
         "child_id": "next", "edge_type": "depends_on"}])
    adapter = ManualOutcomesAdapter(store)
    pending = adapter.consultation_status(
        intent_id, "consult", policy=policy)
    assert pending["schema"] == "ozagia.outcomes.consultation_projection.v1"
    assert pending["status"] == "pending"
    cursor_before_read = store.materialize().cursor
    assert adapter.consultation_status(
        intent_id, "consult", policy=policy) == pending
    assert store.materialize().cursor == cursor_before_read

    for response_id, respondent in (("resp-a", "reviewer-a"),
                                    ("resp-b", "reviewer-b")):
        cursor_before_response = store.materialize().cursor
        with pytest.raises(OutcomeValidationError,
                           match="cannot authenticate consultation"):
            adapter.consultation_response(
                intent_id, "consult", policy,
                response_id=response_id, respondent_ref=respondent,
                outcome="accept", observed_at_ms=20,
            )
        assert store.materialize().cursor == cursor_before_response
        # This direct service call stands in for an integration that has
        # independently authenticated the respondent before reaching the
        # canonical response writer.
        response = record_consultation_response(
            store, intent_id, "consult", policy,
            response_id=response_id, respondent_ref=respondent,
            outcome="accept", observed_at_ms=20,
        )
        assert response["response_id"] == response_id
    proposed = adapter.consultation_status(intent_id, "consult")
    assert proposed["status"] == "proposed"
    assert proposed["proposed_outcome"] == "accept"
    assert proposed["advisory_only"] is True
    gate = adapter.consultation_gate(
        intent_id, "consult", "accept", "manual-consult-gate",
        idempotency_key="manual-consult-gate")
    gate_record = store.materialize().gates["manual-consult-gate"]
    cursor_before_decision = store.materialize().cursor
    with pytest.raises(OutcomeValidationError, match="cannot record approvals"):
        adapter.record_decision(
            intent_id, "manual-consult-gate", "approved",
            idempotency_key="manual-consult-decision")
    assert store.materialize().cursor == cursor_before_decision
    decision = store.record_decision(
        intent_id, "manual-consult-gate", "approved",
        revision_hash=gate_record.payload["revision_hash"],
        action_digest=gate_record.payload["action_digest"],
        target=gate_record.payload.get("target"),
        idempotency_key="trusted-manual-consult-decision")
    resolved = adapter.resolve_consultation(
        intent_id, "consult", "accept", gate_id="manual-consult-gate",
        decision_ref=decision["decision_ref"],
        idempotency_key="manual-consult-resolution")

    assert gate["required"] is True
    assert gate_record.payload["action_digest"]
    assert resolved["completed"] is True
    replay = OutcomeStore(root).materialize()
    assert replay.consultation_resolutions["consult"].payload[
        "decision_ref"] == decision["decision_ref"]
    assert [item["work_id"] for item in
            adapter.store.ready_work(intent_id)["items"]] == ["next"]
    reopened = ManualOutcomesAdapter(OutcomeStore(root))
    assert reopened.consultation_status(intent_id, "consult")["status"] == (
        "resolved")


def test_manual_adapter_rejects_stale_or_unpinned_evidence_claims(
        tmp_path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root)
    intent_id = "intent-manual-evidence-precondition"
    submitted = store.submit_intent(
        "Verify the reviewed change", intent_id=intent_id)
    store.revise_intent(intent_id, "Verify the reviewed change v2")
    adapter = ManualOutcomesAdapter(store)
    before = store.materialize().cursor

    with pytest.raises(OutcomeValidationError,
                       match="cannot authenticate evidence provenance"):
        adapter.record_evidence(
            intent_id, source="operator-verification",
            evidence_id="old-revision-evidence",
            revision_hash=submitted["revision_hash"],
            idempotency_key="manual-old-revision-evidence")
    with pytest.raises(OutcomeValidationError,
                       match="cannot authenticate evidence provenance"):
        adapter.record_evidence(
            intent_id, source="operator-verification",
            evidence_id="downgraded-evidence",
            require_current_revision=False,
            idempotency_key="manual-downgraded-evidence")

    assert store.materialize().cursor == before
    assert not store.materialize().evidence


def test_manual_adapter_defines_inactive_expertise_in_canonical_store(
        tmp_path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root)
    intent_id = store.submit_intent(
        "Prepare reviewed expertise", intent_id="intent-manual-expertise")[
            "intent_id"]
    work = store.add_work(intent_id, "Apply review expertise",
                          work_id="manual-expertise-work")
    adapter = ManualOutcomesAdapter(store)
    adapter.define_expertise(
        intent_id, "review-basics", 1,
        "Check the exact active gate before acting.",
        scope_ref=intent_id,
        provenance_refs=["report:pilot"],
        applicability={"workflow": "Ozagia-managed local work"})

    state = store.materialize()
    definition = state.expertise_definitions[
        (intent_id, "review-basics", 1)]
    assert definition.payload["provenance_refs"] == ["report:pilot"]
    assert definition.payload["applicability"] == {
        "workflow": "Ozagia-managed local work"}
    assert not state.expertise_activation_latest
    report = adapter.check_expertise(
        intent_id, work["work_id"], ["review-basics"])
    assert report["ready"] is False
    assert report["gaps"][0]["code"] == "inactive"
