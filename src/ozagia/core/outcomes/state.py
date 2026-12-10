"""Materialized outcome state and replay validation.

``replay_records`` is the only authority for what the journal means.  It walks
the hash chain in order and applies every record exactly once.  A record that
is malformed, names an unknown entity, breaks a transition or violates a
satisfaction rule aborts replay with :class:`OutcomeIntegrityError`; the store
fails closed rather than serving a partially applied history.
"""

from __future__ import annotations

import json
import hashlib
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping

from ozagia.core.contracts import content_hash

from . import records as R
from . import workflow_contracts as W
from . import quota as Q
from .study_protocol_v4 import (
    STAGE3_V5_EXACT_REVIEW_FILES,
    STAGE3_V5_EXACT_REVIEW_REQUEST,
    STAGE3_V6_LEGACY_EXACT_REVIEW_FILES,
    STAGE3_V6_EXACT_REVIEW_FILES,
    STAGE3_V6_EXACT_REVIEW_REQUEST,
    STAGE3_V7_EXACT_REVIEW_FILES,
    STAGE3_V7_EXACT_REVIEW_REQUEST,
    is_paired_study_version,
    study_protocol,
    validate_expertise_task_fit as _validate_v4_expertise_task_fit,
    validate_registration_for_replay as _validate_v4_registration_for_replay,
)
from .errors import (
    OutcomeConflictError,
    OutcomeError,
    OutcomeIntegrityError,
    OutcomeNotFoundError,
    OutcomeStaleError,
    OutcomeTransitionError,
    OutcomeUnsupportedError,
    OutcomeValidationError,
)


# ---------------------------------------------------------------------------
# Materialized entities
# ---------------------------------------------------------------------------


@dataclass
class IntentState:
    intent_id: str
    principal: str
    state: str
    created_at: int
    updated_at: int
    last_seq: int
    revisions: list[R.IntentRevision] = field(default_factory=list)
    conversation_ref: str | None = None
    outcome_ref: str | None = None
    decision_ref: str | None = None

    @property
    def current_revision(self) -> R.IntentRevision:
        return self.revisions[-1]

    @property
    def revision(self) -> int:
        return self.current_revision.revision

    @property
    def revision_hash(self) -> str:
        return self.current_revision.revision_hash

    def revision_for(self, digest: str) -> R.IntentRevision | None:
        for revision in self.revisions:
            if revision.revision_hash == digest:
                return revision
        return None

    def summary(self) -> dict[str, Any]:
        current = self.current_revision
        return {
            "intent_id": self.intent_id,
            "principal": self.principal,
            "state": self.state,
            "revision": current.revision,
            "revision_hash": current.revision_hash,
            "requested_outcome": current.requested_outcome,
            "criteria": list(current.criteria),
            "context_refs": list(current.context_refs),
            "project_ref": current.project_ref,
            "interpretation": current.interpretation,
            "conversation_ref": self.conversation_ref,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "last_seq": self.last_seq,
            "revision_count": len(self.revisions),
            "outcome_ref": self.outcome_ref,
            "decision_ref": self.decision_ref,
        }


@dataclass
class WorkItem:
    work_id: str
    intent_id: str
    revision: int
    revision_hash: str
    title: str
    kind: str
    state: str
    project_ref: str | None
    context_refs: list[str]
    details: dict[str, Any]
    created_at: int
    updated_at: int
    last_seq: int
    stale_reason: str | None = None
    stale_reference: str | None = None
    closed_at: int | None = None
    depends_on: list[str] = field(default_factory=list)
    workflow_node: dict[str, Any] | None = None
    ever_started: bool = False
    project_link_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "work_id": self.work_id,
            "intent_id": self.intent_id,
            "revision": self.revision,
            "revision_hash": self.revision_hash,
            "title": self.title,
            "kind": self.kind,
            "state": self.state,
            "project_ref": self.project_ref,
            "project_link_id": self.project_link_id,
            "context_refs": list(self.context_refs),
            "details": dict(self.details),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "last_seq": self.last_seq,
            "stale_reason": self.stale_reason,
            "stale_reference": self.stale_reference,
            "closed_at": self.closed_at,
            "depends_on": list(self.depends_on),
            "workflow_node": (dict(self.workflow_node)
                              if self.workflow_node is not None else None),
            "ever_started": self.ever_started,
        }


@dataclass
class Attempt:
    attempt_id: str
    intent_id: str
    work_id: str
    revision: int
    revision_hash: str
    state: str
    outcome: str | None
    worker_ref: str | None
    assignment_ref: str | None
    baseline_ref: str | None
    lease_generation: int | str
    lease_ref: str | None
    created_at: int
    started_at: int | None
    finished_at: int | None
    detail: str | None
    evidence_refs: list[str]
    last_seq: int
    finish_record_id: str | None = None
    expertise_pins: list[dict[str, Any]] = field(default_factory=list)
    project_link_id: str | None = None
    quota_reservation_id: str | None = None
    study_claim: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        result = {
            "attempt_id": self.attempt_id,
            "intent_id": self.intent_id,
            "work_id": self.work_id,
            "revision": self.revision,
            "revision_hash": self.revision_hash,
            "state": self.state,
            "outcome": self.outcome,
            "worker_ref": self.worker_ref,
            "assignment_ref": self.assignment_ref,
            "baseline_ref": self.baseline_ref,
            "lease_generation": self.lease_generation,
            "lease_ref": self.lease_ref,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "detail": self.detail,
            "evidence_refs": list(self.evidence_refs),
            "last_seq": self.last_seq,
            "finish_record_id": self.finish_record_id,
            "expertise_pins": [dict(item) for item in self.expertise_pins],
            "project_link_id": self.project_link_id,
            "quota_reservation_id": self.quota_reservation_id,
        }
        if self.study_claim is not None:
            result["study_claim"] = dict(self.study_claim)
        return result


@dataclass
class ReservedRecord:
    """A typed Gate, Decision, Evidence, Effect or Outcome payload."""

    record_id: str
    seq: int
    timestamp: int
    actor: str
    intent_id: str
    payload: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        result = dict(self.payload)
        result.update({
            "record_id": self.record_id,
            "seq": self.seq,
            "timestamp": self.timestamp,
            "actor": self.actor,
            "intent_id": self.intent_id,
        })
        return result


# ---------------------------------------------------------------------------
# Replay
# ---------------------------------------------------------------------------


def replay_records(records: Iterable[R.OutcomeRecord]) -> OutcomeState:
    """Validate the hash chain and transitions, then return materialized state."""
    state = OutcomeState()
    expected_prev: str | None = None
    for index, item in enumerate(records):
        record = item if isinstance(item, R.OutcomeRecord) else R.OutcomeRecord.from_dict(item)
        if index == 0 and record.seq != 1:
            raise OutcomeIntegrityError(
                "the outcome journal does not begin at sequence 1")
        if record.seq != state.cursor + 1:
            raise OutcomeIntegrityError(
                f"outcome journal sequence gap before {record.seq}; "
                f"expected {state.cursor + 1}")
        if record.prev_hash != expected_prev:
            raise OutcomeIntegrityError(
                f"outcome record {record.record_id} has a broken previous "
                "hash")
        try:
            state.apply(record)
        except OutcomeError as exc:
            raise OutcomeIntegrityError(
                f"outcome record {record.seq} ({record.event}) cannot be "
                f"replayed: {exc}") from exc
        expected_prev = record.record_hash
    return state


class OutcomeState:
    """Materialized view of one canonical journal."""

    def __init__(self) -> None:
        self.records: list[R.OutcomeRecord] = []
        self.intents: dict[str, IntentState] = {}
        self.work: dict[str, WorkItem] = {}
        # Durable nonterminal stop/revocation requests keyed by their request
        # record ID. The projection remains present after replay/reopen.
        self.cancellation_requests: dict[str, ReservedRecord] = {}
        self.workflow_edges: dict[str, list[dict[str, Any]]] = {}
        self.workflow_revision_hash: dict[str, str] = {}
        self.branch_selections: dict[str, ReservedRecord] = {}
        self.consultation_resolutions: dict[str, ReservedRecord] = {}
        self.attempts: dict[str, Attempt] = {}
        self.gates: dict[str, ReservedRecord] = {}
        self.decisions: dict[str, ReservedRecord] = {}
        self.evidence: dict[str, ReservedRecord] = {}
        self.effects: dict[str, ReservedRecord] = {}
        self.outcomes: dict[str, ReservedRecord] = {}
        self.project_links: dict[str, ReservedRecord] = {}
        # Link IDs are never reusable, including after unlinking. This keeps
        # delayed/stale unlink requests from targeting a later association.
        self.project_link_ids: set[str] = set()
        self.project_scope_epochs: dict[str, int] = {}
        self.project_scopes: dict[str, ReservedRecord] = {}
        self.project_scope_history: dict[tuple[str, int], ReservedRecord] = {}
        self.backend_mappings: dict[str, ReservedRecord] = {}
        self.backend_conflicts: dict[str, ReservedRecord] = {}
        self.quota_reservations: dict[str, ReservedRecord] = {}
        self.quota_settlements: dict[str, ReservedRecord] = {}
        self.quota_window_latest: dict[str, dict[str, Any]] = {}
        self.inference_authorizations: dict[str, ReservedRecord] = {}
        self.inference_requests: dict[str, ReservedRecord] = {}
        self.inference_receipts: dict[str, ReservedRecord] = {}
        self.expertise_definitions: dict[tuple[str, str, int], ReservedRecord] = {}
        self.expertise_activation_latest: dict[tuple[str, str, int], ReservedRecord] = {}
        self.study_registrations: dict[str, ReservedRecord] = {}
        self.study_packet_releases: dict[tuple[str, str], ReservedRecord] = {}
        self.study_scores: dict[tuple[str, str, str], ReservedRecord] = {}
        self.study_preclaim_failures: dict[tuple[str, str, str, str], ReservedRecord] = {}
        self.idempotency: dict[str, R.OutcomeRecord] = {}
        self.record_ids: set[str] = set()
        self.cursor = 0

    # -- lookups ---------------------------------------------------------

    def intent(self, intent_id: str) -> IntentState:
        intent = self.intents.get(intent_id)
        if intent is None:
            raise OutcomeNotFoundError(f"intent {intent_id!r} does not exist")
        return intent

    def revision(self, intent_id: str, digest: str) -> R.IntentRevision:
        intent = self.intent(intent_id)
        revision = intent.revision_for(digest)
        if revision is None:
            raise OutcomeNotFoundError(
                f"intent {intent_id!r} has no revision {digest!r}")
        return revision

    def work_for(self, intent_id: str) -> list[WorkItem]:
        return sorted(
            (item for item in self.work.values()
             if item.intent_id == intent_id),
            key=lambda item: (item.created_at, item.last_seq, item.work_id))

    def attempts_for(self, intent_id: str) -> list[Attempt]:
        return sorted(
            (item for item in self.attempts.values()
             if item.intent_id == intent_id),
            key=lambda item: (item.created_at, item.last_seq, item.attempt_id))

    def decisions_for(self, intent_id: str) -> list[ReservedRecord]:
        return _reserved_for(self.decisions, intent_id)

    def outcomes_for(self, intent_id: str,
                     revision_hash: str | None = None,
                     status: str | None = None) -> list[ReservedRecord]:
        items = [
            item for item in _reserved_for(self.outcomes, intent_id)
            if (revision_hash is None
                or item.payload.get("revision_hash") == revision_hash)
            and (status is None or item.payload.get("status") == status)
        ]
        return sorted(items, key=lambda item: item.seq)

    def project_links_for(self, intent_id: str) -> list[ReservedRecord]:
        return sorted(
            (item for item in self.project_links.values()
             if item.intent_id == intent_id),
            key=lambda item: (item.seq, item.record_id))

    def backend_mappings_for(self, intent_id: str) -> list[ReservedRecord]:
        active_projects = {
            item.payload.get("project_id")
            for item in self.project_links.values()
            if item.intent_id == intent_id
        }
        return sorted(
            (item for item in self.backend_mappings.values()
             if item.intent_id == intent_id
             and item.payload.get("project_id") in active_projects),
            key=lambda item: (item.seq, item.record_id))

    def backend_conflicts_for(self, intent_id: str) -> list[ReservedRecord]:
        active_projects = {
            item.payload.get("project_id")
            for item in self.project_links.values()
            if item.intent_id == intent_id
        }
        active_mappings = {
            item.payload.get("mapping_id")
            for item in self.backend_mappings.values()
            if item.intent_id == intent_id
            and item.payload.get("project_id") in active_projects
        }
        return sorted(
            (item for item in self.backend_conflicts.values()
             if item.intent_id == intent_id
             and item.payload.get("mapping_id") in active_mappings),
            key=lambda item: (item.seq, item.record_id))

    # -- apply -----------------------------------------------------------

    def apply(self, record: R.OutcomeRecord) -> None:
        """Apply one envelope, validating sequence and transitions."""
        if record.seq != self.cursor + 1:
            raise OutcomeIntegrityError(
                f"record sequence {record.seq} does not follow {self.cursor}")
        if record.record_id in self.record_ids:
            raise OutcomeIntegrityError(
                f"duplicate outcome record id {record.record_id!r}")
        if record.idempotency_key in self.idempotency:
            raise OutcomeConflictError(
                f"duplicate idempotency key {record.idempotency_key!r}")
        handler = _HANDLERS.get(record.event)
        if handler is None:
            raise OutcomeUnsupportedError(
                f"unsupported outcome event {record.event!r}")
        handler(self, record)
        self.records.append(record)
        self.record_ids.add(record.record_id)
        self.idempotency[record.idempotency_key] = record
        self.cursor = record.seq
        if (record.event == R.EVENT_APPENDED
                and record.payload.get("kind") in {
                    "calendar.notification_intended",
                    "calendar.notification_result",
                    "calendar.notification_reconciled"}):
            from .calendar_notifications import validate_notification_event
            validate_notification_event(
                self, record.intent_id, record.payload["kind"],
                record.payload.get("data", {}), record)
        intent = self.intents.get(record.intent_id)
        if intent is not None:
            intent.updated_at = max(intent.updated_at, record.timestamp)
            intent.last_seq = record.seq

    # -- satisfaction ----------------------------------------------------

    def resolve_satisfaction(
            self, intent: IntentState, *,
            outcome_ref: str | None = None) -> tuple[ReservedRecord,
                                                    ReservedRecord]:
        """Find an eligible Outcome and its approved Decision.

        The current intent revision must match.  A valid outcome carries at
        least one evidence reference and points at an approved decision for
        the same revision.  S1-B records those immutable records; this method
        only checks the binding.
        """
        current = intent.revision_hash
        if outcome_ref is not None:
            outcome = self.outcomes.get(outcome_ref)
            if outcome is None or outcome.intent_id != intent.intent_id:
                raise OutcomeTransitionError(
                    f"outcome {outcome_ref!r} does not exist for this intent")
        else:
            candidates = self.outcomes_for(
                intent.intent_id, revision_hash=current, status="satisfied")
            if not candidates:
                raise OutcomeTransitionError(
                    "satisfied requires a recorded outcome for the current "
                    "revision")
            outcome = candidates[-1]
        payload = outcome.payload
        if payload.get("status") != "satisfied":
            raise OutcomeTransitionError(
                "satisfied requires an outcome whose status is 'satisfied'")
        if payload.get("revision_hash") != current:
            raise OutcomeStaleError(
                "the outcome is bound to a different intent revision")
        evidence = payload.get("evidence_refs") or []
        if not evidence:
            raise OutcomeTransitionError(
                "satisfied requires recorded evidence references")
        decision_ref = payload.get("decision_ref")
        if not isinstance(decision_ref, str) or not decision_ref:
            raise OutcomeTransitionError(
                "satisfied requires an approved decision reference")
        decision = self.decisions.get(decision_ref)
        if decision is None:
            raise OutcomeTransitionError(
                f"decision {decision_ref!r} does not exist")
        if decision.intent_id != intent.intent_id:
            raise OutcomeTransitionError(
                "the decision belongs to a different intent")
        if decision.payload.get("revision_hash") != current:
            raise OutcomeStaleError(
                "the decision is bound to a different intent revision")
        if decision.payload.get("decision") != "approved":
            raise OutcomeTransitionError(
                "satisfied requires an approved decision")
        return outcome, decision


# ---------------------------------------------------------------------------
# Apply handlers
# ---------------------------------------------------------------------------


def _payload(record: R.OutcomeRecord, schema: str) -> dict[str, Any]:
    return R._payload_schema(record.payload, schema)


def _at(record: R.OutcomeRecord) -> int:
    return record.timestamp


def _apply_intent_submitted(state: OutcomeState,
                            record: R.OutcomeRecord) -> None:
    payload = _payload(record, R.REVISION_SCHEMA)
    if record.intent_id in state.intents:
        raise OutcomeConflictError(
            f"intent {record.intent_id!r} already exists")
    revision = R.IntentRevision.from_payload(
        payload, record_id=record.record_id, created_at=record.timestamp)
    if revision.intent_id != record.intent_id:
        raise OutcomeValidationError(
            "revision intent_id does not match the envelope")
    if revision.revision != 1 or revision.parent is not None:
        raise OutcomeValidationError(
            "the first intent revision must be 1 with a null parent")
    intent = IntentState(
        intent_id=record.intent_id,
        principal=revision.principal,
        state="accepted",
        created_at=record.timestamp,
        updated_at=record.timestamp,
        last_seq=record.seq,
        revisions=[revision],
        conversation_ref=revision.conversation_ref,
    )
    state.intents[intent.intent_id] = intent


def _apply_intent_revised(state: OutcomeState,
                          record: R.OutcomeRecord) -> None:
    payload = _payload(record, R.REVISION_SCHEMA)
    intent = state.intent(record.intent_id)
    if intent.state in R.TERMINAL_INTENT_STATES:
        raise OutcomeTransitionError(
            f"intent is {intent.state}; a revision cannot follow")
    revision = R.IntentRevision.from_payload(
        payload, record_id=record.record_id, created_at=record.timestamp)
    current = intent.current_revision
    if revision.intent_id != intent.intent_id:
        raise OutcomeValidationError(
            "revision intent_id does not match the envelope")
    if revision.revision != current.revision + 1:
        raise OutcomeValidationError(
            f"revision must be {current.revision + 1}, "
            f"got {revision.revision}")
    if revision.parent != current.revision_hash:
        raise OutcomeStaleError(
            "revision parent does not match the current revision")
    if intent.revision_for(revision.revision_hash) is not None:
        raise OutcomeConflictError("revision already exists")
    intent.revisions.append(revision)


def _apply_intent_transitioned(state: OutcomeState,
                               record: R.OutcomeRecord) -> None:
    payload = _payload(record, R.INTENT_TRANSITION_SCHEMA)
    intent = state.intent(record.intent_id)
    from_state = R.text(payload.get("from_state"), "from_state",
                        limit=R.MAX_SHORT)
    to_state = R.text(payload.get("to_state"), "to_state", limit=R.MAX_SHORT)
    assert from_state is not None and to_state is not None
    if from_state != intent.state:
        raise OutcomeStaleError(
            f"intent is {intent.state}, not {from_state}")
    allowed = R.INTENT_TRANSITIONS.get(from_state, frozenset())
    if to_state not in allowed:
        raise OutcomeTransitionError(
            f"intent cannot move from {from_state} to {to_state}")
    outcome_ref = payload.get("outcome_ref")
    decision_ref = payload.get("decision_ref")
    if to_state == "satisfied":
        outcome, decision = state.resolve_satisfaction(
            intent, outcome_ref=outcome_ref if isinstance(outcome_ref, str)
            else None)
        if outcome_ref != outcome.record_id:
            raise OutcomeValidationError(
                "the transition outcome_ref does not name the resolved "
                "outcome")
        if decision_ref != decision.record_id:
            raise OutcomeValidationError(
                "the transition decision_ref does not name the resolved "
                "decision")
        intent.outcome_ref = outcome.record_id
        intent.decision_ref = decision.record_id
    elif outcome_ref is not None:
        outcome = state.outcomes.get(str(outcome_ref))
        if outcome is None or outcome.intent_id != intent.intent_id:
            raise OutcomeValidationError(
                "the transition names an unknown outcome")
        intent.outcome_ref = outcome.record_id
    intent.state = to_state


def _apply_work_added(state: OutcomeState, record: R.OutcomeRecord) -> None:
    payload = _payload(record, R.WORK_SCHEMA)
    intent = state.intent(record.intent_id)
    work_id = R.identifier(payload.get("work_id"), "work_id")
    revision_hash = R._hash(payload.get("revision_hash"), "revision_hash")
    revision = state.revision(intent.intent_id, revision_hash)
    if state.workflow_revision_hash.get(intent.intent_id) == revision_hash:
        raise OutcomeConflictError(
            "work cannot be added after the workflow graph is set for this revision")
    revision_number = R.integer(payload.get("revision"), "revision", minimum=1)
    if revision_number != revision.revision:
        raise OutcomeValidationError(
            "work revision number does not match its revision hash")
    state_value = R.text(payload.get("state"), "state", limit=64)
    if state_value != "queued":
        raise OutcomeValidationError("new work must be queued")
    if work_id in state.work:
        raise OutcomeConflictError(f"work item {work_id!r} already exists")
    title = R.text(payload.get("title"), "title", limit=R.MAX_SHORT)
    kind = R.text(payload.get("kind"), "kind", limit=R.MAX_SHORT)
    assert title is not None and kind is not None
    project = R.ref(payload.get("project_ref"), "project_ref",
                    required=False)
    project_link_id = R.ref(
        payload.get("project_link_id"), "project_link_id", required=False)
    if project_link_id is not None:
        link = state.project_links.get(project_link_id)
        if (project is None or link is None or link.intent_id != intent.intent_id
                or link.payload.get("project_id") != project):
            raise OutcomeValidationError(
                "work project link must be active and match its project")
    contexts = R.ref_list(payload.get("context_refs"), "context_refs")
    details = R.canonical_payload(payload.get("details") or {}, "details")
    raw_dependencies = payload.get("depends_on", [])
    dependencies = R.ref_list(raw_dependencies, "depends_on")
    if len(dependencies) != len(raw_dependencies or []):
        raise OutcomeValidationError("depends_on contains duplicate work IDs")
    for dependency_id in dependencies:
        R.identifier(dependency_id, "depends_on item")
        dependency = state.work.get(dependency_id)
        if dependency is None or dependency.intent_id != intent.intent_id:
            raise OutcomeValidationError(
                "work dependencies must name existing items in the same intent")
        if dependency.revision_hash != revision.revision_hash:
            raise OutcomeValidationError(
                "work dependencies must use the same intent revision")
    if work_id in dependencies:
        raise OutcomeValidationError("work item cannot depend on itself")
    state.work[work_id] = WorkItem(
        work_id=work_id, intent_id=intent.intent_id,
        revision=revision.revision, revision_hash=revision.revision_hash,
        title=title, kind=kind, state="queued", project_ref=project,
        project_link_id=project_link_id,
        context_refs=contexts, details=details, created_at=_at(record),
        updated_at=_at(record), last_seq=record.seq,
        depends_on=dependencies)


def _apply_workflow_graph_set(state: OutcomeState,
                              record: R.OutcomeRecord) -> None:
    payload = _payload(record, R.WORKFLOW_GRAPH_SCHEMA)
    intent = state.intent(record.intent_id)
    if payload.get("intent_id") != intent.intent_id:
        raise OutcomeValidationError(
            "workflow graph intent_id does not match record")
    revision_hash = R._hash(payload.get("revision_hash"), "revision_hash")
    if revision_hash != intent.revision_hash:
        raise OutcomeStaleError(
            "workflow graph must target the current intent revision")
    if state.workflow_revision_hash.get(intent.intent_id) == revision_hash:
        raise OutcomeConflictError(
            "workflow graph is immutable for this intent revision")
    raw_nodes = payload.get("nodes")
    raw_edges = payload.get("edges")
    if not isinstance(raw_nodes, Mapping):
        raise OutcomeValidationError("workflow graph nodes must be an object")
    items = [item for item in state.work_for(intent.intent_id)
             if item.revision_hash == revision_hash]
    if set(raw_nodes) != {item.work_id for item in items}:
        raise OutcomeValidationError(
            "workflow graph must describe every work item for this intent")
    candidate_nodes = []
    for item in items:
        descriptor = W.validate_workflow_node(raw_nodes[item.work_id])
        candidate_nodes.append({"work_id": item.work_id,
                                "intent_id": item.intent_id,
                                "workflow_node": descriptor})
    graph = W.validate_workflow_graph(
        candidate_nodes, raw_edges, intent_id=intent.intent_id)
    for item in items:
        item.workflow_node = graph["nodes"][item.work_id]["workflow_node"]
    state.workflow_edges[intent.intent_id] = graph["edges"]
    state.workflow_revision_hash[intent.intent_id] = revision_hash


