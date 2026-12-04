"""Revision-bound, advisory consultation records in the outcomes journal.

Respondent references are caller supplied and unauthenticated. Agreement is a
proposal only: this module never authorizes work, chooses a branch, or dispatches
an executor.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

from ozagia.core import contracts as C

from . import records as R
from . import workflow_contracts as W
from .errors import (
    OutcomeConflictError,
    OutcomeNotFoundError,
    OutcomeStaleError,
    OutcomeValidationError,
    OutcomeTransitionError,
)
from .store import OutcomeStore, _Pending, _request_key

EVENT_KIND = "consultation.response"
SCHEMA = "ozagia.outcomes.consultation_response.v1"
MAX_RESPONSES_PER_CONSULTATION = 64


def record_consultation_response(
    store: OutcomeStore,
    intent_id: str,
    work_id: str,
    policy: Mapping[str, Any],
    *,
    response_id: str,
    respondent_ref: str,
    outcome: str,
    observed_at_ms: int,
    revision_hash: str | None = None,
    now_ms: int | None = None,
) -> dict[str, Any]:
    """Append one immutable advisory response to a consultation work node.

    The policy must match the node's ``consultation_policy_ref``. It is stored
    as a normalized snapshot and digest so later policy edits cannot silently
    change the meaning of an earlier response. A respondent may answer only
    once for one work item and intent revision. Exact retries are idempotent.
    """
    intent_value = R.identifier(intent_id, "intent_id")
    work_value = R.identifier(work_id, "work_id")
    response_value = R.identifier(response_id, "response_id")
    respondent_value = R.identifier(respondent_ref, "respondent_ref")
    outcome_value = R.identifier(outcome, "outcome")
    observed_value = R.timestamp(observed_at_ms, "observed_at_ms")
    policy_value = W.validate_consultation_policy(policy)
    policy_ref = policy_value["policy_ref"]
    policy_digest = _policy_digest(policy_value)
    state = store.materialize()
    intent = state.intent(intent_value)
    revision_value = (intent.current_revision.revision_hash
                      if revision_hash is None
                      else R._hash(revision_hash, "revision_hash"))
    if revision_value != intent.current_revision.revision_hash:
        raise OutcomeStaleError("consultation response must use the current revision")
    item = state.work.get(work_value)
    if (item is None or item.intent_id != intent_value
            or item.revision_hash != revision_value):
        raise OutcomeNotFoundError(
            "consultation work item does not exist on the current revision")
    if work_value in state.consultation_resolutions:
        raise OutcomeConflictError("consultation is already resolved")
    _require_consultation_node(item.workflow_node, policy_ref)
    _require_policy_approvers(policy_value, item.workflow_node)
    if ("allowed_respondents" in policy_value
            and respondent_value not in policy_value["allowed_respondents"]):
        raise OutcomeValidationError(
            "consultation respondent is not an allowed approver")
    if outcome_value not in policy_value["outcomes"]:
        raise OutcomeValidationError("consultation response outcome is not allowed")

    data = {
        "schema": SCHEMA,
        "work_id": work_value,
        "revision_hash": revision_value,
        "policy_ref": policy_ref,
        "policy": policy_value,
        "policy_sha256": policy_digest,
        "response_id": response_value,
        "respondent_ref": respondent_value,
        "outcome": outcome_value,
        "observed_at_ms": observed_value,
    }
    request = {
        "intent_id": intent_value,
        "kind": EVENT_KIND,
        "data": data,
        "correlation_id": None,
        "causation_id": None,
        "expected_revision_hash": revision_value,
    }
    fingerprint = _request_key(R.EVENT_APPENDED, intent_value, request)
    key = (f"consultation-response:{work_value}:{revision_value}:"
           f"{response_value}")
    actor = R.text(store.actor, "actor", limit=R.MAX_ACTOR)
    assert actor is not None

    def build(current: Any) -> _Pending:
        current_intent = current.intent(intent_value)
        if current_intent.current_revision.revision_hash != revision_value:
            raise OutcomeStaleError(
                "consultation response must use the current revision")
        current_item = current.work.get(work_value)
        if (current_item is None or current_item.intent_id != intent_value
                or current_item.revision_hash != revision_value):
            raise OutcomeNotFoundError(
                "consultation work item does not exist on the current revision")
        _require_consultation_node(current_item.workflow_node, policy_ref)
        if work_value in current.consultation_resolutions:
            raise OutcomeConflictError("consultation is already resolved")
        prior = _responses_for_group(
            current, intent_value, work_value, revision_value)
        if len(prior) >= MAX_RESPONSES_PER_CONSULTATION:
            raise OutcomeValidationError(
                "consultation response limit has been reached")
        for existing in prior:
            if existing["respondent_ref"] == respondent_value:
                if existing["response_id"] == response_value:
                    if existing["data"] == data:
                        # _execute's idempotency check normally returns first;
                        # this handles a consistent imported/replayed record.
                        return None
                    raise OutcomeConflictError(
                        "consultation response ID already has different content")
                raise OutcomeConflictError(
                    "respondent already answered this consultation revision")
            if existing["response_id"] == response_value:
                raise OutcomeConflictError(
                    "consultation response ID is already used")
            if (existing["policy_sha256"] != policy_digest
                    or existing["policy"] != policy_value):
                raise OutcomeConflictError(
                    "consultation policy differs from existing responses")
        payload = {
            "schema": R.EVENT_SCHEMA,
            "kind": EVENT_KIND,
            "data": data,
            "request_hash": fingerprint,
        }
        return _Pending(R.EVENT_APPENDED, intent_value, payload, actor,
                        None, None, None, fingerprint)

    result = store._execute(
        build, idempotency_key=key, request_hash=fingerprint, now_ms=now_ms)
    record = result.records[0] if result.records else None
    projected = project_consultation(
        store, intent_value, work_value, revision_hash=revision_value)
    return {
        "intent_id": intent_value,
        "work_id": work_value,
        "revision_hash": revision_value,
        "policy_ref": policy_ref,
        "status": projected["status"],
        "proposed_outcome": projected["proposed_outcome"],
        "response_id": response_value,
        "event_ref": record.record_id if record else None,
        "duplicate": result.duplicate or record is None,
    }


def project_consultation(
    store: OutcomeStore,
    intent_id: str,
    work_id: str,
    *,
    revision_hash: str | None = None,
) -> dict[str, Any]:
    """Replay responses and return pending/proposed/conflict advisory status."""
    intent_value = R.identifier(intent_id, "intent_id")
    work_value = R.identifier(work_id, "work_id")
    state = store.materialize()
    intent = state.intent(intent_value)
    revision_value = (intent.current_revision.revision_hash
                      if revision_hash is None
                      else R._hash(revision_hash, "revision_hash"))
    return _project_state(state, intent_value, work_value, revision_value)


def create_consultation_gate(
    store: OutcomeStore,
    intent_id: str,
    work_id: str,
    outcome: str,
    gate_id: str,
    *,
    actor: str | None = None,
    idempotency_key: str | None = None,
    now_ms: int | None = None,
) -> dict[str, Any]:
    """Create a required exact gate once the response threshold is met.

    The proposed outcome is explicit and the gate digest binds it to the
    current revision, policy snapshot and complete response set. This does not
    approve the gate; approval must use the existing decision path.
    """
    intent_value = R.identifier(intent_id, "intent_id")
    work_value = R.identifier(work_id, "work_id")
    outcome_value = R.identifier(outcome, "outcome")
    gate_value = R.identifier(gate_id, "gate_id")
    actor_value = R.text(actor or store.actor, "actor", limit=R.MAX_ACTOR)
    assert actor_value is not None
    key = (R.idempotency_key(idempotency_key) if idempotency_key is not None
           else f"consultation-gate:{work_value}:{gate_value}")
    initial_state = store.materialize()
    initial_intent = initial_state.intent(intent_value)
    initial_revision = initial_intent.current_revision.revision_hash
    initial_projection = _project_state(
        initial_state, intent_value, work_value, initial_revision)
    if initial_projection["status"] == "pending":
        raise OutcomeTransitionError(
            "consultation has not reached its required response threshold")
    if outcome_value not in initial_projection["policy"]["outcomes"]:
        raise OutcomeValidationError(
            "selected consultation outcome is not allowed by its policy")
    initial_digest = _resolution_digest(
        intent_value, work_value, initial_revision, initial_projection,
        outcome_value)
    initial_request = _consultation_gate_request(
        intent_value, work_value, gate_value, initial_revision,
        initial_digest, initial_projection, outcome_value)
    gate_fingerprint = _request_key(
        R.GATE_CREATED, intent_value, initial_request)

    def build(state: Any) -> _Pending:
        intent = state.intent(intent_value)
        revision_hash = intent.current_revision.revision_hash
        projection = _project_state(state, intent_value, work_value,
                                    revision_hash)
        if work_value in state.consultation_resolutions:
            raise OutcomeConflictError("consultation is already resolved")
        if projection["status"] == "pending":
            raise OutcomeTransitionError(
                "consultation has not reached its required response threshold")
        if outcome_value not in projection["policy"]["outcomes"]:
            raise OutcomeValidationError(
                "selected consultation outcome is not allowed by its policy")
        _require_resolution_ready(state, intent_value, work_value,
                                  revision_hash)
        action_digest = _resolution_digest(
            intent_value, work_value, revision_hash, projection, outcome_value)
        request = _consultation_gate_request(
            intent_value, work_value, gate_value, revision_hash,
            action_digest, projection, outcome_value)
        fingerprint = _request_key(R.GATE_CREATED, intent_value, request)
        if fingerprint != gate_fingerprint:
            raise OutcomeStaleError(
                "consultation responses changed while the gate was being created")
        payload = {field: value for field, value in request.items()
                   if field != "intent_id"}
        payload.update({"schema": R.GATE_SCHEMA, "request_hash": fingerprint})
        return _Pending(R.GATE_CREATED, intent_value, payload, actor_value,
                        None, None, None, fingerprint)

    result = store._execute(
        build, idempotency_key=key, request_hash=gate_fingerprint,
        now_ms=now_ms)
    record = result.records[0]
    return {
        "intent_id": intent_value,
        "work_id": work_value,
        "outcome": outcome_value,
        "gate_id": gate_value,
        "gate_ref": record.record_id,
        "action_digest": record.payload["action_digest"],
        "required": True,
        "duplicate": result.duplicate,
    }


def resolve_consultation(
    store: OutcomeStore,
    intent_id: str,
    work_id: str,
    outcome: str,
    *,
    gate_id: str,
    decision_ref: str,
    actor: str | None = None,
    idempotency_key: str | None = None,
    now_ms: int | None = None,
) -> dict[str, Any]:
    """Complete a consultation only after its exact required gate is approved."""
    intent_value = R.identifier(intent_id, "intent_id")
    work_value = R.identifier(work_id, "work_id")
    outcome_value = R.identifier(outcome, "outcome")
    gate_value = R.identifier(gate_id, "gate_id")
    decision_value = R.ref(decision_ref, "decision_ref")
    actor_value = R.text(actor or store.actor, "actor", limit=R.MAX_ACTOR)
    assert actor_value is not None
    key = (R.idempotency_key(idempotency_key) if idempotency_key is not None
           else f"consultation-resolve:{work_value}")
    request = {"intent_id": intent_value, "work_id": work_value,
               "outcome": outcome_value, "gate_id": gate_value,
               "decision_ref": decision_value}
    fingerprint = _request_key(
        R.WORKFLOW_CONSULTATION_RESOLVED, intent_value, request)

    def build(state: Any) -> _Pending:
        intent = state.intent(intent_value)
        revision_hash = intent.current_revision.revision_hash
        projection = _project_state(state, intent_value, work_value,
                                    revision_hash)
        if projection["status"] == "pending":
            raise OutcomeTransitionError(
                "consultation has not reached its required response threshold")
        if outcome_value not in projection["policy"]["outcomes"]:
            raise OutcomeValidationError(
                "selected consultation outcome is not allowed by its policy")
        action_digest = _resolution_digest(
            intent_value, work_value, revision_hash, projection, outcome_value)
        _validate_approved_consultation_gate(
            state, intent_value, revision_hash, work_value, outcome_value,
            gate_value, decision_value, action_digest, record_time=write_now)
        _require_resolution_ready(state, intent_value, work_value, revision_hash)
        data = {
            "schema": R.WORKFLOW_CONSULTATION_RESOLUTION_SCHEMA,
            "work_id": work_value,
            "revision_hash": revision_hash,
            "policy_ref": projection["policy_ref"],
            "policy_sha256": projection["policy_sha256"],
            "response_set_sha256": projection["response_set_sha256"],
            "outcome": outcome_value,
            "gate_id": gate_value,
            "decision_ref": decision_value,
            "request_hash": fingerprint,
        }
        return _Pending(R.WORKFLOW_CONSULTATION_RESOLVED, intent_value,
                        data, actor_value, None, None, None, fingerprint)

    write_now = store._now(now_ms)
    result = store._execute(
        build, idempotency_key=key, request_hash=fingerprint,
        now_ms=write_now)
    record = result.records[0]
    return {
        "intent_id": intent_value,
        "work_id": work_value,
        "outcome": outcome_value,
        "decision_ref": decision_value,
        "resolution_ref": record.record_id,
        "completed": True,
        "duplicate": result.duplicate,
    }


def apply_resolution_event(state: Any, record: Any) -> None:
    """Replay and apply one consultation resolution event."""
    payload = R._payload_schema(
        record.payload, R.WORKFLOW_CONSULTATION_RESOLUTION_SCHEMA)
    allowed = {
        "schema", "work_id", "revision_hash", "policy_ref",
        "policy_sha256", "response_set_sha256", "outcome", "gate_id",
        "decision_ref", "request_hash",
    }
    if set(payload) != allowed:
        raise OutcomeValidationError(
            "consultation resolution has unsupported or missing fields")
    intent = state.intent(record.intent_id)
    revision_hash = R._hash(payload["revision_hash"], "revision_hash")
    if revision_hash != intent.current_revision.revision_hash:
        raise OutcomeStaleError("consultation resolution targets a stale revision")
    work_value = R.identifier(payload["work_id"], "work_id")
    projection = _project_state(state, record.intent_id, work_value,
                                revision_hash)
    if projection["status"] == "pending":
        raise OutcomeTransitionError(
            "consultation resolution is below the response threshold")
    policy_ref = R.identifier(payload["policy_ref"], "policy_ref")
    policy_digest = R._hash(payload["policy_sha256"], "policy_sha256")
    response_digest = R._hash(
        payload["response_set_sha256"], "response_set_sha256")
    if (policy_ref != projection["policy_ref"]
            or policy_digest != projection["policy_sha256"]
            or response_digest != projection["response_set_sha256"]):
        raise OutcomeStaleError(
            "consultation policy or response set changed after gate approval")
    outcome = R.identifier(payload["outcome"], "outcome")
    request = {
        "intent_id": record.intent_id,
        "work_id": work_value,
        "outcome": outcome,
        "gate_id": R.identifier(payload["gate_id"], "gate_id"),
        "decision_ref": R.ref(payload["decision_ref"], "decision_ref"),
    }
    expected_request_hash = _request_key(
        R.WORKFLOW_CONSULTATION_RESOLVED, record.intent_id, request)
    if R.require_request_hash(payload) != expected_request_hash:
        raise OutcomeValidationError(
            "consultation resolution request hash is invalid")
    if outcome not in projection["policy"]["outcomes"]:
        raise OutcomeValidationError("consultation resolution outcome is invalid")
    gate_id = request["gate_id"]
    decision_ref = request["decision_ref"]
    action_digest = _resolution_digest(
        record.intent_id, work_value, revision_hash, projection, outcome)
    _validate_approved_consultation_gate(
        state, record.intent_id, revision_hash, work_value, outcome,
        gate_id, decision_ref, action_digest, record_time=record.timestamp)
    _require_resolution_ready(state, record.intent_id, work_value, revision_hash)
    item = state.work[work_value]
    item.state = "completed"
    item.closed_at = record.timestamp
    item.updated_at = max(item.updated_at, record.timestamp)
    item.last_seq = record.seq
    from .state import _reserved

    state.consultation_resolutions[work_value] = _reserved(record, payload)


def _project_state(state: Any, intent_id: str, work_id: str,
                   revision_hash: str) -> dict[str, Any]:
    intent = state.intent(intent_id)
    if intent.revision_for(revision_hash) is None:
        raise OutcomeStaleError("consultation revision does not exist")
    responses = _responses_for_group(state, intent_id, work_id, revision_hash)
    if not responses:
        raise OutcomeNotFoundError("consultation has no recorded responses")
    first = responses[0]
    _validate_historical_node(state, intent_id, work_id, revision_hash,
                              first["policy_ref"])
    evaluation = W.evaluate_consultation(
        first["policy"], [
            {"respondent_ref": item["respondent_ref"],
             "outcome": item["outcome"]}
            for item in responses
        ])
    resolution = state.consultation_resolutions.get(work_id)
    resolved_outcome = (resolution.payload.get("outcome")
                        if resolution is not None else None)
    return {
        "schema": "ozagia.outcomes.consultation_projection.v1",
        "intent_id": intent_id,
        "work_id": work_id,
        "revision_hash": revision_hash,
        "policy_ref": first["policy_ref"],
        "status": "resolved" if resolution is not None else evaluation["status"],
        "consensus_status": evaluation["status"],
        "proposed_outcome": evaluation["proposed_outcome"],
        "resolved_outcome": resolved_outcome,
        "responses": responses,
        "policy": first["policy"],
        "policy_sha256": first["policy_sha256"],
        "response_set_sha256": _response_set_digest(responses),
        "resolution_ref": (resolution.record_id if resolution else None),
        "advisory_only": resolution is None,
    }


def _consultation_gate_request(
        intent_id: str, work_id: str, gate_id: str, revision_hash: str,
        action_digest: str, projection: Mapping[str, Any],
        outcome: str) -> dict[str, Any]:
    responses = projection["responses"]
    visible = [
        f"{item['respondent_ref']}={item['outcome']}"
        for item in responses[:8]
    ]
    if len(responses) > len(visible):
        visible.append(f"+{len(responses) - len(visible)} more")
    response_summary = ", ".join(visible)
    return {
        "intent_id": intent_id,
        "gate_id": gate_id,
        "required": True,
        "revision_hash": revision_hash,
        "action_digest": action_digest,
        "target": work_id,
        "expected_base": None,
        "policy_version": "consultation-resolution.v1",
        "expires_at": None,
        "evidence_refs": [],
        "detail": (f"Selected outcome={outcome}; responses "
                   f"({len(responses)}): {response_summary}; "
                   f"response_set={projection['response_set_sha256']}"),
    }


def _resolution_digest(intent_id: str, work_id: str, revision_hash: str,
                       projection: Mapping[str, Any], outcome: str) -> str:
    return R.workflow_consultation_action_digest(
        intent_id, revision_hash, work_id, projection["policy_ref"],
        projection["policy_sha256"], projection["response_set_sha256"],
        outcome)


def _response_set_digest(responses: list[Mapping[str, Any]]) -> str:
    return C.content_hash({
        "schema": "ozagia.outcomes.consultation_response_set.v1",
        "responses": [{
            "event_ref": item["event_ref"],
            "response_id": item["response_id"],
            "respondent_ref": item["respondent_ref"],
            "outcome": item["outcome"],
            "observed_at_ms": item["observed_at_ms"],
        } for item in responses],
    })


def _validate_approved_consultation_gate(
        state: Any, intent_id: str, revision_hash: str, work_id: str,
        outcome: str, gate_id: str, decision_ref: str,
        action_digest: str, *, record_time: int | None) -> None:
    gate = state.gates.get(gate_id)
    if gate is None or gate.intent_id != intent_id:
        raise OutcomeNotFoundError("consultation resolution gate does not exist")
    gate_payload = gate.payload
    if (gate_payload.get("required") is not True
            or gate_payload.get("revision_hash") != revision_hash
            or gate_payload.get("target") != work_id
            or gate_payload.get("action_digest") != action_digest
            or gate_payload.get("policy_version")
            != "consultation-resolution.v1"):
        raise OutcomeStaleError(
            "gate does not approve this exact consultation outcome and response set")
    expires_at = gate_payload.get("expires_at")
    if (expires_at is not None and record_time is not None
            and record_time >= expires_at):
        raise OutcomeStaleError("consultation gate has expired")
    decision = state.decisions.get(decision_ref)
    if (decision is None or decision.intent_id != intent_id
            or decision.payload.get("gate_id") != gate_id
            or decision.payload.get("decision") != "approved"
            or decision.payload.get("revision_hash") != revision_hash
            or decision.payload.get("action_digest") != action_digest
            or decision.payload.get("target") != work_id
            or decision.payload.get("policy_version")
            != "consultation-resolution.v1"):
        raise OutcomeTransitionError(
            "consultation resolution requires an approved decision for its exact gate")
    latest = max(
        (item for item in state.decisions_for(intent_id)
         if item.payload.get("gate_id") == gate_id),
        key=lambda item: item.seq,
        default=None)
    if latest is None or latest.record_id != decision_ref:
        raise OutcomeStaleError("consultation gate approval is no longer the latest decision")


def _require_resolution_ready(state: Any, intent_id: str, work_id: str,
                              revision_hash: str) -> None:
    from . import state as S

    intent = state.intent(intent_id)
    if intent.state not in ("accepted", "running", "waiting_decision"):
        raise OutcomeTransitionError(
            f"intent is {intent.state}; consultation cannot resolve")
    if state.workflow_revision_hash.get(intent_id) != revision_hash:
        raise OutcomeStaleError("consultation workflow graph is not current")
    item = state.work.get(work_id)
    if (item is None or item.intent_id != intent_id
            or item.revision_hash != revision_hash
            or item.workflow_node is None
            or item.workflow_node.get("node_type") != "consultation"):
        raise OutcomeNotFoundError("consultation work item does not exist")
    if item.state != "queued":
        raise OutcomeTransitionError(
            f"consultation work is {item.state}; resolution is no longer eligible")
    if work_id in state.consultation_resolutions:
        raise OutcomeConflictError("consultation already has a resolution")
    if any(attempt.work_id == work_id
           for attempt in state.attempts_for(intent_id)):
        raise OutcomeTransitionError(
            "consultation work already has an attempt")
    if not S._workflow_branch_prerequisites_satisfied(state, item):
        raise OutcomeTransitionError(
            "consultation is waiting for a controlling branch selection")
    unresolved = S._unresolved_work_prerequisites(state, item)
    if unresolved:
        raise OutcomeTransitionError(
            "consultation prerequisites are not complete: "
            + ", ".join(unresolved))


def _responses_for_group(state: Any, intent_id: str, work_id: str,
                         revision_hash: str) -> list[dict[str, Any]]:
    responses: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    seen_respondents: set[str] = set()
    policy_key: tuple[str, str] | None = None
    for record in state.records:
        if (record.intent_id != intent_id
                or record.event != R.EVENT_APPENDED
                or record.payload.get("kind") != EVENT_KIND):
            continue
        data = record.payload.get("data")
        if not isinstance(data, Mapping) or data.get("schema") != SCHEMA:
            raise OutcomeValidationError("journaled consultation response is invalid")
        expected_fields = {
            "schema", "work_id", "revision_hash", "policy_ref", "policy",
            "policy_sha256", "response_id", "respondent_ref", "outcome",
            "observed_at_ms",
        }
        if set(data) != expected_fields:
            raise OutcomeValidationError(
                "journaled consultation response has unsupported or missing fields")
        row_work = R.identifier(data["work_id"], "work_id")
        row_revision = R._hash(data["revision_hash"], "revision_hash")
        if row_work != work_id or row_revision != revision_hash:
            continue
        revision = state.intent(intent_id).revision_for(row_revision)
        if revision is None:
            raise OutcomeStaleError("consultation response references unknown revision")
        policy = W.validate_consultation_policy(data["policy"])
        policy_ref = R.identifier(data["policy_ref"], "policy_ref")
        if policy_ref != policy["policy_ref"]:
            raise OutcomeValidationError("consultation policy reference is inconsistent")
        digest = _policy_digest(policy)
        if digest != R._hash(data["policy_sha256"], "policy_sha256"):
            raise OutcomeValidationError("consultation policy digest is invalid")
        response_id = R.identifier(data["response_id"], "response_id")
        respondent = R.identifier(data["respondent_ref"], "respondent_ref")
        outcome = R.identifier(data["outcome"], "outcome")
        if ("allowed_respondents" in policy
                and respondent not in policy["allowed_respondents"]):
            raise OutcomeValidationError(
                "journaled consultation response is not an allowed approver")
        if outcome not in policy["outcomes"]:
            raise OutcomeValidationError("journaled consultation outcome is invalid")
        observed = R.timestamp(data["observed_at_ms"], "observed_at_ms")
        idem = (f"consultation-response:{work_id}:{revision_hash}:"
                f"{response_id}")
        if record.idempotency_key != idem:
            raise OutcomeValidationError("consultation response idempotency key is invalid")
        if response_id in seen_ids or respondent in seen_respondents:
            raise OutcomeValidationError("journal contains duplicate consultation response")
        current_policy_key = (policy_ref, digest)
        if policy_key is not None and current_policy_key != policy_key:
            raise OutcomeValidationError("consultation policy changed within a revision")
        policy_key = current_policy_key
        node = _validate_historical_node(
            state, intent_id, work_id, revision_hash, policy_ref)
        _require_policy_approvers(policy, node)
        seen_ids.add(response_id)
        seen_respondents.add(respondent)
        responses.append({
            "response_id": response_id,
            "respondent_ref": respondent,
            "outcome": outcome,
            "observed_at_ms": observed,
            "policy": policy,
            "policy_ref": policy_ref,
            "policy_sha256": digest,
            "event_ref": record.record_id,
            "data": dict(data),
        })
        if len(responses) > MAX_RESPONSES_PER_CONSULTATION:
            raise OutcomeValidationError(
                "journaled consultation exceeds its response limit")
    return responses


def _validate_historical_node(state: Any, intent_id: str, work_id: str,
                              revision_hash: str, policy_ref: str
                              ) -> dict[str, Any]:
    matches = [record for record in state.records
               if record.intent_id == intent_id
               and record.event == R.WORKFLOW_GRAPH_SET
               and record.payload.get("revision_hash") == revision_hash]
    if not matches:
        raise OutcomeStaleError("consultation workflow graph is missing")
    graph_record = matches[0]
    nodes = graph_record.payload.get("nodes")
    if not isinstance(nodes, Mapping) or work_id not in nodes:
        raise OutcomeNotFoundError("consultation work item is not in the workflow graph")
    node = W.validate_workflow_node(nodes[work_id])
    _require_consultation_node(node, policy_ref)
    return node


def _require_consultation_node(node: Any, policy_ref: str) -> None:
    if not isinstance(node, Mapping) or node.get("node_type") != "consultation":
        raise OutcomeValidationError("responses require a consultation workflow node")
    if node.get("consultation_policy_ref") != policy_ref:
        raise OutcomeConflictError(
            "consultation policy ref does not match the workflow node")


def _require_policy_approvers(policy: Mapping[str, Any], node: Any) -> None:
    pinned = node.get("consultation_approvers") if isinstance(node, Mapping) else None
    configured = policy.get("allowed_respondents")
    if pinned is None:
        if configured is not None:
            raise OutcomeConflictError(
                "allowed consultation approvers must be pinned in the workflow node")
    elif configured != pinned:
        raise OutcomeConflictError(
            "consultation policy approvers do not match the workflow node")


def _policy_digest(policy: Mapping[str, Any]) -> str:
    encoded = json.dumps(policy, sort_keys=True, separators=(",", ":"),
                         ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
