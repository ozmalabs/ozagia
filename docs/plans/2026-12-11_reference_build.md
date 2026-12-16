# Whole-build reference benchmark and harness refinement

## Reference task

[Workboard v1](../../evaluation/reference_build/workboard-v1/SPEC.md) is one
project build. Its CLI and HTTP interface share a persistent store, dependency
rules, evidence requirements, and a migration contract. Failures in an early
design decision can affect several interfaces. Agents get the same goal and
specification, without the solution or acceptance code in their checkout.
The tools-off planner receives the public overview from `SPEC.md`; editing
workers read the full specification from the checkout.
The included solution is an oracle for testing the fixture, not a baseline
agent or a required architecture. Its compact implementation also means this
first fixture is a calibration build; measured effort will determine whether
the task is large enough to stress planning and context continuity.

The verifier checks product behavior through public interfaces from outside
the checkout. It reports delivery, dependency workflow, rollback, migration,
and HTTP/concurrency separately. A verified full build passes all checks.
Run in a dedicated evaluation environment for held-out comparisons: the
fixture is public in this repository, and ordinary live harness runs are not
isolated from an operator who exposes that repository to them. The acceptance
verifier itself runs in a read-only Bubblewrap filesystem and isolated network
namespace. Model-driven generation uses disposable Git checkouts and normal
harness permissions, not the verification sandbox.

## Running a matrix

```sh
python -m ozagia.eval.reference_build --out /tmp/opencode/workboard-reference
```

The offline command checks the reference implementation without a model.
The [example matrix](../../evaluation/reference_build/workboard-v1/matrix.example.json)
includes local Qwen4, Qwen3.8 Max, Sol, Sol planning with Qwen4 execution, and
Luna. Check model availability and credentials before selecting live arms;
Qwen3.8 Max, Sol and Luna in the example are hosted. Live runs require operator
approval, `OZAGIA_EVAL_LIVE=1` and `--live`. Select only the rows to run (and
their parents), pass the JSON with `--matrix`, and choose a new output path.
Use `--repeats 3` for initial repeatability checks and record the run seed.

The runner supports direct OpenCode under the same Ozagia editing profile,
Ozagia direct, planned, and context-aware fork routes, plus Claude Code via
the existing eval driver. Claude Code uses its own tool defaults; treat that
as a whole-harness comparison unless permissions are independently aligned.
The current planned route delegates one editing worker, and the fork route
uses a planning checkpoint if it fits. Neither route implies parallel package
execution; actual planner model, worker model and fork calls are recorded.

The report preserves the spec and verifier hashes, fixture revision, original
candidate configuration, acceptance groups, elapsed time, model-role usage
where available, and retained artifacts. Candidate-parent deltas compare the
same fixture and repeat, and identify whether the worker model matches. An
elapsed-time delta is reported only when both builds pass verification. They
are descriptive: cache warmth is uncontrolled and native tool surfaces can
differ. A stronger claim needs a matched rerun with those confounders controlled.

Summarize a retained or in-progress report without starting any model runs:

```sh
python -m ozagia.eval.reference_build --summarize /path/to/run/report.json
```

The summary counts verified builds, check outcomes, missing acceptance,
timeouts, model turns by role, and observed fork requests. Timing is shown
for verified builds only. A fork request does not establish backend cache reuse.
For runs with project-check logs, it also counts per-check outcomes,
same-fingerprint reruns, and a failed check followed by a pass on a different
fingerprint. These are observed sequences, not attribution of a repair. Missing
logs are reported separately and do not count as zero check calls.

The [repair matrix](../../evaluation/reference_build/workboard-v1/matrix.repair.json)
compares two direct OpenCode arms under the Ozagia editing profile. Both arms
stop a turn after eight shell permission denials. Only the repair arm runs
the public smoke script (first write, snapshot round-trip, developer tests)
in the verification sandbox and offers one same-session repair turn if the
check fails. Smoke and repair use the original build time budget; the
independent acceptance suite and its limits are the same for both arms.

The [project-checks matrix](../../evaluation/reference_build/workboard-v1/matrix.project-checks.json)
tests a different intervention. The worker can request a CLI smoke check or
its developer test suite during implementation. Ozagia runs the selected
check in the sandbox and returns the exit status and bounded output to the
same session. The worker chooses when to check and what to repair. The tool
takes a check name, not an arbitrary command or path, and does not expose
the independent acceptance suite.

