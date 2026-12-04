"""Offline, roster-pinned membership checks for telemetry publications.

The caller supplies the organization public key as a local trust pin. Signed
rosters and member receipts are persisted as typed events in the canonical
outcomes journal. The API returns only hashes and a count; it has no transport
or external service client. Replay and deduplication are journal-local.
"""

from __future__ import annotations

import base64
import hashlib
import re
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from .. import contracts as C
from . import records as R
from .errors import OutcomeConflictError, OutcomeValidationError
from .telemetry_queue import (
    MODEL_FAMILIES,
    PROVIDER_FAMILIES,
    SOURCE_SCHEMAS,
    WORKFLOW_CATEGORIES,
)

ROSTER_SCHEMA = "ozagia.outcomes.telemetry_member_roster.v1"
ROSTER_SIGNATURE_SCHEMA = "ozagia.outcomes.telemetry_roster_signature.v1"
ATTESTATION_SCHEMA = "ozagia.outcomes.telemetry_member_attestation.v1"
ATTESTATION_SIGNATURE_SCHEMA = "ozagia.outcomes.telemetry_member_signature.v1"
RELEASE_SCHEMA = "ozagia.outcomes.telemetry_membership_release.v1"
ROSTER_EVENT = "telemetry.membership_roster"
ATTESTATION_EVENT = "telemetry.membership_attestation"
RELEASE_EVENT = "telemetry.membership_release"
MIN_MEMBERS = 20
MAX_MEMBERS = 32
MAX_ROSTER_MEMBERS = 128
MAX_ROSTER_TTL_MS = 180 * 24 * 60 * 60 * 1000
MAX_ATTESTATION_AGE_MS = 30 * 24 * 60 * 60 * 1000
_ROSTER_DOMAIN = b"ozagia.telemetry.member-roster.v1\0"
_ATTESTATION_DOMAIN = b"ozagia.telemetry.member-attestation.v1\0"
_OPAQUE_ID = re.compile(r"[0-9a-f]{32,64}\Z")
_HEX64 = re.compile(r"[0-9a-f]{64}\Z")
_PERIOD = re.compile(r"[0-9]{4}-(?:0[1-9]|1[0-2])\Z")

_ROSTER_FIELDS = frozenset({
    "schema", "organization_id", "roster_version", "created_at_ms",
    "expires_at_ms", "members",
})
_ROSTER_ENTRY_FIELDS = frozenset({
    "principal_id", "key_id", "public_key", "not_before_ms",
    "expires_at_ms", "revoked_at_ms",
})
_ROSTER_ENVELOPE_FIELDS = frozenset({"roster", "signature"})
_ROSTER_SIGNATURE_FIELDS = frozenset({
    "schema", "algorithm", "key_id", "roster_sha256", "signature",
})
_ATTESTATION_FIELDS = frozenset({
    "schema", "organization_id", "roster_version", "roster_sha256",
    "principal_id", "key_id", "source_schema", "workflow_category",
    "provider_family", "model_family", "model_version", "period",
    "nonce", "aggregate_sha256", "issued_at_ms",
})
_ATTESTATION_ENVELOPE_FIELDS = frozenset({"attestation", "signature"})
_ATTESTATION_SIGNATURE_FIELDS = frozenset({
    "schema", "algorithm", "key_id", "attestation_sha256", "signature",
})


@dataclass(frozen=True)
class VerifiedMembership:
    """Local summary of accepted membership, with no principal identifiers."""

    organization_sha256: str
    organization_key_id: str
    roster_sha256: str
    cohort_scope_sha256: str
    aggregate_sha256: str
    period: str
    membership_sha256: str
    member_count: int
    threshold: int
    event_ref: str


def sign_roster(
    organization_id: str,
    roster_version: int,
    members: Sequence[Mapping[str, Any]],
    organization_private_key_pem: bytes,
    *,
    created_at_ms: int,
    expires_at_ms: int,
) -> dict[str, Any]:
    """Sign a roster of opaque principal IDs and time-bounded Ed25519 keys."""
    org = _opaque(organization_id, "organization_id")
    version = R.integer(roster_version, "roster_version", minimum=1)
    created = R.timestamp(created_at_ms, "created_at_ms")
    expires = R.timestamp(expires_at_ms, "expires_at_ms")
    if expires <= created or expires - created > MAX_ROSTER_TTL_MS:
        raise OutcomeValidationError("roster expiry is invalid")
    if (not isinstance(members, Sequence)
            or isinstance(members, (str, bytes))
            or not MIN_MEMBERS <= len(members) <= MAX_ROSTER_MEMBERS):
        raise OutcomeValidationError("roster member count is outside supported bounds")
    _, serialization, private_type, _ = _crypto()
    private_key = _private_key(organization_private_key_pem)
    if not isinstance(private_key, private_type):
        raise OutcomeValidationError("organization signing key must use Ed25519")
    entries: list[dict[str, Any]] = []
    principals: set[str] = set()
    keys_seen: set[str] = set()
    for entry in members:
        if not isinstance(entry, Mapping) or set(entry) != {
                "principal_id", "public_key_pem", "not_before_ms",
                "expires_at_ms", "revoked_at_ms"}:
            raise OutcomeValidationError("roster entry fields are invalid")
        principal = _opaque(entry["principal_id"], "principal_id")
        if principal in principals:
            raise OutcomeValidationError("roster principal IDs must be unique")
        principals.add(principal)
        public_key = _public_key(entry["public_key_pem"])
        raw_public = public_key.public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        key_id = hashlib.sha256(raw_public).hexdigest()
        if key_id in keys_seen:
            raise OutcomeValidationError("roster signing keys must be unique")
        keys_seen.add(key_id)
        not_before = R.timestamp(entry["not_before_ms"], "not_before_ms")
        key_expires = R.timestamp(entry["expires_at_ms"], "expires_at_ms")
        revoked = entry["revoked_at_ms"]
        if revoked is not None:
            revoked = R.timestamp(revoked, "revoked_at_ms")
        if not_before >= key_expires:
            raise OutcomeValidationError("roster key validity interval is invalid")
        entries.append({
            "principal_id": principal,
            "key_id": key_id,
            "public_key": base64.b64encode(raw_public).decode("ascii"),
            "not_before_ms": not_before,
            "expires_at_ms": key_expires,
            "revoked_at_ms": revoked,
        })
    roster = {
        "schema": ROSTER_SCHEMA,
        "organization_id": org,
        "roster_version": version,
        "created_at_ms": created,
        "expires_at_ms": expires,
        "members": sorted(entries, key=lambda item: item["principal_id"]),
    }
    _bounded_json(roster, "signed roster")
    digest = C.content_hash(roster)
    key_id = _key_id(private_key.public_key(), serialization)
    signature = private_key.sign(_ROSTER_DOMAIN + bytes.fromhex(digest))
    return {
        "roster": roster,
        "signature": {
            "schema": ROSTER_SIGNATURE_SCHEMA,
            "algorithm": "Ed25519",
            "key_id": key_id,
            "roster_sha256": digest,
            "signature": base64.b64encode(signature).decode("ascii"),
        },
    }


