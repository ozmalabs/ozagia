# A5 offline intent-routing evaluation

**Status: offline replay only; no rollout qualification.** U4 is blocked, so this result does not promote production routing and performs no live probes, model calls, dispatches, reservations, or writes.

## Evidence and scope

The replay uses the frozen synthetic A0 catalog (`catalog-synthetic-7`) and its six cases from `tests/fixtures/intent_a0.json`, with the A1 policy and A2 `resolve_shadow` semantics, plus U5's explicit read-only/effect-refusal boundary. A0 contains no frozen recommendation/outcome records for every comparison baseline; therefore outcome-based comparisons cannot responsibly be inferred from route expectations.

`scripts/intent_eval.py` defines a deterministic JSON input contract (`ozagia.intent_a5.v1`) for future frozen records. It compares shadow, frozen manual, frozen default, and leave-one-out simple per-task-majority recommendations. It surfaces host-locality, verified availability, and task-capability violations. Missing baselines and outcomes remain unavailable; the report lists latency, cost, verified quality, interventions, and duplicate effects as unavailable where no labels exist.

## Current replay conclusion

- Shadow recommendations remain recommendations, not authority; `dispatches=0` and `model_calls=0` for this evaluator.
- A0 covers fresh-evidence reuse, a local change candidate, unavailable independent reviewer, mandatory manual pin, empty catalog, and conflicting constraints. Expected unresolved cases stay blocked rather than routing remotely.
- There are no verified task outcomes, actual costs/latencies, intervention counts, or duplicate-effect measurements in A0/U5 fixtures. No ranking-quality or rollout-tolerance claim is made.
- Constraint violations are counted per baseline when a recommended deployment is non-local under `host_only`, unavailable without verified availability, or lacks the task capability. Missing recommendations do not count as safe successes.

## Reproduction

Run focused checks:

```sh
python -m pytest -q tests/test_intent_a5.py tests/test_intent_a2.py tests/test_intent_a0.py tests/test_intent_u5.py
```

Replay a frozen input and write a JSON report:

```sh
python scripts/intent_eval.py path/to/frozen-a5.json --output intent-a5-report.json
```

## Blockers

U4 qualification remains blocked. A5 cannot approve adaptive ranking or rollout until U4/U5 release gates pass and a frozen, task-stratified dataset includes comparable manual/default recommendations plus verified outcome, cost, latency, intervention, and policy/effect evidence. This report is not production promotion evidence.
