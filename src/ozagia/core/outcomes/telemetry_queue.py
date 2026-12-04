"""Local privacy gate and queue for optional outcomes telemetry.

This module has no transport, provider discovery or upload function. Callers
provide explicit already-observed local measurements. The module reduces one
homogeneous cohort into an allowlisted bucketed payload and suppresses cohorts
below k=20. Payloads remain in memory; an optional journal-backed mode persists
only coarse anti-differencing reservation metadata, never payloads or row IDs.
"""

from __future__ import annotations

import re
import secrets
from dataclasses import dataclass
from threading import RLock
from typing import Any, Mapping, Sequence

from . import records as R
from .errors import OutcomeValidationError

INPUT_SCHEMA = "ozagia.outcomes.telemetry_observation.v1"
PAYLOAD_SCHEMA = "ozagia.outcomes.telemetry_batch.v1"
MIN_COHORT_SIZE = 20
MAX_OBSERVATIONS = 10_000
MAX_PENDING_BATCHES = 100
MAX_RELEASE_KEYS = 4096
MAX_JOURNALED_RELEASES = 10_000
DEFAULT_RETENTION_MS = 30 * 24 * 60 * 60 * 1000
MAX_RETENTION_MS = 365 * 24 * 60 * 60 * 1000

WORKFLOW_CATEGORIES = frozenset({
    "coding", "research", "review", "testing", "operations", "other",
})
STATUSES = frozenset({"verified", "failed", "partial", "cancelled"})
PROVIDER_FAMILIES = frozenset({"openai", "anthropic", "google", "local", "other"})
MODEL_FAMILIES = frozenset({"gpt", "claude", "gemini", "llama", "mistral", "local"})
SOURCE_SCHEMAS = frozenset({
    "ozagia.outcomes.operator_measurement.v1",
    "ozagia.outcomes.outcome.v1",
})

_VERSION_RE = re.compile(r"[0-9]{1,4}(?:\.[0-9]{1,4}){0,2}\Z")
MODEL_MAJOR_BUCKET_RE = re.compile(r"(?:0|[1-9][0-9]{0,3})\.x\Z")
_INPUT_FIELDS = frozenset({
    "intent_id", "run_id", "workflow_category", "status", "elapsed_ms",
    "active_ms", "input_tokens", "output_tokens", "retries",
    "provider_family", "model_family", "model_version",
})
PAYLOAD_FIELDS = frozenset({
    "schema", "source_schema", "workflow_category", "provider_family",
    "model_family", "model_version", "cohort_size", "verified_rate",
    "median_elapsed", "median_active", "median_tokens", "median_retries",
})


class _PreparedPayload(dict[str, Any]):
    """Payload value produced by ``prepare_batch`` with its local cohort size.

    The queue uses this marker to prevent accidental callers from hand-building
    a dictionary with a fabricated ``cohort_size`` bucket and bypassing the
    minimum-cohort suppression step. This is an API guard, not authentication
    against arbitrary code running in the same Python process.
    """

    def __init__(self, value: Mapping[str, Any], *, cohort_size: int) -> None:
        super().__init__(value)
        self._cohort_size = cohort_size
        self._prepared_snapshot = dict(value)

    def validated(self) -> bool:
        return (self._cohort_size >= MIN_COHORT_SIZE
                and dict(self) == self._prepared_snapshot)


