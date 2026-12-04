from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from ozagia.core.outcomes.consultations import (
    create_consultation_gate,
    project_consultation,
    record_consultation_response,
    resolve_consultation,
)
from ozagia.core.outcomes.errors import (
    OutcomeConflictError,
    OutcomeStaleError,
    OutcomeTransitionError,
    OutcomeValidationError,
)
from ozagia.core.outcomes.store import OutcomeStore
from ozagia.core.outcomes.workflow_contracts import (
    CONSULTATION_POLICY_SCHEMA,
    NODE_SCHEMA,
)


def _fixture(tmp_path, *, required_responses: int = 2,
             allowed_respondents: list[str] | None = None):
    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root, clock=lambda: 500)
    submitted = store.submit_intent(
        "Decide whether the patch is ready", intent_id="intent-consult")
    work = store.add_work(
        submitted["intent_id"], "Consult reviewers", work_id="reviewers")
    policy = {
        "schema": CONSULTATION_POLICY_SCHEMA,
        "policy_ref": "policy-review",
        "required_responses": required_responses,
        "outcomes": ["accept", "revise"],
    }
    node = {
        "schema": NODE_SCHEMA,
        "node_type": "consultation",
        "consultation_policy_ref": policy["policy_ref"],
    }
    if allowed_respondents is not None:
        policy["allowed_respondents"] = allowed_respondents
        node["consultation_approvers"] = allowed_respondents
    store.set_workflow_graph(
        submitted["intent_id"],
        {work["work_id"]: node},
        [],
    )
    return store, submitted["intent_id"], work["work_id"], policy


def _respond(store, intent_id, work_id, policy, *, response_id,
             respondent_ref, outcome, revision_hash=None):
    return record_consultation_response(
        store, intent_id, work_id, policy,
        response_id=response_id,
        respondent_ref=respondent_ref,
        outcome=outcome,
        observed_at_ms=400,
        revision_hash=revision_hash,
        now_ms=500,
    )


def test_consultation_responses_are_journaled_idempotently_and_replayed(
        tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    store, intent_id, work_id, policy = _fixture(root)
    first = _respond(
        store, intent_id, work_id, policy, response_id="resp-1",
        respondent_ref="reviewer-a", outcome="accept")
    retry = _respond(
        store, intent_id, work_id, policy, response_id="resp-1",
        respondent_ref="reviewer-a", outcome="accept")

    assert first["status"] == "pending"
    assert first["proposed_outcome"] is None
    assert retry["duplicate"] is True
    assert retry["event_ref"] == first["event_ref"]
    reopened = OutcomeStore(root / "repo", clock=lambda: 500)
    projected = project_consultation(reopened, intent_id, work_id)
    assert projected["status"] == "pending"
    assert projected["responses"][0]["event_ref"] == first["event_ref"]
    assert projected["advisory_only"] is True
    assert reopened.materialize().attempts_for(intent_id) == []


def test_consultation_agreement_is_only_a_proposal_and_conflict_stays_open(
        tmp_path):
    store, intent_id, work_id, policy = _fixture(tmp_path)
    _respond(store, intent_id, work_id, policy, response_id="resp-a",
             respondent_ref="reviewer-a", outcome="accept")
    agreed = _respond(
        store, intent_id, work_id, policy, response_id="resp-b",
        respondent_ref="reviewer-b", outcome="accept")
    assert agreed["status"] == "proposed"
    assert agreed["proposed_outcome"] == "accept"
    assert store.materialize().attempts_for(intent_id) == []

    unresolved = _respond(
        store, intent_id, work_id, policy, response_id="resp-c",
        respondent_ref="reviewer-c", outcome="revise")
    assert unresolved["status"] == "needs_resolution"
    assert unresolved["proposed_outcome"] is None


def test_consultation_rejects_duplicate_respondent_and_conflicting_retry(
        tmp_path):
    store, intent_id, work_id, policy = _fixture(tmp_path)
    _respond(store, intent_id, work_id, policy, response_id="resp-a",
             respondent_ref="reviewer-a", outcome="accept")
    before = store.materialize().cursor
    with pytest.raises(OutcomeConflictError, match="already answered"):
        _respond(store, intent_id, work_id, policy, response_id="resp-b",
                 respondent_ref="reviewer-a", outcome="revise")
    with pytest.raises(OutcomeConflictError, match="different request"):
        _respond(store, intent_id, work_id, policy, response_id="resp-a",
                 respondent_ref="reviewer-a", outcome="revise")
    assert store.materialize().cursor == before


def test_competing_response_ids_for_one_respondent_serialize(tmp_path):
    store, intent_id, work_id, policy = _fixture(tmp_path)

    def submit(response_id, outcome):
        try:
            return _respond(
                store, intent_id, work_id, policy,
                response_id=response_id, respondent_ref="same-reviewer",
                outcome=outcome)
        except OutcomeConflictError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(
            lambda args: submit(*args),
            (("resp-a", "accept"), ("resp-b", "revise"))))
    assert sum(result is not None for result in results) == 1
    projection = project_consultation(store, intent_id, work_id)
    assert len(projection["responses"]) == 1


