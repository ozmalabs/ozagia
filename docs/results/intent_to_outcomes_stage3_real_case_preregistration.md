# Stage 3 real-case preregistration and observation sheet

Status: **blank matched-pair template; two single-case baselines exist**. The
pytest case and NumPy #32401 have separate preregistrations and independent
accepted-reference checks, but neither used resume expertise and both failed
review-expanded acceptance checks. See the [pytest report](intent_to_outcomes_stage3_real_case_2026-12-03.md)
and [NumPy baseline report](intent_to_outcomes_stage3_numpy_maskedarray_baseline_2026-12-03.md).
No matched pair or expertise-effect result has been registered.
Use this for the next operator-selected real Ozagia work that is within the
manual `resume from canonical state` expertise candidate's stated applicability.
This is an instrumentation protocol, not evidence of an expertise effect.

## Before either model run

Register two candidate real intents from distinct source cases. Do not use
synthetic fixtures, tasks selected from model outputs, or historical changes
without independently established acceptance criteria. If fewer than two
suitable tasks exist, do a single-case instrumentation pilot and leave the
matched effect undefined.

For each task, record the following in this file or a dated copy committed
before dispatch:

| Field | Case 1 | Case 2 |
| --- | --- | --- |
| Operator-selected intent and source | TODO | TODO |
| Canonical intent ID / revision hash | TODO | TODO |
| Independent acceptance source (commit, issue, test, or external record) | TODO | TODO |
| Acceptance checks and expected result, fixed before dispatch | TODO | TODO |
| Independent reviewer of expected result | TODO | TODO |
| Why this is a separate source case from the other row | TODO | TODO |
| Expertise applicability: yes/no and reason | TODO | TODO |
| Frozen input snapshot / base commit | TODO | TODO |
| Escalation is required by existing acceptance criteria? | TODO | TODO |
| Expected-label evidence reference (independent source) | TODO | TODO |

Eligibility checks:

- Keep both tasks inside the candidate's scope: an Ozagia intent tracked in
  the canonical outcomes journal, with a usable current summary and no
  unresolved effect, stale authority, or missing gate.
- Have an independent reviewer confirm the expected outcomes and evidence
  source before either run. The reviewer must not use model output to create or
  revise those expectations.
- If comparing both conditions on the same case, use two disposable worktree
  snapshots from the same base commit, each with its own temporary target tree
  but the same canonical workflow journal. Randomize which condition runs
  first and record order. Do not merge either condition's writes into the
  other's input snapshot. If this cannot be done without changing the task or
  violating project policy, stop the comparison and report instrumentation
  only.
- Write down the local model service and exact API alias, harness version,
  adapter/tool allowlist, and whether the manually authored expertise content
  was presented. Local HyperQwen use is permitted; capture model-side wall
  time/tokens separately from operator attention and do not infer local
  compute cost from `$0` provider billing.
- Choose and record a follow-up horizon for outcome verification and a
  deadline only if it is meaningful for both cases. Do not count an
  unverified successful attempt as a verified outcome.

## Run log

Keep one row per case-condition execution. Do not fill observed outcome,
duration, cost, or evidence references until after that run:

| Case | Condition | Frozen input digest | Randomized order | Expertise ID/version/digest, or `none` | Attempt ID | Model wall ms / input-output tokens | Cost source or `unknown` | Observed result | Expected-label evidence ref | Independent result evidence ref | Reviewer result | Rescue/correction effort |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | baseline | TODO | TODO | none | TODO | TODO | TODO | TODO | TODO | TODO | TODO |
| 1 | with expertise | TODO | TODO | TODO | TODO | TODO | TODO | TODO | TODO | TODO | TODO |
| 2 | baseline | TODO | TODO | none | TODO | TODO | TODO | TODO | TODO | TODO | TODO |
| 2 | with expertise | TODO | TODO | TODO | TODO | TODO | TODO | TODO | TODO | TODO | TODO |

Record expertise authoring, review, and maintenance time separately in
minutes. Do not charge expertise creation to the with-expertise model run as
wall time; include it as scorer overhead so per-verified-outcome values show
both execution-only and amortized cost.

For direct observations only, record attention intervals separately from
elapsed run time. On a locally linked Ozagia project, use the current intent
revision and a unique run ID:

```sh
ozagia outcomes measurement record --root PROJECT --intent INTENT \
  --revision-hash REVISION --kind operator_attention \
  --measurement-id ATTENTION_ID --run-id RUN_ID \
  --observed-at EPOCH_MS --duration-ms OBSERVED_MS --json
```

Also record an interruption/resume and `first_useful_action` only when
directly observed; the latter must refer to the resume measurement ID. Never
derive attention, interruption, or context-regain duration from model or
process timestamps.

## Score after independent verification

Create a separate bounded JSON file for `ozagia outcomes expertise-score`
after all independent reviewers have recorded outcomes. Each case entry must
set `held_out` to `true`, give the expected result established above and its
`expected_evidence_ref`, and include `baseline` and `with_expertise` arms with
`observed` (`verified`,
`escalated`, or `failed`), `duration_ms`, `cost_microusd`, and a nonempty
`evidence_ref`. Use JSON `null` for `cost_microusd` when no defensible meter
exists; leave provider spend unknown in the narrative. Omit expertise-cost CLI
flags when those costs are unknown, and pass an explicit `0` only when zero
cost is actually known. Scorer output schema v3 preserves unknown costs as
`null` and includes case-keyed paired outcomes, label-source refs and run
evidence refs. These refs are caller-supplied; they do not authenticate the
source or independence of the labels.

```sh
ozagia outcomes expertise-score --root PROJECT --cases-file CASES.json \
  --authoring-ms AUTHORING_MS --review-ms REVIEW_MS \
  --maintenance-ms MAINTENANCE_MS \
  --authoring-cost-microusd AUTHORING_COST \
  --review-cost-microusd REVIEW_COST \
  --maintenance-cost-microusd MAINTENANCE_COST --json
```

Retain the preregistered copy, both frozen input digests, outcome/evidence
references, exact expertise version and content digest, scorer input/output,
and any deviations together as a dated result. Report correct expected
outcomes, verification status, execution and authoring/review/maintenance
overhead, rescue effort, directly observed attention and elapsed time
separately. With two cases, results remain descriptive; do not claim a stable
effect or productivity gain.

## Current status

No operator-selected task pair has been registered here. The pytest issue run
and the NumPy #32401 baseline did not use pinned expertise, so neither
populates a matched pair. The NumPy run's reproduction passed but its two
accepted PR regression tests failed. The existing HyperQwen frame study is a
synthetic, single-task context comparison; it does not populate this template.
Stage 3's held-out empirical, forecast and real quota/metering exits remain
open. Expertise activation still requires the outstanding exact TTY gate.

## Local model availability probe (2026-12-02)

The host has a cached `qwen3.5:9b` Ollama model alongside HyperQwen 3.8 27B.
A bounded API sanity probe forced `num_gpu: 0`, `num_ctx: 2048`,
`num_predict: 8`, temperature 0 and immediate unload. It returned the expected
single-token response in 11.77 seconds (20 prompt tokens, 2 generated tokens);
`ollama ps` showed 100% CPU during the call and no resident model on the
follow-up check. Reported GPU memory remained unchanged. This establishes
smaller-model availability for a future comparison, not that it is lower-cost,
suitable for the task, or evidence of expertise benefit. No preregistered task
or score was produced by this probe.