def prepare_batch(
    observations: Sequence[Mapping[str, Any]],
    *,
    source_schema: str,
) -> dict[str, Any]:
    """Create one allowlisted bucketed payload or suppress a sparse cohort.

    Every row must represent one distinct local run and share the same broad
    workflow category and public provider/model version. IDs are validated for
    local deduplication but are never returned. Unknown fields are rejected so
    prompts, filenames, project/user identifiers and other private data cannot
    accidentally pass through.
    """
    if not isinstance(source_schema, str) or source_schema not in SOURCE_SCHEMAS:
        raise OutcomeValidationError("source_schema is not an allowed local source")
    if not isinstance(observations, Sequence) or isinstance(observations, (str, bytes)):
        raise OutcomeValidationError("observations must be a sequence")
    if len(observations) > MAX_OBSERVATIONS:
        raise OutcomeValidationError("observations exceed the supported limit")
    if not observations:
        return {"suppressed": True, "reason": "empty_cohort"}

    rows = [_observation(row, index) for index, row in enumerate(observations)]
    identities = [(row["intent_id"], row["run_id"]) for row in rows]
    if len(set(identities)) != len(identities):
        raise OutcomeValidationError("each local run may appear only once")

    dimensions = (
        "workflow_category", "provider_family", "model_family", "model_version",
    )
    if any(len({row[name] for row in rows}) != 1 for name in dimensions):
        raise OutcomeValidationError(
            "one telemetry batch must describe one homogeneous cohort")
    if len(rows) < MIN_COHORT_SIZE:
        return {
            "suppressed": True,
            "reason": "below_minimum_cohort",
            "minimum": MIN_COHORT_SIZE,
        }

    verified = sum(row["status"] == "verified" for row in rows)
    return {
        "suppressed": False,
        "payload": _PreparedPayload({
            "schema": PAYLOAD_SCHEMA,
            "source_schema": source_schema,
            "workflow_category": rows[0]["workflow_category"],
            "provider_family": rows[0]["provider_family"],
            "model_family": rows[0]["model_family"],
            # Exact release versions may be rare enough to identify a cohort.
            "model_version": f"{int(rows[0]['model_version'].split('.', 1)[0])}.x",
            "cohort_size": _count_bucket(len(rows)),
            "verified_rate": _rate_bucket(verified, len(rows)),
            "median_elapsed": _median_bucket(
                [row["elapsed_ms"] for row in rows],
                ((60_000, "under_1m"), (300_000, "1m_to_5m"),
                 (900_000, "5m_to_15m"), (3_600_000, "15m_to_1h"),
                 (14_400_000, "1h_to_4h")),
                "over_4h"),
            "median_active": _median_bucket(
                [row["active_ms"] for row in rows],
                ((60_000, "under_1m"), (300_000, "1m_to_5m"),
                 (900_000, "5m_to_15m"), (3_600_000, "15m_to_1h"),
                 (14_400_000, "1h_to_4h")),
                "over_4h"),
            "median_tokens": _median_bucket(
                [row["input_tokens"] + row["output_tokens"] for row in rows],
                ((1_000, "under_1k"), (10_000, "1k_to_10k"),
                 (100_000, "10k_to_100k")),
                "over_100k"),
            "median_retries": _median_bucket(
                [row["retries"] for row in rows],
                ((0, "zero"), (1, "one"), (4, "two_to_four")),
                "five_or_more"),
        }, cohort_size=len(rows)),
    }


@dataclass(frozen=True)
class _QueuedBatch:
    batch_id: str
    created_at_ms: int
    expires_at_ms: int
    payload: dict[str, Any]