def _apply_workflow_branch_selected(state: OutcomeState,
                                    record: R.OutcomeRecord) -> None:
    payload = _payload(record, R.WORKFLOW_BRANCH_SELECTION_SCHEMA)
    intent = state.intent(record.intent_id)
    if intent.state not in ("accepted", "running", "waiting_decision"):
        raise OutcomeTransitionError(
            f"intent is {intent.state}; branch selection is not eligible")
    branch_id = R.identifier(payload.get("branch_id"), "branch_id")
    outcome = R.identifier(payload.get("outcome"), "outcome")
    revision_hash = R._hash(payload.get("revision_hash"), "revision_hash")
    if revision_hash != intent.revision_hash:
        raise OutcomeStaleError("branch selection targets a stale revision")
    if state.workflow_revision_hash.get(intent.intent_id) != revision_hash:
        raise OutcomeStaleError("branch selection has no current workflow graph")
    branch = state.work.get(branch_id)
    if (branch is None or branch.intent_id != intent.intent_id
            or branch.revision_hash != revision_hash
            or branch.workflow_node is None
            or branch.workflow_node.get("node_type") != "branch"):
        raise OutcomeNotFoundError("branch node does not exist in this revision")
    if branch_id in state.branch_selections:
        raise OutcomeConflictError("branch already has a recorded selection")
    if branch.state != "queued":
        raise OutcomeTransitionError("branch work must still be queued")
    if any(attempt.work_id == branch_id
           for attempt in state.attempts_for(intent.intent_id)):
        raise OutcomeTransitionError("branch work already has an attempt")

    if not _workflow_branch_prerequisites_satisfied(state, branch):
        raise OutcomeTransitionError(
            "branch node is waiting for its controlling branch decisions")
    unresolved_dependencies = _unresolved_work_prerequisites(state, branch)
    if unresolved_dependencies:
        raise OutcomeTransitionError(
            "branch node prerequisites are not complete: "
            + ", ".join(unresolved_dependencies))

    selected = W.selected_branch_children(branch.workflow_node, outcome)
    skipped = _branch_children_skipped_after_selection(
        state, branch_id, outcome)
    raw_selected = R.ref_list(payload.get("selected_children"),
                              "selected_children")
    raw_skipped = R.ref_list(payload.get("skipped_children"),
                             "skipped_children")
    if raw_selected != selected or raw_skipped != skipped:
        raise OutcomeValidationError(
            "branch selection children do not match the declared graph")

    gate_id = R.identifier(payload.get("gate_id"), "gate_id")
    gate = state.gates.get(gate_id)
    if gate is None or gate.intent_id != intent.intent_id:
        raise OutcomeNotFoundError("branch selection gate does not exist")
    gate_payload = gate.payload
    if (gate_payload.get("required") is not True
            or gate_payload.get("revision_hash") != revision_hash
            or gate_payload.get("target") != branch_id
            or gate_payload.get("action_digest")
            != R.workflow_branch_action_digest(
                intent.intent_id, revision_hash, branch_id, outcome)):
        raise OutcomeStaleError(
            "gate does not approve this exact branch outcome")
    expires_at = gate_payload.get("expires_at")
    if expires_at is not None and record.timestamp >= expires_at:
        raise OutcomeStaleError("branch selection gate has expired")

    decision_ref = R.ref(payload.get("decision_ref"), "decision_ref")
    decision = state.decisions.get(decision_ref)
    if (decision is None or decision.intent_id != intent.intent_id
            or decision.payload.get("gate_id") != gate_id
            or decision.payload.get("decision") != "approved"
            or decision.payload.get("revision_hash") != revision_hash
            or decision.payload.get("action_digest")
            != gate_payload.get("action_digest")
            or decision.payload.get("target") != branch_id):
        raise OutcomeTransitionError(
            "branch selection requires an approved decision for its exact gate")
    latest = max(
        (item for item in state.decisions_for(intent.intent_id)
         if item.payload.get("gate_id") == gate_id),
        key=lambda item: item.seq,
        default=None)
    if latest is None or latest.record_id != decision_ref:
        raise OutcomeStaleError("branch approval is no longer the latest decision")

    direct_children = {
        child_id
        for edge in state.workflow_edges.get(intent.intent_id, [])
        if (edge.get("edge_type") == "branch_outcome"
                and edge.get("parent_id") == branch_id)
        for child_id in (edge["child_id"],)
    }
    for child_id in direct_children:
        child = state.work.get(child_id)
        if (child is None or child.intent_id != intent.intent_id
                or child.revision_hash != revision_hash
                or child.state != "queued"):
            raise OutcomeTransitionError(
                "branch children must still be queued in the current revision")
        if any(attempt.work_id == child_id
               for attempt in state.attempts_for(intent.intent_id)):
            raise OutcomeTransitionError(
                "branch child already has an attempt")

    timestamp = _at(record)
    branch.state = "completed"
    branch.closed_at = timestamp
    branch.updated_at = max(branch.updated_at, timestamp)
    branch.last_seq = record.seq
    for child_id in skipped:
        child = state.work[child_id]
        child.state = "skipped"
        child.closed_at = timestamp
        child.updated_at = max(child.updated_at, timestamp)
        child.last_seq = record.seq
    state.branch_selections[branch_id] = _reserved(record, payload)


def _apply_workflow_consultation_resolved(
        state: OutcomeState, record: R.OutcomeRecord) -> None:
    from .consultations import apply_resolution_event

    apply_resolution_event(state, record)


def _apply_work_transitioned(state: OutcomeState,
                             record: R.OutcomeRecord) -> None:
    payload = _payload(record, R.WORK_TRANSITION_SCHEMA)
    intent = state.intent(record.intent_id)
    work_id = R.identifier(payload.get("work_id"), "work_id")
    item = state.work.get(work_id)
    if item is None or item.intent_id != intent.intent_id:
        raise OutcomeNotFoundError(f"work item {work_id!r} does not exist")
    if item.details.get("study_protocol_version") in {5, 6, 7} and record.event == R.WORK_TRANSITIONED:
        raise OutcomeTransitionError("paired-study work requires its versioned lifecycle")
    if any(request.intent_id == intent.intent_id
           and request.payload.get("work_id") == work_id
           and request.payload.get("status") == "pending"
           for request in state.cancellation_requests.values()):
        raise OutcomeTransitionError(
            "work cannot transition while its cancellation request is pending")
    from_state = R.text(payload.get("from_state"), "from_state",
                        limit=64)
    to_state = R.text(payload.get("to_state"), "to_state", limit=64)
    assert from_state is not None and to_state is not None
    if from_state != item.state:
        raise OutcomeStaleError(
            f"work {work_id!r} is {item.state}, not {from_state}")
    allowed = R.WORK_TRANSITIONS.get(from_state, frozenset())
    if to_state not in allowed:
        raise OutcomeTransitionError(
            f"work cannot move from {from_state} to {to_state}")
    reason = R.detail_text(payload.get("reason"), "reason")
    reference = R.ref(
        payload.get("revision_ref"), "revision_ref", required=False)
    if record.event == R.WORK_STALE:
        if from_state != "queued" or to_state != "stale":
            raise OutcomeTransitionError(
                "work.stale may only move queued work to stale")
        if not reason:
            raise OutcomeValidationError(
                "work.stale requires a reason")
        item.stale_reason = reason
        item.stale_reference = reference
    elif to_state == "stale":
        raise OutcomeTransitionError(
            "stale work must be recorded with a work.stale event")
    item.state = to_state
    if to_state == "running":
        item.ever_started = True
    item.updated_at = max(item.updated_at, _at(record))
    item.last_seq = record.seq


def _apply_study_work_skipped(state: OutcomeState,
                              record: R.OutcomeRecord) -> None:
    """Replay an atomic, evidence-bound study skip without fabricating a gate."""
    payload = _payload(record, R.STUDY_WORK_SKIPPED_SCHEMA)
    state.intent(record.intent_id)
    if set(payload) != {"schema", "study_id", "static_manifest_sha256",
                        "registration_evidence_ref", "registration_intent_id",
                        "targets", "request_hash"}:
        raise OutcomeValidationError("study skip payload has unexpected fields")
    study_id = R.identifier(payload.get("study_id"), "study_id")
    manifest = R._hash(payload.get("static_manifest_sha256"),
                       "static_manifest_sha256")
    registration = state.evidence.get(R.ref(
        payload.get("registration_evidence_ref"), "registration_evidence_ref"))
    if registration is None or registration.payload.get("source") != "study_registration_committed":
        raise OutcomeTransitionError("study skip requires a committed registration evidence record")
    try:
        registration_detail = json.loads(registration.payload.get("detail") or "{}")
    except (TypeError, json.JSONDecodeError):
        raise OutcomeValidationError("study registration evidence detail is malformed") from None
    if (registration.intent_id != record.intent_id
            or payload.get("registration_intent_id") != record.intent_id
            or registration_detail.get("study_id") != study_id
            or registration_detail.get("static_manifest_sha256") != manifest
            or registration_detail.get("status") != "committed"
            or not isinstance(registration_detail.get("planned_works"), list)
            or not R._hash(registration_detail.get("registration_artifact_sha256"),
                           "registration_artifact_sha256")
            or f"study/sha256/{registration_detail.get('registration_artifact_sha256')}" not in registration.payload.get("refs", [])):
        raise OutcomeTransitionError("study registration evidence does not match this skip")
    canonical_registration = state.study_registrations.get(study_id)
    if canonical_registration is None or canonical_registration.record_id != registration.record_id:
        raise OutcomeTransitionError("study skip requires the dedicated registration commit event")
    targets = payload.get("targets")
    if not isinstance(targets, list) or not targets or len(targets) > 2:
        raise OutcomeValidationError("study skip must name one or two planned works")
    seen: set[str] = set()
    resolved: list[WorkItem] = []
    for target in targets:
        if not isinstance(target, dict) or set(target) != {
                "intent_id", "work_id", "revision_hash", "case_token",
                "condition", "reason", "gate_evidence_ref",
                "predecessor_attempt_id", "predecessor_evidence_ref",
                "runtime_binding_evidence_ref"}:
            raise OutcomeValidationError("study skip target fields are malformed")
        target_intent_id = R.identifier(target["intent_id"], "intent_id")
        work_id = R.identifier(target["work_id"], "work_id")
        if work_id in seen:
            raise OutcomeValidationError("study skip cannot repeat a work item")
        seen.add(work_id)
        intent = state.intent(target_intent_id)
        revision_hash = R._hash(target["revision_hash"], "revision_hash")
        if revision_hash != intent.revision_hash:
            raise OutcomeStaleError("study skip target intent revision is stale")
        item = state.work.get(work_id)
        if item is None or item.intent_id != target_intent_id:
            raise OutcomeNotFoundError("study skip target work does not exist")
        if item.state != "queued" or item.revision_hash != revision_hash:
            raise OutcomeTransitionError("study skip target must be current queued work")
        if any(attempt.intent_id == target_intent_id
               and attempt.work_id == work_id for attempt in state.attempts.values()):
            raise OutcomeTransitionError("study skip target already has an attempt")
        if (item.details.get("study_id") != study_id
                or item.details.get("study_protocol_version")
                != canonical_registration.payload["registration"]["protocol_version"]
                or item.details.get("case_token") != target["case_token"]
                or item.details.get("phase") != "phase2"
                or item.details.get("condition") != target["condition"]):
            raise OutcomeTransitionError("study skip target is outside the committed registration")
        planned_match = any(
            isinstance(planned, dict)
            and planned.get("intent_id") == target_intent_id
            and planned.get("work_id") == work_id
            and planned.get("revision_hash") == revision_hash
            and planned.get("case_token") == target["case_token"]
            and planned.get("condition") == target["condition"]
            for planned in registration_detail["planned_works"])
        if not planned_match:
            raise OutcomeTransitionError("study skip target is not frozen in registration")
        reason = target["reason"]
        if reason == "phase1_not_accepted":
            if target["predecessor_attempt_id"] is not None or target["predecessor_evidence_ref"] is not None:
                raise OutcomeValidationError("Phase 1 rejection skip cannot name a Phase 2 predecessor")
            source_row = next((planned for planned in registration_detail["planned_works"]
                               if planned.get("case_token") == target["case_token"]
                               and planned.get("phase") == "phase1"
                               and planned.get("condition") == "source"), None)
            if source_row is None:
                raise OutcomeTransitionError("registered case has no Phase 1 source row")
            gate = state.evidence.get(R.ref(target["gate_evidence_ref"], "gate_evidence_ref"))
            if (gate is None or gate.intent_id != source_row["intent_id"]
                    or gate.payload.get("source") != "study_phase1_review"
                    or gate.payload.get("revision_hash") != source_row["revision_hash"]):
                raise OutcomeTransitionError("Phase 1 skip requires a Phase 1 review evidence record")
            try:
                review = json.loads(gate.payload.get("detail") or "{}")
            except (TypeError, json.JSONDecodeError):
                raise OutcomeValidationError("Phase 1 review evidence detail is malformed") from None
            source_attempt_id = review.get("phase1_attempt_id")
            source_attempt = state.attempts.get(source_attempt_id)
            if (source_row is None or source_attempt is None
                    or source_attempt.intent_id != source_row.get("intent_id")
                    or source_attempt.work_id != source_row.get("work_id")
                    or source_attempt.revision_hash != source_row.get("revision_hash")
                    or source_attempt.state != "terminal"
                    or source_attempt.outcome != "succeeded"
                    or review.get("source_revision_id_sha256") != source_row.get("revision_hash")):
                raise OutcomeTransitionError("Phase 1 rejection is not bound to its successful source attempt")
            if review.get("study_id") != study_id or review.get("case_token") != target["case_token"] or review.get("verdict") != "rejected":
                raise OutcomeTransitionError("Phase 1 review evidence does not authorize this skip")
            review_digest = R._hash(review.get("review_record_sha256"),
                                    "review_record_sha256")
            report_digest = R._hash(review.get("report_sha256"),
                                    "report_sha256")
            output_digest = R._hash(review.get("output_sha256"),
                                    "output_sha256")
            output_refs = [state.evidence.get(ref)
                           for ref in gate.payload.get("refs", [])
                           if state.evidence.get(ref) is not None
                           and state.evidence[ref].payload.get("source") == "model_output"]
            if (gate.payload.get("artifact_digest") != review_digest
                    or f"study/sha256/{review_digest}" not in gate.payload.get("refs", [])
                    or f"study/sha256/{report_digest}" not in gate.payload.get("refs", [])
                    or len(output_refs) != 1
                    or output_refs[0].payload.get("artifact_digest") != output_digest
                    or output_refs[0].payload.get("revision_hash") != source_row["revision_hash"]
                    or output_refs[0].record_id not in source_attempt.evidence_refs
                    or review.get("source_revision_id_sha256") != source_row.get("revision_hash")
                    or not R._hash(review.get("rubric_sha256"), "rubric_sha256")):
                raise OutcomeTransitionError("Phase 1 rejection lacks exact artifact-backed review/output provenance")
        elif reason == "phase1_terminal_failed":
            if (target["gate_evidence_ref"] is not None
                    or target["runtime_binding_evidence_ref"] is not None):
                raise OutcomeValidationError("technical Phase 1 failure cannot contain review/binding refs")
            attempt_id = R.identifier(target["predecessor_attempt_id"],
                                      "predecessor_attempt_id")
            attempt = state.attempts.get(attempt_id)
            source_row = next((planned for planned in registration_detail["planned_works"]
                               if planned.get("case_token") == target["case_token"]
                               and planned.get("phase") == "phase1"
                               and planned.get("condition") == "source"), None)
            if (source_row is None or attempt is None
                    or attempt.intent_id != source_row.get("intent_id")
                    or attempt.work_id != source_row.get("work_id")
                    or attempt.revision_hash != source_row.get("revision_hash")
                    or attempt.state != "terminal" or attempt.outcome != "failed"):
                raise OutcomeTransitionError("technical Phase 1 closure requires its exact failed source attempt")
            evidence_ref = R.ref(target["predecessor_evidence_ref"],
                                 "predecessor_evidence_ref")
            if evidence_ref not in attempt.evidence_refs:
                raise OutcomeTransitionError("failed Phase 1 attempt lacks its technical evidence")
            failure_evidence = state.evidence.get(evidence_ref)
            if (failure_evidence is None
                    or failure_evidence.intent_id != attempt.intent_id
                    or failure_evidence.payload.get("revision_hash") != attempt.revision_hash
                    or failure_evidence.payload.get("source") not in {
                        "model_session_failure", "study_phase1_dispatch_failure"}):
                raise OutcomeTransitionError("Phase 1 technical evidence is not bound to the failed attempt")
            try:
                failure_detail = json.loads(failure_evidence.payload.get("detail") or "{}")
            except (TypeError, json.JSONDecodeError):
                raise OutcomeValidationError("technical failure detail is malformed") from None
            if (failure_detail.get("attempt_id") != attempt_id
                    or failure_detail.get("failure_class") not in {
                        "transport_error", "timeout", "incomplete_response",
                        "preflight_failure", "pin_mismatch",
                        "request_mismatch", "secret_response_rejected",
                        "persistence_failure"}):
                raise OutcomeTransitionError("technical failure evidence does not identify its exact attempt/class")
        elif reason == "predecessor_terminal_failed":
            if target["gate_evidence_ref"] is not None:
                raise OutcomeValidationError("predecessor skip cannot name Phase 1 rejection evidence")
            attempt_id = R.identifier(target["predecessor_attempt_id"], "predecessor_attempt_id")
            predecessor = state.attempts.get(attempt_id)
            if predecessor is None or predecessor.state != "terminal" or predecessor.outcome != "failed":
                raise OutcomeTransitionError("study successor skip requires a failed terminal predecessor")
            predecessor_work = state.work.get(predecessor.work_id)
            if (predecessor_work is None
                    or predecessor_work.details.get("study_id") != study_id
                    or predecessor_work.details.get("case_token") != target["case_token"]):
                raise OutcomeTransitionError("failed predecessor belongs to a different study case")
            predecessor_condition = predecessor_work.details.get("condition")
            planned_predecessor = any(
                isinstance(planned, dict)
                and planned.get("intent_id") == predecessor.intent_id
                and planned.get("work_id") == predecessor.work_id
                and planned.get("case_token") == target["case_token"]
                and planned.get("condition") == predecessor_condition
                for planned in registration_detail["planned_works"])
            order_by_case = registration_detail.get("condition_order_by_case", {})
            order = order_by_case.get(target["case_token"])
            if (not planned_predecessor or not isinstance(order, list)
                    or len(order) != 2 or order[0] != predecessor_condition
                    or order[1] != target["condition"]
                    or predecessor_condition == target["condition"]):
                raise OutcomeTransitionError("failed attempt is not the frozen predecessor for this successor")
            evidence_ref = R.ref(target["predecessor_evidence_ref"], "predecessor_evidence_ref")
            if evidence_ref not in predecessor.evidence_refs:
                raise OutcomeTransitionError("failed predecessor lacks the referenced evidence")
            predecessor_evidence = state.evidence.get(evidence_ref)
            try:
                predecessor_failure = json.loads(
                    predecessor_evidence.payload.get("detail") or "{}")
            except (AttributeError, TypeError, json.JSONDecodeError):
                raise OutcomeValidationError("failed predecessor detail is malformed") from None
            if (predecessor_evidence.intent_id != predecessor.intent_id
                    or predecessor_evidence.payload.get("revision_hash") != predecessor.revision_hash
                    or predecessor_failure.get("attempt_id") != predecessor.attempt_id
                    or predecessor_failure.get("failure_class") not in {
                        "transport_error", "timeout", "incomplete_response",
                        "preflight_failure", "pin_mismatch",
                        "request_mismatch", "secret_response_rejected",
                        "persistence_failure"}):
                raise OutcomeTransitionError(
                    "failed predecessor evidence is not bound to its exact attempt/class")
            binding_ref = R.ref(target["runtime_binding_evidence_ref"], "runtime_binding_evidence_ref")
            binding = state.evidence.get(binding_ref)
            if (binding is None
                    or binding.payload.get("source") != "study_runtime_binding_committed"
                    or not isinstance(predecessor.study_claim, dict)
                    or predecessor.study_claim.get("registration_evidence_ref")
                    != payload.get("registration_evidence_ref")
                    or predecessor.study_claim.get("runtime_binding_evidence_ref")
                    != binding_ref):
                raise OutcomeTransitionError("predecessor skip requires a committed runtime binding")
            try:
                binding_detail = json.loads(binding.payload.get("detail") or "{}")
            except (TypeError, json.JSONDecodeError):
                raise OutcomeValidationError("runtime binding evidence detail is malformed") from None
            if (binding_detail.get("study_id") != study_id
                    or binding_detail.get("case_token") != target["case_token"]
                    or binding_detail.get("static_manifest_sha256") != manifest
                    or binding_detail.get("registration_evidence_ref")
                    != payload.get("registration_evidence_ref")):
                raise OutcomeTransitionError("runtime binding evidence does not match this skip")
            binding_digest = R._hash(binding_detail.get("runtime_binding_sha256"),
                                     "runtime_binding_sha256")
            binding_artifact_ref = f"study/sha256/{binding_digest}"
            if (binding.payload.get("artifact_digest") != binding_digest
                    or binding_artifact_ref not in binding.payload.get("refs", [])):
                raise OutcomeTransitionError("runtime binding evidence artifact pin is invalid")
            expected_case_bindings: dict[str, dict[str, str]] = {}
            for planned in registration_detail["planned_works"]:
                if (isinstance(planned, dict)
                        and planned.get("case_token") == target["case_token"]
                        and planned.get("phase") == "phase2"
                        and planned.get("condition") in {"baseline", "expertise"}):
                    expected_case_bindings[planned["condition"]] = {
                        "intent_id": planned["intent_id"],
                        "work_id": planned["work_id"],
                        "revision_hash": planned["revision_hash"],
                    }
            if (set(expected_case_bindings) != {"baseline", "expertise"}
                    or binding_detail.get("case_work_bindings") != expected_case_bindings
                    or expected_case_bindings.get(target["condition"], {}).get("work_id") != work_id
                    or expected_case_bindings.get(target["condition"], {}).get("intent_id") != target_intent_id
                    or expected_case_bindings.get(target["condition"], {}).get("revision_hash") != revision_hash
                    or expected_case_bindings.get(predecessor_condition, {}).get("work_id") != predecessor.work_id
                    or expected_case_bindings.get(predecessor_condition, {}).get("intent_id") != predecessor.intent_id
                    or expected_case_bindings.get(predecessor_condition, {}).get("revision_hash") != predecessor.revision_hash):
                raise OutcomeTransitionError("runtime binding does not pin these exact case works and revisions")
        else:
            raise OutcomeValidationError("unsupported study skip reason")
        resolved.append(item)
    reasons = {target["reason"] for target in targets}
    if reasons <= {"phase1_not_accepted", "phase1_terminal_failed"}:
        if len(targets) != 2 or len({target["case_token"] for target in targets}) != 1:
            raise OutcomeTransitionError("Phase 1 closure must skip exactly its same-case arm pair")
        case_token = targets[0]["case_token"]
        frozen_order = registration_detail.get("condition_order_by_case", {}).get(case_token)
        if (not isinstance(frozen_order, list) or len(frozen_order) != 2
                or [target["condition"] for target in targets] != frozen_order
                or len(reasons) != 1):
            raise OutcomeTransitionError("Phase 1 closure must include both arms in frozen order")
        if "phase1_terminal_failed" in reasons:
            if (len({target["predecessor_attempt_id"] for target in targets}) != 1
                    or len({target["predecessor_evidence_ref"] for target in targets}) != 1):
                raise OutcomeTransitionError("technical Phase 1 pair must share exact failure cause refs")
    elif reasons == {"predecessor_terminal_failed"}:
        if len(targets) != 1:
            raise OutcomeTransitionError("failed Phase 2 predecessor skips exactly one successor")
    else:
        raise OutcomeValidationError("study skip event mixes incompatible causes")
    # Mutate only after every target and causal reference has passed validation.
    for item in resolved:
        item.state = "skipped"
        item.updated_at = max(item.updated_at, _at(record))
        item.last_seq = record.seq


