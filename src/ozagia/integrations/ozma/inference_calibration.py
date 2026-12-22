"""Prepare an offline, revision-bound proposal. No dispatch or publication API."""

import argparse
import json
from pathlib import Path

from ._delta.inference_mesh import materialize
from ._delta.inference_routing import _digest, _unique
from .inference_latency import latency_updates
from .inference_quality import quality_updates
from .inference_qualification import _load_run, qualify


def evidence_digest(rows, outcomes):
    """Bind the common fields of SQLite and JSON exports independent of row order."""
    fields = ("request", "principal", "reserved", "actual", "receipt", "decision")
    return _digest(
        {"orders": {r["request"]: {k: r[k] for k in fields} for r in rows}, "outcomes": outcomes}
    )


def propose(graph, rows, outcomes, *, min_samples=10):
    """Require complete, independently verified evidence for a single policy.

    A stale order, mixed revision, missing settlement or unmatched verification
    holds the entire batch. An under-supported group retains its original prior.
    """
    if type(min_samples) is not int or min_samples < 10:
        raise ValueError("Calibration requires at least ten samples")
    fields = {k: v for k, v in graph.items() if k not in ("schema", "revision")}
    if materialize(**fields) != graph:
        raise ValueError("Invalid baseline graph")
    rows = list(rows)
    report = qualify(rows, outcomes, min_samples=min_samples)
    if len(report["policies"]) != 1 or report["incomplete_evidence"]:
        raise ValueError("Expected one fully matched policy")
    policy, stats = next(iter(report["policies"].items()))
    if stats["unknown"] or stats["blocked"]:
        raise ValueError("Unresolved trajectory")
    for row in rows:
        decision = row["decision"]
        if decision["demand"]["revision"] != graph["revision"]:
            raise ValueError("Stale order revision")
        key = decision["selection"]["offer"]
        if graph["offers"].get(key) != decision["offer"]:
            raise ValueError("Deployment changed")
    quality = quality_updates(graph, rows, outcomes, min_samples=min_samples)
    latency = latency_updates(graph, rows, min_samples=min_samples)
    if latency["excluded"]:
        raise ValueError("Incomplete deployment evidence")
    # JSON round-trip breaks shared Python references between logical nodes.
    data = json.loads(json.dumps(fields))
    if stats["sufficient_support"]:
        for model, scores in quality["updates"].items():
            data["models"][model]["quality"].update(scores)
        for key, delta in latency["updates"].items():
            if delta:
                offer = data["offers"][key]
                offer["overhead_ms"] = offer.get("overhead_ms", 0) + delta
    candidate = materialize(**data)
    if not stats["sufficient_support"]:
        # Preserve diagnostic counts without declaring changes that were withheld.
        latency["updates"] = {key: 0 for key in latency["updates"]}
        quality["updates"] = {}
    return dict(
        schema="ozagia.inference.calibration.v1",
        expected=graph["revision"],
        training_digest=evidence_digest(rows, outcomes),
        policy=policy,
        min_samples=min_samples,
        trajectories=stats["trajectories"],
        quality=quality,
        latency=latency,
        changed=candidate["revision"] != graph["revision"],
        graph=candidate,
        promotion="none",
    )


def main():
    parser = argparse.ArgumentParser(
        description="Prepare a private candidate graph from trusted isolated evidence."
    )
    parser.add_argument("graph", type=Path)
    parser.add_argument("usage")
    parser.add_argument("journal")
    parser.add_argument("--principal", required=True)
    parser.add_argument(
        "--sqlite", action="store_true", help="Read the graph mesh from a SQLite usage ledger"
    )
    parser.add_argument("--min-samples", type=int, default=10)
    parser.add_argument(
        "--output", type=Path, help="Create a private proposal file; stdout contains only a summary"
    )
    args = parser.parse_args()
    graph = json.loads(args.graph.read_bytes(), object_pairs_hook=_unique)
    rows, outcomes = _load_run(
        args.usage,
        args.journal,
        principal=args.principal,
        mesh=graph["mesh"] if args.sqlite else None,
    )
    result = propose(graph, rows, outcomes, min_samples=args.min_samples)
    if args.output:
        import os

        with open(
            args.output,
            "x",
            encoding="utf-8",
            opener=lambda path, flags: os.open(path, flags, 0o600),
        ) as stream:
            json.dump(result, stream, indent=2)
    print(
        json.dumps(
            dict(
                trajectories=result["trajectories"],
                changed=result["changed"],
                revision=result["graph"]["revision"],
                promotion="none",
            )
        )
    )


if __name__ == "__main__":
    main()