The [legacy-check ablation](../../evaluation/reference_build/workboard-v1/matrix.legacy-check.json)
keeps named checks in both arms and adds one check in the treatment arm:
`legacy_dependencies`, tied to `SPEC.md`'s version-0 import rule. This check
confirms that dependencies survive both the import response and a subsequent
export. It uses a public example distinct from the acceptance fixture. It
passes on the reference implementation and reproduces both legacy failures
from the matched test-capable matrix. Compare check use and migration results
as well as full acceptance; availability of a check does not show it helped.

The [snapshot-order ablation](../../evaluation/reference_build/workboard-v1/matrix.snapshot-order.json)
keeps the legacy check in both arms and adds a separate `snapshot_order`
check in one arm. It imports a version-1 snapshot whose projects and items
are deliberately out of order and checks both the import response and a
subsequent export. Its items have no dependencies, so the ordering check
does not also depend on correct legacy conversion. It passes on the
reference and detects the retained candidate's unsorted import response.
The independent migration group remains the same in both arms.

The [contract-guidance ablation](../../evaluation/reference_build/workboard-v1/matrix.contract-guidance.json)
uses identical check catalogs and asks workers in both arms to report relevant
operations when calling a check. The treatment uses the fixture's public
operation → rule → check map to append relevant recommendations to the result.
This is a read-only lookup based on the worker's reported scope; it does not
infer edit scope from filenames, run extra checks, or use the acceptance suite.
Measure reported operation scope, recommendation delivery and subsequent check
use, observed repair sequences, and independent acceptance.

The [inferred-scope ablation](../../evaluation/reference_build/workboard-v1/matrix.inferred-scope.json)
keeps guidance in both arms. When a worker omits operation scope, the
treatment looks for new or changed Python definitions with recognized
snapshot operation names and cites those definitions in its recommendations.
During a greenfield build the comparison is against the spec-only checkout,
so scope is cumulative. This is a Workboard-specific symbol heuristic
feeding the contract map, not a general call-graph or semantic impact claim.

The [current-evidence ablation](../../evaluation/reference_build/workboard-v1/matrix.current-evidence.json)
keeps scope inference in both arms. The treatment separates checks already
passed at the current workspace fingerprint from checks still recommended.
It does not skip explicitly requested checks. A failed rerun removes prior
pass evidence; an unavailable or changed fingerprint cannot suppress a
recommendation. Measure repeated checks on the same workspace as well as
acceptance; fewer recommendations alone do not establish a benefit.

The [forward-dependency ablation](../../evaluation/reference_build/workboard-v1/matrix.forward-dependency.json)
gives both arms a public legacy replacement check with existing dependent
items and a dependency-free incoming snapshot. The treatment also checks
legacy import into an empty database when a prerequisite sorts after its
dependent. This isolates a foreign-key insertion-order bug from replacement.
Both checks have their own contract links; independent acceptance is unchanged.

The [completion-recheck ablation](../../evaluation/reference_build/workboard-v1/matrix.completion-recheck.json)
keeps the same worker tools and checks in both arms. After a successful worker
turn, the treatment reruns contract checks whose latest recorded result was
a pass on a different workspace fingerprint. It returns failures to the same
session for at most one repair turn and then reruns the previously passing
contract checks, including those that were current before the repair. All of
this shares the original build time cap. Skipped, incomplete, and unpinned
evidence cannot establish a pass; independent acceptance still scores the
final checkout. On the retained forward-dependency failure the recheck
reproduced the dependency error before any repair was attempted.

The [controlled recovery matrix](../../evaluation/reference_build/workboard-v1/matrix.recovery-probe.json)
records a real public check pass on a reference copy, then injects legacy
dependency loss and uses the same completion recheck to reproduce it. Both
arms are told a regression occurred and get the same tools and one timed
repair turn; only the treatment receives the failed check output up front.
The initial detection is fixture setup in both arms. Reports retain the
pre-regression and regressed workspace fingerprints, the final targeted
recheck, and independent acceptance. This measures diagnostic feedback during
repair, separately from how often stale evidence occurs in a whole build.

