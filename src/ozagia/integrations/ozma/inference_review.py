"""Offline replay and held-out evaluation. Never applies a routing change."""

import argparse
import json
from pathlib import Path

from ._delta.inference_routing import _digest, _unique
from .inference_calibration import evidence_digest, propose
from .inference_candidate import validate_candidate
from .inference_holdout import evaluate
from .inference_qualification import _load_run, qualify


def _identities(outcomes, field):
    values = {item.get(field) for item in outcomes.values()}
    if not all(isinstance(v, str) and v.strip() for v in values):
        raise ValueError("Missing evidence identity")
    return values


def review(baseline, proposal, training, holdout):
    """Recompute a proposal before scoring separate evidence from the same policy."""
    candidate = validate_candidate(baseline, proposal)
    if not proposal["changed"]:
        raise ValueError("No graph change to evaluate")
    minimum = proposal["min_samples"]
    rows, outcomes = training
    expected = propose(baseline, rows, outcomes, min_samples=minimum)
    if _digest(expected) != _digest(proposal):
        raise ValueError("Proposal does not reproduce from training evidence")
    test_rows, test_outcomes = holdout
    summary = qualify(test_rows, test_outcomes, min_samples=minimum)
    if set(summary["policies"]) != {proposal["policy"]} or summary["incomplete_evidence"]:
        raise ValueError("Expected complete holdout evidence for the same policy")
    stats = summary["policies"][proposal["policy"]]
    if stats["unknown"] or stats["blocked"]:
        raise ValueError("Unresolved holdout evidence")
    if {r["principal"] for r in rows} != {r["principal"] for r in test_rows}:
        raise ValueError("Different evidence principals")
    if outcomes.keys() & test_outcomes.keys():
        raise ValueError("Training and holdout requests overlap")
    for field in ("trajectory", "attempt", "evidence", "work"):
        if field == "work" and not any(
            "work" in o for group in (outcomes, test_outcomes) for o in group.values()
        ):
            continue
        if _identities(outcomes, field) & _identities(test_outcomes, field):
            raise ValueError(f"Training and holdout {field} identities overlap")
    metrics = evaluate(baseline, candidate, test_rows, test_outcomes, min_samples=minimum)
    return dict(
        schema="ozagia.inference.review.v1",
        baseline=baseline["revision"],
        candidate=candidate["revision"],
        proposal_digest=_digest(proposal),
        training_digest=proposal["training_digest"],
        holdout_digest=evidence_digest(test_rows, test_outcomes),
        trajectories=stats["trajectories"],
        metrics=metrics,
        promotion="none",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("proposal", type=Path)
    parser.add_argument("--training", nargs=2, metavar=("USAGE", "JOURNAL"), required=True)
    parser.add_argument("--holdout", nargs=2, metavar=("USAGE", "JOURNAL"), required=True)
    parser.add_argument("--principal", required=True)
    parser.add_argument(
        "--sqlite", action="store_true", help="Read both usage files as private SQLite ledgers"
    )
    args = parser.parse_args()
    baseline, proposal = [
        json.loads(p.read_bytes(), object_pairs_hook=_unique)
        for p in (args.baseline, args.proposal)
    ]
    opts = dict(principal=args.principal, mesh=baseline["mesh"] if args.sqlite else None)
    report = review(
        baseline, proposal, _load_run(*args.training, **opts), _load_run(*args.holdout, **opts)
    )
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
