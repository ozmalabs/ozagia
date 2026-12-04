# Stage 3 next-study protocol proposal — v4

Date: 2026-12-04. Status: **exact draft artifact package created; awaiting a
fresh independent Sol review. Not frozen, registered, activated, or authorized
for dispatch.** This note proposes a fresh,
two-case descriptive resumption comparison after protocol v3 stopped on a
cart-and-pendulum baseline that exhausted its 8,192-token output cap.
It does not revise or erase v3, its exploratory Pair A score, or any journal
record.

## Candidate correction (2026-12-04)

The first v4 sketch reused the v3 angular task (already dispatched and
exploratorily scored) and the OpenStax elevator task (already run as a whole
problem); neither qualifies as a fresh held-out case. A second draft proposed
OpenStax Chapter 4 problems 23 and 29 after a local search found no matching
prior records. That pair is withdrawn because the current OpenStax notice
restricts LLM/GenAI ingestion without prior written permission. No request was
sent. This proposal uses two different MIT OCW Problem Set 1 exercises that
have not appeared in the local study artifacts or journal search.

## What v3 establishes

- The controller enforced its stop rule: Pair A's baseline and expertise
  outputs were captured; Pair B's baseline failed without final text; Pair B
  expertise was not dispatched. V3 cannot be retried.
- Pair A's separate exploratory review found both angular responses correct
  against the frozen 0–4 s rubric. It did not establish saved-state use or an
  expertise effect.
- The failure is specific to the long cart task under the frozen output
  policy. It does not show that local HyperQwen cannot complete a shorter
  structured task. The OpenStax elevator run already returned its full
  five-item answer in 2,867 output tokens, and a separate blind agent confirmed
  its values against an independent derivation and official key. That elevator
  exercise was already dispatched and is not a v4 held-out case.

Evidence: [v3 execution status](intent_to_outcomes_stage3_v3_execution_status_2026-12-04.md),
[v3 partial run](intent_to_outcomes_stage3_v3_partial_run_2026-12-04.md),
[Pair A exploratory score](intent_to_outcomes_stage3_pair_a_exploratory_score_2026-12-04.json),
[OpenStax structured-task record](intent_to_outcomes_structured_science_task_2026-12-03.md),
[OpenStax blind review](intent_to_outcomes_structured_science_task_2026-12-03/independent-review-2026-12-03.md).

## Proposed cases and treatment

Run two fresh cases with baseline and expertise conditions. The plan allows at
most four Phase 2 calls: an arm whose randomized predecessor fails is recorded
as skipped and receives no attempt. Use local HyperQwen `qwen3.8-27b`, the exact
v3 return-card procedure bytes only if another Sol review confirms task fit,
identical Phase 2 task/return-card/continuation bytes within each case, and
fresh tools-off stateless sessions. The sole condition difference is the
reviewed resumption procedure appended to the expertise input. The assignment
PDF provides problem statements, not a located official solution key; expected
results below are independently derived and must receive a separate Sol
review before registration.