def sign_member_attestation(
    *, organization_id: str, roster_version: int, roster_sha256: str,
    principal_id: str, member_private_key_pem: bytes, source_schema: str,
    workflow_category: str, provider_family: str, model_family: str,
    model_version: str, period: str, nonce: str, aggregate_sha256: str,
    issued_at_ms: int,
) -> dict[str, Any]:
    """Sign one membership assertion for an exact aggregate and cohort period."""
    _, serialization, private_type, _ = _crypto()
    private_key = _private_key(member_private_key_pem)
    if not isinstance(private_key, private_type):
        raise OutcomeValidationError("member signing key must use Ed25519")
    attestation = _normalize_attestation({
        "schema": ATTESTATION_SCHEMA,
        "organization_id": organization_id,
        "roster_version": roster_version,
        "roster_sha256": roster_sha256,
        "principal_id": principal_id,
        "key_id": _key_id(private_key.public_key(), serialization),
        "source_schema": source_schema,
        "workflow_category": workflow_category,
        "provider_family": provider_family,
        "model_family": model_family,
        "model_version": model_version,
        "period": period,
        "nonce": nonce,
        "aggregate_sha256": aggregate_sha256,
        "issued_at_ms": issued_at_ms,
    })
    digest = C.content_hash(attestation)
    signature = private_key.sign(_ATTESTATION_DOMAIN + bytes.fromhex(digest))
    return {
        "attestation": attestation,
        "signature": {
            "schema": ATTESTATION_SIGNATURE_SCHEMA,
            "algorithm": "Ed25519",
            "key_id": attestation["key_id"],
            "attestation_sha256": digest,
            "signature": base64.b64encode(signature).decode("ascii"),
        },
    }