class LocalTelemetryQueue:
    """Local queue with opt-in, retention and explicit clearing.

    Sanitized payloads always remain in memory. By default, release cooldowns
    are also in-memory; when ``store`` and ``journal_intent_id`` are supplied,
    only coarse cooldown tuples are persisted in the canonical outcomes log.
    This module exposes no method that contacts a remote service.
    """

    def __init__(self, *, retention_ms: int = DEFAULT_RETENTION_MS,
                 store: Any = None, journal_intent_id: str | None = None) -> None:
        retention = R.integer(retention_ms, "retention_ms", minimum=1)
        if retention > MAX_RETENTION_MS:
            raise OutcomeValidationError("retention_ms exceeds the supported limit")
        self.retention_ms = retention
        if (store is None) != (journal_intent_id is None):
            raise OutcomeValidationError(
                "store and journal_intent_id must be supplied together")
        if store is not None:
            from .store import OutcomeStore
            if not isinstance(store, OutcomeStore):
                raise OutcomeValidationError("store must be an OutcomeStore")
            journal_intent_id = R.identifier(
                journal_intent_id, "journal_intent_id")
        self._store = store
        self._journal_intent_id = journal_intent_id
        self._opted_in = False
        self._organization_allowed = False
        self._pending: dict[str, _QueuedBatch] = {}
        # Retain coarse release dimensions only; never member or run IDs.
        self._released_buckets: dict[tuple[str, ...], int] = {}
        self._lock = RLock()

    @property
    def opted_in(self) -> bool:
        with self._lock:
            return self._opted_in and self._organization_allowed

    def set_opt_in(self, enabled: bool, *, organization_allowed: bool) -> None:
        if not isinstance(enabled, bool) or not isinstance(organization_allowed, bool):
            raise OutcomeValidationError("opt-in policy values must be booleans")
        with self._lock:
            if enabled and not organization_allowed:
                # A policy update revokes any earlier local opt-in as well.
                self._organization_allowed = False
                self._opted_in = False
                self._pending.clear()
                raise OutcomeValidationError(
                    "organization policy does not allow telemetry opt-in")
            self._organization_allowed = organization_allowed
            self._opted_in = enabled
            if not self._opted_in:
                self._pending.clear()

    def enqueue(
        self,
        batch_id: str,
        payload: Mapping[str, Any],
        *,
        created_at_ms: int,
    ) -> dict[str, Any]:
        """Queue a sanitized batch locally; never transmit it."""
        if not self.opted_in:
            raise OutcomeValidationError("telemetry is not enabled by local and organization policy")
        batch = R.identifier(batch_id, "batch_id")
        created = R.timestamp(created_at_ms, "created_at_ms")
        clean = _validate_payload(payload)
        release_key = _release_bucket(clean)
        cooldown = max(self.retention_ms, DEFAULT_RETENTION_MS)
        with self._lock:
            if not (self._opted_in and self._organization_allowed):
                raise OutcomeValidationError(
                    "telemetry is not enabled by local and organization policy")
            self._expire_locked(created)
            existing = self._pending.get(batch)
            if existing is not None:
                if existing.payload != clean:
                    raise OutcomeValidationError(
                        "batch_id is already queued with different data")
                return {"queued": False, "duplicate": True,
                        "expires_at_ms": existing.expires_at_ms}
            expires = created + self.retention_ms
            requested_release_until = created + cooldown
            if max(expires, requested_release_until) > R.MAX_TIMESTAMP:
                raise OutcomeValidationError(
                    "batch or release expiry exceeds the supported timestamp")
            released_until = self._released_buckets.get(release_key)
            if released_until is not None and released_until > created:
                return {"queued": False, "duplicate": False, "suppressed": True,
                        "reason": "release_cooldown",
                        "retry_after_ms": released_until}
            if len(self._pending) >= MAX_PENDING_BATCHES:
                raise OutcomeValidationError("telemetry queue is full")
            if (released_until is None
                    and len(self._released_buckets) >= MAX_RELEASE_KEYS):
                raise OutcomeValidationError("telemetry release ledger is full")
            if self._store is not None:
                reserved = _reserve_journal_cooldown(
                    self._store, self._journal_intent_id, clean,
                    cooldown_ms=cooldown)
                if not reserved["reserved"]:
                    self._released_buckets[release_key] = reserved["retry_after_ms"]
                    return {"queued": False, "duplicate": False,
                            "suppressed": True,
                            "reason": "release_cooldown",
                            "retry_after_ms": reserved["retry_after_ms"],
                            "event_ref": reserved["event_ref"]}
                # Persist the cooldown before adding payload data to the
                # ephemeral queue. A crash may consume a cooldown without a
                # queued payload, which is conservative and replay safe.
                released_until = reserved["cooldown_until_ms"]
            release_until = max(requested_release_until, released_until or 0)
            if max(expires, release_until) > R.MAX_TIMESTAMP:
                raise OutcomeValidationError(
                    "batch or release expiry exceeds the supported timestamp")
            self._pending[batch] = _QueuedBatch(batch, created, expires, clean)
            self._released_buckets[release_key] = release_until
            result = {"queued": True, "duplicate": False,
                      "expires_at_ms": expires}
            if self._store is not None:
                result["cooldown_event_ref"] = reserved["event_ref"]
            return result

    def pending_payloads(self, *, now_ms: int) -> list[dict[str, Any]]:
        """Return sanitized, unexpired payloads without queue identifiers."""
        now = R.timestamp(now_ms, "now_ms")
        with self._lock:
            self._expire_locked(now)
            if not (self._opted_in and self._organization_allowed):
                return []
            return [dict(item.payload) for item in self._pending.values()]

    def expire(self, *, now_ms: int) -> int:
        """Remove expired local batches and return the number removed."""
        now = R.timestamp(now_ms, "now_ms")
        with self._lock:
            return self._expire_locked(now)

    def _expire_locked(self, now: int) -> int:
        expired = [key for key, item in self._pending.items()
                   if item.expires_at_ms <= now]
        for key in expired:
            del self._pending[key]
        old_buckets = [key for key, expiry in self._released_buckets.items()
                       if expiry <= now]
        for key in old_buckets:
            del self._released_buckets[key]
        return len(expired)

    def opt_out(self) -> dict[str, Any]:
        """Disable telemetry and clear all pending payloads, idempotently."""
        with self._lock:
            cleared = len(self._pending)
            changed = self._opted_in or bool(self._pending)
            self._opted_in = False
            self._pending.clear()
            # Keep only coarse cooldown keys; clearing them permits immediate
            # repeated releases after opt-out and re-opt-in.
            return {"opted_in": False, "cleared": cleared, "changed": changed}


