"""Offline import and review gate for pooled telemetry aggregates.

The module reads signed aggregate envelopes from a local file only. It has no
transport or server client. Imported values are not available to estimator
callers until an exact comparison gate has an approved canonical decision.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import stat
import time
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping

from .. import contracts as C
from .. import evidence_store as ES
from . import records as R
from .errors import OutcomeNotFoundError, OutcomeValidationError
from .gates import create_gate, gate_status
from .validation import (
    VALIDATION_SOURCE,
    ValidationCheck,
    ValidationResult,
)
from .telemetry_queue import (
    MODEL_FAMILIES,
    MODEL_MAJOR_BUCKET_RE,
    PAYLOAD_FIELDS,
    PAYLOAD_SCHEMA,
    PROVIDER_FAMILIES,
    SOURCE_SCHEMAS,
    WORKFLOW_CATEGORIES,
    _PreparedPayload,
)
from .telemetry_membership import resolve_membership_release

ARTIFACT_SCHEMA = "ozagia.outcomes.telemetry_aggregate_baseline.v1"
SIGNATURE_SCHEMA = "ozagia.outcomes.telemetry_aggregate_signature.v1"
REVIEW_POLICY = "ozagia.telemetry.aggregate-baseline-review.v1"
MAX_ARTIFACT_BYTES = 64 * 1024
MAX_TTL_MS = 180 * 24 * 60 * 60 * 1000
_MAX_JSON_SAFE_INTEGER = (1 << 53) - 1
_SIGNATURE_DOMAIN = b"ozagia.telemetry.aggregate.signature.v1\0"
_ARTIFACT_FIELDS = frozenset({
    "schema", "aggregate", "created_at_ms", "expires_at_ms",
    "publisher_key_id",
})
_ENVELOPE_FIELDS = frozenset({"artifact", "signature"})
_SIGNATURE_FIELDS = frozenset({
    "schema", "algorithm", "key_id", "artifact_sha256", "signature",
})
_TOKEN = object()

_COHORT_BUCKETS = frozenset({"20-49", "50-99", "100+"})
_RATE_BUCKETS = frozenset({
    "0-9%", "10-24%", "25-49%", "50-74%", "75-89%", "90-100%",
})
_DURATION_BUCKETS = frozenset({
    "under_1m", "1m_to_5m", "5m_to_15m", "15m_to_1h", "1h_to_4h",
    "over_4h",
})
_TOKEN_BUCKETS = frozenset({"under_1k", "1k_to_10k", "10k_to_100k", "over_100k"})
_RETRY_BUCKETS = frozenset({"zero", "one", "two_to_four", "five_or_more"})
_RATE_INTERVALS = {
    "0-9%": (0, 9), "10-24%": (10, 24), "25-49%": (25, 49),
    "50-74%": (50, 74), "75-89%": (75, 89), "90-100%": (90, 100),
}


@dataclass(frozen=True)
class AggregateDownloadConfig:
    """Independent local and organization controls for local-file imports.

    ``trusted_public_keys`` is recipient-pinned key material supplied by local
    configuration. Keys embedded in an artifact are never trusted by default.
    This config does not enable or implement any network access.
    """

    enabled: bool
    organization_allowed: bool
    trusted_public_keys: tuple[bytes, ...]
    allowed_workflow_categories: frozenset[str] = WORKFLOW_CATEGORIES
    trusted_membership_public_keys: tuple[bytes, ...] = ()

    def digest(self) -> str:
        _validate_config(self)
        key_ids = sorted(_public_key_id(key) for key in self.trusted_public_keys)
        membership_key_ids = sorted(
            _public_key_id(key) for key in self.trusted_membership_public_keys)
        return C.content_hash({
            "schema": "ozagia.outcomes.telemetry_aggregate_download_config.v1",
            "enabled": self.enabled,
            "organization_allowed": self.organization_allowed,
            "trusted_key_ids": key_ids,
            "trusted_membership_key_ids": membership_key_ids,
            "allowed_workflow_categories": sorted(
                self.allowed_workflow_categories),
        })


@dataclass(frozen=True)
class ImportedAggregateBaseline:
    """Opaque artifact whose payload and signer were locally verified."""

    _artifact_json: str
    artifact_sha256: str
    publisher_key_id: str
    created_at_ms: int
    expires_at_ms: int
    config_sha256: str
    _envelope_json: str
    _marker: object

    def aggregate(self) -> Mapping[str, Any]:
        envelope = _require_imported(self)
        return MappingProxyType(envelope["artifact"]["aggregate"])


@dataclass(frozen=True)
class AggregateComparison:
    """Opaque, canonical comparison between a signed pool and local cohort."""

    _report_json: str
    report_sha256: str
    artifact_sha256: str
    local_payload_sha256: str
    config_sha256: str
    _marker: object

    def report(self) -> dict[str, Any]:
        _require_comparison(self)
        return json.loads(self._report_json)


@dataclass(frozen=True)
class EstimatorAggregateBaseline:
    """Baseline capability released only after an exact approved gate."""

    _aggregate_json: str
    artifact_sha256: str
    comparison_sha256: str
    decision_ref: str
    expires_at_ms: int
    _marker: object

    def aggregate(self) -> Mapping[str, Any]:
        if self._marker is not _TOKEN:
            raise OutcomeValidationError("estimator baseline is not authorized")
        return MappingProxyType(json.loads(self._aggregate_json))


def sign_aggregate_baseline(
    aggregate: Mapping[str, Any],
    private_key_pem: bytes,
    *,
    created_at_ms: int,
    expires_at_ms: int,
) -> dict[str, Any]:
    """Create a detached Ed25519 envelope from a prepared aggregate payload."""
    normalized = _validate_aggregate(aggregate, require_prepared=True)
    created, expires = _artifact_window(created_at_ms, expires_at_ms)
    _, unsupported, serialization, private_type, _ = _crypto()
    if not isinstance(private_key_pem, bytes) or len(private_key_pem) > 64 * 1024:
        raise OutcomeValidationError("aggregate signing key is invalid or too large")
    try:
        private_key = serialization.load_pem_private_key(
            private_key_pem, password=None)
    except (TypeError, ValueError, unsupported) as exc:
        raise OutcomeValidationError(
            "aggregate signing key must be an unencrypted PEM key") from exc
    if not isinstance(private_key, private_type):
        raise OutcomeValidationError("aggregate signing key must use Ed25519")
    publisher_key_id = _raw_key_id(private_key.public_key(), serialization)
    artifact = {
        "schema": ARTIFACT_SCHEMA,
        "aggregate": normalized,
        "created_at_ms": created,
        "expires_at_ms": expires,
        "publisher_key_id": publisher_key_id,
    }
    digest = C.content_hash(artifact)
    signature = private_key.sign(_SIGNATURE_DOMAIN + bytes.fromhex(digest))
    return {
        "artifact": artifact,
        "signature": {
            "schema": SIGNATURE_SCHEMA,
            "algorithm": "Ed25519",
            "key_id": publisher_key_id,
            "artifact_sha256": digest,
            "signature": base64.b64encode(signature).decode("ascii"),
        },
    }


def serialize_aggregate_baseline(envelope: Mapping[str, Any]) -> bytes:
    """Serialize an aggregate envelope for local file transfer."""
    normalized = _validate_envelope(envelope)
    encoded = C.canonical_json(normalized).encode("utf-8")
    if len(encoded) > MAX_ARTIFACT_BYTES:
        raise OutcomeValidationError("aggregate baseline exceeds the byte limit")
    return encoded


def import_local_aggregate_baseline(
    path: str | Path,
    config: AggregateDownloadConfig,
    *,
    now_ms: int,
) -> ImportedAggregateBaseline:
    """Verify a signed, unexpired artifact from a local regular file only."""
    _validate_config(config)
    if not config.enabled:
        raise OutcomeValidationError("aggregate downloads are disabled locally")
    if not config.organization_allowed:
        raise OutcomeValidationError("organization policy denies aggregate downloads")
    if not config.trusted_public_keys:
        raise OutcomeValidationError("no aggregate publisher keys are pinned")
    now = R.timestamp(now_ms, "now_ms")
    raw = _read_local_file(path)
    envelope = _parse_json_object(raw)
    normalized = _validate_envelope(envelope)
    artifact = normalized["artifact"]
    signature = normalized["signature"]
    aggregate = artifact["aggregate"]
    if aggregate["workflow_category"] not in config.allowed_workflow_categories:
        raise OutcomeValidationError(
            "aggregate workflow category is disabled by local configuration")
    created, expires = artifact["created_at_ms"], artifact["expires_at_ms"]
    if created > now or expires <= now:
        raise OutcomeValidationError("aggregate baseline is not currently valid")
    artifact_digest = C.content_hash(artifact)
    signature_digest = _digest(signature["artifact_sha256"], "artifact_sha256")
    key_id = _digest(signature["key_id"], "key_id")
    if signature_digest != artifact_digest:
        raise OutcomeValidationError("aggregate signature is for another artifact")
    if artifact["publisher_key_id"] != key_id:
        raise OutcomeValidationError("aggregate publisher identity does not match signature")
    public_key = _trusted_public_key(config.trusted_public_keys, key_id)
    _verify_signature(public_key, signature, artifact_digest)
    artifact_json = C.canonical_json(artifact)
    return ImportedAggregateBaseline(
        _artifact_json=artifact_json,
        artifact_sha256=artifact_digest,
        publisher_key_id=key_id,
        created_at_ms=created,
        expires_at_ms=expires,
        config_sha256=config.digest(),
        _envelope_json=C.canonical_json(normalized),
        _marker=_TOKEN,
    )


def compare_pooled_to_local(
    pooled: ImportedAggregateBaseline,
    local_payload: Mapping[str, Any],
) -> AggregateComparison:
    """Create a descriptive comparison; it does not authorize baseline use."""
    envelope = _require_imported(pooled)
    local = _validate_aggregate(local_payload, require_prepared=True)
    pooled_payload = envelope["artifact"]["aggregate"]
    cohort_fields = (
        "source_schema", "workflow_category", "provider_family",
        "model_family", "model_version",
    )
    if any(pooled_payload[field] != local[field] for field in cohort_fields):
        raise OutcomeValidationError(
            "pooled and local aggregates do not describe the same cohort")
    comparisons: dict[str, Any] = {}
    base_metrics = (
        "verified_rate", "median_elapsed", "median_active", "median_tokens",
        "median_retries",
    )
    for name in base_metrics:
        pooled_value = pooled_payload[name]
        local_value = local[name]
        if name == "verified_rate":
            low_a, high_a = _RATE_INTERVALS[pooled_value]
            low_b, high_b = _RATE_INTERVALS[local_value]
            agreement = max(low_a, low_b) <= min(high_a, high_b)
            measure = "intervals_overlap"
        else:
            agreement = pooled_value == local_value
            measure = "same_bucket"
        comparisons[name] = {
            "pooled": pooled_value,
            "local": local_value,
            measure: agreement,
        }
    report = {
        "schema": "ozagia.outcomes.telemetry_baseline_comparison.v1",
        "cohort": {name: local[name] for name in cohort_fields},
        "pooled_cohort_size": pooled_payload["cohort_size"],
        "local_cohort_size": local["cohort_size"],
        "pooled_artifact_sha256": pooled.artifact_sha256,
        "local_payload_sha256": C.content_hash(local),
        "publisher_key_id": pooled.publisher_key_id,
        "config_sha256": pooled.config_sha256,
        "metrics": comparisons,
        "baseline_use_allowed": False,
        "review_required": True,
        "interpretation": (
            "Bucket-level descriptive comparison only; review the exact report "
            "before any estimator or routing use."),
    }
    report_json = C.canonical_json(report)
    report_digest = hashlib.sha256(report_json.encode("utf-8")).hexdigest()
    return AggregateComparison(
        _report_json=report_json,
        report_sha256=report_digest,
        artifact_sha256=pooled.artifact_sha256,
        local_payload_sha256=report["local_payload_sha256"],
        config_sha256=pooled.config_sha256,
        _marker=_TOKEN,
    )


def request_baseline_review(
    store: Any,
    intent_id: str,
    gate_id: str,
    pooled: ImportedAggregateBaseline,
    comparison: AggregateComparison,
    config: AggregateDownloadConfig,
    *,
    membership_event_ref: str,
    membership_period: str,
    actor: str | None = None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """Journal an exact required decision gate; never approve or release use."""
    from .store import OutcomeStore

    if not isinstance(store, OutcomeStore):
        raise OutcomeValidationError("store must be an OutcomeStore")
    _require_comparison(comparison)
    _assert_current_config(config, pooled)
    if comparison.artifact_sha256 != pooled.artifact_sha256:
        raise OutcomeValidationError("comparison is for another pooled artifact")
    if comparison.config_sha256 != pooled.config_sha256:
        raise OutcomeValidationError("comparison is for another download configuration")
    comparison.report()
    membership = _membership_for_baseline(
        store, pooled, membership_event_ref, membership_period, config)
    revision = store.materialize().intent(intent_id).revision_hash
    validation = _record_comparison_validation(
        store, intent_id, revision, pooled, comparison, config, membership)
    action_digest = _review_action_digest(
        intent_id, pooled, comparison, membership)
    target = validation.target
    result = create_gate(
        store, intent_id, gate_id,
        action_digest=action_digest,
        target=target,
        expected_base=comparison.local_payload_sha256,
        policy_version=REVIEW_POLICY,
        validation=validation,
        detail=("Review the signed pooled aggregate against the local cohort; "
                f"comparison sha256 {comparison.report_sha256}."),
        actor=actor,
        idempotency_key=idempotency_key,
    )
    return {
        "schema": "ozagia.outcomes.telemetry_baseline_review_gate.v1",
        "intent_id": intent_id,
        "gate_id": gate_id,
        "gate_ref": result["gate_ref"],
        "action_digest": action_digest,
        "comparison_sha256": comparison.report_sha256,
        "membership_sha256": membership.membership_sha256,
        "membership_event_ref": membership.event_ref,
        "baseline_use_allowed": False,
        "status": result["status"],
    }


def baseline_for_estimator(
    store: Any,
    intent_id: str,
    gate_id: str,
    pooled: ImportedAggregateBaseline,
    comparison: AggregateComparison,
    config: AggregateDownloadConfig,
    *,
    membership_event_ref: str,
    membership_period: str,
    now_ms: int,
) -> EstimatorAggregateBaseline:
    """Release an opaque baseline capability only after exact approved review."""
    from .store import OutcomeStore

    if not isinstance(store, OutcomeStore):
        raise OutcomeValidationError("store must be an OutcomeStore")
    _require_comparison(comparison)
    artifact = _assert_current_config(config, pooled)
    now = R.timestamp(now_ms, "now_ms")
    if artifact["created_at_ms"] > now:
        raise OutcomeValidationError("pooled aggregate baseline is not yet valid")
    if artifact["expires_at_ms"] <= now:
        raise OutcomeValidationError("pooled aggregate baseline has expired")
    if comparison.artifact_sha256 != pooled.artifact_sha256:
        raise OutcomeValidationError("comparison is for another pooled artifact")
    membership = _membership_for_baseline(
        store, pooled, membership_event_ref, membership_period, config)
    current_revision = store.materialize().intent(intent_id).revision_hash
    action_digest = _review_action_digest(
        intent_id, pooled, comparison, membership)
    try:
        status = gate_status(store, intent_id, gate_id, now_ms=now)
    except OutcomeNotFoundError as exc:
        raise OutcomeValidationError(
            "pooled aggregate is unavailable until its exact review gate is approved") from exc
    expected_target, _ = _comparison_target(
        store, comparison.report_sha256, membership.membership_sha256)
    if (status.status != "approved" or status.action_digest != action_digest
            or status.target != expected_target
            or status.expected_base != comparison.local_payload_sha256
            or status.policy_version != REVIEW_POLICY):
        raise OutcomeValidationError(
            "pooled aggregate is unavailable until its exact review gate is approved")
    _verify_comparison_manifest(
        store, pooled, comparison, config, membership, current_revision)
    return EstimatorAggregateBaseline(
        _aggregate_json=C.canonical_json(artifact["aggregate"]),
        artifact_sha256=pooled.artifact_sha256,
        comparison_sha256=comparison.report_sha256,
        decision_ref=status.decision_ref or "",
        expires_at_ms=artifact["expires_at_ms"],
        _marker=_TOKEN,
    )


def build_estimator_inputs(
    store: Any,
    intent_id: str,
    gate_id: str,
    pooled: ImportedAggregateBaseline,
    comparison: AggregateComparison,
    config: AggregateDownloadConfig,
    local_payload: Mapping[str, Any],
    *,
    membership_event_ref: str,
    membership_period: str,
    now_ms: int,
) -> dict[str, Any]:
    """Build conservative local/pooled estimator inputs after exact review.

    This is the offline consumer boundary: every call rechecks the current
    download policy, signed artifact, membership release, comparison manifest,
    intent revision, exact approved gate and artifact TTL through
    ``baseline_for_estimator``. The output is a deterministic envelope of
    bucket ranges, not a weighted or causal estimate and not a routing choice.
    The source observations and member identities are never included.
    """
    released = baseline_for_estimator(
        store, intent_id, gate_id, pooled, comparison, config,
        membership_event_ref=membership_event_ref,
        membership_period=membership_period, now_ms=now_ms)
    local = _validate_aggregate(local_payload, require_prepared=True)
    if C.content_hash(local) != comparison.local_payload_sha256:
        raise OutcomeValidationError(
            "estimator local cohort differs from the reviewed comparison")
    report = comparison.report()
    if (report.get("schema") != "ozagia.outcomes.telemetry_baseline_comparison.v1"
            or report.get("pooled_artifact_sha256") != released.artifact_sha256
            or report.get("local_payload_sha256") != comparison.local_payload_sha256
            or report.get("config_sha256") != config.digest()
            or hashlib.sha256(comparison._report_json.encode("utf-8")).hexdigest()
            != comparison.report_sha256):
        raise OutcomeValidationError(
            "estimator comparison is not bound to the reviewed inputs")
    pooled_values = dict(released.aggregate())
    cohort_fields = (
        "source_schema", "workflow_category", "provider_family",
        "model_family", "model_version",
    )
    if any(pooled_values[name] != local[name] for name in cohort_fields):
        raise OutcomeValidationError(
            "estimator inputs do not describe the reviewed cohort")
    bucket_orders = {
        "median_elapsed": tuple(sorted(_DURATION_BUCKETS,
                                       key=_duration_order)),
        "median_active": tuple(sorted(_DURATION_BUCKETS,
                                      key=_duration_order)),
        "median_tokens": ("under_1k", "1k_to_10k", "10k_to_100k", "over_100k"),
        "median_retries": ("zero", "one", "two_to_four", "five_or_more"),
    }
    envelope: dict[str, Any] = {}
    for name, order in bucket_orders.items():
        pooled_bucket = pooled_values[name]
        local_bucket = local[name]
        envelope[name] = {
            "minimum_bucket": min((pooled_bucket, local_bucket),
                                  key=order.index),
            "maximum_bucket": max((pooled_bucket, local_bucket),
                                  key=order.index),
        }
    rate_low = min(_RATE_INTERVALS[pooled_values["verified_rate"]][0],
                   _RATE_INTERVALS[local["verified_rate"]][0])
    rate_high = max(_RATE_INTERVALS[pooled_values["verified_rate"]][1],
                    _RATE_INTERVALS[local["verified_rate"]][1])
    envelope["verified_rate_percent"] = {
        "minimum": rate_low,
        "maximum": rate_high,
    }
    result = {
        "schema": "ozagia.outcomes.telemetry_estimator_inputs.v1",
        "intent_id": R.identifier(intent_id, "intent_id"),
        "decision_ref": released.decision_ref,
        "pooled_artifact_sha256": released.artifact_sha256,
        "comparison_sha256": released.comparison_sha256,
        "local_payload_sha256": comparison.local_payload_sha256,
        "expires_at_ms": released.expires_at_ms,
        "cohort": {name: local[name] for name in cohort_fields},
        "local": {name: local[name] for name in (
            "cohort_size", "verified_rate", "median_elapsed",
            "median_active", "median_tokens", "median_retries")},
        "pooled": {name: pooled_values[name] for name in (
            "cohort_size", "verified_rate", "median_elapsed",
            "median_active", "median_tokens", "median_retries")},
        "comparison": report["metrics"],
        "conservative_bucket_envelope": envelope,
        "estimator_use_allowed": True,
        "routing_decision": None,
        "interpretation": (
            "Reviewed bucket inputs and their conservative envelope only; "
            "no weighted estimate, causal claim, or routing recommendation."),
    }
    return result


def _duration_order(value: str) -> int:
    return ("under_1m", "1m_to_5m", "5m_to_15m", "15m_to_1h",
            "1h_to_4h", "over_4h").index(value)


def _review_action_digest(intent_id: str, pooled: ImportedAggregateBaseline,
                          comparison: AggregateComparison,
                          membership: Any) -> str:
    return C.content_hash({
        "schema": "ozagia.outcomes.telemetry_baseline_review_action.v1",
        "intent_id": R.identifier(intent_id, "intent_id"),
        "baseline_sha256": pooled.artifact_sha256,
        "comparison_sha256": comparison.report_sha256,
        "config_sha256": comparison.config_sha256,
        "membership_sha256": membership.membership_sha256,
        "membership_event_ref": membership.event_ref,
        "membership_roster_key_id": membership.organization_key_id,
        "membership_period": membership.period,
    })


def _assert_current_config(config: AggregateDownloadConfig,
                           pooled: ImportedAggregateBaseline) -> dict[str, Any]:
    envelope = _require_imported(pooled)
    _validate_config(config)
    if not config.enabled:
        raise OutcomeValidationError("aggregate downloads are disabled locally")
    if not config.organization_allowed:
        raise OutcomeValidationError("organization policy denies aggregate downloads")
    if config.digest() != pooled.config_sha256:
        raise OutcomeValidationError(
            "aggregate download configuration changed after import")
    if pooled.publisher_key_id not in {
            _public_key_id(key) for key in config.trusted_public_keys}:
        raise OutcomeValidationError("aggregate publisher is no longer trusted")
    _verify_signature(
        _trusted_public_key(config.trusted_public_keys, pooled.publisher_key_id),
        envelope["signature"], pooled.artifact_sha256)
    return envelope["artifact"]


def _comparison_manifest(pooled: ImportedAggregateBaseline,
                         comparison: AggregateComparison,
                         config: AggregateDownloadConfig,
                         membership: Any,
                         revision_hash: str) -> dict[str, Any]:
    return {
        "schema": "ozagia.outcomes.telemetry_comparison_evidence.v1",
        "artifact_sha256": pooled.artifact_sha256,
        "signed_artifact": json.loads(pooled._envelope_json),
        "publisher_key_id": pooled.publisher_key_id,
        "local_prepared_payload_sha256": comparison.local_payload_sha256,
        "comparison_sha256": comparison.report_sha256,
        "comparison": comparison.report(),
        "config_sha256": config.digest(),
        "membership": {
            "membership_sha256": membership.membership_sha256,
            "membership_event_ref": membership.event_ref,
            "organization_key_id": membership.organization_key_id,
            "organization_sha256": membership.organization_sha256,
            "roster_sha256": membership.roster_sha256,
            "cohort_scope_sha256": membership.cohort_scope_sha256,
            "period": membership.period,
            "member_count": membership.member_count,
            "threshold": membership.threshold,
        },
        "intent_revision_hash": revision_hash,
    }


def _comparison_target(store: Any, report_sha256: str,
                       membership_sha256: str) -> tuple[str, Path]:
    directory = Path(store.directory).resolve()
    root = Path(store.root).resolve()
    try:
        relative = directory.relative_to(root)
    except ValueError as exc:
        raise OutcomeValidationError(
            "telemetry comparison evidence needs outcomes state under the project root") from exc
    manifest_key = C.content_hash({
        "comparison_sha256": report_sha256,
        "membership_sha256": membership_sha256,
    })
    target = (relative / "baseline-comparisons" / f"{manifest_key}.json").as_posix()
    if target.startswith("../"):
        raise OutcomeValidationError("telemetry comparison target escapes outcomes state")
    path = root / target
    return target, path


def _record_comparison_validation(
    store: Any, intent_id: str, revision_hash: str,
    pooled: ImportedAggregateBaseline, comparison: AggregateComparison,
    config: AggregateDownloadConfig, membership: Any,
) -> ValidationResult:
    _assert_current_config(config, pooled)
    manifest = _comparison_manifest(
        pooled, comparison, config, membership, revision_hash)
    encoded = C.canonical_json(manifest).encode("utf-8")
    if len(encoded) > MAX_ARTIFACT_BYTES:
        raise OutcomeValidationError("telemetry comparison evidence exceeds byte limit")
    target, path = _comparison_target(
        store, comparison.report_sha256, membership.membership_sha256)
    path.parent.mkdir(parents=True, exist_ok=True)
    resolved_parent = path.parent.resolve()
    if resolved_parent != path.parent or not resolved_parent.is_relative_to(
            Path(store.directory).resolve()):
        raise OutcomeValidationError("telemetry evidence directory is not canonical")
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                             | getattr(os, "O_NOFOLLOW", 0), 0o600)
    except FileExistsError:
        if _read_local_file(path) != encoded:
            raise OutcomeValidationError(
                "existing telemetry comparison evidence does not match") from None
    else:
        try:
            with os.fdopen(descriptor, "wb") as output:
                output.write(encoded)
                output.flush()
                os.fsync(output.fileno())
        except BaseException:
            path.unlink(missing_ok=True)
            raise
    artifact_digest = hashlib.sha256(encoded).hexdigest()
    now = time.time_ns() // 1_000_000
    validation_key = C.content_hash({
        "intent_id": intent_id,
        "comparison_sha256": comparison.report_sha256,
        "membership_sha256": membership.membership_sha256,
    })[:48]
    evidence_record = ES.record_validation(
        store.root,
        source=VALIDATION_SOURCE,
        command="verify signed pooled aggregate and local prepared comparison",
        exit_code=0,
        target=target,
        method="signed-aggregate+prepared-local-payload+membership+bucket-comparison",
        passed=True,
        observed_at=now,
        artifact_digest=artifact_digest,
        coverage="aggregate-signature+cohort+membership+comparison+config+revision",
        checks=[
            {"name": "publisher_signature", "command": pooled.publisher_key_id,
             "exit_code": 0, "state": "passed",
             "output_digest": pooled.artifact_sha256},
            {"name": "local_prepared_payload", "command": "prepare_batch result",
             "exit_code": 0, "state": "passed",
             "output_digest": comparison.local_payload_sha256},
            {"name": "pooled_local_comparison", "command": "bucket comparison",
             "exit_code": 0, "state": "passed",
             "output_digest": comparison.report_sha256},
            {"name": "cohort_membership", "command": membership.event_ref,
             "exit_code": 0, "state": "passed",
             "output_digest": membership.membership_sha256},
        ],
        refs={"report_hash": comparison.report_sha256,
              "output_digest": comparison.local_payload_sha256,
              "preflight_hash": membership.membership_sha256},
        idempotency_key=f"telemetry-cmp-{validation_key}",
    )
    durable = evidence_record["record"]
    reference = store.record_evidence(
        intent_id,
        source=VALIDATION_SOURCE,
        artifact_digest=artifact_digest,
        method="signed-aggregate+prepared-local-payload+membership+bucket-comparison",
        coverage="aggregate-signature+cohort+membership+comparison+config+revision",
        freshness="current",
        refs=(f"evidence:{durable['record_id']}",
              f"evidence_hash:{durable.get('record_hash')}",
              f"target:{target}"),
        detail=(f"Signed telemetry comparison {comparison.report_sha256}; "
                f"local payload {comparison.local_payload_sha256}."),
        revision_hash=revision_hash,
        require_current_revision=True,
        idempotency_key=f"telemetry-cmp-ref-{validation_key}",
    )
    return ValidationResult(
        intent_id=intent_id,
        revision_hash=revision_hash,
        target=target,
        artifact_digest=artifact_digest,
        evidence_ref=reference["record_id"],
        evidence_record_id=durable["record_id"],
        evidence_record_hash=durable.get("record_hash"),
        evidence_id=None,
        passed=True,
        method="signed-aggregate+prepared-local-payload+membership+bucket-comparison",
        coverage="aggregate-signature+cohort+membership+comparison+config+revision",
        freshness="current",
        checks=(
            ValidationCheck("publisher_signature", pooled.publisher_key_id,
                            0, "passed", pooled.artifact_sha256),
            ValidationCheck("local_prepared_payload", "prepare_batch result",
                            0, "passed", comparison.local_payload_sha256),
            ValidationCheck("pooled_local_comparison", "bucket comparison",
                            0, "passed", comparison.report_sha256),
            ValidationCheck("cohort_membership", membership.event_ref,
                            0, "passed", membership.membership_sha256),
        ),
        record=reference["record"],
    )


def _verify_comparison_manifest(
    store: Any, pooled: ImportedAggregateBaseline,
    comparison: AggregateComparison, config: AggregateDownloadConfig,
    membership: Any, revision_hash: str,
) -> None:
    _assert_current_config(config, pooled)
    _, path = _comparison_target(
        store, comparison.report_sha256, membership.membership_sha256)
    manifest = _parse_json_object(_read_local_file(path))
    expected = _comparison_manifest(
        pooled, comparison, config, membership, revision_hash)
    if manifest != expected:
        raise OutcomeValidationError(
            "canonical telemetry comparison evidence is stale or tampered")


def _membership_for_baseline(
    store: Any,
    pooled: ImportedAggregateBaseline,
    event_ref: str,
    period: str,
    config: AggregateDownloadConfig,
) -> Any:
    aggregate = pooled.aggregate()
    cohort = {
        field: aggregate[field]
        for field in (
            "source_schema", "workflow_category", "provider_family",
            "model_family", "model_version",
        )
    }
    return resolve_membership_release(
        store,
        event_ref,
        trusted_organization_public_keys=config.trusted_membership_public_keys,
        aggregate_sha256=pooled.artifact_sha256,
        cohort=cohort,
        period=period,
    )


def _validate_config(config: AggregateDownloadConfig) -> None:
    if not isinstance(config, AggregateDownloadConfig):
        raise OutcomeValidationError("aggregate download config is invalid")
    if not isinstance(config.enabled, bool) or not isinstance(
            config.organization_allowed, bool):
        raise OutcomeValidationError("aggregate download controls must be booleans")
    if (not isinstance(config.trusted_public_keys, tuple)
            or any(not isinstance(key, bytes) for key in config.trusted_public_keys)):
        raise OutcomeValidationError("trusted publisher keys must be a tuple of bytes")
    if len(config.trusted_public_keys) > 32:
        raise OutcomeValidationError("too many trusted aggregate publisher keys")
    if (not isinstance(config.trusted_membership_public_keys, tuple)
            or any(not isinstance(key, bytes)
                   for key in config.trusted_membership_public_keys)):
        raise OutcomeValidationError("trusted membership keys must be a tuple of bytes")
    if len(config.trusted_membership_public_keys) > 32:
        raise OutcomeValidationError("too many trusted membership roster keys")
    if not isinstance(config.allowed_workflow_categories, frozenset) or any(
            value not in WORKFLOW_CATEGORIES
            for value in config.allowed_workflow_categories):
        raise OutcomeValidationError("allowed workflow categories are invalid")


def _validate_aggregate(raw: Mapping[str, Any], *,
                        require_prepared: bool = False) -> dict[str, Any]:
    if require_prepared and not isinstance(raw, _PreparedPayload):
        raise OutcomeValidationError(
            "local aggregate must be an unchanged prepare_batch result")
    if require_prepared and not raw.validated():
        raise OutcomeValidationError("local aggregate was modified after preparation")
    if not isinstance(raw, Mapping) or set(raw) != PAYLOAD_FIELDS:
        raise OutcomeValidationError("aggregate fields do not match the allowlist")
    clean = dict(raw)
    if clean["schema"] != PAYLOAD_SCHEMA:
        raise OutcomeValidationError("aggregate schema is unsupported")
    for field, allowed in (
            ("source_schema", SOURCE_SCHEMAS),
            ("workflow_category", WORKFLOW_CATEGORIES),
            ("provider_family", PROVIDER_FAMILIES),
            ("model_family", MODEL_FAMILIES),
            ("cohort_size", _COHORT_BUCKETS),
            ("verified_rate", _RATE_BUCKETS),
            ("median_elapsed", _DURATION_BUCKETS),
            ("median_active", _DURATION_BUCKETS),
            ("median_tokens", _TOKEN_BUCKETS),
            ("median_retries", _RETRY_BUCKETS)):
        if not isinstance(clean.get(field), str) or clean[field] not in allowed:
            raise OutcomeValidationError(f"aggregate {field} is unsupported")
    version = clean.get("model_version")
    if not isinstance(version, str) or not MODEL_MAJOR_BUCKET_RE.fullmatch(version):
        raise OutcomeValidationError("aggregate model_version is unsupported")
    return clean


def _artifact_window(created_at_ms: Any, expires_at_ms: Any) -> tuple[int, int]:
    created = R.timestamp(created_at_ms, "created_at_ms")
    expires = R.timestamp(expires_at_ms, "expires_at_ms")
    if (expires > _MAX_JSON_SAFE_INTEGER or expires <= created
            or expires - created > MAX_TTL_MS):
        raise OutcomeValidationError("aggregate baseline expiry is invalid")
    return created, expires


def _validate_envelope(raw: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(raw, Mapping) or set(raw) != _ENVELOPE_FIELDS:
        raise OutcomeValidationError("aggregate envelope fields are invalid")
    artifact = raw.get("artifact")
    signature = raw.get("signature")
    if not isinstance(artifact, Mapping) or set(artifact) != _ARTIFACT_FIELDS:
        raise OutcomeValidationError("aggregate artifact fields are invalid")
    if artifact.get("schema") != ARTIFACT_SCHEMA:
        raise OutcomeValidationError("aggregate artifact schema is unsupported")
    if not isinstance(signature, Mapping) or set(signature) != _SIGNATURE_FIELDS:
        raise OutcomeValidationError("aggregate signature fields are invalid")
    if signature.get("schema") != SIGNATURE_SCHEMA \
            or signature.get("algorithm") != "Ed25519":
        raise OutcomeValidationError("aggregate signature type is unsupported")
    aggregate = _validate_aggregate(artifact["aggregate"])
    _artifact_window(artifact["created_at_ms"], artifact["expires_at_ms"])
    return {"artifact": {**artifact, "aggregate": aggregate},
            "signature": dict(signature)}


def _parse_json_object(raw: bytes) -> dict[str, Any]:
    def no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        value: dict[str, Any] = {}
        for key, item in pairs:
            if key in value:
                raise OutcomeValidationError("aggregate envelope has duplicate keys")
            value[key] = item
        return value
    try:
        decoded = json.loads(raw.decode("utf-8"), object_pairs_hook=no_duplicates)
    except OutcomeValidationError:
        raise
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise OutcomeValidationError("aggregate envelope is not valid UTF-8 JSON") from exc
    if not isinstance(decoded, dict):
        raise OutcomeValidationError("aggregate envelope must be a JSON object")
    return decoded


def _read_local_file(path: str | Path) -> bytes:
    try:
        file_path = Path(path).expanduser()
        descriptor = os.open(file_path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
                             | getattr(os, "O_CLOEXEC", 0)
                             | getattr(os, "O_NONBLOCK", 0))
    except (OSError, TypeError, ValueError) as exc:
        raise OutcomeValidationError("aggregate source must be a local regular file") from exc
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise OutcomeValidationError("aggregate source is not a regular file")
        if info.st_size > MAX_ARTIFACT_BYTES:
            raise OutcomeValidationError("aggregate baseline exceeds the byte limit")
        chunks = bytearray()
        while len(chunks) <= MAX_ARTIFACT_BYTES:
            part = os.read(descriptor, min(8192, MAX_ARTIFACT_BYTES + 1 - len(chunks)))
            if not part:
                break
            chunks.extend(part)
        if len(chunks) > MAX_ARTIFACT_BYTES:
            raise OutcomeValidationError("aggregate baseline exceeds the byte limit")
        return bytes(chunks)
    except OSError as exc:
        raise OutcomeValidationError("aggregate source could not be read") from exc
    finally:
        os.close(descriptor)


def _crypto():
    try:
        from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (
            Ed25519PrivateKey,
            Ed25519PublicKey,
        )
    except ImportError:
        raise OutcomeValidationError(
            "aggregate signature verification needs the optional cryptography "
            "dependency; install ozagia[outcomes-signing]") from None
    return (InvalidSignature, UnsupportedAlgorithm, serialization,
            Ed25519PrivateKey, Ed25519PublicKey)


def _public_key_id(public_key_pem: bytes) -> str:
    _, unsupported, serialization, _, public_type = _crypto()
    if not isinstance(public_key_pem, bytes) or len(public_key_pem) > 64 * 1024:
        raise OutcomeValidationError("trusted publisher key is invalid or too large")
    try:
        key = serialization.load_pem_public_key(public_key_pem)
    except (TypeError, ValueError, unsupported) as exc:
        raise OutcomeValidationError("trusted publisher key must be PEM") from exc
    if not isinstance(key, public_type):
        raise OutcomeValidationError("trusted publisher key must use Ed25519")
    return _raw_key_id(key, serialization)


def _raw_key_id(public_key: Any, serialization: Any) -> str:
    raw = public_key.public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return hashlib.sha256(raw).hexdigest()


def _trusted_public_key(keys: tuple[bytes, ...], key_id: str) -> Any:
    _, unsupported, serialization, _, public_type = _crypto()
    for pem in keys:
        try:
            candidate = serialization.load_pem_public_key(pem)
        except (TypeError, ValueError, unsupported) as exc:
            raise OutcomeValidationError("trusted publisher key must be PEM") from exc
        if (isinstance(candidate, public_type)
                and _raw_key_id(candidate, serialization) == key_id):
            return candidate
    raise OutcomeValidationError("aggregate publisher key is not locally trusted")


def _verify_signature(public_key: Any, signature: Mapping[str, Any], digest: str) -> None:
    invalid, _, _, _, _ = _crypto()
    encoded = signature.get("signature")
    if not isinstance(encoded, str) or len(encoded) > 128:
        raise OutcomeValidationError("aggregate signature encoding is invalid")
    try:
        decoded = base64.b64decode(encoded, validate=True)
    except (ValueError, base64.binascii.Error) as exc:
        raise OutcomeValidationError("aggregate signature encoding is invalid") from exc
    if len(decoded) != 64:
        raise OutcomeValidationError("aggregate signature length is invalid")
    if base64.b64encode(decoded).decode("ascii") != encoded:
        raise OutcomeValidationError("aggregate signature encoding is invalid")
    try:
        public_key.verify(decoded, _SIGNATURE_DOMAIN + bytes.fromhex(digest))
    except invalid as exc:
        raise OutcomeValidationError("aggregate signature is invalid") from exc


def _digest(value: Any, name: str) -> str:
    if (not isinstance(value, str) or len(value) != 64
            or any(char not in "0123456789abcdef" for char in value)):
        raise OutcomeValidationError(f"aggregate {name} is invalid")
    return value


def _require_imported(value: ImportedAggregateBaseline) -> dict[str, Any]:
    if not isinstance(value, ImportedAggregateBaseline) or value._marker is not _TOKEN:
        raise OutcomeValidationError("aggregate baseline has not been verified")
    envelope = _validate_envelope(_parse_json_object(value._envelope_json.encode("utf-8")))
    artifact = envelope["artifact"]
    signature = envelope["signature"]
    # A copy of a frozen dataclass can retain the marker while replacing its
    # cached fields. The signed envelope is the source of the usable values.
    canonical = C.canonical_json(artifact)
    if (canonical != value._artifact_json
            or hashlib.sha256(canonical.encode("utf-8")).hexdigest() != value.artifact_sha256
            or artifact["publisher_key_id"] != value.publisher_key_id
            or type(value.created_at_ms) is not int
            or artifact["created_at_ms"] != value.created_at_ms
            or type(value.expires_at_ms) is not int
            or artifact["expires_at_ms"] != value.expires_at_ms):
        raise OutcomeValidationError("verified aggregate artifact binding changed")
    if (signature["artifact_sha256"] != value.artifact_sha256
            or signature["key_id"] != value.publisher_key_id):
        raise OutcomeValidationError("aggregate signature binding changed")
    return envelope


def _require_comparison(value: AggregateComparison) -> None:
    if not isinstance(value, AggregateComparison) or value._marker is not _TOKEN:
        raise OutcomeValidationError("aggregate comparison is not validated")


__all__ = [
    "ARTIFACT_SCHEMA", "AggregateComparison", "AggregateDownloadConfig",
    "EstimatorAggregateBaseline", "ImportedAggregateBaseline",
    "MAX_ARTIFACT_BYTES", "REVIEW_POLICY", "SIGNATURE_SCHEMA",
    "baseline_for_estimator", "compare_pooled_to_local",
    "build_estimator_inputs",
    "import_local_aggregate_baseline", "request_baseline_review",
    "serialize_aggregate_baseline", "sign_aggregate_baseline",
]
