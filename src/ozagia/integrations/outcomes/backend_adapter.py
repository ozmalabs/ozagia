"""Local JSON project backend adapter with explicit compare-and-swap.

The adapter is a testable first project backend, not a remote provider. Its
filesystem is a deliberately separate project data plane; workflow history
remains solely in OutcomeStore. Cooperating writers serialize through a lock
under the OutcomeStore state directory. A final digest check preserves edits
observed before replacement, but an uncooperative writer can still race in the
small interval between that check and ``os.replace``.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Mapping

from ozagia.edit import txn
from ozagia.core.outcomes import records as R
from ozagia.core import contracts as C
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


class LocalJsonBackendAdapter:
    """Replace one JSON backend document under a revision precondition.

    ``backend_ref`` is a relative path under ``backend_root``. The mapping's
    ``backend_revision`` must be the lowercase SHA-256 of the current bytes.
    Requests use ``{"operation": "replace_json", "document": ...}``; there
    is no text patch fallback.
    """

    def __init__(self, backend_root: str | Path) -> None:
        self.backend_root = Path(backend_root).resolve()
        self.backend_root.mkdir(parents=True, exist_ok=True)

    def apply(self, store: OutcomeStore, intent_id: str, attempt_id: str,
              mapping_id: str, mapping_revision: int, link_id: str,
              effect_key: str, document: Mapping[str, Any], *,
              lease_generation: int | str | None = None,
              actor: str | None = None,
              now_ms: int | None = None) -> dict[str, Any]:
        mapping_key = R.identifier(mapping_id, "mapping_id")
        with self._writer_lock(store, mapping_key):
            return self._apply_locked(
                store, intent_id, attempt_id, mapping_key, mapping_revision,
                link_id, effect_key, document,
                lease_generation=lease_generation, actor=actor, now_ms=now_ms)

    def _apply_locked(self, store: OutcomeStore, intent_id: str, attempt_id: str,
              mapping_id: str, mapping_revision: int, link_id: str,
              effect_key: str, document: Mapping[str, Any], *,
              lease_generation: int | str | None = None,
              actor: str | None = None,
              now_ms: int | None = None) -> dict[str, Any]:
        """Apply a complete JSON document after journaling effect intent."""
        intent = R.identifier(intent_id, "intent_id")
        attempt = R.identifier(attempt_id, "attempt_id")
        mapping_key = R.identifier(mapping_id, "mapping_id")
        link = R.identifier(link_id, "link_id")
        effect = R.text(effect_key, "effect_key", limit=R.MAX_REF)
        if not isinstance(document, Mapping):
            raise OutcomeValidationError("document must be a JSON object")
        normalized_document = R.canonical_payload(document, "document")
        request_payload = {"operation": "replace_json",
                           "document": normalized_document}
        state = store.materialize()
        state.intent(intent)
        mapping = state.backend_mappings.get(mapping_key)
        if mapping is None or mapping.intent_id != intent:
            raise OutcomeValidationError("backend mapping does not exist")
        backend_ref = mapping.payload.get("backend_ref")
        target = self._target(backend_ref)
        expected_backend_revision = mapping.payload.get("backend_revision")
        self._validate_revision(expected_backend_revision)
        self._validate_existing_document(target)
        request_digest = C.content_hash({
            "schema": "ozagia.backend-effect.v1",
            "mapping_id": mapping_key,
            "backend_ref": backend_ref,
            "mapping_revision": mapping_revision,
            "link_id": link,
            "request": request_payload,
        })
        prior = effect_records(store, intent, effect)
        if prior:
            latest = prior[-1]
            prior_receipt = latest.get("observed_receipt") or {}
            if prior_receipt.get("request_digest") != request_digest:
                raise OutcomeConflictError(
                    "effect key is already used by another backend request")
            if latest.get("state") == "applied":
                return {"intent_id": intent, "effect_key": effect,
                        "state": "applied", "duplicate": True,
                        "backend_ref": backend_ref,
                        "backend_revision": prior_receipt.get("new_backend_revision"),
                        "effect_ref": latest.get("record_id"),
                        "mapping_revision": state.backend_mappings[
                            mapping_key].payload.get("mapping_revision")}
            if latest.get("state") in {"intended", "uncertain"}:
                raise EffectUncertainError(
                    "the backend effect already exists and needs reconciliation")
            raise OutcomeStaleError(
                "the backend effect already has a terminal non-applied receipt")

        fenced = prepare_backend_effect(
            store,
            BackendEffectRequest(
                intent, attempt, mapping_key, backend_ref, mapping_revision,
                request_payload, effect, link,
                lease_generation=lease_generation),
            actor=actor, now_ms=now_ms)
        if fenced.get("duplicate"):
            if fenced.get("state") == "applied":
                return {"intent_id": intent, "effect_key": effect,
                        "state": "applied", "duplicate": True,
                        "backend_ref": backend_ref,
                        "backend_revision": expected_backend_revision,
                        "effect_ref": fenced.get("effect_ref")}
            raise EffectUncertainError(
                "the backend effect already exists and needs reconciliation")

        # Effect-time checks are repeated immediately before the backend
        # operation, including exact link identity and grant epoch.
        current_state = store.materialize()
        current_intent = current_state.intent(intent)
        current_mapping = current_state.backend_mappings.get(mapping_key)
        current_scope = current_state.project_scopes.get(link)
        current_link = current_state.project_links.get(link)
        receipt = (current_state.effects.get(fenced["effect_ref"]))
        if (current_mapping is None
                or current_intent.revision_hash
                != current_state.attempts[attempt].revision_hash
                or current_mapping.payload.get("mapping_revision") != mapping_revision
                or current_mapping.payload.get("backend_ref") != backend_ref
                or current_link is None or current_link.intent_id != intent
                or current_link.payload.get("project_id") != current_mapping.payload.get("project_id")
                or current_scope is None
                or current_scope.payload.get("principal") != _local_principal()
                or "write" not in current_scope.payload.get("capabilities", ())
                or receipt is None):
            raise OutcomeStaleError(
                "backend mapping or exact project scope changed before write")
        effect_receipt = receipt.payload.get("observed_receipt") or {}
        if (effect_receipt.get("link_id") != link
                or effect_receipt.get("scope_ref") != current_scope.payload.get("scope_ref")
                or effect_receipt.get("scope_epoch") != current_scope.payload.get("epoch")):
            raise OutcomeStaleError("backend scope was revoked or replaced before write")

        source = txn.read_source(
            self.backend_root, target.relative_to(self.backend_root).as_posix(),
            suffixes=(".json",), max_bytes=2 * 1024 * 1024,
            error_cls=OutcomeValidationError)
        observed = source.sha256
        if observed != expected_backend_revision:
            self._finish_conflict(
                store, intent, attempt, effect, mapping_key,
                mapping_revision, link, effect_receipt,
                expected_backend_revision, observed, actor, now_ms)
            raise OutcomeStaleError(
                "local backend changed after mapping; edit preserved")

        new_text = (json.dumps(normalized_document, ensure_ascii=False,
                               sort_keys=True, indent=2,
                               allow_nan=False) + "\n")
        expected_after = hashlib.sha256(
            txn.encode_text(source, new_text)).hexdigest()
        try:
            # The transaction layer creates the scoped backup, checks the
            # exact base immediately before replacement and writes
            # atomically. It cannot fence an uncooperative writer in the
            # final compare/rename interval.
            txn.write_source(
                self.backend_root, source, new_text,
                error_cls=OutcomeStaleError)
            new_revision = self._read_digest(target)
            if new_revision != expected_after:
                raise EffectUncertainError(
                    "backend replacement returned an unexpected digest")
        except BaseException as exc:
            if isinstance(exc, OutcomeStaleError):
                final_observed = self._read_digest(target)
                if final_observed != expected_backend_revision:
                    self._finish_conflict(
                        store, intent, attempt, effect, mapping_key,
                        mapping_revision, link, effect_receipt,
                        expected_backend_revision, final_observed,
                        actor, now_ms)
                raise
            if isinstance(exc, EffectUncertainError):
                raise
            # Once os.replace may have happened, only reconciliation can
            # distinguish a write from an ambiguous local failure.
            raise EffectUncertainError(
                "backend write outcome is ambiguous; reconcile before retry") from None

        # Terminal receipt and mapping revision advancement are a single
        # canonical journal transaction. This call is added to OutcomeStore by
        # the shared reducer/API integration.
        complete = getattr(store, "complete_backend_effect", None)
        if not callable(complete):
            raise EffectUncertainError(
                "backend write succeeded but terminal journal API is unavailable")
        try:
            result = complete(
                intent, attempt, effect, mapping_key,
                mapping_revision=mapping_revision, link_id=link,
                scope_ref=effect_receipt["scope_ref"],
                scope_epoch=effect_receipt["scope_epoch"],
                principal=_local_principal(),
                expected_backend_revision=expected_backend_revision,
                state_name="applied",
                observed_receipt={
                    **effect_receipt,
                    "request_digest": effect_receipt["request_digest"],
                    "observed_backend_revision": expected_backend_revision,
                    "new_backend_revision": new_revision,
                    "document_sha256": new_revision,
                    "verification": "local_atomic_replace_digest_checked",
                },
                new_backend_revision=new_revision,
                actor=actor,
                idempotency_key=f"backend-terminal-{effect}-applied",
                now_ms=now_ms)
        except Exception:
            # The backend write has occurred. The durable intended event keeps
            # this unresolved for explicit reconciliation; never retry blindly.
            raise EffectUncertainError(
                "backend write completed but its journal receipt is unresolved") from None
        return {"intent_id": intent, "effect_key": effect,
                "state": "applied", "duplicate": result.get("duplicate", False),
                "backend_ref": backend_ref,
                "backend_revision": new_revision,
                "effect_ref": result.get("effect_ref"),
                "mapping_revision": result.get("mapping_revision")}

    def reconcile(self, store: OutcomeStore, intent_id: str, attempt_id: str,
                  mapping_id: str, mapping_revision: int, link_id: str,
                  effect_key: str, document: Mapping[str, Any], *,
                  actor: str | None = None,
                  now_ms: int | None = None) -> dict[str, Any]:
        mapping_key = R.identifier(mapping_id, "mapping_id")
        with self._writer_lock(store, mapping_key):
            return self._reconcile_locked(
                store, intent_id, attempt_id, mapping_key, mapping_revision,
                link_id, effect_key, document, actor=actor, now_ms=now_ms)

    def _reconcile_locked(self, store: OutcomeStore, intent_id: str, attempt_id: str,
                  mapping_id: str, mapping_revision: int, link_id: str,
                  effect_key: str, document: Mapping[str, Any], *,
                  actor: str | None = None,
                  now_ms: int | None = None) -> dict[str, Any]:
        """Resolve an uncertain local write by observation, without writing.

        The same effect key and complete document must be supplied. If the
        backend matches the desired digest, the effect and mapping are marked
        applied. If it still matches the preimage, a no-write failure is
        recorded. Any third digest is recorded as a CAS conflict and left
        untouched.
        """
        intent = R.identifier(intent_id, "intent_id")
        attempt = R.identifier(attempt_id, "attempt_id")
        mapping_key = R.identifier(mapping_id, "mapping_id")
        link = R.identifier(link_id, "link_id")
        effect = R.text(effect_key, "effect_key", limit=R.MAX_REF)
        mapping_version = R.integer(mapping_revision, "mapping_revision",
                                     minimum=1)
        if not isinstance(document, Mapping):
            raise OutcomeValidationError("document must be a JSON object")
        normalized_document = R.canonical_payload(document, "document")
        request_payload = {"operation": "replace_json",
                           "document": normalized_document}
        state = store.materialize()
        state.intent(intent)
        mapping = state.backend_mappings.get(mapping_key)
        if mapping is None or mapping.intent_id != intent:
            raise OutcomeValidationError("backend mapping does not exist")
        backend_ref = mapping.payload.get("backend_ref")
        target = self._target(backend_ref)
        expected_revision = mapping.payload.get("backend_revision")
        self._validate_revision(expected_revision)
        request_digest = C.content_hash({
            "schema": "ozagia.backend-effect.v1",
            "mapping_id": mapping_key,
            "backend_ref": backend_ref,
            "mapping_revision": mapping_version,
            "link_id": link,
            "request": request_payload,
        })
        prior = effect_records(store, intent, effect)
        if not prior:
            raise OutcomeValidationError("no prepared backend effect exists")
        latest = prior[-1]
        prepared = latest.get("observed_receipt") or {}
        if (prepared.get("request_digest") != request_digest
                or latest.get("attempt_id") != attempt):
            raise OutcomeConflictError(
                "reconciliation request differs from the prepared backend effect")
        if latest.get("state") in {"applied", "failed", "reconciled"}:
            return {"intent_id": intent, "effect_key": effect,
                    "state": latest.get("state"), "duplicate": True,
                    "effect_ref": latest.get("record_id"),
                    "backend_revision": (prepared.get("new_backend_revision")
                                         or expected_revision)}
        if latest.get("state") not in {"intended", "uncertain"}:
            raise OutcomeConflictError("backend effect is not unresolved")
        if mapping.payload.get("mapping_revision") != mapping_version:
            raise OutcomeStaleError("backend mapping revision changed before reconciliation")
        historical_scope = state.project_scope_history.get(
            (link, prepared.get("scope_epoch")))
        current_link = state.project_links.get(link)
        if (historical_scope is None
                or historical_scope.payload.get("scope_ref")
                != prepared.get("scope_ref")
                or historical_scope.payload.get("principal") != _local_principal()
                or "write" not in historical_scope.payload.get("capabilities", ())
                or current_link is None or current_link.intent_id != intent
                or current_link.payload.get("project_id")
                != historical_scope.payload.get("project_id")):
            raise OutcomeStaleError(
                "prepared backend scope or original link binding is unavailable")

        current_revision = self._read_digest(target)
        source = (None if current_revision is None else txn.read_source(
            self.backend_root, target.relative_to(self.backend_root).as_posix(),
            suffixes=(".json",), max_bytes=2 * 1024 * 1024,
            error_cls=OutcomeValidationError))
        if source is not None:
            current_revision = source.sha256
        desired_revision = None
        if source is not None:
            desired_text = (json.dumps(normalized_document, ensure_ascii=False,
                                       sort_keys=True, indent=2,
                                       allow_nan=False) + "\n")
            desired_revision = hashlib.sha256(
                txn.encode_text(source, desired_text)).hexdigest()
        receipt = {
            **prepared,
            "expected_backend_revision": expected_revision,
            "observed_backend_revision": current_revision or "missing",
            "verification": "local_reconciliation_observation",
        }
        if current_revision == desired_revision:
            assert desired_revision is not None
            receipt.update({"observed_backend_revision": expected_revision,
                            "reconciled_current_revision": desired_revision,
                            "new_backend_revision": desired_revision,
                            "document_sha256": desired_revision})
            result = store.complete_backend_effect(
                intent, attempt, effect, mapping_key,
                mapping_revision=mapping_version, link_id=link,
                scope_ref=prepared["scope_ref"],
                scope_epoch=prepared["scope_epoch"],
                principal=_local_principal(),
                expected_backend_revision=expected_revision,
                state_name="applied", observed_receipt=receipt,
                new_backend_revision=desired_revision,
                reconciliation=True, actor=actor,
                idempotency_key=f"backend-terminal-{effect}-applied",
                now_ms=now_ms)
            return {"intent_id": intent, "effect_key": effect,
                    "state": "applied", "resolution": "observed_applied",
                    "duplicate": result.get("duplicate", False),
                    "effect_ref": result.get("effect_ref"),
                    "backend_revision": desired_revision,
                    "mapping_revision": mapping_version + 1}

        if current_revision == expected_revision:
            result = store.complete_backend_effect(
                intent, attempt, effect, mapping_key,
                mapping_revision=mapping_version, link_id=link,
                scope_ref=prepared["scope_ref"],
                scope_epoch=prepared["scope_epoch"],
                principal=_local_principal(),
                expected_backend_revision=expected_revision,
                state_name="failed", observed_receipt=receipt,
                no_write=True, reconciliation=True, actor=actor,
                idempotency_key=f"backend-terminal-{effect}-no-write",
                now_ms=now_ms)
            return {"intent_id": intent, "effect_key": effect,
                    "state": "failed", "resolution": "no_write",
                    "duplicate": result.get("duplicate", False),
                    "effect_ref": result.get("effect_ref"),
                    "mapping_revision": mapping_version}

        conflict_revision = current_revision or "missing"
        receipt["observed_backend_revision"] = conflict_revision
        receipt["expected_backend_revision"] = expected_revision
        receipt["verification"] = "local_cas_conflict"
        result = store.complete_backend_effect(
            intent, attempt, effect, mapping_key,
            mapping_revision=mapping_version, link_id=link,
            scope_ref=prepared["scope_ref"],
            scope_epoch=prepared["scope_epoch"],
            principal=_local_principal(),
            expected_backend_revision=expected_revision,
            state_name="failed", observed_receipt=receipt,
            conflict_receipt={
                "observed_backend_revision": conflict_revision,
                "observed_backend_ref": backend_ref,
                "verification": "local_cas_conflict",
                "detail": "reconciliation found a third backend revision; bytes preserved",
            }, reconciliation=True, actor=actor,
            idempotency_key=f"backend-terminal-{effect}-failed",
            now_ms=now_ms)
        return {"intent_id": intent, "effect_key": effect,
                "state": "failed", "resolution": "cas_conflict",
                "duplicate": result.get("duplicate", False),
                "effect_ref": result.get("effect_ref"),
                "mapping_revision": mapping_version}

    def _finish_conflict(self, store: OutcomeStore, intent: str,
                         attempt: str, effect: str, mapping: str,
                         mapping_revision: int, link: str,
                         scope_receipt: Mapping[str, Any], expected: str,
                         observed: str | None, actor: str | None,
                         now_ms: int | None) -> None:
        complete = getattr(store, "complete_backend_effect", None)
        if not callable(complete):
            raise EffectUncertainError(
                "backend conflict was observed but terminal journal API is unavailable")
        try:
            complete(
                intent, attempt, effect, mapping,
                mapping_revision=mapping_revision, link_id=link,
                scope_ref=scope_receipt["scope_ref"],
                scope_epoch=scope_receipt["scope_epoch"],
                principal=_local_principal(),
                expected_backend_revision=expected,
                state_name="failed",
                observed_receipt={**scope_receipt,
                                  "observed_backend_revision": observed,
                                  "expected_backend_revision": expected,
                                  "verification": "local_cas_conflict"},
                conflict_receipt={
                    "expected_backend_revision": expected,
                    "observed_backend_revision": observed or "missing",
                    "observed_backend_ref": scope_receipt["backend_ref"],
                    "detail": "local backend CAS conflict; concurrent edit preserved",
                }, actor=actor,
                idempotency_key=f"backend-terminal-{effect}-failed",
                now_ms=now_ms)
        except Exception:
            raise EffectUncertainError(
                "backend conflict observed but could not be journaled; reconcile") from None

    def _target(self, backend_ref: Any) -> Path:
        ref = R.ref(backend_ref, "backend_ref")
        assert ref is not None
        relative = Path(ref)
        if relative.is_absolute() or any(part in {"", ".", ".."}
                                          for part in relative.parts):
            raise OutcomeValidationError("backend_ref must be a safe relative path")
        if ".git" in relative.parts:
            raise OutcomeValidationError("backend edits may not target Git metadata")
        target = self.backend_root / relative
        if not target.resolve(strict=False).is_relative_to(self.backend_root):
            raise OutcomeValidationError("backend_ref escapes the backend root")
        cursor = self.backend_root
        for part in relative.parts:
            cursor = cursor / part
            if cursor.is_symlink():
                raise OutcomeValidationError("backend paths may not traverse symlinks")
        if not target.is_file():
            raise OutcomeValidationError("local backend document must already exist")
        return target

    @staticmethod
    def _validate_revision(value: Any) -> str:
        if (not isinstance(value, str) or len(value) != 64
                or any(char not in "0123456789abcdef" for char in value)):
            raise OutcomeValidationError(
                "local backend_revision must be a lowercase SHA-256 digest")
        return value

    @staticmethod
    def _read_digest(target: Path) -> str | None:
        try:
            return hashlib.sha256(target.read_bytes()).hexdigest()
        except FileNotFoundError:
            return None

    @staticmethod
    def _validate_existing_document(target: Path) -> None:
        try:
            value = json.loads(target.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError, ValueError):
            raise OutcomeValidationError(
                "local backend target must contain valid UTF-8 JSON") from None
        if not isinstance(value, dict):
            raise OutcomeValidationError(
                "local backend target must be a JSON object")

    @staticmethod
    @contextmanager
    def _writer_lock(store: OutcomeStore, mapping_id: str) -> Iterator[None]:
        lock_dir = store.directory / "backend-locks"
        try:
            lock_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            os.chmod(lock_dir, 0o700)
            path = lock_dir / f"{mapping_id}.lock"
            descriptor = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
        except OSError as exc:
            raise OutcomeValidationError(
                f"could not acquire local backend writer lock: {exc}") from None
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            yield
        finally:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_UN)
            finally:
                os.close(descriptor)

__all__ = ["LocalJsonBackendAdapter"]


def _local_principal() -> str:
    getuid = getattr(os, "getuid", None)
    if not callable(getuid):
        raise OutcomeValidationError("local backend writes require an OS UID")
    return f"local-user:{getuid()}"