def _apply_study_registration_committed(state: OutcomeState,
                                        record: R.OutcomeRecord) -> None:
    """Replay the sole event that can authorize a paired-study claim."""
    payload = _payload(record, R.STUDY_REGISTRATION_SCHEMA)
    allowed = {"schema", "registration", "registration_artifact_sha256",
               "registration_artifact_ref", "approval_reference", "evidence_id", "source",
               "artifact_digest", "method", "coverage", "freshness", "refs",
               "detail", "revision_hash", "request_hash"}
    if set(payload) != allowed or payload.get("source") != "study_registration_committed":
        raise OutcomeValidationError("study registration commit payload is malformed")
    registration = payload.get("registration")
    if not isinstance(registration, dict):
        raise OutcomeValidationError("study registration commit lacks full registration")
    try:
        _validate_v4_registration_for_replay(registration)
        protocol = study_protocol(registration.get("protocol_version"))
    except (KeyError, TypeError, ValueError) as exc:
        raise OutcomeValidationError(
            f"study registration commit fails the reviewed registration contract: {exc}") from None
    try:
        canonical = json.dumps(registration, sort_keys=True, separators=(",", ":"),
                               ensure_ascii=False).encode("utf-8")
        digest = R._hash(payload.get("registration_artifact_sha256"),
                         "registration_artifact_sha256")
        ref = R.ref(payload.get("registration_artifact_ref"),
                    "registration_artifact_ref")
        detail = json.loads(payload.get("detail") or "{}")
    except (TypeError, UnicodeEncodeError, json.JSONDecodeError):
        raise OutcomeValidationError("study registration commit encoding is malformed") from None
    owner = R.identifier(registration.get("registration_intent_id"),
                         "registration_intent_id")
    study_id = R.identifier(registration.get("study_id"), "study_id")
    manifest = R._hash(registration.get("static_manifest_sha256"),
                       "static_manifest_sha256")
    approval = R.text(payload.get("approval_reference"),
                      "approval_reference", limit=500)
    if protocol.version in {5, 6, 7}:
        review_pin = registration.get("exact_hash_review")
        if (not isinstance(review_pin, dict)
                or set(review_pin) != {"evidence_ref", "review_request_sha256"}):
            raise OutcomeTransitionError(
                "v5 registration commit has no exact-hash review pin")
        review_ref = R.ref(review_pin.get("evidence_ref"),
                           "exact_hash_review.evidence_ref")
        review_record = state.evidence.get(review_ref)
        try:
            review = json.loads(review_record.payload.get("detail") or "{}")
        except (AttributeError, TypeError, json.JSONDecodeError):
            raise OutcomeTransitionError(
                "v5 registration exact-hash review evidence is missing or malformed") from None
        version = protocol.version
        if version == 5:
            review_file_sets = ((STAGE3_V5_EXACT_REVIEW_FILES,
                                 STAGE3_V5_EXACT_REVIEW_REQUEST),)
        elif version == 6:
            review_file_sets = (
                (STAGE3_V6_EXACT_REVIEW_FILES,
                 STAGE3_V6_EXACT_REVIEW_REQUEST),
                (STAGE3_V6_LEGACY_EXACT_REVIEW_FILES,
                 STAGE3_V6_LEGACY_EXACT_REVIEW_FILES[0]),
            )
        else:
            review_file_sets = ((STAGE3_V7_EXACT_REVIEW_FILES,
                                 STAGE3_V7_EXACT_REVIEW_REQUEST),)
        reviewed_hashes = review.get("reviewed_hashes")
        matching_set = next((item for item in review_file_sets
                             if isinstance(reviewed_hashes, dict)
                             and set(reviewed_hashes) == set(item[0])
                             and review.get("review_request_sha256")
                             == reviewed_hashes.get(item[1])), None)
        if (review_record.payload.get("source") != f"stage3_v{version}_exact_hash_review"
                or review_record.payload.get("method") != "independent_exact_hash_review"
                or review_record.intent_id != owner
                or review_record.payload.get("revision_hash")
                != registration.get("registration_intent_revision_hash")
                or review_record.actor != review.get("reviewer")
                or review_record.actor == record.actor
                or review_record.payload.get("artifact_digest") is not None
                or review_record.payload.get("refs") != []
                or review.get("schema") != f"ozagia.stage3_v{version}_exact_hash_review.v1"
                or review.get("reviewer_type") != "independent_agent"
                or review.get("verdict") != "pass"
                or review.get("findings") != []
                or review.get("review_request_sha256")
                != review_pin.get("review_request_sha256")
                or matching_set is None
                or any(not isinstance(value, str)
                       or len(value) != 64
                       or any(ch not in "0123456789abcdef" for ch in value)
                       for value in reviewed_hashes.values())):
            raise OutcomeTransitionError(
                "paired-study registration exact-hash review does not satisfy its evidence contract")
    if (record.intent_id != owner or payload.get("artifact_digest") != digest
            or hashlib.sha256(canonical).hexdigest() != digest
            or ref != f"study/sha256/{digest}" or payload.get("refs") != [ref]
            or payload.get("method") != f"stage3_v{protocol.version}_registration_commit"
            or payload.get("coverage") != "static_preregistration"
            or payload.get("freshness") != "current"
            or payload.get("revision_hash") != registration.get(
                "registration_intent_revision_hash")
            or state.intent(owner).revision_hash != payload.get("revision_hash")
            or manifest != protocol.manifest_sha256):
        raise OutcomeTransitionError("study registration commit identity or artifact pin differs")
    planned = registration.get("planned_works")
    if not isinstance(planned, list) or len(planned) != 6:
        raise OutcomeValidationError("study registration commit must contain six works")
    compact = {
        "study_id": study_id, "static_manifest_sha256": manifest,
        "status": "committed", "registration_artifact_sha256": digest,
        "planned_works": [{key: row[key] for key in (
            "intent_id", "work_id", "revision_hash", "case_token", "phase", "condition")}
            for row in planned],
        "condition_order_by_case": registration.get("condition_order_by_case"),
        "neutral_label_by_case": registration.get("neutral_label_by_case"),
    }
    if detail != compact:
        raise OutcomeTransitionError("study registration compact commit detail differs")
    expected = {
        (case, "phase1", "source") for case in ("CASE_A", "CASE_B")
    } | {
        (case, "phase2", condition)
        for case in ("CASE_A", "CASE_B")
        for condition in ("baseline", "expertise")
    }
    seen_works: set[str] = set()
    seen_roles: set[tuple[str, str, str]] = set()
    for row in planned:
        if not isinstance(row, dict):
            raise OutcomeValidationError("study registration planned work is malformed")
        intent_id = R.identifier(row.get("intent_id"), "intent_id")
        work_id = R.identifier(row.get("work_id"), "work_id")
        revision = R._hash(row.get("revision_hash"), "revision_hash")
        case = R.text(row.get("case_token"), "case_token", limit=32)
        phase = R.text(row.get("phase"), "phase", limit=32)
        condition = R.text(row.get("condition"), "condition", limit=32)
        prompt = R._hash(row.get("prompt_sha256"), "prompt_sha256")
        item = state.work.get(work_id)
        intent = state.intent(intent_id)
        if (item is None or item.intent_id != intent_id or intent.revision_hash != revision
                or item.revision_hash != revision or item.state != "queued"
                or item.details.get("study_id") != study_id
                or type(item.details.get("study_protocol_version")) is not int
                or item.details["study_protocol_version"] != protocol.version
                or item.details.get("case_token") != case
                or item.details.get("phase") != phase
                or item.details.get("condition") != condition
                or item.details.get("frozen_prompt_sha256") != prompt
                or any(attempt.work_id == work_id for attempt in state.attempts.values())):
            raise OutcomeTransitionError("study registration work is missing, stale, attempted, or misbound")
        role = (case, phase, condition)
        if work_id in seen_works or role in seen_roles:
            raise OutcomeValidationError("study registration repeats work or role")
        seen_works.add(work_id)
        seen_roles.add(role)
    if seen_roles != expected:
        raise OutcomeValidationError("study registration does not cover all six protocol roles")
    if study_id in state.study_registrations:
        raise OutcomeConflictError("study ID already has a canonical registration commit")
    request = {"intent_id": owner, "study_id": study_id,
               "static_manifest_sha256": manifest,
               "registration_artifact_sha256": digest,
               "approval_reference": approval, "detail": payload["detail"]}
    if R.require_request_hash(payload) != R.request_hash(
            R.STUDY_REGISTRATION_COMMITTED, owner, request):
        raise OutcomeValidationError("study registration commit request hash is invalid")
    state.study_registrations[study_id] = _reserved(record, payload)
    state.evidence[record.record_id] = _reserved(record, {
        "schema": R.EVIDENCE_SCHEMA, "evidence_id": payload["evidence_id"],
        "source": payload["source"], "artifact_digest": payload["artifact_digest"],
        "method": payload["method"], "coverage": payload["coverage"],
        "freshness": payload["freshness"], "refs": payload["refs"],
        "detail": payload["detail"], "revision_hash": payload["revision_hash"],
        "request_hash": payload["request_hash"],
    })


def _phase2_dispatch_failure_evidence(state: OutcomeState,
                                      planned: dict[str, Any],
                                      attempt: Any) -> list[Any]:
    failures = []
    for ref in attempt.evidence_refs:
        evidence = state.evidence.get(ref)
        if (evidence is None
                or evidence.payload.get("source") != "study_phase2_dispatch_failure"
                or evidence.intent_id != planned["intent_id"]
                or evidence.payload.get("revision_hash") != planned["revision_hash"]):
            continue
        try:
            detail = json.loads(evidence.payload.get("detail") or "{}")
        except (TypeError, json.JSONDecodeError):
            continue
        if (detail.get("attempt_id") == attempt.attempt_id
                and detail.get("failure_class") in {
                    "transport_error", "timeout", "incomplete_response",
                    "preflight_failure", "pin_mismatch", "request_mismatch",
                    "secret_response_rejected", "persistence_failure"}):
            failures.append(evidence)
    return failures


def _apply_study_packet_released(state: OutcomeState,
                                 record: R.OutcomeRecord) -> None:
    payload = _payload(record, "ozagia.outcomes.study_packet_released.v1")
    required = {"schema", "study_id", "case_token", "registration_ref",
                "manifest_sha256", "manifest_ref", "archive_sha256", "archive_ref",
                "rubric_sha256", "answers", "controller_outcomes", "request_hash"}
    if set(payload) != required:
        raise OutcomeValidationError("study packet release payload fields are malformed")
    study_id = R.identifier(payload["study_id"], "study_id")
    case = R.text(payload["case_token"], "case_token", limit=32)
    if case not in {"CASE_A", "CASE_B"}:
        raise OutcomeValidationError("study packet release case is invalid")
    registration = state.evidence.get(R.ref(payload["registration_ref"], "registration_ref"))
    if (registration is None or registration.payload.get("source") != "study_registration_committed"
            or state.study_registrations.get(study_id) is None
            or state.study_registrations[study_id].record_id != registration.record_id):
        raise OutcomeTransitionError("packet release requires its canonical registration")
    manifest_digest = R._hash(payload["manifest_sha256"], "manifest_sha256")
    manifest_ref = R.ref(payload["manifest_ref"], "manifest_ref")
    if manifest_ref != f"study/sha256/{manifest_digest}":
        raise OutcomeValidationError("packet manifest reference is not content addressed")
    R._hash(payload["rubric_sha256"], "rubric_sha256")
    archive_digest = payload["archive_sha256"]
    archive_ref = payload["archive_ref"]
    if (archive_digest is None) != (archive_ref is None):
        raise OutcomeValidationError("packet archive digest/reference must both be null or set")
    if archive_digest is not None:
        archive_digest = R._hash(archive_digest, "archive_sha256")
        archive_ref = R.ref(archive_ref, "archive_ref")
        if archive_ref != f"study/sha256/{archive_digest}":
            raise OutcomeValidationError("packet archive reference is not content addressed")
    try:
        registration_detail = json.loads(registration.payload.get("detail") or "{}")
    except (TypeError, json.JSONDecodeError):
        raise OutcomeValidationError("packet registration detail is malformed") from None
    for planned in registration_detail.get("planned_works", []):
        work = state.work.get(planned.get("work_id"))
        if work is None or work.state not in {"completed", "failed", "skipped"}:
            raise OutcomeTransitionError("packet release precedes global six-work terminality")
    controller = payload["controller_outcomes"]
    if not isinstance(controller, dict) or set(controller) != {
            "schema_version", "case_token", "phase1_status",
            "phase1_failure_attempt_id", "phase1_failure_evidence_ref",
            "arm_outcomes", "recorded_before_scoring"}:
        raise OutcomeValidationError("packet release controller outcomes are malformed")
    if (controller.get("schema_version") != "1.0" or controller.get("case_token") != case
            or controller.get("recorded_before_scoring") is not True):
        raise OutcomeTransitionError("packet release controller outcome identity differs")
    phase1_rows = [row for row in registration_detail["planned_works"]
                   if row["case_token"] == case and row["phase"] == "phase1"]
    if len(phase1_rows) != 1 or phase1_rows[0]["condition"] != "source":
        raise OutcomeIntegrityError("registration has no unique Phase 1 source")
    source_row = phase1_rows[0]
    source_attempts = [attempt for attempt in state.attempts.values()
                       if attempt.intent_id == source_row["intent_id"]
                       and attempt.work_id == source_row["work_id"]]
    source_attempt = source_attempts[0] if len(source_attempts) == 1 else None
    if controller["phase1_status"] == "preclaim_failed":
        preclaim = state.study_preclaim_failures.get((study_id, case, "phase1", "source"))
        if (source_attempts or preclaim is None
                or preclaim.record_id != controller["phase1_failure_evidence_ref"]
                or controller["phase1_failure_attempt_id"] is not None
                or state.work[source_row["work_id"]].state != "failed"):
            raise OutcomeTransitionError("packet release Phase 1 preclaim closure pins are invalid")
    elif source_attempt is None or source_attempt.state != "terminal":
        raise OutcomeTransitionError("packet release lacks one terminal Phase 1 attempt")
    elif source_attempt.outcome == "failed":
        failure_refs = [ref for ref in source_attempt.evidence_refs
                        if ref in state.evidence
                        and state.evidence[ref].payload.get("source") ==
                        "study_phase1_dispatch_failure"]
        try:
            failure_detail = json.loads(state.evidence[failure_refs[0]].payload.get("detail") or "{}") if len(failure_refs) == 1 else {}
        except (TypeError, json.JSONDecodeError):
            failure_detail = {}
        if (source_attempt.revision_hash != source_row["revision_hash"]
                or controller["phase1_status"] != "terminal_failed"
                or controller["phase1_failure_attempt_id"] != source_attempt.attempt_id
                or len(failure_refs) != 1
                or controller["phase1_failure_evidence_ref"] != failure_refs[0]
                or failure_detail.get("attempt_id") != source_attempt.attempt_id
                or failure_detail.get("failure_class") not in {
                    "timeout", "preflight_failure", "transport_error",
                    "persistence_failure"}):
            raise OutcomeTransitionError("packet release Phase 1 failure pins are invalid")
    elif source_attempt.outcome == "succeeded":
        reviews = []
        for evidence in state.evidence.values():
            if evidence.payload.get("source") != "study_phase1_review":
                continue
            try:
                detail = json.loads(evidence.payload.get("detail") or "{}")
            except (TypeError, json.JSONDecodeError):
                continue
            if (detail.get("study_id") == study_id and detail.get("case_token") == case
                    and detail.get("phase1_attempt_id") == source_attempt.attempt_id):
                reviews.append((evidence, detail))
        review_record = reviews[0][0] if len(reviews) == 1 else None
        review_detail = reviews[0][1] if len(reviews) == 1 else {}
        if (source_attempt.revision_hash != source_row["revision_hash"]
                or source_attempt.outcome != "succeeded"
                or len(reviews) != 1 or reviews[0][1].get("verdict")
                != ("passed" if controller["phase1_status"] == "accepted" else "rejected")
                or controller["phase1_status"] not in {"accepted", "rejected"}
                or controller["phase1_failure_attempt_id"] is not None
                or controller["phase1_failure_evidence_ref"] is not None
                or review_record.intent_id != source_row["intent_id"]
                or review_record.payload.get("revision_hash") != source_row["revision_hash"]
                or review_detail.get("source_revision_id_sha256") != source_row["revision_hash"]
                or review_record.payload.get("artifact_digest") != review_detail.get("review_record_sha256")
                or f"study/sha256/{review_detail.get('report_sha256')}" not in review_record.payload.get("refs", [])):
            raise OutcomeTransitionError("packet release Phase 1 review pins are invalid")
    elif controller["phase1_status"] != "preclaim_failed":
        raise OutcomeTransitionError("packet release Phase 1 attempt outcome is invalid")
    phase2_rows = [row for row in registration_detail["planned_works"]
                   if row["case_token"] == case and row["phase"] == "phase2"]
    condition_order = registration_detail.get("condition_order_by_case", {}).get(case)
    if condition_order not in (["baseline", "expertise"], ["expertise", "baseline"]):
        raise OutcomeIntegrityError("registration Phase 2 order is malformed")
    phase2_by_condition = {row["condition"]: row for row in phase2_rows}
    arm_outcomes = controller.get("arm_outcomes")
    if not isinstance(arm_outcomes, list) or len(arm_outcomes) != 2:
        raise OutcomeValidationError("packet release requires both controller arm outcomes")
    label_map = registration_detail.get("neutral_label_by_case", {}).get(case)
    if not isinstance(label_map, dict):
        raise OutcomeIntegrityError("registration has no neutral label mapping")
    derived_successes = {}
    for outcome, condition in zip(arm_outcomes, condition_order, strict=True):
        planned = phase2_by_condition.get(condition)
        if (not isinstance(outcome, dict) or set(outcome) != {
                "condition", "disposition", "work_id", "evidence_refs",
                "answer_sha256", "reason"}
                or outcome.get("condition") != condition or planned is None
                or outcome.get("work_id") != planned["work_id"]):
            raise OutcomeTransitionError("packet release arm outcomes differ from registration order")
        work = state.work[planned["work_id"]]
        attempts = [attempt for attempt in state.attempts.values()
                    if attempt.intent_id == planned["intent_id"]
                    and attempt.work_id == planned["work_id"]]
        if work.state == "completed":
            outputs = []
            if len(attempts) == 1 and attempts[0].state == "terminal" and attempts[0].outcome == "succeeded":
                outputs = [state.evidence[ref] for ref in attempts[0].evidence_refs
                           if ref in state.evidence
                           and state.evidence[ref].payload.get("source") == "model_output"]
            if (len(outputs) != 1 or len(attempts) != 1
                    or attempts[0].revision_hash != planned["revision_hash"]
                    or outcome.get("disposition") != "terminal_succeeded"
                    or outcome.get("evidence_refs") != [outputs[0].record_id]
                    or outcome.get("answer_sha256") != outputs[0].payload.get("artifact_digest")
                    or outcome.get("reason") != ""):
                raise OutcomeTransitionError("packet release successful arm pins are invalid")
            derived_successes[(condition, outcome["answer_sha256"])] = {
                "blinded_label": label_map[condition],
                "answer_sha256": outcome["answer_sha256"],
                "output_evidence_ref": outputs[0].record_id,
                "work_id": planned["work_id"], "condition": condition}
        elif work.state == "failed" and not attempts:
            preclaim = state.study_preclaim_failures.get(
                (study_id, case, "phase2", condition))
            if (preclaim is None
                    or outcome.get("disposition") != "preclaim_failed_no_attempt"
                    or outcome.get("evidence_refs") != [preclaim.record_id]
                    or outcome.get("answer_sha256") is not None
                    or outcome.get("reason") != preclaim.payload.get("reason_code")):
                raise OutcomeTransitionError("packet release Phase 2 preclaim pins are invalid")
        elif work.state == "failed":
            failures = (_phase2_dispatch_failure_evidence(
                state, planned, attempts[0]) if len(attempts) == 1 else [])
            if (len(attempts) != 1 or attempts[0].revision_hash != planned["revision_hash"]
                    or attempts[0].state != "terminal"
                    or attempts[0].outcome != "failed"
                    or outcome.get("disposition") != "terminal_failed"
                    or outcome.get("evidence_refs") != attempts[0].evidence_refs
                    or outcome.get("answer_sha256") is not None
                    or len(failures) != 1
                    or not isinstance(outcome.get("reason"), str) or not outcome["reason"]):
                raise OutcomeTransitionError("packet release failed arm pins are invalid")
        elif work.state == "skipped":
            skips = [item for item in state.records
                     if ((item.event == R.STUDY_WORK_SKIPPED
                          and any(target.get("work_id") == planned["work_id"]
                                  for target in item.payload.get("targets", [])))
                         or (item.event == R.STUDY_PRECLAIM_FAILED
                             and planned["work_id"] in item.payload.get("target_work_ids", [])))]
            if (attempts or len(skips) != 1
                    or outcome.get("disposition") != "skipped_no_attempt"
                    or outcome.get("evidence_refs") != [skips[0].record_id]
                    or outcome.get("answer_sha256") is not None):
                raise OutcomeTransitionError("packet release skipped arm pins are invalid")
            skip_target = next((target for target in skips[0].payload.get("targets", [])
                                if target.get("work_id") == planned["work_id"]), None)
            if skips[0].event == R.STUDY_PRECLAIM_FAILED:
                source_phase = skips[0].payload.get("phase")
                expected_reason = ("phase1_preclaim_failed" if source_phase == "phase1"
                                   else "predecessor_preclaim_failed")
            else:
                expected_reason = {"phase1_not_accepted": "phase1_not_accepted",
                                   "phase1_terminal_failed": "phase1_terminal_failed",
                                   "predecessor_terminal_failed": "predecessor_terminal_failed"}.get(
                                       skip_target.get("reason") if skip_target else None)
            if outcome.get("reason") != expected_reason:
                raise OutcomeTransitionError("packet release skip reason differs from canonical cause")
        else:
            raise OutcomeTransitionError("packet release arm state is not scoreable")
    answers = payload["answers"]
    if not isinstance(answers, list) or len(answers) > 2:
        raise OutcomeValidationError("packet release answers are malformed")
    seen_labels: set[str] = set()
    seen_conditions: set[str] = set()
    labels = registration_detail.get("neutral_label_by_case", {}).get(case)
    if not isinstance(labels, dict):
        raise OutcomeIntegrityError("registration lacks its frozen neutral labels")
    if len(answers) != len(derived_successes):
        raise OutcomeTransitionError("packet answer count differs from successful arm count")
    for answer in answers:
        if not isinstance(answer, dict) or set(answer) != {
                "blinded_label", "answer_sha256", "output_evidence_ref", "work_id", "condition"}:
            raise OutcomeValidationError("packet answer pin is malformed")
        label = answer["blinded_label"]
        if label not in {"X", "Y"} or label in seen_labels:
            raise OutcomeValidationError("packet answer labels must be unique X/Y")
        seen_labels.add(label)
        condition = answer["condition"]
        if condition not in {"baseline", "expertise"} or condition in seen_conditions:
            raise OutcomeValidationError("packet answer conditions must be unique")
        seen_conditions.add(condition)
        if labels.get(condition) != label or (condition, answer["answer_sha256"]) not in derived_successes:
            raise OutcomeTransitionError("packet label differs from frozen neutral assignment")
        digest = R._hash(answer["answer_sha256"], "answer_sha256")
        output = state.evidence.get(R.ref(answer["output_evidence_ref"], "output_evidence_ref"))
        work_id = R.identifier(answer["work_id"], "work_id")
        if (output is None or output.payload.get("source") != "model_output"
                or output.payload.get("artifact_digest") != digest
                or state.work.get(work_id) is None
                or state.work[work_id].state != "completed"):
            raise OutcomeTransitionError("packet answer is not bound to a completed output")
        planned = next((item for item in registration_detail.get("planned_works", [])
                        if item.get("work_id") == work_id and item.get("case_token") == case
                        and item.get("phase") == "phase2"), None)
        if planned is None or planned.get("condition") != answer["condition"]:
            raise OutcomeTransitionError("packet answer is outside registered case work")
        attempts = [attempt for attempt in state.attempts.values()
                    if attempt.work_id == work_id and attempt.intent_id == planned["intent_id"]]
        if len(attempts) != 1 or output.record_id not in attempts[0].evidence_refs:
            raise OutcomeTransitionError("packet output is not attached to its exact terminal attempt")
        if (output.intent_id != planned["intent_id"]
                or output.payload.get("revision_hash") != planned["revision_hash"]):
            raise OutcomeStaleError("packet output intent revision differs from registration")
    request = {"registration_ref": payload["registration_ref"],
               "case_token": case,
               "manifest_sha256": payload["manifest_sha256"],
               "archive_sha256": payload["archive_sha256"],
               "rubric_sha256": payload["rubric_sha256"],
               "controller_outcomes": controller}
    if R.require_request_hash(payload) != R.request_hash(
            R.STUDY_PACKET_RELEASED, record.intent_id, request):
        raise OutcomeValidationError("packet release request hash is invalid")
    key = (study_id, case)
    if key in state.study_packet_releases:
        raise OutcomeConflictError("study case already has a canonical packet release")
    state.study_packet_releases[key] = _reserved(record, payload)


