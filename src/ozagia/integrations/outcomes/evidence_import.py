"""Import provenance about a pinned Dev Manager attempt.

This is descriptive external context. It is deliberately not an Ozagia
validation record, approval, or gate result.
"""

from __future__ import annotations

from collections.abc import Mapping
import hashlib
import json
import re
from typing import Any

from .dev_manager import (
    BindingError,
    DevManagerWorkPin,
    validate_binding,
)
from .host_client import HostBindingHttpResolver

PIN_EVENT = "dev_manager.work_pinned"
PIN_SCHEMA = "ozagia.outcomes.dev_manager_work_pin.v1"
IMPORT_EVENT = "dev_manager.evidence_imported"
IMPORT_SCHEMA = "ozagia.outcomes.dev_manager_evidence_import.v1"
_HASH_RE = re.compile(r"^[0-9a-f]{64}$")


def _json_digest(value: Mapping[str, Any]) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"),
                     ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _mapping(value: Any, name: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise BindingError(f"host {name} response is invalid")
    return value


def _pin_from_journal(store: Any, pin: DevManagerWorkPin
                      ) -> tuple[dict[str, Any], str, str]:
    if not isinstance(pin, DevManagerWorkPin):
        raise BindingError("a validated Dev Manager work pin is required")
    inspected = store.inspect(pin.intent_id, events_limit=500)
    if not isinstance(inspected, Mapping) or inspected.get("events_truncated") is not False:
        raise BindingError("durable work pin history is unavailable")
    intent = _mapping(inspected.get("intent"), "local intent")
    if intent.get("revision_hash") != pin.revision_hash:
        raise BindingError("the local intent revision changed after pinning")
    matching: list[Mapping[str, Any]] = []
    for raw in inspected.get("events", ()):
        if not isinstance(raw, Mapping):
            continue
        payload = raw.get("payload")
        if not isinstance(payload, Mapping) or payload.get("kind") != PIN_EVENT:
            continue
        data = payload.get("data")
        candidate = data.get("pin") if isinstance(data, Mapping) else None
        if (isinstance(candidate, Mapping)
                and candidate.get("intent_id") == pin.intent_id
                and candidate.get("work_id") == pin.work_id):
            matching.append(raw)
    if not matching:
        raise BindingError("the supplied work pin is not in the durable journal")
    latest = matching[-1]
    payload = _mapping(latest.get("payload"), "journal pin")
    data = _mapping(payload.get("data"), "journal pin")
    if data.get("schema") != PIN_SCHEMA:
        raise BindingError("the latest durable work pin schema is unsupported")
    recorded = _mapping(data.get("pin"), "journal pin")
    pin_record_ref = latest.get("record_id")
    expected = pin.as_expected()
    expected.pop("pin_ref", None)
    if (latest.get("actor") != "dev_manager_adapter"
            or not isinstance(pin.pin_ref, str)
            or pin.pin_ref != pin_record_ref
            or dict(recorded) != expected):
        raise BindingError("the supplied work pin does not match the durable journal")
    trusted_key = getattr(store, "host_binding_verification_key", None)
    if not isinstance(trusted_key, bytes) or len(trusted_key) != 32:
        raise BindingError("the trusted host verification key is unavailable")
    key_id = hashlib.sha256(trusted_key).hexdigest()
    if data.get("verification_key_id") != key_id:
        raise BindingError("the durable work pin uses another host verification key")
    if not isinstance(pin_record_ref, str) or not pin_record_ref:
        raise BindingError("the durable work pin reference is invalid")
    local_attempt = next((item for item in inspected.get("attempts", ())
                          if isinstance(item, Mapping)
                          and item.get("attempt_id") == pin.attempt_id), None)
    if (not isinstance(local_attempt, Mapping)
            or local_attempt.get("work_id") != pin.work_id
            or local_attempt.get("revision_hash") != pin.revision_hash
            or local_attempt.get("baseline_ref") != pin_record_ref):
        raise BindingError("the selected local attempt did not consume this durable pin")
    return dict(recorded), pin_record_ref, key_id


def _current_binding(store: Any, resolver: Any, pin: DevManagerWorkPin
                     ) -> tuple[dict[str, Any], str]:
    if (not isinstance(resolver, HostBindingHttpResolver)
            or resolver.task_id != pin.task_id
            or resolver.attempt_id != pin.attempt_id):
        raise BindingError("a signed host binding resolver is required")
    trusted_key = getattr(store, "host_binding_verification_key", None)
    if (not isinstance(trusted_key, bytes) or len(trusted_key) != 32
            or resolver.verification_key != trusted_key):
        raise BindingError("host resolver does not use the trusted verification key")
    try:
        snapshot, envelope = resolver.resolve_verified(pin.intent_id)
        if (not isinstance(snapshot, Mapping)
                or not isinstance(envelope, Mapping)
                or envelope.get("intent_id") != pin.intent_id
                or envelope.get("binding") != snapshot):
            raise BindingError("verified host envelope is inconsistent")
        current = validate_binding(
            snapshot, current_revision_hash=pin.revision_hash,
            current_repository_revision=pin.repository_revision,
            expected_attempt_id=pin.attempt_id,
            expected_task_id=pin.task_id,
            expected_component_id=pin.component_id,
            required_operation="outcomes.apply")
    except Exception:
        raise BindingError("current signed host binding is unavailable or mismatched") from None
    for key in ("work_id", "project_id", "repository_id", "workspace_id"):
        if current.get(key) != getattr(pin, key):
            raise BindingError("current signed host binding no longer matches the pin")
    return current, _json_digest(envelope)


def _attempt_context(value: Any, pin: DevManagerWorkPin) -> dict[str, Any]:
    attempt = _mapping(value, "attempt")
    if (attempt.get("id") != pin.attempt_id
            or str(attempt.get("task_id")) != pin.task_id):
        raise BindingError("host attempt identity does not match the pin")
    result = _mapping(attempt.get("result"), "attempt")
    if (result.get("workspace_id") != pin.workspace_id
            # The execution API exposes a repository checkout path here;
            # repository_id is the host registry's canonical identifier and
            # is already bound by the fresh signed snapshot above.
            or not isinstance(result.get("repository"), str)
            or not result.get("repository")
            or result.get("commit") != pin.repository_revision):
        raise BindingError("host attempt workspace does not match the pin")
    review_evidence = _mapping(result.get("review_evidence"), "review evidence")
    finalization = _mapping(result.get("finalization"), "finalization")
    diff = review_evidence.get("diff_sha256")
    head = review_evidence.get("head_sha256")
    base = review_evidence.get("base_commit")
    finalized = finalization.get("finalized_at_ms")
    status = attempt.get("status")
    if (not isinstance(status, str) or len(status) > 64
            or not isinstance(diff, str) or not _HASH_RE.fullmatch(diff)
            or not isinstance(head, str) or not _HASH_RE.fullmatch(head)
            or base != pin.repository_revision
            or finalization.get("state") != "passed"
            or isinstance(finalized, bool) or not isinstance(finalized, int)):
        raise BindingError("host attempt has no finalized binding for the pin")
    return {
        "attempt_id": pin.attempt_id,
        "task_id": pin.task_id,
        "status": status,
        "workspace_id": pin.workspace_id,
        "repository_id": pin.repository_id,
        "repository_revision": pin.repository_revision,
        "diff_sha256": diff,
        "head_sha256": head,
        "finalization_state": "passed",
        "finalized_at_ms": finalized,
    }


def _validation_context(value: Any, attempt: Mapping[str, Any]) -> dict[str, Any]:
    record = _mapping(value, "recipe validation")
    if (record.get("diff_sha256") != attempt["diff_sha256"]
            or record.get("head_sha256") != attempt["head_sha256"]):
        raise BindingError("host recipe validation is bound to another attempt state")
    state = record.get("state")
    if state not in {"running", "interrupted", "passed", "failed",
                     "workspace_changed"}:
        raise BindingError("host recipe validation state is unsupported")
    results = record.get("results")
    if not isinstance(results, list):
        raise BindingError("host recipe validation results are invalid")
    statuses: dict[str, int] = {}
    for item in results:
        item = _mapping(item, "recipe result")
        status = item.get("status")
        if status not in {"passed", "failed", "timed_out", "error", "not_run"}:
            raise BindingError("host recipe validation results are invalid")
        statuses[status] = statuses.get(status, 0) + 1
    return {
        "state": state,
        "started_at": record.get("started_at"),
        "finished_at": record.get("finished_at"),
        "diff_sha256": attempt["diff_sha256"],
        "head_sha256": attempt["head_sha256"],
        "result_count": len(results),
        "result_status_counts": statuses,
    }


def _review_context(value: Any, attempt: Mapping[str, Any]) -> dict[str, Any]:
    review = _mapping(value, "review")
    if review.get("attempt_status") != attempt["status"]:
        raise BindingError("host review status does not match the attempt")
    binding = _mapping(review.get("binding"), "review binding")
    for key in ("diff_sha256", "head_sha256", "base_commit", "finalized_at_ms"):
        expected = (attempt["repository_revision"] if key == "base_commit"
                    else attempt[key])
        if binding.get(key) != expected:
            raise BindingError("host review is bound to another attempt state")
    mechanical = _mapping(review.get("mechanical"), "mechanical review")
    if not isinstance(mechanical.get("can_pass"), bool):
        raise BindingError("host mechanical review state is invalid")
    decision = review.get("decision")
    if decision is not None:
        decision = _mapping(decision, "review decision")
        if (not isinstance(decision.get("id"), str) or not decision.get("id")
                or decision.get("decision") not in {"accept", "reject"}
                or not isinstance(decision.get("stale"), bool)):
            raise BindingError("host review decision is invalid")
        decision_summary = {
            "id": decision.get("id"),
            "decision": decision.get("decision"),
            "stale": decision.get("stale"),
        }
    else:
        decision_summary = None
    latest_verdict = review.get("latest_verdict")
    verdict_summary = None
    if latest_verdict is not None:
        latest_verdict = _mapping(latest_verdict, "review verdict")
        if (not isinstance(latest_verdict.get("id"), str)
                or not latest_verdict.get("id")
                or not isinstance(latest_verdict.get("verdict"), str)
                or not isinstance(latest_verdict.get("stale"), bool)):
            raise BindingError("host review verdict is invalid")
        verdict_summary = {
            "id": latest_verdict.get("id"),
            "verdict": latest_verdict.get("verdict"),
            "stale": latest_verdict.get("stale"),
        }
    binding_summary = {
        "diff_sha256": binding["diff_sha256"],
        "head_sha256": binding["head_sha256"],
        "base_commit": binding["base_commit"],
        "finalized_at_ms": binding["finalized_at_ms"],
    }
    return {
        "attempt_status": review.get("attempt_status"),
        "binding": binding_summary,
        "mechanical_can_pass": mechanical.get("can_pass"),
        "mechanical_finalization_state": mechanical.get("finalization_state"),
        "decision": decision_summary,
        "latest_verdict": verdict_summary,
    }


def import_dev_manager_context(store: Any, pin: DevManagerWorkPin, *,
                               resolver: Any, reader: Any) -> dict[str, Any]:
    """Double-read and journal pinned host context as non-gating provenance.

    This is not an atomic snapshot: the host API does not expose one. Stable
    double reads reduce mixed-state risk; the event explicitly records both
    source hashes and remains descriptive, not validation or verdict evidence.
    """
    if not callable(getattr(reader, "get_attempt", None)) or not callable(
            getattr(reader, "get_validation", None)) or not callable(
            getattr(reader, "get_review", None)):
        raise BindingError("an authenticated Dev Manager evidence client is required")
    recorded_pin, pin_record_ref, verification_key_id = _pin_from_journal(store, pin)
    first_binding, first_envelope_sha256 = _current_binding(store, resolver, pin)

    def read_triplet() -> tuple[dict[str, Any], ...]:
        raw_attempt = reader.get_attempt(pin.attempt_id)
        raw_validation = reader.get_validation(pin.attempt_id)
        raw_review = reader.get_review(pin.attempt_id)
        attempt = _attempt_context(raw_attempt, pin)
        validation = _validation_context(raw_validation, attempt)
        review = _review_context(raw_review, attempt)
        hashes = (_json_digest(_mapping(raw_attempt, "attempt")),
                  _json_digest(_mapping(raw_validation, "recipe validation")),
                  _json_digest(_mapping(raw_review, "review")))
        return attempt, validation, review, {"attempt": hashes[0],
                                            "validation": hashes[1],
                                            "review": hashes[2]}

    first = read_triplet()
    second = read_triplet()
    second_binding, second_envelope_sha256 = _current_binding(store, resolver, pin)
    if first != second:
        raise BindingError("host evidence changed during the read")
    if first_binding != second_binding:
        raise BindingError("host binding changed during the read")
    summary = {
        "schema": IMPORT_SCHEMA,
        "pin": recorded_pin,
        "pin_record_ref": pin_record_ref,
        "attempt": second[0],
        "recipe_validation": second[1],
        "review_context": second[2],
        "source_response_sha256": second[3],
        "host_binding_provenance": {
            "verification_key_id": verification_key_id,
            "before_read_envelope_sha256": first_envelope_sha256,
            "after_read_envelope_sha256": second_envelope_sha256,
        },
        "source": "authenticated_dev_manager_api",
        "consistency": "stable_double_read_non_atomic",
        "gate_eligible": False,
        "notice": "external provenance only; not Ozagia validation or a verdict",
    }
    evidence_digest = _json_digest(summary)
    event_result = store.append_event(
        pin.intent_id, IMPORT_EVENT, summary,
        actor="dev_manager_evidence_importer",
        idempotency_key="devmgr-evidence:" + evidence_digest,
        expected_revision_hash=pin.revision_hash)
    return {"intent_id": pin.intent_id,
            "event_ref": event_result["event_ref"],
            "duplicate": event_result["duplicate"],
            "evidence_sha256": evidence_digest,
            "gate_eligible": False,
            "summary": summary}


__all__ = ["IMPORT_EVENT", "IMPORT_SCHEMA", "import_dev_manager_context"]