def verify_and_record_membership(
    store: Any,
    intent_id: str,
    *,
    roster_envelope: Mapping[str, Any],
    pinned_organization_public_key_pem: bytes,
    attestations: Sequence[Mapping[str, Any]],
    cohort: Mapping[str, str],
    period: str,
    aggregate_sha256: str,
    threshold: int = MIN_MEMBERS,
    now_ms: int,
) -> VerifiedMembership:
    """Verify receipts and atomically append replay-checked membership events."""
    from .store import OutcomeStore

    if not isinstance(store, OutcomeStore):
        raise OutcomeValidationError("store must be an OutcomeStore")
    intent = R.identifier(intent_id, "intent_id")
    now = R.timestamp(now_ms, "now_ms")
    required = R.integer(threshold, "threshold", minimum=MIN_MEMBERS)
    normalized_cohort = _cohort(cohort, period)
    aggregate = _digest(aggregate_sha256, "aggregate_sha256")
    roster, roster_digest, organization_key_id = _verify_roster(
        roster_envelope, pinned_organization_public_key_pem, now)
    normalized_receipts = _verify_attestations(
        attestations, roster, normalized_cohort, aggregate, required, now)
    org = roster["organization_id"]
    scope = _scope_digest(org, normalized_cohort)
    org_digest = hashlib.sha256(org.encode("ascii")).hexdigest()
    membership_digest = _membership_digest(
        roster_digest, scope, aggregate, normalized_receipts)
    pinned_key_raw = _public_key_raw(pinned_organization_public_key_pem)
    roster_event_data = {
        "schema": "ozagia.outcomes.telemetry_roster_pin.v1",
        "organization_id": org,
        "roster_version": roster["roster_version"],
        "roster_sha256": roster_digest,
        "organization_key_id": organization_key_id,
        "organization_public_key": base64.b64encode(pinned_key_raw).decode("ascii"),
        "roster_envelope": _normalize_roster_envelope(roster_envelope),
    }
    release_data = {
        "schema": RELEASE_SCHEMA,
        "organization_id": org,
        "organization_sha256": org_digest,
        "organization_key_id": organization_key_id,
        "roster_version": roster["roster_version"],
        "roster_sha256": roster_digest,
        "cohort": normalized_cohort,
        "cohort_scope_sha256": scope,
        "aggregate_sha256": aggregate,
        "threshold": required,
        "member_count": len(normalized_receipts),
        "attestation_sha256s": sorted(
            C.content_hash(item["attestation"]) for item in normalized_receipts),
        "membership_sha256": membership_digest,
    }

    def build(state: Any) -> list[Any]:
        intent_state = state.intent(intent)
        revision = intent_state.current_revision.revision_hash
        if any(
                record.event == R.EVENT_APPENDED
                and record.payload.get("kind") == RELEASE_EVENT
                and record.payload.get("data", {}).get("cohort_scope_sha256") == scope
                for record in state.records):
            raise OutcomeConflictError("cohort period was already released")
        candidate_members = _member_identity_tokens(
            item["attestation"] for item in normalized_receipts)
        for prior in _prior_releases(state, org, normalized_cohort["period"]):
            if candidate_members & _release_member_identity_tokens(state, prior):
                raise OutcomeConflictError(
                    "organization member already contributed in this period")
        prior_rosters = _roster_history(state, org)
        if prior_rosters:
            latest = max(prior_rosters, key=lambda item: item["roster_version"])
            if latest["organization_key_id"] != organization_key_id:
                raise OutcomeConflictError("organization roster trust key changed")
            if latest["roster_version"] > roster["roster_version"]:
                raise OutcomeConflictError("signed roster version is stale")
            if (latest["roster_version"] == roster["roster_version"]
                    and latest["roster_sha256"] != roster_digest):
                raise OutcomeConflictError("roster version was reused")
        pendings: list[Any] = []
        if not any(item["roster_version"] == roster["roster_version"]
                   and item["roster_sha256"] == roster_digest
                   for item in prior_rosters):
            data = {**roster_event_data, "revision_hash": revision}
            pendings.append(_pending(intent, ROSTER_EVENT, data, store.actor))
        for receipt in normalized_receipts:
            data = {
                "schema": "ozagia.outcomes.telemetry_member_receipt.v1",
                "organization_id": org,
                "roster_version": roster["roster_version"],
                "roster_sha256": roster_digest,
                "cohort_scope_sha256": scope,
                "aggregate_sha256": aggregate,
                "attestation": receipt["attestation"],
                "signature": receipt["signature"],
                "revision_hash": revision,
            }
            pendings.append(_pending(intent, ATTESTATION_EVENT, data, store.actor))
        release = {**release_data, "revision_hash": revision}
        pendings.append(_pending(intent, RELEASE_EVENT, release, store.actor))
        return pendings

    result = store._execute(build, now_ms=now)
    release_record = next(
        record for record in result.records
        if record.payload.get("kind") == RELEASE_EVENT)
    return VerifiedMembership(
        organization_sha256=org_digest,
        organization_key_id=organization_key_id,
        roster_sha256=roster_digest,
        cohort_scope_sha256=scope,
        aggregate_sha256=aggregate,
        period=normalized_cohort["period"],
        membership_sha256=membership_digest,
        member_count=len(normalized_receipts),
        threshold=required,
        event_ref=release_record.record_id,
    )


def resolve_membership_release(
    store: Any,
    event_ref: str,
    *,
    trusted_organization_public_keys: Sequence[bytes],
    aggregate_sha256: str,
    cohort: Mapping[str, str],
    period: str,
) -> VerifiedMembership:
    """Resolve and recheck one replay-validated canonical membership release."""
    from .store import OutcomeStore

    if not isinstance(store, OutcomeStore):
        raise OutcomeValidationError("store must be an OutcomeStore")
    ref = R.identifier(event_ref, "membership_event_ref")
    aggregate = _digest(aggregate_sha256, "aggregate_sha256")
    expected_cohort = _cohort(cohort, period)
    if (not isinstance(trusted_organization_public_keys, Sequence)
            or isinstance(trusted_organization_public_keys, (str, bytes))):
        raise OutcomeValidationError("trusted organization keys must be a sequence")
    trusted_ids = {
        _key_id(_public_key(key), _crypto()[1])
        for key in trusted_organization_public_keys
    }
    state = store.materialize()
    record = next((item for item in state.records if item.record_id == ref), None)
    if (record is None or record.event != R.EVENT_APPENDED
            or record.payload.get("kind") != RELEASE_EVENT):
        raise OutcomeValidationError("membership event reference is missing or not a release")
    data = record.payload.get("data") or {}
    if (data.get("aggregate_sha256") != aggregate
            or data.get("cohort") != expected_cohort):
        raise OutcomeValidationError("membership proof is for another aggregate or cohort period")
    expected_scope = _scope_digest(data["organization_id"], expected_cohort)
    if data.get("cohort_scope_sha256") != expected_scope:
        raise OutcomeValidationError("membership release cohort scope is invalid")
    organization_key_id = _digest(
        data.get("organization_key_id"), "organization_key_id")
    if organization_key_id not in trusted_ids:
        raise OutcomeValidationError("membership roster key is not locally trusted")
    threshold = R.integer(data.get("threshold"), "threshold", minimum=MIN_MEMBERS)
    member_count = R.integer(data.get("member_count"), "member_count", minimum=threshold)
    return VerifiedMembership(
        organization_sha256=_digest(data.get("organization_sha256"), "organization_sha256"),
        organization_key_id=organization_key_id,
        roster_sha256=_digest(data.get("roster_sha256"), "roster_sha256"),
        cohort_scope_sha256=_digest(
            data.get("cohort_scope_sha256"), "cohort_scope_sha256"),
        aggregate_sha256=aggregate,
        period=expected_cohort["period"],
        membership_sha256=_digest(data.get("membership_sha256"), "membership_sha256"),
        member_count=member_count,
        threshold=threshold,
        event_ref=record.record_id,
    )


def replay_membership_event(state: Any, record: Any,
                            kind: str, data: Mapping[str, Any]) -> None:
    """Typed event reducer hook; re-verifies signatures and replay policy."""
    if kind == ROSTER_EVENT:
        _validate_roster_event(state, record, data)
    elif kind == ATTESTATION_EVENT:
        _validate_attestation_event(state, record, data)
    elif kind == RELEASE_EVENT:
        _replay_release(state, record, data)