def _apply_study_score_committed(state: OutcomeState,
                                 record: R.OutcomeRecord) -> None:
    payload = _payload(record, "ozagia.outcomes.study_score_committed.v1")
    required = {"schema", "study_id", "case_token", "blinded_label",
                "packet_release_ref", "answer_sha256", "output_evidence_ref",
                "rubric_sha256", "report_sha256", "report_ref", "score_sha256",
                "score_ref", "passed", "request_hash"}
    if set(payload) != required:
        raise OutcomeValidationError("study score event fields are malformed")
    study = R.identifier(payload["study_id"], "study_id")
    case = R.text(payload["case_token"], "case_token", limit=32)
    label = R.text(payload["blinded_label"], "blinded_label", limit=1)
    if case not in {"CASE_A", "CASE_B"} or label not in {"X", "Y"}:
        raise OutcomeValidationError("study score identity is malformed")
    released = state.study_packet_releases.get((study, case))
    if released is None or released.record_id != R.ref(payload["packet_release_ref"], "packet_release_ref"):
        raise OutcomeTransitionError("study score requires the exact canonical packet release")
    pin = next((item for item in released.payload.get("answers", [])
                if item.get("blinded_label") == label), None)
    if (pin is None or pin.get("answer_sha256") != payload["answer_sha256"]
            or pin.get("output_evidence_ref") != payload["output_evidence_ref"]
            or released.payload.get("rubric_sha256") != payload["rubric_sha256"]):
        raise OutcomeTransitionError("study score does not bind released answer/output/rubric")
    for digest_key, ref_key in (("score_sha256", "score_ref"),
                                ("report_sha256", "report_ref")):
        digest = R._hash(payload[digest_key], digest_key)
        ref = R.ref(payload[ref_key], ref_key)
        if ref != f"study/sha256/{digest}":
            raise OutcomeValidationError("study score artifact ref is not content addressed")
    if not isinstance(payload["passed"], bool):
        raise OutcomeValidationError("study score pass value must be boolean")
    registration_ref = released.payload["registration_ref"]
    registration = state.evidence[registration_ref]
    if record.intent_id != registration.intent_id:
        raise OutcomeTransitionError("study score event must be owned by registration intent")
    request = {"packet_release_ref": payload["packet_release_ref"],
               "case_token": case, "blinded_label": label,
               "answer_sha256": payload["answer_sha256"],
               "output_evidence_ref": payload["output_evidence_ref"],
               "rubric_sha256": payload["rubric_sha256"],
               "report_sha256": payload["report_sha256"],
               "score_sha256": payload["score_sha256"],
               "passed": payload["passed"]}
    if R.require_request_hash(payload) != R.request_hash(
            R.STUDY_SCORE_COMMITTED, record.intent_id, request):
        raise OutcomeValidationError("study score request hash is invalid")
    key = (study, case, label)
    if key in state.study_scores:
        raise OutcomeConflictError("study answer already has a canonical score")
    state.study_scores[key] = _reserved(record, payload)


def _apply_study_preclaim_failed(state: OutcomeState,
                                 record: R.OutcomeRecord) -> None:
    payload = _payload(record, "ozagia.outcomes.study_preclaim_failed.v1")
    fields = {"schema", "study_id", "case_token", "registration_ref",
              "phase", "condition",
              "failed_work_id", "registered_work_revision_hash",
              "current_work_revision_hash", "registered_source_revision_hash",
              "current_source_revision_hash", "reason_code",
              "runtime_binding_evidence_ref", "failure_proof",
              "target_work_ids", "request_hash"}
    if set(payload) != fields:
        raise OutcomeValidationError("preclaim failure event fields are malformed")
    study = R.identifier(payload["study_id"], "study_id")
    case = R.text(payload["case_token"], "case_token", limit=32)
    phase = R.text(payload["phase"], "phase", limit=16)
    condition = R.text(payload["condition"], "condition", limit=16)
    reason = R.text(payload["reason_code"], "reason_code", limit=64)
    if case not in {"CASE_A", "CASE_B"} or phase not in {"phase1", "phase2"}:
        raise OutcomeValidationError("preclaim failure case/phase is invalid")
    if reason not in {"stale_source_revision", "runtime_binding_invalid",
                      "registered_request_pin_invalid"}:
        raise OutcomeValidationError("preclaim failure reason is not a reviewed type")
    proof = payload["failure_proof"]
    if not isinstance(proof, dict) or set(proof) != {
            "kind", "expected_sha256", "observed_sha256"}:
        raise OutcomeValidationError("preclaim failure proof is malformed")
    expected_proof = R._hash(proof["expected_sha256"], "failure_proof.expected_sha256")
    observed_proof = R._hash(proof["observed_sha256"], "failure_proof.observed_sha256")
    proof_kind = R.text(proof["kind"], "failure_proof.kind", limit=40)
    registration_ref = R.ref(payload["registration_ref"], "registration_ref")
    registration = state.evidence.get(registration_ref)
    canonical = state.study_registrations.get(study)
    if (registration is None or canonical is None
            or canonical.record_id != registration_ref
            or registration.payload.get("source") != "study_registration_committed"
            or record.intent_id != registration.intent_id):
        raise OutcomeTransitionError("preclaim closure requires canonical registration")
    try:
        detail = json.loads(registration.payload.get("detail") or "{}")
        registration_object = canonical.payload["registration"]
    except (KeyError, TypeError, json.JSONDecodeError):
        raise OutcomeIntegrityError("preclaim registration detail is malformed") from None
    if detail.get("study_id") != study:
        raise OutcomeTransitionError("preclaim closure study identity differs")
    planned = registration_object.get("planned_works", [])
    failed_id = R.identifier(payload["failed_work_id"], "failed_work_id")
    row = next((item for item in planned if item.get("work_id") == failed_id
                and item.get("case_token") == case and item.get("phase") == phase
                and item.get("condition") == condition), None)
    if row is None:
        raise OutcomeTransitionError("preclaim closure target is outside registration")
    registered_work_revision = R._hash(
        payload["registered_work_revision_hash"], "registered_work_revision_hash")
    current_work_revision = R._hash(
        payload["current_work_revision_hash"], "current_work_revision_hash")
    registered_source_revision = R._hash(
        payload["registered_source_revision_hash"], "registered_source_revision_hash")
    current_source_revision = R._hash(
        payload["current_source_revision_hash"], "current_source_revision_hash")
    if (row.get("revision_hash") != registered_work_revision
            or state.intent(row["intent_id"]).revision_hash != current_work_revision
            or current_source_revision != state.intent(next(
                item["intent_id"] for item in planned
                if item.get("case_token") == case and item.get("phase") == "phase1"
                and item.get("condition") == "source")).revision_hash):
        raise OutcomeStaleError("preclaim current/registered revision evidence differs")
    source_row = next(item for item in planned if item.get("case_token") == case
                      and item.get("phase") == "phase1" and item.get("condition") == "source")
    if registered_source_revision != source_row["revision_hash"]:
        raise OutcomeStaleError("preclaim registered source revision differs")
    if reason == "stale_source_revision":
        if ((phase == "phase1" and condition != "source")
                or (phase == "phase2" and condition not in {"baseline", "expertise"})
                or current_source_revision == registered_source_revision
                or proof_kind != "revision"
                or expected_proof != registered_source_revision
                or observed_proof != current_source_revision):
            raise OutcomeTransitionError("stale-source preclaim proof differs from current revisions")
    elif current_source_revision != registered_source_revision:
        raise OutcomeTransitionError("stale source must use its distinct preclaim reason")
    elif reason == "registered_request_pin_invalid":
        if (proof_kind != "request_pin"
                or expected_proof != row.get("prompt_sha256")
                or expected_proof == observed_proof):
            raise OutcomeTransitionError("registered request pin proof is inconsistent")
    elif reason == "runtime_binding_invalid":
        if (phase != "phase2" or proof_kind != "binding_artifact"
                or expected_proof == observed_proof):
            raise OutcomeTransitionError("runtime binding proof is inconsistent")
    item = state.work.get(failed_id)
    attempts = [attempt for attempt in state.attempts.values()
                if attempt.intent_id == row["intent_id"] and attempt.work_id == failed_id]
    if (item is None or item.intent_id != row["intent_id"]
            or item.state not in {"queued", "stale"}
            or item.revision_hash != registered_work_revision or attempts):
        raise OutcomeTransitionError("preclaim failed work must be registered, unattempted and queued/stale")
    phase2_rows = [item for item in planned if item.get("case_token") == case
                   and item.get("phase") == "phase2"]
    order = registration_object.get("condition_order_by_case", {}).get(case)
    if order not in (["baseline", "expertise"], ["expertise", "baseline"]):
        raise OutcomeIntegrityError("preclaim frozen condition order is malformed")
    frozen_cases = registration_object.get("case_order")
    if (not isinstance(frozen_cases, list) or frozen_cases not in
            (["CASE_A", "CASE_B"], ["CASE_B", "CASE_A"])):
        raise OutcomeIntegrityError("preclaim frozen case order is malformed")
    if frozen_cases.index(case) > 0:
        earlier_case = frozen_cases[frozen_cases.index(case) - 1]
        if any((state.work.get(item["work_id"]) is None
                or state.work[item["work_id"]].state not in {
                    "completed", "failed", "cancelled", "skipped"})
               for item in planned if item.get("case_token") == earlier_case):
            raise OutcomeTransitionError("earlier registered case is not terminal")
    if phase == "phase2":
        source_work = state.work.get(source_row["work_id"])
        source_attempts = [attempt for attempt in state.attempts.values()
                           if attempt.intent_id == source_row["intent_id"]
                           and attempt.work_id == source_row["work_id"]]
        output_records = [state.evidence.get(ref)
                          for attempt in source_attempts
                          for ref in attempt.evidence_refs
                          if state.evidence.get(ref) is not None
                          and state.evidence[ref].payload.get("source") == "model_output"]
        reviews = [item for item in state.evidence.values()
                   if item.intent_id == source_row["intent_id"]
                   and item.payload.get("source") == "study_phase1_review"]
        if (source_work is None or source_work.state != "completed"
                or len(source_attempts) != 1
                or source_attempts[0].state != "terminal"
                or source_attempts[0].outcome != "succeeded"
                or len(output_records) != 1 or len(reviews) != 1):
            raise OutcomeTransitionError(
                "Phase 2 preclaim closure requires an accepted successful Phase 1")
        try:
            review_detail = json.loads(reviews[0].payload.get("detail") or "{}")
        except (TypeError, json.JSONDecodeError):
            raise OutcomeIntegrityError("Phase 1 review detail is malformed") from None
        if (review_detail.get("study_id") != study
                or review_detail.get("case_token") != case
                or review_detail.get("verdict") != "passed"
                or review_detail.get("phase1_attempt_id") != source_attempts[0].attempt_id
                or review_detail.get("output_sha256")
                != output_records[0].payload.get("artifact_digest")):
            raise OutcomeTransitionError("Phase 2 preclaim closure lacks accepted Phase 1 review")
        expected_case_bindings = {
            item["condition"]: {key: item[key] for key in (
                "intent_id", "work_id", "revision_hash")}
            for item in phase2_rows
        }
        bindings = []
        for candidate in state.evidence.values():
            if (candidate.payload.get("source") != "study_runtime_binding_committed"
                    or (registration_object["protocol_version"] in {5, 6, 7}
                        and candidate.payload.get("schema") != R.STUDY_RUNTIME_BINDING_SCHEMA)):
                continue
            try:
                binding_detail = json.loads(candidate.payload.get("detail") or "{}")
            except (TypeError, json.JSONDecodeError):
                continue
            if (binding_detail.get("study_id") == study
                    and binding_detail.get("case_token") == case
                    and binding_detail.get("registration_evidence_ref") == registration_ref
                    and binding_detail.get("case_work_bindings") == expected_case_bindings):
                bindings.append((candidate, binding_detail))
        if len(bindings) != 1:
            raise OutcomeTransitionError(
                "Phase 2 preclaim closure requires this case's exact committed binding")
        binding, binding_detail = bindings[0]
        if (binding.intent_id != record.intent_id
                or binding_detail.get("static_manifest_sha256")
                != registration_object.get("static_manifest_sha256")
                or binding_detail.get("phase1_attempt_id") != source_attempts[0].attempt_id
                or binding_detail.get("phase1_output_evidence_ref")
                != output_records[0].record_id
                or binding_detail.get("phase1_review_evidence_ref")
                != reviews[0].record_id
                or binding_detail.get("runtime_binding_sha256")
                != binding.payload.get("artifact_digest")
                or f"study/sha256/{binding.payload.get('artifact_digest')}"
                not in binding.payload.get("refs", [])):
            raise OutcomeTransitionError("Phase 2 preclaim binding refs are not canonical")
    expected_targets: list[str] = []
    if phase == "phase1":
        if condition != "source" or reason not in {
                "stale_source_revision", "registered_request_pin_invalid"}:
            raise OutcomeTransitionError("Phase 1 preclaim reason is invalid")
        expected_targets = [next(item["work_id"] for item in phase2_rows
                                 if item["condition"] == name) for name in order]
    else:
        if condition not in {"baseline", "expertise"}:
            raise OutcomeTransitionError("Phase 2 preclaim condition is invalid")
        if reason == "runtime_binding_invalid":
            binding_ref = R.ref(payload["runtime_binding_evidence_ref"],
                                "runtime_binding_evidence_ref")
            binding = state.evidence.get(binding_ref)
            try:
                binding_detail = json.loads(binding.payload.get("detail") or "{}")
            except (AttributeError, TypeError, json.JSONDecodeError):
                raise OutcomeTransitionError("runtime binding detail is missing or malformed") from None
            binding_digest = (binding.payload.get("artifact_digest")
                              if binding is not None else None)
            if (binding is None or binding.intent_id != record.intent_id
                    or binding.payload.get("source") != "study_runtime_binding_committed"
                    or (registration_object["protocol_version"] in {5, 6, 7}
                        and binding.payload.get("schema") != R.STUDY_RUNTIME_BINDING_SCHEMA)
                    or binding_detail.get("study_id") != study
                    or binding_detail.get("case_token") != case
                    or binding_detail.get("static_manifest_sha256")
                    != registration_object.get("static_manifest_sha256")
                    or binding_detail.get("registration_evidence_ref") != registration_ref
                    or binding_detail.get("case_work_bindings") != expected_case_bindings
                    or binding_detail.get("runtime_binding_sha256") != binding_digest
                    or f"study/sha256/{binding_digest}" not in binding.payload.get("refs", [])
                    or expected_proof != binding_digest):
                raise OutcomeTransitionError("runtime-binding preclaim must name its committed binding")
        elif payload["runtime_binding_evidence_ref"] is not None:
            raise OutcomeValidationError("non-binding preclaim cannot carry runtime binding ref")
        if reason not in {"stale_source_revision", "runtime_binding_invalid",
                          "registered_request_pin_invalid"}:
            raise OutcomeTransitionError("Phase 2 preclaim reason is invalid")
        pos = order.index(condition)
        if pos > 0:
            predecessor_condition = order[pos - 1]
            predecessor = next(item for item in phase2_rows
                               if item["condition"] == predecessor_condition)
            predecessor_work = state.work.get(predecessor["work_id"])
            predecessor_attempts = [attempt for attempt in state.attempts.values()
                                    if attempt.intent_id == predecessor["intent_id"]
                                    and attempt.work_id == predecessor["work_id"]]
            if (predecessor_work is None or predecessor_work.state != "completed"
                    or len(predecessor_attempts) != 1
                    or predecessor_attempts[0].outcome != "succeeded"):
                raise OutcomeTransitionError("preclaim second arm requires its successful predecessor")
        if pos + 1 < len(order):
            successor = next(item for item in phase2_rows
                             if item["condition"] == order[pos + 1])
            expected_targets = [successor["work_id"]]
    targets = payload["target_work_ids"]
    if targets != expected_targets:
        raise OutcomeTransitionError("preclaim skip target set differs from frozen causal order")
    for target_id in expected_targets:
        target = state.work.get(target_id)
        target_row = next(item for item in phase2_rows if item["work_id"] == target_id)
        target_attempts = [attempt for attempt in state.attempts.values()
                           if attempt.intent_id == target_row["intent_id"]
                           and attempt.work_id == target_id]
        if (target is None or target.state not in {"queued", "stale"}
                or target_attempts or state.intent(target_row["intent_id"]).revision_hash
                != target_row["revision_hash"]):
            raise OutcomeTransitionError("preclaim skip target is no longer eligible")
    request = {
        "study_id": study, "case_token": case, "phase": phase,
        "condition": condition, "reason_code": reason,
        "registration_evidence_ref": registration_ref,
        "runtime_binding_evidence_ref": payload["runtime_binding_evidence_ref"],
    }
    if R.require_request_hash(payload) != R.request_hash(
            R.STUDY_PRECLAIM_FAILED, record.intent_id, request):
        raise OutcomeValidationError("preclaim failure request hash is invalid")
    failure_key = (study, case, phase, condition)
    if failure_key in state.study_preclaim_failures:
        raise OutcomeConflictError("this registered work already has a preclaim closure")
    for work in (item, *(state.work[work_id] for work_id in expected_targets)):
        work.state = "failed" if work.work_id == failed_id else "skipped"
        work.updated_at = record.timestamp
        work.last_seq = record.seq
    state.study_preclaim_failures[failure_key] = _reserved(record, payload)


def _apply_work_interrupted(state: OutcomeState,
                            record: R.OutcomeRecord) -> None:
    """Replay a typed operator-stop, timeout, or project-scope revocation."""
    payload = _payload(record, R.WORK_INTERRUPTION_SCHEMA)
    allowed_fields = {
        "schema", "work_id", "from_state", "to_state", "cause", "reason",
        "revision_hash", "expected_revision_hash", "revocation_ref",
        "attempt_id", "attempt_from_state", "attempt_lease_generation",
        "attempt_outcome", "request_hash",
    }
    if set(payload) != allowed_fields:
        raise OutcomeValidationError("work interruption has unknown or missing fields")
    intent = state.intent(record.intent_id)
    work_id = R.identifier(payload.get("work_id"), "work_id")
    item = state.work.get(work_id)
    if item is None or item.intent_id != intent.intent_id:
        raise OutcomeNotFoundError(f"work item {work_id!r} does not exist")
    cause = payload.get("cause")
    if cause not in R.WORK_INTERRUPTION_CAUSES:
        raise OutcomeValidationError("work interruption cause is unsupported")
    from_state = R.text(payload.get("from_state"), "from_state", limit=64)
    to_state = R.text(payload.get("to_state"), "to_state", limit=64)
    assert from_state is not None and to_state is not None
    active_states = {"queued", "running", "waiting"}
    if item.state != from_state or from_state not in active_states:
        raise OutcomeStaleError("work interruption does not match active work state")
    if cause == "timeout" and from_state not in {"running", "waiting"}:
        raise OutcomeValidationError(
            "timeout interruption requires running or waiting work")
    if to_state != R.WORK_INTERRUPTION_TARGETS[cause]:
        raise OutcomeValidationError("work interruption target does not match its cause")
    revision = R._hash(payload.get("revision_hash"), "revision_hash")
    raw_expected_revision = payload.get("expected_revision_hash")
    expected_revision = (None if raw_expected_revision is None else
                         R._hash(raw_expected_revision,
                                 "expected_revision_hash"))
    if revision != intent.revision_hash or revision != item.revision_hash:
        raise OutcomeStaleError("work interruption is bound to a stale intent revision")
    if expected_revision is not None and expected_revision != revision:
        raise OutcomeStaleError("work interruption expected a stale intent revision")
    reason = R.detail_text(payload.get("reason"), "reason")
    if not reason:
        raise OutcomeValidationError("work interruption requires a reason")
    revocation_ref = R.ref(payload.get("revocation_ref"), "revocation_ref",
                           required=False)
    if cause == "revocation":
        if item.project_ref is None or revocation_ref is None:
            raise OutcomeValidationError(
                "project-scope revocation requires project work and a revocation reference")
        revocation = next((prior for prior in state.records
                           if prior.record_id == revocation_ref), None)
        if (revocation is None or revocation.intent_id != intent.intent_id
                or revocation.event != R.PROJECT_SCOPE_REVOKED
                or revocation.payload.get("project_id") != item.project_ref):
            raise OutcomeStaleError(
                "revocation reference does not revoke this work's project scope")
        link_id = R.identifier(revocation.payload.get("link_id"), "link_id")
        revoke_epoch = R.integer(revocation.payload.get("epoch"), "epoch",
                                 minimum=1)
        if state.project_scope_epochs.get(link_id) != revoke_epoch:
            raise OutcomeStaleError(
                "revocation reference has been superseded by a later scope epoch")
        if item.project_link_id is not None and link_id != item.project_link_id:
            raise OutcomeStaleError(
                "revocation reference does not match work's pinned project link")
        remaining_scopes = ([scope for link_key, scope in state.project_scopes.items()
                             if link_key == item.project_link_id]
                            if item.project_link_id is not None else
                            [scope for scope in state.project_scopes.values()
                             if scope.intent_id == intent.intent_id
                             and scope.payload.get("project_id") == item.project_ref])
        if remaining_scopes:
            raise OutcomeStaleError(
                "another active project scope remains; revocation does not stop this work")
    elif revocation_ref is not None:
        raise OutcomeValidationError(
            "revocation_ref is only valid for a revocation interruption")
    active_attempts = [attempt for attempt in state.attempts.values()
                       if attempt.intent_id == intent.intent_id
                       and attempt.work_id == work_id
                       and attempt.state in {"queued", "running"}]
    if len(active_attempts) > 1:
        raise OutcomeIntegrityError(
            "work interruption found multiple active attempts")
    attempt = active_attempts[0] if active_attempts else None
    attempt_id = (None if attempt is None else attempt.attempt_id)
    attempt_from_state = (None if attempt is None else attempt.state)
    attempt_lease = (None if attempt is None else attempt.lease_generation)
    expected_attempt_outcome = (
        None if attempt is None else
        R.WORK_INTERRUPTION_ATTEMPT_OUTCOMES[cause])
    if (payload.get("attempt_id") != attempt_id
            or payload.get("attempt_from_state") != attempt_from_state
            or payload.get("attempt_lease_generation") != attempt_lease
            or payload.get("attempt_outcome") != expected_attempt_outcome):
        raise OutcomeStaleError(
            "work interruption does not match the active attempt")
    if (attempt is not None
            and item.details.get("study_protocol_version") in {5, 6, 7}):
        raise OutcomeTransitionError(
            "v5 study attempts cannot be terminalized by generic interruption")
    if _has_unresolved_effect(state, intent.intent_id, work_id):
        raise OutcomeTransitionError(
            "work interruption cannot close unresolved effects")
    request = {
        "intent_id": intent.intent_id,
        "work_id": work_id,
        "cause": cause,
        "reason": reason,
        "expected_revision_hash": expected_revision,
        "revocation_ref": revocation_ref,
    }
    expected_request_hash = R.request_hash(
        R.WORK_INTERRUPTED, intent.intent_id, request)
    if payload.get("request_hash") != expected_request_hash:
        raise OutcomeValidationError("work interruption request hash is invalid")
    item.state = to_state
    item.closed_at = record.timestamp
    if cause == "revocation":
        item.stale_reason = reason
        item.stale_reference = revocation_ref
    item.last_seq = record.seq
    if attempt is not None:
        attempt.state = "terminal"
        attempt.outcome = expected_attempt_outcome
        attempt.detail = reason
        attempt.evidence_refs = []
        attempt.finished_at = record.timestamp
        attempt.finish_record_id = record.record_id
        attempt.last_seq = record.seq
    if to_state in R.WORK_TERMINAL_STATES:
        item.closed_at = _at(record)
    elif to_state == "queued":
        item.closed_at = None


