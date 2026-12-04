# Structured science task card: swing equilibrium

Status: **two local structured-task runs scored; not Stage 3 expertise evidence**.

## Frozen source and task

- Source: OpenStax, *University Physics, Volume 1*, Chapter 6, problem 25,
  [problem page](https://openstax.org/books/university-physics-volume-1/pages/6-problems)
  and [official answer key](https://openstax.org/books/university-physics-volume-1/pages/chapter-6).
- Source checked: 2026-12-03. The pages identify the exercise by chapter and
  problem number; recheck the page before a future run and record any changed
  wording or key.
- Task paraphrase: For a 30.0 kg person held at rest on a swing whose two
  supporting ropes are each 30.0 degrees from vertical, find the tension in
  each rope and the magnitude of the horizontal holding force. Use
  `g = 9.80 m/s^2`; report newtons to three significant figures.
- Input digest: SHA-256 of the UTF-8 task paraphrase and declared constants,
  with one trailing newline: `28ce662b11d3ea12336d649c416ca871aaac6428d3bbba2e2801e739902e8684`.
- Licensing: OpenStax textbook material is CC BY-NC-SA 4.0. Retain source
  attribution and license terms when redistributing adapted material. This
  card paraphrases the exercise; it does not reproduce the solution text.

## Expected outcome, derived independently

For equilibrium, the vertical components of the two equal tensions balance
weight: `2 T cos(30 degrees) = mg`. Horizontally, the holding force balances
the sum of their horizontal components: `F = 2 T sin(30 degrees) = mg tan(30 degrees)`.

With the declared values, both results are approximately `169.7 N`, reported
as `170 N`. The OpenStax answer key independently lists `170 N` for each part.
Use an absolute tolerance of `1 N` for numeric comparison at this rounding
level; reject missing units, wrong force identification or an unsupported
equilibrium setup even if one number happens to match.

## Scoring rubric

| Dimension | Points | Acceptance |
| --- | ---: | --- |
| Model and assumptions | 1 | Identifies static equilibrium, equal rope tensions and the given angle measured from vertical. |
| Vertical balance | 1 | Uses `2 T cos(theta) = mg` or an equivalent correct relation. |
| Rope tension | 1 | Gives approximately `170 N` for each rope, with units. |
| Horizontal balance | 1 | Uses `F = 2 T sin(theta)` or equivalent and gives approximately `170 N`, with units. |

Require 4/4 for verified correctness; preserve the individual rubric scores
for diagnosing partial work. Do not let the published key or this expected
outcome reach the worker before its answer is frozen.

## Local HyperQwen run (2026-12-03)

The frozen prompt was sent to the local HyperQwen 3.8 27B endpoint at
`127.0.0.1:18020` with temperature 0. The first attempt, limited to 512
completion tokens, returned an empty final content field. The harness recorded
that attempt as failed before scoring; it did not preserve the response body
or usage. A second attempt used 2,048 max completion tokens and returned a
worked solution. It passed all four rubric items and matched the independently
derived and published results.

| Evidence | Result |
| --- | --- |
| Prompt SHA-256 | `28ce662b11d3ea12336d649c416ca871aaac6428d3bbba2e2801e739902e8684` |
| Model | Local HyperQwen, API alias `qwen3.8-27b` |
| Attempt 1 | Failed: empty final answer captured; no correctness score; usage and cost unknown |
| Attempt 2 | Succeeded: 4/4 rubric; both answers 170 N; 9,659 ms model-call wall time |
| Attempt 2 usage | 148 prompt tokens, 1,613 completion tokens (1,217 reasoning), 1,761 total |
| Cost | Local compute; no provider billing or local energy meter recorded |
| Canonical intent/work/attempt | `openstax-up1-ch6-p25-local-20261203` / `openstax-up1-ch6-p25-answer-02` / `openstax-up1-ch6-p25-hyperqwen-02` |
| Evidence record | `or-00000008-0667e2ba5f0e`; journal at `structured_science_task_2026-12-03/run-store/.ozagia/outcomes/journal.jsonl` |

The attempt and evidence are in one isolated canonical journal. The intent is
left `running`: no human approval decision or satisfaction outcome was
recorded. The expected answer was frozen before inference and cross-checked
against the official key, but scoring was not an independent human review.
The result tests a structured non-code task and the journal's attempt/evidence
path; it does not measure task resumption, expertise, operator attention,
productivity, operational delivery, quota or cost. Full response, score and
runner are retained in this directory. `SHA256SUMS.txt` hashes the prompt,
runner, response, review record and canonical journal.

## Stage use and limits

- Useful for: checking whether task-source, frozen-input, independent-answer,
  rubric, evidence-reference and review records can represent a non-code
  science task; a local model smoke can test answer correctness and tool
  workflow.
- Not evidence of: an open-source issue/PR outcome, real operational work,
  resumption benefit, operator attention, productivity gain, provider cost,
  authorization, privacy or service reliability.
- It does not qualify by itself for the Stage 3 matched
  resume-from-canonical-state expertise comparison. That requires applicable
  Ozagia-managed work, independent held-out cases and the preregistered paired
  procedure.
- No model was called, no canonical intent or journal event was created, and
  no task outcome is claimed in this card.

## Second independent case for a future pair

OpenStax Chapter 6, problem 37 is an elevator dynamics exercise with four
requested results. Paraphrased input: for a `1.70 × 10^3 kg` elevator, compute
cable tension while it accelerates upward at `1.20 m/s^2` for `1.50 s`, while
it then moves upward at constant velocity for `8.50 s`, and while it slows at
`0.600 m/s^2` for `3.00 s`; then give total displacement and final velocity.
Use `g = 9.80 m/s^2` and report three significant figures. This is a separate
source problem from the swing equilibrium case. Freeze its exact paraphrase
and digest before dispatch. Frozen prompt: [`problem-37-prompt.txt`](intent_to_outcomes_structured_science_task_2026-12-03/problem-37-prompt.txt), SHA-256 `8ad61c7fd9db8b6dbea76e58ee527b621327ebe063379625a6d3236aeb280c1b`.

Independent mechanics check gives tensions `1.87 × 10^4 N`, `1.67 × 10^4 N`
and `1.56 × 10^4 N`. Piecewise kinematics gives total displacement `19.4 m`
and final velocity `0 m/s`, matching the official key. This second exercise
was frozen and run locally on HyperQwen. It reports three tensions,
displacement and final velocity as separate rubric items; all five passed.

### Problem 37 run details

The model received the frozen prompt and no answer key. The response matched
all five expected values and showed phase-by-phase force balance and
kinematics. It ran for 12,769 ms and used 228 prompt, 2,867 completion (1,287
reasoning) and 3,095 total tokens. The isolated canonical journal records the
intent, work, successful attempt and current-revision evidence record
`or-00000013-1915db18907a`.

RTX 3090 idle power was sampled four times over two seconds, with a median of
33.44 W and 0% reported utilization. During the model request, 25 board-power
samples peaked at 419.32 W with 100% utilization. Trapezoid integration above
the pre-run idle median estimates 4,511.9 J incremental board energy for the
12.77-second request. This estimate excludes host and network energy, is not a
wall-plug measurement, and could be confounded by another GPU client. The local
service does not provide a dollar-cost meter.

Problem 37 and problem 25 were independently derived before their model runs
and compared with the published OpenStax key after generation. The scorer was
not an independent human reviewer. These two different textbook tasks provide
answer/rubric evidence, not an expertise comparison or operational
productivity result. Stage 3 still requires genuinely resumed canonical
intents, exact activated expertise pins, independent review, direct attention
measurements and stronger quota/cost evidence.

A separate blind review agent later read only the frozen prompts and raw model
run JSON, independently derived both answer sets, and confirmed the existing
4/4 and 5/5 rubric results. It found no material answer errors and concluded
that neither prompt creates a real interruption/resumption dependency; problem
37 is multistep but self-contained. The dated [independent review](intent_to_outcomes_structured_science_task_2026-12-03/independent-review-2026-12-03.md)
is additional model-agent review evidence, not human review or a Stage 3 pair.

## Inactive expertise entries prepared for a future comparison

The same manually authored resume procedure is now defined at version 1 in
each task intent, in the shared journal. Both carry content SHA-256
`c2bdf1a1e5d87803f9c736228d298de91cec1445e4658dc4e8ad5876d6c06c6d` and
applicability `task_domain=structured_physics`,
`resume_from_canonical_state=true`:

| Intent | Definition record | Activation state |
| --- | --- | --- |
| `openstax-up1-ch6-p25-local-20261203` | `or-00000015-4e164d467dee` | Inactive |
| `openstax-up1-ch6-p37-local-20261203` | `or-00000016-4280de26d55a` | Inactive |

No attempt has pinned these entries. The shared-journal definition exposed an
idempotency-key collision across intents; the fix and multi-intent regression
are recorded in the repository implementation. Activation requires the local
TTY to confirm the exact phrase for each scope, for example:
`ACTIVATE resume-canonical-state v1 scope openstax-up1-ch6-p25-local-20261203`.
No activation or with-expertise run is claimed here.

