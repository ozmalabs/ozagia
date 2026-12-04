"""Disposable SSH JSON backend for fenced Stage 5 integration tests.

This adapter is deliberately restricted to host 192.168.40.19 and the single
``issue.json`` file inside a random ``/tmp/ozagia-project-<token>`` sandbox.
The coordinator OutcomeStore remains the canonical workflow journal. The
remote worker keeps a tiny per-effect receipt under the same sandbox lock so
an uncertain SSH call can be reconciled without blindly replaying a write.
"""
from __future__ import annotations

import json
import re
from typing import Any, Mapping

from ozagia.core import contracts as C
from ozagia.core.outcomes import records as R
from ozagia.core.outcomes.backend_effects import (
    BackendEffectRequest,
    effect_records,
    prepare_backend_effect,
)
from ozagia.core.outcomes.errors import (
    OutcomeConflictError,
    OutcomeStaleError,
    OutcomeValidationError,
)
from ozagia.core.outcomes.effects import EffectUncertainError
from ozagia.core.outcomes.store import OutcomeStore
from ozagia.integrations.outcomes.backend_adapter import _local_principal
from ozagia.integrations.outcomes.ssh_executor import (
    SSHExecutor,
    SSHExecutorError,
)

_TOKEN_RE = re.compile(r"[0-9a-f]{32}\Z")
_REMOTE_PATH_RE = re.compile(r"/tmp/ozagia-worker-[A-Za-z0-9_-]{8,64}/worker\.py\Z")