def _apply_work_cancellation_requested(
        state: OutcomeState, record: R.OutcomeRecord) -> None:
    """Replay a nonterminal cancellation request bound to one backend effect."""
    payload = _payload(record, R.WORK_CANCELLATION_REQUEST_SCHEMA)
    allowed = {
        "schema", "work_id", "attempt_id", "revision_hash",
        "lease_generation", "effect_ref", "effect_key", "cause",
        "reason", "link_id", "scope_ref", "scope_epoch", "status",
        "request_hash",
    }
    if set(payload) != allowed:
        raise OutcomeValidationError(
            "work cancellation request has unknown or missing fields")
    intent = state.intent(record.intent_id)
    work_id = R.identifier(payload.get("work_id"), "work_id")
    attempt_id = R.identifier(payload.get("attempt_id"), "attempt_id")
    revision_hash = R._hash(payload.get("revision_hash"), "revision_hash")
    lease_generation = R.lease_generation(payload.get("lease_generation"))
    effect_ref = R.ref(payload.get("effect_ref"), "effect_ref")
    effect_key = R.text(payload.get("effect_key"), "effect_key",
                        limit=R.MAX_REF)
    cause = payload.get("cause")
    if cause not in R.WORK_INTERRUPTION_CAUSES:
        raise OutcomeValidationError(
            "work cancellation request cause is unsupported")
    reason = R.detail_text(payload.get("reason"), "reason")
    if not reason:
        raise OutcomeValidationError(
            "work cancellation request requires a reason")
    link_id = R.identifier(payload.get("link_id"), "link_id")
    scope_ref = R.identifier(payload.get("scope_ref"), "scope_ref")
    scope_epoch = R.integer(payload.get("scope_epoch"), "scope_epoch",
                            minimum=1)
    if payload.get("status") != "pending":
        raise OutcomeValidationError(
            "new work cancellation request must be pending")
    if revision_hash != intent.revision_hash:
        raise OutcomeStaleError(
            "work cancellation request is bound to a stale revision")
    work = state.work.get(work_id)
    attempt = state.attempts.get(attempt_id)
    if (work is None or work.intent_id != intent.intent_id
            or work.state not in {"running", "waiting"}
            or work.revision_hash != revision_hash
            or attempt is None or attempt.intent_id != intent.intent_id
            or attempt.work_id != work_id or attempt.state != "running"
            or attempt.revision_hash != revision_hash
            or attempt.lease_generation != lease_generation):
        raise OutcomeStaleError(
            "work cancellation request does not match the active attempt")
    effect = state.effects.get(effect_ref)
    if (effect is None or effect.intent_id != intent.intent_id
            or effect.payload.get("attempt_id") != attempt_id
            or effect.payload.get("effect_key") != effect_key
            or effect.payload.get("state") not in {"intended", "uncertain"}):
        raise OutcomeStaleError(
            "work cancellation request requires its exact unresolved effect")
    receipt = effect.payload.get("observed_receipt") or {}
    latest_for_key = sorted(
        (item for item in state.effects.values()
         if item.intent_id == intent.intent_id
         and item.payload.get("attempt_id") == attempt_id
         and item.payload.get("effect_key") == effect_key),
        key=lambda item: item.seq)
    if not latest_for_key or latest_for_key[-1].record_id != effect_ref:
        raise OutcomeStaleError(
            "work cancellation request effect is not the latest receipt")
    if (receipt.get("effect_kind") != "project_backend"
            or receipt.get("link_id") != link_id
            or receipt.get("scope_ref") != scope_ref
            or receipt.get("scope_epoch") != scope_epoch
            or effect.payload.get("lease_generation") != lease_generation
            or effect.payload.get("revision_hash") != revision_hash):
        raise OutcomeStaleError(
            "work cancellation request effect scope or lease does not match")
    if cause == "revocation":
        if work.project_ref is None or work.project_link_id != link_id:
            raise OutcomeStaleError(
                "revocation cancellation does not match work's project link")
    pending = [request for request in state.cancellation_requests.values()
               if request.intent_id == intent.intent_id
               and request.payload.get("attempt_id") == attempt_id
               and request.payload.get("status") == "pending"]
    if pending:
        raise OutcomeConflictError(
            "the active attempt already has a pending cancellation request")
    request_hash = R.request_hash(
        R.WORK_CANCELLATION_REQUESTED, intent.intent_id,
        {name: payload[name] for name in allowed
         if name not in {"schema", "request_hash", "status"}})
    if R.require_request_hash(payload) != request_hash:
        raise OutcomeValidationError(
            "work cancellation request hash is invalid")
    state.cancellation_requests[record.record_id] = _reserved(record, payload)


def _apply_work_cancellation_finalized(
        state: OutcomeState, record: R.OutcomeRecord) -> None:
    """Replay the resolution marker after effect and interruption records."""
    payload = _payload(record, R.WORK_CANCELLATION_FINALIZED_SCHEMA)
    allowed = {
        "schema", "request_ref", "effect_terminal_ref", "revocation_ref",
        "interruption_ref", "status", "request_hash",
    }
    if set(payload) != allowed:
        raise OutcomeValidationError(
            "work cancellation finalization has unknown or missing fields")
    request_ref = R.ref(payload.get("request_ref"), "request_ref")
    effect_terminal_ref = R.ref(
        payload.get("effect_terminal_ref"), "effect_terminal_ref")
    revocation_ref = R.ref(payload.get("revocation_ref"),
                           "revocation_ref", required=False)
    interruption_ref = R.ref(
        payload.get("interruption_ref"), "interruption_ref")
    if payload.get("status") != "resolved":
        raise OutcomeValidationError(
            "work cancellation finalization status must be resolved")
    request = state.cancellation_requests.get(request_ref)
    if request is None or request.intent_id != record.intent_id:
        raise OutcomeNotFoundError(
            "work cancellation request does not exist")
    data = request.payload
    if data.get("status") != "pending":
        raise OutcomeStaleError(
            "work cancellation request is already resolved")
    effect = state.effects.get(effect_terminal_ref)
    if (effect is None or effect.intent_id != record.intent_id
            or effect.payload.get("attempt_id") != data.get("attempt_id")
            or effect.payload.get("effect_key") != data.get("effect_key")
            or effect.payload.get("state") in {"intended", "uncertain"}):
        raise OutcomeTransitionError(
            "work cancellation cannot finalize before its effect resolves")
    effect_receipt = effect.payload.get("observed_receipt") or {}
    if (effect_receipt.get("effect_kind") != "project_backend"
            or effect_receipt.get("link_id") != data.get("link_id")
            or effect_receipt.get("scope_ref") != data.get("scope_ref")
            or effect_receipt.get("scope_epoch") != data.get("scope_epoch")):
        raise OutcomeStaleError(
            "resolved effect receipt differs from the cancellation scope")
    latest_effects = sorted(
        (item for item in state.effects.values()
         if item.intent_id == record.intent_id
         and item.payload.get("attempt_id") == data.get("attempt_id")
         and item.payload.get("effect_key") == data.get("effect_key")),
        key=lambda item: item.seq)
    if not latest_effects or latest_effects[-1].record_id != effect_terminal_ref:
        raise OutcomeStaleError(
            "cancellation finalization must reference the latest effect receipt")
    interruption = next((item for item in state.records
                         if item.record_id == interruption_ref), None)
    if (interruption is None or interruption.intent_id != record.intent_id
            or interruption.event != R.WORK_INTERRUPTED
            or interruption.payload.get("work_id") != data.get("work_id")
            or interruption.payload.get("cause") != data.get("cause")
            or interruption.payload.get("attempt_id") != data.get("attempt_id")
            or interruption.seq <= effect.seq):
        raise OutcomeStaleError(
            "work cancellation interruption does not follow the effect receipt")
    if data.get("cause") == "revocation":
        revocation = next((item for item in state.records
                           if item.record_id == revocation_ref), None)
        if (revocation is None or revocation.intent_id != record.intent_id
                or revocation.event != R.PROJECT_SCOPE_REVOKED
                or revocation.payload.get("link_id") != data.get("link_id")
                or revocation.seq <= effect.seq
                or interruption.payload.get("revocation_ref") != revocation_ref
                or revocation.seq >= interruption.seq):
            raise OutcomeStaleError(
                "revocation cancellation is not bound to its exact ordered revoke")
    elif revocation_ref is not None:
        raise OutcomeValidationError(
            "non-revocation cancellation cannot reference a scope revoke")
    request_hash = R.request_hash(
        R.WORK_CANCELLATION_FINALIZED, record.intent_id,
        {name: payload[name] for name in allowed
         if name not in {"schema", "request_hash"}})
    if R.require_request_hash(payload) != request_hash:
        raise OutcomeValidationError(
            "work cancellation finalization hash is invalid")
    data["status"] = "resolved"
    data["effect_terminal_ref"] = effect_terminal_ref
    data["revocation_ref"] = revocation_ref
    data["interruption_ref"] = interruption_ref


def _check_claimable(state: OutcomeState, intent: IntentState,
                     item: WorkItem) -> None:
    if intent.state not in ("accepted", "running"):
        raise OutcomeTransitionError(
            f"intent is {intent.state}; no new attempt may start")
    if item.state not in ("queued", "running"):
        raise OutcomeTransitionError(
            f"work {item.work_id!r} is {item.state} and cannot accept an "
            "attempt")
    if any(request.intent_id == intent.intent_id
           and request.payload.get("work_id") == item.work_id
           and request.payload.get("status") == "pending"
           for request in state.cancellation_requests.values()):
        raise OutcomeTransitionError(
            "work is blocked by a pending cancellation request")
    if (item.workflow_node is not None
            and item.workflow_node.get("node_type") == "branch"):
        raise OutcomeTransitionError(
            "branch nodes require a recorded approved decision, not an attempt")
    if (item.workflow_node is not None
            and item.workflow_node.get("node_type") == "consultation"):
        raise OutcomeTransitionError(
            "consultation nodes resolve through an approved gate, not an attempt")
    if item.revision_hash != intent.revision_hash:
        raise OutcomeStaleError(
            "the work item is bound to a superseded intent revision")
    if not _workflow_branch_prerequisites_satisfied(state, item):
        raise OutcomeTransitionError(
            "work is waiting for a branch outcome selection")
    unresolved = _unresolved_work_prerequisites(state, item)
    if unresolved:
        raise OutcomeTransitionError(
            "work prerequisites are not complete: "
            + ", ".join(unresolved))


def _work_prerequisite_ids(state: OutcomeState, item: WorkItem) -> list[str]:
    """Combine legacy work dependencies and persisted typed graph edges."""
    dependencies = set(item.depends_on)
    dependencies.update(
        edge["parent_id"]
        for edge in state.workflow_edges.get(item.intent_id, [])
        if edge.get("edge_type") == "depends_on"
        and edge.get("child_id") == item.work_id
    )
    return sorted(dependencies)


def _unresolved_work_prerequisites(
        state: OutcomeState, item: WorkItem) -> list[str]:
    dependencies = _work_prerequisite_ids(state, item)
    if (item.workflow_node is not None
            and item.workflow_node.get("node_type") == "join"
            and item.workflow_node.get("join_policy") == "any"):
        # Typed graph parents are alternatives for this join. Legacy work
        # dependencies that have no matching typed edge remain all-parent
        # prerequisites. This does not cancel remaining parents or merge
        # their outputs.
        typed_parents = {
            edge["parent_id"]
            for edge in state.workflow_edges.get(item.intent_id, [])
            if edge.get("edge_type") == "depends_on"
            and edge.get("child_id") == item.work_id
        }
        legacy_parents = set(item.depends_on) - typed_parents
        legacy_unresolved = [
            dependency_id for dependency_id in legacy_parents
            if state.work[dependency_id].state != "completed"
        ]
        if (typed_parents
                and any(state.work[dependency_id].state == "completed"
                        for dependency_id in typed_parents)):
            return sorted(legacy_unresolved)
        if typed_parents:
            return sorted(legacy_unresolved + [
                dependency_id for dependency_id in typed_parents
                if state.work[dependency_id].state != "completed"
            ])
    return [dependency_id for dependency_id in dependencies
            if state.work[dependency_id].state != "completed"]


def _workflow_branch_prerequisites_satisfied(
        state: OutcomeState, item: WorkItem) -> bool:
    """Wait for all controlling branches; any matching route activates work."""
    incoming = [
        edge for edge in state.workflow_edges.get(item.intent_id, [])
        if edge.get("edge_type") == "branch_outcome"
        and edge.get("child_id") == item.work_id
    ]
    if not incoming:
        return True
    parents = {edge["parent_id"] for edge in incoming}
    selections = {
        parent_id: state.branch_selections.get(parent_id)
        for parent_id in parents
    }
    if any(selection is None for selection in selections.values()):
        return False
    return any(
        selections[edge["parent_id"]].payload.get("revision_hash")
        == item.revision_hash
        and selections[edge["parent_id"]].payload.get("outcome")
        == edge["branch_outcome"]
        for edge in incoming)


def _branch_children_skipped_after_selection(
        state: OutcomeState, branch_id: str, outcome: str) -> list[str]:
    """Return children whose every controlling branch resolved away from them."""
    branch_edges = [
        edge for edge in state.workflow_edges.get(
            state.work[branch_id].intent_id, [])
        if edge.get("edge_type") == "branch_outcome"
    ]
    children = {
        edge["child_id"] for edge in branch_edges
        if edge["parent_id"] == branch_id
    }
    skipped: list[str] = []
    for child_id in children:
        controls = [edge for edge in branch_edges
                    if edge["child_id"] == child_id]
        all_resolved = True
        selected_by_any = False
        for edge in controls:
            parent_id = edge["parent_id"]
            if parent_id == branch_id:
                selected_outcome = outcome
            else:
                selection = state.branch_selections.get(parent_id)
                if (selection is None
                        or selection.payload.get("revision_hash")
                        != state.work[branch_id].revision_hash):
                    all_resolved = False
                    break
                selected_outcome = selection.payload.get("outcome")
            if selected_outcome == edge["branch_outcome"]:
                selected_by_any = True
        if all_resolved and not selected_by_any:
            skipped.append(child_id)
    return sorted(skipped)


def _has_unresolved_effect(state: OutcomeState, intent_id: str,
                           work_id: str) -> bool:
    """Return whether a prior effect fence still requires reconciliation."""
    latest: dict[tuple[str, str, str], ReservedRecord] = {}
    for record in state.effects.values():
        if record.intent_id != intent_id:
            continue
        effect_key = record.payload.get("effect_key")
        attempt = state.attempts.get(record.payload.get("attempt_id"))
        if isinstance(effect_key, str) and attempt is not None \
                and attempt.work_id == work_id:
            key = (record.intent_id, attempt.work_id, effect_key)
            previous = latest.get(key)
            if previous is None or record.seq > previous.seq:
                latest[key] = record
    for record in latest.values():
        payload = record.payload
        if (record.intent_id == intent_id
                and payload.get("state") in ("intended", "uncertain")):
            attempt = state.attempts.get(payload.get("attempt_id"))
            if attempt is not None and attempt.work_id == work_id:
                return True
    return False


def _has_any_unresolved_effect(state: OutcomeState, intent_id: str) -> bool:
    latest: dict[tuple[str, str, str], ReservedRecord] = {}
    for record in state.effects.values():
        if record.intent_id != intent_id:
            continue
        effect_key = record.payload.get("effect_key")
        attempt = state.attempts.get(record.payload.get("attempt_id"))
        if isinstance(effect_key, str) and attempt is not None:
            key = (record.intent_id, attempt.work_id, effect_key)
            previous = latest.get(key)
            if previous is None or record.seq > previous.seq:
                latest[key] = record
    return any(record.payload.get("state") in ("intended", "uncertain")
               for record in latest.values())


def _attempt_payload(record: R.OutcomeRecord) -> dict[str, Any]:
    return _payload(record, R.ATTEMPT_SCHEMA)


def _apply_attempt_queued(state: OutcomeState,
                          record: R.OutcomeRecord) -> None:
    payload = _attempt_payload(record)
    intent = state.intent(record.intent_id)
    if intent.state not in ("accepted", "running"):
        raise OutcomeTransitionError(
            f"intent is {intent.state}; an attempt cannot be queued")
    attempt_id = R.identifier(payload.get("attempt_id"), "attempt_id")
    if attempt_id in state.attempts:
        raise OutcomeConflictError(f"attempt {attempt_id!r} already exists")
    work_id = R.identifier(payload.get("work_id"), "work_id")
    item = state.work.get(work_id)
    if item is None or item.intent_id != intent.intent_id:
        raise OutcomeNotFoundError(f"work item {work_id!r} does not exist")
    if item.details.get("study_protocol_version") in {5, 6, 7}:
        raise OutcomeTransitionError("v5 study attempts must use the atomic start claim")
    _check_claimable(state, intent, item)
    revision_hash = R._hash(payload.get("revision_hash"), "revision_hash")
    revision = state.revision(intent.intent_id, revision_hash)
    if revision.revision_hash != item.revision_hash:
        raise OutcomeStaleError(
            "the attempt revision does not match the work item")
    revision_number = R.integer(payload.get("revision"), "revision", minimum=1)
    if revision_number != revision.revision:
        raise OutcomeValidationError(
            "attempt revision number does not match its revision hash")
    project_link_id = R.ref(
        payload.get("project_link_id"), "project_link_id", required=False)
    if project_link_id != item.project_link_id:
        raise OutcomeStaleError(
            "queued attempt project link does not match its work item")
    attempt_state = R.text(payload.get("state"), "state", limit=64)
    if attempt_state != "queued":
        raise OutcomeValidationError("a queued attempt must be queued")
    state.attempts[attempt_id] = Attempt(
        attempt_id=attempt_id, intent_id=intent.intent_id,
        work_id=work_id, revision=revision.revision,
        revision_hash=revision.revision_hash, state="queued", outcome=None,
        worker_ref=R.ref(payload.get("worker_ref"), "worker_ref",
                         required=False),
        assignment_ref=R.ref(payload.get("assignment_ref"),
                             "assignment_ref", required=False),
        baseline_ref=R.ref(payload.get("baseline_ref"), "baseline_ref",
                           required=False),
        lease_generation=R.lease_generation(payload.get("lease_generation")),
        lease_ref=R.ref(payload.get("lease_ref"), "lease_ref", required=False),
        created_at=_at(record), started_at=None, finished_at=None,
        detail=None, evidence_refs=[], last_seq=record.seq,
        project_link_id=project_link_id)


def _check_v5_claim_replay(state: OutcomeState, item: WorkItem,
                          claim: dict[str, Any], previous: str | None,
                          study_request: Any) -> None:
    """Bind a replayed v5/v6 claim to its canonical registration and order."""
    version = item.details.get("study_protocol_version")
    committed = state.study_registrations.get(item.details.get("study_id"))
    if (set(claim) != {"registration_evidence_ref", "phase", "case_token",
                      "condition", "runtime_binding_evidence_ref"}
            or committed is None
            or claim["registration_evidence_ref"] != committed.record_id
            or committed.payload["registration"]["protocol_version"] != version
            or version not in {5, 6, 7}):
        raise OutcomeTransitionError("paired-study claim lacks its canonical registration")
    if previous is not None or any(a.work_id == item.work_id for a in state.attempts.values()):
        raise OutcomeTransitionError("v5 work already has an attempt; retries are prohibited")
    registration = committed.payload["registration"]
    if (not isinstance(study_request, dict)
            or set(study_request) != {"request_envelope_sha256", "request_body_sha256"}):
        raise OutcomeIntegrityError("v5 start record lacks exact request hash pins")
    for key, value in study_request.items():
        try:
            R._hash(value, key)
        except OutcomeError as exc:
            raise OutcomeIntegrityError(str(exc)) from None
    if (state.intent(committed.intent_id).revision_hash
            != registration["registration_intent_revision_hash"]):
        raise OutcomeStaleError("v5 registration owner revision is stale")
    case = claim["case_token"]
    phase = claim["phase"]
    condition = claim["condition"]
    planned = registration["planned_works"]
    if not any(row["work_id"] == item.work_id and row["intent_id"] == item.intent_id
               and row["revision_hash"] == item.revision_hash for row in planned):
        raise OutcomeTransitionError("v5 work is outside its canonical registration")
    first_case = registration["case_order"][0]
    if case != first_case and any(
            state.work[row["work_id"]].state not in {"completed", "failed", "cancelled", "skipped"}
            for row in planned if row["case_token"] == first_case):
        raise OutcomeTransitionError("earlier v5 case has not reached a terminal state")
    binding_ref = claim["runtime_binding_evidence_ref"]
    if phase == "phase1":
        if binding_ref is not None:
            raise OutcomeTransitionError("v5 Phase 1 claim cannot name a runtime binding")
        expected = registration.get("phase1_request_hashes", {}).get(case)
        if study_request != expected:
            raise OutcomeIntegrityError("v5 Phase 1 request hashes differ from registration pins")
        return
    binding = state.evidence.get(binding_ref) if isinstance(binding_ref, str) else None
    source = next(row for row in planned if row["case_token"] == case and row["phase"] == "phase1")
    if (state.work[source["work_id"]].state != "completed"
            or state.intent(source["intent_id"]).revision_hash != source["revision_hash"]
            or binding is None or binding.intent_id != committed.intent_id
            or binding.payload.get("schema") != R.STUDY_RUNTIME_BINDING_SCHEMA):
        raise OutcomeTransitionError("v5 Phase 2 requires the current source and runtime binding")
    try:
        detail = json.loads(binding.payload["detail"])
        source_attempt = state.attempts[detail["phase1_attempt_id"]]
        output = state.evidence[detail["phase1_output_evidence_ref"]]
        review = state.evidence[detail["phase1_review_evidence_ref"]]
        review_detail = json.loads(review.payload["detail"])
    except (KeyError, TypeError, ValueError):
        raise OutcomeTransitionError("v5 runtime binding detail is malformed") from None
    arm_pins = {row["condition"]: {
        key: row[key] for key in ("intent_id", "work_id", "revision_hash")}
        for row in planned if row["case_token"] == case and row["phase"] == "phase2"}
    if (detail.get("registration_evidence_ref") != committed.record_id
            or detail.get("study_id") != registration["study_id"]
            or detail.get("case_token") != case
            or detail.get("static_manifest_sha256") != registration["static_manifest_sha256"]
            or detail.get("source_revision_id_sha256") != source["revision_hash"]
            or detail.get("case_work_bindings") != arm_pins
            or source_attempt.work_id != source["work_id"]
            or source_attempt.revision_hash != source["revision_hash"]
            or source_attempt.outcome != "succeeded"
            or output.record_id not in source_attempt.evidence_refs
            or output.payload.get("source") != "model_output"
            or review.intent_id != source_attempt.intent_id
            or review.payload.get("source") != "study_phase1_review"
            or review.payload.get("revision_hash") != source["revision_hash"]
            or review_detail.get("phase1_attempt_id") != source_attempt.attempt_id
            or review_detail.get("study_id") != registration["study_id"]
            or review_detail.get("case_token") != case
            or review_detail.get("verdict") != "passed"
            or review_detail.get("output_sha256") != output.payload.get("artifact_digest")
            or binding.payload["runtime_binding"]["phase1_output_sha256"]
            != output.payload.get("artifact_digest")
            or detail.get("phase1_review_record_sha256") != review.payload.get("artifact_digest")):
        raise OutcomeTransitionError("v5 runtime binding differs from the registered source")
    request_pins = R.v5_runtime_binding_request_hashes(binding.payload["runtime_binding"])
    if request_pins.get(condition) != study_request:
        raise OutcomeIntegrityError("v5 Phase 2 request hashes differ from runtime-binding pins")
    order = registration["condition_order_by_case"][case]
    if condition == order[1] and not any(
            state.work[row["work_id"]].state == "completed" for row in planned
            if row["case_token"] == case and row["phase"] == phase and row["condition"] == order[0]):
        raise OutcomeTransitionError("v5 second arm requires a successful first arm")