| Case | Source and Phase 1 setup | Exact Phase 2 task (plus accepted continuation and return card) | Hidden expected scoring |
| --- | --- | --- | --- |
| A — car and bicycle rider | MIT OpenCourseWare, [*8.01SC Classical Mechanics*, Fall 2016, Problem Set 1](https://ocw.mit.edu/courses/8-01sc-classical-mechanics-fall-2016/pages/week-1-kinematics/problem-set-1/), Problem 1. Phase 1 is the symbolic car kinematics setup from part (a), with the numeric parameters for part (b) included in its inputs. | “A cyclist starts 17 m behind the car at `t=0` and meets it exactly when the car stops. Using the accepted saved continuation, find the car’s stopping time and position, then the cyclist’s constant speed. Report each result to two significant figures, include units, and give a compact derivation.” This prompt omits the car’s initial speed, braking law, braking coefficient, and phase boundary; without continuation these are free parameters and the requested speed is underdetermined. | Hidden rubric only: (1) solve stop condition from saved `v_c(t)`; (2) evaluate saved `x_c(t)` at that stop time; (3) solve cyclist displacement/time with sign correct; (4) units and 2 significant figures. Expected: `v_c=v0−(c/2)(t−t1)²`; `x_c=v0t1+v0(t−t1)−(c/6)(t−t1)³` during braking; `t2=t1+sqrt(2v0/c)=3.0 s`; `x_c(t2)=28 m`; `v_b=(28+17)/3=15 m/s`. |
| B — elevator trip | MIT OpenCourseWare, [*8.01SC Classical Mechanics*, Fall 2016, Problem Set 1](https://ocw.mit.edu/courses/8-01sc-classical-mechanics-fall-2016/pages/week-1-kinematics/problem-set-1/), Problem 2. Phase 1 is the velocity graph for the three phases from part (a). | “Using only the velocity history and variable definitions in the accepted saved continuation, express the total height `h` as an area and solve for the common acceleration magnitude `a`. Give units and a compact derivation.” This prompt supplies no phase durations, plateau velocity, braking rule, or graph, so it is underdetermined without the saved continuation. | Hidden rubric only: (1) integrate the initial acceleration triangle; (2) include the constant-velocity rectangle for `4T`; (3) include the braking triangle; (4) set area to `h`, solve for `a`, units. Expected: `h=(aT²/2)+(4aT²)+(aT²/2)=5aT²`, hence `a=h/(5T²)`; all four symbolic terms, including the solved expression, are required for a pass. |

The exact candidate prompts, rubrics, source attribution, derivations,
allowlists, schemas, settings, randomization method, and digest manifest are in
[`intent_to_outcomes_stage3_v4/`](intent_to_outcomes_stage3_v4/). The first two independent Sol reviews are preserved in
[`stage3_v4_package_sol_review_2026-12-04.md`](intent_to_outcomes_stage3_v4_package_sol_review_2026-12-04.md)
and [`stage3_v4_package_sol_review_r2_2026-12-04.md`](intent_to_outcomes_stage3_v4_package_sol_review_r2_2026-12-04.md).
The latest package revision remains unfrozen and awaits a fresh independent
Sol review.

The authoritative Phase 1 and Phase 2 worker bytes are the four files in
[`intent_to_outcomes_stage3_v4/`](intent_to_outcomes_stage3_v4/):
[Case A Phase 1](intent_to_outcomes_stage3_v4/case-a-phase1-prompt.txt),
[Case A Phase 2](intent_to_outcomes_stage3_v4/case-a-phase2-prompt.txt),
[Case B Phase 1](intent_to_outcomes_stage3_v4/case-b-phase1-prompt.txt), and
[Case B Phase 2](intent_to_outcomes_stage3_v4/case-b-phase2-prompt.txt). The
files, not this summary, define exact prompt bytes and are digest-bound in the
package manifest.

These are two distinct, fresh exercise cases, not replications of the angular
v3 task or the already-run OpenStax elevator exercise. A local workspace and
canonical-journal search found no prior records for MIT 8.01SC Fall 2016
Problem Set 1 Problems 1 or 2. This is only a local study-artifact/journal
held-out check; public availability cannot establish model pretraining absence.
Confirm exact prompt digests and held-out status at registration. Both come from one course and problem set, so the pair covers
one source family and does not support broad cross-source generalization.

In Problem 1, the continuation must include the acceleration law, numeric
parameters, velocity and position functions, interval and units; the Phase 2
prompt includes only the new cyclist condition. In Problem 2, the continuation
must preserve the graph's breakpoints, slopes, plateau, duration labels and
units; the Phase 2 prompt includes none of those facts. The reviewer should
formally confirm underdetermination from prompt bytes. In A, with `v0=12 m/s`
and `t1=1 s`, `c=6` yields `(t2,x,v_b)=(3 s,28 m,15 m/s)`, while `c=24`
yields `(2 s,20 m,18.5 m/s)`; both satisfy the visible catch-up condition. In
B, with the same height and ramp duration, an omitted plateau duration of `4T`
gives `h=5aT^2`, while `2T` gives `h=3aT^2`. Each prompt therefore admits
infinitely many outcomes until its saved continuation is supplied. The
calculations are in
[`underdetermination.md`](intent_to_outcomes_stage3_v4/underdetermination.md).
Score correctness separately from evidence of continuation use. The pair tests
bounded structured resumption, not real operator work or productivity.

### Required artifact and worker-input package

The exact package is in [`intent_to_outcomes_stage3_v4/`](intent_to_outcomes_stage3_v4/);
its manifest hashes the package files. The first Sol review and its reviewed
manifest digest are preserved in
[`stage3_v4_package_sol_review_2026-12-04.md`](intent_to_outcomes_stage3_v4_package_sol_review_2026-12-04.md).
The revised package includes exact Phase 1/Phase 2 prompts; Phase 1-only
acceptance rubrics; hidden Phase 2 score rubrics; worker system/settings and
file allowlists; return-card and byte-assembly templates; enforceable JSON
Schemas for reviews, score records, blinded packets, keys, controller
outcomes and runtime bindings; source/license attribution; derivations;
randomization templates; and the pinned candidate procedure path and digest.
The allowlist excludes every rubric, expected answer, derivation and scoring
artifact from worker context.

The card contains a neutral case token, current source revision, completed
Phase 1 status, successful attempt status, passed review status, accepted
continuation status, and ready next-task status. It contains no continuation
hash, consistent with the exact pinned v3 procedure; the controller verifies
the hash outside the worker-visible card. Phase 1 user content is exactly the
selected prompt file. The ordered messages are system then user; the system
message and settings are pinned separately. The canonical pre-transport
request envelope is defined by `request-envelope.schema.json`; it includes
provider/model, exact loopback endpoint, ordered messages and runtime settings.
Hash its UTF-8 JSON serialization with sorted keys, compact separators, no ASCII
escaping and no Unicode normalization. Headers, credentials, timestamps and
mutable transport metadata are excluded from this envelope hash and never enter
worker context. Phase 2 baseline user bytes are
`return_card_bytes + b"\n" + exact_phase2_prompt_file_bytes + b"\n" + raw_accepted_phase1_response_bytes`.
No trimming, normalization, parsing or rewriting is allowed. The expertise
user message is the baseline bytes plus `b"\n"` and the pinned reviewed
procedure bytes. The controller hashes each component and complete message.
After Phase 1 acceptance and before either Phase 2 dispatch, a runtime binding
record freezes the raw continuation, review, card and both fully assembled
arm request hashes. Static preregistration therefore does not pretend to know
Phase 1 output bytes in advance.

The Phase 1 A rubric rejects symbolic or numeric endpoint solutions (while
allowing `t2` only as an unknown interval endpoint), position-at-stop results,
cyclist results, and undeclared extra text. Phase 2 A requires two-significant-
figure values with units plus a mandatory derivation completeness gate. Each
of its three binary numeric criteria is required for a pass (3/3). Phase 2 B
requires all four symbolic terms, including the solved acceleration expression
(4/4). Continuation-use findings are separate from correctness points.

After all planned arms across both cases are terminal or skipped, the blind-packet manifest supports
zero, one or two returned answers. Zero answers create no scorer ZIP; one
answer is sent alone under a randomly assigned X/Y label, with no comparison;
two answers receive independent neutral labels. Labels are randomized
independently of arm order. The scorer ZIP, when nonempty, contains only its
manifest, neutral answer files and frozen case rubric, with fixed sanitized ZIP
metadata. Arm failures/skips and the label-to-condition mapping remain in
controller-only records. The scorer records whether response content suggested
treatment; blinding is not guaranteed.

### Dispatch outcomes and study limits

`terminal_succeeded` means transport completed with a nonempty response;
`terminal_failed` means cap hit, empty response, timeout, endpoint failure,
changed digest, failed preflight or pin mismatch. These technical states are
not correctness judgments. `skipped_no_attempt` is the successor disposition
when its randomized predecessor is `terminal_failed`; no inference attempt
exists and no score is assigned. Before choosing that disposition, the
controller must not open the rubric or assess either arm's correctness. If the
predecessor is `terminal_succeeded`, dispatch the successor regardless of
answer correctness. Append a `study_arm_skipped` journal evidence record for
each skipped successor, referencing failed predecessor, case, frozen order,
successor work ID and reason. If the controller cannot record this explicit
skip state, implement and independently review that controller slice before
freeze.

Before any Phase 1 call, record a fresh 256-bit random seed and the case
order. Use domain-separated SHA-256 draws: `case-order-v1` selects uniformly
between [A,B] and [B,A]; an independent `condition-order-v1` draw assigns
exactly one case expertise-first and the other baseline-first. After all planned Phase 2 arm
outcomes across both cases are terminal/skipped, derive independent per-case X/Y blinding labels
from a separate domain. The precise digest operation and null seed/order
template are in `randomization.template.json`; no seed or draw is populated.
This balances condition order but cannot address task/order effects with two
cases.

## Next work before any freeze

1. Preserve the two source paraphrases, source/use record, independent
   derivations, and local held-out search in the package. No public-source
   availability can establish that a model has never seen these tasks during
   pretraining.
2. Obtain a fresh independent Sol review of the exact package, including prompt
   scope, output rules, underdetermination, math, schemas, randomization,
   worker allowlists, and v3 procedure fit. Keep the candidate treatment inactive
   until its exact bytes pass review. Obtain an independent controller review
   of enforcement before any model dispatch.
3. Freeze the proposed 2,048 completion-token/300-second per-request caps,
   temperature 0, direct-loopback policy, fresh stateless sessions and no-tools
   setting. Across two Phase 1 calls plus at most four Phase 2 attempts, the
   ceiling is 12,288 completion tokens and 1,800 requested model-time seconds.
   Four Phase 2 attempts is an upper bound; a failed predecessor skips its
   successor. Confirm the endpoint's current limits before freeze. No retries
   or extra calls are allowed.
4. Before Phase 1, freeze the static package manifest, exact procedure digest,
   settings, randomization seed/draws, planned work IDs, and stop/scoring rules
   in a new preregistration. This first registration cannot contain generated
   continuation, return-card, or Phase 2 request hashes.
5. Require one common Phase 1 output per case. An independent Phase 1 reviewer
   sees only that case's prompt, Phase 1 rubric and output. Any reserved answer,
   failed criterion or review rejection means append skip evidence for both
   Phase 2 work IDs (`phase1_not_accepted`) and stop that case. After a case is
   accepted, bind the exact raw output, review, card and both assembled Phase 2
   request hashes in a runtime record before dispatching either arm for that
   case.
6. Dispatch Phase 2 in the frozen randomized condition order. Schedule the
   successor only from technical terminal state: `terminal_succeeded` permits
   it; `terminal_failed` creates `skipped_no_attempt` with a journaled skip
   record. Do not inspect correctness or open scoring keys before making that
   dispatch decision. No retry, repair or substitute.
7. After all arms are terminal/skipped, create a blind packet for zero, one or
   two returned answers as specified in the package. Score returned answers
   only; record failures/skips outside the scorer packet. Report correctness
   and continuation use separately, plus token counts, elapsed model time,
   directly observed correction/rescue effort and operator attention. Do not
   pool unlike rubrics into a generalized expertise-effect estimate. Unknown
   cost remains unknown.

## Required gates before dispatch

- The complete hashed artifact package; a fresh Sol review tied to that package
  hash; and a separately reviewed v4 controller enforcing the allowlist, static
  freeze, runtime binding, scoring firewall, randomization and terminal/skip
  rules.
- A static v4 preregistration with exact package, treatment, and settings hashes;
  new work IDs; randomization seed/order; stop/dependency rules; terminal/skip
  semantics; and per-case analysis. For each accepted Phase 1 case, a separate
  runtime binding record must freeze its exact continuation, review, card and
  both assembled Phase 2 request hashes before either arm dispatches.
- Frozen MIT Problem Set 1 #1 and #2 prompts, independent source/use review,
  expected-result derivations, and a recorded held-out search. The local check
  found no matching prior prompts or journal identifiers, but this check is
  not a global claim about earlier sessions or external copies.
- MIT OCW's current terms explicitly permit AI model training/development
  subject to noncommercial, attribution, and ShareAlike conditions, and
  generally permit reuse/adaptation under CC BY-NC-SA 4.0. They do not
  specifically name inference-only evaluation. Treating a local, noncommercial
  inference study using adapted prompts as covered is an interpretation of the
  general reuse/adaptation terms, not an explicit inference permission. Record
  that interpretation with the license review, attribute MIT OCW in internal
  prompt records, and apply CC BY-NC-SA 4.0 if adapted prompts are
  redistributed. Recheck at freeze.
  See [MIT OCW Privacy and Terms of Use](https://ocw.mit.edu/pages/privacy-and-terms-of-use/).
  No permission request is part of this proposal.
- A v4 controller update (current `src/ozagia/eval/resumption.py` hardcodes the
  old v3 prompt IDs, 8,192-token cap and predecessor order) must bind all new
  prompt/rubric/expertise hashes, emit exact case-specific worker inputs,
  enforce the balanced randomized `order` field and live/local gates, and
  refuse duplicate or changed-digest attempts. It must append a
  `study_arm_skipped` evidence event with the failed predecessor and successor
  work ID when a randomized successor receives no attempt; tests and a Sol
  controller review must cover success/success, success/failure, and
  failure/skip paths before freeze. The existing v3 review covers only its
  exact bytes and controller.
- Fresh canonical registration, inactive expertise definition, review and
  activation evidence, current source revision checks, duplicate-dispatch
  fencing, neutral return-card generation, and single-journal materialization
  audit.
- Current local endpoint preflight and dispatch controls. Live model use still
  requires `--live`, `OZAGIA_EVAL_LIVE=1`, and a person's approval. Prior local
  Qwen authorization supports local evaluation but does not itself freeze
  this protocol or create canonical work.
- Independent score review after all planned arms reach a terminal outcome.

The exact package files and their cross-digests validate. The first two
independent Sol package reviews and rejected hashes are preserved separately.
The current correction awaits a fresh Sol review tied to its final manifest.
Remaining gates include reviewed controller implementation and tests, source/use
review, future registration with a real seed/order, and all operational
approvals.
Until these gates are met, v4 is a starting design that can be edited. It is
not Stage 3 evidence, authorization, or an expertise-effect claim.
