"""Read-only, fail-closed shadow route resolution.

This module makes recommendations only. It never reserves, dispatches, or
authorizes a resource. Deployment facts must come from a frozen snapshot.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Mapping

from ozagia.core.intent_policy import EffectivePolicy


@dataclass(frozen=True)
class Deployment:
    id: str
    local: bool | None
    available: bool | None
    capabilities: tuple[str, ...] = ()
    latency_ms: int | None = None
    max_cost: float | None = None


@dataclass(frozen=True)
class CatalogSnapshot:
    revision: str
    deployments: tuple[Deployment, ...]


@dataclass(frozen=True)
class RouteDecision:
    route: str
    deployment: str | None
    reason: str
    considered: int
    catalog_revision: str
    model_calls: int = 0


def resolve_shadow(*, task: str, policy: EffectivePolicy,
                   catalog: CatalogSnapshot | None,
                   evidence: Mapping[str, Any] | None = None,
                   pin: str | None = None,
                   required_capability: str | None = None) -> RouteDecision:
    """Resolve against effective policy and an immutable resource snapshot.

    Unknown evidence never passes a mandatory restriction. IDs are returned
    only for selected resources; rejection details are intentionally generic.
    """
    revision = catalog.revision if catalog is not None else "unavailable"
    if policy.blocked:
        return RouteDecision("blocked", None, "effective policy has unresolved conflicts", 0, revision)
    task_capability = {"question": "answer", "change": "code",
                       "change_review": "independent_review"}.get(task)
    required = {cap for cap in (task_capability, required_capability) if cap}
    if not required:
        return RouteDecision("blocked", None, "task requirements unavailable", 0, revision)
    ev = evidence or {}
    if task == "question" and pin is None and ev.get("fresh") is True and ev.get("sufficient") is True:
        return RouteDecision("reuse_evidence", None, "fresh sufficient evidence; inference not needed", 0, revision)
    if catalog is None:
        return RouteDecision("blocked", None, "catalog evidence unavailable", 0, revision)

    locality = policy.get("locality")
    host_only = locality is not None and locality.value == "host_only"
    if locality is not None and locality.kind == "mandatory" and locality.value not in {"host_only", "remote_allowed", "any"}:
        return RouteDecision("blocked", None, "unsupported mandatory locality constraint", 0, revision)
    # These obligations still apply after candidate generation. No route grants apply rights.
    downstream = {"change_tests": "required", "independent_review": "required",
                  "apply": "fresh_user_approval"}
    for value in policy.values:
        if value.kind != "mandatory" or value.key in {"locality", "allowed_destinations", "budget_cap"}:
            continue
        if value.key not in downstream or value.value != downstream[value.key]:
            return RouteDecision("blocked", None, "unsupported mandatory routing constraint", 0, revision)
    budget = policy.get("budget_cap")

    def affordable(d: Deployment) -> bool:
        if budget is None or budget.kind != "mandatory":
            return True
        cost = d.max_cost
        return (type(cost) in (int, float) and 0 <= cost <= budget.value
                and (isinstance(cost, int) or math.isfinite(cost)))

    allowed = policy.get("allowed_destinations")
    if allowed is not None and allowed.kind == "mandatory" and (not isinstance(allowed.value, tuple) or any(not isinstance(v, str) for v in allowed.value)):
        return RouteDecision("blocked", None, "unsupported mandatory destination constraint", 0, revision)
    by_id = {d.id: d for d in catalog.deployments}
    if len(by_id) != len(catalog.deployments):
        return RouteDecision("blocked", None, "catalog snapshot contains duplicate identities", 0, revision)
    if pin is not None:
        deployment = by_id.get(pin)
        if deployment is None:
            return RouteDecision("blocked", None, "mandatory pin unavailable in catalog snapshot", 0, revision)
        if deployment.available is not True:
            return RouteDecision("blocked", None, "mandatory pin availability is not verified", 1, revision)
        if not affordable(deployment):
            return RouteDecision("blocked", None, "mandatory pin cost exceeds cap or is unknown", 1, revision)
        if allowed is not None and allowed.kind == "mandatory" and deployment.id not in allowed.value:
            return RouteDecision("blocked", None, "mandatory pin is outside allowed destinations", 1, revision)
        if host_only and deployment.local is not True:
            return RouteDecision("blocked", None, "mandatory pin cannot satisfy host-only locality", 1, revision)
        if not required.issubset(deployment.capabilities):
            return RouteDecision("blocked", None, "mandatory pin lacks required capability", 1, revision)
        return RouteDecision("pinned", deployment.id, "exact mandatory pin satisfies snapshot and policy", 1, revision, 1)

    eligible = [d for d in catalog.deployments
                if d.available is True and affordable(d)
                and (allowed is None or allowed.kind != "mandatory" or d.id in allowed.value)
                and (not host_only or d.local is True)
                and required.issubset(d.capabilities)]
    if not eligible:
        return RouteDecision("blocked", None, "no deployment has verified eligibility under effective policy", len(catalog.deployments), revision)
    # Stable, evidence-based preference. Missing latency sorts last; IDs are a
    # deterministic tie-break but never used to select a scenario.
    eligible.sort(key=lambda d: (d.latency_ms is None,
                                 d.latency_ms if d.latency_ms is not None else 0, d.id))
    chosen = eligible[0]
    reason = "eligible deployment selected by verified locality and capability"
    local_change = task == "change" and chosen.local is True
    if local_change:
        reason = "eligible local candidate route; review and apply remain separate obligations"
    return RouteDecision("local_inference_candidate" if local_change else "inference_candidate",
                         chosen.id, reason, len(catalog.deployments), revision, 1)


def catalog_from_models(snapshot: Any, revision: str) -> CatalogSnapshot:
    """Adapt the existing ``core.models.Catalog`` without inventing facts."""
    return CatalogSnapshot(revision, tuple(Deployment(
        id=row.id, local=row.local, available=(row.status == "available"),
        capabilities=tuple(row.capabilities)) for row in snapshot.records))


def replay_case(case: Mapping[str, Any], policy: EffectivePolicy,
               catalog: CatalogSnapshot) -> RouteDecision:
    """Replay one A0 case; missing catalog facts fail closed in resolver."""
    case_catalog = catalog
    if case.get("catalog") == {"deployments": []}:
        case_catalog = CatalogSnapshot(catalog.revision, ())
    evidence = case.get("evidence")
    return resolve_shadow(task=str(case.get("task", "")), policy=policy,
                          catalog=case_catalog, evidence=evidence,
                          pin=case.get("pin"),
                          required_capability={"question": "answer", "change": "code",
                                               "change_review": "independent_review"}.get(case.get("task")))
