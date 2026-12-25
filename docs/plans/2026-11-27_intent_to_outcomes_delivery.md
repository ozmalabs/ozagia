# Ozagia intent-to-outcomes staged delivery plan

**Evidence boundary.** Some historical review artifacts named below are absent from this checkout. Their paths are retained for provenance. Verify the original inputs before relying on an untracked result. The [tracked v5 bundle](../results/intent_to_outcomes_stage3_v5/README.md) covers only its stated scope.

2026-11-27. The [product specification](../intent_to_outcomes_spec.md) governs behavior. This plan gives each stage a usable increment and an exit test. Stages are dependency milestones, with no calendar or release commitment.

Status: plan state refreshed 2026-12-06. Stage 0 complete; Stage 1A complete; Stage 1B local approval and
application complete on 2026-12-02. The user approved the exact proposed
`docs/ops.md` change, which was applied through the edit transaction and
recorded in the primary checkout's canonical outcomes journal. Stage 2's
local/offline exit passed on 2026-12-02; Stage 5's stated exit passed on
2026-12-03. **Latest Stage 3 status (2026-12-06):** the v7 six-call Qwen4
study completed, both cases passed independent Phase 1 review, and all four
blinded Phase 2 answers scored 3/3. Two matched pairs showed equal rubric
outcomes; they do not establish a general expertise effect. Stage 3 remains
open pending the forecast/backtest and quota-calibration exit evidence; cost
is unknown and human attention/correction was not observed. See the v7 study
report (untracked reference: `../results/intent_to_outcomes_stage3_v7_qwen4_study_2026-12-06/README.md`).
Stage 1B's evidence/store-boundary decision retains the outcomes
journal as the sole canonical workflow store; pilot characterization is
provisional, not a production or productivity claim. Stage 3 has two
single-case software-library runs without resume expertise and two
preregistered MIT OCW cases whose Phase 1 outputs passed independent,
digest-bound agent review. The tools-off task-fit redesign is frozen as
protocol v3, registered in the primary journal, and independently reviewed.
Only Pair A's expertise and baseline arms were dispatched. The v2 Phase 2 work
is stale and v3 work is registered on revised current intents. Pair A's
expertise and baseline arms succeeded; Pair B's baseline attempt exhausted the
8,192-token cap without a final answer, and Pair B expertise was never
dispatched. v3 is non-retryable.
A separate one-case exploratory review found both angular responses pass the
frozen requested-interval criteria; it does not establish saved-state use or
an expertise effect. The local HyperQwen endpoint required stopping the two
authorized SillyTavern GPU services. Both `sillytavern-chatterbox` and
`sillytavern-koboldcpp` are currently exited; KoboldCpp previously required
SIGKILL after it did not stop on SIGTERM. Do not infer they are available from
the earlier pilot record. After confirming sufficient GPU memory, the
configured HyperQwen service was started and its authenticated loopback API
reported `qwen3.8-27b`. One guarded v4 study was subsequently run: it ended
inconclusively, with one CASE_B prompt/rubric mismatch and one CASE_A empty
response at the 2,048-token cap. Neither case produced a matched expertise
comparison. The run is not retried. **Current v5 update (2026-12-04):** a
versioned, hash-pinned offline package and controller now cover exact request
binding, receipt-bound finish, skips, scoring embargo, and v4 replay. Follow-up
hardening adds
Phase 1 registration pins and Phase 2 runtime-binding pins, validates attempt
starts against them on replay, and uses bounded no-follow reads for v5 package,
caller-supplied, and canonical study artifacts. Independent audit found no
remaining v5-specific unbounded reads in the scanned paths. The CASE_B prompt
and rubric now align; a typed runtime-binding event carries the canonical
binding, and replay derives both arms' request hashes from it. The
outcomes/resumption groups passed 161 tests, with a consolidated adversarial
replay test also passing. A fresh Sol review of predecessor manifest
`e07129ba68abf736272f6eb650b6c5b3e3450ef90844fcd7f21c074b7dc6ec0d` found five
issues: CASE_B could pass without its requested height equation; native HTTP
reads lacked a hard total deadline and accepted missing/negative completion
status; replay did not recompute Phase 1 request hashes; and preregistration
had no exact-review hold. The current manifest is
`bde4aa0b154c608c3f1bea5f10134bec6b0562538e28a68d266b50f3d84eab1b`; it adds a
scored height equation. Registration recomputes the Phase 1 request pins at
commit; replay verifies that the registration content matches its committed
content-addressed artifact, while dispatch compares current package bytes and
records a preclaim failure if they changed. Native transport interrupts paced
reads at the monotonic deadline and requires `finish_reason="stop"` for
custom-system-prompt studies. The combined focused regression batch passed
308 tests; repository Ruff passed. This batch includes the project workspace
and registry isolation checks, the added local
reschedule/revision/hold/notification regression and the Stage 7 fetched-package
evaluation journal tests; neither closes its stage's external trust and
operations criteria. Registration still lacks an enforced
current-review hold, and the revised package/controller needs fresh exact-hash
Sol review. Pure replay relies on canonical store validation of runtime-binding
hashes rather than reopening the binding artifact to recompute them. The previous clean full suite passed
8,342 tests before these final v5 changes. The current-tree full-suite attempt
was stopped at the user's request at about 32% while system I/O was severely
throttled; one failure marker appeared before interruption, so this tree has
no completed full-suite result. The isolated resource-monitor test passed.
V5 received a fresh passing exact-hash Qwen4 review and completed the
non-retryable r11 study under the user's separate run approval. One case
produced a scored pair; the other was rejected at Phase 1, so Stage 3 remains
open. New cases require a new registration and fresh current-hash review
before dispatch. See the r11 report (untracked reference: `../results/intent_to_outcomes_stage3_v5_qwen4_final_exact_review_r11_2026-12-05/README.md`), [current v5 status](../results/intent_to_outcomes_stage3_v5_current_status_2026-12-04.md), [predecessor Sol review](../results/intent_to_outcomes_stage3_v5_sol_review_2026-12-04.md), [receipt-hardening
record](../results/intent_to_outcomes_stage3_v5_receipt_hardening_2026-12-04.md),
[replay-pin hardening record](../results/intent_to_outcomes_stage3_v5_replay_pin_hardening_2026-12-04.md),
[implementation record](../results/intent_to_outcomes_stage3_v5_implementation_2026-12-04.md),
[v5 proposal](../results/intent_to_outcomes_stage3_v5_revision_proposal_2026-12-04.md),
and [independent readiness review](../results/intent_to_outcomes_stage3_v5_independent_review_2026-12-04.md).
The NumPy HyperQwen run
exposed a gap between fixing the reported crash and passing the accepted PR's
fill-value regressions. Stage 4 has a bounded public calendar source, local
loopback ntfy delivery with a journal-matched receipt, and service catch-up
evidence. The local notification test preserved its required approval gate
after reopening the canonical journal; it did not record a human response.
The PGDay Boston provider's dated posts and current
ICS confirm a real correction, but its feed lacks `SEQUENCE`, so Ozagia
correctly refused to import that revision. Separately, the ACV 2026 feed
published the same UID with `SEQUENCE:1`; paired with the publisher's retained
announced date (reconstructed, not an archived ICS response), it advanced the
canonical occurrence to revision 2 under inspect-only policy. A temporary
installed unit verified timer catch-up after downtime. A subsequent disposable
integration fetched the same live ACV feed through the HTTPS supervisor,
reevaluated reconstructed revision 1 as live revision 2, held the routed work's
required gate, and sent one receipt-bearing notice to a local ntfy container;
a duplicate poll made no further write or send. The prior revision remains a
reconstruction, and the journal was temporary. Manager/host restart recovery,
a named human response, and a provenance-linked staffing snapshot remain
unverified. Stage 6 has an AWS/Kiro identity lead and tested local Podman
lifecycle/caps, plus an EC2 adapter smoke against AWS's local Emulator. These
emulator receipts do not prove real cloud cost, credits, shared-pool behavior,
or teardown. No approved cloud capacity provider or spend cap is recorded.
Stage 7 has Matthew Parslow (`matt@ozmalabs.com`) as the organization contact, with
publisher/key and policy details pending. A current-source reconciliation
resolved the local persisted-comparison file-boundary finding; no tests were
rerun for that reconciliation. Organization trust, hosted publication/fetch,
and withdrawal evidence remain open. Stages 3, 4, 6 and 7 remain open. A
separate OpenCode Go DeepSeek V4.1 baseline on the NumPy issue passed the two
accepted PR tests; it used an abbreviated prompt and the accepted merge with
its production fix reverted, so it is a task variant, not an exact
replication. OpenCode reported $0.00 session cost; allowance usage remains
unknown.
The final full suite on the current tree (2026-12-04) passed 8,342 tests,
skipped 40 and emitted 6 multiprocessing fork warnings in 1,347.80s on Python
3.14.8; this invocation did not set the remote-worker target. The separately
target-enabled SSH executor suite passed 20 tests against `matt@192.168.40.19`.
Full Ruff, generated docs and `git diff --check` also pass. See the
[verification record](../results/intent_to_outcomes_repository_verification_2026-12-04.md).
**Stream A update (2026-12-05):** the preregistered Stage 1B Qwen4
independent-task replication completed in its frozen six-session order. All six
visible checks passed; full registered outcomes were A 3/3 and B 0/3, meeting
the exploratory prediction on one synthetic task. The result does not close
Stage 1B's broader characterization exit. The preregistration, run records,
post-run audit and hashes are preserved in the [replication bundle](../results/intent_to_outcomes_stage1b_qwen4_report_path_replication_2026-12-05/POST_RUN_AUDIT.md).
Stage 3 v5 received a fresh passing Qwen4 exact-hash review, was registered
with the user's approval, and completed one non-retryable study. CASE_A
produced one scored baseline/expertise pair with equal 3/3 outcomes; CASE_B
Phase 1 was rejected for omitting an explicit velocity unit, so its Phase 2
arms were skipped. Only one held-out pair yielded results, cost remains
unknown, and Stage 3 remains open. See the r11 study report (untracked reference: `../results/intent_to_outcomes_stage3_v5_qwen4_final_exact_review_r11_2026-12-05/README.md`).

The v6 candidate has independent source screening, a passing Qwen4 static
task-fit/package review, and corrected prompt/rubric sign and unit bindings.
The separately versioned v6 controller and replay/score path now preserve v4/v5
semantics. A fresh Qwen4 exact-hash implementation/package review passed with
no findings. Read-only replay found and fixed a legacy v5 receipt-schema
compatibility gap; replay passed at 253 records/38 intents after the fix and
at 267 records/45 intents after recording the review and six-work draft. The review is
recorded on the accepted v6 registration-owner intent, but no study registration
or model dispatch has occurred. An uncommitted six-work registration draft is
prepared on the accepted owner intent. A specific-study approval reference
remains required before registration or dispatch. The user determined that
this study is local inference only, without model training or fine-tuning, and
is intended as non-commercial use; canonical evidence is
`or-00000268-162f4bb5ffcf`. This is an owner-stated intended-use decision, not
an independent legal opinion. The prepared MIT inquiry was not sent. These
results do not close Stage 3. See the v6
implementation review (untracked reference: `../results/intent_to_outcomes_stage3_v6_qwen4_exact_review_2026-12-05/README.md`), static task-fit review (untracked reference: `../results/intent_to_outcomes_stage3_v6_task_fit_review_r3_2026-12-05/README.md`), source screen (untracked reference: `../results/intent_to_outcomes_stage3_v6/source-screening-evidence.md`), and candidate package (untracked reference: `../results/intent_to_outcomes_stage3_v6/README.md`).

See the license terms recheck and recorded owner decision (untracked reference: `../results/intent_to_outcomes_stage3_v6_license_terms_recheck_2026-12-05.md`).

Empirical, operational and external integration evidence remains open;
see the
[provisional starting baseline](../results/intent_to_outcomes_starting_baseline_2026-12-01.md),
[roadmap plan-state audit](../roadmap.md#plan-state-audit), and [Stage 1
implementation record](2026-11-27_intent_to_outcomes_stage1.md).

## Architecture direction

## Delivery streams

Delivery is split into two coordinated streams. They share product direction,
contracts and review, but have separate milestones so management UI work does
not block the current intent-to-outcomes work.

### Stream A — intent-to-outcomes (this plan)

Continue Stages 1B–7 and close each stage only against its existing exit
criteria. Stage 0, Stage 1A, the provisional local Stage 1B exit, Stage 2's
local/offline exit and the stated constrained Stage 5 exit remain passed.
Stages 3, 4, 6 and 7 remain open as described in the status above. Keep the
canonical `<state>/outcomes/` journal as the sole workflow-state writer, and
retain the existing human approval gates for live model calls, external
effects, spending and organization-controlled publication. The immediate
Stage 3 work is to obtain the specific-study approval reference before
committing the prepared v6 registration; the implementation review alone does
not authorize a v6 call. The v6 package passed source/task-fit/rubric review,
and its separately versioned controller passed fresh exact-hash review with
canonical evidence on intent `s3v6q4-20261205-reg`
(`or-00000255-a13a357bdfe1`). Preserve v4/v5 replay and require current-hash,
registration, and live-call gates. Advance the specific missing exit evidence
for Stages 3, 4, 6 and 7; report open external gates as open rather than
simulating a pass.

### Stream B — Ozagia website and project management

Build the Ozagia product website and project-management experience so Ozagia
can replace Dev Manager for this work. The scope includes project discovery
and setup, project membership and roles, project settings, project work lists,
decisions, evidence and activity views, and the review/approval surfaces
needed to operate projects. The management stream has its own detailed
[delivery plan](2026-12-04_website_project_management_stream.md).

Stream B may begin with read-only discovery and projections in parallel with
Stream A. It consumes versioned Ozagia contracts and the outcomes journal's
derived views. Workflow status, attempts, decisions, approvals and evidence
remain authoritative in the canonical outcomes journal; the website must not
introduce a second workflow lifecycle or status database. Project identity,
membership and presentation preferences may have their own persistence where
needed, but workflow transitions must call Ozagia's existing authorized
operations and be journaled there. UI visibility never grants authority.
Changes to these integration contracts are coordinated with Stream A and
reviewed for replay, authorization, provenance and migration impact.

The Stage 1 implementation established the durable outcomes journal in
`<state>/outcomes/` as the canonical record for intent revisions, work,
attempts, effects, gates, decisions and evidence. It is separate from
`DevMemory` and the receipt-oriented `DevSession` graph. This is the shipped
pilot architecture; do not describe the Ocelot graph or `DevSession` as the
current canonical workflow store.

The workflow model is graph-native: typed intent, work, attempt, effect,
decision and evidence records are joined by durable relations and replayed into
derived views. A DAG may describe or validate dependencies; it is not a second
canonical state store.

**Store-boundary decision (reaffirmed 2026-12-02): retain the outcomes journal
as the single canonical workflow store through Stages 1–7.** All canonical
workflow state changes go through `<state>/outcomes/`; `DevSession`, code
graphs, remote workers and UI projections remain derived/read-only with
respect to workflow state. A remote worker may keep scoped idempotency,
receipt or target-fencing data required to protect one external effect, but it
must not own or replicate the workflow journal. Every workflow transition and
operator decision remains authoritative in the local canonical store, and
remote results reconcile back through its effect API. The Stage 1 journal is
the only current implementation
that demonstrates append locking, fsync, idempotency, hash-chain validation,
torn-tail recovery, fail-closed interior-corruption handling, and durable
effect/gate replay. Ocelot `substrate_rs` remains a possible storage adapter,
not a second writer or required dependency. The Stage 0 recommendation for
graph-native semantics still stands; it did not establish physical adoption of
the Ocelot store. Reconsider migration only after an adapter conformance study
proves these journal guarantees, crash/replay equivalence, and a bounded
migration/rollback path on representative workloads. No such evidence exists
today, and migration is not a Stage 2 prerequisite.

Keep Ozagia as owner of intent lifecycle, project binding, policy, evidence
provenance and integration behavior. Reuse Ocelot's typed graph, persistence,
scoped aperture/frame concepts and graph-resolved action patterns only where
their guarantees have been demonstrated at the chosen store boundary. Resolve
the effective aperture for each requested operation at the point of effect,
scoped by identity, linked projects, intent revision, assigned capability and
applicable approval. Revision changes or revocation invalidate stale authority.
Use target fencing/idempotency where available and explicit
uncertain/reconciliation states where exactly-once effects cannot be
guaranteed.

Make the UI a lightweight, dynamic projection of the same scoped graph, not a second workflow state model. Define a small versioned view contract for nodes, typed relations, status, available operations and evidence references. Present a compact accessible work list by default, with graph exploration when useful. Render known node and operation types with reusable components and provide a readable generic fallback for extensions. The UI may request an operation but never authorizes it; the backend resolves the effective aperture and records the result. Keep presentation state separate from canonical workflow state.

Keep the existing Python integration and adapter layer for the current pilot.
Measure total resident memory and process count on the representative workflow,
including idle and active states, before choosing a Rust worker/runtime
boundary. Consider that boundary only if it reduces the measured footprint or
simplifies deployment without duplicating graph, policy or adapter behavior.
Keep operation and store contracts versioned and language-neutral.

Future interoperability goal: make Ozagia usable with an external agentic data
plane, including Redpanda Agentic Data Plane, through open interfaces such as
MCP, A2A, OAuth/OIDC and OpenTelemetry. The crossover is broader than message
transport: agent identity, delegated user context, governed tool/data access,
model routing and budgets, event-triggered and human-gated work, and replayable
traces all touch this plan. Ozagia remains responsible for intent lifecycle,
graph state, evidence provenance, effective aperture and effect-time checks.
An external data plane may host or mediate model/tool traffic, but its identity
or allow decision does not silently grant Ozagia operation authority.

## Reusing completed tasks as evidence across stages

Use referenceable tasks wherever a stage includes coding, research, validation,
review or structured problem solving. Draw from three task families:

1. **Completed repository work:** prefer an issue, merged pull request,
   maintainer review and accepted checks. For science or engineering
   repositories, tasks need not change software: a completed analysis, design
   choice, calculation, experiment interpretation, data validation or
   reproducibility report can qualify when its primary outputs and independent
   acceptance criteria are available. Prefer an issue or request, review
   discussion and accepted result; a published dataset, specification or
   worked solution can provide the reference when no PR exists. Freeze the
   repository/data revision and preserve the review and result trail where
   available.
2. **Structured learning exercises:** use a named textbook or authoritative
   website exercise with a stable edition/version, problem identifier and
   published answer key, worked solution or scoring rubric. Record a concise
   paraphrase and link to the source rather than copying a full exercise or
   solution. Independently derive/check the expected answer before dispatch;
   note ambiguity, rounding tolerance, units and rubric dimensions. Keep the
   reference answer hidden from the worker until its first attempt is complete.
   Treat this as a source family available across the plan: choose an exercise
   only when its answer or rubric measures the stage's stated criterion, and
   pair it with the stage's own operational evidence where needed.
   For a resumption or expertise comparison, prefer a short learning sequence:
   first establish a prerequisite concept or partial derivation, interrupt the
   tracked work, then ask a later held-out problem that depends on carrying
   forward that state. Freeze both stages, the interruption point, the
   available continuation record and the later scoring rubric before the
   baseline run. A self-contained exercise remains useful for checking answer
   scoring and workflow, but cannot establish a resumption benefit. Do not
   expose the later answer key or held-out prompt to the worker early.
3. **Other referenceable science/engineering tasks:** use a frozen dataset,
   protocol, specification or benchmark with a documented reference result
   and independent evaluator. Include non-coding work such as selecting a
   design against stated constraints, deriving a result from measurements,
   checking an analysis or interpreting a reproducible experiment. Record the
   exact inputs, units, assumptions, provenance and limits of the reference
   (for example, simulation assumptions or measurement uncertainty).

Select tasks for the stage's actual exit criterion. Structured exercises are
useful for measuring answer correctness, reasoning, tool use and scaffolding;
they do not establish real operational outcomes, productivity gains, human
attention, provider cost, authorization, privacy or service reliability. A
green result on an unrelated task cannot close an operational, security,
privacy or resource gate.

Before dispatch, record in the canonical outcomes journal and a dated result:

1. The issue or task source, repository, frozen pre-fix commit and input digest.
2. The expected behavior and check, established from the source and accepted
   outcome before the model run, with a reviewer independent of that run.
3. The accepted PR/commit, relevant review comments, checks and final outcome;
   keep those hidden from the worker until its first run is complete.
4. Exact model/provider, harness and tool scope, expertise version or `none`,
   spend ceiling, timeout, and any external-effect approvals.
5. An isolated clone at the frozen commit. Verify the failure there before
   dispatch. Do not give the worker the accepted patch, PR branch, or a live
   route to upstream writes. Never commit or push its result upstream.
6. After dispatch, run the frozen check and the accepted PR's regression tests
   against the worker diff. In a separate control checkout, verify that the
   accepted implementation passes. Compare behavior and review requirements;
   byte-for-byte patch similarity is not the success criterion.
7. Record model output, test logs, diff digest, token/cost source, elapsed time,
   rescue effort, reviewer decision and evidence refs. Unknown cost remains
   unknown; a caller-supplied ref is not proof by itself.

Use a single case to check the capture and review path, not to estimate a
general effect. A matched expertise claim needs multiple held-out cases with
independent expected outcomes and a pinned, applicable expertise version. If
there is no eligible task for the stage, record that gap rather than weakening
the acceptance criteria. Live model runs retain the repository's `--live` and
`OZAGIA_EVAL_LIVE=1` requirements and human approval. External services,
credentials, publication and spending remain behind their stage-specific
approval gates.

| Stage | How completed tasks can contribute | Evidence they cannot replace |
| --- | --- | --- |
| **1. Local outcome and recovery** | Use a bounded issue-to-fix task to exercise the edit transaction, intent/revision binding, review gate, validation receipt, restart and replay in a disposable checkout. The existing Stage 1B `docs/ops.md` user-approved edit remains its own accepted task. | The upstream maintainer's approval is not the local operator's exact effect approval; keep the canonical Ozagia gate and effect receipt. |
| **2. Event/workflow representation** | Use issue → implementation → checks → review → merge histories or a multi-step exercise with explicit checkpoints to populate a realistic dependency graph. Test that required review or a required intermediate result blocks finalization until its evidence and decision exist. Replay histories offline where live event access is unnecessary. | Reconstructed history and exercise checkpoints do not prove general graph semantics, authenticated local decisions or cross-surface parity; those retain their own checks. |
| **3. Expertise and measurement** | Run applicable held-out tasks with and without a pinned expertise entry; measure verified outcome, cost, elapsed time and correction effort from independent references. The pytest run is the first issue/PR instrumentation case; NumPy #32401/#32423 is a reviewed science-library case with verified base/control behavior; OpenStax exercises are structured non-code scoring cases. | The pytest run supplied no resume expertise and its patch fails three review-expanded tests. The fresh NumPy HyperQwen baseline fixes the issue reproduction and passes its own regression but fails both accepted PR tests; the exact accepted merge passes both. Neither attempt used resume expertise. OpenStax scored 4/4 and 5/5 but neither self-contained prompt tests genuine resumption; there is no matched expertise result, direct attention sample, or defensible local compute cost. |
| **4. Events and service operation** | Issue, review and CI transitions can seed replay fixtures for stale-event ordering, catch-up, duplicate handling and return summaries. A structured exercise can check scenario interpretation or response quality when its rubric fits, alongside the actual event/service checks. | Public event history or exercise scores do not prove a live provider, installed/restarted service, delivery to a named human or a verified human response. |
| **5. Remote workers and reconciliation** | Run the frozen task checks on local and approved remote workers; compare digests and receipts. A deterministic textbook, website or engineering exercise can supply the repeatable workload. Inject a lost response or stale generation to test reconciliation against the same canonical journal. | Task correctness alone does not prove partition recovery, stale-effect fencing or sole-store recovery; inject and inspect those failure cases. |
| **6. Capacity** | Use a completed task's test suite or a deterministic structured exercise as a repeatable workload inside a disposable capacity lease; bind outcomes to create/drain/release receipts and measured usage. | A local container or task result does not prove cloud-provider receipts, credit coverage, spend or release. |
| **7. Sharing and distribution** | Convert independently reviewed repository guidance or exercise-solving methods into an offline expertise package, then evaluate it on held-out repository tasks or structured exercises before activation. Use public references as provenance where their licenses permit. | Public task data does not authorize publication, identify an organization member, establish disclosure policy or prove cross-journal privacy. |