def test_consultation_response_must_match_current_revision_and_node_policy(
        tmp_path):
    store, intent_id, work_id, policy = _fixture(tmp_path)
    current = store.materialize().intent(intent_id).current_revision.revision_hash
    with pytest.raises(OutcomeStaleError, match="current revision"):
        _respond(store, intent_id, work_id, policy, response_id="old",
                 respondent_ref="reviewer-a", outcome="accept",
                 revision_hash="0" * 64)
    wrong_policy = {**policy, "policy_ref": "another-policy"}
    with pytest.raises(OutcomeConflictError, match="does not match"):
        _respond(store, intent_id, work_id, wrong_policy, response_id="wrong",
                 respondent_ref="reviewer-a", outcome="accept")
    with pytest.raises(OutcomeValidationError, match="not allowed"):
        _respond(store, intent_id, work_id, policy, response_id="unknown",
                 respondent_ref="reviewer-a", outcome="defer")
    assert store.materialize().intent(intent_id).current_revision.revision_hash == current


def test_consultation_policy_can_require_named_local_uid_responders(tmp_path):
    store, intent_id, work_id, policy = _fixture(
        tmp_path, allowed_respondents=["local-tty-uid:1001"])
    cursor = store.materialize().cursor
    with pytest.raises(OutcomeValidationError, match="allowed approver"):
        _respond(store, intent_id, work_id, policy,
                 response_id="not-allowed", respondent_ref="local-tty-uid:1002",
                 outcome="accept")
    assert store.materialize().cursor == cursor

    accepted = _respond(
        store, intent_id, work_id, policy, response_id="allowed",
        respondent_ref="local-tty-uid:1001", outcome="accept")
    assert accepted["status"] == "pending"
    reopened = OutcomeStore(store.root, clock=lambda: 500)
    projected = project_consultation(reopened, intent_id, work_id)
    assert projected["responses"][0]["respondent_ref"] == "local-tty-uid:1001"
    assert projected["responses"][0]["policy"]["allowed_respondents"] == [
        "local-tty-uid:1001"]


def test_consultation_policy_cannot_choose_its_own_approver(tmp_path):
    store, intent_id, work_id, policy = _fixture(tmp_path)
    cursor = store.materialize().cursor
    policy = {**policy, "allowed_respondents": ["local-tty-uid:1001"]}
    with pytest.raises(OutcomeConflictError, match="pinned in the workflow node"):
        _respond(store, intent_id, work_id, policy, response_id="self-appoint",
                 respondent_ref="local-tty-uid:1001", outcome="accept")
    assert store.materialize().cursor == cursor


def test_consultation_policy_rejects_unbounded_or_non_uid_approver_names():
    from ozagia.core.outcomes.workflow_contracts import (
        evaluate_consultation,
    )

    base = {
        "schema": CONSULTATION_POLICY_SCHEMA,
        "policy_ref": "policy-review",
        "required_responses": 1,
        "outcomes": ["accept", "revise"],
    }
    with pytest.raises(OutcomeValidationError, match="numeric uid"):
        evaluate_consultation(
            {**base, "allowed_respondents": ["reviewer:alice"]}, [])
    with pytest.raises(OutcomeValidationError, match="allowed approver"):
        evaluate_consultation(
            {**base, "allowed_respondents": ["local-tty-uid:1001"]},
            [{"respondent_ref": "local-tty-uid:1002",
              "outcome": "accept"}],
        )


def test_old_consultation_projection_remains_replayable_after_revision_change(
        tmp_path):
    store, intent_id, work_id, policy = _fixture(tmp_path)
    old_revision = store.materialize().intent(intent_id).current_revision.revision_hash
    _respond(store, intent_id, work_id, policy, response_id="resp-a",
             respondent_ref="reviewer-a", outcome="accept")
    store.revise_intent(intent_id, "Decide whether the revised patch is ready")

    reopened = OutcomeStore(store.root, state_dir=store.directory, clock=lambda: 500)
    historical = project_consultation(
        reopened, intent_id, work_id, revision_hash=old_revision)
    assert historical["status"] == "pending"
    with pytest.raises(OutcomeStaleError, match="current revision"):
        _respond(reopened, intent_id, work_id, policy, response_id="resp-b",
                 respondent_ref="reviewer-b", outcome="accept",
                 revision_hash=old_revision)