Classify requests by the evidence or change the worker needs. For example,
`python3 -m unittest discover -s tests | tail -40` is a request for recent
developer test results; `ls` is a request to inspect the workspace. The shell
is the proposed mechanism. Record the requested outcome separately from the
mechanism, and satisfy it with an authorized capability when the evidence
supports that interpretation. If the request is ambiguous, preserve that
uncertainty rather than treating the tool name as the intent.

## Harness search after calibration

The [first local Qwen4 pilot](../results/workboard_qwen4_pilot_2026-12-11.md)
identified a missing planner input and an undersized time cap for the two
direct runs. It did not verify any candidate build.
The [ten-minute rerun](../results/workboard_qwen4_pilot2_2026-12-11.md)
separated implementation failures from build timeouts and exposed an
undocumented planner output limit.
The [12-run local Qwen4 matrix](../results/workboard_qwen4_matrix_2026-12-11.md)
observed two fork requests and no fully verified builds. That was the opening
calibration, not the current delivery baseline.

### Current evidence and next comparison

Status as of 2026-12-12, based on `main` at `df23eff`: the Workboard runner,
public checks, contract guidance, completion recheck, and controlled recovery
probe are implemented. These are evaluation mechanisms; their results do not
qualify automatic completion or production defaults.

- **Runnable feedback:** the [matched test-capable comparison](../results/workboard_qwen4_matrix_2026-12-11.md#matched-test-capable-interfaces)
  verified 2/3 builds with named checks and 1/3 with fixed commands. Both
  interfaces supported delivery; the discordant pair was a premature stop.
- **Check selection:** [inferred scope](../results/workboard_qwen4_matrix_2026-12-11.md#inferred-operation-scope)
  improved migration from 2/3 to 3/3, while full verification tied at 2/3.
  The Workboard name heuristic is not a general graph-impact result.
- **Refresh and repair:** [whole-build rechecks](../results/workboard_qwen4_matrix_2026-12-11.md#completion-time-rechecks)
  found no failures across seven refreshed checks and triggered no repairs.
  In the [controlled recovery probe](../results/workboard_qwen4_matrix_2026-12-11.md#controlled-recovery-from-a-stale-pass),
  upfront failure output produced 3/3 verified artifacts versus 1/3 with a
  regression notice alone. One feedback worker timed out after fixing the
  artifact. This measures diagnosis for one injected fault, not the value
  of always rechecking at completion.
- **Cross-project evidence:** [Release Plan v1](2026-12-12_ocelot_shell_interpretation.md#distinguish-progress-from-voluntary-stopping)
  is the first cross-project repair comparison. Both receipt arms reached
  acceptance at turn 7, but only one stopped on the next response. It has
  already informed calibration and cannot serve as the untouched holdout.

1. **Keep the stopping decision separate.** The [paired Release Plan histories](../results/2026-12-12_ocelot_shell_interpretation.md#same-passing-workspace-different-histories)
   had the same passing workspace. Seeing the receipt induced a stop in one
   history and changed the next inspection tool in the other. Keep first
   verified state, voluntary stop, and verified artifact at the cap distinct.
   Test continuous behavior on an unseen task before adopting a stopping policy.
2. **Check continuous repair on a new project.** The separately authored
   [Ledger fixture](../../evaluation/reference_build/ledger-v1/SPEC.md) starts
   at 3/6 after injection; the clean reference passes 6/6 in the same sandbox.
   Freeze the receipt-visible and receipt-withheld arms before exposing the
   task to the model. Compare independent acceptance, worker completion,
   first verified state, subsequent regressions, and post-pass cost. The
   control is verified offline at edit checkpoints, so the verifier's output
   is the only additional evidence the treatment worker sees. This qualifies
   a repair comparison. The [Ledger comparison](../results/2026-12-12_ocelot_shell_interpretation.md#continuous-repair-on-ledger-v1)
   verified all four repairs, with two later turns in both receipt runs
   versus 15 and 13 in the controls. Neither receipt run passed earlier.
   Report timeout and failure costs alongside paired verified timing.
3. **Check spec-only delivery.** The first new spec-only fixture is
   [Window Report v1](../../evaluation/reference_build/window-report-v1/SPEC.md),
   an offline CLI for aggregating room bookings. Start from the spec alone;
   keep the reference and verifier outside the workspace. Both arms get the
   same file tools and build budget. The receipt arm receives sandboxed
   verification after successful writes and edits. The control is checked
   at the same kind of checkpoint by offline replay. Distinguish first pass,
   final acceptance, voluntary stop, and post-pass exploration.
   The [first comparison](../results/2026-12-12_ocelot_shell_interpretation.md#spec-only-build-on-window-report-v1)
   verified 1/2 receipt builds and 0/2 controls. Both controls failed only
   their developer suites. The other receipt run never wrote a file and saw
   no receipt. There was no jointly passing pair for a cost comparison.
   The [Git metadata follow-up](../results/2026-12-12_ocelot_shell_interpretation.md#git-metadata-follow-up)
   verified 1/2 builds in each setup; neither Git-present run repeated the
   earlier metadata loop. The one jointly verified pair favored no Git on
   time and model tokens, while the failed pair favored Git present on both.
   Keep Window Report as a development fixture.
4. **Measure receipts when developer tests are runnable.** Start both arms on
   the fresh [Ballot Report spec](../../evaluation/reference_build/ballot-report-v1/SPEC.md)
   with the same Git setup and developer test tool. `run_tests` runs fixed
   unittest discovery in the read-only sandbox, without mounting the
   independent verifier. Vary only the automatic acceptance receipt callback.
   Track use and outcomes of developer tests as well as first pass, final
   acceptance, voluntary stop, and cost. This comparison measures added
   receipt value with developer test access; it does not isolate the value of
   test access itself.
   The [Ballot Report run](../results/2026-12-12_ocelot_shell_interpretation.md#spec-only-delivery-with-runnable-developer-tests)
   exercised the developer test tool in all four arms but exposed an ambiguous
   `OPTIONS` argument. All four workers parsed inline JSON while the verifier
   expected a file path. Treat that run as fixture calibration. The
   [revised comparison](../results/2026-12-12_ocelot_shell_interpretation.md#follow-up-with-explicit-file-arguments)
   uses a worked invocation and requires rejection groups to pass a valid
   input first. It verified one receipt build and no controls. The verified
   worker kept running to the turn cap, while a control stopped with a
   passing developer suite and an independently detected validation failure.
   The [failure-diagnostic comparison](../results/2026-12-12_ocelot_shell_interpretation.md#status-only-receipts-versus-failure-diagnostics)
   then verified 1/2 builds in each arm. Diagnostics reduced turns and tokens
   in the one jointly verified pair, but both capped builds missed the same
   extra-field validation rule. The generic exception excerpt omitted the
   failing subtest. The [case-context comparison](../results/2026-12-12_ocelot_shell_interpretation.md#generic-excerpts-versus-failing-case-context)
   verified 2/2 builds versus 1/2 with generic excerpts. The discordant
   build failed its developer suite, and the extra-field failure did not
   recur. A [matched checkpoint repair](../results/2026-12-12_ocelot_shell_interpretation.md#repair-from-the-same-malformed-row-checkpoint)
   then reproduced the error but neither arm edited or repaired it within
   eight turns. Both spent time on old backups and ran developer tests that
   passed without exercising the failing input. Adding a [runnable targeted
   check](../results/2026-12-12_ocelot_shell_interpretation.md#runnable-check-for-the-malformed-row)
   repaired 2/2 versus 0/2 with developer tests alone, with the same
   case-specific excerpt in both arms. On a distinct [signed-rank checkpoint](../results/2026-12-12_ocelot_shell_interpretation.md#runnable-check-for-a-signed-rank),
   both arms repaired 2/2 and the targeted check confirmed the fix without
   producing an earlier edit. All runs hit the turn cap. The [Ledger retry
   comparison](../results/2026-12-12_ocelot_shell_interpretation.md#cross-project-targeted-check-ledger-retry)
   verified 2/2 in both arms, with every worker editing at turn 3. Both
   targeted-check workers stopped after confirming the fix; both controls
   hit the cap. These three checkpoints show different observed effects.
   Keep independent acceptance separate from public checks and freeze the
   comparison before testing on an unseen whole build.
5. **Frozen local holdout comparison (2026-12-14).** Use the existing native
   receipt comparison with `--focused --verify-feedback --developer-tests`.
   Freeze automatic status-only receipts versus no automatic receipts, with
   local Qwen4 at temperature 0, three counterbalanced pairs, 32 turns and
   240 seconds per run. Both arms get the same developer suite and file tools.
   Use the newly authored [Stockroom v1 spec](../../evaluation/reference_build/stockroom-v1/SPEC.md)
   with the reference and independent verifier outside worker checkouts. The
   build couples inventory, reservations, transactional rollback, history, and
   concurrent writers. Report delivery, first pass, voluntary stop and cost separately;
   report failures and compare delivery cost only in jointly verified pairs.
   This qualifies receipt feedback only; planning and context continuity need
   their own matched routes.
   The [Stockroom results](../results/2026-12-12_ocelot_shell_interpretation.md#frozen-spec-only-comparison-stockroom-v1)
   verified 3/3 receipt builds and 2/3 controls at delivery. All six reached
   a passing checkpoint; voluntary stops were 3/3 and 1/3 respectively.
   The two jointly verified pairs disagreed on cost direction. Treat
   Stockroom as observed evidence for this frozen comparison, and reserve a
   separate unseen build for confirmation of a later candidate.
6. **Calibrate direct versus planned delivery.** The local [Stockroom route
   matrix](../../evaluation/reference_build/stockroom-v1/matrix.planning.json)
   uses the same Qwen4 model and sandboxed developer tests in both editing
   workers. `/coordinate` adds a tools-off planner with the spec overview;
   `/implement` starts the worker directly. The 240-second deadline includes
   planning. Measure planner admission, actual worker starts, developer test
   use, independent acceptance, and model usage by role. Stockroom has already
   informed calibration and is no longer a holdout.
   The [route calibration](../results/2026-12-12_ocelot_shell_interpretation.md#stockroom-route-calibration-direct-versus-planned)
   verified 2/2 planned builds and 1/2 direct. Planning was slower and used
   more reported model tokens in the sole jointly verified pair. The seeded
   order put direct first both times; explicitly counterbalance the next
   comparison and use an unseen task before drawing a planning conclusion.
   Freeze the follow-up before authoring the task: reuse the same two
   candidates with `--counterbalance --repeats 2 --timeout 240`. Change only
   the fixture and arm ordering. Compare final delivery and planner/worker
   usage, with paired elapsed time only for jointly verified builds.
   [Course Enrollment v1](../../evaluation/reference_build/course-enrollment-v1/SPEC.md)
   is the new task: both CLI views share allocation rules for prerequisites,
   preference rounds, slot conflicts, and limited seats. Its independent
   verifier passes all six groups on the reference.
   The [counterbalanced results](../results/2026-12-12_ocelot_shell_interpretation.md#counterbalanced-planning-comparison-course-enrollment-v1)
   verified 2/2 direct builds and 0/2 planned. Both planned workers passed
   their own developer suites but missed different CLI contracts. This
   reverses the Stockroom result, with no jointly verified pair for timing.
   Retain both task outcomes; do not treat planning as a qualified default.
7. **Calibrate planner-to-worker context continuity.** The [Course Enrollment
   continuity matrix](../../evaluation/reference_build/course-enrollment-v1/matrix.continuity.json)
   compares a fresh worker session with an eligible fork of the planner's
   session. Both arms keep the same model, planner, sandboxed developer tests,
   180,224-token context limit, and 240-second deadline. Counterbalance two
   pairs. Record actual fork requests and session IDs, acceptance, planner and
   worker usage, and cache counters without assuming a fork reuses backend KV.
   The [continuity comparison](../results/2026-12-12_ocelot_shell_interpretation.md#course-enrollment-context-continuity-fresh-versus-forked-worker)
   verified 1/2 forked builds and 0/2 fresh builds. The other forked worker
   stopped without a tool call after claiming it lacked workspace access.
   First-step cache-read counts were identical across arms. Capture the
   effective tool catalog at the fork boundary before attributing the
   no-edit failure or recommending a fork default.
   The benchmark's developer-test setup replaced the coordinator's MCP
   server map, dropping `ozagia_checks_dev_plan_tests` while the worker
   brief still advertised it. The runner now preserves both servers. Keep
   pre-fix trace results separate from any rerun with the corrected catalog.
   The [pre-fix request trace](../results/2026-12-12_ocelot_shell_interpretation.md#provider-request-trace-before-the-catalog-fix)
   showed the same file and developer test tools on both arms, with the test
   planning tool missing in all four runs. All workers called tools in the
   traced rerun. The [corrected trace](../results/2026-12-12_ocelot_shell_interpretation.md#provider-request-trace-after-the-catalog-fix)
   confirmed matching catalogs and use of both test tools by all four
   workers. Fresh workers verified 2/2 and forked workers 0/2; both forked
   workers implemented code but missed acceptance requirements. Keep the
   original no-edit cause unresolved. The three samples do not qualify a
   fork default or establish a backend prefill saving.
8. **Expand the model and harness matrix after calibration.** Compare models
   under one fixed route and harnesses on one fixed model. Keep hosted runs and
   other live evaluations behind explicit operator opt-in.
   The [fixed-model Course Enrollment matrix](../../evaluation/reference_build/course-enrollment-v1/matrix.harness.json)
   compares direct OpenCode with Ozagia `/implement` in two counterbalanced
   pairs. Both use local Qwen4, the same sandboxed developer test runner, and
   a 240-second deadline. Ozagia also provides its normal worker brief and
   graph-linked test planning, so treat this as a whole-route comparison.
   The [fixed-model results](../results/2026-12-12_ocelot_shell_interpretation.md#fixed-model-harness-comparison-course-enrollment)
   verified 1/2 Ozagia builds and 0/2 direct OpenCode builds. All three failed
   builds passed their developer suites but rejected `student ID`. No pair
   jointly verified. The remaining matrix item is a fixed-route model
   comparison; hosted runs still need explicit operator opt-in.
   Start with the [Qwen4 versus Sol matrix](../../evaluation/reference_build/course-enrollment-v1/matrix.models.json)
   on `/implement`, with two counterbalanced pairs, the same sandboxed
   developer test setup and a 240-second deadline per run. Course Enrollment
   is a calibration fixture; the comparison varies the configured model and
   provider together. Record independent acceptance, test use and reported
   usage; compare delivery time only for jointly verified pairs. This run
   included two approved hosted Sol attempts. The [fixed-route results](../results/2026-12-12_ocelot_shell_interpretation.md#fixed-route-model-comparison-qwen4-versus-gpt-62-sol)
   verified 2/2 Sol builds and 1/2 Qwen4 builds. Sol used fewer worker steps
   but took 47.719 seconds longer in the only jointly verified pair. The
   second Qwen4 run timed out and failed the `student ID` checks. The next
   [model matrix](../../evaluation/reference_build/course-enrollment-v1/matrix.models-luna.json)
   pairs hosted GPT-6 Luna with new local Qwen4 runs under the same route,
   developer test access, deadline, and counterbalancing. Use the new pairs
   for timing and delivery comparisons; the Sol pairs remain separate.
   The [Luna results](../results/2026-12-12_ocelot_shell_interpretation.md#fixed-route-model-comparison-qwen4-versus-gpt-6-luna)
   verified 2/2 Luna builds and 1/2 Qwen4 builds. Luna used four fewer worker
   steps and took 7.471 seconds longer in the only jointly verified pair.
   The other Qwen4 build again failed the `student ID` checks. A direct
   Sol–Luna comparison and held-out confirmation remain open.

   ```sh
   OZAGIA_EVAL_LIVE=1 python -m ozagia.eval.reference_build \
     --case evaluation/reference_build/course-enrollment-v1 \
     --matrix evaluation/reference_build/course-enrollment-v1/matrix.models.json \
     --out "$OUTPUT" --repeats 2 --counterbalance --timeout 240 --live
   ```

9. **Verify each public behavior independently.** The [Enrollment repair
   comparison](../results/2026-12-12_ocelot_shell_interpretation.md#runnable-public-example-for-enrollment-student-lookup)
   repaired CLI argument handling in both arms, but all four artifacts still
   failed complete-input validation. The original CLI error had masked that
   failure. Reuse test planning and execution to track separate evidence for
   each behavior and refresh it after relevant edits. A passing example
   establishes only the behavior it exercises.
   The [validation follow-up](../results/2026-12-12_ocelot_shell_interpretation.md#separate-check-for-full-request-validation)
   repaired the remaining defect in all four runs. One treatment confirmed
   the fix through the public check; the other ran it only before editing
   and hit the cap. Track which behavior was checked and on which workspace
   version before treating it as verified in the worker report.
   A [live coordinator probe](../results/2026-12-12_ocelot_shell_interpretation.md#live-coordinator-completion-probe)
   repaired the defect and produced passing receipts on the final workspace.
   The earlier shell denial still left the attempt at **Needs review**, and
   no follow-up ran. Live qualification of the follow-up still needs a run
   that reaches completion with missing evidence and remaining allowance.
   Subsequent probes also did not reach that state: one ran tests despite a
   deferral request, and the edit-only probe passed independent acceptance
   but stalled before reporting. The controlled handoff in the same results
   supplied the edit and a real initial report with no receipt. Qwen4 resumed
   in the same session, ran the missing test, and closed the evidence gap;
   independent acceptance passed 6/6. This verifies the continuation path,
   while natural trigger frequency and matched delivery benefit remain open.
   In the [matched probe with the bug still present](../results/2026-12-12_ocelot_shell_interpretation.md#controlled-follow-up-versus-review-only),
   both continuations ran the missing test and found the failure, but spent
   the eight-step allowance without editing. Both arms verified 0/2. Keep
   evidence recovery distinct from code repair; a repair-budget comparison
   must use a baseline with equivalent repair opportunity.
   The [matched source-context probe](../results/2026-12-12_ocelot_shell_interpretation.md#matched-repair-allowance-with-focused-source-context)
   gave both arms the same failure output and eight-step repair allowance.
   Manually selected source excerpts led to 2/2 independently verified
   repairs with fresh receipts versus 0/2 with failure output alone. Next
   test whether existing test links and source-evidence helpers can select
   useful excerpts from the final workspace without fixture-specific paths.
   The [declaration-based prototype](../results/2026-12-12_ocelot_shell_interpretation.md#source-context-selected-from-test-declarations)
   verified 0/2 in both arms. It found the CLI boundary but selected the
   wrong validator. Before production use, test whether source selection
   anchored to symbols called at that boundary improves retrieval. Keep
   targeted receipts separate from broader regression coverage: one run
   was Reported with a fresh targeted receipt but passed only 2/6 independent
   groups.
   A [one-hop direct-import probe](../results/2026-12-12_ocelot_shell_interpretation.md#source-context-anchored-to-direct-imports)
   retrieved the intended request validator in both runs. Independent
   acceptance passed 1/2 with the symbol anchor and 2/2 with word overlap;
   one run per arm combined acceptance and a fresh passing receipt.
   Keep this benchmark-only and use an unseen task to evaluate retrieval
   and receipt completion before changing the production default.

[HarnessFlow](https://arxiv.org/abs/2611.06254) keeps executable candidates,
their parent links, validation outcomes, and traces so later experiments can
refine older candidates. [HarnessTax](https://arxiv.org/abs/2612.05657) supplies
the matched-model comparison and overhead-accounting discipline. Whole-build
specification and verifier design draw from [E2E-SWE](https://arxiv.org/html/2609.38335).

1. Retain Workboard and Release Plan as development fixtures for estimating
   repeat variance and diagnosing delivery failures. Score end-to-end delivery
   independently of agent reports.
2. Use the matrix as a lineage record: each changed candidate has a unique ID,
   an earlier parent and a testable hypothesis. Keep successful and failed
   outputs. Begin with one mechanism per comparison, such as a planner-model
   change or a tighter worker tool profile. A multi-change candidate can be
   evaluated as a bundle; it cannot establish the independent value of each
   change.
3. Choose refinements on development evidence. Reserve a separately authored,
   unseen build for the frozen candidate comparison. Extra tests on Workboard
   can validate Workboard but cannot show that the harness generalizes. The
   current runner has no autonomous candidate proposer or promotion rule.
4. Track qualification and search spend separately from execution, include
   failed candidates, and base amortization on measured paired differences.
   Add automated tree selection only after enough repeated runs to distinguish
   ordinary variance from a useful refinement. Keep search outside user-task
   execution and authorization.

## Separate delivery failures from worker behavior

The [Workboard matrix](../results/workboard_qwen4_matrix_2026-12-11.md) recorded
zero verified deliveries in the opening twelve builds. One candidate passed all
four product checks and exceeded the developer-suite deadline. Preserve the
deadline. Report planner stop, worker start, product behavior, migration,
developer-suite runtime and delivery verdict per attempt.

Before a new comparison, verify the clean reference and known regressions inside
the exact sandbox. Check interpreter aliases, fixtures and timeouts. Pin the
verifier digest and retain raw and rescored rows under different IDs. Use paired
cost claims only for paired verified outcomes, with failure counts and total spend
alongside them. Reserve an unseen project for confirmation.
