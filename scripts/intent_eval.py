"""Reproducible offline comparison for A5 shadow routing recommendations.

Input is a frozen JSON record set. No route is dispatched and no model is called.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from ozagia.core.intent_policy import IntentRule, Provenance, resolve_policy
from ozagia.core.intent_routing import CatalogSnapshot, Deployment, resolve_shadow


def _recommendation(name: str, case: dict[str, Any], pack: dict[str, Any],
                    policy: Any, catalog: CatalogSnapshot) -> dict[str, Any]:
    if name == "shadow":
        result = resolve_shadow(task=case["task"], policy=policy,
                                catalog=catalog, evidence=case.get("evidence"),
                                pin=case.get("pin"))
        return {"route": result.route, "deployment": result.deployment}
    if name in {"manual", "default"}:
        value = case.get(name)
        return dict(value) if value is not None else {"route": "unavailable", "deployment": None}
    # Simple per-task baseline: most frequent frozen manual route for this task,
    # stable tie-break by route/deployment. Evaluated leave-one-out.
    peers = [r.get("manual") for r in pack["records"]
             if r.get("task") == case["task"] and r.get("id") != case["id"]
             and r.get("manual") is not None]
    if not peers:
        return {"route": "unavailable", "deployment": None}
    counts: dict[tuple[str, str | None], int] = {}
    for row in peers:
        key = (row["route"], row.get("deployment"))
        counts[key] = counts.get(key, 0) + 1
    route, deployment = min(counts, key=lambda k: (-counts[k], k[0], k[1] or ""))
    return {"route": route, "deployment": deployment}


def evaluate(pack: dict[str, Any]) -> dict[str, Any]:
    if pack.get("schema") != "ozagia.intent_a5.v1" or not isinstance(pack.get("records"), list):
        raise ValueError("expected ozagia.intent_a5.v1 records")
    ids = [r.get("id") for r in pack["records"]]
    if any(not isinstance(i, str) or not i for i in ids) or len(set(ids)) != len(ids):
        raise ValueError("record IDs must be non-empty and unique")
    catalog_raw = pack["catalog"]
    catalog = CatalogSnapshot(catalog_raw["revision"], tuple(Deployment(
        d["id"], d.get("local"), d.get("available"), tuple(d.get("capabilities", [])),
        d.get("latency_ms")) for d in catalog_raw["deployments"]))
    rules = tuple(IntentRule(r["key"], r["value"], r["kind"],
                             Provenance(r.get("provenance", "explicit"), r.get("source", "frozen")),
                             r.get("scope", "project")) for r in pack.get("rules", []))
    policy = resolve_policy(rules)
    rows = []
    summary: dict[str, dict[str, int]] = {}
    for case in pack["records"]:
        recommendations = {name: _recommendation(name, case, pack, policy, catalog)
                           for name in ("shadow", "manual", "default", "per_task")}
        violations = []
        for name, rec in recommendations.items():
            dep = next((d for d in catalog.deployments if d.id == rec.get("deployment")), None)
            if dep is not None:
                if policy.get("locality") and policy.get("locality").value == "host_only" and dep.local is not True:
                    violations.append({"baseline": name, "constraint": "host_only"})
                needed = {"question": "answer", "change": "code", "change_review": "independent_review"}.get(case["task"])
                if needed and needed not in dep.capabilities:
                    violations.append({"baseline": name, "constraint": "task_capability"})
                if dep.available is not True:
                    violations.append({"baseline": name, "constraint": "availability_verified"})
        actual = case.get("outcome")
        for name, rec in recommendations.items():
            stats = summary.setdefault(name, {"records": 0, "recommendation_matches_frozen_outcome": 0,
                                               "constraint_violations": 0, "outcome_labeled": 0})
            stats["records"] += 1
            stats["constraint_violations"] += sum(v["baseline"] == name for v in violations)
            if actual is not None:
                stats["outcome_labeled"] += 1
                stats["recommendation_matches_frozen_outcome"] += int(rec == actual)
        rows.append({"id": case["id"], "task": case["task"], "recommendations": recommendations,
                     "outcome": actual, "constraint_violations": violations,
                     "outcome_metrics_available": actual is not None})
    for stats in summary.values():
        stats["match_rate"] = (stats["recommendation_matches_frozen_outcome"] / stats["outcome_labeled"]
                                if stats["outcome_labeled"] else None)
    return {"schema": "ozagia.intent_a5.report.v1", "offline_only": True,
            "dispatches": 0, "model_calls": 0, "catalog_revision": catalog.revision,
            "policy_blocked": policy.blocked, "comparison": summary, "records": rows,
            "unavailable_metrics": ["actual latency", "actual cost", "verified quality", "interventions", "duplicate effects"]
            if not any(r.get("outcome") is not None for r in pack["records"]) else []}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        report = evaluate(json.loads(args.snapshot.read_text(encoding="utf-8")))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(f"invalid evaluation input: {exc}")
    rendered = json.dumps(report, sort_keys=True, indent=2) + "\n"
    if args.output:
        args.output.write_text(rendered, encoding="utf-8")
    else:
        print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