def test_consultation_gate_requires_threshold_and_approved_exact_decision(
        tmp_path):
    from ozagia.core.outcomes.workflow_contracts import EDGE_SCHEMA

    root = tmp_path / "repo"
    root.mkdir()
    store = OutcomeStore(root, clock=lambda: 500)
    intent_id = store.submit_intent(
        "Review then complete follow-up", intent_id="intent-consult-gate")[
            "intent_id"]
    consultation = store.add_work(
        intent_id, "Collect review", work_id="consult")
    followup = store.add_work(
        intent_id, "Proceed after review", work_id="followup",
        depends_on=[consultation["work_id"]])
    policy = {
        "schema": CONSULTATION_POLICY_SCHEMA,
        "policy_ref": "policy-review",
        "required_responses": 2,
        "outcomes": ["accept", "revise"],
    }
    store.set_workflow_graph(
        intent_id,
        {
            "consult": {"schema": NODE_SCHEMA, "node_type": "consultation",
                        "consultation_policy_ref": "policy-review"},
            "followup": {"schema": NODE_SCHEMA, "node_type": "task"},
        },
        [{"schema": EDGE_SCHEMA, "parent_id": "consult",
          "child_id": "followup", "edge_type": "depends_on"}],
    )

    assert store.ready_work(intent_id)["items"] == []
    with pytest.raises(OutcomeTransitionError, match="consultation nodes"):
        store.queue_attempt(intent_id, consultation["work_id"])
    with pytest.raises(OutcomeTransitionError, match="prerequisites"):
        store.queue_attempt(intent_id, followup["work_id"])

    _respond(store, intent_id, "consult", policy, response_id="resp-a",
             respondent_ref="reviewer-a", outcome="accept")
    with pytest.raises(OutcomeTransitionError, match="threshold"):
        create_consultation_gate(
            store, intent_id, "consult", "accept", "consult-gate")
    _respond(store, intent_id, "consult", policy, response_id="resp-b",
             respondent_ref="reviewer-b", outcome="revise")
    assert project_consultation(store, intent_id, "consult")["status"] == (
        "needs_resolution")

    gate = create_consultation_gate(
        store, intent_id, "consult", "accept", "consult-gate")
    gate_record = store.materialize().gates["consult-gate"]
    assert gate_record.payload["required"] is True
    assert gate_record.payload["target"] == "consult"
    assert gate_record.payload["action_digest"] == gate["action_digest"]
    with pytest.raises(OutcomeTransitionError, match="approved decision"):
        resolve_consultation(
            store, intent_id, "consult", "accept", gate_id="consult-gate",
            decision_ref="missing-decision")

    decision = store.record_decision(
        intent_id, "consult-gate", "approved",
        revision_hash=gate_record.payload["revision_hash"],
        action_digest=gate_record.payload["action_digest"],
        target="consult", policy_version="consultation-resolution.v1",
        detail="Operator confirmed the consultation outcome")
    result = resolve_consultation(
        store, intent_id, "consult", "accept", gate_id="consult-gate",
        decision_ref=decision["decision_ref"])
    assert result["completed"] is True
    assert store.materialize().work["consult"].state == "completed"
    assert [item["work_id"] for item in store.ready_work(intent_id)["items"]] == [
        "followup"]
    projected = project_consultation(store, intent_id, "consult")
    assert projected["consensus_status"] == "needs_resolution"
    assert projected["status"] == "resolved"
    assert projected["resolved_outcome"] == "accept"
    assert projected["advisory_only"] is False
    with pytest.raises(OutcomeConflictError, match="already resolved"):
        _respond(store, intent_id, "consult", policy, response_id="resp-late",
                 respondent_ref="reviewer-c", outcome="accept")

    replay = OutcomeStore(root, clock=lambda: 500).materialize()
    assert replay.work["consult"].state == "completed"
    assert replay.consultation_resolutions["consult"].record_id == (
        result["resolution_ref"])


def test_consultation_resolution_refuses_a_changed_response_set(tmp_path):
    store, intent_id, work_id, policy = _fixture(tmp_path)
    _respond(store, intent_id, work_id, policy, response_id="resp-a",
             respondent_ref="reviewer-a", outcome="accept")
    _respond(store, intent_id, work_id, policy, response_id="resp-b",
             respondent_ref="reviewer-b", outcome="accept")
    create_consultation_gate(store, intent_id, work_id, "accept", "gate-old")
    old_gate = store.materialize().gates["gate-old"]
    old_decision = store.record_decision(
        intent_id, "gate-old", "approved",
        revision_hash=old_gate.payload["revision_hash"],
        action_digest=old_gate.payload["action_digest"],
        target=work_id,
        policy_version="consultation-resolution.v1")
    _respond(store, intent_id, work_id, policy, response_id="resp-c",
             respondent_ref="reviewer-c", outcome="accept")

    with pytest.raises(OutcomeStaleError, match="response set"):
        resolve_consultation(
            store, intent_id, work_id, "accept", gate_id="gate-old",
            decision_ref=old_decision["decision_ref"])
    assert store.materialize().work[work_id].state == "queued"