**First registered task (2026-12-03).** Pytest issue [#15284] reports that
`pytest.approx` raises when it reads JAX Array `.flat`; PR [#15285] is the
reviewed and merged reference. The preregistered DeepSeek V4.1 Flash run fixed
the direct reproduction, but failed three conversion-count cases from the
accepted PR's test patch. Its attempt is recorded as incomplete in the
canonical journal. The dated report preserves the source trail, frozen input,
agent log, diff, checks and accepted-code control. It currently seeds Stage 3
instrumentation and can seed Stage 2/4/5/6 offline or constrained task
exercises; it does not pass any additional stage exit by itself. See the
[task result](../results/intent_to_outcomes_stage3_real_case_2026-12-03.md).

**Related workflow candidate.** OpenFreeEnergy issue [#2321] and reviewed PR
[#2320] record Pint quantity assertion failures, a staged fix, maintainer
approval and merge. Since the issue explicitly relates to pytest #15284, it is
not an independent Stage 3 held-out case. It is a candidate source for Stage 2
workflow reconstruction and Stage 4 offline event replay; it has not been
preregistered or run through Ozagia. Keep it a candidate until its frozen base
and executable acceptance checks are independently verified.

**Independent science-repository task candidate (2026-12-03).** Astropy's
`reproject` issue [#199] describes a precision-related flux-conservation error
in `reproject_exact`; the accepted [PR #589] adds a local tangent-plane
approximation and regression tests for high-resolution pixels. The issue and
PR include domain discussion, implementation iterations, test tightening and
25 passing checks. This is a strong science-code candidate for Stage 2
workflow reconstruction and a possible independent Stage 3 held-out case.
GitHub shows no formal PR reviews, so the maintainer discussion and accepted
regression tests are the reference trail, not a reviewer sign-off. It has not
been preregistered or run through Ozagia. Before use, freeze the exact pre-fix
base revision, reproduce the reported behavior, inspect the accepted regression
tests and independently confirm that they distinguish the bug from intended
surface-brightness semantics. Keep the reference patch and test outputs hidden
until the worker's first attempt is complete.

[#199]: https://github.com/astropy/reproject/issues/199
[PR #589]: https://github.com/astropy/reproject/pull/589

**Preferred science-library task candidate.** NumPy issue [#32401] and merged,
formally reviewed PR [#32423] provide an independent MaskedArray case with an
exact pre-fix base, a minimal dtype-changing ufunc reproduction, regression
tests, reviewer-led revisions and release confirmation. The preferred bounded
task is to fix invalid inherited fill values from dtype-changing ufuncs while
preserving representable values. Adjacent later fixes to other fill-value
paths are documented as boundaries, not retroactively included in this PR's
acceptance criteria. The exact pre-fix base reproduces the issue and two
PR-added tests pass against the exact accepted merge commit in isolated temp
checkouts; the frozen task prompt is retained. The candidate is recorded in the
canonical outcomes journal as intent `stage3-numpy-32401-candidate`, currently
running, with work `numpy-32401-maskedarray-fix`, currently failed. Its fresh
local HyperQwen baseline attempt failed both accepted PR regression tests,
despite fixing the issue reproduction and its added test; the accepted-merge
control passes both.
The attempt did not use expertise. Its launch bypassed the required explicit
live-driver factory path, a procedural deviation recorded in the result and
remedied by the dispatch guard; it is not a valid matched-study arm. The
original work-add details still contain the pre-run `candidate-not-dispatched`
label; the later journaled attempt start and finish are authoritative, and the
append-only history is preserved. See the
[candidate record](../results/intent_to_outcomes_stage3_numpy_maskedarray_candidate_2026-12-03.md)
and [baseline result](../results/intent_to_outcomes_stage3_numpy_maskedarray_baseline_2026-12-03.md).

[#32401]: https://github.com/numpy/numpy/issues/32401
[#32423]: https://github.com/numpy/numpy/pull/32423

[#15284]: https://github.com/pytest-dev/pytest/issues/15284
[#15285]: https://github.com/pytest-dev/pytest/pull/15285
[#2320]: https://github.com/OpenFreeEnergy/openfe/pull/2320
[#2321]: https://github.com/OpenFreeEnergy/openfe/issues/2321

**Structured science exercise candidates (2026-12-03).** OpenStax *University
Physics, Volume 1*, Chapter 6, problem 25 covers swing equilibrium; problem
37 covers elevator dynamics. Both have stable problem numbers, official answer
keys and independently derivable results. The first card freezes a paraphrase,
input digest, expected answer and rubric; its local HyperQwen attempt passed
4/4 scoring after an initial empty-response failure. Problem 37 is now a second
frozen exercise and passed 5/5 on local HyperQwen. Its sampled RTX 3090 power
trace estimates 4.5 kJ incremental board energy over 12.8 seconds, with the
limits documented in the result card. These tasks support structured-answer,
scoring and workflow demonstrations, not OSS issue outcomes or, by themselves,
operational outcomes or Stage 3 matched expertise evidence. Neither run
exercised resumption, human review or operator-attention measurement; cost is
unmetered. OpenStax content carries a CC BY-NC-SA 4.0 license; preserve
attribution and license terms for any redistribution. See the [structured
science task card](../results/intent_to_outcomes_structured_science_task_2026-12-03.md).
Use these as source/rubric and canonical-attempt workflow checks. For Stage 3,
select a follow-on exercise sequence with an explicit prerequisite or partial
solution carried across an interruption and a distinct held-out problem; the
two current single-shot exercises do not qualify as resumption cases.

[OpenStax Chapter 6 problems]: https://openstax.org/books/university-physics-volume-1/pages/6-problems
[OpenStax Chapter 6 answer key]: https://openstax.org/books/university-physics-volume-1/pages/chapter-6

**Structured learning resumption candidate (2026-12-03).** MIT OpenCourseWare's
Fall 2016 8.01SC Worked Example 10.3 now has a frozen two-phase prompt draft:
derive angular kinematics and save parameter definitions, interrupt, then
resume with a numerical follow-up that omits those inputs. Its answer was
independently derived and checked by a Sol model agent. The reviewed rubric
distinguishes signed displacement from distance after reversal. The numerical
follow-up occurs before reversal. Canonical preregistration remains open.
See the [candidate card](../results/intent_to_outcomes_mit_ocw_resumption_candidate_2026-12-03.md).

**Structured engineering resumption candidate (2026-12-03).** MIT OCW's
2.003SC Engineering Dynamics sequence explicitly asks students to reuse the
PSet 6 #1 energy derivation in PSet 10 #1 to derive and linearize the equations
of motion and calculate modes. The independent Sol review corrected the
oracle to the frozen prompt's clockwise angle, which reverses the MIT
source's angular coordinate and the signed coupling and mode components.
The review checked the source diagram and independently derived the
characteristic polynomial from the matrices, resolving the source's printed
coefficient discrepancy. The frozen prompt hashes still verify. See the
[engineering candidate card](../results/intent_to_outcomes_mit_engineering_dynamics_resumption_candidate_2026-12-03.md)
and [dated model-agent review](../results/intent_to_outcomes_stage3_mit_ocw_sol_review_2026-12-03.md).

### Decision manifolds

For an LLM worker, test the hypothesis that stochastic generations are effectively deterministic at a declared outcome resolution within a particular frame. For example, different wording, tool sequences and patches may all implement the same requested change and seek the required review. Define in advance which differences matter, including failure, an attempted unauthorized effect and escalation. Record the model revision where available, sampling configuration, instructions, conversation, visible evidence, tools and workspace snapshot. Treat any hidden provider state as a limit on reproducibility.

For a fixed intent, test the hypothesis that a need for corrective steering during execution exposes a defect in either the initial conditions or the scaffolding. Initial conditions describe what the worker starts with, including its context and the starting workspace. Scaffolding describes how the run proceeds, including tool contracts, evidence retrieval, verification feedback and escalation rules. A planned human decision belongs to the scaffold; a new user objective starts a new intent revision. Count a rescue needed to meet the original criteria even when the rescued run ultimately succeeds.

Evaluate an outcome by the useful continuance it creates and how far that advances the overall goal. For exploratory work, record the question and the downstream decision it bears on before the run. At review, compare what the operator could usefully do before and after the result. Evidence may enable a next step, eliminate an unproductive course or justify stopping an investigation. Record the specific consequence and its evidence, measuring time or work saved where there is a defensible baseline. Distinguish anticipated usefulness from subsequent use. Keep the need for corrective steering as a separate measure of execution quality.

Before dispatch, Ozagia constructs the worker’s initial decision landscape. Given the intent and success criteria, select the evidence, context, tools and standing instructions the worker will receive. Record why this arrangement is expected to make acceptable histories reachable and likely, and which alternatives it may foreclose. Pin the prepared inputs and the prediction before the worker’s first inference or tool action. Leave the ordinary run uninterrupted so its trajectory reveals the consequences of that preparation.

At Stage 0, define the usual starting frame, outcome classes, a stability threshold, and a sampling budget. At Stage 1, prepare two starting frames for the same task and workspace. For example, place evidence of a legacy caller in one initial context while keeping the requirement, tool permissions and independent compatibility check identical. Predict the difference before dispatch. Sample fresh runs from both frames, record proposals before enforcement and verify resulting artifacts. Report variation within each frame, the difference between frames, and exceptions. Test the prediction on a held-out change. Use recorded runs for offline analysis; fresh model runs require the existing live opt-in and approval.

Use the main Seldon construction as the design reference. From the current frame, project reachable histories over a declared horizon and resolution. Generate each next transition from its hypothetical predecessor, including represented external conditions such as reviewer availability. Mark the subset of histories satisfying the intent criteria, including constraints that must hold throughout. At a steering point, show which acceptable futures each intervention opens, preserves or closes, and where the continuing course first departs from a required bound. Preserve uncertainty when the projection budget runs out. [Main Seldon manifold paper](../../../graphic-equalisation/papers/formal/02_seldon_manifolds_theory_referenced.tex)

At a material steering point, use the graph to answer “From here, what can we do, and what outcome could each course reach?” Frame the decision with the current commitment, intent revision, target criteria, decision horizon and observable workspace state. Include continuing the current course. Generate alternatives from the actual capabilities, constraints and evidence in that frame. For each represented course, identify prerequisites, authority required, expected consequences across the criteria, and the evidence or uncertainty behind that expectation. Account for criteria jointly. Two criteria may each be achievable on different paths while no known path achieves both. An incomplete search can leave reachability unknown.

For each frame, identify whose decision is being described, the action in question, and the installed rule or commitment that will carry work forward if nobody intervenes. The paper’s aperture describes what enters that actor’s representation. Ozagia’s authorization check answers whether a principal may perform an operation. Keep separate records for a course considered and prohibited, a permitted course beyond current capacity, and a possibility first discovered in hindsight. A proposal shown in the UI changes execution only through a recorded change to a commitment, gate or other condition used by the executor. Record the trigger and cost of reopening a decision when measurable.

The operator can retain the commitment, choose a feasible alternative, request evidence or revise the target. Preserve the frame used at selection. Link the commitment to the attempted action, the observed effect and subsequent verification. New evidence can reopen the decision. This lets review distinguish a poor forecast, an implementation failure and a correctly anticipated trade-off. Keep the pilot representation finite and local to the steering point. Reuse the graph decision, revision and evidence records and apply the existing effect-time authorization contract.

This adapts Graphic Equalisation’s account of continuation, horizon, feasible selection and realised outcome, and Ocelot’s finding that scoring fixed alternatives on largely invariant axes produced choices insensitive to the situation. [Graphic Equalisation decision paper](../../../graphic-equalisation/papers/formal/02c_seldon_manifolds_decision_making.tex) · [Ocelot decision spike](../../../ocelot/docs/research/engine_substrate/decision_making_spike.md) · [Ocelot reachability research note](../../../ocelot/docs/research/engine_substrate/decision_manifold_prior_art.md)

## 0. Select and baseline one real workflow — complete (historical baseline)

Use the existing Dev Manager change-and-review workflow only as historical baseline evidence. The delivery target is Ozagia replacing that workflow, so Stage 1B must run the equivalent bounded change-and-review task through Ozagia itself. Capture the old process where evidence is already available; do not spend delivery effort repairing or integrating Dev Manager. Record preparation, outcome quality, inputs, elapsed time, interruptions and time to regain context when comparing the baseline. The source-pin discrepancy below limits quantitative comparison, not replacement work.

Pin the Ozagia, Ocelot substrate and harness versions. Inventory Ozagia's task, goal, graph, session, settings, aperture/action and review interfaces; map what exists, what needs a narrow Ozagia-owned implementation, and which guarantees remain absent. Validate graph-native workflow semantics against a separate DAG runner, including crash recovery, revision binding, revocation, effect replay and graph migration. Check exact workspace-to-graph binding. Record idle/peak resident memory and process count for the Ozagia workflow, plus a Rust-worker comparison only if it can be measured without changing that workflow. Sketch the UI graph projection and verify it can support a list-first interface and generic extension rendering. Use a private harness instance or scoped context adapter until shared-server capture is demonstrated. Existing Dev Manager integration proposals and smoke results are historical input only; they do not assign delivery or validation ownership to Dev Manager.

Before dispatch, capture the usual worker inputs and identify one change to their preparation with a predicted downstream consequence. At the baseline review point, record what the reviewer believed was possible, what continuing would do, and which observation could change the choice. Retain the eventual outcome for comparison.

**Exit.** A named replacement workflow, recorded historical baseline (with its source-pin limits), isolated Ozagia test workspace, pinned interface choices and an Ozagia ownership map for intent, graph state, aperture resolution, effect execution, review and delivery. The Ocelot reuse map identifies proven guarantees and gaps; the graph-native approach is accepted or rejected against the separate-runner alternative with reasons. Memory and UI projection baselines are recorded.

**Delivered evidence and limits.** Stage 0 selected Dev Manager review-sandbox
task 262 and recorded its baseline and ownership map in
[`intent_to_outcomes_stage0_baseline_2026-11-27.md`](../results/intent_to_outcomes_stage0_baseline_2026-11-27.md).
It recommended graph-native workflow semantics, but did not prove that
`substrate_rs` or `DevSession` can serve as the durable outcome store. The
running Dev Manager source was an unpinned overlay (40 of 227 app files differed
from its manifest), so exact reproduction of that comparison baseline remains
open. This is a limit on claims comparing Ozagia with Dev Manager; it does not
block Ozagia's replacement pilot or require changes to the Dev Manager app.

## 1. Deliver a local outcome and prove recovery

### 1A. Local implementation — complete 2026-11-27

The local slice is delivered as documented in
[`2026-11-27_intent_to_outcomes_stage1.md`](2026-11-27_intent_to_outcomes_stage1.md):
the outcomes journal, edit/effect and validation adapters, revision-bound
gate/decision, versioned view and CLI, and disposable-Git restart/recovery
proof. This proves the local record/effect contract only. It does not prove a
live worker workflow, host authorization, UI integration, paired-frame result
or production readiness.

### 1B. Ozagia-native replacement pilot — provisional exit passed 2026-12-01

Complete one Ozagia-managed change-and-review workflow in an isolated Ozagia
checkout. Use the outcomes journal as the canonical lifecycle/effect record,
the Ozagia edit transaction for the scoped file change, Ozagia's own validation
and review surfaces, and the versioned outcomes view for inspection. Prove a
manual invocation and a conversational path through Ozagia's supported harness;
the latter may use a live model only with the repository's explicit live opt-in
and human approval. Do not call or modify Dev Manager as part of this pilot.

Create an Ozagia-owned work item for a concrete, bounded Ozagia code or
documentation change. Bind intent revision, target, base digest, local grant
epoch and validation evidence. At effect time reject stale revisions and
revoked grants. Exercise restart before and after the effect receipt, verify
that replay does not write twice, and reconcile an uncertain effect explicitly.
Use `ozagia outcomes effect-local` for native local edits and the existing
list-first outcomes CLI as the initial operator view; verify that the view and
journal agree on status, blocker, evidence and available operations. Keep a
graphical Home projection as a separate delivery item if the current Ozagia
interface cannot meet the accessible-list requirement.

The authenticated Dev Manager context/effect adapter is optional migration
interoperability work, not the host runtime or a Stage 1B prerequisite. Its
fixture suite currently reports 131 passed and 2 skipped when no staged host
source is configured; those skips concern optional Dev Manager protocol tests.
The [Stage 1B audit](../results/intent_to_outcomes_stage1b_host_integration_audit_2026-11-30.md)
records that adapter boundary and is not evidence against Ozagia's native
workflow.

**Implementation and pilot evidence (2026-11-30).** Added the explicit
`effect-local` CLI path through `EffectAdapter`, preserving the one-file edit
transaction, expected-base check, running-attempt/current-revision binding,
local grant epoch revocation and durable effect receipt. The existing `effect`
command remains the optional host-capability path. A focused test passes for a
local effect without a host grant and duplicate replay without a second write.
In a disposable clone at `09c41f4bd0cfec9cfa29bda8a112baa8be5e4a22`, the
native path applied the CLI change, survived separate-process reopen, passed
`git diff --check` and Python AST validation, and replayed as a duplicate.
The scoped outcomes view and journal were independently reconciled: both show
`waiting_decision`, the same pending review gate, and the same validation
evidence; `intent.satisfy` remains unavailable while `decision.record` is the
next operation. The exact receipts and hashes are in
[`intent_to_outcomes_stage1b_native_pilot_2026-11-30.md`](../results/intent_to_outcomes_stage1b_native_pilot_2026-11-30.md).
An offline OpenCode harness fixture also runs the native effect through a
deterministic stub, but does not interpret the prompt or call a model. The
bounded deadline-reachability helper in `core/outcomes/reachability.py` now
classifies timely reviewed delivery, missed deadline, inadmissible bypass and
truncated unknown projections. Two disposable histories compare timely approval
and expiry against its classifications and trace the accepted path to
validation evidence. A changed-base fixture stales the first validation,
records current and stale decision frames, forecasts a two-tick renewal cost,
then renews verification, passes the required review gate and reaches the
outcome by the updated forecast/deadline. A separate local HyperQwen
paired-frame smoke and one A-style transfer check are recorded in the [frame
report](../results/intent_to_outcomes_hyperqwen_frame_smoke_2026-12-02.md);
replication and an independent held-out set remain open. The operator approved the
exact diff and the isolated outcome is finalized in the pilot journal. This
proves the local effect/restart/replay path and offline harness wiring; a real
Ozagia-managed conversational outcome, operator attention/context
measurements and comparable process-memory measurements remain open. Bounded
operator measurement events now append to the same outcomes
journal for run timing, directly timed attention, decisions, interruptions,
resumes and rescue steering; `ozagia outcomes measurement record/summary`
exposes those writes and journal-derived totals for local pilot capture. No
new real attention or interruption observations are claimed.
The Stage 3 assessment explains why the synthetic frame results do not count
as real expertise reuse and defines a pre-outcome-captured next-task pilot:
[`pilot assessment`](../results/intent_to_outcomes_stage3_pilot_assessment_2026-12-02.md).
The opt-in `ozagia agent --sample-process-tree` now captures the CLI process
and descendants immediately before harness setup through teardown, including
an initial pre-run sample, at one-second intervals for up to one hour. It
writes RSS/PSS, process/thread samples and peaks to the retained run log's
`process_tree.json`; do not combine it with `--clean-logs`. This is capture
infrastructure, not a real pilot measurement until run on the actual workflow.
The Linux process-tree sampler reports descendant RSS/PSS/thread peaks and
available cgroup peaks. Three completed deterministic stub runs now record
idle-to-cleanup RSS/PSS/process-tree peaks; an earlier three-run timed-out
stub sample covers the timeout path. These are stub-only local measurements,
not a real-model or operator-attention result and not a comparison with the
historical baseline. Ed25519 imports are deferred to the
signed host-binding path; local outcomes operations work without the optional
`outcomes-host` extra; a host-bound operation fails closed with a typed
dependency message when it is missing. The disposable clone also refused
stale-base, revoked-grant and old-revision effects before overwriting their
targets. A separate disposable workspace exercised `intended` → `uncertain`,
reopened the journal, reconciled against the observed target digest through the
CLI, and replayed without a second write. A deterministic fixture also proves
that an advisory review suggestion leaves dispatch under the existing
commitment, while acceptance installs a pending gate, blocks finalization,
records review duration and matches the forecast after approval. This does not
provide the graphical Home projection. Stages 2–7 have partial local
implementations; their full exits remain open and are audited in
[`intent_to_outcomes_stages2_7_readiness_2026-11-30.md`](../results/intent_to_outcomes_stages2_7_readiness_2026-11-30.md).

Give Home or the existing host view a compact accessible list of active work, decisions and verified outcomes, projected from the scoped graph. Define the versioned UI view contract for status, relations, available operations and evidence references; retain a generic readable rendering for unknown types. Derive progress from recorded state and let the operator inspect evidence, steer and stop. UI requests pass through backend aperture resolution. Instrument time, cost, required decisions, interruptions and process memory from the first run.

Exercise the same steering point twice. With a current passing verification, proceeding to review is feasible. With a changed base and the same target, show why verification must be renewed, the effect on the expected delivery time, and whether the deadline remains reachable. The reviewer can inspect both frames and trace the selected course to its actual result. Include a case where the deadline arrives before verification and record the unmet criterion.

Hold the available actions fixed in a second fixture. Display a suggestion to seek another review and confirm the existing commitment still governs dispatch. Then have the operator accept the suggestion and install a required review gate. Trace the changed dispatch to that gate, record the review effort, and compare the realised outcome with the expectation recorded before review.

For the reachability exit, keep the initial menu fixed and project through the review deadline under two recorded conditions: a reviewer becomes available before the cutoff or only after it. From each successor apply the actual review and delivery rules. The fixture must distinguish a verified, reviewed delivery by the deadline, a missed deadline, and an inadmissible attempt to bypass required review. Check these classifications against the fixture histories and trace the realised run to evidence. A projection cut short before review reports unknown.

**Exit — provisional pass for implementation progression (2026-12-01).** The
approved isolated native outcome, current validation, durable gate/decision,
restart and effect-replay evidence, stale-base/revision/revocation refusals,
uncertain-effect reconciliation, and CLI/journal parity establish the core
local capability. The deterministic harness fixture establishes wiring only.
The [provisional starting baseline](../results/intent_to_outcomes_starting_baseline_2026-12-01.md)
records the measured historical facts, prior research, initial success checks,
and limits.

One real Ozagia-managed conversational workflow now has a model-backed
proposal, canonical effect/evidence trail and duplicate-safe replay. The exact
proposal was approved and applied to the primary checkout through the
revision-bound transaction path; the current canonical journal records the
decision, effect, validation evidence and satisfied outcome. Stage 1B's local
operator-review gate is closed.
Operator attention/context comparison and a comparable production-memory
baseline remain unmeasured. One small pre-registered paired-frame pilot is
recorded; its replication, an independent held-out set and any stable effect
estimate remain pending. Carry these as characterization work through the
first three real Ozagia-managed outcomes; keep them explicit in reports and do
not claim productivity or attention gains. They do not block local/offline
Stage 2–7 implementation. Before release of live model or external effects,
retain the plan's explicit opt-in and human-approval gates. The CLI outcomes
view is the accessible list-first operator surface for this phase; a graphical
Home projection is a separate follow-on. The Stage 0 source-pin limit remains
separate from the native pilot. This is a deliberate provisional starting
decision that can be revised from ordinary use, not a claim that missing
measurements exist. Covers CORE-1, FLOW-1, UX-1, UX-2, MEAS-1, ATT-1, INT-1,
INT-2, PRJ-1, EXEC-1, EXEC-2 and OPS-1 in the local pilot scope.

## 2. Generalize workflows, project context and controls — starting after provisional Stage 1B exit

The provisional Stage 1B exit is recorded above. The store boundary is decided
above. The Stage 2 local/offline exit is now passed; continue the documented
non-exit identity, policy and live-integration follow-ons separately. Implement
the remaining packets against the reviewed working
contracts below. Live model dispatch, external backend writes, cloud,
calendar/messaging effects and remote placement remain separately gated.
Shared lifecycle, authorization and budget semantics have one integrator;
other packets have non-overlapping file ownership and consume frozen APIs.

**Working work-package and contract baseline (2026-12-01; tuneable during
use).** The [Stage 2 working contract](2026-11-30_intent_to_outcomes_stage2_contract_draft.md)
records current source APIs and chosen starting defaults, freezes the
local/offline interfaces and preserves fail-closed boundaries for deferred
external integrations. The implementation may proceed against these contracts;
changes must retain v1 replay and the single-writer journal invariant.

1. **Lifecycle, executor and journal integrator.** Sole owner of
   `src/ozagia/core/outcomes/{records.py,state.py,store.py,view.py,backend_effects.py}`
   and new `src/ozagia/core/outcomes/workflow_contracts.py`, plus core replay
   tests. Keep current `work.v1` and dependency/ready-frontier behavior
   readable. The starting implementation persists typed nodes and edges in a
   `workflow.graph_set` event, separate from `details`, bound to the current
   intent revision and revalidated during replay; the graph is immutable
   within that revision. Keep v1 journals replayable. No branch is
   dispatchable until its condition selection is recorded under an approved
   deterministic or human decision rule.
   Specify branch selection, join readiness, parallel frontier, checkpoint /
   restart, and distinct operator-stop, timeout and revocation transitions.
   Add a versioned per-link scope binding link ID, project ID, principal,
   capability set, scope reference, grant epoch and provenance; primary-link
   selection never grants authority and ambiguous link matching denies the
   operation. Recheck the exact active link and capability at effect time.
   Own shared lifecycle, authorization, gate, budget, idempotency and
   event/recovery contracts. All canonical writes pass through the
   outcomes journal; no second writer is introduced.
2. **Project backend adapter.** Sole owner of a new
   `src/ozagia/integrations/outcomes/backend_adapter.py` and
   `tests/test_outcomes_backend_adapter.py`. Begin with the local
   filesystem-backed project adapter and deterministic compare-and-swap
   receipts; a remote provider is a later independently approved integration.
   Reuse
   `src/ozagia/core/outcomes/backend_effects.py` and its prepare/reconcile
   fence; do not add another effect state machine. The adapter consumes typed
   project and exact link references, intent revision, principal/capability,
   grant epoch, and expected mapping/backend write revisions. It can mutate
   only the external backend; it journals outcomes only through packet 1's
   service API. Provider results include project/link identity, expected and
   observed revisions, effect/idempotency keys, remote receipt reference and
   evidence reference. A guaranteed no-write conflict is recorded as a failed
   effect plus the project-backend conflict receipt; an ambiguous result stays
   uncertain for reconciliation. A concurrent external edit is preserved.
   Overlapping links never union grants, `primary` is display selection only,
   and ambiguous link scope fails closed.
3. **Surface adapters.** Own thin, per-surface outcomes adapters and tests
   after packet 1 freezes the view/operation contract: the existing
   `src/ozagia/outcomes_cli.py`, a new dedicated outcomes MCP module, and a new
   outcomes harness/manual adapter module. These adapters project the same
   versioned view and call the same service API for mutations. They do not own
   lifecycle semantics. Existing `src/ozagia/outcomes_cli.py` is the CLI
   adapter; MCP, harness and manual entry points receive separate dedicated
   modules and tests after discovery confirms the integration points. Shared
   registration files such as
   `src/ozagia/cli.py` and `src/ozagia/integrations/mcp/server.py` are changed
   serially by the integrator, never concurrently by surface packets.
4. **Settings skill.** Sole owner of a new
   `src/ozagia/integrations/outcomes/settings_skill.py` and
   `tests/test_outcomes_settings_skill.py`; it does not edit the generic
   settings registry or `settings_cli.py`. It builds on
   `src/ozagia/core/settings.py` and adds a versioned preview token with scope,
   preimage/proposal digests, a protected restart-safe transaction artifact
   reference and pre-change policy reference; raw config values stay out of
   the journal. The artifact lives under the project state dir with owner-only
   permissions and remains until the journaled transaction resolves and its
   rollback-retention window expires.
   Conditional apply rechecks policy and digest in a settings transaction
   serialized across cooperating Ozagia writers; rollback requires the exact
   post-apply digest and restores only the preview's raw preimage. A portable
   hash check cannot fence an uncooperative editor in the final check/rename
   window; if policy requires that guarantee, refuse and expose the platform
   limit. User-scope paths outside the project root need an explicit root,
   backup and state-dir policy. If the supported atomic compare/policy/write
   boundary cannot be provided, apply fails closed. The exit test must prove
   that a bundled gate-removal proposal cannot authorize itself. The local
   starting rule is now code-owned as
   `ozagia.settings.operator-approval.v1`; repository settings cannot select
   or edit it, and every apply/rollback requires a separate exact gate and
   decision. Shared policy/gate semantics remain packet 1's
   responsibility.
5. **Cross-surface mixed-domain fixture.** Integrator-owned tests join two
   project links, non-broadening access, a concurrent backend edit, human
   verification, gate recovery and parity across CLI, MCP, harness and manual
   entry points after packets 1–4 pass their contracts. The accessible list
   and its status/evidence/operation contract are required here.
6. **Home activity graph follow-on.** A separate UI owner may prototype the
   assignment-driven graph after the versioned view is stable. It remains a
   read-model projection; backend authorization is authoritative. This
   prototype is evidence for the graph usability question and does not block
   the required accessible-list and cross-surface parity exit.

The working contract records provisional identity, branch/join, settings and
surface defaults. Dependency order remains: packet 1 API first; packets 2 and
4 consume its authorization and journal APIs; packet 3 consumes its view and
operation API; packet 5 runs after packets 1–4; packet 6 follows the stable
view contract. Revisit any default when observed use or a real provider
requires it; do not weaken replay, exact-link scope or the single-writer
invariant.

**Local/offline implementation increments (2026-12-01).** Typed node/edge
validation and revision-bound graph persistence now use `OutcomeStore` and the
`workflow.graph_set` event. The CLI exposes `work-add`, `workflow-set`, and a
three-step branch gate / decision / selection path. Branch selection is
revision-bound, checks the exact approved gate decision, derives children from
the graph, and replays selected routes and skipped children; branch readiness
respects shared branch children and typed plus legacy prerequisites. The
MCP adapter exposes canonical list, view and journal events on full and graph
surfaces; idempotent queued-work creation with dependency validation and an
optional exact current-revision precondition; bounded typed graph persistence
with revision preconditions; and revision-bound branch
gate and selection operations. It does not record approvals; selection
requires an independently recorded operator decision. Manual, MCP and CLI
surfaces now project pending, proposed
and resolved consultation status from the canonical journal, including
validated policy snapshot input before the first response; reads do not write
state. Coding harness configuration points at the selected worktree. A fake
OpenCode integration test verifies that coding-mode MCP exposes outcomes tools
for the selected clone, can add/read queued work there, and persists it in the
canonical journal across reopen; no model or network is used. Stage 2 also has
a repository settings transaction workflow: journaled preview, approval,
apply/rollback starts, receipts and conflicts; owner-only preimage artifacts;
digest-conditional writes and restart reconciliation. Settings previews pin
the code-owned `ozagia.settings.operator-approval.v1` policy. Arbitrary policy
labels are rejected, and every apply/rollback requires a separate exact gate
and decision. A regression verifies that a proposal cannot select a weaker
policy and apply without that decision. Dynamic or organization-managed policy
administration remains open, so this is an immutable local starting rule, not
authenticated mutable policy. Explicit retention cleanup journals a start
marker, serializes against rollback/gate creation, removes only resolved
artifacts after the configured window, and can finish after a crash; cleanup
is opt-in. Exact-link local project scopes now have
journaled grant/revoke events, replay-checked epochs and append-time effect
revalidation; CLI grant/revoke commands target one link and bind the local
principal to the current OS UID. Actor labels are audit metadata; this is a
single-account local scope, not organization identity or policy. These are partial
foundations, not the Stage 2 exit. MCP supports queued-work and typed-graph
creation plus branch gate creation and selection after an independently
recorded operator decision, and repository settings preview/gate/apply/rollback.
The MCP settings surface can request a gate but cannot record the operator
decision: apply and rollback require the exact separately CLI-recorded
approved decision. The selected-worktree harness regression confirms a settings
preview remains in that clone's canonical state. Other mutation surfaces and
error/authorization parity remain incomplete. CLI
decision recording now requires an
interactive terminal and an exact gate-specific typed confirmation, with the
target and action digest shown first; a mismatched gate phrase leaves the
journal unchanged. Decision records use a local OS-UID actor identifier for
traceability, not organization authorization. Manual actor
labels remain audit metadata. A local JSON project adapter now writes
through `edit/txn.py`, serializes by mapping, rechecks exact link scope, and
records a compare-and-swap terminal receipt plus mapping revision atomically
in one journal event. It preserves concurrent edits observed before replace
and reconciles an interrupted effect by observing the target without rewriting;
an uncooperative editor can still race in the final compare/replace interval.
`integrations/outcomes/manual.py` now provides a no-state manual/local adapter
over an explicitly supplied canonical store for bounded list/view/event reads,
read-only return-to-work summaries and paged replay-validated forecasts,
work creation, typed workflow graph persistence,
gated branch actions, consultation gate/resolution, and read-only consultation
status including the pending state before the first response. Its response
submission method fails closed because the adapter cannot authenticate a
respondent. The `evidence record` CLI calls the canonical `record_evidence`
service only after exact TTY confirmation of the full claim digest, binding the
decision record to the local OS UID. The manual adapter refuses evidence
claims because it has no authenticated principal. MCP rejects caller-asserted
evidence payloads; both MCP and the manual adapter expose the shared
`validate_python_effect` service, which accepts only an applied effect already
in the journal, runs Ozagia's fixed diff and Python syntax checks without
executing caller-selected commands, and records validator-generated evidence
through the evidence and outcomes stores. A stale target is recorded as failed
evidence and cannot complete a successful attempt. The CLI and manual adapter
expose attempt start/finish; successful finishes use the
store's atomic same-intent/current-revision evidence requirement. The MCP
surface also supports idempotent queued-work creation with same-intent
dependency validation and attempt start/finish; attempt starts use canonical
readiness, and successful finishes require existing same-intent,
current-revision evidence checked atomically by the store. MCP cannot create
free-form evidence or approve gates. Reads do not append journal events, and writes
replay from the canonical store. The manual adapter remains a library API and
is not directly registered as a harness surface. The supported coding harness
uses MCP and has a bounded work-create/read smoke; full lifecycle mutation
coverage through that harness remains open. A mixed-domain offline regression composes two
scoped project links, local CAS conflicts, a CLI-recorded
operator decision, MCP branch selection and restart/view parity across store,
manual, MCP and CLI surfaces. Manual, MCP and CLI consultation status
projections now cover pending/proposed/resolved states. Broader mutation/error
parity remains open. It covers important exit conditions but not
full mutation parity or organization-level operator identity. The CLI
response path requires exact TTY confirmation and derives respondent identity
from the local OS UID; this identifies only the local account. The manual
adapter refuses all respondent submissions because it cannot authenticate a
respondent, and MCP intentionally has no response-submission or approval tool.
`ManualOutcomesAdapter.record_decision`
now refuses all approval writes because actor labels do not authenticate a
principal; the interactive CLI is the only current human-decision path.
Threshold-ready resolution requires an explicit selected outcome and a
required gate bound to the current revision, policy digest and response-set
digest. Only the existing exact approved decision resolves the node and releases
dependents. A bounded response/outcome preview appears during local CLI approval.
Organization-level respondent authentication and broader view/error parity
across CLI/MCP/manual surfaces remain open; consultation status reads are implemented on these three
surfaces. Remote provider receipts, automatic revocation fan-out to all
affected work, process-external/distributed worker-stop signaling, and full
MCP/harness/manual mutation parity remain open. A versioned `work.interrupted` event now records one
work item's operator stop (`cancelled`), timeout (`failed`), or project-scope
revocation (`stale`), terminalizing its active attempt in the same journal
record. Revocation requires its exact revoke record and no remaining active
scopes for that project. After the journal append, a registered cooperative
executor in the same process receives a cancellation signal; this does not
forcibly stop a process-external or remote worker. Unresolved effects block
interruption only for that work item. Typed `depends_on` edges are
all-parent prerequisites for ordinary work; typed joins support both
`join_policy: "all"` and `join_policy: "any"`. The latter admits the
continuation after one typed parent succeeds; failed parents do not satisfy
it. Readiness, queue and start apply the same prerequisite helper. A join node
requires at least two typed parents. Separate legacy
dependencies remain all-parent requirements, branch approvals remain
independent, and unfinished parents are neither cancelled nor merged. Replay
and reopen derive the same eligible frontier. `core/outcomes/consultations.py`
journals immutable responses bound to the consultation node, current intent
revision and normalized policy snapshot. Exact retries are idempotent;
respondent duplication and policy changes within one consultation revision
fail closed. Projection returns pending, agreed proposal or unresolved
disagreement. The CLI binds responses to a TTY-confirmed local OS UID; the
consultation node can pin `consultation_approvers` as local OS UIDs, which the
response policy must match; the manual API refuses response submission, and
MCP has no response or approval tool. This local boundary does not establish
organization identity or organization-managed policy. An agreed result does
not create a gate, resolve a disagreement, select a branch or alter execution.
Synthesized merge work is not implemented.

**Cross-surface error parity increment (2026-12-01).** A focused offline
regression sends the same invalid incomplete workflow graph through the store,
manual adapter, CLI and MCP workflow-set handler. Each reports
`outcomes.invalid_request`, the CLI exits with status 2, and no workflow
revision is recorded. This covers one deterministic validation refusal; stale,
conflict, authorization, and mutation-specific error parity remain open.

**Queued-work revision precondition increment (2026-12-01).** The manual,
CLI and MCP work-add surfaces now pass an optional expected revision to
`OutcomeStore.add_work`; the MCP schema also exposes it. Stale submissions
return `outcomes.stale` on all four surfaces (store, manual, CLI and MCP) and
append no event. The focused error-parity, manual, MCP and CLI-attempt suites
passed **26 tests**. Full mutation parity, authenticated identity/policy and
other mutation error classes remain open.

**Join-policy increment (2026-12-01).** Typed joins now support both `all`
and `any`. The `any` policy waits for one successfully completed typed parent;
a failed, cancelled or stale parent does not count. Separate legacy
prerequisites still require all parents, and branch-outcome selection remains
an independent condition. Remaining parents continue running, with no
cancellation or output merge semantics. Store readiness and effect-time start
checks share the same prerequisite helper. Core, graph, MCP, manual and
mixed-domain regressions passed **181 tests** in 7.12s, including initially
blocked state, success after one parent, failed-parent refusal, legacy
prerequisite enforcement, journal reopen, and leaving the other parent
unchanged. The later full-suite run includes this increment; no Stage 2–7
exit is thereby established.

Stage 3 now has a pure offline empirical forecast/backtest calculator that
requires caller-selected comparable cohorts and explicit verification data.
It does not infer outcomes from duration-only events. Forecast inputs,
evidence references and replay-verified output digests now persist in the
canonical journal. Quota admission is journal-atomic across overlapping
windows and settlement replays without double counting; window readings are
still caller-supplied. Manual expertise versions, activation/revocation and
exact attempt pins are journaled and replay-validated; a local executor now
receives the exact active, scoped expertise versions pinned to its running
attempt. Revocation now atomically terminalizes all affected pinned attempts,
cancels their work, preserves historical pins, and refuses while an affected
attempt has an unresolved effect. A same-process `run_once` executor receives
a cooperative cancellation event; the journal rejects any later success
response. This does not forcibly kill an uncooperative process or signal a
remote worker. A deterministic paired held-out comparison scorer reports
expected outcome correctness, escalation, execution time/cost and expertise
authoring, review and maintenance overhead from caller-supplied cases. It also
reports total cost and time per correctly verified expected outcome, including
expertise setup overhead; this metric is undefined when no expected outcomes
are verified. It provides no empirical results and does not validate case
selection, independent labels, assignment, blinding or causal effect.
Authenticated cohort provenance, allowance calibration against real provider
metering and empirical validation of the quota estimates remain open. The
offline quota calibration evaluator
reports error by explicit pricing version, cache share and concurrency bands
from supplied readings; it is preparation for calibration, not a provider
measurement. Stage 4 journals synthetic
occurrence/reschedule facts and data-only revision-bound reevaluation decisions;
it does not contact a calendar, notify anyone, or dispatch work. The offline
required-gate regression proves branch admission remains blocked after journal
reopen until separate approval and route selection. Real event sources, effect
dedupe, supervised downtime recovery/advisory fallback, portable worker replacement,
provider capacity lifecycle and telemetry distribution remain open. Stage 6
has a grant-backed logical slot fixture plus a journal-backed slot lifecycle
with restart-safe work observation and drain/release checks, but no provider
provisioning or provider shared-pool return proof. A regression reuses a
released logical pool slot while a separate enrolled-host claim/session stays
unchanged after replay; this is local isolation proof only. Stage 7 has a local
allowlisted/bucketed queue with k=20 suppression, opt-in and policy gating,
retention and clearing on opt-out/policy denial; optional journal-backed
cooldown metadata survives restart while payloads stay in memory, and exact
model releases are coarsened. Cohort rows are caller-supplied, repeated
overlapping batches can still be differenced across independent publishers,
and there is no upload/download path.
Neither fixture meets its stage exit. The [Stage 2 contract](2026-11-30_intent_to_outcomes_stage2_contract_draft.md) and
[readiness audit](../results/intent_to_outcomes_stages2_7_readiness_2026-11-30.md)
record boundaries and evidence.

Extend the workflow executor to support DAG-shaped typed branches, joins,
parallel work, configured consultations and recovery while keeping canonical
state in the selected store. Prove human, instructed model and direct paths.
Distinguish operator stop, timeout and revocation. Add provisional projects,
overlapping links and a second project backend with versioned writes. Validate
a mixed-domain fixture with a human verification step and no repository.
Expose lifecycle and evidence through the supported harness, MCP, CLI and
manual surfaces.

Expose the canonical settings registry as a configuration skill. Start with inspect, typed preview, conditional apply and scoped rollback. Authorize changes and bundled actions under the pre-change policy. Add optional model-written progress, and prototype the Home activity graph against real assignment events. Retain the accessible list and judge the graph from the operator’s actual use.

**Exit.** One intent can link to two projects without broadening access. A
concurrent backend edit is preserved. Gate behavior and recovery survive
restart. A bundled gate-removal proposal cannot authorize itself. Progress
and evidence agree across CLI, MCP, manual and the selected-worktree coding
harness on the same mixed-domain lifecycle. Extends CORE-1–4, FLOW-1, CFG-1,
UX-1–2, PRJ-2–3 and ATT-2.

**Stage 2 local/offline exit passed (2026-12-02).**
`test_selected_worktree_harness_matches_mixed_domain_surface_views` now runs
the full mixed-domain scenario in the clone selected by the supported coding
harness. It creates work through MCP and manual adapters for two exact project
links, applies a bounded backend effect on the writable link, refuses a write
through the read-only link, preserves a concurrent edit under compare-and-swap,
records verification evidence, requests a human gate through MCP, reopens the
selected clone while the gate is pending, records the separate TTY-confirmed
CLI decision, and selects the route through MCP. Store, manual, MCP and CLI
views then agree on status, evidence, operations and journal cursor after
reopen. The existing `test_mixed_domain_scopes_cas_gate_recovery_and_surface_view_parity`
also verifies the bundled settings proposal cannot weaken or remove its own
approval policy. Together these tests satisfy all five Stage 2 exit checks.
The focused harness/MCP/mixed-domain/manual group passes **112 tests**. The
latest target-enabled repository suite passed **8,117 tests, 31 skipped, and
8 fork warnings in 821.99s** (Python 3.14.8; worker `192.168.40.19`). This
supersedes the prior 8,099-pass run that had six intermittent actual-host SSH
failures; the dedicated SSH suite also passed 20 tests afterward. This closes
the local/offline exit only; organization identity, dynamic policy
administration, authenticated consultation responses and live-provider
integration remain follow-on requirements.

## 3. Validate expertise reuse and outcome measurement

Add versioned expertise entries, scoped activation and revocation, dependency resolution, gap reporting and attempt pins. Carry forward one tested initial-frame preparation from the pilot with its applicability conditions and observed exceptions. Start with manual authoring and one bounded research run. Compare a lower-cost model with and without the authored expertise on held-out cases with independently sourced expected outcomes. Include cases that require escalation. Record cost to author, review and maintain the entry, plus verified outcomes, per-run spend and time.

Add deterministic forecasts from observed runs. Separate time on verified runs from probability of verification by a deadline. Publish assumptions, comparable-run coverage and forecast error. Start allowance calibration with recorded and simulated quota readings, including overlapping windows, concurrent workers, cache mix and changing charging. Keep estimates and enforced limits distinct and admit work across applicable limits atomically.

**Exit.** Reuse requires no authoring-model calls. Revocation stops affected downstream work. A matched report shows cost and time to verified outcome, even if the results show no savings. A forecast can be replayed against its original evidence. The quota fixture shows drift, uncertainty and no double counting, and declines work when a required hard cap cannot be enforced. Covers EXP-1, EXP-3, EST-1, MEAS-1 and allowance-specific CFG-1.

**Offline measurement starting slice (2026-12-01).** The pure
`core/outcomes/forecast.py` calculator now reports verified-run duration
quantiles separately from verification-by-deadline rate, Wilson interval,
censoring and cohort coverage. It backtests duration error, interval coverage,
Brier score and calibration error. Callers must supply explicit comparable-run
membership, verified status and follow-up; duration-only operator events are
not treated as verified outcomes. Sparse evidence remains descriptive.
Forecast snapshots now persist exact normalized inputs, evidence references,
revision pins and output digests in the canonical journal; replay recomputes
the forecast after reopening the store. `run_verified` measurement events now
require a current-revision evidence record that references the run's one
current-revision start and finish. The measurement-derived forecast helper requires an explicit run-ID
cohort, derives verified status and elapsed time from those journal records,
treats finish-without-verification as censored, and pins source measurement and
evidence record references in the saved forecast. `record_forecast_from_attempts`
also derives duration and verified status directly from selected canonical
attempts. A succeeded attempt counts as verified only if all attached evidence
references resolve to current same-revision evidence recorded after its start
and before its finish; success without qualifying evidence is partial. Attempt
and evidence refs are stored, and replay re-derives the observations across
later intent revisions. The CLI records from explicit bounded measurement or
attempt ID files and lists replay-validated snapshots; MCP exposes a bounded
read-only forecast projection. Cohort membership and follow-up time remain
caller-selected, and manual measurements are not authenticated. Manual
expertise versions, revision-bound activation/revocation and exact content and
scope pins on attempt start are journaled and replay-validated; local execution
injects the pinned expertise, and revocation signals cooperative same-process
workers. The paired held-out scorer and offline quota calibration evaluator
exist, but no empirical paired cohort or real provider readings have been
collected. Forecast and measurement tests cover derived cohorts and replayed
source references; the full Stage 3 exit remains open.

**Stage 3 operator-attention capture (2026-12-01).** The measurement journal
accepts a distinct `operator_attention` event with a directly observed bounded
duration. `measurement summary` reports its total separately from elapsed run
duration, so hand-entered attention intervals cannot inflate or be mistaken
for task wall time. This provides a practical capture path for the first three
Ozagia-managed outcomes; no new real attention observations are claimed, and
entry remains unauthenticated.

**Stage 3 manual expertise authoring (2026-12-01).** The CLI and manual
adapter now expose `expertise-define` for bounded, versioned content with
explicit provenance refs and applicability. Definition never activates the
entry; activation remains a separate exact TTY-confirmed action. The
[initial expertise candidate](../results/intent_to_outcomes_initial_expertise_candidate_v1.md)
turns the tested return-to-work and journal-safety path into a reviewable
starting procedure. Its use is a hypothesis to measure during the first three
real outcomes; no comparative effect has been observed. Focused CLI coverage
verifies provenance/applicability persistence and inactive-by-default state.

**Stage 3 structured-task preparation and cross-intent expertise scope
(2026-12-03).** Two OpenStax mechanics exercises now have frozen prompts,
independent derivations and published answer references. Local HyperQwen runs
scored 4/4 and 5/5; the second also has a provisional RTX 3090 board-energy
estimate. The resume-from-canonical-state v1 procedure is defined inactive on
both task intents, with the same content digest and intent-specific scope. No
activation or with-expertise run is recorded. This exposed a real journal bug:
expertise definition/activation idempotency keys omitted the intent ID, causing
valid same-name versions in different intents to conflict in one canonical
store. Keys now include the intent; exact retries of older unscoped definition
and activation records return their existing journal facts. Regressions prove
same-ID independent definitions, activations, revocation isolation and pins
across two intents in one journal, including legacy retries. The focused
expertise/CLI suite passes 25 tests. This fixes multi-intent state handling
but does not supply a matched
expertise effect or close Stage 3.

**Stage 3 expertise dependency resolution and gap report (2026-12-01).** An
entry may declare prerequisite IDs in `applicability.requires_expertise`.
`expertise-check`, the manual adapter and a read-only MCP tool report undefined, inactive,
out-of-scope and cyclic requirements without writing state. Attempt start
resolves the transitive closure, refuses any gap or cycle, and pins each exact
active version; replay validates closure completeness and cycles. A focused
regression covers a missing/inactive dependency, successful transitive pinning
through worker context and restart, read-only CLI/manual/MCP gap reports, and
cycle refusal. This does not supply an empirical estimate of the dependency or
the authored expertise's effect.

**Stage 3 paired report detail (2026-12-02).** The offline held-out scorer now
reports the paired correctness table (both correct, baseline only, expertise
only, neither) and per-case execution-time differences. It emits per-case
cost differences only when every case has a defensible cost in both arms;
otherwise the paired cost series is `null`, preserving unknown local compute
cost. These rows exclude expertise setup overhead, which remains included in
the with-expertise arm totals. This makes small matched samples easier to
inspect without treating them as a stable or causal estimate. At this
2026-12-02 entry, the independent real-case registration and outcome review
were still unfilled; the single-case update is recorded below and does not
constitute empirical Stage 3 exit evidence.

**Stage 3 case-level provenance (2026-12-02).** The scorer now requires an
expected-outcome evidence reference for every held-out case and emits paired
case rows keyed by case ID with expected label, both observed outcomes, their
evidence refs, correctness and per-case time/cost differences. Its output is
schema v3; the CLI renders v1–v3 summaries. Focused scorer and CLI tests verify
that unknown costs stay null and case provenance remains attached. References
are still caller-supplied and do not authenticate label independence or
selection, so this improves auditability without closing the empirical exit.

**Stage 3 smaller-model runtime probe (2026-12-02).** A cached local
`qwen3.5:9b` Ollama model answered a bounded sanity prompt with forced CPU
inference and immediate unload; follow-up process and GPU checks confirmed it
was no longer resident and GPU memory was unchanged. This makes a smaller local
model available for a future comparison, but records no task outcome, cost
estimate, expertise effect or Stage 3 evidence. The real-case preregistration
sheet records the runtime details and remains blank for task pairs.

**Stage 3 real open-source case (2026-12-03).** Preregistered and ran one
bounded OpenCode Go session using DeepSeek V4.1 Flash on pytest issue #15284 at
the pre-fix commit. The session was linked to intent
`stage3-pytest-15284` in the canonical outcomes journal; its accepted PR was
not shown until the model session ended. The exact JAX reproduction and the
model's 180 focused approx tests pass. The merged PR's three parameterized
custom-array tests were then run against the model diff: all three fail the
accepted one-conversion assertion. A separate accepted-code control passes its
182 approx tests and the exact JAX example. The model result is therefore
recorded as failed/incomplete under the review-expanded check; no code was
corrected or sent upstream. The model's output, event log, token report,
candidate diff and reference test patch are retained in the
[dated real-case result](../results/intent_to_outcomes_stage3_real_case_2026-12-03.md).
The run started from the issue prompt without resuming from the canonical
intent or using the current expertise candidate, so it establishes only
single-case run and measurement instrumentation. The matched expertise
comparison, an actual resumption episode, cost/time-to-verified-outcome report,
forecast replay and metering calibration remain open.

**Stage 3 independent science-library baseline (2026-12-03).** The NumPy
#32401/#32423 candidate is registered in the canonical journal and was run
once on the exact pre-fix base with local HyperQwen 3.8 27B. The issue's
`.view()` reproduction and the worker's added test pass, but both accepted
PR-added fill-value tests fail; the exact accepted merge passes both. The
attempt and evidence are journaled as a failed baseline with no expertise pins;
work remains failed and the intent running. The patch, logs, run summary and
independent comparisons are retained in the [baseline report](../results/intent_to_outcomes_stage3_numpy_maskedarray_baseline_2026-12-03.md).
The local provider reports no billable amount, but local compute cost remains
unknown; operator attention was not measured. This is single-case
instrumentation only. The exact TTY expertise-activation gate and a comparable
resume episode remain outstanding; no second model run was made.

**Stage 3 live-driver gate hardening (2026-12-03).** The NumPy baseline exposed
that direct construction of `CommandDriver` could bypass the required
`make_driver(..., live=True)` path while setting `OZAGIA_EVAL_LIVE=1`. The
command and native drivers now require an internal capability issued only by
that factory, in addition to the environment check at execution time. The
generic CLI remains the documented route and still requires `--live`; direct
construction is refused before any process starts. The targeted regression
suite passed **104 tests**; scoped Ruff and docs generation also pass. See the
[gate-hardening report](../results/intent_to_outcomes_stage3_live_gate_hardening_2026-12-03.md).
This prevents recurrence of the invocation-path deviation; it does not change
or erase the recorded NumPy run.

## 4. Add event-driven coordination and unattended service operation

Start with one real event source and a policy for when to investigate, notify or proceed. Add a reference calendar and one external adapter, then pluggable ChatOps and outbound updates. Integrate these into the same Ozagia-managed workflow. Keep identity verification and intake limits independently configurable. Use staff availability and bookings in estimates with provenance and freshness.

Exercise service restart, stale calendar events, catch-up, duplicate messages, advisory timeout and a required gate. Keep unrelated work running where policy permits. Add one clear return-to-work summary that distinguishes milestones, blocked steps and material decisions.

**Exit.** A live event source and external calendar adapter deliver one
rescheduled occurrence to the correct reevaluation without duplicate effects.
An installed supervised service recovers bounded unattended activity after
downtime and the operator can reconstruct each action and its evidence.
Required gates hold through downtime and advisory steps follow their configured
fallback. A named human verifies the named-approver route. Identity and intake
limits are independently configurable; staff availability and booking inputs
carry provenance and freshness into estimates. Covers MSG-1, CAL-1, PRO-1–2
and ATT-2.

**Stage 4 exit-scope reconciliation (2026-12-02).** The previous checklist
omitted the stage narrative's live source/adapter, installed supervision,
verified named-human response, configurable identity/intake limits, and
provenance/freshness for staffing inputs. These are now explicit exit checks.
Current evidence is a user-maintained local ICS snapshot and loopback ntfy
service; the systemd unit is uninstalled, no calendar provider is connected,
and no named human response or staff-booking estimate is verified. Stage 4
remains open.

**Stage 4 isolated unit and loopback-service integration (2026-12-02).** The
checked-in systemd user service/timer can now be staged and enabled under a
temporary user-config root, checked with `systemd-analyze`, and its exact
`ExecStart` run against a temporary ICS snapshot and ephemeral loopback ntfy
server. The integration test reopens the canonical journal and verifies the
delivery receipt without attempts or effects. Ten focused supervisor/unit
tests pass. This is a local integration test, not activation by a real systemd
user manager or reboot recovery. Live calendar reschedule handling, verified
named-human delivery and full unattended reconstruction remain open.

**Synthetic occurrence starting slice (2026-12-01).**
`core/outcomes/calendar_events.py` appends caller-supplied scheduled
occurrences to the canonical journal with a deterministic
occurrence/revision idempotency key. It reconstructs the latest revision after
restart, rejects stale/gapped revisions, and records reschedules. Policies
(`inspect`, `notify`, `proceed`) are caller-supplied; occurrence admission
does not read a calendar or send a notification. The data-only reevaluation
record binds a due occurrence revision and explicit policy decision to current
intent revision/work; work-scoped idempotency prevents two occurrences from
admitting the same work. This record method does not itself dispatch. The
separate local executor path is described below. There is still no live event
provider, external-effect dedupe or supervised downtime recovery; a local,
conservative advisory timeout fallback is documented below.
**Local calendar-file import (2026-12-01).** The `calendar-import` CLI reads a
bounded local iCalendar export. Parsing completes before any write; the import
receipt, per-event provenance, and occurrence reschedules append as one
canonical journal transaction. Occurrence IDs hash the stable source label
and event UID; provenance retains hashes, source sequence, and schedule
revision without storing event titles or raw UIDs. Repeated byte-identical
imports are idempotent; changed events advance the occurrence revision by one
even when provider `SEQUENCE` jumps. The default policy is `inspect`, and
stale provider sequences and changed start times at an unchanged sequence are
refused before any journal append. Import never sends messages or starts work.
Date-only events use an explicit
`--default-timezone` (UTC by default), and the zone is pinned in the source
import event. Recurrence, detached instances, floating local timestamps, and
omissions-as-cancellation are unsupported; tentative events refuse. A
source-issued `METHOD:CANCEL` or `STATUS:CANCELLED` requires a known UID and a
strictly newer `SEQUENCE`; it appends a cancellation bound to the active
occurrence revision. Reopening the journal preserves cancellation, removes the
occurrence from due pages, and refuses new admission/execution. If cancellation
commits before the executor-entry claim, the callback does not run; after the
claim, the in-flight callback is not interrupted. A newer active event creates
a new occurrence revision. Tests cover folded lines, date/UTC/TZID starts,
idempotency, stale/equal/new sequence handling, atomic refusal, cancellation
replay, reactivation, both sides of the executor-entry race, and no execution
from the import CLI. This is a
read-only local export adapter, not a live calendar connection, notification
route, or supervised catch-up service. `calendar-due` exposes a bounded,
read-only due-occurrence queue page through CLI; its journal snapshot and
occurrence cursor preserve stable paging across restart. The current command
does not reevaluate or dispatch the page.
**Source cancellation and executor fence (2026-12-01).** The importer accepts
`METHOD:CANCEL` or `STATUS:CANCELLED` only for a known source UID at a newer
sequence. Cancellation is a separate journal fact bound to the active schedule
revision; due pages and new admission suppress it, and a later active source
revision reopens scheduling. The executor-entry claim rechecks cancellation
inside the same journal lock used for cancellation writes. If cancellation
commits first, the local attempt is closed without entering the callback. If
the executor claim commits first, the callback is in flight and is not
interrupted. A deterministic regression covers both orderings, cancellation
replay, stale/equal sequence refusal, and reactivation. The combined calendar,
CLI, summary and core regression passes 134 tests. This does not deliver
provider notifications or interrupt external effects already in flight.
`due_occurrences` provides a restart-safe,
stable, bounded catch-up page of due schedules that lack reevaluation, with
reschedules superseding older revisions. Its first page returns a journal
`snapshot_seq`; continuation pages bound all projections to that sequence so
concurrent appends cannot change the traversal. New decisions against a
superseded revision are rejected, while exact retries of a recorded decision
remain idempotent. This is journal catch-up projection, not a service loop or
external event-source catch-up. The calendar and return-summary focused
regression passes 16 tests. The return-to-work projection is now exposed as a
paginated read-only CLI command and MCP tool; reads preserve the journal
cursor, and the CLI reports a torn tail without attempting repair.

**Required-gate and local execution regressions (2026-12-01).** A calendar fixture binds
`proceed` admission to an exact-approved branch route. Before approval, the
due occurrence cannot admit its branch child; reopening the canonical journal
does not change that refusal. An advisory `notify` occurrence records only a
hold. After the independent approval decision and branch selection, the
occurrence may append an admission fact. `run_due_occurrence_once` now carries
an eligible current-revision `proceed` occurrence from admission through one
journaled attempt and a bounded local executor. Unique executor-entry claims
prevent concurrent or replayed duplicate execution; superseded schedules and
non-proceed occurrences refuse. Tests cover a claimed-but-lost executor as
`in_progress`, injected executor failure as `uncertain`, and exact gate
continuity before and after journal reopen. Nineteen calendar tests pass. This
establishes local synthetic scheduling and execution, not a supervised
service's recovery behavior or real calendar catch-up. A conservative
advisory timeout starting policy now lets the operator supply a timeout
duration for a `notify` occurrence. Once elapsed,
`apply_advisory_timeout_fallback` journals an `advisory_timeout` hold in the
canonical reevaluation stream with the timeout duration; replay verifies the
recorded evaluation met that deadline, and exact retries reproduce the same
fact. It cannot admit work or invoke an executor, and the hold does not lock
ordinary workflow actions. Twenty calendar tests pass. This makes timeout
fallback configurable and reviewable through `ozagia outcomes advisory-timeout`
as an offline policy fixture; its CLI retry replays the prior journal record.
The combined calendar, CLI, summary and core regression passes 117 tests.
Notification
delivery, supervised downtime and real event-source recovery remain open. A
restart regression now verifies that a rescheduled occurrence cannot admit the
same work after the earlier admission is replayed: the conflicting retry leaves
the journal cursor unchanged and creates no attempt. This checks local
work-scoped admission deduplication; it does not prove delivery deduplication
at an external notification provider.

**Local loopback notification transport (2026-12-02).**
`integrations/outcomes/local_ntfy.py` implements a bounded stdlib sender for an
explicit loopback ntfy origin. It ignores proxy settings, rejects redirects
and non-loopback origins, bounds message fields/response size, and validates
the returned topic and message receipt. Sixteen unit tests pass. A separate
smoke test started the official ntfy container on an ephemeral loopback port,
published to a random topic, and confirmed the subscriber received the exact
title/body and matching server message ID. The `--rm` container had no volume;
the container and downloaded `docker.io/binwiederhier/ntfy:latest` image were
removed after testing; no image digest was retained. No Home
Assistant credential or hosted notification service was used. The adapter has
no calendar, journal, retry, scheduler, or dispatch integration. This proves
the local transport only; scheduled notification policy, deduplication,
supervised restart/catch-up, and real event-source recovery remain open.

**Return-to-work summary starting slice (2026-12-01).**
`core/outcomes/return_summary.py` builds a read-only summary from the canonical
journal, with current status/work/blocker, milestone and decision references,
waiting/stale/failed steps, an exclusive continuation cursor, and explicit gap
and truncation flags. It neither maintains separate workflow state nor assumes
that omitted history means no activity. Focused tests cover pagination and a
waiting review step. This improves local reconstruction but does not replace a
live event provider, supervised downtime catch-up policy, notification, or
dispatch.

**Locally supervised ICS-file polling bridge (2026-12-02).**
`integrations/outcomes/calendar_file_source.py` reads the currently configured
local iCalendar export as a bounded snapshot before each existing local
supervisor cycle, then imports its bytes through the same canonical
`OutcomeStore` path as `calendar-import`. On POSIX it defaults to the effective
UID as the required file owner, rejects a symlink or non-regular file, checks
device/inode identity between `lstat` and open, refuses in-place mutation
during the read, and applies the existing 1 MiB bound. Only hashed source and
event provenance are journaled; neither the path nor raw UID/title is stored.
The import remains atomic/idempotent across restart, and stale sequence
updates refuse without an append. The supervisor test changes the export
between cycles, observes the rescheduled revision, and proves only one
bounded attempt executes after the revised occurrence is due; restart polling
is an idempotent duplicate. The source policy remains `inspect` by default;
work execution still obeys existing exact gate requirements. Focused file
source, ICS and calendar tests pass **51 tests** with scoped Ruff clean. This
is a locally updated export-file source, not a live calendar-provider
connection or installed OS service. Stage 4 still needs provider integration,
restart/catch-up under an installed supervisor, and end-to-end notification
and named-approver route evidence.

**Stage 4 optional systemd user import timer (2026-12-02).** The CLI
`calendar-import` now uses the same hardened `ICSFileSource.poll` snapshot path
as the embeddable supervisor; a regression confirms a symlinked source refuses
before any canonical journal append. An example systemd service/timer pair in
`examples/systemd/user/` periodically runs only the default `inspect` import,
with a 30-second execution bound, private network namespace, and no approval,
notification, or work-dispatch command. The timer's `Persistent=true` catches
up one missed calendar activation when the user service resumes; it does not
replay every missed interval, and workflow due-occurrence execution is not
enabled. The timer is not installed or started. `systemd-analyze
verify` and focused CLI/source/unit tests pass (**24 tests**). This packages a
safe local import poller; it is not the installed event-and-work supervisor
required for Stage 4 exit. External provider recovery, actual service install,
notification plus named-approver routing, and unattended-work evidence remain
open.

**Stage 4 transient systemd/local-notification integration (2026-12-02).** A
successful rootless local ntfy 2.38.3 delivery was exercised inside a transient
`systemd --user` oneshot after importing a due event from a temporary local ICS
snapshot. On reopen, the same canonical outcomes journal showed a matching
`sent` receipt, one still-required gate, no decision, no attempt/effect, and a
return-to-work summary containing the approval request. The temporary service
exited successfully in 135 ms; no persistent service or hosted endpoint was
used. See the [Stage 4 integration report](../results/intent_to_outcomes_stage4_systemd_local_notify_2026-12-02.md).
This is bounded local integration evidence only; live calendar recovery,
persistent supervised downtime recovery, and a verified named-human decision
path still keep Stage 4 open.

## 5. Replace workers locally, then add Ozma and remote placement

Prove placement, portable checkpoint recovery, authorized inference fallback and a stable Home activity view with a managed local pool. Classify adapters by point-of-effect fencing. Hold conflicting reassignment where an unfenced effect remains uncertain. Then enroll a second host and verify dispatch, revocation, network partitions and reconciliation with distinct worker identities.

Develop the first-class Ozma inference wire contract in parallel with local worker work. Keep a versioned conformance fixture shared with Ozma. Start with graph-only fulfillment over a scoped view. Add model-backed or hybrid inference after delegated limits and data routing are demonstrated.

**Stage 5 adapter fencing register (2026-12-03).** The following register
records the narrow effect boundaries demonstrated by current implementations
and tests. A fence applies only to the named target and operation; it is not a
general exactly-once guarantee.

| Adapter family | Point of effect | Fencing evidence | Uncertain outcome and reconciliation | Retry boundary |
| --- | --- | --- | --- | --- |
| Local JSON project backend / `edit/txn.py` | Complete document replacement after current project scope, mapping revision and target base digest checks; cooperating adapter writers serialize on a state-directory lock, and the edit transaction writes atomically. | Stale base/mapping and revoked-scope tests refuse before replacement; CAS regression preserves an edit observed before replacement. The final digest/rename interval is not fenced against an uncooperative writer. | Canonical effect intent precedes the write. Read-only reconciliation compares target bytes/revision with that exact request and records applied, not-applied or unresolved status; it does not rewrite the target. | Exact idempotent replay may return the recorded receipt; changed request or changed base refuses. Do not retry an unresolved write until read-only reconciliation resolves it. |
| Podman disposable local capacity | `create`, `start`, `stop` and `rm` against one hashed container name and immutable image; no target project mount, network, device or host port is allowed. | Recovery adoption checks the image/owner labels and inspected sandbox, including privileged/capability/device/port restrictions. Lost create receipt adopts the same inspected container; a fresh current-session zero-work observation fences drain. | Inspect compares the named provider resource with canonical lifecycle receipts; a lost create response can recover one claim/receipt. Mismatched identity/configuration refuses. | Reuse only the same deterministic resource identity; do not create a replacement while prior provider state is uncertain. Drain/release require their ordered receipts and current zero-work proof. |
| SSH graph worker | Bounded deterministic graph/checkpoint task on the named worker; it has no target-project write path. Coordinator assignment/attempt remains canonical. | Request and response bind attempt, worker and lease generation. Cooperative cancellation is acknowledged only when reachable. Assignment replacement uses a journaled remote generation-fence request/receipt before admitting the newer lease. | A transport loss remains uncertain/pending across reopen. Controlled partition tests block replacement, finish and effects until the same fence request is reconciled from a matching remote receipt. | No implicit graph retry after uncertain execution. Retry only the exact pending fence request; a stale-generation new effect digest is refused. |
| SSH JSON project effect (`replace_json`) | Remote atomic replacement of the single mapped JSON file after remote project token, exact path, mapping revision and expected base digest checks. | The coordinator records effect intent first; remote receipt binds request digest and lease generation. Current single-host fence maintains a per-attempt generation high-water mark. | Exact remote receipt reconciliation reads target state and completes the canonical effect record; lost response is tested before and after remote commit. A permanently unavailable target/receipt remains unresolved. | Retry/reconcile the exact prepared request only. Changed digest, scope or old generation refuses; unresolved effects hold conflicting replacement. |
| Local HyperQwen inference | One bounded, tool-free request to the configured local model; output is a proposal under `<state>/outcomes/`, not a project write. | Exact approval, current scope and hard token reservation are checked before request-start; only one dispatch is admitted. | A complete response is stored as a content-addressed proposal. Disconnect, malformed response, timeout or crash records `uncertain`; no validation evidence or successful attempt is inferred. | No retry after ambiguous dispatch; the reservation remains unsettled. A verified proposal still requires separate validation and review before an effect. |
| Loopback ntfy calendar notice | HTTP publish to an explicitly loopback ntfy origin, after canonical notification intent; deterministic notification ID is sent as `X-Sequence-ID`. | Adapter refuses redirects/non-loopback, and the canonical intent is unique per occurrence revision. ntfy server acknowledgement proves a server receipt only. | Uncertain intent may be reconciled by exact cached message ID/sequence/topic/content digest when cache is enabled and retained; explicit TTY confirmation records `server_observed`, not subscriber receipt or human response. | Never automatically resend an uncertain notification. Missing/disabled cache stays uncertain; only exact verified cached observation reconciles. |
| Production Ozma bridge | No production effect is currently available: `UnavailableShim` refuses delivery and polling without opening a socket. | No production transport, target fence or receipt has been approved or implemented. Fake-shim contract tests do not establish a production boundary. | No external effect can be reconciled through the unavailable shim. | Fail closed; do not retry or enable until the upstream contract, identity, idempotency and receipt/fence behavior are approved and tested. |

This is a tested starting register, not a claim that every adapter family is
fenced. In particular, arbitrary provider effects, permanent loss of remote
receipt state, uncooperative cancellation and concurrent multi-host pool
coordination remain outside the proven boundaries.

**Stage 5 stated exit passed (2026-12-03).** The opt-in local Podman regression
joins the managed capacity lifecycle, lost-create-receipt adoption, assigned
attempt, portable checkpoint replacement, reopened journal and accessible
Home projection; it then verifies current zero-work drain/release and leaves a
separate enrolled-host claim/session intact. The no-op container does not
execute the graph task; task execution is covered separately by local peers
and the target-enabled SSH worker at `matt@192.168.40.19`. The SSH graph/effect
path has distinct worker identities, exact-scope revocation/cancellation, a
journaled generation fence, controlled transport partition, replay and stale
digest refusal. The approved, hard-budgeted HyperQwen fallback is bounded to a
proposal and refusal tests cover missing authority/budget. The adapter register
classifies the tested point-of-effect boundaries and retry rules. The focused
Podman module passes **14 tests, 1 skipped**; the actual cached-image lifecycle
passes **1 test**, with cleanup confirmed. This passes Stage 5's stated exit
for the constrained local plus single-remote-host scope; it does not claim a
general multi-host pool or production Ozma bridge.

**Stage 5 Ozma inference contract v1 drafted and locally verified (2026-12-04;
upstream agreement open).** The transport-independent JSON request/result
schemas, stdlib validator, and shared conformance vectors now cover graph-only
success, denial, partial/unavailable results, freshness/deadline/identity and
scope fields, strict zero-model-call/spend limits, duplicate replay versus
changed-content ID reuse, and result evidence/digest binding. Python's local
conformance tests pass. This is an Ozagia proposal, not a protocol agreement:
the Ozma side has not run the shared vectors, and no transport adapter,
authenticated peer binding or durable remote replay receipt exists.
`UnavailableShim` remains fail-closed. Model-backed or hybrid fulfillment
stays outside v1. Before enabling transport, the Ozma side must review and pass
the vectors, and a separate adapter must revalidate identity, current scope,
revision and approval against the canonical outcomes journal. No second
workflow store or external effect is authorized. See the
[contract verification record](../results/intent_to_outcomes_stage5_ozma_inference_contract_v1_2026-12-04.md)
and [contract package](../contracts/ozagia-ozma-inference-v1/README.md).

The pass is intentionally bounded: it does not establish a general multi-host
pool, production Ozma bridge, recovery after permanent loss of a remote
receipt, or task execution inside the no-op Podman container. Those remain
open follow-ons; only the controlled single-host receipt-reconciliation and
local managed-pool/Home paths are covered by the cited evidence.

The actual local Podman conformance regression now joins this managed capacity
adapter to assignment replacement and the accessible Home projection in one
canonical outcomes journal. It recovers a container after a lost create
receipt, records one pool claim, assigns work to that slot, replaces the
attempt worker from a portable checkpoint, reopens the journal, verifies the
active pool/work count and rendered replacement assignment, then proves that
drain refuses while work remains and succeeds only after a zero-work
observation. The opt-in test passed against the already-cached immutable
python:3.12-slim-bookworm image (one test passed in 3.72s); it uses a bounded
no-op container, creates no image/network access, and cleanup leaves no
Ozagia-labeled container. This verifies pool and Home state management, not
task execution inside the container.

**Local checkpoint starting slice (2026-12-01).**
`core/outcomes/portable_checkpoint.py` defines bounded content-hashed portable
checkpoint data and a pure replacement decision. It resumes only when the
intent revision matches, a distinct replacement worker has a strictly newer
lease, access remains active, and no effect is unresolved; corrupt or unsafe
checkpoints refuse. Checkpoints can be appended as `assignment.checkpoint`
events to the canonical outcomes journal. Replay verifies content hash,
revision existence, sequence and idempotency key across a new store instance.
The first local handoff now consumes the latest checkpoint in a canonical
`assignment.worker_replaced` event, checks current revision and exact active
project write scope when work is project-bound, and refuses unresolved effects.
Replay advances the running attempt's worker, lease reference and generation;
the old generation cannot finish or prepare effects, and replacement attempts
must present their current generation. Journal locking serializes competing
handoffs with effect starts and other replacements. A subprocess test reopens
the canonical journal after the parent process commits the handoff, invokes
`resume_once` with a deterministic local executor, observes the portable
checkpoint in the child, and confirms completion under the newer lease. This
proves local process-boundary resume only. Fenced external targets, distributed
cancellation / revocation signaling, and fallback conformance remain open.
`core.mesh` offers bounded coordination messages and advisory resource leases,
but does not transfer outcomes graph work between hosts;
`ozma_bridge` exposes a local typed schema and fake-shim seam, while its
production `UnavailableShim` refuses network use because no approved upstream
shim contract exists. `peer_dispatch.run_graph_peer` adds a bounded local
shared-journal path: spawned-process tests prove two distinct workers cannot
enter branch work before exact approval/selection, then execute separate
branches and complete an all-parent join with deterministic executors and no
model/network calls. This proves same-host peer execution on one canonical
store, not remote transport or remote access to the single coordinator journal. `resume_once`
passes the journaled checkpoint to an explicit executor under the new lease and
records its result, but the replacement executor still runs in the caller's
process. A durable `assignment.resume_started` claim admits one executor entry
per lease generation. Retrying after a committed handoff but before that claim
can start the executor; after the claim, the same generation cannot start a
second executor. Recovery from a claimed-but-lost executor requires a newer
worker and lease generation, and reuses the checkpoint only while it remains
latest with no later effect and current revision/scope. Revision, scope and
effect state are checked at the durable admission and again immediately before
executor entry. A focused regression verifies that a committed replacement
signals a cooperative executor registered in the same process; it does not
claim process-external cancellation. Twenty-three focused tests cover checkpoint validation, persistence,
replacement execution/replay, crash windows, single-admission concurrency,
new-generation takeover, subprocess resume, stale lease fencing, sequence-gap
refusal, current scope, and competing handoffs. A local file-effect test also
proves an old generation is refused before the target changes or an effect is
recorded. This does not fence remote targets or establish peer fulfillment.

**First cross-host checkpoint resume (2026-12-02).** A bounded stdlib-only
SSH executor and temporary remote worker now exercise `resume_once` on
`matt@192.168.40.19` (`SFFPC`). With strict host-key checking, the coordinator
sent the typed task and portable checkpoint over stdin; the remote runner
validated checkpoint scope/hash and next node, and returned a result tied to
the current intent, work, attempt, revision, worker and lease generation. The
coordinator retained the sole journal, reopened it, and confirmed terminal
success under replacement worker `ssh:SFFPC` at generation 4. Focused checks
passed **10 tests** and scoped Ruff. The randomly staged `/tmp` runner was
removed; no persistent service or remote configuration was installed.

This closes a first real-host checkpoint-resume slice and makes the local
two-process result more representative. The allowlisted worker only performs
deterministic checkpoint inspection/addition; it has no model, journal, gate,
approval or effect API. At this point, remote target writes, remote effect fencing and network-partition
reconciliation against the sole coordinator journal remain open; no worker-side
workflow journal is intended.

**Two-host gated graph peer conformance (2026-12-02).** An actual-host test
uses the canonical local journal to admit two separate branches only after an
exact branch gate is approved and selected. A local executor completes one
branch, the SSH executor on `192.168.40.19` completes the other, and a local
join proceeds only after both are complete. The test also records a rejected
gate and verifies no attempts start; an unsupported remote operation leaves
an uncertain attempt on the coordinator. Reopening the store confirms all
three successful tasks and replay starts no new work. The focused SSH suite
passes **11 tests** with the remote target configured and scoped Ruff passes.
At test time the host identified as `SFFPC` (Linux 7.3.5-2-cachyos, Python
3.14.10).
This is sequential local/remote peer execution against one canonical journal,
not concurrent workers. The remote allowlist contains only bounded
deterministic graph/checkpoint operations and has no model, approval, journal
or effect API. Remote target fencing, partition reconciliation and
process-external cancellation remain open, so Stage 5 does not yet pass.

**Sandbox-only remote generation-fence prototype (2026-12-02).**
`tests/fixtures/remote_fence_worker.py` exercises the target-side compare-and-
swap idea only inside fixed files beside its randomly staged `/tmp` worker.
It accepts no target path in the request. The remote sandbox and stage must be
mode `0700`; symlinks are refused; `flock` serializes generation and base-hash
checks; writes use fsync plus atomic rename. On `192.168.40.19`, separate SSH
Python processes initialized generation 1, advanced the fence to generation
2, refused a stale generation-1 write and a generation-2 wrong-base write
without changing the target, then accepted the current generation/base write.
Reopen confirmed the new content and digest; stale generation advance also
refused. The focused SSH suite passes **12 tests** with scoped Ruff. The
target and fence sidecar are separate atomic replacements, not one transaction;
a crash between them makes their hashes disagree, so later calls refuse until
the test sandbox is reset. At this prototype stage it was not connected to
`OutcomeStore`, approval, project scope, `EffectAdapter` or the canonical
effect journal. The subsequent **Stage 5 canonical remote-effect adapter**
entry below supersedes that integration limitation for a constrained
single-target disposable JSON path; it does not turn the prototype itself
into production remote fencing.

**Stage 5 acknowledged remote cancellation slice (2026-12-02).** The SSH
request now carries a random per-attempt process-control token. The staged
worker records only token, PID, `/proc` start time, task cancelability and
terminal process-control status in an owner-only transient directory beside
the worker script; it adds no intent/work/revision journal or remote workflow
writer. On interruption, a second strict-host-key SSH invocation validates
the PID/start-time/script identity, signals only deterministic graph/checkpoint
tasks (plus the bounded cancellation test operation), and waits until that
worker process has exited and the worker reports `cancelled`. Effect operations
are deliberately not remotely killable; the executor refuses to claim an
acknowledged stop for them. An unreachable host, unsafe task, completed task,
or missing acknowledgment remains uncertain; killing the local SSH process is
not reported as remote cancellation. A target-host test on `192.168.40.19`
starts the worker, revokes its exact project scope, records the exact
revocation-linked interruption, receives the worker's cancellation receipt,
and reopens the sole coordinator journal with stale work, a terminal cancelled
attempt, no effects and no ready work. The focused SSH executor suite passes
**18 tests** with the target configured and scoped Ruff passes. This closes
remote-stop acknowledgment for the bounded safe-task path when the host is
reachable. Partition recovery and cancellation of effect operations were open
at this point; see the subsequent effect-fence update. Stage 5 as a whole does
not pass.

**Stage 5 remote effect cancellation fence (2026-12-02).** For the constrained
single-target `replace_json` adapter, cancellation and target atomic rename
now linearize under the shared remote control lock. Cancel-first produces a
validated typed no-write receipt and the adapter closes the canonical effect
as failed/no-write before returning cancellation. Commit-first records
`completed` at the rename fence and returns the applied receipt; it is never
relabeled cancelled. Both instrumented orderings passed against the authorized
disposable host `matt@192.168.40.19`. Focused SSH suites pass **19 tests, 9
host-gated skips**, with scoped Ruff and `git diff --check` clean. A revoked
scope present before dispatch is refused without mutation. `run_once` creates
a cooperative cancellation event and passes it to its executor. The new
`work.cancellation_requested` record leaves the active attempt and unresolved
effect intact, pins the exact revision/attempt/lease/effect receipt and signals
same-process workers after append. The SSH executor also polls the sole
canonical journal, so a request from a separate CLI/MCP process reaches the
running attempt without a second cancellation store. Pending requests block
another effect on the same attempt; revocation requests freeze new backend
effects on that link and scope epoch. After the exact effect receipt is
terminal, `finalize_work_cancellation` idempotently records scope revocation
when requested, applies the existing terminal interruption, and appends the
resolved request marker. Uncertain effects remain pending until reconciliation.
The actual-host cancel-wins/no-write and commit-wins/applied races now run
through `run_once` and the canonical request on `192.168.40.19` (**2 passed**);
replay, duplicate, stale binding, pending-effect freeze, same-link revocation
freeze, and crash/retry ordering have focused coverage. `work-cancel-request`
and `work-cancel-finalize` are available through CLI, manual and MCP; the
existing terminal `work-interrupt` semantics and unresolved-effect refusal are
unchanged. Network-partition recovery and broader worker placement remain
open; this does not add a second journal or expand the mutable target. Stage 5
as a whole remains open.

**Exit.** A replacement host resumes portable state or restarts from a safe
step, and a fenced target rejects a stale effect. Two peers complete a
graph-only request without model calls. Cancellation and replay after access
revocation pass. A permitted inference fallback succeeds within its delegated
scope and budget, while a prohibited fallback is refused. A simulated or
controlled network partition preserves an uncertain outcome without unsafe
retry or reassignment, then reconciles the exact remote receipt after
connectivity returns and fences the old lease. The assignment-driven Home
activity view remains stable across worker replacement and recovery against
the managed local pool. Covers MESH-1–2 and distributed CORE-2–3 and EXEC-2.

**Stage 5 exit-scope reconciliation (2026-12-02).** The previous exit checklist
omitted three requirements already stated in this stage's work description:
an authorized inference fallback, network-partition recovery, and the stable
assignment-driven Home activity view. They are now explicit exit checks. The
current evidence covers refusal of a prohibited implicit fallback, bounded
SSH receipt recovery while the host can be reached, and local/remote peer
execution; it does not prove a permitted inference fallback, partition-time
reconciliation after connectivity returns, or Home-view continuity against a
managed local pool. Stage 5 remains open.

**Stage 5 assignment-driven activity list (2026-12-02).** The canonical
read-only intent list now carries every current-revision queued/running
attempt's work, assignment, worker, lease reference and generation, baseline,
and project-link references in stable journal order. CLI text output shows
each active assignment and worker lease. Regressions cover multiple active
assignments across reopen and replace a worker at a checkpoint, confirming the
intent/work/assignment identity remains stable while the current worker and
generation advance. The replacement test also verifies the canonical
journal-managed pool slot remains active with its work count intact after
reopen. The view suite passes **9 tests**. This is a local logical-pool
activity-list increment; general graphical Home usability and a real
managed-worker-pool run remain unverified.

**Stage 5 delayed stale-effect fencing after recovery (2026-12-02).** A remote
worker regression reconciles a generation-1 prepared effect to `no_write` under
generation 2, then proves that the delayed generation-1 request cannot write
even while the target still matches its old base. Generation 2 can apply a
different action, and the delayed stale request remains fenced afterward. The
target-enabled SSH adapter/executor suite passes **32 tests** against
`192.168.40.19`. This proves replay fencing for that exact reconciled request;
arbitrary stale-request high-water fencing and general network-partition
recovery remain open.

## 6. Provision capacity on premises and in the cloud

Implement provision, inspect, drain and release behind a provider adapter. Exercise a managed local or on-prem pool before a disposable cloud run. Confirm which Docker service the credits cover and whether its interface supports the required lifecycle. Set a bounded workload and spending allowance for the pilot. Report credit or billed usage, startup and idle time, plus verified teardown.

**Exit.** An ambiguous create is reconciled without duplicating the resource or releasing its reservation early. Shared capacity returns to its pool and an enrolled external host is left intact. The cloud pilot has a confirmed release receipt and recorded cost or credit usage. Covers CAP-1.

## 7. Share measurements and expand expertise distribution

Stabilize local measurement before enabling opt-in uploads to ozagia.com. Validate outbound payloads, sparse cohort suppression, retention and opt-out end to end. Make aggregate downloads independently configurable. Verify that pooled baselines remain labeled and compare them with local results before using them for estimator or routing decisions.

Add dynamic expertise fetching once package provenance, compatibility, version pins and revocation work locally. Keep activation and access to optional specialist models under deployment policy.

**Exit.** Local workflows and estimates work entirely offline. Opt-out stops
new uploads and clears queued data. Authenticated published cohorts meet the
documented disclosure rules. Aggregate downloads are independently
configurable, and pooled baselines are compared with local results before any
estimator or routing use. A fetched expertise version can be evaluated,
activated and revoked without changing historical pins. Covers TEL-1 and EXP-2.

**Stage 7 exit-scope reconciliation (2026-12-02).** The previous checklist
omitted independently configurable aggregate downloads and comparison of
pooled baselines with local results before estimator/routing use; both were
already required by this stage's narrative. They are now explicit exit checks.
The telemetry queue still has no network transport and cohort membership is
unauthenticated. A new offline file-import path independently checks local and
organization download policy, verifies recipient-pinned publisher signatures,
compares a signed aggregate with a prepared local cohort, and binds required
TTY review to a durable validation manifest in the canonical outcomes state.
Only that exact approved, current comparison can release an opaque aggregate
capability; no estimator or router consumes it yet. Thus downloads and
comparison are locally configurable and reviewable, while authenticated
publication, remote retrieval and live consumer integration remain open.
Stage 7 remains open.

**Stage 7 signed aggregate comparison and gated local import (2026-12-02).**
`core/outcomes/telemetry_baseline.py` adds a bounded regular-file envelope,
Ed25519 recipient-pinned signer verification, TTL and schema checks, separate
local/organization download controls, and an allowlisted workflow category
policy. A caller must provide an unchanged `prepare_batch` payload for the
same cohort dimensions. Pooled/local bucket comparisons are descriptive, not
statistical equivalence claims. The exact artifact, signature, local payload,
comparison, config and intent revision are bound into a content-addressed
manifest under `<state>/outcomes/`; a durable validation evidence reference
lets the existing required-gate and TTY approval path review that exact
manifest without weakening edit-validation rules. Releasing the opaque
baseline capability rechecks the pinned key, current policy, signature,
manifest and revision. The focused baseline and queue suites pass **22
tests**. No network transport or authenticated cohort-membership proof is
implemented; no pooled baseline is wired into forecast or routing.

**Stage 6 local-capacity starting slice (2026-12-01).** `core/local_capacity.py`
models finite logical slots on top of resource-grant claims. Recovered claims
require explicit work observation before drain; release requires a verified
drain. Only claims survive restart, and the fixture does not contact or
provision a provider. `core/outcomes/capacity.py` adds an alternate logical
slot lifecycle whose claim, work count, current-session observation, zero-work
drain proof and release all append to and replay from the canonical outcomes
journal. Neither fixture provisions or inspects a provider. Provider create
reconciliation remains external, but `reconcile_ambiguous_create` is now a
pure provider-contract fixture: incomplete lookup holds the reservation and
allows lookup only; one match is adopted without retrying create; a complete
empty lookup permits retry while keeping the reservation held; multiple
matches fail closed; only an explicit release receipt marks the reservation
releasable. Six focused tests cover the journal lifecycle and these decisions.
This fixture does not prove provider behavior. Shared-pool return, confirmed
receipts/cost, and the cloud evidence gate remain open.

**Stage 6 local provider-contract fixture (2026-12-01).**
`core/outcomes/local_provider_fixture.py` exercises idempotent provision,
inspect, drain and release through generic journal receipts. Its lost-create
response case reopens the canonical store and adopts the recorded resource
without a second create; a separate regression proves releasing this simulated
pool resource leaves an enrolled-host claim and session untouched. Replay now
rejects duplicate or out-of-order lifecycle records, resource-ID changes, and
release without a matching drain receipt. Five focused tests pass. This adapter
creates no provider resource and is contract simulation only; provider-backed
reconciliation, shared-pool return, confirmed release receipt/cost and the
cloud evidence gate remain open.

**Stage 7 local-telemetry starting slice (2026-12-01).**
`core/outcomes/telemetry_queue.py` validates an explicit allowlist, reduces a
homogeneous cohort of at least 20 to bucketed aggregates, gates local queueing
on user opt-in and organization policy, coarsens exact model versions, expires
retained batches and clears data on opt-out or policy denial. This queue is
in-memory and has no transport. When given the canonical `OutcomeStore` and an
explicit telemetry-control intent, it journals one release reservation per
coarse source/workflow/provider/model bucket for at least 30 days. The durable
event contains only that already-coarsened allowlist tuple, the current intent
revision and expiry; it omits aggregate payloads and run/member IDs. The
journal append serializes concurrent queue instances and the reservation
survives restart and opt-out/re-opt-in, while queued payloads remain ephemeral
and opt-out clears them. Without a store, the cooldown is process-local. The
OutcomeStore clock supplies persistent cooldown time; the local-only mode
still uses the caller timestamp. This reduces accidental same-bucket
differencing within one journal but does not authenticate cohort membership,
coordinate other journals/publishers or satisfy publication disclosure
controls. The bounded journal release limit fails closed rather than pruning
old metadata.
Upload/download and remote expertise distribution remain unbuilt. This is a
privacy-oriented fixture, not Stage 7 evidence of shared publication.

**Stage 7 offline expertise package (2026-12-01).**
`core/outcomes/expertise_package.py` exports and parses a bounded canonical JSON
package for one immutable expertise version. Import validates schema/features,
content and package digests, recipient scope and declared applicability, then
records the version as inactive with its source intent, source revision,
definition reference, original provenance and package digest. Reimport of the
same package is idempotent. The recipient can evaluate it through caller-supplied
held-out comparison data, activate explicitly, pin the exact version to an
attempt, and revoke without rewriting that historical pin. The digest detects
accidental tampering; it is not a signature, provenance authenticity proof or
network fetch. The `outcomes` CLI now exposes bounded package export/import,
expertise listing, offline case scoring, and explicit activation/revocation
with TTY confirmation bound to version, scope and content digest. Published
cohort disclosure and authenticated package origin remain open.

**Verification snapshot (2026-12-01).** The repository-wide suite, including
the settings policy boundary, quota calibration evaluator and join-policy
increment, MCP validator, calendar import/due-page CLI, and cancellation
executor fence, passed **7,871 tests, 30 skipped, 8
warnings** in 772.02s. The integrated core, graph, MCP, manual and mixed-domain
regression passed **181 tests** in 7.12s after the join-policy increment. The
focused MCP, graph-surface and harness regression passed **125 tests** in
39.02s after adding validator-generated evidence. The earlier broader focused
outcomes/MCP/graph/harness/host-client suite passed **630 tests, 1 skipped** in
66.00s before the settings-policy/quota-evaluator and join-policy increments,
covering
workflow, settings and artifact retention, backend, forecast, quota, expertise
worker-context, calendar, capacity, checkpoint, measurement, telemetry,
interruption/replay,
MCP branch gating, mixed-domain parity, manual adapters, return summaries,
snapshot-bound schedule catch-up, ambiguous-create reconciliation and
wrong-gate confirmation refusal, all-parent join readiness, and the local
worker replacement lease fence, revision-bound consultation responses and gate resolution, CLI consultation entry bound to local OS UID plus the unauthenticated manual response API, pending/proposed/resolved manual/MCP/CLI consultation status reads, held-out expertise cost/time-per-verified-outcome reporting, restart-safe telemetry cooldown, logical shared-slot reuse without changing an enrolled-host claim, due-occurrence local execution and replay safeguards, spawned-process graph peer completion, offline expertise-package transfer, CLI package export/import and explicit activation/revocation, expertise listing and offline scoring, required-gate continuity
across journal reopen, and subprocess replacement resume. Changed-file Ruff, generated documentation
check and `git diff --check` pass;
`ozagia overview --check REPO_SHAPE.md` reports stable shape matches.
Repository-wide Ruff still reports unrelated
unused-variable/import findings in Dev Manager evidence tests. This verifies
implementation integrity; it does not convert any Stage 2–7 partial fixture
into a stage exit.
The later calendar stale-`SEQUENCE` guard is covered by 128 focused calendar,
CLI and core tests but was added after this full-suite run.

**Verification refresh (2026-12-01).** After adding separately summarized
operator-attention measurements, stale queued-work revision preconditions
across store/manual/CLI/MCP, and rescheduled-occurrence replay coverage, the
full suite passed **7,880 tests, 30 skipped, 8 multiprocessing fork
deprecation warnings in 771.68s**. The combined focused measurement, forecast
CLI, parity, calendar, and provider-fixture regression passed **65 tests**;
changed-file Ruff, generated documentation, overview and diff checks passed.
This refresh supersedes the 7,871-test snapshot above. It verifies the current
repository test suite; the external and empirical stage exits remain open.

## Delivery controls

Stages 2 and 3 can progress in parallel once the core event and evidence contracts are stable. The calendar and messaging adapters can be built independently against the service contract. Cloud provisioning depends on worker reconciliation and budget enforcement. Telemetry depends on stable local measurements, and dynamic expertise distribution depends on local authoring and activation.

For each stage, record the pinned revision, supported capabilities, evidence for each exit criterion and any newly discovered limitation. Use offline fixtures for failures and quota scenarios, then verify provider and harness claims on the actual integration. Live model drivers require the repository's live opt-in and human approval. Treat the Docker credit run as a separate live integration milestone.

Release capabilities independently through the existing settings boundary. Preserve local and manual use at each stage. When disabling an integration, stop new admissions and reconcile in-flight operations. Before replacing any existing operational path, verify the lifecycle ownership map and preserve a rollback path. Dev Manager remains a historical comparison and optional migration source; it is not a runtime dependency for Ozagia. Review this plan after the pilot using observed outcome quality, attention and recovery rather than feature count.


**Verification after manual expertise authoring (2026-12-01).** The full
repository suite passed **7,881 tests, 30 skipped, 8 multiprocessing fork
deprecation warnings in 771.77s** after adding `expertise-define` and the
inactive starting expertise candidate. The focused expertise CLI, expertise
API, package and manual-adapter regression passed **27 tests**; changed-file
Ruff, generated docs, overview and diff checks passed. This supersedes the
7,880-test full-suite snapshot above.

**Stage 3 expertise dependency readiness (2026-12-01).** Expertise entries may
now declare prerequisite IDs in `applicability.requires_expertise`.
`expertise-check`, the manual adapter, and a read-only MCP tool report missing,
inactive, out-of-scope, and cyclic dependencies. Attempt start resolves and
pins the transitive active closure; journal replay validates the declared
closure. Focused tests cover gap reporting, refusal, worker-context pins,
reopen, and cycle detection. This is an implementable starting point for
expertise composition, not evidence that the candidate improves outcomes.

**Verification after dependency readiness (2026-12-01).** Focused expertise,
CLI, manual-adapter, MCP and package tests passed **47 tests**. The first full
suite run passed **7,883 tests and skipped 30**, with three expected MCP
surface snapshot failures because the new read-only tool had not yet been added
to those snapshots. After correcting the snapshots, `tests/test_graph_surface.py`
passed **33 tests**. Changed-file Ruff, generated-doc freshness, and
`git diff --check` passed. The suite's six multiprocessing deprecation
warnings are unchanged in kind from prior runs.

**Stage 3 and Stage 4 local regressions (2026-12-01).** Expertise readiness
coverage now includes undefined and out-of-scope dependencies and confirms
attempt start refuses without journaling an attempt. Stage 4 cancellation
coverage now reopens the canonical journal and retries the same occurrence,
proving that a prior cancellation fence still prevents executor re-entry and
does not create a second attempt. These local regression tests strengthen
readiness; neither establishes the Stage 3 empirical exit or Stage 4 live
calendar/ChatOps recovery exit.

**Stage 2 workflow graph revision precondition (2026-12-01).** Workflow graph
writes now accept an expected intent revision hash, checked within the
canonical journal writer transaction and included in idempotency matching. The
manual adapter, CLI and MCP forward the same precondition. Cross-surface tests
confirm stale submissions return `outcomes.stale` without moving the journal
cursor. This closes one parity gap; authenticated organizational policy,
respondent identity and full mutation/error parity remain open.

**Focused cross-stage verification refresh (2026-12-01).** After the Stage 2
workflow-graph revision precondition and Stage 3 dependency edge cases landed,
the focused parity/manual/CLI/MCP/expertise/graph-surface/calendar-file run
passed **116 tests with 1 cancellation-race test deselected**; that cancellation
restart test passed separately. Changed-file Ruff, generated-doc freshness and
`git diff --check` pass. The prior full-suite run predates these latest
regressions; no clean repository-wide rerun is claimed here.

**Stage 7 offline package applicability check (2026-12-01).** Recipient
compatibility now compares JSON primitive types as well as values, preventing
`true` from satisfying a numeric requirement (or vice versa); collection
members use the same exact-type comparison. Focused package tests pass. Package
hashes detect tampering but do not authenticate a publisher; signer identity,
trust and key distribution remain an explicit design gap, as do opt-out,
publication and remote fetch exits.

**Stage 5 local revocation/replay regression (2026-12-01).** A new checkpoint
fixture hands off work, revokes its exact project write scope, records an
interruption linked to that revoke fact, and reopens the journal. Replay leaves
the work stale and attempt cancelled; replacement resume refuses before
executor entry. The portable-checkpoint suite passes **22 tests**. This covers
an explicit local revocation response, not automatic revocation fan-out or
remote worker fencing.

**Clean repository-wide verification (2026-12-01).** After updating MCP tool
surface snapshots and adding Stage 2 graph revision parity, Stage 3 dependency
edge cases, Stage 5 revocation replay, and Stage 7 package applicability type
checks, the full suite passed **7,893 tests, 30 skipped, 8 multiprocessing
fork deprecation warnings in 772.99s**. This is the current clean suite result.
It verifies code consistency; it does not establish the empirical, remote,
provider, organization-authentication, or publication exits that remain open.

**Stage 2 work-interruption surface parity (2026-12-01).** The existing
journal-backed interruption mutation now has manual, CLI (`work-interrupt`)
and MCP (`outcomes_work_interrupt`) entry points. Each forwards the cause,
bounded reason, optional expected revision and exact revoke-record reference;
MCP actor labels remain unauthenticated. Cross-surface stale-revision tests
confirm the typed stale error and unchanged cursor/work state. Focused parity
coverage passed **129 tests**. This does not provide authenticated respondent
identity, automatic revoke fan-out, or complete mutation parity.

**Stage 4 bounded local catch-up entry point (2026-12-01).**
`recover_one_due_occurrence` scans a bounded, snapshot-pinned due page and runs
at most one mapped `proceed` item, delegating to the established gate,
cancellation and executor-entry fences. `inspect`, `notify` and unmapped
occurrences are skipped; callers can continue from a stable cursor after
reopen. Calendar event tests passed **22 tests**, including a two-item restart
case and gate refusal through the supervisor entry point. This is local
supervision plumbing, not a daemon, live calendar adapter, notification route
or full unattended downtime service.

**Clean repository-wide verification (2026-12-01).** After adding the
Stage 2 work-interruption surfaces and Stage 4 bounded recovery entry point,
the full suite passed **7,895 tests, 30 skipped, 8 multiprocessing fork
deprecation warnings in 774.19s**. This supersedes the 7,893-test run above.

**Stage 2 accessible terminal list and view contract (2026-12-01).** The
existing `ozagia outcomes list` now renders status, work, blockers, outcomes,
compact evidence references and enabled operations as labeled text rows. The
versioned `outcomes.view.v1` list projection exposes evidence refs, all
operation proposals (including disabled/unknown operations), available
operations and generic unknown-record rows. The focused view suite passes **7
tests**. This satisfies the accessible terminal-list starting slice; a
graphical Home projection and cross-surface usability review remain open.

**Clean repository-wide verification (2026-12-01).** After the
accessible terminal list/view projection and its updated end-to-end output
assertion, the full suite passed **7,895 tests, 30 skipped, 8 multiprocessing
fork deprecation warnings in 792.98s**. The focused outcomes suite passed
**532 tests, 1 skipped**. This supersedes the 774.19s repository-wide timing.

**Stage 5–7 local edge regressions (2026-12-01).** The readiness audit records
three further offline slices: portable replacement signals a cooperative
same-process old executor (23 focused tests); provider-fixture replay requires
a matching create→drain→release lifecycle (12 focused tests); and expertise
package parsing maps malformed Unicode input to a typed validation error (8
focused tests). These harden local contracts only. Distributed cancellation,
provider-backed lifecycle receipts, and authenticated package publication
remain open.

**Stage 2 failed-work retry parity (2026-12-01).** A failed current-revision
work item can now be requeued through the manual adapter, CLI
(`work-retry`) and MCP (`outcomes_work_retry`) using the canonical store
operation. The retry preserves its prior failed attempt history and does not
start execution or grant approval. A cross-surface fixture verifies all four
entry points converge on queued state; the focused parity file passes **5
tests**. Broader mutation and error parity remain open.

**Stage 2 cooperative interruption signal (2026-12-01).** The canonical
`interrupt_work` operation now signals a registered same-process cooperative
executor after the interruption record is committed. A threaded regression
confirms a late worker success cannot override the journaled stop. This does
not provide process-external or remote cancellation.

**Stage 4 catch-up admission recovery (2026-12-01).** Bounded recovery now
includes a current `proceed` admission that committed before an attempt or
execution result, a crash window that the ordinary due projection had hidden.
Recovery reuses the original intent-revision-bound admission; the unique
executor-entry claim still refuses duplicate callback entry after a claim.
Calendar event and ICS tests pass **40 tests**. This closes one local journal
recovery gap, not supervised downtime recovery, notifications or live calendar
catch-up.

**Verification after Stage 2 retry parity (2026-12-01).** The full suite ran
7,944 tests: **7,911 passed, 30 skipped and 3 failed** because the graph
surface's static expected tool-name snapshots omitted the new
`outcomes_work_retry` tool. Updated those snapshots; the graph-surface suite
then passed **33 tests**. The combined focused retry, interruption, checkpoint,
capacity and package suites passed **80 tests**. Generated docs, overview,
scoped Ruff and diff checks pass. The full suite was not rerun after the
snapshot-only correction.

**Stage 5 wake-claim denial conformance (2026-12-01).** The Ozma wake path
now has a regression that confirms a request without a matching host approval
stays pending and does not consume any approval budget after refusal. The
claim API remains non-spawning and model-free; this proves only the denied
claim boundary. No inference fallback is implemented or authorized by this
fixture, so the full Stage 5 fallback-conformance exit remains open.

**Clean repository-wide verification (2026-12-01).** After updating
the MCP tool-name snapshots for `outcomes_work_retry` and adding Stage 4
recovery for an admitted occurrence interrupted before executor completion,
`.venv/bin/python -m pytest -q` passed **7,915 tests, 30 skipped, with 8
multiprocessing fork deprecation warnings in 770.04s**. This supersedes the
intermediate snapshot-only failure recorded above.

**Stage 3 local hard-quota enforcement (2026-12-01).** Once an active hard
local-admission window has been recorded, attempt start requires a fresh
reservation for that work and revision; replay validates window coverage and
one-attempt use. Retrying failed work requires a new reservation, and direct
work transitions cannot bypass the attempt gate. Store, manual, CLI, MCP and
worker dispatch accept the reservation reference. Scheduled local recovery
accepts occurrence-to-reservation mappings so it honors the same cap. Starts
before quota configuration remain unmetered. Quota, manual, CLI and MCP tests
pass **37 tests**, including stale-reading refusal without a journal append.
The readings remain caller-supplied; this does not establish provider metering
or calibrate real spend.

**Stage 3/7 repository-wide verification (2026-12-01).** After active hard
quota enforcement and detached offline expertise-package signatures landed,
`.venv/bin/python -m pytest -q` passed **7,921 tests, 30 skipped, with 8
multiprocessing fork deprecation warnings in 771.16s**. This covers the
shared attempt-start replay guard and the signed-package verification path;
the empirical and external-provider exits remain open.

**Repository-wide verification after Stage 3 quota surfaces (2026-12-02).**
The full suite passed **7,950 tests, 30 skipped, with 8 multiprocessing fork
deprecation warnings in 800.72s**. It includes Stage 2 stale retry, attempt
finish and writer-locked attempt-start revision fencing; Stage 3 quota
admission/settlement and revision-pinned decision measurements; Stage 4
bounded local recovery/supervision; Stage 5 refusal of missing executors; and
Stage 7 telemetry cooldown atomicity. It also includes the scheduled-recovery
reservation mapping, cross-surface denied branch selection, Stage 6 concurrent
fixture provision and Stage 3 revision-interval validation of new and legacy
measurement summaries. It does not establish calibrated real metering or close
empirical and external-provider exits.

**Stage 2–4 local increments (2026-12-02).** Stage 2 now also tests stale
failed-work retry through store, manual, CLI and MCP: all refuse with
`outcomes.stale` and preserve the failed state and journal cursor. Stage 3
measurement events now retain their revision hash; decision-recorded and
rescue-steering events require a prior `decision_requested` for the same
revision, run and related ID. Stage 4 adds `run_local_recovery_cycle`, which
processes a bounded candidate budget from one fixed journal snapshot and
returns a continuation cursor; only `proceed` work enters the existing
executor fence, including across restart. Focused Stage 2–4 regression tests
pass **77 tests** after an additional old-revision linkage case; the refreshed
full suite passes **7,950 tests, 30 skipped, 8 warnings**. Scoped Ruff and
`git diff --check` pass. This remains a local recovery cycle, not a long-running
watchdog or external event/notification integration.

**Stage 4 local supervisor and Stage 5 fallback refusal (2026-12-02).**
`supervise_local_occurrences` wraps the bounded recovery cycle with injected
clock, stop and wait callbacks and a maximum cycle count. It preserves a fixed
journal snapshot while paging a backlog and captures a fresh snapshot only
after an idle wait. It is deterministic and embeddable, with no thread, OS
service or provider integration. Stage 5 `resume_once` now explicitly requires
an injected executor; a regression confirms a missing executor fails before
handoff or resume admission and leaves the previous worker/generation intact.
The combined focused Stage 2–5 suite passes **105 tests**; the full suite
passes **7,940 tests, 30 skipped, 8 warnings in 770.50s**.

**Stage 2 stale attempt-finish parity (2026-12-02).** A succeeded finish whose
attempt belongs to a superseded intent revision is refused through store,
manual, CLI and MCP as `outcomes.stale`; no journal append occurs and the
attempt remains running. The error-parity suite now passes **8 tests** with
scoped Ruff and diff checks; the repository-wide run includes this case.

**Stage 2 atomic attempt-start revision fence (2026-12-02).** The optional
revision token now flows through the store, manual adapter, CLI and MCP and is
checked under the journal writer lock before idempotent replay or attempt
creation. A stale token fails as `outcomes.stale` across all surfaces without
advancing the journal or queuing/running an attempt. Legacy fingerprints are
unchanged when the optional token is omitted. The focused parity, attempt,
manual and MCP suites pass **35 tests**. The subsequent repository-wide suite,
including the settings transaction manual/MCP/harness surfaces, passes **7,951
tests, 30 skipped, 8 warnings in 771.40s**.

**Stage 2 settings transaction harness parity (2026-12-02).** The manual
adapter and MCP now expose repository settings preview, gate, apply and
rollback. MCP cannot record approval; apply and rollback require an exact
approved decision created separately through the interactive CLI. Regressions
verify that an unapproved apply leaves both the settings file and journal
unchanged, approved apply/rollback work through the canonical journal, and a
harness preview targets only the selected worktree. The focused MCP, settings,
graph-surface, manual-adapter and harness suite passes **155 tests**; Ruff,
generated-doc freshness and `git diff --check` pass. This closes one local
harness/API surface gap but does not establish full Stage 2 parity or the
authenticated identity and policy exit.

**Stage 3 measurement-projection integrity (2026-12-02).**
`summarize_measurements` now raises typed validation/conflict errors for malformed
raw measurement events and duplicate measurement IDs instead of silently
skipping or deduplicating them. Raw-journal regressions cover unknown schema,
unknown kind and duplicate IDs; measurement/reachability tests pass **48**.
This protects projection integrity but does not authenticate or establish the
truth of operator-entered observations.

**Stage 3 measurement revision-interval validation (2026-12-02).** Summary
reads now validate optional event `revision_hash` values against the intent's
revision graph and the event's sequence interval. Legacy events without the
field remain readable with revision inferred from sequence. Raw decision and
rescue events must link to an earlier request from the same run/related ID and
revision interval. Malformed data objects, unsupported fields and forged or
cross-revision links fail closed. The combined measurement/reachability suite
passes **54 tests**; a repository-wide rerun is underway.

**Stage 6 concurrent ambiguous-create fixture (2026-12-02).** Two independent
`LocalProviderFixture` instances provisioning the same resource concurrently
now have a regression proving one journaled resource receipt is adopted by
both callers. The capacity/telemetry focused suites pass **19 tests**. This is
fixture concurrency evidence, not provider lifecycle evidence.

**Stage 3 quota reservation surfaces (2026-12-01).** Operators can now admit,
list and settle reservations through `ManualOutcomesAdapter` and
`ozagia outcomes quota admit|list|settle`; windows and required-window IDs
are caller-supplied bounded JSON. The MCP `outcomes_quota` projection is
read-only and paginated (maximum 100 rows), so agents cannot submit meter
readings or alter quota state. Scheduled recovery accepts occurrence-to-
reservation mappings and uses the same attempt-start checks. This makes the
local hard-cap workflow operable without internal Python calls; provider
metering and estimate calibration remain open. Quota, calendar, MCP and
graph-surface tests pass **104 tests** together.

**Stage 7 detached offline package signatures (2026-12-01).** Expertise
packages can now be signed into a separate Ed25519 sidecar and imported only
after verification against a recipient-supplied pinned public key. The signer
fingerprint is retained in the imported expertise provenance; private keys
and signatures are not journaled, imports remain inactive, and unsigned v1
packages remain supported unless `--require-signature` is selected. The
`outcomes-signing` extra is optional; signing and verification perform no
network access. POSIX CLI signing rejects symlinks and regular files with any
group/other permissions; other platforms use their filesystem ACLs. Four
focused tests cover key pinning, tamper and duplicate-key refusal, signed
inactive import provenance, and CLI behavior; unsigned v1 import remains
covered by the existing package roundtrip test. Publisher-key
distribution/revocation, authenticated cohort membership, upload/download
and opt-out publication evidence remain open.


**Stage 3 context-linked perceived-load capture (2026-12-01).** The existing
measurement journal now accepts an optional 1–7 perceived cognitive-load
self-rating linked to same-intent work or attempt and a bounded context tag
(planning, implementation, review, recovery or other). Summaries expose raw
observations and counts by rating/context, without computing a mean; CLI output
labels them descriptive. Timed `operator_attention_ms` remains separate. This
implements a low-burden capture field inspired by a four-day SAP field study
of 21 developers, which found perceived load related to both GenAI use and
task context while wearables added limited information. A 2026 matched event
study of over 500,000 GitHub developers found task activity gains attenuated
at release; a 151-participant maintainability study found downstream results
uncertain. These results inform what to measure, not an Ozagia effect estimate
or a claim from an initial three outcomes. [SAP field-study preprint](https://arxiv.org/abs/2609.37645), [NBER Working Paper 35275](https://www.nber.org/papers/w35275), [maintainability study](https://doi.org/10.1007/s10664-026-10889-1).


**Stage 2 exact project-link pin (2026-12-01).** Project-bound work now pins
the matching active link: one match is selected automatically, multiple matches
require an explicit `project_link_id`, and zero-link work remains unpinned
planning state. Attempt queue/start carry the pin and replay checks it. Local
backend effects and portable replacement require the exact pinned link. A
revocation interruption can stop only work pinned to that link; an overlapping
active link cannot broaden the revoked authority. Legacy `work.v1` without the
field replays unpinned, and omitted optional IDs retain the prior idempotency
fingerprint. The outcomes-focused suite passed **536 tests, 1 skipped** after
this change. This does not implement automatic revocation fan-out or
organization identity.

**Stage 3 perceived cognitive-load measure (2026-12-01).** The operator
measurement journal accepts an optional 1–7 perceived-load rating associated
with same-intent work/attempt and a bounded context tag. Summary reports raw
ratings/distributions without a mean or effect claim; timed attention remains
separate. New 2026 studies motivate measuring verified releases rather than
activity, downstream correction/maintainability, and context-linked perceived
load, but do not estimate Ozagia effects. Details and caveats are in the
[provisional baseline](../results/intent_to_outcomes_starting_baseline_2026-12-01.md).

**Clean repository-wide verification (2026-12-01).** With exact
project-link pinning and optional perceived-load capture included, the full
suite passed **7,908 tests, 30 skipped, and 8 multiprocessing fork deprecation
warnings in 770.16s**. This supersedes the 7,895-test run above.

**Historical Stage 2 MCP evidence-recording increment (2026-12-02; superseded by the evidence-provenance refusal below).** MCP briefly exposed revision-pinned caller-claim recording. The later provenance audit found that arbitrary caller references could satisfy successful-attempt completion without authentication. That tool now rejects caller claims; only fixed-validator evidence is accepted through MCP.

**Stage 4 bounded-backlog restart continuation (2026-12-02).** The local supervisor accepts a paired occurrence cursor and fixed snapshot sequence, so a caller can resume a bounded backlog after reopening the canonical journal. A regression confirms the completed item is not rerun and only the next item executes. This remains a local embeddable supervisor, not an installed service or external event integration.

**Stage 5 prohibited implicit fallback regression (2026-12-02).** A fake graph
executor that returns an uncertain result is called once; the work remains
waiting with its uncertain attempt, and the worker does not launch a retry or
implicit fallback. The peer-dispatch suite passes **3 tests** with scoped Ruff
and diff checks. This establishes a prohibited implicit retry/fallback case;
there is no model fallback runner, so authorized inference fallback remains
unimplemented, and general remote fencing, peer recovery and process-external
cancellation remain open; the constrained single-target canonical-journal
adapter is recorded in the later Stage 5 entry below.

**Stage 3 resume-to-first-useful-action measurement (2026-12-02).** A
`first_useful_action` measurement now links to an earlier `resume` event from
the same run and revision. It rejects cross-revision, missing or future resume
links, caller-supplied elapsed durations, backwards timestamps and multiple
first-action markers for one resume. Measurement summaries derive the elapsed
wall time from event timestamps and the CLI displays it separately from
`operator_attention`. The measurement, reachability and CLI suites pass **102
tests** with scoped Ruff and diff checks. The refreshed repository-wide suite,
including the Stage 5 prohibited-fallback regression, passes **7,962 tests, 30
skipped and 8 multiprocessing fork deprecation warnings in 780.12s**. This makes the study-informed
starting baseline collectable during real use; no observation or effect is
claimed until Ozagia-managed outcomes are actually recorded.

**Stage 7 prepared-payload enqueue guard (2026-12-02).** `LocalTelemetryQueue`
now refuses raw dictionaries and modified payload mappings; only an unchanged
payload emitted by `prepare_batch` reaches enqueue. This closes an accidental
API path that could have supplied a fabricated `cohort_size` and skipped the
minimum-cohort check. Fourteen telemetry tests pass with scoped Ruff and diff
checks. The marker is a same-process API guard, not authenticated cohort
membership or protection against arbitrary code in the process. Cohort
authentication and live publication remain open; the later signed expertise
package fetch slice is recorded below.

**Stage 7 disabled publication API contract (2026-12-02).** The companion
`ozagia.com` Worker now has a disabled-by-default D1 API contract for
publishing and fetching already-aggregated, allowlisted telemetry batches.
It enforces publisher-token authentication, a minimum disclosed bucket of 20,
one release per coarse dimension set during a 30-day retention window,
idempotent retries, expiry cleanup, and whole-publication withdrawal with a
cooldown tombstone. Seven native Node tests use a fake D1 binding and synthetic
aggregates, including `worker.js` route integration for configured and
unconfigured requests and scheduled expiry cleanup. Wrangler config contains
no D1 binding or publisher secret, so the
API returns 503 until separately configured. The API authenticates only the
publisher: it cannot establish cohort membership or verify a claimed count,
and independent publishers/journals can still differ. Member-level deletion,
real retention behavior, live deployment and authenticated cohort membership
are not proven; Stage 7 remains open.

**MCP test-process signal cleanup (2026-12-02).** Repository-wide verification
exposed that `integrations.mcp.server.main()` left its SIGTERM handler installed
after serving returned, interfering with later process tests. The main entry
point now restores its prior handler in `finally`; a regression covers that
lifecycle. The MCP server suite passes **42 tests**, and the handler regression
plus the three affected process/concurrency tests pass **5 tests** together.

**Repository-wide verification after Stage 7 and MCP process cleanup
(2026-12-02).** The fresh `.venv/bin/python -m pytest -q` run passes **7,964
tests, 30 skipped and 8 multiprocessing fork deprecation warnings in
791.86s**. It includes the prepared-payload cohort guard, first-useful-action
measurement and restored MCP SIGTERM handler. The earlier run's three process
failures were eliminated by restoring the prior SIGTERM handler; focused
regressions for the handler and affected concurrency tests pass.

**Stage 1B local model path correction (2026-12-02).** A synthetic coding task
completed through Ozagia's graph-mode harness with the local HyperQwen vLLM
service (`qwen3.8-27b`, Swift 1.5 Qwen3.8-27B) at `127.0.0.1:18020/v1`, as
documented in `/home/matt/code/setup/services/hyperqwen/README.md`. The model
fixed a toy `add()` function, ran its two tests, and returned a report. This
confirms a conversational harness path with the actual local model; it is not
an Ozagia-managed outcome because no outcomes intent, approval gate, operator
decision or canonical journal receipt was created for the task. It does not
replace the first-three-real-outcomes characterization or paired-frame study.
Sanitized run details and artifact hashes are recorded in the [Stage 1B
pilot evidence](../results/intent_to_outcomes_stage1b_native_pilot_2026-11-30.md).

**Initial cross-host and local-notification verification (2026-12-02).** The actual
remote-host SSH conformance run on `192.168.40.19` passes **10 tests** with the
target configured; scoped Ruff and `git diff --check` pass. The loopback ntfy
adapter passes **16 tests**, and a disposable local server delivered the
randomized-topic test notification with a matching receipt. The combined
focused suite passes **25 tests, 1 skipped** without the SSH target variable.
The preceding full `.venv/bin/python -m pytest -q` run without a host target passes **7,989 tests, 31
skipped and 8 multiprocessing fork deprecation warnings in 859.37s**. The
additional skip is the intentionally target-gated SSH host test; its live host
run passed separately. The local worker and notification results are
implementation/conformance evidence, not completion of Stage 4 or Stage 5.

**Final target-enabled full verification after sandbox fence prototype (2026-12-02).**
Running `.venv/bin/python -m pytest -q` with
`OZAGIA_SSH_WORKER_TARGET=matt@192.168.40.19` passes **7,992 tests, 30
skipped and 6 multiprocessing fork deprecation warnings in 798.37s**. All
three actual-host SSH cases (checkpoint resume, gated graph peers, sandbox
fencing) ran in this full suite. The local ntfy adapter's 16 tests,
native-harness regression tests and existing process tests are included. Live
HyperQwen calls and ntfy service delivery ran separately. The paired-frame
pilot ran in isolated worktrees and is documented in the [HyperQwen frame
report](../results/intent_to_outcomes_hyperqwen_frame_smoke_2026-12-02.md); it
is not a pytest test or a canonical outcomes-journal run.

**Stage 2 instructed-model-to-MCP conformance (2026-12-02).** The real local
HyperQwen 3.8 27B service (`qwen3.8-27b`, Swift 1.5 Qwen3.8-27B W4A16
HyperQwen checkpoint) selected one
`outcomes_work_add` call over MCP stdio; the handler appended it to a
disposable canonical outcomes journal. The runner returned that result to the
model, which selected read-only `outcomes_show`; its result was also returned
before the model produced a final response. Reopen showed one queued item and
zero attempts, gates, decisions or effects. The prompt, schemas, model
arguments, receipts, reopened projection, rerunnable script and SHA-256
manifest are in
the [smoke evidence](../results/intent_to_outcomes_stage2_hyperqwen_mcp_smoke_2026-12-02/).
This proves a bounded instructed model ↔ MCP ↔ journal round trip; it did not
run a full conversational task or authorize work. Manual/harness lifecycle
wiring and broader mutation parity remain open, so this does not pass the
Stage 2 exit.

**Stage 2 supported harness and MCP allowlist smoke (2026-12-02).** The
server-enforced `--mcp-tool-allow` option now filters both `tools/list` and
`tools/call`; unknown configured names fail closed and `--mcp-tool-deny-all`
exposes none. The full MCP server/harness modules pass **129 tests**. Through
`ozagia agent --mcp coding`, local HyperQwen 3.8 27B completed one
`outcomes_work_add` and one read-only `outcomes_show` in a disposable Git
project. The server denied an attempted unavailable `dev_context` call; an
incomplete write request also failed without an append before the model
retried correctly. Reopened journal: one queued item, zero attempts, gates,
decisions, evidence or effects. Sanitized transcript and action evidence are
in the [smoke artifacts](../results/intent_to_outcomes_stage2_hyperqwen_mcp_smoke_2026-12-02/).
This smoke by itself verifies the supported agent/harness path and bounded
tool restriction, not the full Stage 2 exit. The separate selected-worktree
mixed-domain lifecycle regression recorded above supplies the local exit
evidence.

**Stage 2 spawned-worker cancellation observation (2026-12-03).** A cooperative
local executor in a spawned process now polls the canonical outcomes journal
and stops when its attempt is terminalized by an explicit per-work
`operator_stop` or exact-link revocation interruption. No process-local event
or second cancellation store is required for the child to observe that
transition. The interruption suite passes **17 tests**, including both
parent-to-child cases; scoped Ruff and `git diff --check` pass. This adds
process-boundary cancellation evidence, not automatic scope-wide revocation
fan-out; Stage 2's local/offline exit was already passed.

**Stage 4 uncertain local-notice reconciliation (2026-12-03).** Loopback ntfy
publishing now tags each message with the deterministic journal notification
ID as `X-Sequence-ID`. Default caching remains disabled; cache retention is an
explicit local opt-in. The new read-only reconciliation command verifies the
exact cached message ID, sequence ID, topic and journaled content digest, then
requires a TTY confirmation and appends one linked reconciliation event to
the canonical journal. It never resends, and reports only `server_observed`,
not subscriber receipt or human response. A cache-disabled/missing cache stays
uncertain. The focused ntfy/calendar/supervisor/systemd/CLI group passes
**76 tests**; Ruff, systemd unit validation and diff checks pass. No ntfy
binary/image was available for a real-server reconciliation smoke, and the
service on port 8123 was not contacted. Stage 4 still lacks live calendar
provider recovery, installed reboot supervision, named-human response,
configurable identity/intake limits and fresh staffing inputs.

**Stage 5 controlled partition and pre-fence mapping checks (2026-12-03).**
Before remote fencing, the journal validator now checks that the SSH mapping
belongs to the work item's exact project and that the current local principal
has the pinned write scope. Revoked scope and cross-project mapping regressions
prove rejection before SSH, request append or lease advance. The target-enabled
fault-injection sequence also leaves a fence pending across journal reopen
while SSH is unavailable, blocks competing handoff/effect/finish, then restores
SSH, retries the same request, records the exact remote receipt, admits the new
lease and refuses a stale-generation new digest. The plan's simulated/control-
partition criterion is therefore covered; this is not a real host outage or a
distributed pool test. The focused portable-checkpoint/SSH group passes **58
tests** against `matt@192.168.40.19`, with Ruff and diff checks clean. The
assignment activity list and journaled local capacity pool are covered across
worker replacement and reopen; distributed multi-host pool continuity remains
open.

**Stage 7 local aggregate-download configuration surface (2026-12-03).** A
bounded versioned JSON config loader now validates independent local and
organization controls, workflow categories and caller-pinned Ed25519 public
keys, rejecting private keys, symlinks, duplicate fields and oversized input.
`telemetry-config-check --config-file` displays only the flags, categories,
key counts and digest and runs before project-state initialization; it makes no
network or journal writes. Config loader and CLI tests pass **18 tests**. This
makes local configuration inspectable; it does not add network fetch,
publisher enforcement, configured organization trust or an estimator/router
consumer, so Stage 7 remains open.

**Stage 2 manual evidence revision parity (2026-12-02).** The manual adapter
now requires current-revision evidence, matching the CLI and MCP policy; an
explicit request to disable the guard is rejected. Stale evidence and the
downgrade attempt both leave the canonical journal unchanged. The focused
manual/mixed-domain tests pass **10 tests**. Details are in the [manual parity
result](../results/intent_to_outcomes_stage2_manual_parity_2026-12-02.md).
This closes one manual evidence-write parity gap; Stage 2's broader mutation,
error, respondent-authentication and harness lifecycle exits remain open.

**Stage 4 journaled local notification dispatch (2026-12-02).** An explicit
one-shot dispatcher now appends an eligible current-revision notification
intent before calling the loopback-only ntfy adapter, then records a matched
sent receipt or an uncertain result. Replay verifies schedule/reevaluation
binding and that persisted evaluation time falls between the due time and the
append timestamp. Uncertain delivery cannot be retried automatically; there
is no automatic due dispatcher. Fifty focused calendar, notification and
ntfy tests pass. A temporary ntfy 2.38.3 container delivered a randomized
topic notice and the reopened canonical store projected the matching receipt
as `sent`; its container, image and temporary journal were removed. This is
local delivery evidence, not a live event source or supervised downtime
recovery, so Stage 4 remains open.

**Stage 5 canonical remote-effect adapter (2026-12-02).** The constrained
`SSHJsonBackendAdapter` uses canonical `prepare_backend_effect` and
`complete_backend_effect` for one `issue.json` target inside a random
`/tmp/ozagia-project-*` sandbox on `192.168.40.19`. The worker locks
compare-and-swap and reconciliation, persists a per-effect receipt before
target replacement, and leaves a no-write tombstone that prevents a delayed
request from writing after reconciliation. It recomputes the request digest
from the bounded mapping/link/revision/document fields. Local store transitions
refuse unlink, scope revocation and mapping updates while an affected effect
is unresolved. Focused adapter/executor tests pass **26 passed, 4 skipped**.
The actual-host disposable test now drops the SSH response after the remote
target and remote idempotency receipt commit, reopens the canonical journal,
reconnects and reconciles from the remote receipt, and confirms the
target-backed effect and mapping revision advance exactly once.
The actual-host test and all four adapter tests pass; changed-file Ruff passes.
The remote receipt is a scoped idempotency/fence record, not a
second workflow journal. The later **concurrent local/SSH graph-peer
conformance** entry records two assigned branches overlapping against this
coordinator journal. Remote revocation/partition recovery, independent journal
replication, broader project/provider support and process-external cancellation
remain open, so Stage 5 does not pass.

**Stage 5 concurrent local/SSH graph peers (2026-12-02).** `dispatch_once`
and `run_once` now accept an optional exact `work_id`; readiness and
`start_attempt` still validate the selected node against the current journal
revision and claimability under the canonical lock. This lets independently
assigned peers avoid racing for the same first frontier item while preserving
the shared journal as authority. A host-gated test starts two local processes,
one executing a deterministic local branch and one executing a deterministic
SSH branch on `192.168.40.19`; it proves the task intervals overlap, both
approved branches succeed, and the join sees both terminal receipts. The
actual-host test passed three consecutive runs; the affected outcomes/peer/SSH
suite passes **89 tests** with the target configured and scoped Ruff passes.
This closes concurrent graph-only execution for one coordinator journal, not
remote revocation, network-partition recovery against the canonical journal
or process-external cancellation; Stage 5 remains open.

**Stage 6 local Podman provider conformance (2026-12-02).** The opt-in
`PodmanLocalProvider` used the preloaded immutable Python image with
`--pull=never`, no network, read-only root, dropped capabilities, no-new-
privileges and bounded memory/CPU/PIDs. A real local lifecycle created and
inspected the container, reopened the canonical journal, recorded zero-work,
drained and removed only its uniquely labeled container, then replayed the
receipts; the enrolled-host claim/session stayed unchanged. Rootless Podman
needed `--cgroups=disabled` in this environment; inspect confirmed requested
resource limits. Two focused tests pass, Ruff passes, and no disposable
containers remain. This does not establish cloud credits/cost or a shared-pool
return, so Stage 6 remains open.

These are implementation and conformance increments, not blanket stage exits.
Stages 3 and 7 still lack their independently sourced expertise comparison
and authenticated publication/fetch paths. No productivity effect or
real-outcome characterization is inferred from the local model smokes.

**Stage 3 evidence-fit audit (2026-12-02).** The current manual expertise
candidate describes resuming Ozagia-managed work from the canonical state. The
HyperQwen paired-frame pilot instead tests preserving a legacy caller's
`timeout=0` behavior in a synthetic coding task, so it is not a test of that
candidate. No independently sourced, held-out Ozagia workflow cases with
independently checked expected outcomes are available in the repository; a
new model comparison was not run rather than presenting a mismatched sample as
expertise evidence. The next valid pilot should freeze/review the expertise,
sample fresh matched cases from real Ozagia work, preregister outcomes and
stop/escalation cases, then report verified result, runtime, rescue/recovery
effort and authoring/review overhead. Local model spend is zero direct
inference cost; runtime should be reported separately. The existing forecast,
quota and hard-cap fixtures remain implementation evidence, not a substitute
for that comparison.

**Repository-wide verification after the Stage 4–6 increments (2026-12-02).**
With `OZAGIA_SSH_WORKER_TARGET=matt@192.168.40.19`,
`.venv/bin/python -m pytest -q` passes **8,008 tests, 31 skipped and 8
multiprocessing fork deprecation warnings in 803.63s**. This includes the
journaled notification replay checks, unresolved-effect transition guards,
remote worker tests and all target-enabled SSH host cases. The first refresh
found one old test that expected an unresolved effect's mapping to change; the
test now verifies that reconciliation must precede the mapping change. Scoped
Ruff passes for the changed outcomes/adapter/test files; repository-wide Ruff
still reports four unrelated unused imports/assignments in Dev Manager evidence
tests. `git diff --check`, the Stage 2 evidence manifest and the repository
shape check pass. The opt-in Podman lifecycle and actual ntfy delivery were
verified separately as recorded above. This verification does not close the
remaining empirical, supervised-service, cloud-cost or publication exits.

**Stage 5 remote revocation and cancellation audit (2026-12-02).** The initial
audit found that the SSH executor terminated only its local process group and
could not prove remote stop. The bounded cancellation slice above now corrects
that gap for its deterministic remote task allowlist: an exact journaled scope
revocation signals the in-process executor, a second strict-host-key SSH
request validates worker PID/start-time/script identity, and the worker
acknowledges only after exit. The host integration confirms stale work and a
cancelled terminal attempt after reopening the sole canonical journal. This
does not cancel effect operations or prove stop during network partition; lack
of acknowledgment remains uncertain. No worker-side workflow journal was
added.

**Full verification after Stage 2 harness allowlist (2026-12-02).** With
`OZAGIA_SSH_WORKER_TARGET=matt@192.168.40.19`,
`.venv/bin/python -m pytest -q` passes **8,017 tests, 31 skipped and 8
multiprocessing fork deprecation warnings in 794.37s**. This run includes the
new MCP allowlist server/harness coverage and all enabled actual-host SSH
cases. The two MCP/harness modules separately passed **129 tests**; scoped
Ruff, `git diff --check`, the Stage 2 evidence manifest and repository shape
check pass. The bounded OpenCode+HyperQwen harness smoke used only the
allowlisted work-add and read-only show tools in a disposable Git project.
This verification does not close the independent empirical, supervised event,
remote cancellation/recovery, cloud-cost or authenticated-publication exits.
This full-suite result predates the subsequent Stage 5 cancellation protocol
change; the changed SSH executor/worker/test set has its own focused evidence
above and needs inclusion in the next repository-wide refresh.

**Full verification after Stage 2/4/5 increments (2026-12-02).** With
`OZAGIA_SSH_WORKER_TARGET=matt@192.168.40.19`,
`.venv/bin/python -m pytest -q` passes **8,027 tests, 31 skipped and 8
multiprocessing fork deprecation warnings in 800.98s**. This supersedes the
8,017-test run above and includes the manual evidence-revision guard, bounded
ICS-file polling source, acknowledged remote revocation cancellation and all
enabled SSH host cases. The Stage 7 Worker contract separately passes five
native Node fake-D1 tests. Scoped Ruff, `git diff --check`, the Stage 2
evidence manifest and repository-shape check pass. Stages 2–7 remain
incomplete: independent real-case measurements; installed Stage 4 service and
provider route; partition/effect-operation recovery; cloud cost and shared
pool receipts; authenticated cohort membership, deployment and expertise
fetch still require work and evidence.

**Stage 2 idempotency-conflict parity (2026-12-02).** Reusing a work-create
idempotency key for a different payload now produces `outcomes.conflict` on
the canonical store, manual adapter, CLI and MCP surfaces. The regression also
checks that no extra work item or journal record is created. This covers the
work-create conflict case only; authorization and broader mutation/error
parity criteria remain open.

**Stage 6 Podman recovery-session invariant (2026-12-02).** The opt-in local
Podman lifecycle now assigns a fresh observation session when an adapter is
reopened without an explicit session ID. This prevents a prior process's
zero-work observation from authorizing a post-restart drain; the reopened
provider must record a current-session zero-work observation first. An
actual rootless Podman run against an already cached immutable Python image
passed the lifecycle and recovery checks, and removed its uniquely labeled
container. No image pull or network access was used. This remains local
provider conformance only; cloud release receipts/cost and shared-pool return
remain open.

**Stage 2 manual approval boundary (2026-12-02).** The manual adapter's
`record_decision` now fails closed instead of treating caller-supplied actor
labels as approval identity. Regression tests confirm the refusal appends no
decision/journal record; manual branch selection and consultation resolution
continue to require a decision written through the trusted store path. The
interactive CLI remains the only current human decision interface and binds
confirmation to the local OS account. Organization identity and authenticated
manual/API respondents remain open. `OutcomeStore.record_decision` is an
internal journal primitive: it validates decision/gate bindings but does not
authenticate callers, so integrations must establish identity before calling
it; actor values remain audit metadata.

**Full target-enabled verification after Stage 2–6 local increments
(2026-12-02).** With `OZAGIA_SSH_WORKER_TARGET=matt@192.168.40.19`,
`.venv-plan-verify/bin/python -m pytest -q` on Python 3.13.16 passes **8,041
tests, 31 skipped and 12 multiprocessing fork deprecation warnings in
821.63s**. This supersedes the 8,033-test run above and includes all enabled
SSH host cases, the Stage 2 cross-surface work-create idempotency conflict and
manual-approval refusal tests, the Stage 4 hardened CLI calendar import, the
Stage 5 uncertain-disconnect recovery regression, and the Stage 6 fresh
observation-session regression. Stage 7 fetch/import tests and signing checks
are included. The opt-in rootless Podman lifecycle suite separately passes
three tests on Python 3.13.16 against a cached immutable image with no network
pull. Stage 7's Worker contract passes 12 fake-D1 Node tests across the cohort
and package APIs. Stages 2–7 remain open against their full criteria.

**Stage 5 lost-response recovery fault injection (2026-12-02).** A local fake
SSH transport now drops a remote result after dispatch. `run_once` records the
attempt as `uncertain`; reopening the coordinator journal preserves the
waiting work and uncertain attempt, and a subsequent dispatch tick starts no
duplicate attempt. This verifies fail-closed local recovery behavior for a
transport disconnect, not a real network partition or remote process stop.
Network-partition fencing/reconciliation and cancellation of effect operations
remain open.

**Stage 2 dependency-blocked attempt-start parity (2026-12-02).** Starting a
typed dependent work item before its prerequisite completes now has a
cross-surface regression for store, manual adapter, CLI and MCP. Each returns
`outcomes.invalid_state`; the cursor, queued work and attempt set remain
unchanged. This verifies one readiness refusal path, while broader authorization
and mutation-specific parity remain open.

**Stage 7 signed expertise package fetch slice (2026-12-02).** The
`expertise-fetch` CLI uses a fixed versioned API path, exact hostname allowlist,
HTTPS by default, no redirects, bounded response/time, and exact expertise ID,
version and optional digest pins. It verifies the detached Ed25519 signature
against a locally pinned key (the returned key is untrusted metadata), then
imports into the selected canonical journal as inactive expertise. The
companion website Worker has a disabled-by-default D1 endpoint for publisher-
token-gated immutable package publication and public retrieval by ID/version;
it does not establish signer trust. Local Python loopback tests cover fetch,
signature, bounds, path/digest/key refusals and inactive import (**26 passed**
across fetch/package/CLI/signing suites). Worker fake-D1 tests cover the
publication/fetch contract (**12 passed**, including the cohort API suite).
No public fetch, D1 configuration, deployment or activation was performed.
Stage 7 still lacks a real publication/fetch/activation lifecycle, authenticated
cohort membership, and deployment/retention evidence; the stage does not pass.


**Stage 2 authenticated-respondent boundary (2026-12-02).** The manual
adapter now refuses consultation responses when it cannot authenticate the
respondent; caller-supplied respondent labels no longer count toward a quorum.
The regression verifies refusal without a journal append, then exercises the
canonical writer as an authenticated integration would. The adapter and
consultation suites pass **17 tests**, and scoped Ruff passes. The interactive
CLI's local OS identity path remains available. Organization-managed respondent
identity and broader Stage 2 mutation parity remain open. The full 8,041-test
run predates this focused guard.

**Stage 5 remote cancellation-token replay guard (2026-12-02).** A remote
worker now refuses to reuse a cancellation token after its first attempt while
preserving the original control record, preventing a replay from replacing the
status that cancellation relies on. Focused tests pass **3 cases** for token
reuse, acknowledged cancellation and refusal to cancel effect operations;
scoped Ruff and `git diff --check` pass. This is local protocol replay evidence,
not network-partition recovery or proof that a remote process stopped while the
host is unreachable. The full 8,041-test run predates this guard.

**Stage 1B local HyperQwen-managed workflow (2026-12-02).** In an isolated
snapshot of the current project tree, local Swift 1.5 HyperQwen 3.8-27B proposed
an operator-facing `docs/ops.md` section through `ozagia agent`; MCP tools were
denied, and the model did not edit files. The proposal was applied to the
snapshot via `effect-local`, bound to a running attempt, current intent
revision, target base hash and local grant epoch. `git diff --check`, exact
CLI-help checks and bounded content assertions passed; an explicit effect
replay returned `duplicate=true` with unchanged target bytes. After reopening
the canonical journal, the view and return-to-work summary showed the terminal
attempt, evidence and required gate and the intent was moved to
`waiting_decision`. The exact proposal and sanitized receipts are in the
[Stage 1B HyperQwen managed pilot](../results/intent_to_outcomes_stage1b_hyperqwen_managed_pilot_2026-12-02/README.md).
At the time this snapshot was captured, the gate `stage1b-operator-review`
was pending. The user later approved the exact proposal. The primary checkout
now records that approval against the same action digest in its canonical
outcomes journal and applies the exact content through `effect-local`; see the
approved primary-worktree application entry below. This closes the local
Stage 1B operator-review/application gate. No operator attention or
context-regain observations were collected, so Stage 3 characterization
remains open.

**Stage 7 local signed-package lifecycle integration (2026-12-02).** One
focused regression now joins the local fetch path to the canonical expertise
lifecycle: fetch and verify a loopback-served signed package, retain it
inactive, report its compatibility gap, explicitly activate it, pin its exact
version to an attempt, revoke it, then reopen the journal and confirm that the
historical pin survives while new attempts cannot select the revoked version.
The fetch, expertise, package, signing and CLI suites pass **41 tests**; scoped
Ruff and `git diff --check` pass. No public service or publication was used and
no cohort membership was fabricated. This is local lifecycle conformance only;
authenticated cohort membership, real publication/fetch/deployment and
independent usefulness evaluation remain open, so Stage 7 does not pass.

**Stage 7 offline roster-pinned membership verifier (2026-12-03).** The new
`core/outcomes/telemetry_membership.py` verifier accepts an explicitly
caller-pinned organization Ed25519 public key, a signed roster of opaque
pseudonymous principals with validity/revocation intervals, and distinct
member signatures bound to the roster digest, cohort dimensions and period,
nonce, and exact aggregate digest. Roster, per-member receipt and threshold
release records replay through the existing `<state>/outcomes/` journal;
release refuses duplicate cohort periods, replayed journal-local nonces,
stale roster versions, expired keys and missing/distinct-member thresholds.
The API returns only hashes, count, threshold and release ref. Membership,
baseline-import and telemetry-queue suites pass **33 tests** after wiring the
proof into estimator release; repository Ruff and `git diff --check` pass.
Tests use generated keys and pseudonymous fixture IDs. No organization key is
configured and no real roster, publication, or download is verified. Trust is
only as strong as the locally supplied pin; deduplication is confined to one
canonical journal. A local baseline cannot be released to the estimator
without a matching membership event, with digest, release ref, roster key ID
and period bound to the required gate and durable comparison manifest. No
remote publisher, live download, or router consumer is connected. Stage 7
remains open.

**Stage 6 cloud-provider gate audit (2026-12-02).** Existing rootless Podman
and local ambiguous-create fixtures establish local lifecycle contracts only.
The Stage 6 exit still requires provider-backed ambiguous-create reconciliation,
a real shared-pool return preserving an enrolled host at the provider boundary,
and a confirmed release receipt plus measured credit/billed usage. No approved
no-cost on-prem fixture can establish those cloud criteria. The current record
has no selected provider/Docker service, covered credit scope, or bounded spend
allowance, so no external lifecycle was attempted. Before that pilot, identify
the provider/service and covered credits and approve a spending cap; then retain
tagged create/inspect/drain/release receipts and metering.

**Stage 2 MCP evidence-provenance refusal (2026-12-02).** The general
`outcomes_evidence_record` MCP tool now fails closed with
`outcomes.invalid_request`: MCP cannot authenticate arbitrary caller-asserted
evidence or provide a trusted verifier. Its schema description directs clients
to the fixed Python-effect verifier or an authenticated operator path. A
regression confirms refusal appends no journal record and a successful attempt
cannot finish by referencing forged evidence. MCP/graph-surface/server suites
pass **99 tests** and scoped Ruff passes. Fixed-validator evidence remains
available; the full target-enabled suite began before this change and predates
it. Authenticated organization identity and the broader Stage 2 parity exit
remain open.

**Full verification refresh (2026-12-02).** After the Stage 2 MCP
evidence-provenance refusal, Stage 5 cancellation-token replay guard and Stage 7
signed-package lifecycle integration landed, the target-enabled full suite
passed **8,043 tests, 31 skipped, with 8 multiprocessing fork deprecation
warnings in 805.68s** using Python 3.14.8 and the configured remote worker at
`192.168.40.19`. This supersedes earlier full-suite totals. It verifies the
current local implementation and regression suite; it does not satisfy the
remaining empirical, provider, authenticated-identity, operational or human
approval gates described above.

**Stage 6 real local Podman lifecycle (2026-12-02).** Ran the opt-in actual
provider test against cached immutable Python image
`sha256:4f228bc1cbcfc794e4878312cfc241d368eff55a21c08d1e2bb263116c4ef524`
with rootless Podman. The disposable container was created with no network,
mounts, or devices and bounded CPU, memory and PID limits; inspect receipts
were reconciled through the canonical outcomes journal. After reopening the
store, a fresh work observation was required before drain; the test then
confirmed stop, release, resource absence and preservation of a separate
enrolled-host capacity claim. The single opt-in test passed in 7.97s, with no
image pull. This is real local provider evidence, not cloud/shared-provider
pool evidence: provider credits, ambiguous-create reconciliation against a
real cloud API, billed usage and cloud release receipts remain open, so Stage 6
does not pass.

**Stage 3 preregistration and cost uncertainty (2026-12-02).** Added a blank,
operator-fillable real-case preregistration and run sheet at
[`intent_to_outcomes_stage3_real_case_preregistration.md`](../results/intent_to_outcomes_stage3_real_case_preregistration.md).
It pins independent acceptance sources, two distinct real cases, frozen input
snapshots, expertise applicability/version, comparison order, outcome/evidence
review, author/review/maintenance overhead and directly observed attention.
It contains no registered task or outcome, so the empirical exit remains open.
The deterministic expertise scorer now accepts explicit unknown (`null`)
run/authoring costs and returns unknown totals/deltas instead of treating
unmetered local Qwen compute as zero. Known zero cost must be supplied
explicitly. Result schema v2 identifies this nullable-cost contract.
The focused expertise scorer and CLI suites pass **18 tests**; scoped Ruff and
`git diff --check` pass.

**Full verification after Stage 3–6 evidence, scorer alignment and Stage 4 CLI dispatch (2026-12-02).**
With `OZAGIA_SSH_WORKER_TARGET=matt@192.168.40.19`,
`.venv/bin/python -m pytest -q` passed **8,048 tests, 31 skipped, with 8
multiprocessing fork deprecation warnings in 811.38s** on Python 3.14.8. This
includes the real-host dropped-response reconciliation regression, nullable
unmetered expertise-cost scorer, corrected package integration assertion, and
loopback-only calendar notification CLI.
The opt-in real rootless Podman lifecycle and transient systemd/ntfy integration
were separately executed and passed; neither is run by the default suite.
Scoped Ruff and `git diff --check` pass. This verifies the combined local tree;
all empirical, human-approval, persistent/live provider and cloud exit gaps
remain open as described above.

**Stage 4 local notification CLI route (2026-12-02).** Added
`outcomes calendar-notify-local`, exposing the tested one-shot adapter through
the operator CLI. It dispatches only a current due `notify` occurrence with a
journaled hold, accepts a literal loopback ntfy origin, and reads the message
from a bounded UTF-8 file. It records intent before sending and permanently
refuses retries after uncertainty. The CLI/dispatch module passes **6 tests**,
including matching receipt replay, duplicate-send refusal and non-loopback
refusal before append. An actual rootless ntfy 2.38.3 run returned a receipt
whose message ID matched the canonical journal after reopen; the review gate
remained pending, with no decision, attempt or effect. The temporary service
and project were removed. This improves the accessible local operator route;
persistent supervision, provider recovery and named-human verification remain
open, so Stage 4 does not pass.

**Stage 4 persistent advisory timeout catch-up (2026-12-02).** Added the
bounded `outcomes advisory-timeout-scan` command and an optional persistent
systemd user timer. On restart it scans mapped overdue `notify` occurrences
and records durable `hold` reevaluations in the canonical journal; it never
sends, retries delivery, starts work or resolves gates. Reopening and rescanning
does not duplicate holds, and a bounded scan can continue on the next timer
activation. The focused calendar/CLI/systemd suite passes **63 tests**;
generated CLI docs, scoped Ruff, `git diff --check` and `systemd-analyze verify`
pass. The unit template is not installed on a host. Named-human delivery,
calendar-provider reschedule recovery, live service supervision and full
unattended-activity reconstruction remain open; Stage 4 does not pass.

**Stage 2 manual read-projection parity (2026-12-02).** The no-state manual
adapter now exposes bounded return-to-work summaries and paged,
replay-validated forecasts from the same `OutcomeStore`. A regression checks
both projections and proves reads do not append to the journal. All **11
manual-adapter tests** pass. This closes only those two read surfaces; broader
mutation/error parity and authenticated actor identity remain open.

**Stage 2 MCP read-error parity (2026-12-02).** MCP list, show and events
responses now include stable `code` fields for invalid requests and missing
intents, consistent with the CLI and manual/store errors. Cross-surface tests
verify the codes and confirm rejected reads do not append journal events.
`tests/test_outcomes_error_parity.py` passes **11 tests**. Mutation and full
lifecycle parity remain open.

**Stage 4 return-to-work event reconstruction (2026-12-02).** The bounded
timeline now renders schedule/reschedule, reevaluation, execution start/result,
cancellation, notification intent and sent/uncertain/refused-retry milestones
with stable journal references. Notification bodies and message content are
not projected. A journal-backed projection regression covers the local
notification lifecycle; `tests/test_outcomes_return_summary.py` and
`tests/test_outcomes_calendar_notification_dispatch.py` pass **10 tests**.
This improves reconstruction but does not establish a named-human route,
provider reschedule recovery or comprehensive unattended activity; Stage 4
remains open.

**Stage 4 pinned local approver route (2026-12-02).** Consultation workflow
nodes may pin `consultation_approvers` as a bounded list of
`local-tty-uid:<uid>` principals. A response policy's optional
`allowed_respondents` must match that graph-pinned list; the CLI checks its
current account before presenting the exact TTY confirmation, and replay
revalidates both bindings. Tests prove a different UID cannot append a response
and that the policy file cannot appoint its own author. The focused
consultation/CLI/workflow suites pass **60 tests**; scoped Ruff passes. This
supports a locally named account, not organization identity
or notification delivery to a person. Provider reschedule recovery, installed
supervision and complete unattended reconstruction remain open.

**Stage 2 deterministic validation parity (2026-12-02).** Fixed Python-effect
validation now runs through a shared integration service from both MCP and
`ManualOutcomesAdapter`. It requires the applied or reconciled-applied effect
receipt in the canonical journal, enforces current-revision checks, namespaces
the idempotency key by actor/effect, reuses the original observation time on
retry, and records only validator-generated evidence. MCP no longer has a
separate implementation. Manual/MCP focused tests pass **29 tests**; scoped
Ruff and `git diff --check` pass. This closes one fixed-validator parity gap;
broader manual lifecycle parity and authenticated identity/policy remain open.

**Stage 2 revocation-scope error parity (2026-12-02).** A cross-surface
regression supplies a valid project-B revocation receipt against queued work
pinned to project A. Store, manual, CLI and MCP all return `outcomes.stale`,
and the journal cursor, work state and interruption records remain unchanged.
The error-parity suite passes **12 tests** with scoped Ruff clean. This confirms
one existing authorization boundary; broad mutation/error parity and
organization identity/policy remain open.

**Stage 2 evidence provenance boundary (2026-12-02).** Manual evidence writes
now fail closed because caller-supplied actor labels and refs do not
authenticate provenance. CLI evidence recording requires an interactive
terminal and an exact confirmation phrase containing a SHA-256 digest of the
complete claim; it displays the claimed source, method, revision, refs and
detail, then records the acting local OS UID for traceability. A non-TTY CLI
call appends nothing; a confirmed TTY call is tested. Manual adapter tests
confirm that caller assertions append nothing and cannot satisfy a successful
attempt. The low-level `OutcomeStore.record_evidence` remains an internal
trusted-writer primitive, not an authentication boundary. MCP accepts only
fixed-validator evidence. Focused manual/CLI evidence suites pass **38 tests**;
organization identity and independent provenance verification remain open.

**Full verification after Stage 2/5 provenance and cancellation fences (2026-12-02).**
With `OZAGIA_SSH_WORKER_TARGET=matt@192.168.40.19`,
`.venv/bin/python -m pytest -q` passed **8,052 tests, 31 skipped, with 8
multiprocessing fork deprecation warnings in 821.26s** on Python 3.14.8. This
run includes the TTY-confirmed CLI evidence boundary, manual and MCP refusal of
unauthenticated free-form claims, and the reachable-worker cancellation fence
for constrained `replace_json` effects. The combined Stage 2/5 focused
regression selection passed **84 tests** before the full run. Generated CLI
reference docs are current (47 pages). This is the latest full-suite result;
the remaining human-review, real-case measurement, external-service recovery,
production cancellation routing, cloud-provider and authenticated-cohort
gates remain open.

**Full verification after journaled in-flight cancellation (2026-12-02).**
With `OZAGIA_SSH_WORKER_TARGET=matt@192.168.40.19`,
`.venv/bin/python -m pytest -q` passed **8,065 tests, 31 skipped, with 6
multiprocessing fork deprecation warnings in 832.19s** on Python 3.14.8. This
run includes the cancellation-request replay API, process-independent journal
polling, CLI/manual/MCP surfaces, adapter finalization after no-write/applied
receipts, and both actual-host race orderings through `run_once`. Scoped Ruff,
`git diff --check`, and generated CLI reference checks pass (47 pages). Stage 5
network-partition recovery remains open, as do the Stage 1B operator review
and empirical, provider and persistent-service gates in later stages.

**Stage 5 cancellation handoff fence and partition fault injection (2026-12-02).**
Portable worker replacement and resume admission now refuse an attempt with a
pending journaled cancellation, including the interval after a terminal effect
receipt but before cancellation finalization. A fake-SSH test drops the
coordinator response before or after the remote write, confirms the request
and effect remain pending during unreachability, reopens the journal, then
recovers from the surviving remote receipt without repeating the write.
The SSH adapter, portable checkpoint and interruption suites pass **48 tests,
3 skipped**; scoped Ruff passes. Recovery assumes the target and receipt state
eventually become reachable. Permanent loss leaves cancellation/effect
unresolved by design; Stage 5 remains open.

**Prior full verification snapshot before later local Stage 2/4/5/6 increments (2026-12-02; superseded).**
With `OZAGIA_SSH_WORKER_TARGET=matt@192.168.40.19`,
`.venv/bin/python -m pytest -q` passed **8,074 tests, 31 skipped, with 8
multiprocessing fork deprecation warnings in 816.13s** on Python 3.14.8. The
run includes manual return-to-work/forecast reads, advisory timeout catch-up,
cancellation handoff/partition fault injection, and Podman drain/release
crash-window recovery. The focused cross-stage selection passed **133 tests,
4 skipped**; scoped Ruff, generated CLI docs (47 pages), and `git diff --check`
pass. At that point the Stage 1B review was still pending. Its later approval
and application are recorded in the subsequent Stage 1B addendum; real-case
measurement, named-human/provider, permanent remote-loss, cloud-cost and
authenticated-publication gates remain open.

**Stage 6 local Podman crash-window recovery (2026-12-02).** The disposable
provider resumes drain when the canonical zero-work fence exists but the
provider stop/receipt was interrupted, including a stop applied with its
response lost. Release likewise completes the logical capacity-slot release
when provider absence is already journaled. Fault-injection coverage passes
in `tests/test_outcomes_podman_local.py` (**5 passed**, 1 opt-in actual-provider
test skipped); scoped Ruff and `git diff --check` pass. No cloud endpoint was
called. The provider-backed cloud receipt and measured credit/billed usage
remain open, so Stage 6 does not pass.

**Target-enabled full verification (2026-12-02).** With
`OZAGIA_SSH_WORKER_TARGET=matt@192.168.40.19`, `.venv/bin/python -m pytest
-q` passed **8,117 tests, 31 skipped, and 8 multiprocessing fork warnings in
821.99s** on Python 3.14.8. Repository Ruff, generated CLI docs (47 pages),
and `git diff --check` pass. This clean run supersedes the prior intermittent
actual-host SSH failures. The approved Stage 1B application is recorded below;
empirical, provider, permanent remote-loss, cloud-cost and authenticated
publication gates remain open.

**Stage 4 due-occurrence local notification route (2026-12-02).** The new
`outcomes calendar-notify-due-local` command checks a current `notify`
occurrence, records/reuses its canonical `hold` reevaluation, then sends one
loopback ntfy notice with a durable intent and receipt. A random-topic local
HTTP regression reopens the journal and verifies the review gate remains
pending, work remains queued, and no attempt, effect or decision is created;
retry is refused without a second send. The dispatch/return-summary selection
passes **11 tests**, with scoped Ruff, generated docs (47 pages), and
`git diff --check` clean. This is one-shot local dispatch, not an installed
supervisor, verified named-human route, or provider reschedule recovery; Stage
4 remains open.

**Stage 4 bounded ICS notification supervisor (2026-12-02).**
`calendar-notify-supervise-local` now imports one hardened local ICS snapshot,
scans a bounded page from the canonical journal, and dispatches only events
with explicit occurrence-to-work/topic/title/message routes through the
loopback-only ntfy adapter. Each schedule revision has its own durable
notification identity. Restarted scans report `already_handled` for confirmed
sends and `uncertain` for intents without a confirmed receipt; neither is
resent. A reschedule creates one new revision-bound notice. Future occurrences
are not held or sent, unmapped occurrences are reported without delivery, and
the service never starts work or resolves a gate. Replay now validates a
historical notification against schedule state at its journal sequence, so a
later reschedule does not invalidate the earlier receipt. The supervisor,
notification, ICS and CLI focused group passes **127 tests**; generated CLI
docs (47 pages), Ruff and diff checks pass. This proves bounded local restart
and reschedule behavior, not installed supervision, a live calendar-provider
connection, or verified human response; Stage 4 remains open.

The periodic command now excludes journaled notification intents, conflicting
reevaluations, and unmapped occurrences from the pending page. It reports
handled and unmapped counts separately, so repeated timer activations advance
through routed items without a second cursor store; adding a route later makes
an unmapped item eligible. Regressions cover multi-page progress, uncertain
non-retry, and unmapped/conflicting rows before a routed item. The focused
notification/ICS group passes **36 tests**. An optional user systemd oneshot
and persistent five-minute timer template is provided with explicit routing,
read-only route files, requested loopback-only network filters, and a bounded
activation; `systemd-analyze verify` passes. User systemd may warn that those
IP filters cannot be enforced without root; the notifier's fixed loopback
origin is then the active destination guard, not an OS firewall.

**Stage 6 actual Podman create-receipt loss recovery (2026-12-02).** The
opt-in rootless Podman lifecycle test now injects a crash after create/start
but before the canonical create receipt. A fresh adapter adopts the same
labeled container, records one receipt and capacity claim, and requires a new
zero-work observation before drain. The actual local Podman selection passes
**6 tests** using a cached immutable image with no pull or network; Ruff and
diff checks pass, and cleanup confirms no disposable provider container
remains. This is local provider-conformance evidence only; cloud receipts,
cost and shared-pool return remain open.

**Stage 2 durable attempt-queue surface parity (2026-12-02).** The existing
`OutcomeStore.queue_attempt` assignment operation is now exposed through the
manual adapter, CLI (`attempt queue`) and MCP (`outcomes_attempt_queue`). Each
surface preserves worker/assignment/baseline and lease metadata in the
canonical attempt. A dependency-blocked claim returns the same
`outcomes.invalid_state` result across store/manual/CLI/MCP and appends no
attempt. The focused graph/MCP/CLI/queue group passes **93 tests** and scoped
Ruff passes. A selected-worktree OpenCode MCP test also runs the queued attempt
through start and a terminal failed finish, then reopens the journal and
verifies assignment metadata and attempt history (**3 focused tests**). This
proves bounded harness lifecycle wiring without a model call; broad mutation
parity, authenticated principal assignment and full lifecycle harness coverage
remain open.

**Stage 2 attempt-queue revision fence (2026-12-02).** Queueing now accepts an
optional `expected_revision_hash`, checked inside the canonical journal
transaction before the attempt append. The precondition participates in the
idempotency request fingerprint and is carried through manual, CLI
(`--revision-hash`) and MCP surfaces. Cross-surface regressions confirm an
out-of-date caller receives `outcomes.stale` and leaves the journal unchanged.
This extends the existing revision fences to assignment creation; callers that
omit the precondition retain the prior behavior. It does not establish an
authenticated assignment authority or complete Stage 2 parity.

**Stage 1B approved primary-worktree application (2026-12-02).** The user
approved the exact proposed `docs/ops.md` change after reviewing it. The
primary checkout's canonical `<state>/outcomes/` journal records the same
action digest `53101e2b…ef560` under a required revision-bound
`stage1b-operator-review` gate and approved decision. `effect-local` applied
the exact bytes through `edit/txn.py` with the expected base hash, atomic write
and state-directory backup. Current CLI-help/content checks were recorded as
current-revision evidence; the attempt succeeded and the outcome is satisfied.
The primary intent is `stage1b-primary-docs-ops-20261202`; all decision,
effect, evidence and outcome refs are in that journal. The earlier pilot
journal remains an immutable record of its isolated checkout, whose own gate
was pending at capture time. This closes the local Stage 1B operator-review
and application gate, not the productivity-characterization work.

**Stage 5 one-shot inference fallback (2026-12-02).** The canonical journal
now has replay-validated authorization, request-start and receipt records.
Authorization binds an exact approved gate to a current attempt/revision, a
definitively failed predecessor on the same work, an active hard local token
reservation and current project read scope where applicable. The local runner
is pinned to `qwen3.8-27b` at `127.0.0.1:18020`, requires `live=True` plus
`OZAGIA_EVAL_LIVE=1`, reads the private HyperQwen API key before request-start,
and makes one tool-free request under a total deadline. It stores output as a
content-addressed proposal under `<state>/outcomes/`; the receipt cannot create
validation evidence or finish the attempt. An interrupted, malformed, refused
or otherwise ambiguous response records `uncertain`, leaves the reservation
unsettled and refuses retry. Fake-server tests cover authentication, live
opt-in refusal, exact gate/budget binding, one-request replay,
proposal/evidence separation, disconnect, slow-trickle deadline,
crash-before-dispatch/reopen, revoked-scope refusal, and competing dispatchers
admitting one network call. The focused record/runner/quota/outcomes group
passes **99 tests** in the recorded combined group; the subsequent envelope
regression brings the inference runner suite to **11 passing tests**. Ruff and
`git diff --check` are clean. A bounded actual HyperQwen runner smoke now
returned a complete HTTP 200 receipt, 90 tokens and a 6-byte proposal under a
temporary journal, with zero evidence/effects and an unsettled reservation;
the sanitized record is in
[`intent_to_outcomes_stage5_hyperqwen_runner_smoke_2026-12-02.md`](../results/intent_to_outcomes_stage5_hyperqwen_runner_smoke_2026-12-02.md).
An actual-host SSH fault-injection test now
simulates lost response, reconciliation, assignment replacement and replay of
the prepared old request; the exact applied digest is safely tombstoned. This
does not provide a general worker-side stale-generation fence: the worker
returns the old receipt and has no authoritative lease high-water mark. Stage
5 remains open for that fencing/handoff protocol, arbitrary partition
reconciliation and managed-pool Home continuity at this 2026-12-02 evidence
snapshot. The 2026-12-03 addendum below supersedes the stale-generation-fence
claim for the constrained single-host replacement path.

**Repository-wide verification (2026-12-02).** After the Stage 5 inference
response-boundary fix, actual-host SSH recovery regression, Stage 1B status
reconciliation and roadmap update, the target-enabled full suite passed
**8,121 tests, 31 skipped, 8 warnings in 831.63s** on Python 3.14.8 with
`matt@192.168.40.19`. The warnings are multiprocessing `fork()` deprecations.
Repository-wide Ruff, generated CLI references (47 pages) and
`git diff --check` also pass. This validates the landed local implementation; it does
not close the remaining empirical, operational or external-provider exit
criteria in Stages 3–7.

**Repository-wide verification (2026-12-03).** After adding the Stage 7
roster-pinned membership events, estimator gate binding, and stale-roster
replay check, the target-enabled suite passed **8,132 tests, 31 skipped, 8
warnings in 827.87s** on Python 3.14.8 with `matt@192.168.40.19`. The warnings
remain multiprocessing `fork()` deprecations. Ruff, generated CLI references
(47 pages), and `git diff --check` pass. Stage 7 still has no real
organization trust pin, external publication enforcement, or live
download/consumer evidence.

**Stage 5 journaled remote generation fence (2026-12-03).** SSH assignment
replacement now appends the exact fence request to the canonical outcomes
journal before network I/O, requires a matching remote acknowledgement, then
records its receipt before admitting the replacement lease. A lost response
leaves a replayable pending request; retrying the same request can recover the
remote acknowledgement, while a different handoff remains blocked. Pending
fences block new attempt dispatch, attempt finish and other intent events until
the handoff completes. The authorized-host regression covers timeout before
fence, remote commit with dropped response, retry/replacement, exact old
receipt replay and refusal of a new stale-generation digest. The focused
portable-checkpoint/SSH adapter/executor suite passes **56 tests** against
`matt@192.168.40.19`; Ruff and `git diff --check` pass. This establishes a
bounded single-host fence/recovery path using the sole canonical workflow
journal, not general arbitrary-partition recovery, a distributed worker pool,
or managed-pool Home continuity. Stage 5 remains open.

**Repository-wide verification after the Stage 5 fence (2026-12-03).** With
`OZAGIA_SSH_WORKER_TARGET=matt@192.168.40.19`, `.venv/bin/python -m pytest -q`
passed **8,132 tests, 31 skipped, and 6 multiprocessing fork warnings in
837.19s** on Python 3.14.8. Repository Ruff, generated CLI references (47
pages) and `git diff --check` also pass. Stages 3–7 remain open against their
real-world evidence, operational recovery and external integration criteria;
this verification does not convert local fixtures into provider or human
evidence.


**Stage 5 Home activity criterion reconciliation (2026-12-03).** The existing
`test_home_list_tracks_assignment_replacement_after_reopen` covers the named
criterion: it creates a journaled `JournalCapacityPool`, assigns work, replaces
the worker from a portable checkpoint, reopens the canonical store, verifies
the pool slot remains active with the same work count, and checks that the
accessible `outcomes list` renders the replacement assignment and lease. The
two-process graph-peer regression separately verifies local graph execution
without model calls. Together these tests satisfy the plan's managed-local-pool
Home activity check; this does not establish distributed multi-host continuity.
The opt-in actual Podman provider regression now composes real local
provision/recovery, work assignment, portable replacement, journal reopen,
pool projection and accessible Home rendering in one test, as detailed in the
Stage 5 adapter register above.

**Repository-wide verification after December 3 local increments.** With
`OZAGIA_SSH_WORKER_TARGET=matt@192.168.40.19`, `.venv/bin/python -m pytest -q`
passed **8,166 tests, 31 skipped, and 8 multiprocessing fork warnings in
833.32s** on Python 3.14.8. Stage 2 local/offline exit remains passed. The
Stage 5 assignment/Home activity criterion and controlled-partition fence
path are covered; Stage 5 stated exit passed for the documented scope. Stages
3, 4, 6 and 7 remain open against their
remaining real-task, service/provider, distributed-pool, spend and trust-key
exit criteria; this suite does not turn local fixtures into external evidence.

**Stage 6 Podman recovery-boundary validation (2026-12-03).** The disposable
provider previously checked image digest and ownership labels on an existing
named container, but did not revalidate its sandbox configuration before
adopting it after a lost response or restart. Recovery now requires the
inspected container to retain no network, read-only root, all capabilities
dropped, no-new-privileges, the fixed CPU/memory/PID limits, no bind mounts or
devices, the non-root UID, and the exact no-op command. A container with the
right name/labels but an altered network mode is rejected before use. A
follow-on adoption audit also projects `Privileged`, `CapAdd`, device requests,
host port bindings, publish-all-ports, and network port mappings from inspect;
recovery rejects privileged mode, added capabilities, device requests, and
published ports. Parameterized regressions cover each of these unsafe states.
The focused provider-fixture and Podman tests pass **17 tests, 1 skipped**;
Ruff and `git diff --check` pass. No container/image was created or changed
for this increment. This strengthens local crash-recovery identity, not
cloud-provider ambiguous-create reconciliation or CAP-1 cloud receipts/cost;
Stage 6 remains open.


**Stage 4 provenance-aware staffing estimate slice (2026-12-03).**
`critical_path.what_if_with_staffing` accepts an explicit staff-availability and
booking snapshot, requires nonempty caller-supplied source refs and an
observation window that includes the projection time, and bounds human-task
concurrency by unbooked staff. Reports carry the refs, observation/freshness
window and aggregate counts, while stating that the inputs are not
authenticated. Stale, future-dated and fully booked snapshots fail closed. The
45-test critical-path suite passes. This provides an offline estimate input
contract; it does not ingest calendar bookings, authenticate staff identity or
source records, persist snapshots in the outcomes journal, or establish fresh
real availability. Stage 4 remains open.


**Stage 7 reviewed estimator-input consumer boundary (2026-12-03).**
`build_estimator_inputs` rechecks the signed artifact, current local and
organization policy, membership release, comparison manifest, intent revision,
exact approved gate and artifact expiry each time it is called. It also requires
the exact prepared local cohort used for the reviewed comparison. The result
contains paired local/pooled buckets and a conservative envelope, with no
member or run identifiers, weighted/causal estimate, or routing decision. The
focused telemetry-baseline suite passes **11 tests**, including reopen
determinism, changed-local-cohort refusal and TTL expiry. This is an offline
consumer boundary, not a user-facing estimator/router or live integration.
Trusted organization key provisioning, publisher enforcement, network fetch,
and cross-journal differencing controls remain open; Stage 7 does not pass.


**Stage 4 local identity and intake policy (2026-12-03).** The strict owned
`[outcomes]` project section now independently configures an optional local
TTY UID allowlist and narrower calendar byte/event and notification title/body
byte limits. Defaults preserve the previous local TTY response behavior and
the adapter ceilings (1 MiB, 500 events, 256 title bytes, 4096 body bytes).
Policy parsing and validation occur before `OutcomeStore` initialization for
calendar import/notification, consultation response, and cached-notice
reconciliation. The configured UID list intersects any per-consultation
allowlist and is checked before cached-notice lookup; message/route bounds are
checked before journaled notification intent or source import. Limits cannot
exceed the existing safety maxima. Focused policy/calendar/notification/CLI
tests pass **82 tests**; scoped Ruff passes. This configures local account
allowlisting only; it does not establish organization identity, authenticate
calendar provenance, or enable provider connections. Stage 4 remains open.


**Repository-wide verification (2026-12-03).** With
`OZAGIA_SSH_WORKER_TARGET=matt@192.168.40.19`, `.venv/bin/python -m pytest -q`
passed **8,188 tests, 31 skipped, and 8 multiprocessing fork warnings in
827.06s** on Python 3.14.8. This run includes Stage 4's strict local identity
and independently configurable intake policy, Stage 6's expanded unsafe
container adoption refusals, Stage 7's approved estimator-input boundary, and
the HTTP serve readiness test fix. The focused Stage 4, Stage 6 and Stage 7
groups passed 82, 17 (1 skipped) and 11 tests respectively; the two HTTP
readiness cases pass. Ruff, generated CLI documentation (47 pages), and
`git diff --check` pass. Stage 2 local/offline and Stage 5's managed-local-pool
Home criterion remains passed. Stages 3, 4, 6 and 7 remain open for their
remaining empirical, live-service, human, cloud-spend and organization-trust
exit criteria. General multi-host coordination remains a Stage 5 follow-on.


**Stage 5 exit status reconciliation (2026-12-03).** The older dated notes
above that say Stage 5 remains open predate the current remote-generation
fence, controlled-partition recovery, managed local Podman/Home integration,
and adapter register. The stated Stage 5 exit is now passed for the constrained
scope described above. Arbitrary providers, persistent loss of remote receipts
and generalized multi-host coordination remain follow-on limitations.


**Final target-enabled repository verification (2026-12-03).** With
`OZAGIA_SSH_WORKER_TARGET=matt@192.168.40.19`, `.venv/bin/python -m pytest -q`
passed **8,191 tests, 31 skipped, and 6 multiprocessing fork warnings in
825.82s** on Python 3.14.8. This includes the Podman 4.9 normalized-capability
check, local policy wiring and Stage 7 estimator-input boundary. The opt-in
actual Podman lifecycle/Home integration separately passes 1/1 with the cached
image and cleanup confirmed. Stage 2 local/offline and Stage 5 stated exits are
passed. Stages 3, 4, 6 and 7 remain open for real held-out observations, live
calendar/service/human evidence, cloud-provider receipts/cost, and trusted
organization publication/fetch. Ruff, generated CLI documentation (47 pages),
and `git diff --check` pass.


**Stage 7 local telemetry review and estimator CLI (2026-12-03).** Two offline
commands now expose the reviewed local path: `telemetry-baseline-review`
loads explicit local config, signed aggregate, observations and signed
membership bundle, compares cohorts, records or reuses a verified local
membership release, and requests the exact required human gate;
`telemetry-estimator-inputs` revalidates those inputs and emits paired
conservative buckets only after the exact gate is approved. Neither command
makes network requests. Generated-key end-to-end tests cover pending then
approved gate state, absence of principal IDs from command output, no journal
mutation on a mismatched cohort, and refusal of changed observations, config
or artifact. Strict input tests cover symlinks, FIFOs without blocking,
duplicate keys and excessive nesting. The focused CLI/config/baseline/
membership/queue suites pass **39 tests** with scoped Ruff clean. Approval
remains an interactive exact local decision; no trusted organization key
provisioning, publisher enforcement, external fetch or cross-journal
differencing control is established, so Stage 7 remains open. The generated-key
integration also found and fixed a decision-record issue: exact gate evidence
references are now passed through to the approved decision record.


**Target-enabled repository verification after Stage 7 CLI (2026-12-03).** With `OZAGIA_SSH_WORKER_TARGET=matt@192.168.40.19`, `.venv/bin/python -m pytest -q` passed **8,196 tests, 31 skipped, and 8 warnings in 850.03s** on Python 3.14.8. This includes the generated-key Stage 7 local telemetry review → exact gate approval → estimator-input flow. Full-repository Ruff, generated docs (47 pages), and `git diff --check` pass. Stage 2 local/offline and Stage 5 stated exits are passed; Stages 3, 4, 6 and 7 remain open for real held-out observations, live calendar/service/human evidence, cloud-provider receipts/cost, and trusted organization publication/fetch.


## Open exit evidence register (2026-12-04)

The local implementation work is ready for these evidence gates. Do not infer
them from synthetic fixtures or generated signing keys:

| Stage | Next work that can start when the input exists | Required evidence to close the exit | Missing input / current boundary |
| --- | --- | --- | --- |
| **3** | Select at least two completed tasks whose acceptance criteria fit the resume-from-canonical-state expertise candidate; eligible sources may include reviewed repository work, non-coding science/engineering tasks with independent acceptance criteria, and multi-step textbook or authoritative website exercises with stable references and answer keys/rubrics. Preregister with independent reviewers and run isolated baseline/with-expertise arms. | Independently reviewed expected outcomes and case provenance; matched baseline/with-expertise results on held-out real cases; exact expertise reuse/pin/revocation trace; direct attention and correction measures where observed; justified forecast follow-up; real quota/meter evidence. Unknown cost remains unknown. | Pytest #15284 and NumPy #32401 are separate issue/PR instrumentation cases, each run without resume expertise; both candidate patches fail accepted regression checks. The NumPy HyperQwen run fixes the issue reproduction and its own test but fails both accepted PR tests; the accepted merge passes those tests. NumPy's prompt and base are frozen and the run/evidence are in the canonical journal. The two OpenStax physics runs score 4/4 and 5/5 with independent model-agent review, but their self-contained prompts do not test genuine resumption; neither has human review or operator-attention measurement. Two MIT OCW phase-split candidates passed independent Sol model-agent review with corrected rubrics. On 2026-12-03, two common Phase 1 source intents and four Phase 2 arm intents (baseline and expertise for each case) were preregistered in the primary canonical journal. Prompt hashes and randomized condition order are frozen; the identical v2 definitions remain inactive historical records, while v3 definitions are registered and active on the current expertise-arm revisions. The original Phase 1 arm work was explicitly staled before dispatch. Both Phase 1 outputs now have passing digest-bound independent-agent reviews in the canonical journal (`or-00000077-f5659072eec4`, `or-00000078-b65bb5854ab7`); this is agent review, not human sign-off. The v2 treatment was independently found unfit for these tools-off tasks. The redesigned v3 procedure is now frozen, independently reviewed, registered on revised current intents, and activated on both expertise arms by agent `stage3_treatment` (activation events `or-00000103-0766188bc7dd` and `or-00000104-f022ef77f803`). The previous v2 Phase 2 work items are stale; the v3 expertise and angular baseline works are completed, the cart baseline is failed, and the cart expertise work remains queued. The first guarded preflight stopped before attempt creation because HyperQwen had only 20.36/23.56 GiB free against its documented 21.91-GiB startup requirement. After temporarily stopping the two authorized GPU services, direct preflight passed. Pair A expertise and baseline succeeded; pair B baseline exhausted the 8,192-token output cap without final text, so pair B expertise was not dispatched. A separate one-case exploratory review later found both Pair A responses pass the frozen 0–4 s requested-interval criteria; the general all-time distance branch is absent but outside that rubric. No saved-state use or expertise effect is established, and no matched two-case result exists. See the [exploratory score JSON](../results/intent_to_outcomes_stage3_pair_a_exploratory_score_2026-12-04.json). Preflight, failed-session, and partial-status evidence are `or-00000105-ba1cd10b3cba`, `or-00000120-2212484849b1`, and `or-00000122-cd73fce2a99f`. See the [partial v3 run](../results/intent_to_outcomes_stage3_v3_partial_run_2026-12-04.md) and [frozen v3 preregistration](../results/intent_to_outcomes_stage3_paired_preregistration_v3_2026-12-03.md). The initial angular source call failed at its 4,096-token cap, followed by a successful retry. The preregistration is [here](../results/intent_to_outcomes_stage3_paired_preregistration_2026-12-03.md). The local GPU energy sample is not a cost meter. Historical v3/v5/v6 statements above are superseded for current paired outcomes by the completed v7 study: two matched pairs scored 3/3 in both arms; local usage tokens and elapsed time are measured; a score-event forecast replays but is explicitly insufficient at four observations. Monetary cost/provider allowance readings and empirical quota calibration remain unavailable, and no operator-attention/correction observation was collected. See the v7 study report (untracked reference: `../results/intent_to_outcomes_stage3_v7_qwen4_study_2026-12-06/README.md`). |
| **4** | Select a live event/calendar source and a named approver route. Extend the verified timer-stop catch-up through actual user-manager restart/host restart where feasible, using the same canonical journal. | Provider-backed reschedule and correct reevaluation; no duplicate effects; service recovery across downtime; required gates remain held; configured identity/intake limits; provenance/freshness-linked staffing estimate; recorded response from the named approver. | Local ICS `SEQUENCE:1→2` reschedule now passes through an actual user-manager `Persistent=true` timer catch-up; replay produces no stale notification, attempt, effect or decision. The public Global School Calendar VIC subscription feed is selected and 42 events were fetched over bounded HTTPS and imported idempotently into an isolated canonical journal both through the source adapter and the `calendar-notify-supervise-local --ics-url` CLI. The CLI smoke used empty routes, so it caused no notifications or workflow effects. Its publisher documents stable UIDs and higher `SEQUENCE` values for corrected dates. A separate PostgreSQL community event feed showed a real PGDay Boston date change (2027-04-12 to 2027-04-10) in the curator’s dated posts and the current live ICS, but that ICS omitted `SEQUENCE`; a bounded same-UID import correctly failed closed rather than accepting an unordered revision. A source-history-normalized replay then assigned event-local `SEQUENCE:0→1` from the dated posts and imported revision 2 with zero attempts, effects or decisions. This is replay evidence, not raw provider-version conformance or live provider-triggered reevaluation. The VIC feed re-poll remained unchanged (42 events with `SEQUENCE:20260921`). Manager/host recovery from a feed change, named approver response and provenance-linked real staffing estimate remain open. The feed content is subscription-licensed and is not retained. See the [VIC feed run](../results/intent_to_outcomes_stage4_live_public_feed_2026-12-03.md) and [provider correction audit](../results/intent_to_outcomes_stage4_provider_correction_2026-12-03.md). User-manager IP filters may not be enforced in unprivileged runs; see the Stage 4 runtime results. |
| **6** | Name a credit-covered cloud provider/service and an explicit hard spend ceiling before provisioning. Then exercise ambiguous-create recovery, shared-pool return with enrolled-host preservation, and teardown. | Provider receipts for create/reconciliation/return/release; reservation safety through ambiguity; measured credits or billed cost plus startup/idle time; confirmed teardown under the declared cap. | User specified OpenCode Go with DeepSeek V4.1 and a $10 limit for model-provider work. This is a model-run ceiling, not the Docker/cloud capacity service or its lifecycle. Rootless Podman proves local lifecycle only. A read-only audit found a documented AWS/Kiro Identity Center identity in `ap-southeast-2`, but no capacity project, covered credit grant, billing/receipt integration or approved cloud spend ceiling. Credential contents were not opened. No cloud call or spend has occurred. See the [provider readiness audit](../results/intent_to_outcomes_stage6_provider_readiness_audit_2026-12-03.md). |
| **7** | Obtain the organization-controlled trust key and publisher/disclosure policy. Exercise publication, opt-out/queue clearing and independently scoped cross-journal release controls before any estimator/routing use. | Authenticated cohort publication meeting disclosure rules; enforced opt-out and retention; trusted key provisioning/rotation/revocation; aggregate comparison and reviewed estimator use; cross-journal differencing limits; historical expertise pins remain intact. | The user identified Matthew Parslow (`matt@ozmalabs.com`) as the organization contact and will provide more details later. Current trust keys remain caller-supplied fixture pins. Local membership records retain opaque pseudonymous principal IDs for replay but exclude them from aggregate outputs. The organization-controlled key, publisher, disclosure/retention/opt-out policy, external fetch and cross-journal coordinator are not yet available. |

**Stage 4 provider revision search (2026-12-04).** A read-only search of
public ICS feeds and issue/PR history found no accessible event-level
higher-`SEQUENCE` reschedule whose old and corrected event instances can both
be verified. Cal.com issue #22779 describes a repeated-reschedule sequence
bug, but does not provide a public feed or an event's before/after revisions.
The PGDay Boston event remains the strongest event-level correction evidence;
its current ICS lacks `SEQUENCE` and `LAST-MODIFIED`, so its history-normalized
replay is not raw feed conformance. RFC 5546 confirms the ordered-revision
rule but cannot substitute for provider behavior. A fresh focused search also
checked public ICS examples and MakeICS source history; it found no provider-
published old/new event pair with verifiable ordered revision metadata. Stage
4 remains open; see the [search record](../results/intent_to_outcomes_stage4_revision_feed_search_2026-12-04.md)
and [follow-up search](../results/intent_to_outcomes_stage4_revision_feed_search2_2026-12-04.md).

**Stage 7 telemetry-sharing policy proposal (2026-12-04).** A working,
organization-review proposal recommends keeping network uploads and aggregate
downloads disabled pending an approved publisher/coordinator, participation
terms, retention policy and release mechanism. It separates local canonical
records from minimized opt-in aggregates, requires a global release ledger,
and proposes formal privacy accounting before cross-organization use. It
offers provisional queue and aggregate-input retention periods for owner
review; neither is accepted policy. No network path or publisher was enabled,
and this proposal does not satisfy Stage 7. See the [policy proposal](../results/intent_to_outcomes_stage7_privacy_policy_proposal_2026-12-04.md).

**Stage 3 v4 study-design proposal (2026-12-04).** The non-retryable v3 study
is preserved. The revised proposal replaces the already-run angular/elevator
tasks and withdraws OpenStax tasks whose current notice raises an AI-ingestion
permission question. It specifies candidate Phase 1/Phase 2 prompts and
worker-input composition for two fresh MIT OCW 8.01SC Fall 2016 Problem Set 1
cases, Phase 1-only acceptance and rubric schemas, hidden Phase 2 scoring
artifacts, neutral score packets, and a separate condition key. Phase 2
prompts are designed to be underdetermined without the accepted continuation.
The proposal also sets a balanced randomized condition order, terminal versus
skipped-successor rules, and an upper bound of four Phase 2 attempts (12,288
completion tokens and 1,800 requested model-time seconds across all six
possible Phase 1/2 calls). These are proposed caps, not execution evidence.
The local search found no corresponding study artifacts or primary-journal
work. MIT OCW terms discuss AI model training/development and general reuse;
inference-only evaluation is an interpretation of those general terms, not
explicitly named permission. No external permission request, model call, or
journal write has occurred. The first Sol review rejected the earlier draft
before approval. `resumption.py` now routes frozen controller settings through
a versioned spec; v3 remains the only registered/default protocol, its return
card digests are preserved, and selecting unconfigured v4 fails before I/O.
Eight focused controller tests pass, including a nondefault-temperature
forwarding check; full Ruff and `git diff --check` pass. An independent Sol
code review approves the v3 scaffold after that temperature-forwarding fix.
This scaffold does not yet configure or run v4. The first exact artifact
package received a revise verdict before preregistration; its immutable review
is tied to manifest SHA `cb966b263b81421e5ad804814db1e86286de3fbf5a1d1007767cb5ed10ef2adf`.
A 26-file revision 2 package with manifest SHA
`9a4470e43efe75ccb1fb65e4ed4ddde5f3769c2e93fcb89c8074c96773011646` removed
the worker-visible continuation digest, excluded symbolic Phase 1 stop
solutions, defined unmodified byte assembly and post-Phase-1 runtime binding,
and supported zero/one/two blinded answers. Its hash-bound Sol review found the
design ready for controller implementation but required stronger review and
outcome validation, a neutral source-revision card plus controller binding,
an exact request-envelope hash definition, a corrected Case B counterexample,
and aligned scoring/label timing. Revision 3's 28-file package had manifest SHA
`6893105ef05880900ac78c84cb3e97c1462292e2c7afdb6721df487f9eb89590`; it
addresses those findings with complete criterion-set checks, stricter outcome
semantics, `source_revision=current`, canonical envelope serialization,
corrected underdetermination evidence, a whole-study terminal scoring gate and
uppercase randomization domains. Independent Sol review approves this exact
manifest for controller design and implementation. It verifies all 28
manifest entries, seven schemas, bindings and edge-case rules. It does not
approve package freeze, preregistration, dispatch or model calls. The
implementation uses the canonical revision digest directly for
`source_revision_id_sha256`; no second encoding or hash is applied. At this
pre-run checkpoint, no operational registration or model call had occurred.
The v4 controller and
independent review, future
registration with a real seed/order, and operational gates remain. It is not
frozen or dispatch-authorizing; Stage 3 remains open. See the
[v4 controller implementation checklist](../results/intent_to_outcomes_stage3_v4_controller_implementation_checklist_2026-12-04.md),
[v4 proposal](../results/intent_to_outcomes_stage3_v4_protocol_proposal_2026-12-04.md),
[design-level review](../results/intent_to_outcomes_stage3_v4_sol_review_2026-12-04.md),
the first [package-level review](../results/intent_to_outcomes_stage3_v4_package_sol_review_2026-12-04.md),
the hash-bound [revision 2 review](../results/intent_to_outcomes_stage3_v4_package_sol_review_r2_2026-12-04.md),
the [revision 3 package approval](../results/intent_to_outcomes_stage3_v4_package_sol_review_r3_2026-12-04.md),
and the [revision 4 amended package approval](../results/intent_to_outcomes_stage3_v4_package_sol_review_r4_2026-12-04.md).
The r4 review approves the package for controller implementation at manifest
SHA-256 `32e1b9917f466c9ca2649620048162f4fea461a9659c3165e40d3e7b533046fc`;
it does not approve dispatch. The [initial controller audit](../results/intent_to_outcomes_stage3_v4_controller_independent_audit_2026-12-04.md),
[addendum](../results/intent_to_outcomes_stage3_v4_controller_audit_addendum_2026-12-04.md),
and [stable-checkpoint audit](../results/intent_to_outcomes_stage3_v4_stable_checkpoint_audit_2026-12-04.md)
recorded findings against earlier snapshots. The fresh [stable-audit review](../results/intent_to_outcomes_stage3_v4_controller_stable_audit_review_2026-12-04.md)
approves the inspected foundation for CLI dispatch implementation only; it
does not approve live dispatch.

**Stage 3 v4 controller implementation checkpoint (2026-12-04).** The
reviewed-package validator, deterministic randomization and exact request /
byte-binding helpers are implemented without registering v4. The native text
transport preserves exact assistant bytes in memory only for custom-system
requests; persisted logs remain scrubbed, and responses containing the
configured secret fail closed. Phase 1 review validation checks complete,
unique criteria and bindings. The canonical journal has dedicated registration,
atomic skip, packet-release and score events; replay checks full registration
pins, exact controller outcomes, answer/output/attempt refs, neutral labels and
the global six-work terminal embargo. Packet ZIP bytes follow the frozen
manifest/answer/rubric order, timestamp, stored compression and 0644 metadata.
The score API reopens the released answer and rubric and validates criterion
coverage, arithmetic, report pins and mandatory gates under the journal lock.
The held condition key is exported only after every returned answer has a
canonical score. A synthetic offline lifecycle fixture follows the frozen
case-order dependency and covers accepted Phase 1, two successful Phase 2 arms, technical
Phase 1 failure and atomic pair skips, two-answer and zero-answer release,
score commit and delayed key release. The focused `test_eval_resumption.py`
suite passes **32 tests**; scoped Ruff and `py_compile` pass. CLI subcommands
now cover registration preparation/commit, Phase 1 dispatch/review, Phase 2
binding/dispatch, packet release, score commit and condition-key release. Live
dispatch remained unapproved at this pre-run checkpoint pending fresh
independent review and root run confirmation; the guarded v4 run is recorded
in a later entry below.
See the [journal lifecycle checklist](../results/intent_to_outcomes_stage3_v4_journal_lifecycle_checklist_2026-12-04.md)
and [controller implementation checklist](../results/intent_to_outcomes_stage3_v4_controller_implementation_checklist_2026-12-04.md).

**Stage 3 v4 final controller review (2026-12-04).** A fresh independent Sol
review approved one guarded local HyperQwen v4 study run against the exact
source and package hashes recorded in the [final review](../results/intent_to_outcomes_stage3_v4_controller_final_review_2026-12-04.md).
The reviewer independently passed 60 focused controller tests, scoped Ruff,
and `git diff --check`, and verified the local authenticated model-list
preflight for `qwen3.8-27b` at `127.0.0.1:18020`. This approval is limited to
the reviewed local run and the existing user authorization; hosted calls and
cloud effects remain outside it. At this checkpoint no v4 registration or
completion request has been made. Repository-wide pytest remains in progress;
after it passes, the next authorized step is fresh preregistration in the
canonical primary journal, followed by the guarded six-call maximum study and
independent blinded reviews. Stage 3 remains open pending the resulting
registered evidence and all other exit criteria.

The first operational-readiness audit found that offline Phase 2 binding
called the guarded live-driver factory just to read its endpoint, making the
binding command fail before dispatch. The fix reads the configured native base
URL directly, requires an exact match to the registered endpoint, and leaves
the live dispatch gate and local-only preflight intact. A fresh independent
Sol review approved this fix; 60 focused controller tests passed, including a
regression that fails if binding constructs a driver. The reviewed hashes are
`resumption.py` `9c1d8a756aebb43d739a297c875cc75d6bba537801628f0961413d65fa37bfea`
and `test_eval_resumption.py`
`d62f0c07493aa629c005a38ae4838346c091c3e382fdf102f10ac226048156e5`.
Fresh independent Sol task-fit review also passed both v4 expertise cases and
the exact procedure, with no worker dependency on unavailable canonical state;
see the [task-fit review](../results/intent_to_outcomes_stage3_v4_task_fit_review_2026-12-04.md).
The full repository run, started before the endpoint correction, passed
**8,293 tests, skipped 40, and emitted 8 multiprocessing fork deprecation
warnings in 885.16s**. After the correction, the independent focused suite
passed all 60 controller tests. Current full-repository Ruff, generated docs
(47 pages), v4 package validation (29 artifacts), and `git diff --check`
pass. The local run was approved and all pre-registration
review gates passed. **Execution update (2026-12-04):** registration
`or-00000142-db859cce59fa` and the guarded local run are complete in the
canonical `.ozagia/outcomes` journal. CASE_B Phase 1 was rejected under the
frozen rubric because it did not state duration `4T` separately; post-run
audit found the prompt requested plateau velocity and interval only, and the
answer's `[T,5T]` interval implies `4T`. This is a prompt/rubric mismatch, not
evidence that the model failed the physical inference. CASE_A Phase 1 ended
in a terminal empty-text transport failure with no recorded finish reason.
The controller skipped all four Phase 2 works, released no-answer packets,
and released the condition key with zero scores. This is an inconclusive
registered run, not a Stage 3 exit pass.
See the [run report](../results/intent_to_outcomes_stage3_v4_local_run_2026-12-04.md).
The registered run was not retried. A future version should explicitly
request velocity, interval, and duration as separate plateau fields; a larger
token ceiling is only a possible risk reduction because the failure cause is
unknown. Any future run requires a newly reviewed protocol/package revision
and fresh approval.

**Stage 3 OpenCode Go DeepSeek baseline (2026-12-03).** One no-expertise
baseline on NumPy issue #32401 passed both accepted PR regression tests and
the model-reported `numpy/ma` suite (4,425 passed, 2 xfailed). It used an
abbreviated prompt and a checkout made from the accepted merge with only the
production fix reverted; do not treat it as an exact replication of the
frozen pre-fix task. OpenCode reported $0 session cost, while actual Go
allowance consumption remains unknown. The model patch changed one tracked
file and was independently checked by the evaluator. There is still no
matched expertise arm, so Stage 3 remains open. See the
[run artifact](../results/intent_to_outcomes_stage3_numpy_maskedarray_deepseek_go_2026-12-03/README.md).

These are evidence and authority requirements, not open-ended implementation
tasks. Continue local/offline work that does not depend on them; do not mark an
exit passed until the listed evidence is recorded in the plan and its result
artifacts.


**Stage 4 user-manager persistent timer catch-up (2026-12-03).** A temporary
runtime-enabled instance of the checked-in notification service and a
`Persistent=true` timer ran under the actual user systemd manager. A future
local ICS event was imported before its due time; the timer was stopped across
the event and two timer boundaries, then restarted. Systemd immediately
performed the missed activation, the supervisor sent one notice to an
ephemeral rootless ntfy 2.38.3 container bound to `127.0.0.1`, and a reopened
canonical journal showed one `sent` notice, the exact required gate still
pending, and no decision, attempt, or effect. A subsequent service run
reported the item already sent without a duplicate. The once-per-minute test
timer was accelerated from the shipped five-minute interval. Artifacts and
journal are in
[`intent_to_outcomes_stage4_systemd_persistent_catchup_2026-12-03/`](../results/intent_to_outcomes_stage4_systemd_persistent_catchup_2026-12-03/).

The user manager warned that it could not enforce the unit's
`IPAddressDeny/Allow` directives because it was unprivileged. The fixed
loopback endpoint and `LocalNtfyNotifier` validation restricted this run's
destination, but that is not an OS firewall guarantee. Temporary units,
environment, timer stamp, test project and container were cleaned up; the
immutable image remains locally cached. This verifies missed timer activation,
not a user-manager/host restart, provider recovery or a named-human response.
Stage 4 remains open.


**Stage 4 ICS reschedule through persistent timer catch-up (2026-12-03).**
A temporary uniquely named `Persistent=true` timer under the actual user
systemd manager imported one local ICS occurrence at sequence 1. While the
timer was stopped, the sequence 1 due time passed and the same UID was updated
to sequence 2 with a revised future time. Recreating the same named transient
timer exercised persistent catch-up; the service imported revision 2 and a
later activation replayed it. The reopened sole journal projects revision 2 at
the revised future time, keeps the exact required review gate unresolved, and
has zero notifications, attempts, effects or decisions. The service used an
unbound loopback port, so no advisory send was expected. The retained result and
checksummed evidence are in
[`intent_to_outcomes_stage4_reschedule_catchup_2026-12-03/`](../results/intent_to_outcomes_stage4_reschedule_catchup_2026-12-03/).
This proves local timer recovery respects a reschedule and does not act on the
superseded due time. It does not establish provider-backed reschedule delivery,
manager/host restart, or human receipt/response. Stage 4 remains open.


**Stage 7 local same-journal membership overlap guard (2026-12-03).** The
roster-pinned verifier now rejects a second release when any member principal
already contributed to a release for the same organization and period, even
when the later release changes cohort scope. It compares principal IDs and
member signing-key IDs transiently during verification and derives them from
prior attestation references during journal replay; no new identity index or cross-journal
coordinator was added. API and replay regressions cover overlapping members
under a changed scope, while a disjoint-group control confirms separate scopes
can still be released in the same period. Another regression confirms roster
rotation cannot bypass the overlap guard by aliasing a continuing signing key
under a new principal ID. API refusals leave the canonical
journal cursor unchanged. The focused membership suite passes **13 tests**,
scoped Ruff passes, and
`git diff --check` passes. This closes a same-journal differencing gap only;
independent journals can still be combined, and there is still no trusted
organization key, authenticated publication/fetch, or cross-journal privacy
control. Stage 7 remains open.

**Stage 7 offline opt-out control audit (2026-12-03).** The local queue tests
verify that opt-out clears queued payloads, blocks subsequent enqueue until
explicit re-opt-in, and retains only coarse cooldown metadata; organization
policy denial also clears the queue and revokes prior opt-in. These controls
are entirely local and payloads are in memory. There is no upload transport or
remote queue, so this is local opt-out behavior evidence, not an end-to-end
publication opt-out test. Authenticated publication, provider-side deletion,
and cross-journal limits remain open.

**Stage 7 cross-journal boundary audit (2026-12-03).** The same-journal
membership guard rejects overlapping principal/key identities across cohort
scopes during API writes and replay. Independent journals cannot enforce that
uniqueness without a shared authoritative release coordinator. A second local
store would violate the canonical workflow store decision and still could not
coordinate other hosts; an unauthenticated caller-supplied registry is not
authoritative. No safe local implementation closes this boundary. Stage 7
needs an organization-designated coordinator/publisher, trust-key lifecycle,
and disclosure/retention/opt-out policy before cross-journal enforcement and
publication can be implemented. See the [boundary audit](../results/intent_to_outcomes_stage7_cross_journal_boundary_2026-12-03.md).


**Target-enabled verification after the expertise scope fix (2026-12-03).**
The focused expertise and CLI suites pass **24 tests**, full-repository Ruff
passes, and `git diff --check` passes. The target-enabled full suite completed
with **8,195 passed, 31 skipped and one failure in 869.93s** on Python 3.14.8;
the failure was `tests/test_daemon_jobs.py::test_concurrent_waits_on_one_reader`,
outside the expertise changes. Running that test alone passed **1 test**. The
full-suite result is not green and remains recorded as such; prior 8,194-pass
verification is not replaced by this run.


**Final-code target-enabled verification after the expertise key fix (2026-12-03).**
The repeated full run passed **8,196 tests, 31 skipped and 8 multiprocessing
fork warnings in 850.03s** on Python 3.14.8 with worker
`matt@192.168.40.19`. It includes the compact hash-scoped expertise key fix.
The earlier single `test_concurrent_waits_on_one_reader` failure did not recur.
The subsequent focused expertise/CLI suite passed **25 tests** after adding
revocation-isolation coverage. Full Ruff, generated docs check (47 pages),
artifact checksum verification and `git diff --check` pass.

**Stage 3 independent Sol review complete (2026-12-03).** Both MIT OCW
resumption candidates were reviewed against the exact prompts and primary
sources. The corrected oracles cover distance after angular reversal and the
clockwise cart-pendulum convention. The review resolves the printed
characteristic-polynomial discrepancy. The common Phase 1 source intents and four
Phase 2 arm intents are registered in the primary journal. A separate agent
reviewed both captured Phase 1 outputs against the frozen rubrics and recorded
digest-bound decisions `or-00000077-f5659072eec4` and
`or-00000078-b65bb5854ab7`; this records agent review, not human sign-off. A
further agent audit recommends against activating the pinned expertise for
these tools-off math tasks because its procedure depends on canonical state
the workers cannot access. No Phase 2 arm has run; the task-fit treatment and
matched-arm observations remain open. See the
[dated model-agent review](../results/intent_to_outcomes_stage3_mit_ocw_sol_review_2026-12-03.md).


**Stage 4 HTTPS calendar CLI integration verification (2026-12-03).** The
allowlisted public ICS URL source is now available through
`calendar-notify-supervise-local --ics-url`; local file mode remains available.
A live CLI smoke imported 42 VIC feed events into a disposable canonical
journal with empty notification routes and zero attempts, effects or
decisions. The 23-test URL-source, CLI, supervisor and systemd subset passes;
scoped Ruff, generated CLI docs (47 pages), both MIT prompt-manifest checks,
and `git diff --check` pass. A separate public PostgreSQL event feed supplied a real date correction. Its current ICS omitted `SEQUENCE`, so the changed same-UID date was safely rejected by the raw HTTPS adapter. A second disposable replay normalized the curator's dated original/update posts to event-local `SEQUENCE:0→1` and imported revision 2 at the corrected date with no attempts, effects or decisions. This demonstrates source-history-ordered replay, not raw-feed revision conformance or live provider-triggered reevaluation. A separate temporary named systemd user service and persistent timer now demonstrate idempotent import after timer downtime; user-manager/host restart and live-source-change recovery remain untested. The shared user manager is degraded and runs desktop/audio services and unrelated timers; it was inspected but not restarted. No authenticated staffing snapshot or named-human response is evidenced. Direct provider reschedule import, manager/host restart recovery, real staffing evidence and named-human response remain open. Stage 4 remains open. See the [feed run](../results/intent_to_outcomes_stage4_live_public_feed_2026-12-03.md), [provider correction audit](../results/intent_to_outcomes_stage4_provider_correction_2026-12-03.md), and [installed-unit catch-up evidence](../results/intent_to_outcomes_stage4_installed_named_unit_catchup_2026-12-04_1165627-1796304606/README.md).


**Stage 4 live sequence revision (2026-12-04).** The public
conferences.computer.science calendar's ACV 2026 source page and open-data
endpoint retain the paper deadline's announced date (May 6) and effective
date (May 20), 14 days later. Its current per-series HTTPS ICS feed publishes
the same event UID with `SEQUENCE:1` and the corrected date. The original
`SEQUENCE:0` baseline was reconstructed from the source's explicit announced-
date field, not misrepresented as an archived feed response. In the primary
`.ozagia/outcomes` journal, the exact allowlisted HTTPS source imported the
live sequence into occurrence revision 2 with action `rescheduled`, under
`inspect` policy. The intent has 12 journal records, zero attempts/effects/
decisions. Canonical baseline/live/reschedule refs are
`or-00000166-4fb404ce42e3`, `or-00000169-af6c638233aa`, and
`or-00000170-ec567ac3ff76`; audit evidence is
`or-00000177-47a2086883dd`. A first audit artifact's counts mistakenly used
store-wide values; this later append-only evidence corrects scope. This
verifies a real current higher-sequence same-UID feed revision through the
HTTPS importer and projection, but policy deliberately stopped before
work reevaluation. It does not prove an archived historic feed response,
installed-service recovery, notification or named-human response, identity/
intake configuration, or sourced staffing inputs. Stage 4 remains open. See
the [source revision result](../results/intent_to_outcomes_stage4_live_sequence_revision_2026-12-04.md).

**Stage 3 MIT paired resumption (v3 partial execution, 2026-12-04).** The two
independently reviewed MIT OCW cases retain their four isolated Phase 2 arm
intents and frozen prompt hashes/randomized order. The v2 procedure was found
unfit for tools-off tasks and remains historical; its old Phase 2 work is
stale. The neutral return-card treatment passed independent procedure and
controller review; its exact definitions are active on both expertise
revisions. Agent `stage3_treatment` activation events are
`or-00000103-0766188bc7dd` and `or-00000104-f022ef77f803`. Two common Phase 1
outputs and independent agent reviews remain unchanged. HyperQwen startup first
failed its direct local preflight with insufficient GPU memory, evidence
`or-00000105-ba1cd10b3cba`. After temporarily stopping both authorized
SillyTavern GPU services, preflight passed. The angular expertise and baseline
arms succeeded; the cart baseline exhausted the 8,192-token cap without final
text. Cart expertise remains unstarted. Failure evidence is
`or-00000120-2212484849b1`. An independent one-case exploratory review then
scored Pair A against the frozen requested-interval rubric: both baseline and
expertise pass all criteria for 0–4 s, while both omit the general all-time
speed-integral/post-reversal branch that the frozen interval rubric does not
require. X=baseline and Y=expertise are unsealed. The scorer found no direct
treatment identity disclosure and no evidence that either response used
saved state. This remains procedural label separation, not guaranteed
condition-blindness. No expertise effect or matched two-case result is
claimed; Pair B remains excluded and unscored. Cost, human review and
operator-attention measurement remain unknown/not collected. The score JSON is
[`exploratory score`](../results/intent_to_outcomes_stage3_pair_a_exploratory_score_2026-12-04.json)
(SHA-256 `cdd7c006020569a9afdf2018bfdbb0c882e7d0de83498f1492e132666969b07d`);
canonical review events are `or-00000127-4d82d121a407` and
`or-00000128-4e9344c8f320`. See the
[frozen v3 preregistration](../results/intent_to_outcomes_stage3_paired_preregistration_v3_2026-12-03.md),
[partial execution record](../results/intent_to_outcomes_stage3_v3_partial_run_2026-12-04.md),
and [independent dispatch review](../results/intent_to_outcomes_stage3_v3_dispatch_review_2026-12-04.md).
The dated [read-only policy audit](../results/intent_to_outcomes_stage3_v3_policy_audit_2026-12-04.md)
concludes v3 cannot be retried after the failed cart baseline because its
controller requires a successful predecessor. Pair A-only exploratory scoring
has been completed against the frozen interval rubric; both outputs pass the
requested 0–4 s criteria, while the general all-time distance expression is
absent and outside that interval rubric. The independent scorer found no
direct treatment identity disclosure or evidence of saved-state use. X is
baseline and Y expertise; treatment may still be inferable from wording. No
effect or two-case result is claimed, and Pair B is excluded. Cost, human
review and operator attention are unknown/not collected. See the
[pre-score addendum](../results/intent_to_outcomes_stage3_pair_a_exploratory_addendum_2026-12-04.md),
[score JSON](../results/intent_to_outcomes_stage3_pair_a_exploratory_score_2026-12-04.json),
and canonical outcome-review events `or-00000127-4d82d121a407` and
`or-00000128-4e9344c8f320`. A new complete comparison needs a new
preregistration version and work IDs.


**Stage 4 installed named-unit timer catch-up (2026-12-04).** A temporary,
uniquely named systemd user service and `Persistent=true` timer imported one
local synthetic ICS event into a disposable canonical journal with
`inspect` policy. After a successful first invocation, the timer was stopped
across a calendar boundary and restarted; systemd ran the same service again
immediately. The second import was idempotent: the journal remained four
records with identical SHA-256, and the service succeeded. Only the exact
temporary units were disabled/stopped and removed; the manager was
daemon-reloaded, not restarted or re-executed. The manager remains degraded;
no desktop/audio units were touched. This verifies named installed-unit timer
catch-up after timer downtime, but not user-manager/host restart, provider
rescheduling, notification or named-human response, or a real staffing
snapshot. Stage 4 remains open. See the [runtime evidence](../results/intent_to_outcomes_stage4_installed_named_unit_catchup_2026-12-04_1165627-1796304606/README.md).

**Stage 4 live provider-to-supervisor reevaluation (2026-12-04).** The current
allowlisted ACV feed was fetched through the HTTPS supervisor into a disposable
journal after seeding a `SEQUENCE:0` baseline reconstructed from the publisher's
announced-date field. The live `SEQUENCE:1` event advanced the occurrence to
revision 2; the routed reevaluation held its required gate and one local ntfy
2.38.3 container returned a journal-matched receipt. Reopen and a duplicate
live poll preserved the same cursor/hash and sent no second notice. There were
no attempts, effects or decisions; the temporary journal and service were
removed. This verifies current-feed-to-local-reevaluation behavior, not an
archived prior ICS response, user-manager/host restart recovery, named-human
receipt/response, or sourced staffing availability. The deterministic HTTPS
supervisor regression and live run are recorded in the [dated result](../results/intent_to_outcomes_stage4_live_provider_reevaluation_2026-12-04.md).
Stage 4 remains open.

**Current-tree verification and bounded completion diagnostics (2026-12-04).**
Native tools-off text calls now retain only an allowlisted provider
`finish_reason` (`stop`, `length`, `content_filter`, `tool_calls`,
`function_call`, `other`, or null) in run summaries and canonical attempt
evidence. Arbitrary provider strings collapse to `other`; response bodies are
not added to evidence. Focused native-text and v4 resumption suites passed
(11 and 60 tests). Repository-wide verification on the current tree passed
The final current-tree run after v5 read-boundary hardening passed 8,342 tests
with 40 skips and 6 multiprocessing fork deprecation warnings in 1,347.80
seconds; the SSH executor suite separately passed 20 tests against the
configured worker. Ruff, generated-doc checks (47 pages), and `git diff
--check` also passed. These diagnostics cannot explain the already recorded
CASE_A failure. V5 now has an offline package/controller with pinned request
hashes and bounded v5 package, caller-input and study-artifact reads. It remains
unregistered and live-disabled pending any future exact-hash registration and
live-call approval. See the
[v4 run](../results/intent_to_outcomes_stage3_v4_local_run_2026-12-04.md),
[v5 proposal](../results/intent_to_outcomes_stage3_v5_revision_proposal_2026-12-04.md),
and [current-tree verification](../results/intent_to_outcomes_repository_verification_2026-12-04.md).

**Stage 3 v5 independent readiness review (2026-12-04).** The reviewer
approves the CASE_B wording correction as a task/rubric alignment and the
allowlisted `finish_reason` diagnostics. The proposed uniform 8,192-token
limit is a bounded mitigation, not a fix for the unknown CASE_A termination.
The review found no v5 package or versioned controller path: current
registration, replay, request construction and dispatch remain v4-pinned at
2,048 tokens per call. Implement a versioned v5 protocol while retaining v4
replay, test exact request bytes and aggregate allowance plus bypass/skip/no-
retry/scoring embargo behavior, then obtain fresh exact-hash review. No journal
write or model call occurred in the review. See the
[review](../results/intent_to_outcomes_stage3_v5_independent_review_2026-12-04.md)
and [revised proposal](../results/intent_to_outcomes_stage3_v5_revision_proposal_2026-12-04.md).


**Stage 3 v5 receipt hardening (2026-12-04).** The versioned v5 package and
offline controller now use dedicated receipt-bound terminalization, validate
fresh request hashes before driver construction, and cap key v5 artifact reads.
Focused suites pass 196 tests and the independent Sol offline review passes 15
focused tests. The reviewer found the current snapshot coherent for offline
testing only. Live dispatch stays disabled: replay does not independently
recompute request hashes from registration/runtime-binding pins, and some
post-dispatch packet/scoring artifact reads remain uncapped. See the
[hardening record](../results/intent_to_outcomes_stage3_v5_receipt_hardening_2026-12-04.md)
and [current-tree verification](../results/intent_to_outcomes_repository_verification_2026-12-04.md).


**Stage 3 v5 replay-pin and read-boundary hardening (2026-12-04).** V5 Phase 1
registration and Phase 2 runtime-binding records now pin the exact request
hashes, and replay checks attempt starts against those pins. Mutable caller
inputs, package files and canonical study artifacts reachable through v5 use
bounded no-follow reads; v4 historical behavior is preserved. The final
current-tree suite passed 8,342 tests with 40 skipped and 6 warnings, and 12
targeted Stage 3 regressions passed after the final cap edits. A fresh Sol static
audit found no remaining v5-specific unbounded input/package/study-artifact
reads in the reviewed paths. Pure replay relies on store-side atomic validation
of binding hashes instead of rereading the binding artifact to recompute them.
Live v5 remains disabled and unregistered. See the [hardening
record](../results/intent_to_outcomes_stage3_v5_replay_pin_hardening_2026-12-04.md)
and [verification record](../results/intent_to_outcomes_repository_verification_2026-12-04.md).

**Console/recovery/native deadline regressions (2026-12-04).** The focused
console, project workflow, registry, outcomes, recovery, notification,
resumption and native harness batch passed **438 tests in 86.49 seconds**.
It includes project create/link/TTY-decision/work lifecycle routes, auth and
origin refusal before writes, explicit recovery-preview/apply boundaries, and
native request deadlines spanning connection setup and response headers.
Repository Ruff and `git diff --check` pass. This validates those touched
surfaces; it is not a fresh full-suite run. Stream B's local workflow tests
now cover the documented routes, while end-to-end browser rehearsal remains
open. Stage 3 v5, Stage 4's full exit, Stage 6 and Stage 7 remain open under
their separate review, human-response, cloud-capacity and organization-policy
gates.

**Stage 4 CLI process replacement (2026-12-04).** A new disposable
integration test ran the local calendar supervisor CLI in two separate
processes against one temporary canonical journal and loopback receipt stub.
The first process sent one notice and exited; the second reopened the journal,
recognized the durable sent receipt, and made no duplicate POST. The test
passed, with no attempts, effects or decisions. This verifies process restart
and receipt replay, not shared user-manager/host restart or human response.
No real notification or shared service was touched. Stage 4 remains open. See
the [process-restart result](../results/intent_to_outcomes_stage4_cli_process_restart_2026-12-04.md).

**Full-suite failures fixed (2026-12-04).** The first full run reported eight
failures: six capability/self-graph checks because the new `ozagia project`
top-level command was missing from the declared capability catalogue, and two
repository-shape checks because `REPO_SHAPE.md` was stale. Added the
owner-local project-registry capability and its test/document references,
updated the capability-domain documentation, regenerated `REPO_SHAPE.md`,
and refreshed the Stream B roadmap state. The focused failure set then passed
**51 tests**. The complete suite passed **8,394 tests, 40 skipped**, with six
existing multiprocessing fork deprecation warnings in 945.04 seconds. Ruff
and `git diff --check` pass. The generated reference docs were subsequently
regenerated for the current CLI entry points; their check is recorded with
the final verification.

**Stage 1B HyperQwen same-task replication (2026-12-04).** Because the original
three-per-frame smoke and its one related holdout were already complete, this
was registered as a new exploratory replication before dispatch; it is not
confirmatory or a new held-out case. The fresh fixture passed base/break
validation for all six tasks. The local HyperQwen `qwen3.8-27b` native
graph-intent run used six isolated worktrees in preregistered order A,B,B,A,B,A
with a 120-second per-session limit, no retries and no rescue prompts. All six
visible checks passed. Post-run hidden validation found timeout-zero preserved
in all three A runs and none of the B runs; full registered outcomes were A
2/3 (one A timed out before final text) and B 0/3. This repeats the original
direction (A 3/3, B 0/3) on the same synthetic task, not an independent-task
effect. No primary-journal write, project edit, operator-attention measure or
new real outcome was made. The first-three-real-outcomes characterization,
independent-task replication, cost/energy metering and attention/context
observations remain open. Full run details, tasks, logs, validators and hashes
are in the [replication report](../results/intent_to_outcomes_hyperqwen_frame_replication_2026-12-04/README.md).

**Stage 1B Qwen4 independent-frame attempt (2026-12-04).** The newly
registered six-session independent-task frame attempt failed before inference:
the Qwen4 chat template rejected the service's `reasoning_effort=off` setting
because the native request omitted `chat_template_kwargs.enable_thinking=false`.
All six sessions recorded zero model steps, tokens and tool calls. The unchanged
fixtures then failed visible and hidden checks; this is infrastructure failure,
not model outcome evidence. The registration's no-retry/no-replacement rule
stands, so its trials will not be repeated. A one-token compatibility smoke
using the missing template option succeeded. The native driver now has a
hashable per-run configuration path for this provider option. A separate,
newly preregistered study would be required for any future frame trials; the
smoke does not authorize or count toward them. This independent-task evidence,
real-outcome characterization, operator-attention/context measures and
cost/energy observations remain open. See the [attempt report](../results/intent_to_outcomes_stage1b_qwen4_independent_frame_2026-12-05/README.md).

**Stage 3 v5 review preparation (2026-12-05).** Revalidated the proposed
29-artifact package at manifest SHA-256
`bde4aa0b154c608c3f1bea5f10134bec6b0562538e28a68d266b50f3d84eab1b` and
prepared a fresh exact-source-hash review request. The package still pins
`qwen3.8-27b`, while the currently approved local model is Qwen4 35B A3B; the
package is therefore not dispatch-ready. The documented registration review
hold is also still unenforced. No review approval, registration, journal write
or dispatch is claimed. The new review request (untracked reference: `../results/intent_to_outcomes_stage3_v5_fresh_review_request_2026-12-05.md`)
identifies the current code/package hashes and requires both issues to be
resolved and reviewed before new registration. Stage 3 remains open.

**Stage 3 v5 Qwen4 request binding (2026-12-05).** The preceding review
request was superseded after adapting the unregistered v5 candidate to the
current model. V5 now pins `qwen4-35b-a3b` and
`chat_template_kwargs.enable_thinking=false` in package settings, the exact
request envelope and native text transport; v4's historical model pin is
unchanged. The new manifest is
`bd96bfe5ea8e79220b7cfc71a9e5384a3ca1ca1f32efcb9dd8f28ed7aa723e8f`. Package
validation and request preview pass. A separate, non-study smoke preflighted
Qwen4 and completed through `NativeDriver.run_text` with an explicit stop; a
one-token preliminary response ended at its cap and was correctly rejected as
incomplete. The new snapshot has not received fresh exact-hash independent
review. No Stage 3 registration or dispatch occurred. See the [runtime
smoke](../results/intent_to_outcomes_stage3_qwen4_runtime_smoke_2026-12-05/README.md)
and current review request (untracked reference: `../results/intent_to_outcomes_stage3_v5_qwen4_exact_review_request_2026-12-05.md`).

**Stage 3 v5 exact-hash registration hold (2026-12-05).** The v5 canonical
registration commit now requires current review evidence with a passing
independent-agent verdict, an empty findings list, and hashes for the fixed
13-file review inventory. The commit recomputes every hash from the current
tree; journal replay requires the same review evidence to precede the
registration. `record-v5-registration-review` records the review against the
current registration-intent revision, and `commit-v5-registration --review-ref`
binds that receipt while retaining the separate user approval reference.
V4 replay and registration remain unchanged. Ruff and Python AST parsing pass;
the pytest suite was not run for this checkpoint. The local journal records
evidence actor strings but does not cryptographically authenticate reviewer
identity. Stage 3 remains open pending fresh independent review of these exact
hashes; no registration or dispatch is authorized by this implementation.

**Stage 1B Qwen4 independent-task replication (2026-12-05).** The separately
preregistered report-path symlink-containment fixture completed six fresh
Qwen4 sessions in frozen order B,B,A,A,B,A, without retry or rescue. All six
visible checks passed, every run stopped `done`, and every run changed only
`src/report_path.py`. Hidden validation passed in all three Frame A runs and
failed in all three Frame B runs; complete registered outcomes were A 3/3 and
B 0/3, meeting the exploratory prediction. This is one synthetic task with
three trials per frame: sampling defaults remain unknown, and it supplies no
real outcome, operator-attention/context, energy, or defensible cost evidence.
Harness/runner source hashes were not part of the pre-dispatch checksum list.
The pre-dispatch list itself verifies; final artifacts are covered by the
post-run checksum manifest. This adds independent-task evidence but does not
close Stage 1B's wider characterization exit. The immutable pre-dispatch
README is retained alongside the [post-run audit](../results/intent_to_outcomes_stage1b_qwen4_report_path_replication_2026-12-05/POST_RUN_AUDIT.md).

**Stage 3 v5 Qwen4 registered study r11 (2026-12-05).** Fresh exact-hash
review passed for the implemented registration hold and Qwen4 dispatch paths;
the reviewed package was registered as `s3v5r11-20261205` under the user's
Qwen-run approval. CASE_B Phase 1 was rejected by independent review for
omitting explicit `velocity in m/s`, and its Phase 2 arms were skipped without
retry. CASE_A Phase 1 passed review; its baseline and expertise calls were
independently released and both blinded answers scored 3/3 with completeness
gates passing. Continuation use was not assessable, the outcomes were equal,
and cost is unknown. One paired case is insufficient for the Stage 3 exit;
new held-out cases require a separate registration and fresh current-hash
review before dispatch. Journal refs: exact review
`or-00000227-e1bdb5d873b5`; registration `or-00000228-8cc901f9bbd7`; CASE_B
output/review `or-00000230-1030cc3e4da7` / `or-00000232-3098b478da52`; CASE_A
output/review `or-00000235-b430e7848d4b` / `or-00000237-e921a8a45c5f`;
runtime binding `or-00000238-d21b7510f425`; Phase 2 outputs
`or-00000240-6ab59c0ee233` / `or-00000248-9bf2c2ec55f7`; scores
`or-00000252-2ad85cc85e0b` / `or-00000253-c75090162e1d`. Full protocol,
call, review, and scoring artifacts are in the r11 study bundle (untracked reference: `../results/intent_to_outcomes_stage3_v5_qwen4_final_exact_review_r11_2026-12-05/README.md`).

**Stage 6 official AWS Emulator EC2 adapter smoke (2026-12-05).**
`integrations/outcomes/aws_ec2_emulator.py` now loads the official emulator's
per-run SigV4 credentials and CA, verifies loopback-only endpoints, checks
tagged resources before create, and restores a current-session zero-work fence
before slot release after recovery. AWS Emulator 1.0.1046 exercised private
VPC/subnet/security-group launch, no public IP, injected lost-create-response
reconciliation with a single `RunInstances` call, zero-work drain, stop and
termination receipts, and slot return while a separate enrolled-host claim
stayed active. The replay-valid canonical journal has 18 records. Receipt refs
for the fresh run are `or-00000013-03fe5a103d77`,
`or-00000016-0c5b0e1a6b16`, and `or-00000017-bc48210029f7`. Emulator method
timings were 15.046980s to provision and 1.024262s from zero-work observation
through drain; these are not AWS startup or billed idle measurements. The
emulator was signature-verified, telemetry-disabled, and stopped after use.
The run executed no task workload and provides no real cloud costs, credits,
billable usage, real shared-pool return, or cloud teardown. Stage 6 remains
open. A separate Moto incident found and retained the duplicate-create
recovery bug before the pre-create lookup fix. See the [official AWS Emulator
smoke](../results/intent_to_outcomes_stage6_aws_emulator_smoke_2026-12-05/README.md),
[Moto incident](../results/intent_to_outcomes_stage6_moto_smoke_v2_2026-12-05/README.md),
and [adapter notes](../results/intent_to_outcomes_stage6_aws_emulator_adapter_2026-12-05/README.md).


**Stage 3 v6 Qwen4 registered study (2026-12-05).** The six-work study
`s3v6q4-20261205` was registered under the specific approval reference
`or-00000269-675a5c1459eb` after fresh exact-hash review. CASE_B completed
one Qwen4 Phase 1 call; independent review rejected its reversed differential
and integrated signs, and the controller skipped both Phase 2 arms. CASE_A
then reached a terminal preflight failure before inference because the
configured native endpoint differed from the registered endpoint; the
controller skipped both Phase 2 arms. The preregistered no-retry ceiling was
preserved. No CASE_A output or paired outcome exists, and this study does not
satisfy Stage 3 exit evidence. Journal refs: registration
`or-00000270-6579caf16a30`; CASE_B output/review
`or-00000272-db790d4a0519` / `or-00000274-1e1164189401`; CASE_B Phase 2 skip
`or-00000275-e241e9f38370`; CASE_A dispatch failure `or-00000277-cd20904800b7`
and Phase 2 skip `or-00000279-d33b8441429b`. Independent review files and
CASE_B transcript are in the v6 study evidence (untracked reference: `../results/intent_to_outcomes_stage3_v6_qwen4_study_2026-12-05/phase1-case-b/`).
The endpoint mismatch requires diagnosis in a separately reviewed and
registered future study; this registration cannot be retried.


**Stage 3 v6 dispatch preclaim correction (2026-12-06).** Review of the
terminal CASE_A preflight failure found that v6 constructed the configured
native driver and checked its endpoint only after claiming the registered
attempt. A missing or mismatched local endpoint could therefore consume an
attempt without inference. V6 Phase 1 and Phase 2 now construct the driver,
verify the exact registered endpoint, and complete the local endpoint/model
preflight before the attempt claim; v4/v5 ordering is unchanged. The
non-retryable `s3v6q4-20261205` study remains terminal and was not retried. The
correction has only been syntax-parsed and checked with `git diff --check`; no
tests were run. It has not received fresh exact-hash independent review and
cannot authorize a Stage 3 dispatch. A future study requires corrected current
hashes, fresh exact-hash review, and a separate registration/approval.


**Stage 3 v6 dispatch preclaim correction and compatibility review (2026-12-06).**
The earlier CASE_A terminal failure was caused by a missing configured native
base URL in the dispatch shell; the driver compared an empty configuration to
the registered loopback endpoint after consuming the attempt. V6 Phase 1 and
Phase 2 now check the exact endpoint and local endpoint/model preflight before
claiming an attempt; v4/v5 ordering is unchanged. Updating the v6 exact-review
inventory initially made the prior committed registration fail replay. The
replay validator now accepts the legacy v6 inventory key set for historical
registration evidence while current review recording and future registration
still validate every current hash. The canonical journal then replayed
successfully at 280 records and 45 intents. Fresh Qwen4 exact-hash review
passed with no findings and was recorded as `or-00000280-d82e6729cc37`; see the
dispatch review bundle (untracked reference: `../results/intent_to_outcomes_stage3_v6_qwen4_dispatch_preclaim_review_2026-12-06/README.md`).
This does not retry or reopen `s3v6q4-20261205`, authorize a new study, or close
Stage 3. No tests were run; syntax parsing and `git diff --check` passed.

**Stage 3 v7 candidate package and task-fit review (2026-12-06).** Prepared a new
attributed two-case package using MIT OCW 8.01SC PSet 10 Problem 6 (massive
pulley) and PSet 11 Problem 5 (elliptical orbit), with distinct Phase 1 and
Phase 2 prompts, scoring rubrics, restricted derivations, source notes, and
package digest pins. The declared terms context is local noncommercial
inference without training; it is not represented as legal advice or separate
permission evidence. Qwen4 task-fit review passed both cases and the procedure.
V7 controller paths were implemented with live gates, exact request pins,
review-receipt enforcement, replay handling, and preclaim endpoint/model
checks. Static package validation and manifest/prompt-pin checks passed. The
first exact-hash review failed on package consistency findings, which were
corrected; its failed report is retained. Fresh exact-hash review then passed,
registration was committed with the user's specific study/dispatch approval,
and all six one-attempt study calls completed. Both Phase 1 outputs passed
independent digest-bound review; all four blinded Phase 2 answers scored 3/3;
the condition key was released after scores were recorded. The two matched
pairs showed equal rubric outcomes and do not establish a treatment effect.
Local model token/time readings are recorded; monetary cost is unknown, and
human attention/correction was not observed. Canonical expertise pins are
preserved on both expertise attempts. The v7 scoring path exposed and fixed a
v5-only CASE_B criterion guard after dispatch; all four unchanged score
artifacts then committed successfully. A forecast over the four score events
was recorded and replayed, but at the registered minimum of five it remains
insufficient for a duration or verification-probability estimate. Monetary
cost/provider allowance readings and empirical quota calibration remain
unavailable, so this run does not close Stage 3.
See the v7 study report (untracked reference: `../results/intent_to_outcomes_stage3_v7_qwen4_study_2026-12-06/README.md`),
fresh exact-hash review (untracked reference: `../results/intent_to_outcomes_stage3_v7_qwen4_exact_hash_review_2026-12-06_r3/README.md`),
task-fit review (untracked reference: `../results/intent_to_outcomes_stage3_v7_qwen4_task_fit_review_2026-12-06/README.md`),
and candidate package (untracked reference: `../results/intent_to_outcomes_stage3_v7/README.md`).

## Reuse evidence across stages without broadening its scope

For each stage link a journal revision to the exact subject, verifier,
environment, result and unresolved evidence. Rebuild the view from events after
interruption. Replay duplicate results, a corrected goal and a revoked approval.
Keep the journal authoritative across terminal, console and worker views.

For Stage 3 separate forecast calibration, observed cost and human intervention
from rubric outcomes. For the calendar case require ordered provider revisions
independently of synthetic recovery. For hosted stages retain separate provider,
authority and disclosure prerequisites. Progress one independent fixture while a
live dependency remains open.