def _pending(intent: str, kind: str, data: Mapping[str, Any], actor: str) -> Any:
    from .store import _Pending

    body = {"kind": kind, "data": dict(data),
            "correlation_id": None, "causation_id": None}
    fingerprint = R.request_hash(R.EVENT_APPENDED, intent, body)
    return _Pending(
        R.EVENT_APPENDED, intent,
        {"schema": R.EVENT_SCHEMA, **body, "request_hash": fingerprint},
        actor, None, None, None, fingerprint)


def _verify_roster(raw: Any, pinned_pem: bytes, now: int
                   ) -> tuple[dict[str, Any], str, str]:
    if not isinstance(raw, Mapping) or set(raw) != _ROSTER_ENVELOPE_FIELDS:
        raise OutcomeValidationError("roster envelope is invalid")
    roster = _normalize_roster(raw["roster"])
    signature = raw["signature"]
    if not isinstance(signature, Mapping) or set(signature) != _ROSTER_SIGNATURE_FIELDS:
        raise OutcomeValidationError("roster signature fields are invalid")
    if (signature.get("schema") != ROSTER_SIGNATURE_SCHEMA
            or signature.get("algorithm") != "Ed25519"):
        raise OutcomeValidationError("roster signature type is unsupported")
    if roster["created_at_ms"] > now or roster["expires_at_ms"] <= now:
        raise OutcomeValidationError("signed roster is not currently valid")
    _, serialization, _, _ = _crypto()
    pinned = _public_key(pinned_pem)
    key_id = _key_id(pinned, serialization)
    if signature.get("key_id") != key_id:
        raise OutcomeValidationError("roster signer does not match local trust pin")
    digest = C.content_hash(roster)
    if signature.get("roster_sha256") != digest:
        raise OutcomeValidationError("roster digest does not match its signature")
    _verify(pinned, signature.get("signature"), _ROSTER_DOMAIN, digest)
    return roster, digest, key_id


def _normalize_roster(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, Mapping) or set(raw) != _ROSTER_FIELDS:
        raise OutcomeValidationError("roster fields are invalid")
    if raw.get("schema") != ROSTER_SCHEMA:
        raise OutcomeValidationError("roster schema is unsupported")
    org = _opaque(raw["organization_id"], "organization_id")
    version = R.integer(raw["roster_version"], "roster_version", minimum=1)
    created = R.timestamp(raw["created_at_ms"], "created_at_ms")
    expires = R.timestamp(raw["expires_at_ms"], "expires_at_ms")
    if expires <= created or expires - created > MAX_ROSTER_TTL_MS:
        raise OutcomeValidationError("roster expiry is invalid")
    raw_members = raw["members"]
    if (not isinstance(raw_members, list)
            or not MIN_MEMBERS <= len(raw_members) <= MAX_ROSTER_MEMBERS):
        raise OutcomeValidationError("roster member count is outside supported bounds")
    principals: set[str] = set()
    key_ids: set[str] = set()
    entries: list[dict[str, Any]] = []
    _, serialization, _, public_type = _crypto()
    for raw_entry in raw_members:
        if not isinstance(raw_entry, Mapping) or set(raw_entry) != _ROSTER_ENTRY_FIELDS:
            raise OutcomeValidationError("roster member entry is invalid")
        principal = _opaque(raw_entry["principal_id"], "principal_id")
        if principal in principals:
            raise OutcomeValidationError("roster principals must be distinct")
        principals.add(principal)
        encoded_key = raw_entry["public_key"]
        raw_key = _b64decode(encoded_key, "roster public key")
        if len(raw_key) != 32:
            raise OutcomeValidationError("roster Ed25519 public key length is invalid")
        key = public_type.from_public_bytes(raw_key)
        key_id = _key_id(key, serialization)
        if raw_entry["key_id"] != key_id or key_id in key_ids:
            raise OutcomeValidationError("roster key is duplicated or has a wrong ID")
        key_ids.add(key_id)
        not_before = R.timestamp(raw_entry["not_before_ms"], "not_before_ms")
        key_expires = R.timestamp(raw_entry["expires_at_ms"], "expires_at_ms")
        revoked = raw_entry["revoked_at_ms"]
        if revoked is not None:
            revoked = R.timestamp(revoked, "revoked_at_ms")
        if not_before >= key_expires:
            raise OutcomeValidationError("roster key validity is invalid")
        entries.append({
            "principal_id": principal,
            "key_id": key_id,
            "public_key": encoded_key,
            "not_before_ms": not_before,
            "expires_at_ms": key_expires,
            "revoked_at_ms": revoked,
        })
    return {
        "schema": ROSTER_SCHEMA,
        "organization_id": org,
        "roster_version": version,
        "created_at_ms": created,
        "expires_at_ms": expires,
        "members": sorted(entries, key=lambda item: item["principal_id"]),
    }


def _verify_attestations(raw: Any, roster: Mapping[str, Any],
                         cohort: Mapping[str, str], aggregate: str,
                         threshold: int, now: int) -> list[dict[str, Any]]:
    if (not isinstance(raw, Sequence) or isinstance(raw, (str, bytes))
            or not threshold <= len(raw) <= MAX_MEMBERS):
        raise OutcomeValidationError("member attestation count is below threshold or over limit")
    verified = [
        _verify_one_attestation(item, roster, aggregate=aggregate, now_ms=now,
                                cohort=cohort)
        for item in raw
    ]
    principals = [item["attestation"]["principal_id"] for item in verified]
    nonces = [item["attestation"]["nonce"] for item in verified]
    if len(set(principals)) != len(principals):
        raise OutcomeValidationError("member principals must be distinct")
    if len(set(nonces)) != len(nonces):
        raise OutcomeValidationError("member nonces must be distinct")
    return sorted(verified, key=lambda item: item["attestation"]["principal_id"])


