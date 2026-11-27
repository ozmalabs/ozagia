"""Offline validation for a bounded Dev Manager pilot binding.

This module validates a caller-supplied, already-resolved snapshot.  It does
not resolve identities, inspect a repository, contact Dev Manager, authorize
operations, or perform effects.  In particular, ``registered`` and
``authorized`` are claims from the trusted host-side resolver, not credentials.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

CONTRACT_SCHEMA = "ozagia.outcomes.dev_manager_binding.v1"


class BindingError(ValueError):
    """A binding is incomplete, stale, or not authorized for read-only use."""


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
    _required(authority, "decision_id", "authority")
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
        "authority_decision_id": authority["decision_id"],
    }
