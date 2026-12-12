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
observed two fork requests and no fully verified builds.

[HarnessFlow](https://arxiv.org/abs/2611.06254) keeps executable candidates,
their parent links, validation outcomes, and traces so later experiments can
refine older candidates. [HarnessTax](https://arxiv.org/abs/2612.05657) supplies
the matched-model comparison and overhead-accounting discipline. Whole-build
specification and verifier design draw from [E2E-SWE](https://arxiv.org/html/2609.38335).

1. Establish the reference and measure repeat variance on the same model and
   route. Then compare models under the same route and harnesses on the same
   model. Score end-to-end delivery independently of agent reports.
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