def _apply_attempt_started(state: OutcomeState,
                           record: R.OutcomeRecord) -> None:
    payload = _attempt_payload(record)
    intent = state.intent(record.intent_id)
    if intent.state not in ("accepted", "running"):
        raise OutcomeTransitionError(
            f"intent is {intent.state}; an attempt cannot start")
    attempt_id = R.identifier(payload.get("attempt_id"), "attempt_id")
    work_id = R.identifier(payload.get("work_id"), "work_id")
    item = state.work.get(work_id)
    if item is None or item.intent_id != intent.intent_id:
        raise OutcomeNotFoundError(f"work item {work_id!r} does not exist")
    _check_claimable(state, intent, item)
    revision_hash = R._hash(payload.get("revision_hash"), "revision_hash")
    revision = state.revision(intent.intent_id, revision_hash)
    if revision.revision_hash != item.revision_hash:
        raise OutcomeStaleError(
            "the attempt revision does not match the work item")
    revision_number = R.integer(payload.get("revision"), "revision", minimum=1)
    if revision_number != revision.revision:
        raise OutcomeValidationError(
            "attempt revision number does not match its revision hash")
    quota_check = payload.get("quota_enforcement_checked")
    raw_quota_reservation_id = payload.get("quota_reservation_id")
    quota_reservation_id = (
        R.identifier(raw_quota_reservation_id, "quota_reservation_id")
        if raw_quota_reservation_id is not None else None)
    if quota_check is not None and quota_check is not True:
        raise OutcomeValidationError(
            "attempt quota enforcement marker is invalid")
    # Records predating quota enforcement remain replayable. Every new start
    # record carries the marker and is checked against the preceding journal
    # state so an active hard cap cannot be bypassed by tampering with callers.
    if quota_check is True or quota_reservation_id is not None:
        from .quota import validate_attempt_reservation
        validate_attempt_reservation(
            state, intent_id=intent.intent_id, work_id=work_id,
            revision_hash=revision.revision_hash, at_ms=record.timestamp,
            reservation_id=quota_reservation_id,
            work_last_seq=item.last_seq)
    project_link_id = R.ref(
        payload.get("project_link_id"), "project_link_id", required=False)
    if project_link_id != item.project_link_id:
        raise OutcomeStaleError(
            "attempt project link does not match its work item")
    from .expertise import validate_attempt_pins
    expertise_pins = validate_attempt_pins(state, record, payload)
    previous = payload.get("previous_state")
    if previous not in (None, "queued"):
        raise OutcomeValidationError(
            "attempt previous_state must be null or 'queued'")
    attempt = state.attempts.get(attempt_id)
    study_claim = payload.get("study_claim")
    version = item.details.get("study_protocol_version")
    if is_paired_study_version(version):
        if (not isinstance(study_claim, dict)
                or study_claim.get("case_token") != item.details.get("case_token")
                or study_claim.get("phase") != item.details.get("phase")
                or study_claim.get("condition") != item.details.get("condition")):
            raise OutcomeTransitionError("v4 attempt is missing its durable matching study claim")
        if version in {5, 6, 7}:
            _check_v5_claim_replay(
                state, item, study_claim, previous, payload.get("study_request"))
        expected_expertise = (["resume-canonical-state"]
                              if study_claim.get("phase") == "phase2"
                              and study_claim.get("condition") == "expertise" else [])
        actual_expertise = [pin.get("expertise_id") for pin in expertise_pins]
        if actual_expertise != expected_expertise:
            raise OutcomeTransitionError("v4 attempt treatment pins differ from its condition")
        if expected_expertise:
            registration_evidence = state.evidence.get(
                study_claim.get("registration_evidence_ref"))
            try:
                registration_detail = json.loads(
                    registration_evidence.payload.get("detail") or "{}")
                planned = registration_detail["planned_works"]
                frozen_registration = {
                    "protocol_version": version,
                    "static_manifest_sha256": registration_detail.get("static_manifest_sha256"),
                    "study_id": registration_detail["study_id"],
                    "planned_works": [{
                        **row,
                        "prompt_sha256": state.work[row["work_id"]].details[
                            "frozen_prompt_sha256"],
                    } for row in planned],
                }
                _validate_v4_expertise_task_fit(
                    state, intent_id=intent.intent_id,
                    revision_hash=revision_hash,
                    registration=frozen_registration,
                    case_token=study_claim["case_token"],
                    pins=expertise_pins)
            except (KeyError, TypeError, AttributeError, json.JSONDecodeError,
                    ValueError) as exc:
                raise OutcomeTransitionError(
                    f"v4 expertise task-fit pin is invalid: {exc}") from None
    elif study_claim is not None:
        raise OutcomeValidationError("non-v4 attempt cannot contain a v4 study claim")
    if previous is None:
        if attempt is not None:
            raise OutcomeConflictError(
                f"attempt {attempt_id!r} already exists")
        if any(other.work_id == work_id and other.state == "running"
               for other in state.attempts.values()):
            raise OutcomeTransitionError(
                "another attempt is already running for this work item")
        attempt = Attempt(
            attempt_id=attempt_id, intent_id=intent.intent_id,
            work_id=work_id, revision=revision.revision,
            revision_hash=revision.revision_hash, state="queued",
            outcome=None,
            worker_ref=None, assignment_ref=None, baseline_ref=None,
            lease_generation=R.lease_generation(
                payload.get("lease_generation")),
            lease_ref=None, created_at=_at(record), started_at=None,
            finished_at=None, detail=None, evidence_refs=[],
            last_seq=record.seq, expertise_pins=expertise_pins,
            project_link_id=project_link_id,
            quota_reservation_id=quota_reservation_id,
            study_claim=dict(study_claim) if study_claim is not None else None)
        state.attempts[attempt_id] = attempt
    else:
        if attempt is None:
            raise OutcomeNotFoundError(
                f"queued attempt {attempt_id!r} does not exist")
        if attempt.state != "queued":
            raise OutcomeTransitionError(
                f"attempt {attempt_id!r} is {attempt.state}, not queued")
        if attempt.work_id != work_id:
            raise OutcomeValidationError(
                "the started attempt does not belong to this work item")
        if attempt.project_link_id != project_link_id:
            raise OutcomeStaleError(
                "queued attempt project link changed before start")
        if attempt.revision_hash != revision.revision_hash:
            raise OutcomeStaleError(
                "the attempt revision does not match the work item")
        if any(other.attempt_id != attempt_id and other.work_id == work_id
               and other.state == "running"
               for other in state.attempts.values()):
            raise OutcomeTransitionError(
                "another attempt is already running for this work item")
        if attempt.expertise_pins and attempt.expertise_pins != expertise_pins:
            raise OutcomeStaleError("queued attempt expertise pins changed before start")
        if (attempt.quota_reservation_id is not None
                and attempt.quota_reservation_id != quota_reservation_id):
            raise OutcomeStaleError(
                "queued attempt quota reservation changed before start")
        attempt.expertise_pins = expertise_pins
        attempt.quota_reservation_id = quota_reservation_id
        if study_claim is not None:
            attempt.study_claim = dict(study_claim)
    attempt.state = "running"
    item.ever_started = True
    attempt.worker_ref = R.ref(
        payload.get("worker_ref"), "worker_ref", required=False)
    attempt.assignment_ref = R.ref(
        payload.get("assignment_ref"), "assignment_ref", required=False)
    attempt.baseline_ref = R.ref(
        payload.get("baseline_ref"), "baseline_ref", required=False)
    attempt.lease_generation = R.lease_generation(
        payload.get("lease_generation"))
    attempt.lease_ref = R.ref(
        payload.get("lease_ref"), "lease_ref", required=False)
    attempt.started_at = _at(record)
    attempt.last_seq = record.seq
    if item.state == "queued":
        item.state = "running"
        item.updated_at = max(item.updated_at, _at(record))
        item.last_seq = record.seq
    if intent.state == "accepted":
        intent.state = "running"


def _apply_attempt_finished(state: OutcomeState,
                            record: R.OutcomeRecord) -> None:
    payload = _attempt_payload(record)
    intent = state.intent(record.intent_id)
    attempt_id = R.identifier(payload.get("attempt_id"), "attempt_id")
    attempt = state.attempts.get(attempt_id)
    if attempt is None or attempt.intent_id != intent.intent_id:
        raise OutcomeNotFoundError(f"attempt {attempt_id!r} does not exist")
    if attempt.state != "running":
        raise OutcomeTransitionError(
            f"attempt {attempt_id!r} is {attempt.state}; only a running "
            "attempt can finish")
    if any(request.intent_id == intent.intent_id
           and request.payload.get("attempt_id") == attempt_id
           and request.payload.get("status") == "pending"
           for request in state.cancellation_requests.values()):
        raise OutcomeTransitionError(
            "attempt cannot finish while its cancellation request is pending")
    outcome = R.text(payload.get("outcome"), "outcome", limit=64)
    if outcome not in R.ATTEMPT_OUTCOMES:
        raise OutcomeValidationError(
            f"attempt outcome must be one of {R.ATTEMPT_OUTCOMES}")
    terminal = R.text(payload.get("state"), "state", limit=64)
    if terminal != "terminal":
        raise OutcomeValidationError("a finished attempt must be terminal")
    payload_work = R.identifier(payload.get("work_id"), "work_id")
    if payload_work != attempt.work_id:
        raise OutcomeValidationError(
            "the finished attempt does not match its work item")
    payload_revision = R._hash(
        payload.get("revision_hash"), "revision_hash")
    if payload_revision != attempt.revision_hash:
        raise OutcomeStaleError(
            "the finished attempt does not match its revision")
    payload_number = R.integer(
        payload.get("revision"), "revision", minimum=1)
    if payload_number != attempt.revision:
        raise OutcomeValidationError(
            "the finished attempt revision number is inconsistent")
    finishing_generation = R.lease_generation(
        payload.get("lease_generation"))
    if finishing_generation != attempt.lease_generation:
        raise OutcomeStaleError(
            "the lease generation does not match the running attempt")
    work = state.work.get(attempt.work_id)
    if work is not None and work.details.get("study_protocol_version") in {5, 6, 7}:
        version = work.details["study_protocol_version"]
        receipt = payload.get("native_dispatch_receipt")
        if not isinstance(receipt, dict) or set(receipt) != {
                "schema", "protocol_version", "registration_evidence_ref",
                "request_envelope_sha256", "request_body_sha256", "outcome",
                "evidence_ref", "artifact_digest"}:
            raise OutcomeIntegrityError("v5 attempt finish lacks an exact native dispatch receipt")
        expected_receipt_schemas = {
            f"ozagia.stage3_v{version}_native_dispatch_receipt.v1"}
        # Earlier v5 studies used this unversioned receipt tag. Keep it
        # replayable while new v5/v6 calls emit protocol-specific tags.
        if version == 5:
            expected_receipt_schemas.add("ozagia.study_native_dispatch_receipt.v1")
        if (receipt.get("schema") not in expected_receipt_schemas
                or receipt.get("protocol_version") != version
                or receipt.get("outcome") != outcome):
            raise OutcomeIntegrityError("v5 native dispatch receipt schema or outcome is invalid")
        starts = [prior for prior in state.records
                  if prior.event == R.ATTEMPT_STARTED
                  and prior.payload.get("attempt_id") == attempt_id]
        if len(starts) != 1:
            raise OutcomeIntegrityError("v5 attempt has no unique start record")
        start = starts[0].payload
        claim = start.get("study_claim")
        request = start.get("study_request")
        if (not isinstance(claim, dict) or not isinstance(request, dict)
                or receipt.get("registration_evidence_ref")
                    != claim.get("registration_evidence_ref")
                or receipt.get("request_envelope_sha256")
                    != request.get("request_envelope_sha256")
                or receipt.get("request_body_sha256")
                    != request.get("request_body_sha256")):
            raise OutcomeIntegrityError("v5 receipt does not match the exact claimed registration/request")
        evidence_refs = R.ref_list(payload.get("evidence_refs"), "evidence_refs",
                                   limit=R.MAX_EVIDENCE_REFS)
        if evidence_refs != [receipt.get("evidence_ref")]:
            raise OutcomeIntegrityError("v5 receipt must bind the sole terminal evidence record")
        evidence = state.evidence.get(receipt["evidence_ref"])
        if evidence is None or evidence.intent_id != attempt.intent_id:
            raise OutcomeIntegrityError("v5 receipt evidence is missing or belongs to another intent")
        if evidence.seq <= starts[0].seq:
            raise OutcomeIntegrityError("v5 receipt evidence predates its attempt start")
        try:
            detail = json.loads(evidence.payload.get("detail") or "{}")
        except (TypeError, json.JSONDecodeError):
            raise OutcomeIntegrityError("v5 receipt evidence detail is malformed") from None
        if not isinstance(detail, dict):
            raise OutcomeIntegrityError("v5 receipt evidence detail must be an object")
        if (detail.get("attempt_id") != attempt_id
                or evidence.payload.get("revision_hash") != attempt.revision_hash):
            raise OutcomeIntegrityError("v5 receipt evidence is not bound to this attempt revision")
        if outcome == "succeeded":
            digest = receipt.get("artifact_digest")
            try:
                digest = R._hash(digest, "artifact_digest")
            except OutcomeError as exc:
                raise OutcomeIntegrityError(str(exc)) from None
            if (attempt.revision_hash != intent.current_revision.revision_hash
                    or evidence.payload.get("source") != "model_output"
                    or evidence.payload.get("method") != f"stage3_v{version}_tools_off_transport"
                    or evidence.payload.get("freshness") != "current"
                    or evidence.payload.get("artifact_digest") != digest
                    or evidence.payload.get("refs") != [f"study/sha256/{digest}"]
                    or detail.get("protocol_version") != version
                    or detail.get("request_envelope_sha256") != receipt["request_envelope_sha256"]
                    or detail.get("request_body_sha256") != receipt["request_body_sha256"]):
                raise OutcomeIntegrityError("v5 success receipt does not match model output evidence")
        elif outcome == "failed":
            preflight = evidence.payload.get("source") == "study_dispatch_precondition_failure"
            expected_failure_source = (
                "study_phase1_dispatch_failure"
                if work.details.get("phase") == "phase1"
                else "study_phase2_dispatch_failure")
            if (receipt.get("artifact_digest") is not None
                    or evidence.payload.get("source") not in {
                        expected_failure_source, "study_dispatch_precondition_failure"}
                    or (preflight and evidence.payload.get("method") != "canonical_pin_preflight")
                    or (preflight and detail.get("protocol_version") != version)
                    or (not preflight and (
                        evidence.payload.get("method") != f"stage3_v{version}_tools_off_dispatch"
                        or detail.get("protocol_version") != version
                        or detail.get("request_envelope_sha256")
                            != receipt["request_envelope_sha256"]
                        or detail.get("request_body_sha256")
                            != receipt["request_body_sha256"]))):
                raise OutcomeIntegrityError("v5 failure receipt does not match technical failure evidence")
        else:
            raise OutcomeIntegrityError("v5 attempts can only succeed or fail through the study controller")
    elif "native_dispatch_receipt" in payload:
        raise OutcomeIntegrityError("native dispatch receipts are only valid for v5 study attempts")
    attempt.state = "terminal"
    attempt.outcome = outcome
    attempt.finished_at = _at(record)
    attempt.last_seq = record.seq
    attempt.finish_record_id = record.record_id
    attempt.detail = R.detail_text(payload.get("detail"), "detail")
    attempt.evidence_refs = R.ref_list(
        payload.get("evidence_refs"), "evidence_refs",
        limit=R.MAX_EVIDENCE_REFS)
    item = state.work.get(attempt.work_id)
    if item is not None and item.state in ("queued", "running", "waiting"):
        target = R.ATTEMPT_WORK_STATE[outcome]
        if target in R.WORK_TRANSITIONS.get(item.state, frozenset()):
            item.state = target
            item.updated_at = max(item.updated_at, _at(record))
            item.last_seq = record.seq
            if target in R.WORK_TERMINAL_STATES:
                item.closed_at = _at(record)


def require_v5_native_receipt(state: OutcomeState, attempt: Attempt,
                              outcome: str) -> Mapping[str, Any]:
    """Return the replay-validated v5 terminal dispatch receipt."""
    if (attempt.state != "terminal" or attempt.outcome != outcome
            or attempt.finish_record_id is None):
        raise OutcomeTransitionError("v5 predecessor lacks the required terminal outcome")
    record = next((row for row in state.records
                   if row.record_id == attempt.finish_record_id
                   and row.event == R.ATTEMPT_FINISHED), None)
    receipt = record.payload.get("native_dispatch_receipt") if record else None
    if not isinstance(receipt, Mapping):
        raise OutcomeIntegrityError("v5 finish record lacks its native dispatch receipt")
    return receipt


def _apply_event_appended(state: OutcomeState,
                          record: R.OutcomeRecord) -> None:
    payload = _payload(record, R.EVENT_SCHEMA)
    state.intent(record.intent_id)
    R.event_name(payload.get("kind"), "kind")
    data = R.canonical_payload(payload.get("data") or {}, "data")
    if payload.get("kind") in {
            "expertise.defined", "expertise.activated", "expertise.revoked"}:
        from .expertise import apply_journal_event
        apply_journal_event(state, record, payload["kind"], data)
    elif payload.get("kind") == "assignment.worker_replaced":
        from .portable_checkpoint import validate_worker_replacement
        validate_worker_replacement(state, record.intent_id, data, apply=True)
    elif payload.get("kind") == "assignment.checkpoint":
        from .portable_checkpoint import validate_checkpoint_event
        validate_checkpoint_event(
            state, record.intent_id, data,
            idempotency_key=record.idempotency_key)
    elif payload.get("kind") == "assignment.remote_fence_requested":
        from .portable_checkpoint import validate_remote_fence_request
        validate_remote_fence_request(
            state, record.intent_id, data,
            idempotency_key=record.idempotency_key)
    elif payload.get("kind") == "assignment.remote_fence_recorded":
        from .portable_checkpoint import validate_remote_fence_receipt
        validate_remote_fence_receipt(
            state, record.intent_id, data,
            idempotency_key=record.idempotency_key)
    elif payload.get("kind") == "assignment.resume_started":
        from .portable_checkpoint import validate_resume_started
        validate_resume_started(
            state, record.intent_id, data,
            idempotency_key=record.idempotency_key)
    elif payload.get("kind") in {
            "telemetry.membership_roster",
            "telemetry.membership_attestation",
            "telemetry.membership_release"}:
        from .telemetry_membership import replay_membership_event
        replay_membership_event(state, record, payload["kind"], data)


def _apply_project_linked(state: OutcomeState,
                          record: R.OutcomeRecord) -> None:
    payload = _payload(record, R.PROJECT_LINK_SCHEMA)
    intent = state.intent(record.intent_id)
    link_id = R.identifier(payload.get("link_id"), "link_id")
    if link_id in state.project_link_ids:
        raise OutcomeConflictError(f"project link {link_id!r} was already used")
    R.identifier(payload.get("project_id"), "project_id")
    primary = R.boolean(payload.get("primary"), "primary")
    R.text(payload.get("provenance"), "provenance", limit=R.MAX_SHORT)
    R.ref(payload.get("access_scope"), "access_scope", required=False)
    if primary:
        for item in state.project_links.values():
            if item.intent_id == intent.intent_id:
                item.payload["primary"] = False
    state.project_links[link_id] = _reserved(record, payload)
    state.project_link_ids.add(link_id)


def _apply_project_unlinked(state: OutcomeState,
                            record: R.OutcomeRecord) -> None:
    payload = _payload(record, R.PROJECT_LINK_SCHEMA)
    intent = state.intent(record.intent_id)
    link_id = R.identifier(payload.get("link_id"), "link_id")
    link = state.project_links.get(link_id)
    if link is None or link.intent_id != intent.intent_id:
        raise OutcomeNotFoundError(f"project link {link_id!r} does not exist")
    project_id = R.identifier(payload.get("project_id"), "project_id")
    if project_id != link.payload.get("project_id"):
        raise OutcomeStaleError("project unlink project does not match link")
    R.text(payload.get("provenance"), "provenance", limit=R.MAX_SHORT)
    state.project_links.pop(link_id)
    state.project_scopes.pop(link_id, None)


def _apply_project_scope_granted(state: OutcomeState,
                                 record: R.OutcomeRecord) -> None:
    payload = _payload(record, R.PROJECT_SCOPE_SCHEMA)
    allowed = {"schema", "link_id", "project_id", "principal", "capabilities", "scope_ref", "epoch", "provenance", "request_hash"}
    if set(payload) != allowed:
        raise OutcomeValidationError("project scope grant has unknown or missing fields")
    link_id = R.identifier(payload.get("link_id"), "link_id")
    project_id = R.identifier(payload.get("project_id"), "project_id")
    link = state.project_links.get(link_id)
    if link is None or link.intent_id != record.intent_id or link.payload.get("project_id") != project_id:
        raise OutcomeStaleError("project scope does not match an active project link")
    epoch = R.integer(payload.get("epoch"), "epoch", minimum=1)
    if epoch != state.project_scope_epochs.get(link_id, 0) + 1:
        raise OutcomeStaleError("project scope epoch is not the next link epoch")
    if link_id in state.project_scopes:
        raise OutcomeConflictError("project link already has an active scope")
    principal = R.text(payload.get("principal"), "principal", limit=128)
    if not principal.startswith("local-user:") or not principal[11:].isdigit():
        raise OutcomeValidationError("project scope principal must be a local OS user")
    caps = payload.get("capabilities")
    if not isinstance(caps, list) or not caps or len(set(caps)) != len(caps) or any(c not in ("read", "write") for c in caps):
        raise OutcomeValidationError("project scope capabilities must be read/write")
    scope_ref = R.identifier(payload.get("scope_ref"), "scope_ref")
    if scope_ref != f"scope-{link_id}-{epoch}":
        raise OutcomeValidationError("project scope reference is not canonical")
    if payload.get("provenance") != "ozagia.local-os-uid.v1":
        raise OutcomeValidationError("project scope provenance is not canonical")
    R._hash(payload.get("request_hash"), "request_hash")
    state.project_scope_epochs[link_id] = epoch
    entry = _reserved(record, payload)
    state.project_scopes[link_id] = entry
    state.project_scope_history[(link_id, epoch)] = entry


