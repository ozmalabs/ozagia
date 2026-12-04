"""Transport-independent graph-only Ozma inference wire contract v1.

This validates data shape and correlation only.  It grants no authority, does
not dispatch models, and does not write workflow state.  Callers must resolve
identity, scope, freshness, deadline, and any approval against the canonical
OutcomeStore at the point of use.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from typing import Any

REQUEST_SCHEMA = "ozagia.ozma.inference.request.v1"
RESULT_SCHEMA = "ozagia.ozma.inference.result.v1"
GRAPH_VIEW_SCHEMA = "ozagia.outcomes.graph_view.v1"
MAX_REQUEST_BYTES = 1_048_576
MAX_RESULT_BYTES = 1_048_576
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,159}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class ContractError(ValueError):
    """A wire object is malformed or violates the v1 contract."""


def _canonical(value: Any) -> bytes:
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, UnicodeError):
        raise ContractError("wire value is not canonical JSON data") from None


def _object(value: Any, name: str, keys: set[str]) -> Mapping[str, Any]:
    if not isinstance(value, Mapping) or set(value) != keys:
        raise ContractError(f"{name} has missing or unknown fields")
    return value


def _text(value: Any, name: str, *, limit: int = 4096) -> str:
    if not isinstance(value, str) or not value or len(value.encode("utf-8")) > limit:
        raise ContractError(f"{name} must be non-empty bounded UTF-8 text")
    if "\x00" in value:
        raise ContractError(f"{name} cannot contain NUL")
    return value


def _integer(value: Any, name: str, *, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ContractError(f"{name} must be an integer >= {minimum}")
    return value


def view_digest(payload: Mapping[str, Any]) -> str:
    """Return the digest that binds the exact scoped graph-view payload."""
    return hashlib.sha256(_canonical(payload)).hexdigest()


def validate_request(request: Any, *, now_ms: int | None = None) -> dict[str, Any]:
    """Validate and return a JSON-safe copy of a graph-only request."""
    fields = {"schema", "request_id", "created_at_ms", "deadline_ms",
              "identity", "scope", "freshness", "task", "view", "limits"}
    obj = _object(request, "request", fields)
    if obj["schema"] != REQUEST_SCHEMA:
        raise ContractError("unsupported request schema")
    request_id = _text(obj["request_id"], "request_id", limit=160)
    if not _ID.fullmatch(request_id):
        raise ContractError("request_id has invalid syntax")
    created = _integer(obj["created_at_ms"], "created_at_ms")
    deadline = _integer(obj["deadline_ms"], "deadline_ms", minimum=1)
    if deadline <= created:
        raise ContractError("deadline_ms must be after created_at_ms")
    freshness = _object(obj["freshness"], "freshness", {
        "snapshot_at_ms", "max_age_ms"})
    snapshot_at = _integer(freshness["snapshot_at_ms"], "snapshot_at_ms")
    max_age = _integer(freshness["max_age_ms"], "max_age_ms")
    if snapshot_at > created or created - snapshot_at > max_age:
        raise ContractError("graph view was stale when the request was created")
    if now_ms is not None:
        current = _integer(now_ms, "now_ms")
        if current < snapshot_at or current - snapshot_at > max_age:
            raise ContractError("graph view is stale at request validation time")
        if current >= deadline:
            raise ContractError("request deadline has expired")
    identity = _object(obj["identity"], "identity", {"principal_ref"})
    _text(identity["principal_ref"], "principal_ref", limit=256)
    scope = _object(obj["scope"], "scope", {
        "project_ref", "intent_id", "intent_revision", "capabilities"})
    for name, limit in (("project_ref", 256), ("intent_id", 160),
                        ("intent_revision", 160)):
        _text(scope[name], name, limit=limit)
    capabilities = scope["capabilities"]
    if (not isinstance(capabilities, list) or capabilities != ["graph.read"]):
        raise ContractError("v1 scope must grant exactly graph.read")
    view = _object(obj["view"], "view", {"schema", "digest", "payload"})
    if view["schema"] != GRAPH_VIEW_SCHEMA:
        raise ContractError("unsupported graph view schema")
    digest = _text(view["digest"], "view.digest", limit=64)
    if not _SHA256.fullmatch(digest) or not isinstance(view["payload"], Mapping):
        raise ContractError("view digest or payload is invalid")
    if view_digest(view["payload"]) != digest:
        raise ContractError("view digest does not match payload")
    limits = _object(obj["limits"], "limits", {
        "max_output_bytes", "max_model_calls", "max_cost_microusd"})
    output_limit = _integer(limits["max_output_bytes"], "max_output_bytes", minimum=1)
    if output_limit > 262_144:
        raise ContractError("max_output_bytes exceeds v1 maximum")
    if _integer(limits["max_model_calls"], "max_model_calls") != 0:
        raise ContractError("graph-only v1 forbids model calls")
    if _integer(limits["max_cost_microusd"], "max_cost_microusd") != 0:
        raise ContractError("graph-only v1 forbids model spend")
    _text(obj["task"], "task", limit=32_768)
    normalized = dict(obj)
    if len(_canonical(normalized)) > MAX_REQUEST_BYTES:
        raise ContractError("request exceeds v1 size limit")
    return normalized


def request_digest(request: Mapping[str, Any]) -> str:
    """Digest a validated request for deduplication and result correlation."""
    checked = validate_request(request)
    return hashlib.sha256(_canonical(checked)).hexdigest()


def validate_result(result: Any, *, request: Mapping[str, Any]) -> dict[str, Any]:
    """Validate a graph-only result against the exact request identity/view."""
    checked_request = validate_request(request)
    obj = _object(result, "result", {
        "schema", "request_id", "request_digest", "view_digest", "status",
        "fulfillment_mode", "answer", "evidence_refs", "usage"})
    if obj["schema"] != RESULT_SCHEMA:
        raise ContractError("unsupported result schema")
    if obj["request_id"] != checked_request["request_id"]:
        raise ContractError("result request_id does not match request")
    if obj["request_digest"] != request_digest(checked_request):
        raise ContractError("result request_digest does not match request")
    if obj["view_digest"] != checked_request["view"]["digest"]:
        raise ContractError("result view_digest does not match request")
    if obj["fulfillment_mode"] != "graph_only":
        raise ContractError("unsupported fulfillment mode")
    if obj["status"] not in {"complete", "partial", "denied", "unavailable"}:
        raise ContractError("invalid result status")
    answer = obj["answer"]
    if answer is not None:
        _text(answer, "answer", limit=262_144)
    if obj["status"] in {"complete", "partial"} and answer is None:
        raise ContractError("complete and partial results require an answer")
    if obj["status"] in {"denied", "unavailable"} and answer is not None:
        raise ContractError("denied and unavailable results cannot carry an answer")
    if (answer is not None
            and len(answer.encode("utf-8")) > checked_request["limits"]["max_output_bytes"]):
        raise ContractError("answer exceeds request max_output_bytes")
    refs = obj["evidence_refs"]
    if (not isinstance(refs, list) or len(refs) > 128
            or any(not isinstance(ref, str) or not _ID.fullmatch(ref) for ref in refs)
            or len(set(refs)) != len(refs)):
        raise ContractError("evidence_refs must be unique bounded references")
    usage = _object(obj["usage"], "usage", {"model_calls", "cost_microusd", "elapsed_ms"})
    if _integer(usage["model_calls"], "usage.model_calls") != 0:
        raise ContractError("graph-only v1 result reports model calls")
    if _integer(usage["cost_microusd"], "usage.cost_microusd") != 0:
        raise ContractError("graph-only v1 result reports model spend")
    elapsed = _integer(usage["elapsed_ms"], "usage.elapsed_ms")
    if elapsed > checked_request["deadline_ms"] - checked_request["created_at_ms"]:
        raise ContractError("result elapsed_ms exceeds request deadline")
    normalized = dict(obj)
    if len(_canonical(normalized)) > MAX_RESULT_BYTES:
        raise ContractError("result exceeds v1 size limit")
    return normalized


def replay_disposition(existing_request_digest: str, request: Mapping[str, Any]) -> str:
    """Return replay for an identical request, conflict for ID reuse."""
    checked = validate_request(request)
    if not _SHA256.fullmatch(existing_request_digest):
        raise ContractError("stored request digest is invalid")
    return ("replay" if existing_request_digest == request_digest(checked)
            else "conflict")
