# Offline route policy (MR1 / early MR2)

Standalone Rust library `evaluate(Request)` and one-shot JSON stdin/stdout
simulator for the [routing design](../../../docs/plans/2026-12-17_adaptive_model_routing.md).
No registry mutation, live inference, authentication or dispatch. Run here:

```sh
cargo test --locked --offline
cargo run --locked --offline --quiet < example.json
```

The synthetic plans have identical error probability. Early independent review
changes the expected consequences: `reviewed` costs 10 + 2 vs `draft` 2 + 91.
Change `objective` to `lowest_cost` to prefer direct user cost, or set
`local_only: true` to exclude the remote route. This example explicitly allows
exploration (`min_acceptance: 0`), not production qualification.

## Input boundary

Start from [example.json](example.json). `snapshot` pins caller-supplied facts;
`scope` must match `replay.scope`. `phase` and `rubric` must match log values.
Use a versioned rubric for a comparable task family, difficulty, context and
intended use, not a global repository average. Input is bounded to 16 MiB.

* **MR0 / B4:** `replay` is the complete validated projection from
  `ozagia.eval.route_evidence.replay` at `a280b02`, **not raw events**. Pass
  authorized, independently verified evidence only. Attempts are in decision
  order. Join `id`, `catalog_id`, `model_revision` and the entire `execution`
  object exactly. The first reviewed attempt per task revision contributes
  one latest verdict; reopening withdraws it. Missing verdicts give no credit.
  Use distinct qualified task revisions; exclude correlated tasks and immature
  evidence upstream. This is reviewed-artifact acceptance, not delivery rate.
* **B3:** prefilter disclosure; even rejected candidates appear in the report.
  `eligible` attests upstream compatibility, authorization and independence;
  `available` reflects current health and quota. `local` covers all helpers.
  Price, availability and quota are caller-provided snapshot facts; a new
  preview can compare changed snapshots, but it cannot observe or reserve a
  concurrent quota race. Recheck and reserve atomically at dispatch elsewhere.
  Supply candidate `cost`, `cost_ceiling`, `delivery_ms` including verification,
  queue, retries and user quota effects. `max_cost` gates the ceiling, not the
  estimate. Recheck and reserve at dispatch elsewhere. No simulator output is
  a grant. `deadline_ms` compares estimated duration, not a guaranteed SLA.
* Use a common integer cost unit. Provide `residual_loss` directly or disjoint
  `scenarios` with `error_ppm` (sum ≤ 1,000,000) and conditional first-detection
  stages (sum = 1,000,000 per scenario). Include remaining exposure at horizon;
  harm excludes direct cost. Round total loss up once. Unknown is not free.
* **Assurance:** `confidence` is `P90`, `P95` or `P99`. `min_acceptance` and
  optional `min_skills` (e.g. `{"viability":0.7,"migration":0.8}`) use lower
  Wilson bounds. Only explicit Boolean verdict dimensions count. For policy
  `max_escape:{"identity":0.01}`, each route supplies **separate** mature
  `harms:{"identity":{"hits":0,"total":1000}}` counts; upper bounds apply.
  These are marginal, one-sided, independent-trial estimates, not simultaneous
  confidence or proof of safety. Unknown skills and risks fail positive demands.
* `lock` overrides `phase_pins` (phase → exact deployment ID); neither bypasses
  constraints. Missing or blocked pins never fall back. `auto` minimizes direct
  + residual cost, `lowest_cost` direct cost, `fastest_delivery` elapsed time,
  `highest_quality` smoothed acceptance. Optional `prior` in [0,1] contributes
  two equivalent observations for prediction only (default mean 0.5). Ties
  prefer predicted acceptance then stable route ID. A probability is not a
  graded artifact score. Review the actual artifact separately before use.

`selected: null` means no fit; inspect `assessments[].reasons`. Malformed
requests exit 2. Keep the pinned input alongside the report for replay.

## B3/B5 portfolio preview

Generate a preview request from an authorized graph export plus a validated
MR0 replay and explicit candidate plan:

```sh
.venv/bin/python -m ozagia.eval.route_request replay.json plan.json \\
  --portfolio graph.json --task-id ozma-sdk-coherence:sdk-coherence-01:C0 \\
  --authorized-replay-scope b4-fixture > preview.json
cargo run --locked --offline --quiet --manifest-path Cargo.toml -- \\
  --portfolio-preview < preview.json
```

The candidate plan is exactly `{phase, rubric, policy, routes, inquiry}`; each route is
`{approved: bool, route: ...}`. `inquiry` is bound to `evidence_snapshot_digest`
and records the consequence, affected parties, intended recipient outcome,
acceptance evidence, plausible cases, and non-combined alternative costs. Each
case lists actions acceptable in that case. Sufficient evidence or any action
acceptable across all plausible cases prevents model candidates from being
eligible in the preview. Otherwise model assistance is merely a candidate when
explicitly permitted; no model is called and no route is authorized. The
recipient outcome remains unverified unless reported, and contribution remains
unestablished until measured against a stated alternative.

`--authorized-replay-scope` must come from the caller’s access decision. The
graph digest and event-export scope are distinct pins. Python uses
`build_portfolio_preview` to check task membership, readiness, and the explicit
replay scope before producing this envelope. This boundary is not itself an access-control system; callers must authorize both exports.

The crate also exposes `preview_json(Value)` and the one-shot CLI flag
`--portfolio-preview`. It accepts a bounded `ozagia.portfolio.v1` graph
projection (the caller must obtain it through the authorized portfolio CLI), one
qualified task, a pinned snapshot digest, and route candidates with an explicit
caller approval attestation. It refuses a preview when the requested qualified task ID appears more than once; the queue/view projections surface such IDs as ambiguous rather than selecting one by row order. A task must also carry `source_revision_state: "current"`; missing, dirty, stale, unavailable, unpinned, and partial source rows refuse preview rather than entering the routing candidate set. Source freshness is distinct from CI status: current-source tasks with unknown CI can remain preview candidates, but the preview does not certify them. Preview eligibility is checked by the shared Rust portfolio-queue projection, including consistency between declared prerequisites and graph edges and verified completion of resolved prerequisites; the preview does not maintain a second eligibility rule. That attestation is not an authorization grant; the
caller must validate locality, compatibility, disclosure, quota and cost before
setting it. It binds replay scope to that digest, rejects blocked, completed, ambiguous,
and out-of-scope tasks. Status must be known and nonterminal; `Open` with
unknown CI remains a preview candidate, but a task whose status is literally
`unknown` is refused. Unapproved candidates remain excluded assessments, and
selection delegates
all routing decisions to `evaluate`; it has no provider discovery, grant,
registry write, or dispatch API. Missing risk metadata defaults to elevated;
per-task risk sets the floor (`routine` 0.80, `elevated` 0.90, `critical`
0.95); caller policy may raise but cannot lower it. These are conservative
policy defaults, not calibration results. Route candidates, cost, deadline, rubric and replay
remain explicit inputs; the preview never infers them from plan prose.

## Handoff

* B4: automate replay → request checks. Manual bridge against the scripted B4
  four-attempt export `b4-fixture`, phase `implementation`, rubric
  `calculator-cli-v1`, deployment `b4-loopback` credited only `resumed:review-2`.
  The fixture has no measured route pricing or graded skill evidence.
* B3/B5: wire an offline preview from authorized snapshots. Next: freshness and
  independent cohort selection, time/price sources, conditional quality and
  calibrated benchmarks, confidence defaults by commitment, verifier provenance,
  shared budget admission and held-out evaluation. Preserve manual resolution.
