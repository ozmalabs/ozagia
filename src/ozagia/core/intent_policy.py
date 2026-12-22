"""Pure, typed intent and effective-policy resolution.

This module deliberately has no model, filesystem, or network dependencies.
Callers supply normalized proposals and current settings snapshots.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, Mapping

RuleKind = Literal["mandatory", "preference"]
ProvenanceKind = Literal["explicit", "inherited", "inferred", "unavailable"]


@dataclass(frozen=True)
class Provenance:
    kind: ProvenanceKind
    source: str
    revision: int | str | None = None
    note: str | None = None


@dataclass(frozen=True)
class IntentRule:
    key: str
    value: Any
    kind: RuleKind
    provenance: Provenance
    scope: str = "project"


@dataclass(frozen=True)
class Intent:
    revision: int
    scope: str
    rules: tuple[IntentRule, ...]
    confirmed: bool = True
    unresolved: tuple[str, ...] = ()


@dataclass(frozen=True)
class Conflict:
    key: str
    values: tuple[Any, ...]
    sources: tuple[str, ...]
    reason: str


@dataclass(frozen=True)
class EffectiveValue:
    key: str
    value: Any
    kind: RuleKind
    provenance: tuple[Provenance, ...]


@dataclass(frozen=True)
class EffectivePolicy:
    values: tuple[EffectiveValue, ...]
    conflicts: tuple[Conflict, ...]
    blocked: bool
    # ``budget_cap`` is a monetary ceiling in the caller's declared unit;
    # destination restrictions are intersected, never widened.

    def get(self, key: str) -> EffectiveValue | None:
        return next((value for value in self.values if value.key == key), None)


@dataclass(frozen=True)
class SettingChange:
    key: str
    before: Any
    after: Any
    owner: str
    activation: str


@dataclass(frozen=True)
class SettingsDiff:
    changes: tuple[SettingChange, ...]
    stale_keys: tuple[str, ...] = ()


def resolve_policy(rules: tuple[IntentRule, ...] | list[IntentRule]) -> EffectivePolicy:
    """Resolve mandatory equality constraints and preference precedence.

    Mandatory disagreements are never resolved by precedence. Preferences use
    task/run, project, personal, then host-default scope order; same-scope ties
    remain explicit conflicts rather than depending on input ordering.
    """
    grouped: dict[str, list[IntentRule]] = {}
    for rule in rules:
        grouped.setdefault(rule.key, []).append(rule)
    values: list[EffectiveValue] = []
    conflicts: list[Conflict] = []
    rank = {"run": 0, "task": 0, "project": 1, "personal": 2, "host": 3, "builtin": 3}
    for key in sorted(grouped):
        group = grouped[key]
        if key == "budget_cap":
            constraints = [r for r in group if r.kind == "mandatory"]
            if constraints:
                valid = [r for r in constraints if isinstance(r.value, (int, float)) and not isinstance(r.value, bool) and r.value >= 0]
                if len(valid) != len(constraints):
                    conflicts.append(Conflict(key, tuple(r.value for r in constraints), tuple(r.provenance.source for r in constraints), "invalid mandatory budget cap"))
                else:
                    cap = min(r.value for r in valid)
                    values.append(EffectiveValue(key, cap, "mandatory", tuple(r.provenance for r in valid)))
                continue
        if key == "allowed_destinations":
            constraints = [r for r in group if r.kind == "mandatory"]
            if constraints:
                valid = [r for r in constraints if isinstance(r.value, (tuple, list, set, frozenset)) and all(isinstance(v, str) for v in r.value)]
                if len(valid) != len(constraints):
                    conflicts.append(Conflict(key, tuple(r.value for r in constraints), tuple(r.provenance.source for r in constraints), "invalid mandatory destination set"))
                else:
                    allowed = set(valid[0].value)
                    for rule in valid[1:]:
                        allowed.intersection_update(rule.value)
                    values.append(EffectiveValue(key, tuple(sorted(allowed)), "mandatory", tuple(r.provenance for r in valid)))
                continue
        mandatory = [r for r in group if r.kind == "mandatory"]
        distinct = _distinct(r.value for r in mandatory)
        if len(distinct) > 1:
            conflicts.append(Conflict(key, tuple(distinct), tuple(r.provenance.source for r in mandatory), "incompatible mandatory constraints; authorized owner resolution required"))
            continue
        if mandatory:
            chosen = mandatory[0]
            values.append(EffectiveValue(key, chosen.value, "mandatory", tuple(r.provenance for r in mandatory)))
            continue
        best_rank = min(rank.get(r.scope, 99) for r in group)
        best = [r for r in group if rank.get(r.scope, 99) == best_rank]
        distinct = _distinct(r.value for r in best)
        if len(distinct) > 1:
            conflicts.append(Conflict(key, tuple(distinct), tuple(r.provenance.source for r in best), "unresolved preference tie at equal scope"))
        else:
            chosen = best[0]
            values.append(EffectiveValue(key, chosen.value, "preference", tuple(r.provenance for r in best)))
    return EffectivePolicy(tuple(values), tuple(conflicts), bool(conflicts))


def resolve_proposals(structured: Intent, conversational: Intent) -> tuple[EffectivePolicy, EffectivePolicy]:
    """Resolve both confirmed representations independently for parity checks."""
    if not structured.confirmed or not conversational.confirmed:
        raise ValueError("proposals must be confirmed before resolution")
    if structured.unresolved or conversational.unresolved:
        raise ValueError("ambiguous proposals require clarification before resolution")
    return resolve_policy(structured.rules), resolve_policy(conversational.rules)


def settings_diff(base: Mapping[str, Any], proposed: Mapping[str, Any], *, owners: Mapping[str, str] | None = None, activation: str = "after authorized apply and read-back") -> SettingsDiff:
    """Return a stable, effect-free diff; extra proposed keys are stale/unknown."""
    owners = owners or {}
    changes = tuple(SettingChange(key, base[key], proposed[key], owners.get(key, "settings registry/host"), activation)
                    for key in sorted(set(base) & set(proposed)) if base[key] != proposed[key])
    return SettingsDiff(changes, tuple(sorted(set(proposed) - set(base))))


def _distinct(values: Any) -> list[Any]:
    result: list[Any] = []
    for value in values:
        if not any(value == existing for existing in result):
            result.append(value)
    return result