def _apply_project_scope_revoked(state: OutcomeState,
                                 record: R.OutcomeRecord) -> None:
    payload = _payload(record, R.PROJECT_SCOPE_SCHEMA)
    allowed = {"schema", "link_id", "project_id", "scope_ref", "epoch", "reason", "request_hash"}
    if set(payload) != allowed:
        raise OutcomeValidationError("project scope revoke has unknown or missing fields")
    link_id = R.identifier(payload.get("link_id"), "link_id")
    project_id = R.identifier(payload.get("project_id"), "project_id")
    current = state.project_scopes.get(link_id)
    if current is None or current.intent_id != record.intent_id or current.payload.get("project_id") != project_id:
        raise OutcomeStaleError("project scope is no longer active")
    if payload.get("scope_ref") != current.payload.get("scope_ref"):
        raise OutcomeStaleError("project scope reference is stale")
    epoch = R.integer(payload.get("epoch"), "epoch", minimum=1)
    if epoch != state.project_scope_epochs.get(link_id, 0) + 1:
        raise OutcomeStaleError("project scope revoke epoch is not the next link epoch")
    R.detail_text(payload.get("reason"), "reason")
    R._hash(payload.get("request_hash"), "request_hash")
    state.project_scope_epochs[link_id] = epoch
    state.project_scopes.pop(link_id)


def _apply_project_backend_mapped(state: OutcomeState,
                                  record: R.OutcomeRecord) -> None:
    payload = _payload(record, R.PROJECT_BACKEND_SCHEMA)
    intent = state.intent(record.intent_id)
    mapping_id = R.identifier(payload.get("mapping_id"), "mapping_id")
    project_id = R.identifier(payload.get("project_id"), "project_id")
    backend_id = R.identifier(payload.get("backend_id"), "backend_id")
    R.ref(payload.get("backend_ref"), "backend_ref")
    R.ref(payload.get("backend_revision"), "backend_revision")
    mapping_revision = R.integer(payload.get("mapping_revision"),
                                 "mapping_revision", minimum=1)
    expected = payload.get("expected_mapping_revision")
    if expected is not None:
        expected = R.integer(expected, "expected_mapping_revision", minimum=1)
    R.canonical_payload(payload.get("capabilities") or {}, "capabilities")
    sync_status = R.text(payload.get("sync_status", "unknown"),
                         "sync_status", limit=64)
    if sync_status not in R.BACKEND_SYNC_STATES:
        raise OutcomeValidationError(
            f"sync_status must be one of {R.BACKEND_SYNC_STATES}")
    payload["sync_status"] = sync_status
    existing = state.backend_mappings.get(mapping_id)
    if existing is None:
        if mapping_revision != 1 or expected is not None:
            raise OutcomeValidationError(
                "new backend mapping must start at revision 1")
    else:
        if existing.intent_id != intent.intent_id:
            raise OutcomeConflictError("backend mapping belongs to another intent")
        current = existing.payload.get("mapping_revision")
        if expected != current or mapping_revision != current + 1:
            raise OutcomeStaleError("backend mapping revision precondition failed")
        if existing.payload.get("project_id") != project_id:
            raise OutcomeConflictError("backend mapping project cannot change")
        if existing.payload.get("backend_id") != backend_id:
            raise OutcomeConflictError("backend mapping backend cannot change")
    for conflict in state.backend_conflicts.values():
        if (conflict.payload.get("mapping_id") == mapping_id
                and conflict.payload.get("observed_backend_revision")
                == payload.get("backend_revision")
                and conflict.payload.get("observed_backend_ref")
                == payload.get("backend_ref")):
            conflict.payload["resolution"] = "mapped_to_observed_revision"
    state.backend_mappings[mapping_id] = _reserved(record, payload)


def _apply_project_backend_conflict(state: OutcomeState,
                                    record: R.OutcomeRecord) -> None:
    payload = _payload(record, R.PROJECT_BACKEND_SCHEMA)
    intent = state.intent(record.intent_id)
    mapping_id = R.identifier(payload.get("mapping_id"), "mapping_id")
    mapping = state.backend_mappings.get(mapping_id)
    if mapping is None or mapping.intent_id != intent.intent_id:
        raise OutcomeNotFoundError("backend mapping does not exist")
    R.ref(payload.get("expected_backend_revision"),
          "expected_backend_revision")
    R.ref(payload.get("observed_backend_revision"),
          "observed_backend_revision")
    R.ref(payload.get("observed_backend_ref"), "observed_backend_ref")
    R.detail_text(payload.get("detail"), "detail")
    receipt = payload.get("observed_receipt")
    if isinstance(receipt, Mapping) and receipt.get("effect_kind") == "project_backend" and receipt.get("scope_ref") is not None:
        link_id = R.identifier(receipt.get("link_id"), "link_id")
        epoch = R.integer(receipt.get("scope_epoch"), "scope_epoch", minimum=1)
        scope = state.project_scope_history.get((link_id, epoch))
        if scope is None or scope.payload.get("scope_ref") != receipt.get("scope_ref") or "write" not in scope.payload.get("capabilities", ()):
            raise OutcomeStaleError("backend effect scope receipt is not in the journal history")
        mapping = state.backend_mappings.get(receipt.get("mapping_id"))
        if (scope.intent_id != intent.intent_id or mapping is None
                or mapping.intent_id != intent.intent_id
                or scope.payload.get("project_id") != mapping.payload.get("project_id")):
            raise OutcomeStaleError("backend effect scope receipt does not match its project link")
    mapping_revision = R.integer(payload.get("mapping_revision"),
                                 "mapping_revision", minimum=1)
    if mapping_revision != mapping.payload.get("mapping_revision"):
        raise OutcomeStaleError("backend conflict mapping revision is stale")
    if payload.get("expected_backend_revision") != mapping.payload.get(
            "backend_revision"):
        raise OutcomeStaleError("backend conflict expected revision is stale")
    if payload.get("observed_backend_revision") == payload.get(
            "expected_backend_revision"):
        raise OutcomeValidationError(
            "backend conflict observed revision must differ from expected")
    verification = R.text(payload.get("verification"), "verification",
                          limit=64)
    if verification not in {"caller_reported_unverified", "local_cas_conflict",
                            "ssh_sandbox_cas_conflict"}:
        raise OutcomeValidationError("backend conflict verification is unsupported")
    state.backend_conflicts[record.record_id] = _reserved(record, payload)


def _apply_project_backend_effect_terminal(
        state: OutcomeState, record: R.OutcomeRecord) -> None:
    """Replay one atomic backend effect receipt and derived mapping update."""
    payload = _payload(record, R.BACKEND_EFFECT_TERMINAL_SCHEMA)
    allowed = {
        "schema", "attempt_id", "effect_key", "mapping_id",
        "mapping_revision", "link_id", "scope_ref", "scope_epoch",
        "principal", "terminal_state", "request_digest",
        "expected_backend_revision", "new_backend_revision",
        "observed_receipt", "conflict_receipt", "no_write", "detail",
        "reconciliation", "request_hash",
    }
    if set(payload) != allowed:
        raise OutcomeValidationError(
            "backend terminal event has unknown or missing fields")
    intent = state.intent(record.intent_id)
    attempt_id = R.identifier(payload.get("attempt_id"), "attempt_id")
    effect_key = R.text(payload.get("effect_key"), "effect_key",
                        limit=R.MAX_REF)
    mapping_id = R.identifier(payload.get("mapping_id"), "mapping_id")
    mapping_revision = R.integer(payload.get("mapping_revision"),
                                 "mapping_revision", minimum=1)
    link_id = R.identifier(payload.get("link_id"), "link_id")
    scope_ref = R.identifier(payload.get("scope_ref"), "scope_ref")
    scope_epoch = R.integer(payload.get("scope_epoch"), "scope_epoch",
                            minimum=1)
    principal = R.text(payload.get("principal"), "principal", limit=128)
    terminal_state = R.text(payload.get("terminal_state"), "terminal_state",
                            limit=32)
    if terminal_state not in {"applied", "failed"}:
        raise OutcomeValidationError(
            "backend terminal state must be applied or failed")
    digest = R._hash(payload.get("request_digest"), "request_digest")
    expected_revision = R.ref(payload.get("expected_backend_revision"),
                              "expected_backend_revision")
    new_revision = R.ref(payload.get("new_backend_revision"),
                         "new_backend_revision", required=False)
    receipt = R.canonical_payload(payload.get("observed_receipt"),
                                  "observed_receipt")
    conflict = payload.get("conflict_receipt")
    no_write = payload.get("no_write")
    if not isinstance(no_write, bool):
        raise OutcomeValidationError("backend terminal no_write must be boolean")
    reconciliation = payload.get("reconciliation")
    if not isinstance(reconciliation, bool):
        raise OutcomeValidationError(
            "backend terminal reconciliation must be boolean")
    if terminal_state == "applied":
        if new_revision is None or conflict is not None or no_write:
            raise OutcomeValidationError(
                "applied backend terminal requires a new revision only")
    elif (new_revision is not None
          or (no_write == isinstance(conflict, Mapping))):
        raise OutcomeValidationError(
            "failed backend terminal must be no-write or CAS conflict")
    detail = R.detail_text(payload.get("detail"), "detail")
    request = {name: payload[name] for name in allowed
               if name not in {"schema", "request_hash"}}
    fingerprint = R.request_hash(R.PROJECT_BACKEND_EFFECT_TERMINAL,
                                 intent.intent_id, request)
    if R.require_request_hash(payload) != fingerprint:
        raise OutcomeValidationError(
            "backend terminal request hash is invalid")

    attempt = state.attempts.get(attempt_id)
    if attempt is None or attempt.intent_id != intent.intent_id:
        raise OutcomeNotFoundError("backend terminal attempt does not exist")
    mapping = state.backend_mappings.get(mapping_id)
    if mapping is None or mapping.intent_id != intent.intent_id:
        raise OutcomeNotFoundError("backend terminal mapping does not exist")
    if mapping.payload.get("mapping_revision") != mapping_revision:
        raise OutcomeStaleError("backend terminal mapping revision is stale")
    if mapping.payload.get("backend_revision") != expected_revision:
        raise OutcomeStaleError("backend terminal base revision is stale")
    link = state.project_links.get(link_id)
    scope = (state.project_scope_history.get((link_id, scope_epoch))
             if reconciliation else state.project_scopes.get(link_id))
    if (link is None or link.intent_id != intent.intent_id
            or link.payload.get("project_id") != mapping.payload.get("project_id")
            or scope is None or scope.intent_id != intent.intent_id
            or scope.payload.get("scope_ref") != scope_ref
            or scope.payload.get("epoch") != scope_epoch
            or scope.payload.get("principal") != principal
            or "write" not in scope.payload.get("capabilities", ())):
        raise OutcomeStaleError(
            "backend terminal project scope is no longer active")
    R._hash(receipt.get("request_digest"), "receipt.request_digest")
    if (receipt.get("request_digest") != digest
            or receipt.get("effect_kind") != "project_backend"
            or receipt.get("mapping_id") != mapping_id
            or receipt.get("mapping_revision") != mapping_revision
            or receipt.get("backend_ref") != mapping.payload.get("backend_ref")
            or receipt.get("link_id") != link_id
            or receipt.get("scope_ref") != scope_ref
            or receipt.get("scope_epoch") != scope_epoch):
        raise OutcomeValidationError(
            "backend terminal receipt differs from the prepared effect")
    if terminal_state == "applied":
        if (receipt.get("observed_backend_revision") != expected_revision
                or receipt.get("new_backend_revision") != new_revision
                or receipt.get("document_sha256") != new_revision):
            raise OutcomeValidationError(
                "applied backend receipt does not match its revision transition")
    prior_effects = sorted(
        (item for item in state.effects.values()
         if item.intent_id == intent.intent_id
         and item.payload.get("effect_key") == effect_key),
        key=lambda item: item.seq)
    if not prior_effects:
        raise OutcomeNotFoundError("prepared backend effect does not exist")
    prepared = prior_effects[-1]
    prepared_receipt = prepared.payload.get("observed_receipt") or {}
    if (prepared.payload.get("state") not in {"intended", "uncertain"}
            or prepared.payload.get("attempt_id") != attempt_id
            or prepared.payload.get("target") != mapping.payload.get("backend_ref")
            or prepared.payload.get("expected_base") != expected_revision
            or prepared_receipt.get("request_digest") != digest
            or prepared_receipt.get("mapping_id") != mapping_id
            or prepared_receipt.get("mapping_revision") != mapping_revision
            or prepared_receipt.get("link_id") != link_id
            or prepared_receipt.get("scope_ref") != scope_ref
            or prepared_receipt.get("scope_epoch") != scope_epoch):
        raise OutcomeConflictError(
            "backend terminal does not match the latest unresolved effect")

    effect_payload = {
        "schema": R.EFFECT_SCHEMA,
        "attempt_id": attempt_id,
        "effect_key": effect_key,
        "state": terminal_state,
        "target": mapping.payload.get("backend_ref"),
        "expected_base": expected_revision,
        "observed_receipt": dict(receipt),
        "lease_generation": attempt.lease_generation,
        "evidence_refs": [],
        "detail": detail,
        "revision_hash": attempt.revision_hash,
        "request_hash": fingerprint,
    }
    state.effects[record.record_id] = _reserved(record, effect_payload)

    if terminal_state == "applied":
        assert new_revision is not None
        map_payload = dict(mapping.payload)
        map_payload.update({
            "backend_revision": new_revision,
            "mapping_revision": mapping_revision + 1,
            "expected_mapping_revision": mapping_revision,
            "sync_status": "current",
            "request_hash": fingerprint,
        })
        for conflict_item in state.backend_conflicts.values():
            if (conflict_item.payload.get("mapping_id") == mapping_id
                    and conflict_item.payload.get("observed_backend_revision")
                    == new_revision
                    and conflict_item.payload.get("observed_backend_ref")
                    == map_payload.get("backend_ref")):
                conflict_item.payload["resolution"] = "mapped_to_observed_revision"
        state.backend_mappings[mapping_id] = _reserved(record, map_payload)
        return

    if no_write:
        if (conflict is not None
                or receipt.get("expected_backend_revision") != expected_revision
                or receipt.get("observed_backend_revision") != expected_revision):
            raise OutcomeValidationError(
                "no-write receipt must confirm the unchanged base")
        return

    assert isinstance(conflict, Mapping)
    observed_revision = R.ref(conflict.get("observed_backend_revision"),
                              "observed_backend_revision")
    observed_ref = R.ref(conflict.get("observed_backend_ref"),
                         "observed_backend_ref")
    if observed_revision == expected_revision:
        raise OutcomeValidationError(
            "backend CAS conflict must observe a different revision")
    if observed_ref != mapping.payload.get("backend_ref"):
        raise OutcomeValidationError(
            "backend CAS conflict target differs from its mapping")
    if (receipt.get("expected_backend_revision") != expected_revision
            or receipt.get("observed_backend_revision") != observed_revision):
        raise OutcomeValidationError(
            "backend conflict receipt does not match the observed revision")
    verification = R.text(conflict.get("verification",
                                      "local_cas_conflict"),
                          "conflict.verification", limit=64)
    if verification not in {"caller_reported_unverified", "local_cas_conflict",
                            "ssh_sandbox_cas_conflict"}:
        raise OutcomeValidationError("backend conflict verification is unsupported")
    conflict_payload = {
        "schema": R.PROJECT_BACKEND_SCHEMA,
        "mapping_id": mapping_id,
        "expected_backend_revision": expected_revision,
        "observed_backend_revision": observed_revision,
        "observed_backend_ref": observed_ref,
        "mapping_revision": mapping_revision,
        "verification": verification,
        "detail": R.detail_text(conflict.get("detail"), "conflict.detail"),
        "request_hash": fingerprint,
        "observed_receipt": dict(receipt),
    }
    state.backend_conflicts[record.record_id] = _reserved(record, conflict_payload)


def _apply_gate_created(state: OutcomeState,
                        record: R.OutcomeRecord) -> None:
    payload = _payload(record, R.GATE_SCHEMA)
    intent = state.intent(record.intent_id)
    gate_id = R.identifier(payload.get("gate_id"), "gate_id")
    if gate_id in state.gates:
        raise OutcomeConflictError(f"gate {gate_id!r} already exists")
    revision_hash = R._hash(payload.get("revision_hash"), "revision_hash")
    state.revision(intent.intent_id, revision_hash)
    R.boolean(payload.get("required"), "required")
    R.ref(payload.get("action_digest"), "action_digest", required=False)
    R.ref(payload.get("target"), "target", required=False)
    R.ref(payload.get("expected_base"), "expected_base", required=False)
    R.text(payload.get("policy_version"), "policy_version",
           limit=R.MAX_SHORT, required=False)
    if payload.get("expires_at") is not None:
        R.timestamp(payload.get("expires_at"), "expires_at")
    R.ref_list(payload.get("evidence_refs"), "evidence_refs",
               limit=R.MAX_EVIDENCE_REFS)
    R.detail_text(payload.get("detail"), "detail")
    state.gates[gate_id] = _reserved(record, payload)


def _apply_decision_recorded(state: OutcomeState,
                             record: R.OutcomeRecord) -> None:
    payload = _payload(record, R.DECISION_SCHEMA)
    intent = state.intent(record.intent_id)
    gate_id = R.identifier(payload.get("gate_id"), "gate_id")
    gate = state.gates.get(gate_id)
    if gate is None or gate.intent_id != intent.intent_id:
        raise OutcomeNotFoundError(f"gate {gate_id!r} does not exist")
    revision_hash = R._hash(payload.get("revision_hash"), "revision_hash")
    state.revision(intent.intent_id, revision_hash)
    if revision_hash != gate.payload.get("revision_hash"):
        raise OutcomeStaleError(
            "the decision revision does not match its gate")
    decision = R.text(payload.get("decision"), "decision", limit=64)
    if decision not in R.DECISIONS:
        raise OutcomeValidationError(
            f"decision must be one of {R.DECISIONS}")
    for name in ("action_digest", "target", "expected_base"):
        value = R.ref(payload.get(name), name, required=False)
        gate_value = gate.payload.get(name)
        if value is not None and gate_value is not None and value != gate_value:
            raise OutcomeStaleError(
                f"the decision {name} does not match its gate")
    R.text(payload.get("policy_version"), "policy_version",
           limit=R.MAX_SHORT, required=False)
    R.ref_list(payload.get("evidence_refs"), "evidence_refs",
               limit=R.MAX_EVIDENCE_REFS)
    R.detail_text(payload.get("detail"), "detail")
    state.decisions[record.record_id] = _reserved(record, payload)


def _apply_evidence_recorded(state: OutcomeState,
                             record: R.OutcomeRecord) -> None:
    _apply_evidence(state, record, _payload(record, R.EVIDENCE_SCHEMA))


def _apply_study_runtime_binding_committed(
        state: OutcomeState, record: R.OutcomeRecord) -> None:
    payload = _payload(record, R.STUDY_RUNTIME_BINDING_SCHEMA)
    if set(payload) != {
            "schema", "evidence_id", "source", "artifact_digest", "method", "coverage",
            "freshness", "refs", "detail", "revision_hash", "request_hash", "runtime_binding"}:
        raise OutcomeValidationError("v5 runtime binding commit fields are malformed")
    binding = R.canonical_payload(payload.get("runtime_binding"), "runtime_binding")
    digest = content_hash(binding)
    artifact_ref = f"study/sha256/{digest}"
    try:
        detail = json.loads(payload["detail"])
        study = R.identifier(detail["study_id"], "study_id")
    except (KeyError, TypeError, json.JSONDecodeError):
        raise OutcomeValidationError("v5 runtime binding detail is malformed") from None
    registration = state.study_registrations.get(study)
    if (registration is None or registration.intent_id != record.intent_id
            or registration.record_id != detail.get("registration_evidence_ref")
            or registration.payload["registration"]["protocol_version"] not in {5, 6, 7}):
        raise OutcomeTransitionError("v5 runtime binding requires its committed registration")
    registered_revision = registration.payload["registration"]["registration_intent_revision_hash"]
    if (payload["revision_hash"] != registered_revision
            or state.intent(record.intent_id).revision_hash != registered_revision):
        raise OutcomeStaleError("v5 runtime binding registration owner revision is stale")
    if (payload.get("source") != "study_runtime_binding_committed"
            or payload.get("method") != f"stage3_v{registration.payload['registration']['protocol_version']}_runtime_binding_commit"
            or payload.get("artifact_digest") != digest
            or detail.get("runtime_binding_sha256") != digest
            or detail.get("runtime_binding_ref") != artifact_ref
            or artifact_ref not in R.ref_list(payload.get("refs"), "refs")):
        raise OutcomeIntegrityError("v5 runtime binding artifact digest or reference differs")
    for pin in ("case_token", "static_manifest_sha256", "source_revision_id_sha256",
                  "phase1_review_record_sha256"):
        if pin not in binding or detail.get(pin) != binding[pin]:
            raise OutcomeIntegrityError(f"v5 runtime binding artifact {pin} pin differs")
    R._hash(binding.get("phase1_output_sha256"), "phase1_output_sha256")
    if detail.get("phase2_request_hashes") != R.v5_runtime_binding_request_hashes(binding):
        raise OutcomeIntegrityError("v5 runtime binding request hash pins differ from its artifact")
    request = {"intent_id": record.intent_id, "study_id": study,
               "case_token": binding["case_token"], "runtime_binding_sha256": digest,
               "detail": payload["detail"]}
    if R.require_request_hash(payload) != R.request_hash(
            R.STUDY_RUNTIME_BINDING_COMMITTED, record.intent_id, request):
        raise OutcomeIntegrityError("v5 runtime binding commit request hash differs")
    _apply_evidence(state, record, payload)


def _apply_evidence(state: OutcomeState, record: R.OutcomeRecord,
                    payload: dict[str, Any]) -> None:
    intent = state.intent(record.intent_id)
    revision_hash = R._hash(payload.get("revision_hash"), "revision_hash")
    state.revision(intent.intent_id, revision_hash)
    source = R.text(payload.get("source"), "source", limit=R.MAX_SHORT)
    assert source is not None
    freshness = R.text(payload.get("freshness"), "freshness", limit=64)
    if freshness not in R.EVIDENCE_FRESHNESS:
        raise OutcomeValidationError(
            f"evidence freshness must be one of {sorted(R.EVIDENCE_FRESHNESS)}")
    R.ref(payload.get("artifact_digest"), "artifact_digest", required=False)
    R.text(payload.get("method"), "method", limit=R.MAX_SHORT,
           required=False)
    R.text(payload.get("coverage"), "coverage", limit=R.MAX_SHORT,
           required=False)
    R.ref_list(payload.get("refs"), "refs")
    R.detail_text(payload.get("detail"), "detail")
    if payload.get("source") in {
            "expertise.held_out_source",
            "expertise.held_out_comparison"}:
        from .expertise_eval import validate_expertise_evidence_record
        validate_expertise_evidence_record(state, record, payload)
    state.evidence[record.record_id] = _reserved(record, payload)