def _verify_one_attestation(raw: Any, roster: Mapping[str, Any], *,
                            aggregate: str, now_ms: int,
                            cohort: Mapping[str, str] | None = None
                            ) -> dict[str, Any]:
    if not isinstance(raw, Mapping) or set(raw) != _ATTESTATION_ENVELOPE_FIELDS:
        raise OutcomeValidationError("member attestation envelope is invalid")
    attestation = _normalize_attestation(raw["attestation"])
    signature = raw["signature"]
    if not isinstance(signature, Mapping) or set(signature) != _ATTESTATION_SIGNATURE_FIELDS:
        raise OutcomeValidationError("member signature fields are invalid")
    if (signature.get("schema") != ATTESTATION_SIGNATURE_SCHEMA
            or signature.get("algorithm") != "Ed25519"):
        raise OutcomeValidationError("member signature type is unsupported")
    if (attestation["organization_id"] != roster["organization_id"]
            or attestation["roster_version"] != roster["roster_version"]
            or attestation["roster_sha256"] != C.content_hash(roster)
            or attestation["aggregate_sha256"] != aggregate):
        raise OutcomeValidationError("member attestation binds another roster or aggregate")
    if cohort is not None and any(attestation[key] != cohort[key] for key in cohort):
        raise OutcomeValidationError("member attestation binds another cohort")
    issued = attestation["issued_at_ms"]
    if issued > now_ms or now_ms - issued > MAX_ATTESTATION_AGE_MS:
        raise OutcomeValidationError("member attestation is expired or from the future")
    if (now_ms < roster["created_at_ms"]
            or now_ms >= roster["expires_at_ms"]):
        raise OutcomeValidationError("signed roster is not currently valid")
    if (issued < roster["created_at_ms"]
            or issued >= roster["expires_at_ms"]):
        raise OutcomeValidationError("member attestation is outside roster validity")
    member = next((item for item in roster["members"]
                   if item["principal_id"] == attestation["principal_id"]), None)
    if member is None or member["key_id"] != attestation["key_id"]:
        raise OutcomeValidationError("member key is not in the signed roster")
    if (issued < member["not_before_ms"] or now_ms >= member["expires_at_ms"]
            or issued >= member["expires_at_ms"]
            or (member["revoked_at_ms"] is not None
                and now_ms >= member["revoked_at_ms"])):
        raise OutcomeValidationError("member key is expired or revoked")
    _, _, _, public_type = _crypto()
    public_key = public_type.from_public_bytes(
        _b64decode(member["public_key"], "roster member key"))
    digest = C.content_hash(attestation)
    if (signature.get("key_id") != attestation["key_id"]
            or signature.get("attestation_sha256") != digest):
        raise OutcomeValidationError("member signature is bound to different data")
    _verify(public_key, signature.get("signature"), _ATTESTATION_DOMAIN, digest)
    return {"attestation": attestation, "signature": dict(signature)}


def _normalize_attestation(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, Mapping) or set(raw) != _ATTESTATION_FIELDS:
        raise OutcomeValidationError("member attestation fields are invalid")
    if raw.get("schema") != ATTESTATION_SCHEMA:
        raise OutcomeValidationError("member attestation schema is unsupported")
    result = dict(raw)
    result["organization_id"] = _opaque(raw["organization_id"], "organization_id")
    result["roster_version"] = R.integer(raw["roster_version"], "roster_version", minimum=1)
    result["roster_sha256"] = _digest(raw["roster_sha256"], "roster_sha256")
    result["principal_id"] = _opaque(raw["principal_id"], "principal_id")
    result["key_id"] = _digest(raw["key_id"], "key_id")
    result["aggregate_sha256"] = _digest(raw["aggregate_sha256"], "aggregate_sha256")
    result["issued_at_ms"] = R.timestamp(raw["issued_at_ms"], "issued_at_ms")
    result["nonce"] = _opaque(raw["nonce"], "nonce")
    result.update(_cohort({
        "source_schema": raw["source_schema"],
        "workflow_category": raw["workflow_category"],
        "provider_family": raw["provider_family"],
        "model_family": raw["model_family"],
        "model_version": raw["model_version"],
    }, raw["period"]))
    result["schema"] = ATTESTATION_SCHEMA
    # Rebuild in stable schema order; canonical JSON hashes key-sort regardless.
    return {key: result[key] for key in _ATTESTATION_FIELDS}


def _cohort(raw: Mapping[str, Any], period: str) -> dict[str, str]:
    fields = {"source_schema", "workflow_category", "provider_family",
              "model_family", "model_version"}
    if not isinstance(raw, Mapping) or set(raw) != fields:
        raise OutcomeValidationError("cohort dimensions are invalid")
    if raw["source_schema"] not in SOURCE_SCHEMAS:
        raise OutcomeValidationError("cohort source schema is unsupported")
    if raw["workflow_category"] not in WORKFLOW_CATEGORIES:
        raise OutcomeValidationError("cohort workflow category is unsupported")
    if raw["provider_family"] not in PROVIDER_FAMILIES or raw["model_family"] not in MODEL_FAMILIES:
        raise OutcomeValidationError("cohort provider/model family is unsupported")
    if (not isinstance(raw["model_version"], str)
            or not re.fullmatch(r"[0-9]{1,4}\.x", raw["model_version"])):
        raise OutcomeValidationError("cohort model version is unsupported")
    if not isinstance(period, str) or not _PERIOD.fullmatch(period):
        raise OutcomeValidationError("cohort period must use YYYY-MM")
    return {**{key: raw[key] for key in sorted(fields)}, "period": period}