def _release_bucket(payload: Mapping[str, Any]) -> tuple[str, ...]:
    return tuple(str(payload[name]) for name in (
        "source_schema", "workflow_category", "provider_family",
        "model_family", "model_version"))


def _reserve_journal_cooldown(
    store: Any,
    intent_id: str | None,
    payload: Mapping[str, Any],
    *,
    cooldown_ms: int,
) -> dict[str, Any]:
    """Atomically reserve a release bucket in the canonical outcomes log.

    The event stores only the already-coarsened allowlist dimensions and the
    expiry. It never stores the telemetry aggregate, observation IDs or
    member IDs. The control intent is supplied explicitly by the caller.
    """
    from .store import _Pending

    if intent_id is None:
        raise OutcomeValidationError("journal intent is required")
    intent_value = R.identifier(intent_id, "journal_intent_id")
    bucket = dict(zip((
        "source_schema", "workflow_category", "provider_family",
        "model_family", "model_version"), _release_bucket(payload)))
    now = R.timestamp(store._now(None), "journal_now_ms")
    expires = now + R.integer(cooldown_ms, "cooldown_ms", minimum=1)
    if expires > R.MAX_TIMESTAMP:
        raise OutcomeValidationError("release cooldown exceeds timestamp bound")
    nonce = secrets.token_hex(16)
    key = f"telemetry-release:{nonce}"
    suppressed: dict[str, Any] = {}

    def build(state: Any) -> Any:
        intent = state.intent(intent_value)
        current_bucket_keys: set[tuple[str, ...]] = set()
        release_count = 0
        for record in state.records:
            if (record.intent_id != intent_value
                    or record.event != R.EVENT_APPENDED
                    or record.payload.get("kind") != "telemetry.release_cooldown"):
                continue
            release_count += 1
            data = record.payload.get("data")
            if not isinstance(data, Mapping) or set(data) != {
                    "schema", "revision_hash", "bucket", "cooldown_until_ms"}:
                raise OutcomeValidationError(
                    "journaled telemetry cooldown has invalid fields")
            if data.get("schema") != "ozagia.outcomes.telemetry_release_cooldown.v1":
                raise OutcomeValidationError(
                    "journaled telemetry cooldown schema is unsupported")
            revision_hash = R._hash(data.get("revision_hash"), "revision_hash")
            if intent.revision_for(revision_hash) is None:
                raise OutcomeValidationError(
                    "telemetry cooldown references an unknown intent revision")
            existing_bucket = _validate_release_bucket(data.get("bucket"))
            existing_expiry = R.timestamp(
                data.get("cooldown_until_ms"), "cooldown_until_ms")
            if existing_expiry > now:
                current_bucket_keys.add(existing_bucket)
                if (existing_bucket == _release_bucket(payload)
                        and existing_expiry >= suppressed.get("retry_after_ms", 0)):
                    suppressed["retry_after_ms"] = existing_expiry
                    suppressed["event_ref"] = record.record_id

        if "retry_after_ms" in suppressed:
            return None
        if release_count >= MAX_JOURNALED_RELEASES:
            raise OutcomeValidationError("journaled telemetry cooldown limit reached")
        if (len(current_bucket_keys) >= MAX_RELEASE_KEYS
                and _release_bucket(payload) not in current_bucket_keys):
            raise OutcomeValidationError("journaled telemetry release ledger is full")

        data = {
            "schema": "ozagia.outcomes.telemetry_release_cooldown.v1",
            "revision_hash": intent.current_revision.revision_hash,
            "bucket": bucket,
            "cooldown_until_ms": expires,
        }
        fingerprint = R.request_hash(R.EVENT_APPENDED, intent_value, {
            "kind": "telemetry.release_cooldown",
            "data": data,
            "correlation_id": None,
            "causation_id": None,
        })
        body = {
            "schema": R.EVENT_SCHEMA,
            "kind": "telemetry.release_cooldown",
            "data": data,
            "request_hash": fingerprint,
        }
        return _Pending(R.EVENT_APPENDED, intent_value, body, store.actor,
                        None, None, None, fingerprint)

    result = store._execute(build, idempotency_key=key, now_ms=now)
    if not result.records:
        return {"reserved": False,
                "retry_after_ms": suppressed["retry_after_ms"],
                "event_ref": suppressed["event_ref"]}
    record = result.records[0]
    return {"reserved": True, "cooldown_until_ms": expires,
            "event_ref": record.record_id}


