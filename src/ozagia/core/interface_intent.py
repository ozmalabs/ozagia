"""Versioned, host-neutral admission rules for project-decision intents.

This is an offline contract check, not an authorization or owner commit API.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping


SCHEMA = "ozagia.interface_intent.project_decision.v1"


@dataclass(frozen=True)
class Admission:
    admitted: bool
    reasons: tuple[str, ...]
    writable: bool = False


def validate_intent(intent: Mapping[str, Any]) -> tuple[str, ...]:
    """Return stable validation errors for an intent document."""
    errors: list[str] = []
    if intent.get("schema") != SCHEMA:
        errors.append("unsupported_schema")
    for key in ("application", "task", "target", "revision"):
        value = intent.get(key)
        if not isinstance(value, str) or not value.strip():
            errors.append(f"missing_{key}")
    if intent.get("task") != "project.decision.record":
        errors.append("unsupported_task")
    if not isinstance(intent.get("revision"), str) or not str(intent.get("revision", "")).isdigit():
        errors.append("invalid_revision")
    guards = intent.get("guards")
    if not isinstance(guards, list) or not guards:
        errors.append("missing_control_guards")
    elif any(g not in {"pending_current_gate", "active_project_link", "authorized_approver", "exact_review_binding"} for g in guards):
        errors.append("unknown_control_guard")
    if not {"pending_current_gate", "active_project_link"}.issubset(set(guards or [])):
        errors.append("insufficient_control_guards")
    context = intent.get("context")
    if not isinstance(context, list) or not context:
        errors.append("missing_accessible_context")
    else:
        roles = {x.get("role") for x in context if isinstance(x, dict)}
        if not {"scope", "target", "decision", "consequences"}.issubset(roles):
            errors.append("incomplete_accessible_context")
    return tuple(dict.fromkeys(errors))


def admit_host(intent: Mapping[str, Any], host: Mapping[str, Any]) -> Admission:
    """Check whether a host may present this task and expose its controls.

    Confirmation is never armed by this profile: the owner-specific assurance
    contract and unknown-outcome reconciliation are not yet available here.
    """
    reasons = list(validate_intent(intent))
    if not host.get("stable_identity", False):
        reasons.append("host_lacks_stable_identity")
    if not host.get("accessible_context", False):
        reasons.append("host_cannot_present_required_context")
    unresolved = host.get("operation_state") == "unknown" or host.get("unresolved_operation", False)
    if unresolved:
        reasons.append("unresolved_operation_read_only")
    if host.get("controls_visible") is not True or host.get("keyboard_path") is not True:
        reasons.append("control_guards_not_demonstrated")
    return Admission(not reasons, tuple(dict.fromkeys(reasons)), False)