def _cohort_from_attestation(value: Mapping[str, Any]) -> dict[str, str]:
    return _cohort({name: value[name] for name in (
        "source_schema", "workflow_category", "provider_family",
        "model_family", "model_version")}, value["period"])


def _roster_history(state: Any, org: str) -> list[dict[str, Any]]:
    history = []
    for record in state.records:
        if record.event != R.EVENT_APPENDED or record.payload.get("kind") != ROSTER_EVENT:
            continue
        data = record.payload.get("data") or {}
        if data.get("organization_id") == org:
            history.append(data)
    return history


def _find_roster(state: Any, org: str, version: int, digest: str,
                 *, before_seq: int) -> dict[str, Any] | None:
    for record in reversed(state.records):
        if record.seq >= before_seq:
            continue
        if record.event != R.EVENT_APPENDED or record.payload.get("kind") != ROSTER_EVENT:
            continue
        data = record.payload.get("data") or {}
        if (data.get("organization_id") == org
                and data.get("roster_version") == version
                and data.get("roster_sha256") == digest):
            return data["roster_envelope"]["roster"]
    return None


def _check_revision(state: Any, record: Any, data: Mapping[str, Any]) -> None:
    revision = R._hash(data.get("revision_hash"), "revision_hash")
    if state.intent(record.intent_id).revision_for(revision) is None:
        raise OutcomeValidationError("membership event references an unknown intent revision")


def _scope_digest(org: str, cohort: Mapping[str, str]) -> str:
    return C.content_hash({
        "schema": "ozagia.outcomes.telemetry_cohort_scope.v1",
        "organization_id": org,
        "cohort": dict(cohort),
    })


def _prior_releases(state: Any, org: str, period: str) -> list[Any]:
    return [record for record in state.records
            if record.event == R.EVENT_APPENDED
            and record.payload.get("kind") == RELEASE_EVENT
            and (record.payload.get("data") or {}).get("organization_id") == org
            and ((record.payload.get("data") or {}).get("cohort") or {}).get(
                "period") == period]


def _member_identity_tokens(attestations: Any) -> set[str]:
    return {
        token
        for attestation in attestations
        for token in (
            f"principal:{attestation['principal_id']}",
            f"key:{attestation['key_id']}")
    }


def _release_member_identity_tokens(state: Any, release: Any) -> set[str]:
    data = release.payload.get("data") or {}
    refs = set(data.get("attestation_sha256s") or ())
    org = data.get("organization_id")
    roster_digest = data.get("roster_sha256")
    scope = data.get("cohort_scope_sha256")
    aggregate = data.get("aggregate_sha256")
    return {
        token
        for record in state.records
        if record.seq < release.seq
        and record.event == R.EVENT_APPENDED
        and record.payload.get("kind") == ATTESTATION_EVENT
        for item in [record.payload.get("data") or {}]
        if item.get("organization_id") == org
        and item.get("roster_sha256") == roster_digest
        and item.get("cohort_scope_sha256") == scope
        and item.get("aggregate_sha256") == aggregate
        and C.content_hash(item["attestation"]) in refs
        for token in (
            f"principal:{item['attestation']['principal_id']}",
            f"key:{item['attestation']['key_id']}")
    }


def _membership_digest(roster: str, scope: str, aggregate: str,
                       receipts: Sequence[Mapping[str, Any]]) -> str:
    return C.content_hash({
        "schema": RELEASE_SCHEMA,
        "roster_sha256": roster,
        "cohort_scope_sha256": scope,
        "aggregate_sha256": aggregate,
        "attestation_sha256s": sorted(
            C.content_hash(item["attestation"]) for item in receipts),
    })