def _validate_release_bucket(raw: Any) -> tuple[str, ...]:
    if not isinstance(raw, Mapping) or set(raw) != {
            "source_schema", "workflow_category", "provider_family",
            "model_family", "model_version"}:
        raise OutcomeValidationError("journaled telemetry release bucket is invalid")
    for name, values in (
            ("source_schema", SOURCE_SCHEMAS),
            ("workflow_category", WORKFLOW_CATEGORIES),
            ("provider_family", PROVIDER_FAMILIES),
            ("model_family", MODEL_FAMILIES)):
        if not isinstance(raw.get(name), str) or raw[name] not in values:
            raise OutcomeValidationError(
                f"journaled telemetry bucket {name} is unsupported")
    version = raw.get("model_version")
    if not isinstance(version, str) or not re.fullmatch(r"[0-9]{1,4}\.x", version):
        raise OutcomeValidationError(
            "journaled telemetry bucket model_version is unsupported")
    # Earlier writers could retain leading zeros. Keep their cooldown active
    # under the canonical bucket when reopening an existing journal.
    return raw["source_schema"], raw["workflow_category"], raw["provider_family"], \
        raw["model_family"], f"{int(version[:-2])}.x"


def _observation(raw: Any, index: int) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise OutcomeValidationError(f"observations[{index}] must be an object")
    unknown = set(raw) - _INPUT_FIELDS
    missing = _INPUT_FIELDS - set(raw)
    if unknown:
        raise OutcomeValidationError(
            f"observations[{index}] has unsupported field(s): {', '.join(sorted(unknown))}")
    if missing:
        raise OutcomeValidationError(
            f"observations[{index}] is missing field(s): {', '.join(sorted(missing))}")
    if raw.get("intent_id") is not None:
        R.identifier(raw.get("intent_id"), f"observations[{index}].intent_id")
    row = {
        "intent_id": raw.get("intent_id"),
        "run_id": R.identifier(raw.get("run_id"), f"observations[{index}].run_id"),
        "workflow_category": raw.get("workflow_category"),
        "status": raw.get("status"),
        "provider_family": raw.get("provider_family"),
        "model_family": raw.get("model_family"),
        "model_version": raw.get("model_version"),
    }
    if not isinstance(row["workflow_category"], str) \
            or row["workflow_category"] not in WORKFLOW_CATEGORIES:
        raise OutcomeValidationError(f"observations[{index}].workflow_category is unsupported")
    if not isinstance(row["status"], str) or row["status"] not in STATUSES:
        raise OutcomeValidationError(f"observations[{index}].status is unsupported")
    if not isinstance(row["provider_family"], str) \
            or row["provider_family"] not in PROVIDER_FAMILIES:
        raise OutcomeValidationError(f"observations[{index}].provider_family is unsupported")
    if not isinstance(row["model_family"], str) \
            or row["model_family"] not in MODEL_FAMILIES:
        raise OutcomeValidationError(f"observations[{index}].model_family is unsupported")
    version = row["model_version"]
    if not isinstance(version, str) or not _VERSION_RE.fullmatch(version):
        raise OutcomeValidationError(
            f"observations[{index}].model_version must be a public numeric version")
    for name, maximum in (
            ("elapsed_ms", 30 * 24 * 60 * 60 * 1000),
            ("active_ms", 30 * 24 * 60 * 60 * 1000),
            ("input_tokens", 10_000_000),
            ("output_tokens", 10_000_000),
            ("retries", 1000)):
        value = R.integer(raw.get(name), f"observations[{index}].{name}", minimum=0)
        if value > maximum:
            raise OutcomeValidationError(
                f"observations[{index}].{name} exceeds the supported limit")
        row[name] = value
    if row["active_ms"] > row["elapsed_ms"]:
        raise OutcomeValidationError(
            f"observations[{index}].active_ms cannot exceed elapsed_ms")
    return row


