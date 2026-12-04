"""Manual and local-harness adapter for guarded outcomes decisions.

This adapter exposes the same versioned views and common local workflow
operations as the CLI and MCP surfaces. It delegates all state changes to the
canonical OutcomeStore journal. Actor labels are audit data, not credentials.
"""
from __future__ import annotations

from typing import Any

from ozagia.core.outcomes import records as R
from ozagia.core.outcomes.consultations import (
    create_consultation_gate,
    project_consultation,
    resolve_consultation,
)
from ozagia.core.outcomes.expertise import (
    check_expertise_readiness,
    define_expertise,
)
from ozagia.core.outcomes.quota import (
    admit_work as admit_quota,
    project_quota,
    settle_work as settle_quota,
)
from ozagia.core.outcomes.errors import (
    OutcomeConflictError,
    OutcomeNotFoundError,
    OutcomeStaleError,
    OutcomeValidationError,
)
from ozagia.core.outcomes.store import OutcomeStore
from ozagia.core.outcomes.view import list_view, view
from ozagia.core.outcomes.return_summary import return_to_work_summary
from ozagia.core.outcomes.forecast import project_forecasts
from ozagia.core.outcomes.workflow_contracts import (
    selected_branch_children,
    validate_consultation_policy,
)
from ozagia.integrations.outcomes.settings_skill import (
    TRUSTED_SETTINGS_POLICY_REF,
    apply_settings as _apply_settings,
    create_settings_gate as _create_settings_gate,
    preview_settings as _preview_settings,
    rollback_settings as _rollback_settings,
)
from ozagia.integrations.outcomes.effect_validation import (
    validate_python_effect as _validate_python_effect,
)


_UNSET_PROJECT = object()


