"""Dev Manager binding and exact-effect adapter.

Historical fixture reads remain read-only. Effects require a host-owned
authority client that returns current source binding and atomically claims an
exact-action grant; task data and caller mappings are never authority. Effects
pass through Ozagia's durable one-file ``EffectAdapter`` journal.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
from dataclasses import dataclass
import hashlib
import hmac
import json
import re
from pathlib import Path, PurePosixPath
from typing import Any, Protocol

CONTRACT_SCHEMA = "ozagia.outcomes.dev_manager_binding.v1"
EFFECT_CAPABILITY_SCHEMA = "ozagia.outcomes.effect_capability.v1"
EFFECT_REQUEST_SCHEMA = "ozagia.outcomes.effect_request.v2"
EFFECT_RESULT_SCHEMA = "ozagia.outcomes.dev_manager_effect_result.v1"
HOST_EFFECT_MAX_BYTES = 1_048_576

# Trusted composition-point pins for the offline Dev Manager work item. These
# are historical fixture claims, not a live grant or current registration.
REGISTERED_OZAGIA_BINDING = {
    "intent_id": "intent-pilot-task-332",
    # Fixed synthetic semantic revision for this offline fixture, not live
    # evidence of currentness or authorization.
    "revision_hash": "1111111111111111111111111111111111111111111111111111111111111111",
    "project_id": "ozagia",
    "repository_id": "ozagia",
    "task_id": "332",
    "work_id": "2346",
    "component_id": "integrations",
    "attempt_id": "bfb94d1f-cdd0-4077-8ac5-284dc3f6e414",
    "workspace_id": "d1aeaa3d448f44d79827340aec4736bd",
    "repository_revision": "4e3d97e01922f4a87d783401620ce703f0e5320b",
}


class BindingError(ValueError):
    """A binding is incomplete, stale, or not authorized for read-only use."""


class AuditUnavailableError(BindingError):
    """The binding decision could not be durably recorded."""


class AdapterConfigurationError(ValueError):
    """Trusted adapter pins are missing or invalid."""


class HostEffectRefusedError(BindingError):
    """Host definitively refused before claiming or performing an effect."""


@dataclass(frozen=True)
class DevManagerWorkPin:
    """Validated host task/workspace/attempt identity for one dispatch."""

    intent_id: str
    revision_hash: str
    task_id: str
    work_id: str
    attempt_id: str
    project_id: str
    repository_id: str
    workspace_id: str
    component_id: str
    repository_revision: str
    pin_ref: str | None = None

    def as_expected(self) -> dict[str, str]:
        result = {name: getattr(self, name)
                  for name in self.__dataclass_fields__ if name != "pin_ref"}
        if self.pin_ref is not None:
            result["pin_ref"] = self.pin_ref
        return result


@dataclass(frozen=True)
class HostEffectCapability:
    """Task-visible one-shot capability; authoritative scope stays host-side."""

    grant_id: str
    grant_epoch: int

    @classmethod
    def from_host_response(cls, value: Any) -> "HostEffectCapability":
        """Parse the host's minimal one-shot grant response.

        The current host API returns exactly ``grant_id`` and ``grant_epoch``.
        A versioned wrapper is also accepted for compatible proxies, but no
        additional identity or authority fields are permitted in either form.
        """
        if not isinstance(value, Mapping):
            raise BindingError("host effect capability response is unsupported")
        if set(value) == {"schema", "grant_id", "grant_epoch"}:
            if value.get("schema") != EFFECT_CAPABILITY_SCHEMA:
                raise BindingError("host effect capability response is unsupported")
        elif set(value) != {"grant_id", "grant_epoch"}:
            raise BindingError("host effect capability response is unsupported")
        grant_id = value.get("grant_id")
        epoch = value.get("grant_epoch")
        if (not isinstance(grant_id, str)
                or not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", grant_id)
                or isinstance(epoch, bool) or not isinstance(epoch, int) or epoch < 1):
            raise BindingError("host effect capability response is invalid")
        return cls(grant_id=grant_id, grant_epoch=epoch)


class HostEffectAuthority(Protocol):
    """Host-side executor; the task process never receives host credentials.

    A client may raise ``HostEffectRefusedError`` only for a definitive host
    refusal response. Transport errors and all ambiguous responses must
    propagate as ordinary exceptions so the adapter marks the effect uncertain.
    """

    def apply_effect(self, grant_id: str,
                     request: Mapping[str, Any]) -> Mapping[str, Any]:
        """Atomically revalidate/claim and execute the effect in the host."""


def _canonical_json(value: Mapping[str, Any]) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True).encode("utf-8")


def _target_token(value: Any) -> str:
    if (not isinstance(value, str) or not value or len(value) > 512
            or "\\" in value or any(ord(char) < 32 for char in value)):
        raise BindingError("effect target is invalid")
    path = PurePosixPath(value)
    if (path.is_absolute() or any(part in ("", ".", "..") for part in path.parts)
            or str(path) != value):
        raise BindingError("effect target is invalid")
    return value


class SignedHostBindingResolver:
    """Verify a fresh host-signed binding snapshot on every resolution.

    This utility is for the host client/composition layer; its key and fetcher
    must come from protected host configuration, never task code. The returned
    envelope is authenticated independently, versioned, and short-lived.
    """

    SNAPSHOT_SCHEMA = "ozagia.outcomes.host_binding_snapshot.v1"

    def __init__(self, fetch_snapshot: Any, *, verification_key: bytes):
        if not callable(fetch_snapshot):
            raise AdapterConfigurationError("host snapshot transport is required")
        if not isinstance(verification_key, bytes) or len(verification_key) < 32:
            raise AdapterConfigurationError("host snapshot verification key is invalid")
        self.fetch_snapshot = fetch_snapshot
        self.verification_key = verification_key

    def __call__(self, intent_id: str) -> Mapping[str, Any]:
        try:
            envelope = self.fetch_snapshot(intent_id)
        except Exception:
            raise BindingError("host snapshot source is unavailable") from None
        try:
            if not isinstance(envelope, Mapping):
                raise BindingError("host snapshot is unavailable")
            required = {"schema", "intent_id", "issued_at", "expires_at",
                        "binding", "signature"}
            if set(envelope) != required or envelope.get("schema") != self.SNAPSHOT_SCHEMA:
                raise BindingError("host snapshot schema is unsupported")
            payload = {key: envelope[key] for key in required if key != "signature"}
            expected = hmac.new(self.verification_key,
                                _canonical_json(payload), hashlib.sha256).hexdigest()
            if (not isinstance(envelope.get("signature"), str)
                    or not hmac.compare_digest(expected, envelope["signature"])):
                raise BindingError("host snapshot signature is invalid")
            issued = _safe_timestamp(envelope.get("issued_at"))
            expires = _safe_timestamp(envelope.get("expires_at"))
            now = datetime.now(timezone.utc)
            if issued is None or expires is None:
                raise BindingError("host snapshot timestamps are invalid")
            issued_dt = datetime.fromisoformat(issued)
            expires_dt = datetime.fromisoformat(expires)
            if (issued_dt > now or (now - issued_dt).total_seconds() > 120
                    or expires_dt <= now or (expires_dt - now).total_seconds() > 120):
                raise BindingError("host snapshot is stale or expired")
            if envelope.get("intent_id") != intent_id:
                raise BindingError("host snapshot is for a different intent")
            binding = envelope.get("binding")
            if (not isinstance(binding, Mapping)
                    or binding.get("intent", {}).get("intent_id") != intent_id):
                raise BindingError("host snapshot binding is mismatched")
            return binding
        except BindingError as exc:
            # Validation messages above are fixed and safe; the transport is
            # handled separately so a remote exception cannot leak detail.
            raise BindingError(str(exc)) from None
        except Exception:
            raise BindingError("host snapshot source is unavailable") from None

def _safe_reference(value: Any) -> str | None:
    """Accept only opaque, single-token provenance IDs; never journal paths."""
    if not isinstance(value, str) or not value.strip():
        return None
    value = value.strip()
    # Deliberately exclude separators, percent escapes, URI syntax and path
    # components. A narrow token grammar prevents paths hidden after a prefix
    # (including encoded or drive/home-relative paths) from being persisted.
    if len(value) > 160:
        return None
    if not re.fullmatch(
            r"[A-Za-z][A-Za-z0-9_.-]{0,31}:[A-Za-z0-9][A-Za-z0-9._~-]{0,127}",
            value):
        return None
    return value


def _safe_timestamp(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc).isoformat()


def _safe_origin(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    value = value.strip()
    if len(value) > 200:
        return None
    if re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,63}", value):
        return value
    attempt = re.fullmatch(
        r"dev-manager://attempt/([A-Za-z0-9][A-Za-z0-9._~-]{0,127})",
        value,
    )
    if attempt:
        return value
    # HTTP origins are allowed only as a bare authority: never credentials,
    # paths, queries, fragments, or encoded path material.
    host = re.fullmatch(
        r"https?://(?:[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?)"
        r"(?::[0-9]{1,5})?",
        value,
        re.IGNORECASE,
    )
    return value if host else None


class DevManagerOutcomesAdapter:
    """Resolve current host binding for reads and grant-bound effects."""

    def __init__(self, store: Any, resolver: Any = None, *,
                 expected: Mapping[str, str] | None = None,
                 effect_authority: HostEffectAuthority | None = None):
        self.store = store
        self.resolver = resolver
        self.effect_authority = effect_authority
        if expected is None:
            if effect_authority is None:
                raise AdapterConfigurationError(
                    "a host authority or fixture binding is required")
            self.expected = {}
            return
        if not isinstance(expected, Mapping):
            raise AdapterConfigurationError("invalid Dev Manager adapter configuration")
        self.expected = dict(expected)
        if effect_authority is not None:
            if any(not isinstance(value, str) or not value
                   for value in self.expected.values()):
                raise AdapterConfigurationError("invalid host adapter configuration")
            return
        if (self.expected.get("revision_hash")
                != REGISTERED_OZAGIA_BINDING["revision_hash"]):
            raise AdapterConfigurationError("invalid Dev Manager adapter configuration")
        if any(key in self.expected and self.expected[key] != value
               for key, value in REGISTERED_OZAGIA_BINDING.items()):
            raise AdapterConfigurationError("invalid Dev Manager adapter configuration")
        self.expected.update(REGISTERED_OZAGIA_BINDING)
        revision_hash = self.expected.get("revision_hash")
        if (not isinstance(revision_hash, str)
                or not re.fullmatch(r"[0-9a-fA-F]{40,64}", revision_hash)):
            raise AdapterConfigurationError("invalid Dev Manager adapter configuration")

    def resolve(self, intent_id: str, *, source_ref: str | None = None,
                source_origin: str = "dev_manager",
                source_timestamp: str | None = None) -> dict[str, Any]:
        timestamp = datetime.now(timezone.utc).isoformat()
        if not self.expected or self.resolver is None:
            raise BindingError("read-only fixture resolver is not configured")
        if intent_id != self.expected["intent_id"]:
            # Fail closed before invoking the resolver: the requested intent is
            # untrusted, so the denial is attributed to the trusted configured
            # intent and never persists the requested identifier.
            self._record_denial(
                self.expected["intent_id"], "requested intent mismatch",
                source_ref, source_origin, source_timestamp, timestamp)
            raise BindingError(
                "requested intent does not match the configured pilot") from None
        try:
            binding = self.resolver(intent_id)
            if not isinstance(binding, Mapping):
                raise BindingError("resolver returned no project/workspace binding")
            for key in ("project_id", "repository_id", "workspace_id"):
                if not isinstance(self.expected.get(key), str) or not self.expected[key]:
                    raise BindingError(f"pinned {key} is required")
            if binding.get("intent", {}).get("intent_id") != intent_id:
                raise BindingError("resolver returned a different intent")
            validated = validate_binding(
                binding,
                current_revision_hash=self.expected["revision_hash"],
                current_repository_revision=self.expected["repository_revision"],
                expected_attempt_id=self.expected["attempt_id"],
                expected_task_id=self.expected["task_id"],
                expected_component_id=self.expected["component_id"],
            )
            for key in ("project_id", "repository_id", "workspace_id"):
                if key in self.expected and validated[key] != self.expected[key]:
                    raise BindingError(f"{key} mapping changed")
            if validated["work_id"] != self.expected["work_id"]:
                raise BindingError("work item mapping changed")
            checked_at = _safe_timestamp(binding["authority"].get("checked_at"))
            if checked_at:
                validated["authority_checked_at"] = checked_at
            payload = {
                "schema": "ozagia.outcomes.dev_manager_binding_record.v1",
                "state": "current",
                **validated,
                "source": "dev_manager",
                "source_ref": _safe_reference(source_ref),
                "source_origin": _safe_origin(source_origin),
                "source_timestamp": _safe_timestamp(source_timestamp),
                "observed_at": timestamp,
            }
        except Exception as exc:
            # Resolver errors may contain host paths or other sensitive data.
            # Even BindingError text may originate in an untrusted resolver.
            # Journal only a fixed reason; exception detail never crosses this boundary.
            reason = ("binding validation failed" if isinstance(exc, BindingError)
                      else "binding resolver unavailable")
            payload = {
                "schema": "ozagia.outcomes.dev_manager_binding_record.v1",
                "state": "denied",
                "code": "outcomes.binding_denied",
                "reason": reason[:256],
                "source": "dev_manager",
                "source_ref": _safe_reference(source_ref),
                "source_origin": _safe_origin(source_origin),
                "source_timestamp": _safe_timestamp(source_timestamp),
                "observed_at": timestamp,
            }
            self._record_denial(
                intent_id, reason, source_ref, source_origin,
                source_timestamp, timestamp)
            raise BindingError(reason) from None
        try:
            self.store.append_event(intent_id, "dev_manager.binding_current",
                                    payload, actor="dev_manager_adapter")
        except Exception:
            raise AuditUnavailableError(
                "current binding could not be recorded") from None
        return payload

    def _record_denial(self, intent_id: str, reason: str,
                       source_ref: str | None, source_origin: str,
                       source_timestamp: str | None,
                       timestamp: str) -> None:
        """Durably record a typed denial before any read proceeds.

        The journal payload carries only a fixed safe reason and bounded
        provenance; untrusted identifiers and exception detail never cross
        this boundary. A failed append raises the safe audit-unavailable
        error so the read cannot proceed unrecorded.
        """
        payload = {
            "schema": "ozagia.outcomes.dev_manager_binding_record.v1",
            "state": "denied",
            "code": "outcomes.binding_denied",
            "reason": reason[:256],
            "source": "dev_manager",
            "source_ref": _safe_reference(source_ref),
            "source_origin": _safe_origin(source_origin),
            "source_timestamp": _safe_timestamp(source_timestamp),
            "observed_at": timestamp,
        }
        try:
            self.store.append_event(intent_id, "dev_manager.binding_denied",
                                    payload, actor="dev_manager_adapter")
        except Exception:
            raise AuditUnavailableError(
                "binding denial could not be recorded") from None

    def read(self, intent_id: str, *, source_ref: str | None = None,
             source_origin: str = "dev_manager",
             source_timestamp: str | None = None) -> dict[str, Any]:
        """Return only the adapter's validated binding snapshot.

        No callback or transport operation is accepted here: executing arbitrary
        caller code would make the read-only boundary unenforceable.
        """
        return self.resolve(intent_id, source_ref=source_ref,
                            source_origin=source_origin,
                            source_timestamp=source_timestamp)

    def apply(self, request: Any, *, capability: HostEffectCapability) -> dict[str, Any]:
        """Ask the trusted host to perform one grant-bound effect.

        This method does not write the workspace. The host re-resolves and
        atomically claims the grant, then runs EffectAdapter in its protected
        process. Only a sanitized receipt returns to the task process.
        """
        from ozagia.core.outcomes.effects import (
            EffectRequest, action_digest_for, pilot_revocation)
        from ozagia.core.outcomes.effects import EffectUncertainError

        if not isinstance(request, EffectRequest):
            raise BindingError("a typed effect request is required")
        if not isinstance(capability, HostEffectCapability):
            raise BindingError("a host effect capability is required")
        if (not isinstance(capability.grant_id, str)
                or not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", capability.grant_id)
                or isinstance(capability.grant_epoch, bool)
                or not isinstance(capability.grant_epoch, int)
                or capability.grant_epoch < 1):
            raise BindingError("host effect capability is invalid")
        if (isinstance(request.grant_epoch, bool)
                or not isinstance(request.grant_epoch, int)
                or request.grant_epoch < 1
                or request.grant_epoch != capability.grant_epoch):
            raise BindingError("effect request epoch does not match the host capability")
        if self.effect_authority is None or not callable(
                getattr(self.effect_authority, "apply_effect", None)):
            raise BindingError("host effect executor is not configured")
        if not callable(getattr(self.store, "append_event", None)):
            raise BindingError("Ozagia outcome journal is required for host effects")
        target = _target_token(request.target)
        if not isinstance(request.new_text, str):
            raise BindingError("effect text is invalid")
        try:
            new_text_size = len(request.new_text.encode("utf-8"))
        except UnicodeEncodeError:
            raise BindingError("effect text is invalid") from None
        if new_text_size > HOST_EFFECT_MAX_BYTES:
            raise BindingError("effect text exceeds the host's 1 MiB request limit")
        action_digest = action_digest_for(target, request.expected_base,
                                         request.new_text)
        if request.action_digest not in (None, action_digest):
            raise BindingError("effect action digest does not match the request")
        state = self.store.materialize()
        intent = state.intent(request.intent_id)
        attempt = state.attempts.get(request.attempt_id)
        if attempt is None or attempt.intent_id != intent.intent_id:
            raise BindingError("effect attempt does not belong to the intent")
        if intent.state not in {"accepted", "running", "waiting_decision"}:
            raise BindingError("effect intent is not active")
        if attempt.state != "running":
            raise BindingError("effect attempt is not running")
        revision_hash = intent.current_revision.revision_hash
        if attempt.revision_hash != revision_hash:
            raise BindingError("effect attempt is bound to a stale intent revision")
        if (request.lease_generation is not None
                and request.lease_generation != attempt.lease_generation):
            raise BindingError("effect lease does not match the current attempt")
        if pilot_revocation(
                state, intent.intent_id, grant_epoch=capability.grant_epoch,
                target=target) is not None:
            raise BindingError("effect grant is revoked in the outcome journal")
        self._require_no_competing_uncertain_effect(
            request, target=target, effect_key=capability.grant_id,
            action_digest=action_digest)
        prior_for_grant = sorted(
            (item for item in state.effects.values()
             if item.intent_id == intent.intent_id
             and item.payload.get("effect_key") == capability.grant_id),
            key=lambda item: item.seq)
        if not prior_for_grant:
            # Persist the exact attempt/revision/lease under the journal lock
            # before crossing the host boundary. This unresolved record fences
            # concurrent local revisions and competing grants until a receipt
            # or reconciliation resolves it.
            self.store.record_effect(
                intent.intent_id, attempt.attempt_id, capability.grant_id,
                state_name="intended", target=target,
                expected_base=request.expected_base,
                observed_receipt={
                    "grant_epoch": capability.grant_epoch,
                    "action_digest": action_digest,
                }, lease_generation=attempt.lease_generation,
                revision_hash=revision_hash, require_current_revision=True,
                require_running_attempt=True, grant_epoch=capability.grant_epoch,
                detail="host effect requested",
                actor="dev_manager_adapter",
                idempotency_key=f"devmgr-effect:{capability.grant_id}:intended",
            )
        try:
            # Send only the exact proposed edit. Scope and authority fields
            # stay in the host grant row; caller-provided copies are never
            # sent as evidence or used by the host to authorize the write.
            response = self.effect_authority.apply_effect(capability.grant_id, {
                "schema": EFFECT_REQUEST_SCHEMA,
                "intent_id": request.intent_id,
                "attempt_id": request.attempt_id,
                "intent_revision_hash": revision_hash,
                "target": target,
                "expected_base": request.expected_base,
                "new_text": request.new_text,
                "action_digest": action_digest,
                "grant_epoch": capability.grant_epoch,
            })
        except HostEffectRefusedError:
            self._record_effect_refused(request, capability, action_digest)
            raise
        except Exception:
            # A lost response may follow a successful host claim/write. Never
            # retry a one-shot grant when its outcome is not known. Preserve
            # that uncertainty in the local journal as well as in the raised
            # error so durable inspection cannot mistake a missing receipt
            # for an effect that never started.
            self._record_effect_uncertain(
                request, capability, action_digest, reason_code="transport")
            raise EffectUncertainError(
                "host effect outcome is unknown; reconcile before retry") from None
        if not isinstance(response, Mapping):
            self._record_effect_uncertain(
                request, capability, action_digest, reason_code="receipt_shape")
            raise EffectUncertainError(
                "host effect receipt is missing; reconcile before retry")
        effect = response.get("effect")
        if (response.get("schema") != EFFECT_RESULT_SCHEMA
                or response.get("grant_id") != capability.grant_id
                or response.get("state") != "claimed"
                or not isinstance(response.get("claim_id"), str)
                or not response.get("claim_id")
                or not isinstance(response.get("binding_digest"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", response["binding_digest"])
                or not isinstance(effect, Mapping)):
            self._record_effect_uncertain(
                request, capability, action_digest, reason_code="receipt_identity",
                response=response)
            raise EffectUncertainError(
                "host effect receipt is invalid; reconcile before retry")
        if (effect.get("intent_id") != request.intent_id
                or effect.get("attempt_id") != request.attempt_id
                or effect.get("revision_hash") != revision_hash
                or effect.get("target") != target
                or effect.get("expected_base") != request.expected_base
                or effect.get("effect_key") != capability.grant_id
                or effect.get("action_digest") != action_digest
                or effect.get("state") not in
                ("applied", "failed", "uncertain", "reconciled")):
            self._record_effect_uncertain(
                request, capability, action_digest, reason_code="receipt_binding",
                response=response)
            raise EffectUncertainError(
                "host effect receipt does not match the grant; reconcile before retry")
        if effect.get("state") == "applied":
            observed_base = effect.get("observed_base")
            new_hash = effect.get("new_hash")
            new_bytes = request.new_text.encode("utf-8")
            # The effect writer preserves an existing UTF-8 BOM. Since the
            # host request intentionally does not disclose target bytes, the
            # only valid raw result hashes are the plain UTF-8 text and that
            # same text with the preserved BOM.
            expected_new_hashes = {
                hashlib.sha256(new_bytes).hexdigest(),
                hashlib.sha256(b"\xef\xbb\xbf" + new_bytes).hexdigest(),
            }
            if (observed_base != request.expected_base
                    or not isinstance(new_hash, str)
                    or not re.fullmatch(r"[0-9a-f]{64}", new_hash)
                    or new_hash not in expected_new_hashes
                    or effect.get("applied") is not True
                    or effect.get("needs_reconciliation") is not False):
                self._record_effect_uncertain(
                    request, capability, action_digest, reason_code="receipt_result",
                    response=response)
                raise EffectUncertainError(
                    "host effect receipt lacks a valid result digest; reconcile before retry")
        # Do not return backup refs, workspace paths, or host exception detail.
        effect_fields = (
            "intent_id", "attempt_id", "effect_key", "state", "target",
            "expected_base", "observed_base", "new_hash", "action_digest",
            "diff_digest", "revision_hash", "effect_ref", "duplicate",
            "current", "resolution", "applied", "needs_reconciliation",
        )
        result = {
            "schema": EFFECT_RESULT_SCHEMA,
            "grant_id": capability.grant_id,
            "claim_id": response["claim_id"],
            "binding_digest": response["binding_digest"],
            "effect": {key: effect[key] for key in effect_fields if key in effect},
        }
        event_effect = {key: value for key, value in result["effect"].items()
                        if key != "duplicate"}
        try:
            # Make the host result visible to Ozagia's canonical effect state
            # machine as well as the protocol audit event. Without this record,
            # views and gates would see no applied effect after the remote host
            # had successfully written the target.
            local_state = effect.get("state")
            if local_state not in {"applied", "failed", "uncertain", "reconciled"}:
                raise ValueError("unsupported host effect state")
            observed_receipt = {
                "grant_epoch": capability.grant_epoch,
                "action_digest": action_digest,
                "observed_base": effect.get("observed_base"),
                "new_hash": effect.get("new_hash"),
                "resolution": effect.get("resolution"),
                "host_claim_id": response["claim_id"],
                "host_binding_digest": response["binding_digest"],
                "effect_ref": effect.get("effect_ref"),
            }
            local_effect = self.store.record_effect(
                request.intent_id, request.attempt_id, capability.grant_id,
                state_name=local_state, target=target,
                expected_base=request.expected_base,
                observed_receipt=observed_receipt,
                lease_generation=attempt.lease_generation,
                revision_hash=revision_hash,
                require_current_revision=True,
                require_running_attempt=True,
                detail="host-authorized effect receipt",
                actor="dev_manager_adapter",
                idempotency_key=f"devmgr-effect:{capability.grant_id}:{local_state}",
            )
            journal_event = self.store.append_event(
                request.intent_id, "dev_manager.effect_receipt", {
                    "schema": "ozagia.outcomes.dev_manager_effect_receipt.v1",
                    "grant_id": capability.grant_id,
                    "claim_id": response["claim_id"],
                    "binding_digest": response["binding_digest"],
                    "effect": event_effect,
                }, actor="dev_manager_adapter",
                idempotency_key=f"devmgr-effect:{capability.grant_id}")
        except Exception:
            # The host can have applied the effect even though the local
            # outcome journal did not record its receipt. Retry only through
            # the same host grant and reconcile this journal event.
            raise EffectUncertainError(
                "host effect receipt could not be journaled; reconcile before retry") from None
        result["event_ref"] = journal_event["event_ref"]
        result["event_duplicate"] = journal_event["duplicate"]
        result["outcome_effect_ref"] = local_effect["effect_ref"]
        result["outcome_effect_duplicate"] = local_effect["duplicate"]
        return result

    def _require_no_competing_uncertain_effect(self, request: Any, *, target: str,
                                               effect_key: str,
                                               action_digest: str) -> None:
        """Fence a new grant while this attempt/target has an unresolved effect.

        The same grant may be retried because the host endpoint is idempotent
        and can return the durable result after a lost response. A different
        grant must not race or silently supersede the unresolved operation.
        """
        from ozagia.core.outcomes.effects import EffectUncertainError

        materialized = self.store.materialize()
        latest_by_key: dict[str, tuple[int, str, str | None, str | None]] = {}

        def consider(key: Any, seq: Any, state: Any, base: Any,
                     digest: Any) -> None:
            if (not isinstance(key, str) or isinstance(seq, bool)
                    or not isinstance(seq, int) or not isinstance(state, str)):
                return
            previous = latest_by_key.get(key)
            if previous is None or seq > previous[0]:
                latest_by_key[key] = (
                    seq, state,
                    base if isinstance(base, str) else None,
                    digest if isinstance(digest, str) else None,
                )

        # The canonical projection is authoritative when present.
        for item in materialized.effects.values():
            payload = item.payload
            if (item.intent_id == request.intent_id
                    and payload.get("attempt_id") == request.attempt_id
                    and payload.get("target") == target):
                receipt = payload.get("observed_receipt")
                recorded_digest = (receipt.get("action_digest")
                                   if isinstance(receipt, Mapping) else None)
                consider(payload.get("effect_key"), item.seq,
                         payload.get("state"), payload.get("expected_base"),
                         recorded_digest)

        # Keep the protocol uncertainty event as a conservative fallback. The
        # adapter attempts the canonical effect record first, but that append
        # can fail while the subsequent audit event succeeds. Ignoring that
        # durable event would allow a new grant to race a possibly applied
        # write. A later receipt event (or canonical effect state) supersedes
        # it by journal sequence.
        for record in materialized.records:
            envelope = record.payload
            kind = envelope.get("kind")
            if kind not in {"dev_manager.effect_uncertain",
                            "dev_manager.effect_receipt"}:
                continue
            data = envelope.get("data")
            if not isinstance(data, Mapping):
                continue
            effect = data.get("effect")
            if not isinstance(effect, Mapping):
                continue
            if (effect.get("intent_id") != request.intent_id
                    or effect.get("attempt_id") != request.attempt_id
                    or effect.get("target") != target):
                continue
            key = data.get("grant_id")
            if not isinstance(key, str):
                key = effect.get("effect_key")
            receipt = effect.get("observed_receipt")
            recorded_digest = (receipt.get("action_digest")
                               if isinstance(receipt, Mapping) else
                               effect.get("action_digest"))
            consider(key, record.seq, effect.get("state"),
                     effect.get("expected_base"), recorded_digest)

        for key, (_seq, state, previous_base, recorded_digest) in latest_by_key.items():
            if state not in {"intended", "uncertain"}:
                continue
            if key != effect_key:
                raise EffectUncertainError(
                    "another grant has an unresolved effect for this target")
            if previous_base != request.expected_base:
                raise EffectUncertainError(
                    "the same grant has an unresolved effect on a different base")
            if recorded_digest is not None and recorded_digest != action_digest:
                raise EffectUncertainError(
                    "the same grant has an unresolved effect for a different action")

    def _record_effect_uncertain(self, request: Any, capability: HostEffectCapability,
                                 action_digest: str, *, reason_code: str,
                                 response: Any = None) -> None:
        """Persist a sanitized uncertainty marker after an ambiguous host result."""
        effect: dict[str, Any] = {
            "intent_id": request.intent_id,
            "attempt_id": request.attempt_id,
            "effect_key": capability.grant_id,
            "state": "uncertain",
            "target": request.target,
            "expected_base": request.expected_base,
            "action_digest": action_digest,
            "grant_epoch": capability.grant_epoch,
            "reason_code": reason_code,
        }
        if isinstance(response, Mapping):
            claim_id = response.get("claim_id")
            binding_digest = response.get("binding_digest")
            if isinstance(claim_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,160}", claim_id):
                effect["claim_id"] = claim_id
            if isinstance(binding_digest, str) and re.fullmatch(r"[0-9a-f]{64}", binding_digest):
                effect["binding_digest"] = binding_digest
            host_effect = response.get("effect")
            if isinstance(host_effect, Mapping):
                for name in ("observed_base", "new_hash"):
                    value = host_effect.get(name)
                    if isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value):
                        effect[name] = value
        payload = {
            "schema": "ozagia.outcomes.dev_manager_effect_uncertain.v1",
            "grant_id": capability.grant_id,
            "effect": effect,
        }
        suffix = hashlib.sha256(
            f"{capability.grant_id}:{reason_code}".encode("utf-8")).hexdigest()
        # Keep the canonical effect projection in sync with the protocol
        # audit event. A malformed/lost host receipt can follow a real write,
        # so omitting this row would make effect_status look empty.
        receipt = {
            "grant_epoch": capability.grant_epoch,
            "action_digest": action_digest,
            "reason_code": reason_code,
        }
        for name in ("claim_id", "binding_digest", "observed_base", "new_hash"):
            if name in effect:
                receipt[name] = effect[name]
        try:
            self.store.record_effect(
                request.intent_id, request.attempt_id, capability.grant_id,
                state_name="uncertain", target=_target_token(request.target),
                expected_base=request.expected_base, observed_receipt=receipt,
                detail="host effect outcome is uncertain",
                actor="dev_manager_adapter",
                idempotency_key=f"devmgr-effect-uncertain-{suffix}")
        except Exception:
            # A missing canonical row is serious, but the protocol event is
            # still useful evidence and must be attempted independently.
            pass
        try:
            self.store.append_event(
                request.intent_id, "dev_manager.effect_uncertain", payload,
                actor="dev_manager_adapter",
                idempotency_key=f"devmgr-event-uncertain-{suffix}")
        except Exception:
            # Keep the uncertainty classification even if local audit storage
            # is unavailable; never turn this into permission to retry.
            return

    def _record_effect_refused(self, request: Any, capability: HostEffectCapability,
                               action_digest: str) -> None:
        """Persist a typed pre-effect host refusal without exposing host detail."""
        state = self.store.materialize()
        prior = sorted(
            (item for item in state.effects.values()
             if item.intent_id == request.intent_id
             and item.payload.get("effect_key") == capability.grant_id),
            key=lambda item: item.seq)
        if prior and prior[-1].payload.get("state") == "intended":
            record = prior[-1]
            payload = record.payload
            try:
                self.store.record_effect(
                    request.intent_id, request.attempt_id, capability.grant_id,
                    state_name="failed", target=request.target,
                    expected_base=request.expected_base,
                    observed_receipt={
                        "grant_epoch": capability.grant_epoch,
                        "action_digest": action_digest,
                        "reason_code": "host_refused_before_effect",
                    },
                    lease_generation=payload.get("lease_generation"),
                    revision_hash=payload.get("revision_hash"),
                    detail="host refused before applying the effect",
                    actor="dev_manager_adapter",
                    idempotency_key=(
                        f"devmgr-effect:{capability.grant_id}:failed"),
                )
            except Exception:
                # Keep the unresolved intended fence if we cannot durably
                # record a definitive failure.
                pass
        payload = {
            "schema": "ozagia.outcomes.dev_manager_effect_refusal.v1",
            "grant_id": capability.grant_id,
            "effect": {
                "intent_id": request.intent_id,
                "attempt_id": request.attempt_id,
                "effect_key": capability.grant_id,
                "state": "refused",
                "target": request.target,
                "expected_base": request.expected_base,
                "action_digest": action_digest,
                "grant_epoch": capability.grant_epoch,
                "reason_code": "host_refused_before_effect",
            },
        }
        key = "devmgr-effect-refused-" + hashlib.sha256(
            capability.grant_id.encode("utf-8")).hexdigest()
        try:
            self.store.append_event(
                request.intent_id, "dev_manager.effect_refused", payload,
                actor="dev_manager_adapter", idempotency_key=key)
        except Exception:
            # Preserve the definitive refusal classification if local journaling
            # is unavailable; this cannot turn a host refusal into retry safety.
            return


def _mapping(value: Any, name: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise BindingError(f"{name} must be an object")
    return value


def _required(mapping: Mapping[str, Any], key: str, name: str) -> Any:
    value = mapping.get(key)
    if not isinstance(value, str) or not value.strip():
        raise BindingError(f"{name}.{key} is required")
    return value


def validate_binding(binding: Mapping[str, Any], *,
                     current_revision_hash: str,
                     current_repository_revision: str,
                     expected_attempt_id: str,
                     expected_task_id: str,
                     expected_component_id: str,
                     required_operation: str = "outcomes.read",
                     require_effect_fields: bool = False) -> dict[str, Any]:
    """Validate one read-only intent/work/project/workspace snapshot.

    The expected current revisions are supplied independently by the caller's
    trusted, current snapshot.  A mismatch fails closed.  The returned value
    contains only the validated identifiers and pinned revision tokens.
    """
    root = _mapping(binding, "binding")
    if root.get("schema") != CONTRACT_SCHEMA:
        raise BindingError(f"schema must be {CONTRACT_SCHEMA!r}")

    intent = _mapping(root.get("intent"), "intent")
    intent_id = _required(intent, "intent_id", "intent")
    revision = _required(intent, "revision_hash", "intent")
    if revision != current_revision_hash:
        raise BindingError("intent revision is stale")

    work = _mapping(root.get("work_item"), "work_item")
    work_id = _required(work, "work_id", "work_item")
    task_id = _required(work, "task_id", "work_item")
    if task_id != expected_task_id:
        raise BindingError("work item task does not match the selected task")
    attempt_id = _required(work, "attempt_id", "work_item")
    if attempt_id != expected_attempt_id:
        raise BindingError("work item attempt does not match the selected attempt")
    if _required(work, "intent_id", "work_item") != intent_id:
        raise BindingError("work item belongs to a different intent")
    if _required(work, "revision_hash", "work_item") != revision:
        raise BindingError("work item revision is stale")

    project = _mapping(root.get("project"), "project")
    project_id = _required(project, "project_id", "project")
    if project.get("registered") is not True:
        raise BindingError("project is not registered")

    workspace = _mapping(root.get("workspace"), "workspace")
    workspace_id = _required(workspace, "workspace_id", "workspace")
    repository_id = _required(workspace, "repository_id", "workspace")
    component_id = _required(workspace, "component_id", "workspace")
    if component_id != expected_component_id:
        raise BindingError("workspace component does not match the selected component")
    if workspace.get("registered") is not True:
        raise BindingError("workspace is not registered")
    if workspace.get("project_id") != project_id:
        raise BindingError("workspace is not mapped to this project")
    repository_revision = _required(
        workspace, "repository_revision", "workspace")
    if repository_revision != current_repository_revision:
        raise BindingError("repository revision is stale")

    authority = _mapping(root.get("authority"), "authority")
    _required(authority, "principal", "authority")
    decision_id = _required(authority, "decision_id", "authority")
    safe_decision_id = decision_id.strip()
    if (len(safe_decision_id) > 128 or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9._~-]{0,127}", safe_decision_id)):
        raise BindingError("authority decision reference is invalid")
    if _required(authority, "intent_id", "authority") != intent_id:
        raise BindingError("authority is bound to a different intent")
    if authority.get("visible") is not True:
        raise BindingError("binding is not visible to the principal")
    if authority.get("authorized") is not True:
        raise BindingError("read-only operation is not authorized")
    if authority.get("revoked") is not False:
        raise BindingError("authority is revoked or its status is unknown")
    if required_operation not in ("outcomes.read", "outcomes.apply"):
        raise BindingError("unsupported authority operation")
    if authority.get("operation") != required_operation:
        raise BindingError("authority is not scoped to the required operation")
    if authority.get("intent_revision_hash") != revision:
        raise BindingError("authority is bound to a different intent revision")
    if authority.get("project_id") != project_id:
        raise BindingError("authority is bound to a different project")
    if authority.get("workspace_id") != workspace_id:
        raise BindingError("authority is bound to a different workspace")

    effect_values: dict[str, Any] = {}
    if require_effect_fields:
        checked_at = _safe_timestamp(authority.get("checked_at"))
        expires_at = _safe_timestamp(authority.get("expires_at"))
        policy_version = authority.get("policy_version")
        dirty_state_digest = workspace.get("dirty_state_digest")
        source_binding_digest = workspace.get("source_binding_digest")
        root_path = workspace.get("root")
        allowed_targets = authority.get("allowed_targets")
        now = datetime.now(timezone.utc)
        if (checked_at is None or expires_at is None
                or not isinstance(policy_version, str) or not policy_version.strip()
                or not isinstance(root_path, str) or not root_path
                or not isinstance(dirty_state_digest, str)
                or not re.fullmatch(r"[0-9a-f]{64}", dirty_state_digest)
                or not isinstance(source_binding_digest, str)
                or not re.fullmatch(r"[0-9a-f]{64}", source_binding_digest)
                or not isinstance(allowed_targets, list)):
            raise BindingError("effect authority lacks current scope metadata")
        checked = datetime.fromisoformat(checked_at)
        expiry = datetime.fromisoformat(expires_at)
        if checked > now or (now - checked).total_seconds() > 120:
            raise BindingError("effect authority check is not current")
        if expiry <= now:
            raise BindingError("effect authority has expired")
        safe_targets = [_target_token(item) for item in allowed_targets]
        effect_values = {
            "dirty_state_digest": dirty_state_digest,
            "source_binding_digest": source_binding_digest,
            "policy_version": policy_version,
            "authority_expires_at": expires_at,
            "workspace_root": str(Path(root_path).resolve()),
            "allowed_targets": safe_targets,
        }

    return {
        "schema": CONTRACT_SCHEMA,
        "intent_id": intent_id,
        "revision_hash": revision,
        "work_id": work_id,
        "task_id": task_id,
        "attempt_id": attempt_id,
        "project_id": project_id,
        "repository_id": repository_id,
        "workspace_id": workspace_id,
        "component_id": component_id,
        "repository_revision": repository_revision,
        "authority_decision_id": safe_decision_id,
        **effect_values,
    }


def resolve_and_pin_host_work(store: Any, resolver: Any, intent_id: str, *,
                              task_id: str, attempt_id: str,
                              component_id: str,
                              repository_revision: str) -> DevManagerWorkPin:
    """Resolve host context against the canonical local revision and journal a pin.

    The host snapshot is validated before the pin event is appended. The event
    is durable before a caller dispatches work; it is not an authorization or
    approval verdict and cannot be supplied by task code as a substitute for
    host authority.
    """
    if not callable(getattr(resolver, "resolve_verified", None)) \
            or not callable(getattr(store, "inspect", None)):
        raise AdapterConfigurationError("host resolver and outcome store are required")
    local = store.inspect(intent_id)
    revision_hash = local["intent"]["revision_hash"]
    verified = getattr(resolver, "resolve_verified", None)
    if not callable(verified):
        raise AdapterConfigurationError(
            "an authenticated signed host resolver is required")
    binding, signed_envelope = verified(intent_id)
    if not isinstance(signed_envelope, Mapping):
        raise BindingError("host binding envelope is unavailable")
    verification_key = getattr(store, "host_binding_verification_key", None)
    if not isinstance(verification_key, bytes):
        raise AdapterConfigurationError(
            "trusted host binding verification key is required")
    from ozagia.core.outcomes.store import _verify_pinned_envelope
    signed_binding = _verify_pinned_envelope(
        signed_envelope, intent_id, verification_key,
        store._now(None) if callable(getattr(store, "_now", None)) else 0)
    if binding != signed_binding:
        raise BindingError("host binding does not match signed envelope")
    validated = validate_binding(
        binding, current_revision_hash=revision_hash,
        current_repository_revision=repository_revision,
        expected_attempt_id=attempt_id, expected_task_id=task_id,
        expected_component_id=component_id,
        required_operation="outcomes.apply")
    pin = DevManagerWorkPin(
        intent_id=validated["intent_id"], revision_hash=validated["revision_hash"],
        task_id=validated["task_id"], work_id=validated["work_id"],
        attempt_id=validated["attempt_id"], project_id=validated["project_id"],
        repository_id=validated["repository_id"], workspace_id=validated["workspace_id"],
        component_id=validated["component_id"],
        repository_revision=validated["repository_revision"])
    store.append_event(
        intent_id, "dev_manager.work_bound",
        {"schema": "ozagia.outcomes.dev_manager_work_pin.v1",
         "pin": {"intent_id": pin.intent_id, "work_id": pin.work_id,
                 "attempt_id": pin.attempt_id,
                 "revision_hash": pin.revision_hash}},
        actor="dev_manager_adapter", expected_revision_hash=revision_hash)
    event = store.append_event(
        intent_id, "dev_manager.work_pinned",
        {"schema": "ozagia.outcomes.dev_manager_work_pin.v1",
         "pin": pin.as_expected(),
         "signed_envelope": signed_envelope,
         "verification_key_id": getattr(resolver, "verification_key_id", None)},
        actor="dev_manager_adapter",
        expected_revision_hash=revision_hash)
    return DevManagerWorkPin(**{**pin.__dict__,
                                "pin_ref": event.get("event_ref")
                                or event.get("record_id")})
