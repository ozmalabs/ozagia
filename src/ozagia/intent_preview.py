"""Read-only CLI for deterministic shadow intent routing."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from ozagia.core.intent_policy import IntentRule, Provenance, resolve_policy
from ozagia.core.intent_routing import CatalogSnapshot, Deployment, resolve_shadow


def preview_scenarios(document: dict) -> dict:
    """Replay a standing instruction against each task without consuming expected answers."""
    if document.get("schema") != "ozagia.intent_a0.v1":
        raise ValueError("unsupported scenario schema")
    instruction = document["standing_instruction"]
    rules = [{**rule, "key": key, "scope": instruction["scope"], "source": instruction["source"]}
             for key, rule in instruction["resolved"].items()]
    results = []
    for case in document["scenarios"]:
        extra = [case["additional_rule"]] if "additional_rule" in case else []
        catalog = case.get("catalog", document["catalog"])
        result = preview({"task": case["task"], "rules": rules + extra,
                          "catalog": {"revision": document["catalog"]["revision"], **catalog},
                          "evidence": case.get("evidence"), "pin": case.get("pin")})
        results.append({"id": case["id"], **result})
    return {"scenarios": results, "dispatch": False, "actual_model_calls": 0}


def preview(document: dict) -> dict:
    """Render a JSON request containing normalized rules and frozen snapshot."""
    if not isinstance(document, dict):
        raise ValueError("expected an object")
    if "standing_instruction" in document or "scenarios" in document:
        return preview_scenarios(document)
    for item in document.get("rules", []):
        if item["kind"] not in ("mandatory", "preference"):
            raise ValueError("unknown rule strength")
    rules = tuple(IntentRule(
        item["key"], item["value"], item["kind"],
        Provenance(item.get("provenance", "explicit"), item.get("source", "preview")),
        item.get("scope", "project")) for item in document.get("rules", []))
    policy = resolve_policy(rules)
    raw_catalog = document.get("catalog")
    catalog = None if raw_catalog is None else CatalogSnapshot(
        raw_catalog["revision"], tuple(Deployment(
            row["id"], row.get("local"), row.get("available"),
             tuple(row.get("capabilities", [])), row.get("latency_ms"), row.get("max_cost"))
            for row in raw_catalog.get("deployments", [])))
    result = resolve_shadow(task=document.get("task", "question"), policy=policy,
                            catalog=catalog, evidence=document.get("evidence"),
                            pin=document.get("pin"),
                            required_capability=document.get("required_capability"))
    return {"route": result.route, "deployment": result.deployment,
            "reason": result.reason, "considered": result.considered,
            "catalog_revision": result.catalog_revision,
            "model_calls": result.model_calls, "dispatch": False,
            "policy_blocked": policy.blocked}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path, help="JSON policy/catalog snapshot")
    args = parser.parse_args(argv)
    try:
        result = preview(json.loads(args.snapshot.read_text(encoding="utf-8")))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        parser.error(f"invalid preview input: {exc}")
    print(json.dumps(result, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