def _apply_effect_recorded(state: OutcomeState,
                           record: R.OutcomeRecord) -> None:
    payload = _payload(record, R.EFFECT_SCHEMA)
    intent = state.intent(record.intent_id)
    attempt_id = R.identifier(payload.get("attempt_id"), "attempt_id")
    attempt = state.attempts.get(attempt_id)
    if attempt is None or attempt.intent_id != intent.intent_id:
        raise OutcomeNotFoundError(f"attempt {attempt_id!r} does not exist")
    revision_hash = R._hash(payload.get("revision_hash"), "revision_hash")
    if revision_hash != attempt.revision_hash:
        raise OutcomeStaleError(
            "the effect revision does not match its attempt")
    effect_state = R.text(payload.get("state"), "state", limit=64)
    if effect_state not in R.EFFECT_STATES:
        raise OutcomeValidationError(
            f"effect state must be one of {R.EFFECT_STATES}")
    R.text(payload.get("effect_key"), "effect_key", limit=R.MAX_REF)
    R.text(payload.get("target"), "target", limit=R.MAX_REF)
    R.ref(payload.get("expected_base"), "expected_base", required=False)
    if payload.get("observed_receipt") is not None:
        R.canonical_payload(payload.get("observed_receipt"),
                            "observed_receipt")
    R.ref_list(payload.get("evidence_refs"), "evidence_refs",
               limit=R.MAX_EVIDENCE_REFS)
    R.detail_text(payload.get("detail"), "detail")
    generation = R.lease_generation(payload.get("lease_generation"))
    if generation != attempt.lease_generation:
        raise OutcomeStaleError(
            "the effect lease generation does not match its attempt")
    if effect_state in {"intended", "uncertain"}:
        receipt = payload.get("observed_receipt") or {}
        link_id = receipt.get("link_id")
        scope_epoch = receipt.get("scope_epoch")
        for cancellation in state.cancellation_requests.values():
            cancel_payload = cancellation.payload
            if (cancellation.intent_id != intent.intent_id
                    or cancel_payload.get("status") != "pending"):
                continue
            same_attempt = cancel_payload.get("attempt_id") == attempt_id
            same_revoking_scope = (
                cancel_payload.get("cause") == "revocation"
                and cancel_payload.get("link_id") == link_id
                and cancel_payload.get("scope_epoch") == scope_epoch)
            if (receipt.get("effect_kind") == "project_backend"
                    and (same_attempt or same_revoking_scope)):
                raise OutcomeTransitionError(
                    "a pending cancellation request blocks new backend effects")
    state.effects[record.record_id] = _reserved(record, payload)


def _apply_outcome_recorded(state: OutcomeState,
                            record: R.OutcomeRecord) -> None:
    payload = _payload(record, R.OUTCOME_SCHEMA)
    intent = state.intent(record.intent_id)
    revision_hash = R._hash(payload.get("revision_hash"), "revision_hash")
    state.revision(intent.intent_id, revision_hash)
    status = R.text(payload.get("status"), "status", limit=64)
    if status not in R.OUTCOME_STATUSES:
        raise OutcomeValidationError(
            f"outcome status must be one of {R.OUTCOME_STATUSES}")
    R.ref_list(payload.get("evidence_refs"), "evidence_refs",
               limit=R.MAX_EVIDENCE_REFS)
    R.criteria_list(payload.get("criteria_satisfied"), "criteria_satisfied")
    decision_ref = R.ref(
        payload.get("decision_ref"), "decision_ref", required=False)
    R.text(payload.get("summary"), "summary", limit=R.MAX_DETAIL,
           required=False)
    R.detail_text(payload.get("detail"), "detail")
    if decision_ref is not None:
        decision = state.decisions.get(decision_ref)
        if decision is None or decision.intent_id != intent.intent_id:
            raise OutcomeValidationError(
                f"decision {decision_ref!r} does not exist")
        if decision.payload.get("revision_hash") != revision_hash:
            raise OutcomeStaleError(
                "the outcome decision is bound to a different revision")
    state.outcomes[record.record_id] = _reserved(record, payload)


def _apply_quota_admitted(state: OutcomeState,
                          record: R.OutcomeRecord) -> None:
    payload = _payload(record, R.QUOTA_ADMISSION_SCHEMA)
    allowed = {
        "schema", "reservation_id", "work_id", "revision_hash", "units",
        "unit", "window_ids", "windows", "required_window_ids",
        "assessment", "request_hash",
    }
    if set(payload) != allowed:
        raise OutcomeValidationError("quota admission has unknown or missing fields")
    intent = state.intent(record.intent_id)
    reservation = R.identifier(payload.get("reservation_id"), "reservation_id")
    if reservation in state.quota_reservations:
        raise OutcomeConflictError("quota reservation ID is not reusable")
    work_id = R.identifier(payload.get("work_id"), "work_id")
    work = state.work.get(work_id)
    revision = R._hash(payload.get("revision_hash"), "revision_hash")
    if revision != intent.revision_hash:
        raise OutcomeStaleError("quota admission must use the current intent revision")
    if work is None or work.intent_id != intent.intent_id:
        raise OutcomeNotFoundError("quota admission work does not exist")
    if work.revision_hash != revision or work.state != "queued":
        raise OutcomeStaleError("quota admission work is stale or not queued")
    if intent.state not in R.ACTIVE_INTENT_STATES:
        raise OutcomeTransitionError("quota admission requires an active intent")
    units = R.integer(payload.get("units"), "units", minimum=1)
    unit = R.identifier(payload.get("unit"), "unit")
    window_ids = R.ref_list(payload.get("window_ids"), "window_ids",
                            limit=Q.MAX_WINDOWS)
    required = R.ref_list(payload.get("required_window_ids"),
                          "required_window_ids", limit=Q.MAX_WINDOWS)
    if not required or not set(required) <= set(window_ids):
        raise OutcomeValidationError("quota admission required windows are invalid")
    windows, assessment = Q.assess_admission(
        state, intent_id=intent.intent_id, at_ms=record.timestamp,
        units=units, unit=unit, windows=payload.get("windows"),
        required_window_ids=required)
    if window_ids != [row["window_id"] for row in windows]:
        raise OutcomeValidationError("quota admission window IDs do not match snapshots")
    if payload.get("assessment") != assessment:
        raise OutcomeValidationError("quota admission assessment does not replay")
    request = {
        "reservation_id": reservation,
        "work_id": work_id,
        "units": units,
        "unit": unit,
        "windows": windows,
        "required_window_ids": required,
    }
    fingerprint = R.request_hash(R.QUOTA_ADMITTED, intent.intent_id, request)
    if R.require_request_hash(payload) != fingerprint:
        raise OutcomeValidationError("quota admission request hash is invalid")
    entry = _reserved(record, payload)
    state.quota_reservations[reservation] = entry
    for row in windows:
        state.quota_window_latest[row["window_id"]] = dict(row)


def _apply_quota_settled(state: OutcomeState,
                         record: R.OutcomeRecord) -> None:
    payload = _payload(record, R.QUOTA_SETTLEMENT_SCHEMA)
    allowed = {
        "schema", "reservation_id", "disposition", "actual_units",
        "revision_hash", "work_id", "unit", "request_hash",
    }
    if set(payload) != allowed:
        raise OutcomeValidationError("quota settlement has unknown or missing fields")
    intent = state.intent(record.intent_id)
    reservation = R.identifier(payload.get("reservation_id"), "reservation_id")
    admitted = state.quota_reservations.get(reservation)
    if admitted is None or admitted.intent_id != intent.intent_id:
        raise OutcomeNotFoundError("quota settlement reservation does not exist")
    if reservation in state.quota_settlements:
        raise OutcomeConflictError("quota reservation has already been settled")
    disposition = payload.get("disposition")
    if disposition not in {"settled", "released"}:
        raise OutcomeValidationError("quota settlement disposition is invalid")
    actual = R.integer(payload.get("actual_units"), "actual_units")
    if disposition == "released" and actual != 0:
        raise OutcomeValidationError("released quota reservation has actual spend")
    work = state.work.get(admitted.payload["work_id"])
    if work is None or work.state not in R.WORK_TERMINAL_STATES:
        raise OutcomeTransitionError(
            "quota reservation cannot close while work can still execute")
    if (disposition == "released"
            and (work.state != "cancelled" or work.ever_started)):
        raise OutcomeTransitionError(
            "only cancelled work that never started can release its reservation")
    if (payload.get("work_id") != admitted.payload.get("work_id")
            or payload.get("unit") != admitted.payload.get("unit")
            or payload.get("revision_hash") != admitted.payload.get("revision_hash")):
        raise OutcomeStaleError("quota settlement does not match its reservation")
    request = {"reservation_id": reservation,
               "disposition": disposition, "actual_units": actual}
    fingerprint = R.request_hash(R.QUOTA_SETTLED, intent.intent_id, request)
    if R.require_request_hash(payload) != fingerprint:
        raise OutcomeValidationError("quota settlement request hash is invalid")
    state.quota_settlements[reservation] = _reserved(record, payload)


def _apply_inference_authorized(state: OutcomeState,
                                record: R.OutcomeRecord) -> None:
    payload = _payload(record, R.INFERENCE_AUTHORIZATION_SCHEMA)
    allowed = {
        "schema", "authorization_id", "attempt_id", "failed_attempt_id",
        "gate_id", "decision_ref", "revision_hash", "model_ref",
        "endpoint_ref", "input_digest", "max_input_tokens",
        "max_output_tokens", "max_duration_ms", "quota_reservation_id",
        "project_link_id", "scope_epoch", "action_digest", "request_hash",
    }
    if set(payload) != allowed:
        raise OutcomeValidationError("inference authorization has unknown or missing fields")
    intent = state.intent(record.intent_id)
    authorization_id = R.identifier(payload.get("authorization_id"), "authorization_id")
    if authorization_id in state.inference_authorizations:
        raise OutcomeConflictError("inference authorization ID is not reusable")
    attempt_id = R.identifier(payload.get("attempt_id"), "attempt_id")
    attempt = state.attempts.get(attempt_id)
    if (attempt is None or attempt.intent_id != intent.intent_id
            or attempt.state != "running"):
        raise OutcomeTransitionError("inference authorization requires a running attempt")
    revision_hash = R._hash(payload.get("revision_hash"), "revision_hash")
    if revision_hash != intent.revision_hash or revision_hash != attempt.revision_hash:
        raise OutcomeStaleError("inference authorization must target the current attempt revision")
    work = state.work.get(attempt.work_id)
    if work is None or work.state != "running" or work.revision_hash != revision_hash:
        raise OutcomeStaleError("inference authorization work is not current and running")
    failed_id = R.identifier(payload.get("failed_attempt_id"), "failed_attempt_id")
    failed = state.attempts.get(failed_id)
    if (failed is None or failed.intent_id != intent.intent_id
            or failed.work_id != work.work_id or failed.revision_hash != revision_hash
            or failed.state != "terminal" or failed.outcome != "failed"):
        raise OutcomeTransitionError("fallback requires a definitive failed attempt for this work")
    if any(other.event == R.INFERENCE_AUTHORIZED
           and other.payload.get("attempt_id") == attempt_id
           for other in state.records):
        raise OutcomeConflictError("attempt already has inference authorization")
    if any(req.intent_id == intent.intent_id
           and req.payload.get("attempt_id") == attempt_id
           and req.payload.get("status") == "pending"
           for req in state.cancellation_requests.values()):
        raise OutcomeTransitionError("cancelled attempts cannot use inference fallback")
    if _has_unresolved_effect(state, intent.intent_id, work.work_id):
        raise OutcomeTransitionError("work with unresolved effects cannot use inference fallback")
    model_ref = R.ref(payload.get("model_ref"), "model_ref")
    endpoint_ref = R.ref(payload.get("endpoint_ref"), "endpoint_ref")
    input_digest = R._hash(payload.get("input_digest"), "input_digest")
    max_input = R.integer(payload.get("max_input_tokens"), "max_input_tokens", minimum=1)
    max_output = R.integer(payload.get("max_output_tokens"), "max_output_tokens", minimum=1)
    max_duration = R.integer(payload.get("max_duration_ms"), "max_duration_ms", minimum=1)
    if max_duration > 300_000:
        raise OutcomeValidationError("max_duration_ms exceeds the five-minute bound")
    reservation_id = R.identifier(payload.get("quota_reservation_id"), "quota_reservation_id")
    reservation = state.quota_reservations.get(reservation_id)
    if (reservation is None or reservation.intent_id != intent.intent_id
            or reservation.payload.get("work_id") != work.work_id
            or reservation.payload.get("revision_hash") != revision_hash
            or reservation.payload.get("unit") != "tokens"
            or reservation.payload.get("units", 0) < max_input + max_output
            or reservation_id in state.quota_settlements
            or attempt.quota_reservation_id != reservation_id):
        raise OutcomeTransitionError("inference requires an active token reservation covering input and output limits")
    link_id = R.ref(payload.get("project_link_id"), "project_link_id", required=False)
    epoch_raw = payload.get("scope_epoch")
    if work.project_link_id is not None:
        if link_id != work.project_link_id:
            raise OutcomeStaleError("inference authorization must pin the work project link")
        epoch = R.integer(epoch_raw, "scope_epoch", minimum=1)
        link = state.project_links.get(link_id)
        scope = state.project_scopes.get(link_id)
        if (link is None or link.intent_id != intent.intent_id or scope is None
                or scope.intent_id != intent.intent_id
                or state.project_scope_epochs.get(link_id) != epoch
                or scope.payload.get("epoch") != epoch
                or "read" not in scope.payload.get("capabilities", [])):
            raise OutcomeStaleError("inference project read scope is missing or revoked")
    else:
        if link_id is not None or epoch_raw is not None:
            raise OutcomeValidationError("unlinked inference work cannot name a project scope")
        epoch = None
    gate_id = R.identifier(payload.get("gate_id"), "gate_id")
    gate = state.gates.get(gate_id)
    decision_ref = R.identifier(payload.get("decision_ref"), "decision_ref")
    decision = state.decisions.get(decision_ref)
    if (gate is None or gate.intent_id != intent.intent_id
            or decision is None or decision.intent_id != intent.intent_id
            or decision.payload.get("gate_id") != gate_id
            or decision.payload.get("decision") != "approved"
            or gate.payload.get("revision_hash") != revision_hash
            or gate.payload.get("expires_at") is not None
            and gate.payload.get("expires_at") <= record.timestamp):
        raise OutcomeTransitionError("inference authorization requires an unexpired approved gate")
    latest = max((item for item in state.decisions.values()
                  if item.intent_id == intent.intent_id
                  and item.payload.get("gate_id") == gate_id),
                 key=lambda item: item.seq, default=None)
    if latest is None or latest.record_id != decision_ref:
        raise OutcomeStaleError("inference approval is no longer the latest gate decision")
    action_digest = R._hash(payload.get("action_digest"), "action_digest")
    expected_digest = R.inference_authorization_action_digest(
        intent.intent_id, revision_hash, attempt_id, failed_id, model_ref,
        endpoint_ref, input_digest, max_input, max_output, max_duration,
        reservation_id, link_id, epoch)
    if (action_digest != expected_digest
            or gate.payload.get("action_digest") != expected_digest
            or decision.payload.get("action_digest") != expected_digest):
        raise OutcomeStaleError("approved inference action digest does not match authorization")
    request = {key: value for key, value in payload.items()
               if key not in {"schema", "request_hash"}}
    if R.require_request_hash(payload) != R.request_hash(
            R.INFERENCE_AUTHORIZED, intent.intent_id, request):
        raise OutcomeValidationError("inference authorization request hash is invalid")
    state.inference_authorizations[authorization_id] = _reserved(record, payload)


def _apply_inference_request_started(state: OutcomeState,
                                     record: R.OutcomeRecord) -> None:
    payload = _payload(record, R.INFERENCE_REQUEST_SCHEMA)
    allowed = {"schema", "authorization_id", "request_id", "attempt_id",
               "revision_hash", "input_digest", "request_hash"}
    if set(payload) != allowed:
        raise OutcomeValidationError("inference request has unknown or missing fields")
    authorization_id = R.identifier(payload.get("authorization_id"), "authorization_id")
    auth = state.inference_authorizations.get(authorization_id)
    if auth is None or auth.intent_id != record.intent_id:
        raise OutcomeNotFoundError("inference authorization does not exist")
    if authorization_id in state.inference_requests:
        raise OutcomeConflictError("inference authorization already has a request")
    request_id = R.identifier(payload.get("request_id"), "request_id")
    if any(item.payload.get("request_id") == request_id
           for item in state.inference_requests.values()):
        raise OutcomeConflictError("inference request ID is not reusable")
    for name in ("attempt_id", "revision_hash", "input_digest"):
        if payload.get(name) != auth.payload.get(name):
            raise OutcomeStaleError(f"inference request {name} does not match authorization")
    attempt = state.attempts.get(payload["attempt_id"])
    intent = state.intent(record.intent_id)
    if (attempt is None or attempt.state != "running"
            or attempt.revision_hash != intent.revision_hash
            or payload["revision_hash"] != intent.revision_hash):
        raise OutcomeStaleError("inference request attempt is no longer current and running")
    auth_body = auth.payload
    reservation_id = auth_body["quota_reservation_id"]
    reservation = state.quota_reservations.get(reservation_id)
    if (attempt.quota_reservation_id != reservation_id
            or reservation is None or reservation_id in state.quota_settlements):
        raise OutcomeStaleError("inference token reservation is no longer active")
    gate_id = auth_body["gate_id"]
    gate = state.gates.get(gate_id)
    decision = state.decisions.get(auth_body["decision_ref"])
    latest = max((item for item in state.decisions.values()
                  if item.intent_id == intent.intent_id
                  and item.payload.get("gate_id") == gate_id),
                 key=lambda item: item.seq, default=None)
    if (gate is None or decision is None or latest is None
            or latest.record_id != decision.record_id
            or decision.payload.get("decision") != "approved"
            or gate.payload.get("expires_at") is not None
            and gate.payload.get("expires_at") <= record.timestamp):
        raise OutcomeStaleError("inference approval expired or was superseded before request start")
    link_id = auth_body.get("project_link_id")
    if link_id is not None:
        link = state.project_links.get(link_id)
        scope = state.project_scopes.get(link_id)
        epoch = auth_body.get("scope_epoch")
        if (link is None or link.intent_id != intent.intent_id
                or scope is None or state.project_scope_epochs.get(link_id) != epoch
                or scope.payload.get("epoch") != epoch
                or "read" not in scope.payload.get("capabilities", [])):
            raise OutcomeStaleError("inference project read scope was revoked before request start")
    if _has_unresolved_effect(state, intent.intent_id, attempt.work_id):
        raise OutcomeTransitionError("inference request blocked by unresolved effect")
    if any(req.intent_id == intent.intent_id
           and req.payload.get("attempt_id") == attempt.attempt_id
           and req.payload.get("status") == "pending"
           for req in state.cancellation_requests.values()):
        raise OutcomeTransitionError("cancelled attempt cannot issue inference request")
    request = {key: value for key, value in payload.items()
               if key not in {"schema", "request_hash"}}
    if R.require_request_hash(payload) != R.request_hash(
            R.INFERENCE_REQUEST_STARTED, intent.intent_id, request):
        raise OutcomeValidationError("inference request hash is invalid")
    state.inference_requests[authorization_id] = _reserved(record, payload)


def _apply_inference_receipt(state: OutcomeState,
                             record: R.OutcomeRecord) -> None:
    payload = _payload(record, R.INFERENCE_RECEIPT_SCHEMA)
    allowed = {"schema", "authorization_id", "request_id", "status",
               "output_digest", "tokens_used", "http_status", "request_hash"}
    if set(payload) != allowed:
        raise OutcomeValidationError("inference receipt has unknown or missing fields")
    authorization_id = R.identifier(payload.get("authorization_id"), "authorization_id")
    request = state.inference_requests.get(authorization_id)
    auth = state.inference_authorizations.get(authorization_id)
    if request is None or auth is None or request.intent_id != record.intent_id:
        raise OutcomeNotFoundError("inference request start does not exist")
    if authorization_id in state.inference_receipts:
        raise OutcomeConflictError("inference request already has a receipt")
    if payload.get("request_id") != request.payload.get("request_id"):
        raise OutcomeStaleError("inference receipt request ID does not match")
    status = R.text(payload.get("status"), "status", limit=32)
    if status not in {"complete", "uncertain"}:
        raise OutcomeValidationError("inference receipt status is invalid")
    digest = (None if payload.get("output_digest") is None else
              R._hash(payload.get("output_digest"), "output_digest"))
    tokens = R.integer(payload.get("tokens_used"), "tokens_used", minimum=0)
    http_status = (None if payload.get("http_status") is None else
                   R.integer(payload.get("http_status"), "http_status",
                             minimum=100))
    if http_status is not None and http_status > 599:
        raise OutcomeValidationError("http_status exceeds 599")
    if status == "complete":
        if digest is None or http_status is None or not 200 <= http_status < 300:
            raise OutcomeValidationError("complete inference receipt requires output digest and 2xx status")
    if tokens > auth.payload["max_input_tokens"] + auth.payload["max_output_tokens"]:
        raise OutcomeValidationError("inference receipt exceeds authorized token limit")
    request_body = {key: value for key, value in payload.items()
                    if key not in {"schema", "request_hash"}}
    if R.require_request_hash(payload) != R.request_hash(
            R.INFERENCE_RECEIPT, record.intent_id, request_body):
        raise OutcomeValidationError("inference receipt hash is invalid")
    state.inference_receipts[authorization_id] = _reserved(record, payload)


def _reserved(record: R.OutcomeRecord,
              payload: Mapping[str, Any]) -> ReservedRecord:
    return ReservedRecord(
        record_id=record.record_id, seq=record.seq, timestamp=record.timestamp,
        actor=record.actor, intent_id=record.intent_id,
        payload=dict(payload))


def _reserved_for(bucket: Mapping[str, ReservedRecord],
                  intent_id: str) -> list[ReservedRecord]:
    return sorted(
        (item for item in bucket.values() if item.intent_id == intent_id),
        key=lambda item: item.seq)


_HANDLERS = {
    R.INTENT_SUBMITTED: _apply_intent_submitted,
    R.INTENT_REVISED: _apply_intent_revised,
    R.INTENT_TRANSITIONED: _apply_intent_transitioned,
    R.WORK_ADDED: _apply_work_added,
    R.WORKFLOW_GRAPH_SET: _apply_workflow_graph_set,
    R.WORKFLOW_BRANCH_SELECTED: _apply_workflow_branch_selected,
    R.WORKFLOW_CONSULTATION_RESOLVED: _apply_workflow_consultation_resolved,
    R.WORK_TRANSITIONED: _apply_work_transitioned,
    R.WORK_STALE: _apply_work_transitioned,
    R.STUDY_WORK_SKIPPED: _apply_study_work_skipped,
    R.STUDY_REGISTRATION_COMMITTED: _apply_study_registration_committed,
    R.STUDY_RUNTIME_BINDING_COMMITTED: _apply_study_runtime_binding_committed,
    R.STUDY_PACKET_RELEASED: _apply_study_packet_released,
    R.STUDY_SCORE_COMMITTED: _apply_study_score_committed,
    R.STUDY_PRECLAIM_FAILED: _apply_study_preclaim_failed,
    R.WORK_INTERRUPTED: _apply_work_interrupted,
    R.WORK_CANCELLATION_REQUESTED: _apply_work_cancellation_requested,
    R.WORK_CANCELLATION_FINALIZED: _apply_work_cancellation_finalized,
    R.ATTEMPT_QUEUED: _apply_attempt_queued,
    R.ATTEMPT_STARTED: _apply_attempt_started,
    R.ATTEMPT_FINISHED: _apply_attempt_finished,
    R.EVENT_APPENDED: _apply_event_appended,
    R.PROJECT_LINKED: _apply_project_linked,
    R.PROJECT_UNLINKED: _apply_project_unlinked,
    R.PROJECT_SCOPE_GRANTED: _apply_project_scope_granted,
    R.PROJECT_SCOPE_REVOKED: _apply_project_scope_revoked,
    R.PROJECT_BACKEND_MAPPED: _apply_project_backend_mapped,
    R.PROJECT_BACKEND_CONFLICT: _apply_project_backend_conflict,
    R.PROJECT_BACKEND_EFFECT_TERMINAL: _apply_project_backend_effect_terminal,
    R.GATE_CREATED: _apply_gate_created,
    R.DECISION_RECORDED: _apply_decision_recorded,
    R.EVIDENCE_RECORDED: _apply_evidence_recorded,
    R.EFFECT_RECORDED: _apply_effect_recorded,
    R.OUTCOME_RECORDED: _apply_outcome_recorded,
    R.QUOTA_ADMITTED: _apply_quota_admitted,
    R.QUOTA_SETTLED: _apply_quota_settled,
    R.INFERENCE_AUTHORIZED: _apply_inference_authorized,
    R.INFERENCE_REQUEST_STARTED: _apply_inference_request_started,
    R.INFERENCE_RECEIPT: _apply_inference_receipt,
}