class SSHJsonBackendAdapter:
    """CAS-write one JSON file in a disposable remote project sandbox."""

    def __init__(self, target: str, remote_program: str, project_token: str, *,
                 timeout_s: float = 30.0, ssh_executable: str = "ssh") -> None:
        host = target.rsplit("@", 1)[-1]
        if host != "192.168.40.19":
            raise OutcomeValidationError(
                "SSH backend target is restricted to 192.168.40.19")
        if not _REMOTE_PATH_RE.fullmatch(remote_program):
            raise OutcomeValidationError("remote worker path is invalid")
        if not _TOKEN_RE.fullmatch(project_token):
            raise OutcomeValidationError("remote project token is invalid")
        self.target = target
        self.remote_program = remote_program
        self.project_token = project_token
        self.timeout_s = timeout_s
        self.ssh_executable = ssh_executable

    def _executor(self, task: Mapping[str, Any], attempt: Mapping[str, Any], *,
                  cancel_event: Any = None) -> dict[str, Any]:
        executor = SSHExecutor(
            self.target, self.remote_program,
            task_for_attempt=lambda _attempt: dict(task),
            timeout_s=self.timeout_s, ssh_executable=self.ssh_executable)
        try:
            context = dict(attempt)
            if cancel_event is not None:
                context["cancel_event"] = cancel_event
            result = executor(context)
        except SSHExecutorError as exc:
            raise EffectUncertainError(
                "remote backend operation is uncertain; reconcile before retry") from exc
        if result.outcome not in {"succeeded", "cancelled"} or not isinstance(result.detail, str):
            raise EffectUncertainError("remote backend returned no typed receipt")
        try:
            receipt = json.loads(result.detail)
        except (TypeError, json.JSONDecodeError):
            raise EffectUncertainError("remote backend receipt is malformed") from None
        if (isinstance(receipt, dict) and set(receipt) == {
                "state", "lease_generation", "worker_ref"}
                and receipt.get("state") == "fenced"):
            if (receipt["lease_generation"] != context.get("lease_generation")
                    or receipt["worker_ref"] != context.get("worker_ref")):
                raise EffectUncertainError("remote generation fence receipt mismatches")
            return receipt
        if not isinstance(receipt, dict) or set(receipt) != {
                "state", "request_digest", "expected_base", "observed_revision",
                "new_revision", "target", "cancelled"}:
            raise EffectUncertainError("remote backend receipt fields are invalid")
        if receipt["target"] != "issue.json" or receipt["state"] not in {
                "applied", "no_write", "cas_conflict"}:
            raise EffectUncertainError("remote backend receipt is unsupported")
        if not isinstance(receipt["cancelled"], bool):
            raise EffectUncertainError("remote cancellation receipt is invalid")
        if result.outcome == "cancelled":
            if (receipt["state"] != "no_write" or not receipt["cancelled"]
                    or receipt["observed_revision"] != receipt["expected_base"]
                    or receipt["new_revision"] is not None):
                raise EffectUncertainError("remote cancellation receipt is inconsistent")
        elif receipt["cancelled"]:
            raise EffectUncertainError("remote receipt mislabeled cancellation")
        for name in ("request_digest", "expected_base", "observed_revision"):
            value = receipt[name]
            if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
                raise EffectUncertainError("remote backend receipt digest is invalid")
        if receipt["new_revision"] is not None and (
                not isinstance(receipt["new_revision"], str)
                or not re.fullmatch(r"[0-9a-f]{64}", receipt["new_revision"])):
            raise EffectUncertainError("remote backend new digest is invalid")
        return receipt

    def fence_generation(self, store: OutcomeStore, intent_id: str,
                         attempt_id: str, mapping_id: str,
                         mapping_revision: int, link_id: str,
                         replacement_worker_ref: str,
                         lease_generation: int) -> dict[str, Any]:
        """Durably fence the replacement lease before local handoff admission."""
        state = store.materialize()
        attempt = state.attempts.get(attempt_id)
        mapping = state.backend_mappings.get(mapping_id)
        if (attempt is None or attempt.intent_id != intent_id
                or attempt.state != "running" or mapping is None
                or mapping.intent_id != intent_id
                or mapping.payload.get("backend_id")
                != f"ssh-json-192.168.40.19-{self.project_token}"
                or mapping.payload.get("backend_ref") != "issue.json"
                or mapping.payload.get("mapping_revision") != mapping_revision
                or attempt.lease_generation is None
                or lease_generation != attempt.lease_generation + 1):
            raise OutcomeStaleError("SSH lease fence does not match current assignment")
        context = _attempt_context(attempt)
        context["worker_ref"] = R.identifier(
            replacement_worker_ref, "replacement_worker_ref")
        context["lease_generation"] = lease_generation
        task = {
            "operation": "fence_generation",
            "project_token": self.project_token,
            "mapping_id": mapping_id,
            "backend_ref": "issue.json",
            "mapping_revision": mapping_revision,
            "link_id": R.identifier(link_id, "link_id"),
            "previous_worker_ref": attempt.worker_ref,
            "previous_generation": attempt.lease_generation,
        }
        return self._executor(task, context)

    @staticmethod
    def _finalize_pending_cancellation(
            store: OutcomeStore, intent_id: str, attempt_id: str,
            effect_key: str, *, actor: str | None,
            now_ms: int | None) -> dict[str, Any] | None:
        """Finalize the exact cancellation request after its effect receipt.

        The durable request is written before the cancellation event is
        signalled. This helper runs only after the canonical effect receipt is
        terminal, so ordinary work interruption and scope revocation retain
        their existing unresolved-effect fences. Re-running after a reopen is
        safe because finalization is journal-idempotent.
        """
        state = store.materialize()
        pending = [
            request for request in state.cancellation_requests.values()
            if request.intent_id == intent_id
            and request.payload.get("attempt_id") == attempt_id
            and request.payload.get("effect_key") == effect_key
            and request.payload.get("status") == "pending"
        ]
        if not pending:
            return None
        if len(pending) != 1:
            raise EffectUncertainError(
                "multiple pending cancellation requests match this effect")
        return store.finalize_work_cancellation(
            intent_id, pending[0].record_id, actor=actor, now_ms=now_ms)

    @staticmethod
    def _request_digest(mapping: str, backend_ref: str, mapping_revision: int,
                        link: str, payload: Mapping[str, Any]) -> str:
        return C.content_hash({
            "schema": "ozagia.backend-effect.v1",
            "mapping_id": mapping,
            "backend_ref": backend_ref,
            "mapping_revision": mapping_revision,
            "link_id": link,
            "request": payload,
        })

    def apply(self, store: OutcomeStore, intent_id: str, attempt_id: str,
              mapping_id: str, mapping_revision: int, link_id: str,
              effect_key: str, document: Mapping[str, Any], *,
              lease_generation: int | str | None = None,
              actor: str | None = None, now_ms: int | None = None,
              cancel_event: Any = None) -> dict[str, Any]:
        intent = R.identifier(intent_id, "intent_id")
        attempt = R.identifier(attempt_id, "attempt_id")
        mapping = R.identifier(mapping_id, "mapping_id")
        link = R.identifier(link_id, "link_id")
        effect = R.text(effect_key, "effect_key", limit=R.MAX_REF)
        mapping_version = R.integer(mapping_revision, "mapping_revision", minimum=1)
        if not isinstance(document, Mapping):
            raise OutcomeValidationError("document must be a JSON object")
        normalized = R.canonical_payload(document, "document")
        request = {"operation": "replace_json", "document": normalized,
                   "project_token": self.project_token}
        state = store.materialize()
        state.intent(intent)
        mapping_state = state.backend_mappings.get(mapping)
        if mapping_state is None or mapping_state.intent_id != intent:
            raise OutcomeValidationError("backend mapping does not exist")
        if (mapping_state.payload.get("backend_id")
                != f"ssh-json-192.168.40.19-{self.project_token}"
                or mapping_state.payload.get("backend_ref") != "issue.json"):
            raise OutcomeStaleError("mapping is not bound to this disposable SSH backend")
        expected_base = mapping_state.payload.get("backend_revision")
        if not isinstance(expected_base, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_base):
            raise OutcomeValidationError("backend revision must be a lowercase SHA-256")
        digest = self._request_digest(mapping, "issue.json", mapping_version, link, request)
        prior = effect_records(store, intent, effect)
        if prior:
            latest = prior[-1]
            receipt = latest.get("observed_receipt") or {}
            if receipt.get("request_digest") != digest:
                raise OutcomeConflictError("effect key is already used by another request")
            if latest.get("state") == "applied":
                cancellation = self._finalize_pending_cancellation(
                    store, intent, attempt, effect, actor=actor,
                    now_ms=now_ms)
                return {"intent_id": intent, "effect_key": effect,
                        "state": "applied", "duplicate": True,
                        "backend_revision": receipt.get("new_backend_revision"),
                        "cancellation": cancellation}
            raise EffectUncertainError("backend effect exists; reconcile before retry")
        prepared = prepare_backend_effect(
            store, BackendEffectRequest(
                intent, attempt, mapping, "issue.json", mapping_version,
                request, effect, link, lease_generation=lease_generation),
            actor=actor, now_ms=now_ms)
        current = store.materialize()
        current_attempt = current.attempts.get(attempt)
        current_mapping = current.backend_mappings.get(mapping)
        current_link = current.project_links.get(link)
        current_scope = current.project_scopes.get(link)
        effect_record = current.effects.get(prepared["effect_ref"])
        if (current_attempt is None or current_attempt.state != "running"
                or current_attempt.lease_generation != prepared["record"]["payload"].get("lease_generation")
                or current.intent(intent).current_revision.revision_hash
                != current_attempt.revision_hash
                or current_mapping is None
                or current_mapping.payload.get("mapping_revision") != mapping_version
                or current_mapping.payload.get("backend_ref") != "issue.json"
                or current_link is None or current_link.intent_id != intent
                or current_link.payload.get("project_id") != current_mapping.payload.get("project_id")
                or current_scope is None
                or current_scope.payload.get("principal") != _local_principal()
                or "write" not in current_scope.payload.get("capabilities", ())
                or effect_record is None):
            raise OutcomeStaleError("SSH backend scope or mapping changed before write")
        scope_receipt = effect_record.payload.get("observed_receipt") or {}
        if (scope_receipt.get("link_id") != link
                or scope_receipt.get("scope_ref") != current_scope.payload.get("scope_ref")
                or scope_receipt.get("scope_epoch") != current_scope.payload.get("epoch")):
            raise OutcomeStaleError("SSH backend write scope changed before write")
        identity = _attempt_context(current_attempt)
        task = {**request, "request_digest": digest,
                "expected_base": expected_base,
                "mapping_id": mapping, "backend_ref": "issue.json",
                "mapping_revision": mapping_version, "link_id": link}
        remote = self._executor(task, identity, cancel_event=cancel_event)
        if remote["request_digest"] != digest or remote["expected_base"] != expected_base:
            raise EffectUncertainError("remote receipt does not match the prepared request")
        if remote["state"] == "applied":
            new_revision = remote["new_revision"]
            if new_revision is None or remote["observed_revision"] != new_revision:
                raise EffectUncertainError("remote applied receipt is inconsistent")
            try:
                result = store.complete_backend_effect(
                    intent, attempt, effect, mapping,
                    mapping_revision=mapping_version, link_id=link,
                    scope_ref=scope_receipt["scope_ref"],
                    scope_epoch=scope_receipt["scope_epoch"],
                    principal=_local_principal(), expected_backend_revision=expected_base,
                    state_name="applied",
                    observed_receipt={**scope_receipt,
                        "observed_backend_revision": expected_base,
                        "new_backend_revision": new_revision,
                        "document_sha256": new_revision,
                        "verification": "ssh_sandbox_locked_receipt"},
                    new_backend_revision=new_revision, actor=actor,
                    idempotency_key=f"backend-terminal-{effect}-applied", now_ms=now_ms)
            except Exception:
                raise EffectUncertainError(
                    "remote write completed but its coordinator receipt is unresolved") from None
            cancellation = self._finalize_pending_cancellation(
                store, intent, attempt, effect, actor=actor, now_ms=now_ms)
            return {"intent_id": intent, "effect_key": effect, "state": "applied",
                    "duplicate": result.get("duplicate", False),
                    "backend_revision": new_revision,
                    "mapping_revision": result.get("mapping_revision"),
                    "cancellation": cancellation}
        result = self._complete_failure(
            store, intent, attempt, mapping, mapping_version, link, effect,
            expected_base, scope_receipt, remote, actor=actor, now_ms=now_ms,
            reconciliation=False)
        cancellation = self._finalize_pending_cancellation(
            store, intent, attempt, effect, actor=actor, now_ms=now_ms)
        if cancellation is not None:
            result["cancellation"] = cancellation
        if remote.get("cancelled") is True:
            result["state"] = "cancelled"
            result["effect_state"] = "failed"
            result["resolution"] = "no_write"
        return result

    def reconcile(self, store: OutcomeStore, intent_id: str, attempt_id: str,
                  mapping_id: str, mapping_revision: int, link_id: str,
                  effect_key: str, document: Mapping[str, Any], *,
                  actor: str | None = None, now_ms: int | None = None) -> dict[str, Any]:
        intent = R.identifier(intent_id, "intent_id")
        attempt = R.identifier(attempt_id, "attempt_id")
        mapping = R.identifier(mapping_id, "mapping_id")
        link = R.identifier(link_id, "link_id")
        effect = R.text(effect_key, "effect_key", limit=R.MAX_REF)
        mapping_version = R.integer(mapping_revision, "mapping_revision", minimum=1)
        if not isinstance(document, Mapping):
            raise OutcomeValidationError("document must be a JSON object")
        normalized = R.canonical_payload(document, "document")
        request = {"operation": "replace_json", "document": normalized,
                   "project_token": self.project_token}
        state = store.materialize()
        state.intent(intent)
        mapping_state = state.backend_mappings.get(mapping)
        if mapping_state is None or mapping_state.intent_id != intent:
            raise OutcomeValidationError("backend mapping does not exist")
        if mapping_state.payload.get("backend_ref") != "issue.json":
            raise OutcomeStaleError("mapping target is not the disposable JSON document")
        expected_base = mapping_state.payload.get("backend_revision")
        if not isinstance(expected_base, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_base):
            raise OutcomeValidationError("backend revision must be a lowercase SHA-256")
        digest = self._request_digest(mapping, "issue.json", mapping_version, link, request)
        prior = effect_records(store, intent, effect)
        if not prior:
            raise OutcomeValidationError("no prepared SSH backend effect exists")
        prepared = prior[-1]
        stored = prepared.get("observed_receipt") or {}
        if (stored.get("request_digest") != digest
                or prepared.get("attempt_id") != attempt):
            raise OutcomeConflictError("reconciliation differs from the prepared request")
        if prepared.get("state") in {"applied", "failed"}:
            cancellation = self._finalize_pending_cancellation(
                store, intent, attempt, effect, actor=actor, now_ms=now_ms)
            return {"intent_id": intent, "effect_key": effect,
                    "state": prepared.get("state"), "duplicate": True,
                    "cancellation": cancellation}
        if prepared.get("state") not in {"intended", "uncertain"}:
            raise OutcomeConflictError("SSH backend effect is not unresolved")
        if mapping_state.payload.get("mapping_revision") != mapping_version:
            raise OutcomeStaleError("backend mapping changed before reconciliation")
        attempt_state = state.attempts.get(attempt)
        if attempt_state is None:
            raise OutcomeValidationError("prepared attempt does not exist")
        task = {"operation": "reconcile_json", "document": normalized,
                "project_token": self.project_token,
                "request_digest": digest, "expected_base": expected_base,
                "mapping_id": mapping, "backend_ref": "issue.json",
                "mapping_revision": mapping_version, "link_id": link}
        remote = self._executor(task, _attempt_context(attempt_state))
        if remote["request_digest"] != digest or remote["expected_base"] != expected_base:
            raise EffectUncertainError("remote reconciliation receipt is inconsistent")
        if remote["state"] == "applied":
            new_revision = remote["new_revision"]
            if new_revision is None or remote["observed_revision"] != new_revision:
                raise EffectUncertainError("remote applied receipt is inconsistent")
            result = store.complete_backend_effect(
                intent, attempt, effect, mapping,
                mapping_revision=mapping_version, link_id=link,
                scope_ref=stored["scope_ref"], scope_epoch=stored["scope_epoch"],
                principal=_local_principal(), expected_backend_revision=expected_base,
                state_name="applied", observed_receipt={**stored,
                    "observed_backend_revision": expected_base,
                    "new_backend_revision": new_revision,
                    "document_sha256": new_revision,
                    "verification": "ssh_sandbox_reconciliation"},
                new_backend_revision=new_revision, reconciliation=True,
                actor=actor,
                idempotency_key=f"backend-terminal-{effect}-applied",
                now_ms=now_ms)
            cancellation = self._finalize_pending_cancellation(
                store, intent, attempt, effect, actor=actor, now_ms=now_ms)
            return {"intent_id": intent, "effect_key": effect,
                    "state": "applied", "resolution": "observed_applied",
                    "duplicate": result.get("duplicate", False),
                    "backend_revision": new_revision,
                    "mapping_revision": result.get("mapping_revision"),
                    "cancellation": cancellation}
        result = self._complete_failure(
            store, intent, attempt, mapping, mapping_version, link, effect,
            expected_base, stored, remote, actor=actor, now_ms=now_ms,
            reconciliation=True)
        cancellation = self._finalize_pending_cancellation(
            store, intent, attempt, effect, actor=actor, now_ms=now_ms)
        if cancellation is not None:
            result["cancellation"] = cancellation
        return result

    @staticmethod
    def _complete_failure(store: OutcomeStore, intent: str, attempt: str,
                          mapping: str, mapping_revision: int, link: str,
                          effect: str,
                          expected_base: str, scope_receipt: Mapping[str, Any],
                          remote: Mapping[str, Any], *, actor: str | None,
                          now_ms: int | None,
                          reconciliation: bool) -> dict[str, Any]:
        state = remote["state"]
        observed = remote["observed_revision"]
        receipt = {**scope_receipt,
                   "expected_backend_revision": expected_base,
                   "observed_backend_revision": observed,
                   "verification": "ssh_sandbox_locked_receipt"}
        if state == "no_write":
            if observed != expected_base:
                raise EffectUncertainError("remote no-write receipt changed the base")
            result = store.complete_backend_effect(
                intent, attempt, effect, mapping,
                mapping_revision=mapping_revision, link_id=link,
                scope_ref=scope_receipt["scope_ref"],
                scope_epoch=scope_receipt["scope_epoch"],
                principal=_local_principal(), expected_backend_revision=expected_base,
                state_name="failed", observed_receipt=receipt, no_write=True,
                reconciliation=reconciliation, actor=actor,
                idempotency_key=f"backend-terminal-{effect}-no-write",
                now_ms=now_ms)
            return {"intent_id": intent, "effect_key": effect,
                    "state": "failed", "resolution": "no_write",
                    "duplicate": result.get("duplicate", False)}
        if state != "cas_conflict" or observed == expected_base:
            raise EffectUncertainError("remote CAS conflict receipt is inconsistent")
        result = store.complete_backend_effect(
            intent, attempt, effect, mapping,
            mapping_revision=mapping_revision, link_id=link,
            scope_ref=scope_receipt["scope_ref"],
            scope_epoch=scope_receipt["scope_epoch"],
            principal=_local_principal(), expected_backend_revision=expected_base,
            state_name="failed", observed_receipt=receipt,
            conflict_receipt={"observed_backend_revision": observed,
                              "observed_backend_ref": "issue.json",
                              "verification": "ssh_sandbox_cas_conflict",
                              "detail": "remote base mismatch; document preserved"},
            reconciliation=reconciliation, actor=actor,
            idempotency_key=f"backend-terminal-{effect}-failed",
            now_ms=now_ms)
        return {"intent_id": intent, "effect_key": effect,
                "state": "failed", "resolution": "cas_conflict",
                "duplicate": result.get("duplicate", False)}


def _attempt_context(attempt: Any) -> dict[str, Any]:
    return {"intent_id": attempt.intent_id, "work_id": attempt.work_id,
            "attempt_id": attempt.attempt_id, "revision_hash": attempt.revision_hash,
            "lease_generation": attempt.lease_generation,
            "worker_ref": attempt.worker_ref or "ssh:SFFPC"}
