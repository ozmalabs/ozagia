"""Offline, read-only projections for supported Ozagia workflows.

These adapters compose existing owner projections; they do not authorize,
dispatch inference, or perform project-work changes.
"""
from __future__ import annotations

from typing import Any, Iterable

from .core.intent_routing import CatalogSnapshot, resolve_shadow
from .core.intent_policy import EffectivePolicy
from .core.outcomes.project_workspace import ProjectRegistration
from .core.project_backlog import project_backlog
from .core.project_work_changes import project_work_history


def project_workflow(*, workflow: str, projects: Iterable[ProjectRegistration],
                     project_id: str | None = None,
                     policy: EffectivePolicy | None = None,
                     catalog: CatalogSnapshot | None = None,
                     evidence: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return a deterministic workflow view using existing read contracts."""
    if workflow == "project_status":
        backlog = project_backlog(projects, project_id=project_id)
        return {"schema": "ozagia.intent_workflow.v1", "workflow": workflow,
                "read_only": True, "backlog": backlog,
                "coverage": "current linked canonical work only"}
    if workflow == "question_route":
        if policy is None:
            raise ValueError("question_route requires an effective policy")
        route = resolve_shadow(task="question", policy=policy, catalog=catalog,
                               evidence=evidence)
        return {"schema": "ozagia.intent_workflow.v1", "workflow": workflow,
                "read_only": True, "route": route.__dict__}
    raise ValueError("unsupported workflow; no projection is defined")


def project_history(root: str, *, intent_id: str) -> dict[str, Any]:
    """Expose current-revision human work events from the canonical journal."""
    return {"schema": "ozagia.intent_workflow.v1", "workflow": "work_history",
            "read_only": True,
            "events": project_work_history(root, intent_id=intent_id)}


def refuse_effect(operation: str) -> dict[str, Any]:
    """Describe unsupported effects without invoking their owner operation."""
    supported = {"assign_person", "set_priority", "record_blocker", "attach_evidence"}
    if operation in supported:
        reason = "owner authorization and reviewed confirmation are not provided by this projection"
    elif operation in {"complete", "approve", "dispatch", "cancel", "withdraw"}:
        reason = "no workflow effect contract is exposed by this read-only projection"
    else:
        reason = "unknown operation"
    return {"schema": "ozagia.intent_workflow.refusal.v1", "operation": operation,
            "refused": True, "reason": reason, "effect_count": 0}


__all__ = ["project_workflow", "project_history", "refuse_effect"]
