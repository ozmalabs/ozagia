"""Offline validation for a bounded Dev Manager pilot binding.

This module validates a caller-supplied, already-resolved snapshot.  It does
not resolve identities, inspect a repository, contact Dev Manager, authorize
operations, or perform effects.  In particular, ``registered`` and
``authorized`` are claims from the trusted host-side resolver, not credentials.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
import re
from typing import Any

CONTRACT_SCHEMA = "ozagia.outcomes.dev_manager_binding.v1"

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
    """Resolve current binding/authority before each journal read operation.

    The resolver is a trusted host boundary. This adapter is deliberately
    read-only and does not expose dispatch, repository writes, or effects.
    """

    def __init__(self, store: Any, resolver: Any, *, expected: Mapping[str, str]):
        self.store = store
        self.resolver = resolver
        if not isinstance(expected, Mapping):
            raise AdapterConfigurationError("invalid Dev Manager adapter configuration")
        self.expected = dict(expected)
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

    def apply(self, *_: Any, **__: Any) -> None:
        raise BindingError("Dev Manager adapter has no effect or write operation")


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
                     expected_component_id: str) -> dict[str, Any]:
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
    if authority.get("operation") != "outcomes.read":
        raise BindingError("authority is not scoped to outcomes.read")
    if authority.get("intent_revision_hash") != revision:
        raise BindingError("authority is bound to a different intent revision")
    if authority.get("project_id") != project_id:
        raise BindingError("authority is bound to a different project")
    if authority.get("workspace_id") != workspace_id:
        raise BindingError("authority is bound to a different workspace")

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
    }