def _replay_release(state: Any, record: Any, data: Mapping[str, Any]) -> None:
    expected = {
        "schema", "organization_id", "organization_sha256", "organization_key_id", "roster_version",
        "roster_sha256", "cohort", "cohort_scope_sha256", "aggregate_sha256",
        "threshold", "member_count", "attestation_sha256s", "membership_sha256",
        "revision_hash",
    }
    if set(data) != expected or data.get("schema") != RELEASE_SCHEMA:
        raise OutcomeValidationError("journaled membership release is malformed")
    _check_revision(state, record, data)
    org = _opaque(data["organization_id"], "organization_id")
    cohort = _cohort({key: data["cohort"][key] for key in (
        "source_schema", "workflow_category", "provider_family",
        "model_family", "model_version")}, data["cohort"].get("period"))
    scope = _scope_digest(org, cohort)
    aggregate = _digest(data["aggregate_sha256"], "aggregate_sha256")
    roster_digest = _digest(data["roster_sha256"], "roster_sha256")
    roster = _find_roster(state, org, data["roster_version"],
                          roster_digest, before_seq=record.seq)
    if roster is None:
        raise OutcomeValidationError("membership release has no prior roster pin")
    roster_record = next((prior for prior in reversed(state.records)
                          if prior.seq < record.seq
                          and prior.event == R.EVENT_APPENDED
                          and prior.payload.get("kind") == ROSTER_EVENT
                          and prior.payload.get("data", {}).get("organization_id") == org
                          and prior.payload.get("data", {}).get("roster_version") == data["roster_version"]
                          and prior.payload.get("data", {}).get("roster_sha256") == roster_digest), None)
    if (roster_record is None or roster_record.payload["data"].get(
            "organization_key_id") != data["organization_key_id"]):
        raise OutcomeValidationError("membership release organization key binding is invalid")
    latest_roster_record = next((prior for prior in reversed(state.records)
                                 if prior.seq < record.seq
                                 and prior.event == R.EVENT_APPENDED
                                 and prior.payload.get("kind") == ROSTER_EVENT
                                 and prior.payload.get("data", {}).get(
                                     "organization_id") == org), None)
    if (latest_roster_record is None
            or latest_roster_record.seq != roster_record.seq
            or latest_roster_record.payload.get("data", {}).get(
                "roster_version") != data["roster_version"]
            or latest_roster_record.payload.get("data", {}).get(
                "roster_sha256") != roster_digest):
        raise OutcomeValidationError(
            "membership release uses a stale roster version")
    threshold = R.integer(data["threshold"], "threshold", minimum=MIN_MEMBERS)
    refs = data["attestation_sha256s"]
    count = R.integer(data["member_count"], "member_count", minimum=threshold)
    if (not isinstance(refs, list) or len(refs) != count or count > MAX_MEMBERS
            or any(not isinstance(item, str) or not _HEX64.fullmatch(item) for item in refs)
            or len(set(refs)) != len(refs)):
        raise OutcomeValidationError("membership release count or receipt set is invalid")
    receipts: dict[str, dict[str, Any]] = {}
    principals: set[str] = set()
    for prior in state.records:
        if prior.seq >= record.seq:
            break
        if prior.event != R.EVENT_APPENDED or prior.payload.get("kind") != ATTESTATION_EVENT:
            continue
        item = prior.payload.get("data") or {}
        if (item.get("organization_id") == org
                and item.get("roster_sha256") == roster_digest
                and item.get("cohort_scope_sha256") == scope
                and item.get("aggregate_sha256") == aggregate):
            att = item["attestation"]
            receipts[C.content_hash(att)] = att
            principals.add(att["principal_id"])
    if set(refs) != set(receipts) or len(principals) < threshold:
        raise OutcomeValidationError("release lacks the attested distinct-member threshold")
    expected_membership = _membership_digest(
        roster_digest, scope, aggregate,
        [{"attestation": receipts[key]} for key in sorted(receipts)])
    if (data["organization_sha256"] != hashlib.sha256(org.encode("ascii")).hexdigest()
            or data["cohort_scope_sha256"] != scope
            or data["membership_sha256"] != expected_membership):
        raise OutcomeValidationError("membership release digest is invalid")
    for prior in state.records:
        if (prior.event == R.EVENT_APPENDED
                and prior.payload.get("kind") == RELEASE_EVENT
                and prior.payload.get("data", {}).get("cohort_scope_sha256") == scope):
            raise OutcomeConflictError("cohort period was released more than once")
    current_members = _member_identity_tokens(receipts.values())
    for prior in _prior_releases(state, org, cohort["period"]):
        if prior.seq >= record.seq:
            continue
        if current_members & _release_member_identity_tokens(state, prior):
            raise OutcomeConflictError(
                "organization member already contributed in this period")


def _validate_roster_event(state: Any, record: Any,
                           data: Mapping[str, Any]) -> None:
    expected = {
        "schema", "organization_id", "roster_version", "roster_sha256",
        "organization_key_id", "organization_public_key", "roster_envelope",
        "revision_hash",
    }
    if set(data) != expected or data.get("schema") != "ozagia.outcomes.telemetry_roster_pin.v1":
        raise OutcomeValidationError("journaled membership roster event is malformed")
    _check_revision(state, record, data)
    key = _public_key_pem(data["organization_public_key"])
    roster, digest, key_id = _verify_roster(
        data["roster_envelope"], key,
        R.timestamp(record.timestamp, "record.timestamp"))
    if (roster["organization_id"] != data["organization_id"]
            or roster["roster_version"] != data["roster_version"]
            or digest != data["roster_sha256"]
            or key_id != data["organization_key_id"]):
        raise OutcomeValidationError("journaled roster pin binding is invalid")
    for prior in _roster_history(state, roster["organization_id"]):
        if prior["organization_key_id"] != key_id:
            raise OutcomeConflictError("organization roster trust key changed")
        if prior["roster_version"] >= roster["roster_version"]:
            raise OutcomeConflictError("roster versions must increase monotonically")


def _validate_attestation_event(state: Any, record: Any,
                                data: Mapping[str, Any]) -> None:
    expected = {
        "schema", "organization_id", "roster_version", "roster_sha256",
        "cohort_scope_sha256", "aggregate_sha256", "attestation", "signature",
        "revision_hash",
    }
    if set(data) != expected or data.get("schema") != "ozagia.outcomes.telemetry_member_receipt.v1":
        raise OutcomeValidationError("journaled member attestation event is malformed")
    _check_revision(state, record, data)
    org = _opaque(data["organization_id"], "organization_id")
    roster_digest = _digest(data["roster_sha256"], "roster_sha256")
    roster = _find_roster(state, org, data["roster_version"], roster_digest,
                          before_seq=record.seq)
    if roster is None:
        raise OutcomeValidationError("member receipt has no prior signed roster")
    prior_rosters = _roster_history(state, org)
    if not prior_rosters or max(
            prior_rosters, key=lambda item: item["roster_version"]
    )["roster_version"] != data["roster_version"]:
        raise OutcomeConflictError("member receipt uses a stale roster version")
    normalized_roster = _normalize_roster(roster)
    attestation = _verify_one_attestation(
        {"attestation": data["attestation"], "signature": data["signature"]},
        normalized_roster,
        aggregate=data["aggregate_sha256"], now_ms=record.timestamp)
    att = attestation["attestation"]
    cohort = _cohort_from_attestation(att)
    scope = _scope_digest(org, cohort)
    if scope != data["cohort_scope_sha256"]:
        raise OutcomeValidationError("member receipt scope digest is invalid")
    principal = _principal_digest(org, att["principal_id"])
    nonce = _nonce_digest(org, att["nonce"])
    for prior in state.records:
        if prior.event != R.EVENT_APPENDED or prior.payload.get("kind") != ATTESTATION_EVENT:
            continue
        prior_data = prior.payload.get("data") or {}
        prior_att = prior_data.get("attestation") or {}
        if _nonce_digest(prior_data.get("organization_id", ""),
                         prior_att.get("nonce", "")) == nonce:
            raise OutcomeConflictError("member attestation nonce was replayed")
        if (prior_data.get("cohort_scope_sha256") == scope
                and _principal_digest(prior_data.get("organization_id", ""),
                                      prior_att.get("principal_id", "")) == principal):
            raise OutcomeConflictError("member already attested for this cohort period")
    for prior in state.records:
        if (prior.event == R.EVENT_APPENDED
                and prior.payload.get("kind") == RELEASE_EVENT
                and prior.payload.get("data", {}).get("cohort_scope_sha256") == scope):
            raise OutcomeConflictError("cohort period was already released")


