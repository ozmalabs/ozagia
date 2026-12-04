"""Read and request bounded actions against the canonical outcomes journal.

MCP can request branch/consultation gates and submit decisions already recorded
through the operator path. It cannot record an approval. Actor labels are
fixed to this surface and are audit metadata, not authenticated identity.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ozagia.core.outcomes.errors import (
    OutcomeNotFoundError,
    OutcomeStoreError,
    OutcomeValidationError,
)
from ozagia.core.outcomes.consultations import (
    create_consultation_gate,
    resolve_consultation,
)
from ozagia.core.outcomes.records import workflow_branch_action_digest
from ozagia.core.outcomes import records as outcome_records
from ozagia.core.outcomes.store import (
    DEFAULT_ACTIVE,
    DEFAULT_EVENTS,
    DEFAULT_FOLLOW,
    MAX_ACTIVE,
    MAX_EVENTS,
    MAX_FOLLOW,
    OutcomeStore,
)
from ozagia.core.outcomes.view import list_view, view
from ozagia.integrations.outcomes.manual import ManualOutcomesAdapter
from ozagia.core.outcomes.workflow_contracts import selected_branch_children
from ozagia.core.outcomes.workflow_contracts import (
    MAX_WORKFLOW_EDGES, MAX_WORKFLOW_NODES)
from ozagia.core.outcomes.return_summary import (
    DEFAULT_LIMIT as DEFAULT_RETURN_LIMIT,
    return_to_work_summary,
)
from ozagia.core.outcomes.forecast import project_forecasts
from ozagia.core.outcomes.quota import project_quota
from ozagia.core.outcomes.expertise import check_expertise_readiness
from ozagia.integrations.outcomes.effect_validation import (
    validate_python_effect as _validate_python_effect,
)
from ozagia.integrations.outcomes.settings_skill import (
    TRUSTED_SETTINGS_POLICY_REF,
    apply_settings,
    create_settings_gate as create_settings_transaction_gate,
    preview_settings,
    rollback_settings,
)


def _schema(properties: dict[str, Any], required: list[str] | None = None
            ) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": required or [],
        "additionalProperties": False,
    }


DEFAULT_FORECAST_LIMIT = 20
MAX_FORECAST_LIMIT = 100


def _error_result(exc: BaseException) -> dict[str, Any]:
    """Return the same typed error contract for every outcomes tool."""
    return {
        "ok": False,
        "code": getattr(exc, "code", "outcomes.invalid_request"),
        "error": str(exc),
    }


def _bounded_int(value: Any, *, name: str, minimum: int, maximum: int,
                 default: int) -> int:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer")
    if value < minimum or value > maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}")
    return value


def outcomes_tools(root_or_store: str | Path | OutcomeStore
                   ) -> list[tuple[dict[str, Any], Any]]:
    """Return ``(spec, handler)`` pairs backed by the canonical journal.

    Pass a repository root in normal server setup or an ``OutcomeStore`` in
    tests/embedded use. All tools share that store and its journal; there is no
    MCP-specific state file.
    """
    # Construct the store when a tool is called. MCP server initialization
    # must remain side-effect free and workspaces may not exist yet.
    store: OutcomeStore | None = (
        root_or_store if isinstance(root_or_store, OutcomeStore) else None)

    def get_store() -> OutcomeStore:
        nonlocal store
        if store is None:
            store = OutcomeStore(root_or_store)
        return store

    def list_intents(args: dict[str, Any]) -> dict[str, Any]:
        try:
            limit = _bounded_int(
                args.get("limit"), name="limit", minimum=1,
                maximum=MAX_ACTIVE, default=DEFAULT_ACTIVE)
            return list_view(get_store(), limit=limit)
        except (OutcomeStoreError, ValueError, TypeError) as exc:
            return _error_result(exc)

    def show_intent(args: dict[str, Any]) -> dict[str, Any]:
        try:
            events_limit = _bounded_int(
                args.get("events_limit"), name="events_limit", minimum=1,
                maximum=MAX_EVENTS, default=DEFAULT_EVENTS)
            return view(str(args.get("intent_id", "")), get_store(),
                        events_limit=events_limit)
        except (OutcomeStoreError, ValueError, TypeError) as exc:
            return _error_result(exc)

    def intent_events(args: dict[str, Any]) -> dict[str, Any]:
        try:
            after = _bounded_int(
                args.get("after"), name="after", minimum=0,
                maximum=2**63 - 1, default=0)
            limit = _bounded_int(
                args.get("limit"), name="limit", minimum=1,
                maximum=MAX_FOLLOW, default=DEFAULT_FOLLOW)
            return get_store().follow(
                after_seq=after,
                intent_id=str(args.get("intent_id", "")),
                limit=limit,
            )
        except (OutcomeStoreError, ValueError, TypeError) as exc:
            return _error_result(exc)

    def return_to_work(args: dict[str, Any]) -> dict[str, Any]:
        try:
            after_seq = _bounded_int(
                args.get("after_seq"), name="after_seq", minimum=0,
                maximum=2**63 - 1, default=0)
            limit = _bounded_int(
                args.get("limit"), name="limit", minimum=1,
                maximum=MAX_FOLLOW, default=DEFAULT_RETURN_LIMIT)
            return return_to_work_summary(
                get_store(), str(args.get("intent_id", "")),
                after_seq=after_seq, limit=limit)
        except (OutcomeStoreError, ValueError, TypeError) as exc:
            code = getattr(exc, "code", "outcomes.invalid_request")
            return {"ok": False, "code": code, "error": str(exc)}

    def forecasts(args: dict[str, Any]) -> dict[str, Any]:
        try:
            after_seq = _bounded_int(
                args.get("after_seq"), name="after_seq", minimum=0,
                maximum=2**63 - 1, default=0)
            limit = _bounded_int(
                args.get("limit"), name="limit", minimum=1,
                maximum=MAX_FORECAST_LIMIT, default=DEFAULT_FORECAST_LIMIT)
            rows = project_forecasts(
                get_store(), str(args.get("intent_id", "")))
            remaining = [row for row in rows if row["seq"] > after_seq]
            page = remaining[:limit]
            next_cursor = page[-1]["seq"] if page else after_seq
            return {
                "schema": "ozagia.outcomes.forecast_projection.v1",
                "intent_id": str(args.get("intent_id", "")),
                "count": len(rows),
                "forecasts": page,
                "cursor": after_seq,
                "next_cursor": next_cursor,
                "more": len(remaining) > len(page),
                "replay_validated": True,
            }
        except (OutcomeStoreError, ValueError, TypeError, KeyError) as exc:
            code = getattr(exc, "code", "outcomes.invalid_request")
            return {"ok": False, "code": code, "error": str(exc)}

    def quota_projection(args: dict[str, Any]) -> dict[str, Any]:
        """Read quota state without accepting caller-invented meter readings."""
        try:
            limit = _bounded_int(args.get("limit"), name="limit", minimum=1,
                                 maximum=100, default=20)
            after = _bounded_int(args.get("after"), name="after",
                                 minimum=0, maximum=2**63 - 1, default=0)
            projection = project_quota(
                get_store(), str(args.get("intent_id", "")))
            rows = projection.pop("reservations")
            page = rows[after:after + limit]
            next_cursor = after + len(page)
            return {
                "schema": "ozagia.outcomes.quota_projection.v1",
                **projection, "reservations": page, "cursor": after,
                "next_cursor": next_cursor,
                "more": len(rows) > next_cursor,
            }
        except (OutcomeStoreError, ValueError, TypeError, KeyError) as exc:
            code = getattr(exc, "code", "outcomes.invalid_request")
            return {"ok": False, "code": code, "error": str(exc)}

    def expertise_check(args: dict[str, Any]) -> dict[str, Any]:
        try:
            return check_expertise_readiness(
                get_store(), str(args.get("intent_id", "")),
                str(args.get("work_id", "")), args.get("expertise_ids", []))
        except (OutcomeStoreError, ValueError, TypeError, KeyError) as exc:
            code = getattr(exc, "code", "outcomes.invalid_request")
            return {"ok": False, "code": code, "error": str(exc)}

    def settings_preview_tool(args: dict[str, Any]) -> dict[str, Any]:
        """Prepare a typed local settings change without applying it."""
        try:
            values = args.get("values")
            if not isinstance(values, dict):
                raise OutcomeValidationError("values must be an object")
            result = preview_settings(
                get_store(), str(args["intent_id"]),
                str(args["transaction_id"]), values,
                policy_ref=TRUSTED_SETTINGS_POLICY_REF, actor="mcp")
            return {"ok": True, **result}
        except (OutcomeStoreError, ValueError, TypeError, KeyError) as exc:
            code = getattr(exc, "code", "outcomes.invalid_request")
            return {"ok": False, "code": code, "error": str(exc)}

    def settings_gate_tool(args: dict[str, Any]) -> dict[str, Any]:
        """Request an exact settings approval gate; does not approve it."""
        try:
            result = create_settings_transaction_gate(
                get_store(), str(args["intent_id"]),
                str(args["transaction_id"]), str(args["gate_id"]),
                operation=str(args["operation"]), actor="mcp")
            return {"ok": True, **result}
        except (OutcomeStoreError, ValueError, TypeError, KeyError) as exc:
            code = getattr(exc, "code", "outcomes.invalid_request")
            return {"ok": False, "code": code, "error": str(exc)}

    def settings_apply_tool(args: dict[str, Any]) -> dict[str, Any]:
        """Apply settings only from an independently approved decision."""
        try:
            result = apply_settings(
                get_store(), str(args["intent_id"]),
                str(args["transaction_id"]), str(args["decision_ref"]),
                policy_ref=TRUSTED_SETTINGS_POLICY_REF, actor="mcp")
            return {"ok": True, **result}
        except (OutcomeStoreError, ValueError, TypeError, KeyError) as exc:
            code = getattr(exc, "code", "outcomes.invalid_request")
            return {"ok": False, "code": code, "error": str(exc)}

    def settings_rollback_tool(args: dict[str, Any]) -> dict[str, Any]:
        """Restore the exact preimage only from an approved decision."""
        try:
            result = rollback_settings(
                get_store(), str(args["intent_id"]),
                str(args["transaction_id"]), str(args["decision_ref"]),
                policy_ref=TRUSTED_SETTINGS_POLICY_REF, actor="mcp")
            return {"ok": True, **result}
        except (OutcomeStoreError, ValueError, TypeError, KeyError) as exc:
            code = getattr(exc, "code", "outcomes.invalid_request")
            return {"ok": False, "code": code, "error": str(exc)}

    def work_add(args: dict[str, Any]) -> dict[str, Any]:
        """Add a queued work item through the canonical journal service."""
        try:
            project_args = {}
            if "project_ref" in args:
                project_args["project_ref"] = args["project_ref"]
            result = get_store().add_work(
                str(args["intent_id"]), args["title"],
                kind=args.get("kind", "task"),
                work_id=args.get("work_id"),
                revision_hash=args.get("revision_hash"),
                project_link_id=args.get("project_link_id"),
                context_refs=args.get("context_refs", []),
                depends_on=args.get("depends_on", []),
                actor="mcp", idempotency_key=args["idempotency_key"],
                **project_args)
            return {"ok": True,
                    "schema": "ozagia.outcomes.work_result.v1", **result}
        except (OutcomeStoreError, ValueError, TypeError, KeyError) as exc:
            code = getattr(exc, "code", "outcomes.invalid_request")
            return {"ok": False, "code": code, "error": str(exc)}

    def evidence_record(args: dict[str, Any]) -> dict[str, Any]:
        """Reject caller-asserted evidence; MCP has no trusted verifier here."""
        try:
            del args
            raise OutcomeValidationError(
                "MCP cannot record caller-asserted evidence; use the fixed "
                "effect verifier or an authenticated operator evidence path")
        except (OutcomeStoreError, ValueError, TypeError, KeyError) as exc:
            code = getattr(exc, "code", "outcomes.invalid_request")
            return {"ok": False, "code": code, "error": str(exc)}

    def work_interrupt(args: dict[str, Any]) -> dict[str, Any]:
        """Stop one work item using the canonical interruption service."""
        try:
            result = get_store().interrupt_work(
                str(args["intent_id"]), str(args["work_id"]),
                str(args["cause"]), reason=args["reason"],
                expected_revision_hash=args.get("expected_revision_hash"),
                revocation_ref=args.get("revocation_ref"), actor="mcp",
                idempotency_key=args["idempotency_key"])
            return {"ok": True,
                    "schema": "ozagia.outcomes.work_interruption_result.v1",
                    **result}
        except (OutcomeStoreError, ValueError, TypeError, KeyError) as exc:
            code = getattr(exc, "code", "outcomes.invalid_request")
            return {"ok": False, "code": code, "error": str(exc)}

    def work_cancel_request(args: dict[str, Any]) -> dict[str, Any]:
        """Journal a nonterminal cancellation request; do not terminalize work."""
        try:
            result = get_store().request_work_cancellation(
                str(args["intent_id"]), str(args["work_id"]),
                str(args["attempt_id"]), cause=str(args["cause"]),
                effect_ref=str(args["effect_ref"]), reason=args["reason"],
                expected_revision_hash=args["expected_revision_hash"],
                lease_generation=args["lease_generation"], actor="mcp",
                idempotency_key=args["idempotency_key"])
            return {"ok": True,
                    "schema": "ozagia.outcomes.cancellation_request_result.v1",
                    **result}
        except (OutcomeStoreError, ValueError, TypeError, KeyError) as exc:
            code = getattr(exc, "code", "outcomes.invalid_request")
            return {"ok": False, "code": code, "error": str(exc)}

    def work_cancel_finalize(args: dict[str, Any]) -> dict[str, Any]:
        """Finalize a request from its reconciled canonical effect receipt."""
        try:
            result = get_store().finalize_work_cancellation(
                str(args["intent_id"]), str(args["request_ref"]), actor="mcp")
            return {"ok": True,
                    "schema": "ozagia.outcomes.cancellation_finalization_result.v1",
                    **result}
        except (OutcomeStoreError, ValueError, TypeError, KeyError) as exc:
            code = getattr(exc, "code", "outcomes.invalid_request")
            return {"ok": False, "code": code, "error": str(exc)}

    def work_retry(args: dict[str, Any]) -> dict[str, Any]:
        """Requeue one failed current-revision item through the journal."""
        try:
            result = get_store().retry_work(
                str(args["intent_id"]), str(args["work_id"]),
                reason=args.get("reason", "retry requested"), actor="mcp",
                idempotency_key=args["idempotency_key"])
            return {"ok": True,
                    "schema": "ozagia.outcomes.work_result.v1", **result}
        except (OutcomeStoreError, ValueError, TypeError, KeyError) as exc:
            code = getattr(exc, "code", "outcomes.invalid_request")
            return {"ok": False, "code": code, "error": str(exc)}

    def workflow_set(args: dict[str, Any]) -> dict[str, Any]:
        """Persist the complete typed graph for the current intent revision."""
        try:
            current = get_store()
            intent_id = str(args["intent_id"])
            nodes = args["nodes"]
            edges = args["edges"]
            if not isinstance(nodes, dict):
                raise ValueError("nodes must be an object")
            if len(nodes) > MAX_WORKFLOW_NODES:
                raise ValueError(
                    f"nodes must contain at most {MAX_WORKFLOW_NODES} entries")
            if not isinstance(edges, list):
                raise ValueError("edges must be an array")
            if len(edges) > MAX_WORKFLOW_EDGES:
                raise ValueError(
                    f"edges must contain at most {MAX_WORKFLOW_EDGES} entries")
            result = current.set_workflow_graph(
                intent_id, nodes, edges, actor="mcp",
                idempotency_key=args["idempotency_key"],
                revision_hash=args.get("revision_hash"))
            return {"ok": True,
                    "schema": "ozagia.outcomes.workflow_graph.v1", **result}
        except (OutcomeStoreError, ValueError, TypeError, KeyError) as exc:
            code = getattr(exc, "code", "outcomes.invalid_request")
            return {"ok": False, "code": code, "error": str(exc)}

    def attempt_queue(args: dict[str, Any]) -> dict[str, Any]:
        try:
            current = get_store()
            result = current.queue_attempt(
                str(args["intent_id"]), str(args["work_id"]),
                attempt_id=args.get("attempt_id"),
                worker_ref=args.get("worker_ref"),
                assignment_ref=args.get("assignment_ref"),
                baseline_ref=args.get("baseline_ref"),
                lease_generation=args.get("lease_generation", 1),
                lease_ref=args.get("lease_ref"), actor="mcp",
                expected_revision_hash=args.get("expected_revision_hash"),
                idempotency_key=args["idempotency_key"])
            return {"ok": True,
                    "schema": "ozagia.outcomes.attempt_result.v1", **result}
        except (OutcomeStoreError, ValueError, TypeError, KeyError) as exc:
            code = getattr(exc, "code", "outcomes.invalid_request")
            return {"ok": False, "code": code, "error": str(exc)}

    def attempt_start(args: dict[str, Any]) -> dict[str, Any]:
        try:
            current = get_store()
            intent_id = str(args["intent_id"])
            result = current.start_attempt(
                intent_id, str(args["work_id"]),
                attempt_id=args.get("attempt_id"),
                worker_ref=args.get("worker_ref"),
                lease_generation=args.get("lease_generation"),
                lease_ref=args.get("lease_ref"),
                quota_reservation_id=args.get("quota_reservation_id"),
                revision_hash=args.get("revision_hash"),
                actor="mcp",
                idempotency_key=args["idempotency_key"])
            return {"ok": True,
                    "schema": "ozagia.outcomes.attempt_result.v1", **result}
        except (OutcomeStoreError, ValueError, TypeError, KeyError) as exc:
            code = getattr(exc, "code", "outcomes.invalid_request")
            return {"ok": False, "code": code, "error": str(exc)}

    def attempt_finish(args: dict[str, Any]) -> dict[str, Any]:
        try:
            current = get_store()
            intent_id = str(args["intent_id"])
            attempt_id = str(args["attempt_id"])
            outcome = str(args["outcome"])
            if outcome not in outcome_records.ATTEMPT_OUTCOMES:
                raise OutcomeValidationError("unsupported attempt outcome")
            detail = args["detail"]
            refs = outcome_records.ref_list(
                args.get("evidence_refs", []), "evidence_refs",
                limit=outcome_records.MAX_EVIDENCE_REFS)
            result = current.finish_attempt(
                intent_id, attempt_id, outcome, detail=detail,
                evidence_refs=refs,
                lease_generation=args.get("lease_generation"),
                require_current_evidence=(outcome == "succeeded"),
                actor="mcp", idempotency_key=args["idempotency_key"])
            return {"ok": True,
                    "schema": "ozagia.outcomes.attempt_result.v1", **result}
        except (OutcomeStoreError, ValueError, TypeError, KeyError) as exc:
            code = getattr(exc, "code", "outcomes.invalid_request")
            return {"ok": False, "code": code, "error": str(exc)}

    def validate_python_effect(args: dict[str, Any]) -> dict[str, Any]:
        """Run Ozagia's fixed, bounded checks on one journaled effect."""
        try:
            current = get_store()
            result = _validate_python_effect(
                current, args["intent_id"], args["effect_key"],
                idempotency_key=args["idempotency_key"], actor="mcp")
            return {
                "ok": True,
                "schema": "ozagia.outcomes.validation_result.v1",
                **result.to_dict(),
            }
        except (OutcomeStoreError, ValueError, TypeError, KeyError) as exc:
            code = getattr(exc, "code", "outcomes.invalid_request")
            return {"ok": False, "code": code, "error": str(exc)}

    def branch_gate(args: dict[str, Any]) -> dict[str, Any]:
        try:
            current = get_store()
            intent_id = str(args["intent_id"])
            branch_id = str(args["branch_id"])
            outcome = str(args["outcome"])
            gate_id = str(args["gate_id"])
            state = current.materialize()
            intent = state.intent(intent_id)
            if state.workflow_revision_hash.get(intent_id) != intent.revision_hash:
                raise OutcomeValidationError(
                    "the current intent revision has no persisted workflow graph")
            branch = state.work.get(branch_id)
            if (branch is None or branch.intent_id != intent_id
                    or branch.revision_hash != intent.revision_hash):
                raise OutcomeNotFoundError(
                    f"current-revision branch {branch_id!r} does not exist")
            if (branch.workflow_node is None
                    or branch.workflow_node.get("node_type") != "branch"):
                raise OutcomeValidationError("work item is not a branch node")
            selected_branch_children(branch.workflow_node, outcome)
            digest = workflow_branch_action_digest(
                intent_id, intent.revision_hash, branch_id, outcome)
            result = current.record_gate(
                intent_id, gate_id, required=True,
                revision_hash=intent.revision_hash, action_digest=digest,
                target=branch_id,
                detail=f"Approve workflow branch outcome {branch_id} -> {outcome}",
                actor="mcp",
                idempotency_key=args["idempotency_key"])
            return {"ok": True,
                    "schema": "ozagia.outcomes.workflow_branch_gate_result.v1",
                    "intent_id": intent_id, "branch_id": branch_id,
                    "outcome": outcome, "gate_id": gate_id,
                    "revision_hash": intent.revision_hash,
                    "action_digest": digest, "target": branch_id,
                    "required": True, **result}
        except (OutcomeStoreError, ValueError, TypeError, KeyError) as exc:
            code = getattr(exc, "code", "outcomes.invalid_request")
            return {"ok": False, "code": code, "error": str(exc)}

    def branch_select(args: dict[str, Any]) -> dict[str, Any]:
        try:
            result = get_store().select_workflow_branch(
                str(args["intent_id"]), str(args["branch_id"]),
                str(args["outcome"]), decision_ref=str(args["decision_ref"]),
                actor="mcp",
                idempotency_key=args["idempotency_key"])
            return {"ok": True,
                    "schema": "ozagia.outcomes.workflow_branch_selection_result.v1",
                    **result}
        except (OutcomeStoreError, ValueError, TypeError, KeyError) as exc:
            code = getattr(exc, "code", "outcomes.invalid_request")
            return {"ok": False, "code": code, "error": str(exc)}

    def consultation_gate(args: dict[str, Any]) -> dict[str, Any]:
        try:
            result = create_consultation_gate(
                get_store(), str(args["intent_id"]), str(args["work_id"]),
                str(args["outcome"]), str(args["gate_id"]), actor="mcp",
                idempotency_key=args["idempotency_key"])
            return {"ok": True,
                    "schema": "ozagia.outcomes.consultation_gate_result.v1",
                    **result}
        except (OutcomeStoreError, ValueError, TypeError, KeyError) as exc:
            code = getattr(exc, "code", "outcomes.invalid_request")
            return {"ok": False, "code": code, "error": str(exc)}

    def consultation_status(args: dict[str, Any]) -> dict[str, Any]:
        try:
            current = get_store()
            projection = ManualOutcomesAdapter(current).consultation_status(
                str(args["intent_id"]), str(args["work_id"]),
                revision_hash=args.get("revision_hash"),
                policy=args.get("policy_snapshot"),
            )
            return {"ok": True, **projection}
        except (OutcomeStoreError, ValueError, TypeError, KeyError) as exc:
            code = getattr(exc, "code", "outcomes.invalid_request")
            return {"ok": False, "code": code, "error": str(exc)}

    def consultation_resolve(args: dict[str, Any]) -> dict[str, Any]:
        try:
            result = resolve_consultation(
                get_store(), str(args["intent_id"]), str(args["work_id"]),
                str(args["outcome"]), gate_id=str(args["gate_id"]),
                decision_ref=str(args["decision_ref"]), actor="mcp",
                idempotency_key=args["idempotency_key"])
            return {"ok": True,
                    "schema": "ozagia.outcomes.consultation_resolution_result.v1",
                    **result}
        except (OutcomeStoreError, ValueError, TypeError, KeyError) as exc:
            code = getattr(exc, "code", "outcomes.invalid_request")
            return {"ok": False, "code": code, "error": str(exc)}

    tools: list[tuple[dict[str, Any], Any]] = [
        ({
            "name": "outcomes_list",
            "description": (
                "Read a bounded list of active and terminal Ozagia outcomes "
                "from the canonical journal. The returned view is "
                "ozagia.outcomes.view.v1; listed operations are proposals, "
                "not authorization decisions."),
            "inputSchema": _schema({
                "limit": {"type": "integer", "default": DEFAULT_ACTIVE,
                          "description": f"Maximum rows (1..{MAX_ACTIVE})."},
            }),
        }, list_intents),
        ({
            "name": "outcomes_show",
            "description": (
                "Read one Ozagia intent from the canonical outcomes journal. "
                "Returns status, current work/attempt, blocker, evidence, "
                "available operation proposals and bounded event references. "
                "Available operations are structural only; authorization is "
                "checked by the service when an operation is requested."),
            "inputSchema": _schema({
                "intent_id": {"type": "string"},
                "events_limit": {
                    "type": "integer", "default": DEFAULT_EVENTS,
                    "description": f"Recent event bound (1..{MAX_EVENTS}).",
                },
            }, ["intent_id"]),
        }, show_intent),
        ({
            "name": "outcomes_events",
            "description": (
                "Read a bounded page of raw canonical journal events for one "
                "intent after a sequence cursor. This tool never appends or "
                "changes outcome state."),
            "inputSchema": _schema({
                "intent_id": {"type": "string"},
                "after": {"type": "integer", "default": 0,
                          "description": "Exclusive sequence cursor."},
                "limit": {"type": "integer", "default": DEFAULT_FOLLOW,
                          "description": f"Page size (1..{MAX_FOLLOW})."},
            }, ["intent_id"]),
        }, intent_events),
        ({
            "name": "outcomes_return_to_work",
            "description": (
                "Read a bounded return-to-work summary from canonical outcome "
                "history. Use next_cursor to continue. This projection never "
                "appends or changes workflow state."),
            "inputSchema": _schema({
                "intent_id": {"type": "string"},
                "after_seq": {"type": "integer", "default": 0,
                              "description": "Exclusive journal cursor."},
                "limit": {"type": "integer", "default": DEFAULT_RETURN_LIMIT,
                          "description": f"Page size (1..{MAX_FOLLOW})."},
            }, ["intent_id"]),
        }, return_to_work),
        ({
            "name": "outcomes_forecasts",
            "description": (
                "Read replay-validated forecast snapshots saved in the "
                "canonical outcomes journal. Results are bounded and use an "
                "exclusive forecast-event sequence cursor. This reports saved "
                "forecast artifacts; it does not run a model or claim empirical "
                "forecast quality."),
            "inputSchema": _schema({
                "intent_id": {"type": "string"},
                "after_seq": {"type": "integer", "default": 0,
                              "description": "Exclusive journal sequence cursor."},
                "limit": {"type": "integer", "default": DEFAULT_FORECAST_LIMIT,
                          "description": f"Page size (1..{MAX_FORECAST_LIMIT})."},
            }, ["intent_id"]),
        }, forecasts),
        ({
            "name": "outcomes_quota",
            "description": (
                "Read replay-validated quota reservations and local window "
                "commitments. This tool never accepts or invents meter "
                "readings and never admits, settles, or releases work."),
            "inputSchema": _schema({
                "intent_id": {"type": "string"},
                "after": {"type": "integer", "minimum": 0, "default": 0},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100,
                          "default": 20},
            }, ["intent_id"]),
        }, quota_projection),
        ({
            "name": "outcomes_settings_preview",
            "description": (
                "Validate and preview typed repository settings. Raw values "
                "are retained only in the protected local transaction artifact; "
                "the canonical journal stores hashes and references. This "
                "does not apply settings or authorize the change."),
            "inputSchema": _schema({
                "intent_id": {"type": "string"},
                "transaction_id": {"type": "string"},
                "values": {"type": "object", "minProperties": 1},
            }, ["intent_id", "transaction_id", "values"]),
        }, settings_preview_tool),
        ({
            "name": "outcomes_settings_gate",
            "description": (
                "Create a required settings apply or rollback gate. Approval "
                "must be recorded separately through the local operator path; "
                "this tool cannot approve the gate."),
            "inputSchema": _schema({
                "intent_id": {"type": "string"},
                "transaction_id": {"type": "string"},
                "gate_id": {"type": "string"},
                "operation": {"type": "string", "enum": ["apply", "rollback"]},
            }, ["intent_id", "transaction_id", "gate_id", "operation"]),
        }, settings_gate_tool),
        ({
            "name": "outcomes_settings_apply",
            "description": (
                "Apply a previewed settings transaction only with its exact "
                "separately recorded approved decision. MCP cannot record "
                "that approval."),
            "inputSchema": _schema({
                "intent_id": {"type": "string"},
                "transaction_id": {"type": "string"},
                "decision_ref": {"type": "string"},
            }, ["intent_id", "transaction_id", "decision_ref"]),
        }, settings_apply_tool),
        ({
            "name": "outcomes_settings_rollback",
            "description": (
                "Restore the protected settings preimage only with its exact "
                "separately recorded approved rollback decision. MCP cannot "
                "record that approval."),
            "inputSchema": _schema({
                "intent_id": {"type": "string"},
                "transaction_id": {"type": "string"},
                "decision_ref": {"type": "string"},
            }, ["intent_id", "transaction_id", "decision_ref"]),
        }, settings_rollback_tool),
        ({
            "name": "outcomes_expertise_check",
            "description": (
                "Read expertise dependency readiness for one work item. "
                "Reports missing/inactive/out-of-scope entries or cycles and "
                "the exact active closure that attempt start will pin. This "
                "projection never activates expertise or changes workflow state."),
            "inputSchema": _schema({
                "intent_id": {"type": "string"},
                "work_id": {"type": "string"},
                "expertise_ids": {
                    "type": "array", "minItems": 1,
                    "items": {"type": "string"},
                },
            }, ["intent_id", "work_id", "expertise_ids"]),
        }, expertise_check),
        ({
            "name": "outcomes_evidence_record",
            "description": (
                "Unavailable for caller-asserted claims. MCP cannot establish "
                "evidence provenance; use outcomes_validate_python_effect for "
                "the fixed verifier or an authenticated operator evidence path."),
            "inputSchema": _schema({
                "intent_id": {"type": "string"},
                "revision_hash": {"type": "string"},
                "source": {"type": "string"},
                "evidence_id": {"type": "string"},
                "artifact_digest": {"type": "string"},
                "method": {"type": "string"},
                "coverage": {"type": "string"},
                "freshness": {"type": "string",
                              "enum": sorted(outcome_records.EVIDENCE_FRESHNESS)},
                "refs": {"type": "array",
                         "items": {"type": "string"}},
                "detail": {"type": "string"},
                "idempotency_key": {"type": "string"},
            }, ["intent_id", "revision_hash", "source", "freshness",
                "idempotency_key"]),
        }, evidence_record),
        ({
            "name": "outcomes_work_add",
            "description": (
                "Add one queued work item to the current intent revision in "
                "the canonical journal. This structural operation does not "
                "approve a gate, start work, or perform an external effect."),
            "inputSchema": _schema({
                "intent_id": {"type": "string"},
                "title": {"type": "string"},
                "kind": {"type": "string", "default": "task"},
                "work_id": {"type": "string"},
                "revision_hash": {"type": "string",
                                  "description": "Optional current-revision precondition."},
                "project_ref": {"type": "string",
                                "description": "Optional explicit project ID when the work belongs to a linked project other than the intent's inherited project."},
                "project_link_id": {"type": "string",
                                    "description": "Select the exact active project link when multiple links match."},
                "context_refs": {"type": "array",
                                 "items": {"type": "string"}},
                "depends_on": {"type": "array",
                               "items": {"type": "string"}},
                "idempotency_key": {"type": "string"},
            }, ["intent_id", "title", "idempotency_key"]),
        }, work_add),
        ({
            "name": "outcomes_work_interrupt",
            "description": (
                "Record an operator stop, timeout, or project-scope "
                "revocation for one active work item. Active attempts are "
                "terminalized atomically in the canonical journal. This "
                "records lifecycle state; it does not signal a remote worker."),
            "inputSchema": _schema({
                "intent_id": {"type": "string"},
                "work_id": {"type": "string"},
                "cause": {"type": "string",
                          "enum": sorted(outcome_records.WORK_INTERRUPTION_CAUSES)},
                "reason": {"type": "string"},
                "expected_revision_hash": {
                    "type": "string",
                    "description": "Optional current-revision precondition."},
                "revocation_ref": {"type": "string"},
                "idempotency_key": {"type": "string"},
            }, ["intent_id", "work_id", "cause", "reason",
                "idempotency_key"]),
        }, work_interrupt),
        ({
            "name": "outcomes_work_cancel_request",
            "description": (
                "Journal a nonterminal request to cancel one active effect. "
                "The request is pinned to the exact unresolved effect; it "
                "does not terminalize work or claim cancellation succeeded."),
            "inputSchema": _schema({
                "intent_id": {"type": "string"},
                "work_id": {"type": "string"},
                "attempt_id": {"type": "string"},
                "effect_ref": {"type": "string"},
                "cause": {"type": "string",
                          "enum": sorted(outcome_records.WORK_INTERRUPTION_CAUSES)},
                "reason": {"type": "string"},
                "expected_revision_hash": {"type": "string"},
                "lease_generation": {"type": "integer", "minimum": 1},
                "idempotency_key": {"type": "string"},
            }, ["intent_id", "work_id", "attempt_id", "effect_ref", "cause",
                "reason", "expected_revision_hash", "lease_generation",
                "idempotency_key"]),
        }, work_cancel_request),
        ({
            "name": "outcomes_work_cancel_finalize",
            "description": (
                "Finalize a cancellation request only after canonical effect "
                "receipt reconciliation establishes cancel-wins or commit-wins."),
            "inputSchema": _schema({
                "intent_id": {"type": "string"},
                "request_ref": {"type": "string"},
            }, ["intent_id", "request_ref"]),
        }, work_cancel_finalize),
        ({
            "name": "outcomes_work_retry",
            "description": (
                "Requeue one failed work item on the current intent revision, "
                "preserving its attempt history. This does not start work, "
                "approve a gate, or perform an external effect."),
            "inputSchema": _schema({
                "intent_id": {"type": "string"},
                "work_id": {"type": "string"},
                "reason": {"type": "string", "default": "retry requested"},
                "idempotency_key": {"type": "string"},
            }, ["intent_id", "work_id", "idempotency_key"]),
        }, work_retry),
        ({
            "name": "outcomes_workflow_set",
            "description": (
                "Validate and persist the complete typed work graph for the "
                "current intent revision. This records graph structure only; "
                "it does not approve a branch, select a route or start work."),
            "inputSchema": _schema({
                "intent_id": {"type": "string"},
                "revision_hash": {"type": "string",
                                 "description": "Optional current-revision precondition."},
                "nodes": {
                    "type": "object",
                    "maxProperties": MAX_WORKFLOW_NODES,
                    "additionalProperties": {
                        "type": "object",
                        "properties": {
                            "schema": {"type": "string"},
                            "node_type": {"type": "string"},
                            "branch_group": {"type": "string"},
                            "branch_outcomes": {
                                "type": "array",
                                "items": {"type": "string"}},
                            "children_by_outcome": {"type": "object"},
                            "join_policy": {"type": "string"},
                            "consultation_policy_ref": {"type": "string"},
                            "verification_profile_ref": {"type": "string"},
                        },
                        "required": ["schema", "node_type"],
                        "additionalProperties": False,
                    },
                },
                "edges": {
                    "type": "array", "maxItems": MAX_WORKFLOW_EDGES,
                    "items": {
                        "type": "object",
                        "properties": {
                            "schema": {"type": "string"},
                            "parent_id": {"type": "string"},
                            "child_id": {"type": "string"},
                            "edge_type": {"type": "string"},
                            "branch_outcome": {"type": "string"},
                        },
                        "required": ["schema", "parent_id", "child_id",
                                     "edge_type"],
                        "additionalProperties": False,
                    },
                },
                "idempotency_key": {"type": "string"},
            }, ["intent_id", "nodes", "edges", "idempotency_key"]),
        }, workflow_set),
        ({
            "name": "outcomes_attempt_queue",
            "description": (
                "Reserve one currently claimable work item as a queued "
                "attempt. Readiness, revision, prerequisite and duplicate "
                "claim checks run in the canonical journal; this does not "
                "start work or approve gates."),
            "inputSchema": _schema({
                "intent_id": {"type": "string"},
                "work_id": {"type": "string"},
                "attempt_id": {"type": "string"},
                "worker_ref": {"type": "string"},
                "assignment_ref": {"type": "string"},
                "baseline_ref": {"type": "string"},
                "lease_generation": {"type": "integer", "minimum": 1,
                                      "default": 1},
                "lease_ref": {"type": "string"},
                "expected_revision_hash": {"type": "string"},
                "idempotency_key": {"type": "string"},
            }, ["intent_id", "work_id", "idempotency_key"]),
        }, attempt_queue),
        ({
            "name": "outcomes_attempt_start",
            "description": (
                "Start one ready work item through the canonical attempt "
                "lifecycle. Readiness, revision, unresolved effects and lease "
                "rules are checked by the store. This cannot approve gates."),
            "inputSchema": _schema({
                "intent_id": {"type": "string"},
                "work_id": {"type": "string"},
                "attempt_id": {"type": "string"},
                "worker_ref": {"type": "string"},
                "lease_generation": {"type": "integer", "minimum": 1},
                "lease_ref": {"type": "string"},
                "quota_reservation_id": {
                    "type": "string",
                    "description": "Reservation created by canonical quota admission; required when an active hard window applies."},
                "revision_hash": {"type": "string"},
                "idempotency_key": {"type": "string"},
            }, ["intent_id", "work_id", "idempotency_key"]),
        }, attempt_start),
        ({
            "name": "outcomes_attempt_finish",
            "description": (
                "Finish one running attempt. A succeeded outcome requires at "
                "least one same-intent, current-revision evidence record; this "
                "tool cannot create evidence or approvals. Other terminal "
                "outcomes may include optional evidence refs."),
            "inputSchema": _schema({
                "intent_id": {"type": "string"},
                "attempt_id": {"type": "string"},
                "outcome": {"type": "string",
                            "enum": list(outcome_records.ATTEMPT_OUTCOMES)},
                "detail": {"type": "string"},
                "evidence_refs": {
                    "type": "array", "maxItems": outcome_records.MAX_EVIDENCE_REFS,
                    "items": {"type": "string"}},
                "lease_generation": {"type": "integer", "minimum": 1},
                "idempotency_key": {"type": "string"},
            }, ["intent_id", "attempt_id", "outcome", "detail",
                "idempotency_key"]),
        }, attempt_finish),
        ({
            "name": "outcomes_validate_python_effect",
            "description": (
                "Run Ozagia's fixed diff and Python syntax checks against one "
                "applied current-revision Python effect, then record the "
                "validator-generated evidence in the canonical evidence and "
                "outcomes journals. This tool accepts no command or evidence "
                "payload from the caller and does not execute project tests."),
            "inputSchema": _schema({
                "intent_id": {"type": "string"},
                "effect_key": {"type": "string"},
                "idempotency_key": {"type": "string"},
            }, ["intent_id", "effect_key", "idempotency_key"]),
        }, validate_python_effect),
        ({
            "name": "outcomes_branch_gate",
            "description": ("Create the exact current-revision approval gate for a declared branch outcome. A trusted operator must record the decision through the manual/CLI path."),
            "inputSchema": _schema({
                "intent_id": {"type": "string"}, "branch_id": {"type": "string"},
                "outcome": {"type": "string"}, "gate_id": {"type": "string"},
                "idempotency_key": {"type": "string"},
            }, ["intent_id", "branch_id", "outcome", "gate_id", "idempotency_key"]),
        }, branch_gate),
        ({
            "name": "outcomes_branch_select",
            "description": ("Select a declared branch route using an independently recorded operator decision. The canonical service verifies the decision and derives selected/skipped work."),
            "inputSchema": _schema({
                "intent_id": {"type": "string"}, "branch_id": {"type": "string"},
                "outcome": {"type": "string"}, "decision_ref": {"type": "string"},
                "idempotency_key": {"type": "string"},
            }, ["intent_id", "branch_id", "outcome", "decision_ref", "idempotency_key"]),
        }, branch_select),
        ({
            "name": "outcomes_consultation_gate",
            "description": ("Request a required gate for a threshold-ready consultation outcome. This tool cannot approve it; use an authorized operator decision path."),
            "inputSchema": _schema({
                "intent_id": {"type": "string"}, "work_id": {"type": "string"},
                "outcome": {"type": "string"}, "gate_id": {"type": "string"},
                "idempotency_key": {"type": "string"},
            }, ["intent_id", "work_id", "outcome", "gate_id", "idempotency_key"]),
        }, consultation_gate),
        ({
            "name": "outcomes_consultation_status",
            "description": ("Read pending, proposed or resolved consultation state from the canonical journal. Supply the validated policy snapshot only before the first response. This tool never writes workflow state."),
            "inputSchema": _schema({
                "intent_id": {"type": "string"},
                "work_id": {"type": "string"},
                "revision_hash": {"type": "string"},
                "policy_snapshot": {
                    "type": "object",
                    "properties": {
                        "schema": {"type": "string"},
                        "policy_ref": {"type": "string"},
                        "required_responses": {"type": "integer"},
                        "outcomes": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                    },
                    "required": ["schema", "policy_ref",
                                 "required_responses", "outcomes"],
                    "additionalProperties": False,
                },
            }, ["intent_id", "work_id"]),
        }, consultation_status),
        ({
            "name": "outcomes_consultation_resolve",
            "description": ("Complete consultation work from its exact required gate and separately recorded approved decision. This tool cannot record approval."),
            "inputSchema": _schema({
                "intent_id": {"type": "string"}, "work_id": {"type": "string"},
                "outcome": {"type": "string"}, "gate_id": {"type": "string"},
                "decision_ref": {"type": "string"},
                "idempotency_key": {"type": "string"},
            }, ["intent_id", "work_id", "outcome", "gate_id", "decision_ref",
                "idempotency_key"]),
        }, consultation_resolve),
    ]
    return tools