def _validate_payload(payload: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, _PreparedPayload) or not payload.validated():
        raise OutcomeValidationError(
            "telemetry payload must be an unchanged prepare_batch result")
    if not isinstance(payload, Mapping) or set(payload) != PAYLOAD_FIELDS:
        raise OutcomeValidationError("telemetry payload fields do not match the allowlist")
    if payload.get("schema") != PAYLOAD_SCHEMA:
        raise OutcomeValidationError("telemetry payload schema is unsupported")
    for name, values in (
            ("source_schema", SOURCE_SCHEMAS),
            ("workflow_category", WORKFLOW_CATEGORIES),
            ("provider_family", PROVIDER_FAMILIES),
            ("model_family", MODEL_FAMILIES)):
        if not isinstance(payload.get(name), str) or payload.get(name) not in values:
            raise OutcomeValidationError(f"telemetry payload {name} is unsupported")
    if not isinstance(payload.get("model_version"), str) \
            or not MODEL_MAJOR_BUCKET_RE.fullmatch(payload["model_version"]):
        raise OutcomeValidationError("telemetry payload model_version is unsupported")
    for name, allowed in (
            ("cohort_size", {"20-49", "50-99", "100+"}),
            ("verified_rate", {"0-9%", "10-24%", "25-49%", "50-74%", "75-89%", "90-100%"}),
            ("median_elapsed", {"under_1m", "1m_to_5m", "5m_to_15m", "15m_to_1h", "1h_to_4h", "over_4h"}),
            ("median_active", {"under_1m", "1m_to_5m", "5m_to_15m", "15m_to_1h", "1h_to_4h", "over_4h"}),
            ("median_tokens", {"under_1k", "1k_to_10k", "10k_to_100k", "over_100k"}),
            ("median_retries", {"zero", "one", "two_to_four", "five_or_more"})):
        if not isinstance(payload.get(name), str) or payload.get(name) not in allowed:
            raise OutcomeValidationError(f"telemetry payload {name} is unsupported")
    return dict(payload)


def _count_bucket(count: int) -> str:
    if count < MIN_COHORT_SIZE:
        raise OutcomeValidationError("cohort is below the publication threshold")
    if count < 50:
        return "20-49"
    if count < 100:
        return "50-99"
    return "100+"


def _rate_bucket(successes: int, total: int) -> str:
    rate = successes / total
    for upper, label in (
            (0.1, "0-9%"), (0.25, "10-24%"), (0.5, "25-49%"),
            (0.75, "50-74%"), (0.9, "75-89%")):
        if rate < upper:
            return label
    return "90-100%"


def _median_bucket(values: Sequence[int], bounds: Sequence[tuple[int, str]],
                   overflow: str) -> str:
    ordered = sorted(values)
    middle = ordered[(len(ordered) - 1) // 2]
    for upper, label in bounds:
        if middle <= upper:
            return label
    return overflow


__all__ = [
    "DEFAULT_RETENTION_MS", "INPUT_SCHEMA", "LocalTelemetryQueue",
    "MAX_OBSERVATIONS", "MAX_PENDING_BATCHES", "MIN_COHORT_SIZE",
    "PAYLOAD_FIELDS", "PAYLOAD_SCHEMA", "prepare_batch",
]