class ManualOutcomesAdapter:
    """A no-state adapter over one explicitly supplied canonical store."""

    def __init__(self, store: OutcomeStore):
        if not isinstance(store, OutcomeStore):
            raise TypeError("ManualOutcomesAdapter requires an OutcomeStore")
        self.store = store

    def show(self, intent_id: str, *, events_limit: int = 25) -> dict[str, Any]:
        return view(intent_id, self.store, events_limit=events_limit)

    def list(self, *, limit: int = 25) -> dict[str, Any]:
        """Return the bounded canonical list projection without writing."""
        return list_view(self.store, limit=limit)

    def events(
        self, intent_id: str, *, after: int = 0, limit: int = 100,
    ) -> dict[str, Any]:
        """Read a bounded journal page with the same cursor contract as CLI."""
        page = self.store.follow(after, intent_id=intent_id, limit=limit)
        return {
            "schema": "ozagia.outcomes.view.v1",
            "kind": "events",
            "intent_id": intent_id,
            "after_seq": after,
            **page,
        }

    def return_to_work(
        self, intent_id: str, *, after_seq: int = 0, limit: int = 100,
    ) -> dict[str, Any]:
        """Read a bounded, journal-derived resume summary."""
        return return_to_work_summary(
            self.store, intent_id, after_seq=after_seq, limit=limit)

    def forecasts(
        self, intent_id: str, *, after_seq: int = 0, limit: int = 20,
    ) -> dict[str, Any]:
        """Read replay-validated forecast rows using a sequence cursor."""
        if isinstance(after_seq, bool) or not isinstance(after_seq, int) or after_seq < 0:
            raise OutcomeValidationError("after_seq must be a non-negative integer")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise OutcomeValidationError("limit must be between 1 and 100")
        rows = project_forecasts(self.store, intent_id)
        remaining = [row for row in rows if row["seq"] > after_seq]
        page = remaining[:limit]
        return {
            "schema": "ozagia.outcomes.forecast_projection.v1",
            "intent_id": intent_id,
            "count": len(rows),
            "forecasts": page,
            "cursor": after_seq,
            "next_cursor": page[-1]["seq"] if page else after_seq,
            "more": len(remaining) > len(page),
            "replay_validated": True,
        }

    def settings_preview(
        self, intent_id: str, transaction_id: str,
        values: dict[str, Any], *,
        policy_ref: str = TRUSTED_SETTINGS_POLICY_REF,
        actor: str | None = None,
    ) -> dict[str, Any]:
        """Preview typed settings through the journaled local transaction."""
        return _preview_settings(
            self.store, intent_id, transaction_id, values,
            policy_ref=policy_ref, actor=actor)

    def settings_gate(
        self, intent_id: str, transaction_id: str, gate_id: str, *,
        operation: str, actor: str | None = None,
    ) -> dict[str, Any]:
        """Create an exact settings gate without recording approval."""
        return _create_settings_gate(
            self.store, intent_id, transaction_id, gate_id,
            operation=operation, actor=actor)

    def settings_apply(
        self, intent_id: str, transaction_id: str, decision_ref: str, *,
        policy_ref: str = TRUSTED_SETTINGS_POLICY_REF,
        actor: str | None = None,
    ) -> dict[str, Any]:
        """Apply settings only with an independently recorded approval."""
        return _apply_settings(
            self.store, intent_id, transaction_id, decision_ref,
            policy_ref=policy_ref, actor=actor)

    def settings_rollback(
        self, intent_id: str, transaction_id: str, decision_ref: str, *,
        policy_ref: str = TRUSTED_SETTINGS_POLICY_REF,
        actor: str | None = None,
    ) -> dict[str, Any]:
        """Restore the protected preimage only with a separate approval."""
        return _rollback_settings(
            self.store, intent_id, transaction_id, decision_ref,
            policy_ref=policy_ref, actor=actor)

    def validate_python_effect(
        self, intent_id: str, effect_key: str, *,
        idempotency_key: str, actor: str = "manual",
    ) -> dict[str, Any]:
        """Run Ozagia's fixed validation for one applied journaled effect."""
        result = _validate_python_effect(
            self.store, intent_id, effect_key,
            idempotency_key=idempotency_key, actor=actor)
        return {
            "schema": "ozagia.outcomes.validation_result.v1",
            **result.to_dict(),
        }

    def add_work(
        self, intent_id: str, title: str, *, kind: str = "task",
        work_id: str | None = None, revision_hash: str | None = None,
        project_ref: Any = _UNSET_PROJECT,
        project_link_id: str | None = None,
        context_refs: tuple[str, ...] | list[str] = (),
        depends_on: tuple[str, ...] | list[str] = (),
        idempotency_key: str | None = None, actor: str | None = None,
    ) -> dict[str, Any]:
        """Add work through the canonical store's validated lifecycle API."""
        project_args = ({"project_ref": project_ref}
                        if project_ref is not _UNSET_PROJECT else {})
        return {
            "schema": "ozagia.outcomes.work_result.v1",
            **self.store.add_work(
                intent_id, title, kind=kind, work_id=work_id,
                revision_hash=revision_hash, project_link_id=project_link_id,
                context_refs=context_refs,
                depends_on=depends_on, idempotency_key=idempotency_key,
                actor=actor, **project_args),
        }

    def set_workflow(
        self, intent_id: str, nodes: dict[str, Any], edges: list[Any], *,
        revision_hash: str | None = None,
        idempotency_key: str | None = None, actor: str | None = None,
    ) -> dict[str, Any]:
        """Validate and persist the complete current-revision workflow graph."""
        return {
            "schema": "ozagia.outcomes.workflow_graph.v1",
            **self.store.set_workflow_graph(
                intent_id, nodes, edges, idempotency_key=idempotency_key,
                revision_hash=revision_hash, actor=actor),
        }

    def record_evidence(
        self, intent_id: str, *, source: str, evidence_id: str | None = None,
        artifact_digest: str | None = None, method: str | None = None,
        coverage: str | None = None, freshness: str = "current",
        refs: tuple[str, ...] | list[str] = (), detail: str | None = None,
        revision_hash: str | None = None,
        require_current_revision: bool = True,
        actor: str | None = None, idempotency_key: str | None = None,
        now_ms: int | None = None,
    ) -> dict[str, Any]:
        """Refuse evidence claims because this adapter authenticates no actor.

        Evidence can satisfy a successful-attempt precondition. A caller-set
        actor label or reference is therefore not sufficient proof of source.
        Use the TTY-confirmed CLI path for local operator evidence, or a fixed
        verifier that writes its own provenance through the store service.
        """
        del intent_id, source, evidence_id, artifact_digest, method, coverage
        del freshness, refs, detail, revision_hash, require_current_revision
        del actor, idempotency_key, now_ms
        raise OutcomeValidationError(
            "manual adapter cannot authenticate evidence provenance; use "
            "the interactive operator evidence path or a fixed verifier")

    def define_expertise(
        self, intent_id: str, expertise_id: str, version: int, content: str, *,
        scope_ref: str, provenance_refs: tuple[str, ...] | list[str] = (),
        applicability: dict[str, Any] | None = None,
        actor: str | None = None,
    ) -> dict[str, Any]:
        """Journal one immutable manual expertise version, inactive by default."""
        return define_expertise(
            self.store, intent_id, expertise_id, version, content,
            scope_ref=scope_ref, provenance_refs=provenance_refs,
            applicability=applicability, actor=actor)

    def check_expertise(
        self, intent_id: str, work_id: str,
        expertise_ids: tuple[str, ...] | list[str],
    ) -> dict[str, Any]:
        """Read dependency gaps and the exact active closure for one work item."""
        return check_expertise_readiness(
            self.store, intent_id, work_id, expertise_ids)

    def admit_quota(
        self, intent_id: str, work_id: str, reservation_id: str, units: int,
        *, unit: str, windows: list[dict[str, Any]],
        required_window_ids: list[str], actor: str | None = None,
        now_ms: int | None = None,
    ) -> dict[str, Any]:
        """Record a caller-supplied quota snapshot and reserve work capacity."""
        return admit_quota(
            self.store, intent_id, work_id, reservation_id, units,
            unit=unit, windows=windows,
            required_window_ids=required_window_ids, actor=actor,
            now_ms=now_ms)

    def settle_quota(
        self, intent_id: str, reservation_id: str, *, disposition: str,
        actual_units: int = 0, actor: str | None = None,
        now_ms: int | None = None,
    ) -> dict[str, Any]:
        """Settle or release a terminal work reservation in the journal."""
        return settle_quota(
            self.store, intent_id, reservation_id,
            disposition=disposition, actual_units=actual_units,
            actor=actor, now_ms=now_ms)

    def quota(self, intent_id: str) -> dict[str, Any]:
        """Read replay-validated reservations and commitments."""
        return project_quota(self.store, intent_id)

    def start_attempt(
        self, intent_id: str, work_id: str, *, attempt_id: str | None = None,
        worker_ref: str | None = None, assignment_ref: str | None = None,
        baseline_ref: str | None = None, lease_generation: int | None = None,
        lease_ref: str | None = None,
        expertise_ids: tuple[str, ...] | list[str] = (),
        quota_reservation_id: str | None = None,
        revision_hash: str | None = None,
        actor: str | None = None, idempotency_key: str | None = None,
        now_ms: int | None = None,
    ) -> dict[str, Any]:
        """Start work through the canonical readiness and lease checks."""
        return self.store.start_attempt(
            intent_id, work_id, attempt_id=attempt_id, worker_ref=worker_ref,
            assignment_ref=assignment_ref, baseline_ref=baseline_ref,
            lease_generation=lease_generation, lease_ref=lease_ref,
            expertise_ids=expertise_ids,
            quota_reservation_id=quota_reservation_id,
            revision_hash=revision_hash, actor=actor,
            idempotency_key=idempotency_key, now_ms=now_ms)

    def finish_attempt(
        self, intent_id: str, attempt_id: str, outcome: str, *,
        detail: str | None = None,
        evidence_refs: tuple[str, ...] | list[str] = (),
        lease_generation: int | None = None, actor: str | None = None,
        idempotency_key: str | None = None, now_ms: int | None = None,
    ) -> dict[str, Any]:
        """Finish running work through canonical effect/evidence checks."""
        return self.store.finish_attempt(
            intent_id, attempt_id, outcome, detail=detail,
            evidence_refs=evidence_refs, lease_generation=lease_generation,
            actor=actor, require_current_evidence=(outcome == "succeeded"),
            idempotency_key=idempotency_key, now_ms=now_ms)

    def queue_attempt(
        self, intent_id: str, work_id: str, *, attempt_id: str | None = None,
        worker_ref: str | None = None, assignment_ref: str | None = None,
        baseline_ref: str | None = None, lease_generation: int = 1,
        lease_ref: str | None = None, actor: str | None = None,
        expected_revision_hash: str | None = None,
        idempotency_key: str | None = None, now_ms: int | None = None,
    ) -> dict[str, Any]:
        """Reserve one claimable work item as a durable queued attempt."""
        return self.store.queue_attempt(
            intent_id, work_id, attempt_id=attempt_id, worker_ref=worker_ref,
            assignment_ref=assignment_ref, baseline_ref=baseline_ref,
            lease_generation=lease_generation, lease_ref=lease_ref,
            expected_revision_hash=expected_revision_hash,
            actor=actor, idempotency_key=idempotency_key, now_ms=now_ms)

    def interrupt_work(
        self, intent_id: str, work_id: str, cause: str, *, reason: str,
        expected_revision_hash: str | None = None,
        revocation_ref: str | None = None, actor: str | None = None,
        idempotency_key: str | None = None, now_ms: int | None = None,
    ) -> dict[str, Any]:
        """Stop one active work item through the canonical interruption event."""
        return {
            "schema": "ozagia.outcomes.work_interruption_result.v1",
            **self.store.interrupt_work(
                intent_id, work_id, cause, reason=reason,
                expected_revision_hash=expected_revision_hash,
                revocation_ref=revocation_ref, actor=actor,
                idempotency_key=idempotency_key, now_ms=now_ms),
        }

    def request_work_cancellation(
        self, intent_id: str, work_id: str, attempt_id: str, *,
        cause: str, effect_ref: str, reason: str,
        expected_revision_hash: str, lease_generation: int,
        actor: str | None = None,
        idempotency_key: str, now_ms: int | None = None,
    ) -> dict[str, Any]:
        """Journal a nonterminal request to cancel one unresolved effect."""
        return {
            "schema": "ozagia.outcomes.cancellation_request_result.v1",
            **self.store.request_work_cancellation(
                intent_id, work_id, attempt_id, cause=cause,
                effect_ref=effect_ref,
                reason=reason,
                expected_revision_hash=expected_revision_hash,
                lease_generation=lease_generation, actor=actor,
                idempotency_key=idempotency_key, now_ms=now_ms),
        }

    def finalize_work_cancellation(
        self, intent_id: str, request_ref: str, *,
        actor: str | None = None, now_ms: int | None = None,
    ) -> dict[str, Any]:
        """Finalize only after the canonical effect receipt is reconciled."""
        return {
            "schema": "ozagia.outcomes.cancellation_finalization_result.v1",
            **self.store.finalize_work_cancellation(
                intent_id, request_ref, actor=actor, now_ms=now_ms),
        }

    def retry_work(
        self, intent_id: str, work_id: str, *, reason: str = "retry requested",
        actor: str | None = None, idempotency_key: str | None = None,
        now_ms: int | None = None,
    ) -> dict[str, Any]:
        """Requeue failed work through the canonical journal service."""
        return {
            "schema": "ozagia.outcomes.work_result.v1",
            **self.store.retry_work(
                intent_id, work_id, reason=reason, actor=actor,
                idempotency_key=idempotency_key, now_ms=now_ms),
        }

    def branch_gate(
        self, intent_id: str, branch_id: str, outcome: str, gate_id: str, *,
        idempotency_key: str, actor: str | None = None,
    ) -> dict[str, Any]:
        """Create the exact current-revision gate for a declared branch path."""
        state = self.store.materialize()
        intent = state.intent(R.identifier(intent_id, "intent_id"))
        branch_value = R.identifier(branch_id, "branch_id")
        gate_value = R.identifier(gate_id, "gate_id")
        if state.workflow_revision_hash.get(intent_id) != intent.revision_hash:
            raise OutcomeValidationError(
                "the current intent revision has no persisted workflow graph")
        branch = state.work.get(branch_value)
        if (branch is None or branch.intent_id != intent_id
                or branch.revision_hash != intent.revision_hash):
            raise OutcomeNotFoundError(
                f"current-revision branch {branch_value!r} does not exist")
        if (branch.workflow_node is None
                or branch.workflow_node.get("node_type") != "branch"):
            raise OutcomeValidationError("work item is not a branch node")
        selected_branch_children(branch.workflow_node, outcome)
        action = R.workflow_branch_action_digest(
            intent_id, intent.revision_hash, branch_value, outcome)
        result = self.store.record_gate(
            intent_id, gate_value, required=True,
            revision_hash=intent.revision_hash, action_digest=action,
            target=branch_value,
            detail=f"Approve workflow branch outcome {branch_value} -> {outcome}",
            actor=actor, idempotency_key=idempotency_key)
        return {"schema": "ozagia.outcomes.workflow_branch_gate_result.v1",
                "intent_id": intent_id, "branch_id": branch_value,
                "outcome": outcome, "gate_id": gate_value,
                "revision_hash": intent.revision_hash,
                "action_digest": action, "target": branch_value,
                "required": True, **result}

    def record_decision(
        self, intent_id: str, gate_id: str, decision: str, *,
        idempotency_key: str, detail: str | None = None,
        actor: str | None = None,
    ) -> dict[str, Any]:
        """Refuse approvals: this adapter has no trusted operator identity.

        ``actor`` is audit metadata and cannot establish who approved a gate.
        The interactive CLI is the only current human decision path; future
        authenticated integrations should call the canonical decision service
        only after resolving an independently trusted principal.
        """
        del intent_id, gate_id, decision, idempotency_key, detail, actor
        raise OutcomeValidationError(
            "manual adapter cannot record approvals; use the authenticated "
            "operator decision path")

    def select_branch(
        self, intent_id: str, branch_id: str, outcome: str, *,
        decision_ref: str, idempotency_key: str, actor: str | None = None,
    ) -> dict[str, Any]:
        result = self.store.select_workflow_branch(
            intent_id, branch_id, outcome, decision_ref=decision_ref,
            actor=actor, idempotency_key=idempotency_key)
        return {
            "schema": "ozagia.outcomes.workflow_branch_selection_result.v1",
            **result,
        }

    def consultation_gate(
        self, intent_id: str, work_id: str, outcome: str, gate_id: str, *,
        idempotency_key: str, actor: str | None = None,
    ) -> dict[str, Any]:
        """Request an exact required gate; never records its approval."""
        return {
            "schema": "ozagia.outcomes.consultation_gate_result.v1",
            **create_consultation_gate(
                self.store, intent_id, work_id, outcome, gate_id,
                idempotency_key=idempotency_key, actor=actor),
        }

    def consultation_response(
        self, intent_id: str, work_id: str, policy: dict[str, Any], *,
        response_id: str, respondent_ref: str, outcome: str,
        observed_at_ms: int,
    ) -> dict[str, Any]:
        """Refuse responses until this adapter can authenticate respondents.

        Respondent labels participate in consultation thresholds, so treating
        a caller-supplied label as an identity would let one caller manufacture
        the required quorum. Use the TTY-confirmed CLI path for local responses.
        """
        del intent_id, work_id, policy, response_id, respondent_ref, outcome
        del observed_at_ms
        raise OutcomeValidationError(
            "manual adapter cannot authenticate consultation respondents; "
            "use the authenticated operator response path")

    def consultation_status(
        self, intent_id: str, work_id: str, *,
        revision_hash: str | None = None,
        policy: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Project consultation state; supply policy before first response."""
        try:
            projection = project_consultation(
                self.store, intent_id, work_id,
                revision_hash=revision_hash)
        except OutcomeNotFoundError as exc:
            if "no recorded responses" not in str(exc) or policy is None:
                raise
            policy_value = validate_consultation_policy(policy)
            state = self.store.materialize()
            intent = state.intent(R.identifier(intent_id, "intent_id"))
            item = state.work.get(R.identifier(work_id, "work_id"))
            revision = revision_hash or intent.revision_hash
            if item is None or item.intent_id != intent_id:
                raise
            if item.revision_hash != revision or revision != intent.revision_hash:
                raise OutcomeStaleError(
                    "consultation status must use the current revision")
            node_policy_ref = (item.workflow_node or {}).get(
                "consultation_policy_ref")
            if node_policy_ref != policy_value["policy_ref"]:
                raise OutcomeConflictError(
                    "consultation policy does not match the workflow node")
            pinned_approvers = (item.workflow_node or {}).get(
                "consultation_approvers")
            if policy_value.get("allowed_respondents") != pinned_approvers:
                raise OutcomeConflictError(
                    "consultation approvers do not match the workflow node")
            projection = {
                "schema": "ozagia.outcomes.consultation_projection.v1",
                "intent_id": intent_id,
                "work_id": work_id,
                "revision_hash": revision,
                "policy_ref": policy_value["policy_ref"],
                "status": "pending",
                "consensus_status": "pending",
                "proposed_outcome": None,
                "resolved_outcome": None,
                "responses": [],
                "policy": policy_value,
                "policy_sha256": None,
                "response_set_sha256": None,
                "resolution_ref": None,
                "advisory_only": True,
            }
        return {
            "schema": "ozagia.outcomes.consultation_projection.v1",
            **projection,
        }

    def resolve_consultation(
        self, intent_id: str, work_id: str, outcome: str, *,
        gate_id: str, decision_ref: str, idempotency_key: str,
        actor: str | None = None,
    ) -> dict[str, Any]:
        """Resolve only from a separately recorded exact gate decision."""
        return {
            "schema": "ozagia.outcomes.consultation_resolution_result.v1",
            **resolve_consultation(
                self.store, intent_id, work_id, outcome, gate_id=gate_id,
                decision_ref=decision_ref, idempotency_key=idempotency_key,
                actor=actor),
        }