def _validate_roster_envelope(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, Mapping) or set(raw) != _ROSTER_ENVELOPE_FIELDS:
        raise OutcomeValidationError("roster envelope is invalid")
    roster = _normalize_roster(raw["roster"])
    signature = raw["signature"]
    if not isinstance(signature, Mapping) or set(signature) != _ROSTER_SIGNATURE_FIELDS:
        raise OutcomeValidationError("roster signature is invalid")
    return {"roster": roster, "signature": dict(signature)}


def _normalize_roster_envelope(raw: Any) -> dict[str, Any]:
    return _validate_roster_envelope(raw)


def _public_key_raw(pem: bytes) -> bytes:
    _, serialization, _, _ = _crypto()
    key = _public_key(pem)
    return key.public_bytes(serialization.Encoding.Raw,
                            serialization.PublicFormat.Raw)


def _public_key_pem(encoded: str) -> bytes:
    raw = _b64decode(encoded, "pinned organization key")
    if len(raw) != 32:
        raise OutcomeValidationError("pinned organization Ed25519 key is invalid")
    _, serialization, _, public_type = _crypto()
    return public_type.from_public_bytes(raw).public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )


def _b64decode(encoded: Any, name: str) -> bytes:
    if not isinstance(encoded, str) or len(encoded) > 256:
        raise OutcomeValidationError(f"{name} encoding is invalid")
    try:
        return base64.b64decode(encoded, validate=True)
    except (ValueError, base64.binascii.Error) as exc:
        raise OutcomeValidationError(f"{name} encoding is invalid") from exc


def _crypto():
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (
            Ed25519PrivateKey, Ed25519PublicKey,
        )
    except ImportError:
        raise OutcomeValidationError(
            "cohort membership verification needs the optional cryptography "
            "dependency; install ozagia[outcomes-signing]") from None
    return InvalidSignature, serialization, Ed25519PrivateKey, Ed25519PublicKey


def _private_key(pem: bytes) -> Any:
    _, serialization, _, _ = _crypto()
    if not isinstance(pem, bytes) or len(pem) > 64 * 1024:
        raise OutcomeValidationError("private signing key is invalid")
    try:
        return serialization.load_pem_private_key(pem, password=None)
    except (TypeError, ValueError) as exc:
        raise OutcomeValidationError("private signing key must be unencrypted PEM") from exc


def _public_key(pem: bytes) -> Any:
    _, serialization, _, _ = _crypto()
    if not isinstance(pem, bytes) or len(pem) > 64 * 1024:
        raise OutcomeValidationError("public key is invalid")
    try:
        return serialization.load_pem_public_key(pem)
    except (TypeError, ValueError) as exc:
        raise OutcomeValidationError("public key must be PEM") from exc


def _key_id(key: Any, serialization: Any) -> str:
    raw = key.public_bytes(serialization.Encoding.Raw,
                           serialization.PublicFormat.Raw)
    return hashlib.sha256(raw).hexdigest()


def _verify(key: Any, encoded: Any, domain: bytes, digest: str) -> None:
    invalid, _, _, _ = _crypto()
    signature = _b64decode(encoded, "signature")
    if len(signature) != 64:
        raise OutcomeValidationError("Ed25519 signature length is invalid")
    try:
        key.verify(signature, domain + bytes.fromhex(digest))
    except invalid as exc:
        raise OutcomeValidationError("Ed25519 signature is invalid") from exc


def _opaque(value: Any, name: str) -> str:
    if not isinstance(value, str) or not _OPAQUE_ID.fullmatch(value):
        raise OutcomeValidationError(f"{name} must be an opaque lowercase hex ID")
    return value


def _digest(value: Any, name: str) -> str:
    if not isinstance(value, str) or not _HEX64.fullmatch(value):
        raise OutcomeValidationError(f"{name} must be a lowercase SHA-256 digest")
    return value


def _nonce_digest(org: str, nonce: str) -> str:
    return hashlib.sha256(f"{org}\0{nonce}".encode("ascii")).hexdigest()


def _principal_digest(org: str, principal: str) -> str:
    return hashlib.sha256(f"{org}\0{principal}".encode("ascii")).hexdigest()


def _bounded_json(value: Any, label: str) -> None:
    encoded = C.canonical_json(value).encode("utf-8")
    if len(encoded) > R.MAX_PAYLOAD_BYTES:
        raise OutcomeValidationError(f"{label} exceeds the outcomes event payload limit")


__all__ = [
    "ATTESTATION_SCHEMA", "MIN_MEMBERS", "ROSTER_SCHEMA",
    "VerifiedMembership", "replay_membership_event", "sign_member_attestation",
    "resolve_membership_release", "sign_roster", "verify_and_record_membership",
]
