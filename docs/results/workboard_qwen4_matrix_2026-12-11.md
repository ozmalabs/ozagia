# Workboard v1: repeated local Qwen4 matrix

Three fresh checkouts per route, using `llama-cpp/qwen4-35b-a3b`, OpenCode
2.4.6, seed 47, and a 600-second cap per build. Direct OpenCode used the Ozagia
editing profile. Cache warmth was uncontrolled. The planned routes gave the
tools-off planner the public overview and the worker the full specification.

| Route | Verified builds | Checks passed by repeat (out of 5) | Build timeouts | Worker starts | Fork requests |
| --- | ---: | --- | ---: | ---: | ---: |
| Ozagia direct | 0/3 | 0, 0, 1 | 0 | 3 | 0 |
| Ozagia planned | 0/3 | 0, 0, 2 | 0 | 3 | 0 |
| Ozagia fork | 0/3 | 2, 0, 2 | 0 | 2 | 2 |
| Direct OpenCode | 0/3 | 3, 4, 0 | 2 | 3 | 0 |

The best candidate, direct OpenCode in repeat 2, passed all four product
behavior checks. Its submitted developer suite exceeded the verifier's
15-second delivery limit. No candidate passed delivery. Only that candidate
passed migration. In the fork arm, two workers started with a fork request
and exited successfully; neither candidate verified. In the other repeat,
the planner treated possible implementation rework as a scope boundary and
stopped before starting a worker. A recorded fork request is not a measure
of backend cache reuse.

The original verification logs surfaced a fixture defect: a submitted
developer suite invoked `python`, as specified, but the sandbox provided
only `python3`. All 12 retained checkouts were rescored with `python` mapped
to the sandbox's existing Python 3 interpreter and no changes to the
specification, checks, time limits, or candidate source. The table uses
those rescored outcomes; no check status changed.

No pair has two verified deliveries, so the matrix yields no paired delivery
timing or cost advantage. The partial scores describe these runs only. The
fork configuration also enables context-fit and handover handling, so this
comparison does not isolate the effect of the fork itself.

## Failure diagnosis

| Where it broke | Evidence | What to test next |
| --- | --- | --- |
| Planning and admission | `qwen4-fork-2` produced a valid one-worker plan but set a boundary for possible future rework. No code was attempted. | Test whether stating that normal iteration is in scope prevents the false stop while preserving genuine permission boundaries. |
| Tool denial and recovery | Every worker-started run logged at least one denied shell call. `qwen4-opencode-3` made 515 denied shell calls across 98 distinct input digests before timing out. The direct OpenCode arm does not use Ozagia's worker stall handler, which detects identical consecutive calls. | Test a denial-aware stop or recovery rule against the current behavior with identical permissions. Count denied calls, time to recovery, and verified outcomes. |
| Startup and basic writes | Six runs failed the initial seed operation, including the no-worker run. Examples include a CLI parser that accepted only `serve`, a syntax error, a generator used as a context manager, and a commit attempted without an active transaction. These upstream failures account for several red acceptance groups at once. | Give workers a bounded CLI startup/write smoke check. Compare the same model and route with and without its feedback. |
| Migration and invariants | Five other runs reached the import assertions and failed. Examples include unsorted items, a missing prerequisite during v1 round-trip, and a foreign-key failure. One run passed migration. | Give a worker a public-contract round-trip check after startup succeeds. Reserve the independent acceptance suite for final scoring. |
| Developer test delivery | `qwen4-opencode-2` passed all four independent behavior groups. With a diagnostic-only 80-second cap, its 75-test suite finished in 61.979 seconds with one error: the malformed-JSON test omitted a required argument to its own helper. Its HTTP tests close the listener and wait up to five seconds per test for the `serve_forever` thread, without calling `shutdown()`. Calling `shutdown()` before closing in a separate diagnostic process reduced the suite to 8.166 seconds; the same test error remained. | Record the last running test on timeout and separate test-runner errors from product assertion failures. Compare a verification-and-repair route with an unchanged baseline. |

The test teardown probe changed only the diagnostic process. It did not
change the retained checkout, acceptance rules, or matrix score. The
closest candidate still had a real delivery defect. These findings suggest
that the first useful ablation is runnable feedback and recovery under the
same permissions and budget; the current data cannot show whether it helps.

The retained OpenCode session adds intent evidence: **465 of the 515 denied
shell calls in `qwen4-opencode-3` contained `unittest`**. A typical request
was `python3 -m unittest discover -s tests 2>&1 | tail -40`. Other requests
included listing the checkout, checking the Python version, and importing
the package. These were attempts to inspect the workspace and verify the
deliverable the benchmark asked for. A denial counter can bound the wasted
time, but it cannot satisfy that verification intent. A cooperative route
should let the worker request the relevant project check, run it through
a scoped execution tool, and return the output to the same session.

## On-demand project-check pilot

In a separate one-repeat comparison, the worker with `verify_project` called
it 22 times: 10 smoke checks and 12 developer suite runs. The smoke result
progressed from a missing package, to a persistence mismatch, to a pass. The
developer suite progressed from no importable test directory to a 52-test
run with failures. The worker reached the 600-second cap and passed 2/5
acceptance groups. The guarded baseline stopped at the shell denial limit
and passed 0/5. Neither verified; one run per arm does not establish an
outcome advantage. The trace confirms same-session use and suggests tracking
repeated checks, inner test timeouts, and the most useful failure output.

## One post-build repair attempt

Three fresh runs per arm compared the guarded direct route with a smoke
check and one same-session repair after the initial build. Both arms used
local Qwen4, seed 47, the same restricted editing permissions, and the same
600-second budget. The check and repair shared that budget.

| Route | Checks passed by repeat (out of 5) | Full verification | Build-budget timeouts |
| --- | --- | --- | --- |
| Guarded direct | 4, 0, 3 | 0/3 | 1 |
| Post-build smoke and repair | 0, 2, 2 | 0/3 | 2 |

The first repair-arm build used the full budget before the smoke check.
In repeats 2 and 3, the developer suite produced actionable failures and
the worker started a repair; one repair completed and one timed out. The
best baseline passed all four product checks but failed its own developer
suite. No full build verified. There was no independent acceptance run
before repair, so these data do not identify which defects a repair fixed.
The comparison does show a constraint of delayed feedback: the build may
consume most or all of the time before the worker sees any test result.

## Matched test-capable interfaces

Three local Qwen4 runs per arm used the same editing profile, sandbox,
smoke and developer checks, seed 47, and 600-second cap. Both tools returned
the same bounded output. One tool accepted named checks with descriptions;
the other accepted fixed command strings. This comparison does not test
graph-based selection.

| Interface | Checks passed by repeat (out of 5) | Fully verified | Successful check calls by repeat |
| --- | --- | --- | --- |
| Named project checks | 5, 4, 5 | 2/3 | 35, 10, 10 |
| Fixed test commands | 5, 4, 0 | 1/3 | 12, 10, 0 |

No run hit the build cap. The command arm's third worker returned a plan and
asked whether to proceed, without implementing or requesting a check. Both
second-repeat builds rejected `dependencies` in a legacy item, although the
public contract retained that field. Their successful developer suites did
not catch this shared misunderstanding. This is a concrete candidate for
an explicit contract-linked regression case.

In the only pair where both builds verified, named checks took 571.967 s
versus 515.752 s for fixed commands (+56.215 s). The 2/3 versus 1/3 result
is descriptive: the single discordant pair was a premature stop, rather
than an observed failure of the command interface to provide test feedback.
The runs establish that both interfaces can support verified delivery.

## Legacy dependency check

Three fresh local Qwen4 builds per arm used the same public specification,
named smoke and developer checks, independent acceptance, seed 47, and
600-second build cap. The treatment added an on-demand public check for
preserving dependency links during version-0 import.

| Interface | Acceptance checks by repeat (out of 5) | Migration group passed | Fully verified artifacts | Build-budget timeouts |
| --- | --- | ---: | ---: | ---: |
| General checks | 3, 3, 3 | 2/3 | 0/3 | 3/3 |
| General checks plus legacy dependencies | 4, 5, 3 | 2/3 | 1/3 | 1/3 |

All three treatment workers requested the targeted check (2, 1, and 6
calls). In repeat 3 it reported that the import dropped the `publish` item's
dependency. The worker read the contract and edited `workboard/core.py`;
the next targeted run passed, and final independent migration acceptance
passed. This is observed diagnosis and repair in one trajectory. The
matched baseline also passed migration in repeat 3, and both arms passed
the migration group in 2/3 runs. The matrix therefore does not establish a
migration benefit across runs.

In repeat 1 the targeted check passed, but independent migration failed
because the import response returned items in the wrong order. The targeted
check answers the dependency-preservation question only. The one fully
verified artifact, treatment repeat 2, was captured at the build cap; the
worker did not finish before cancellation. No pair had two verified
artifacts, so there is no paired delivery-time comparison.

## Snapshot-order check

Three fresh local Qwen4 builds per arm used named checks including legacy
dependency preservation, seed 47, and a 600-second cap. The treatment added
`snapshot_order`, a public version-1 import/export check with no dependencies.
The independent acceptance suite was unchanged.

| Available checks | Acceptance checks by repeat (out of 5) | Migration group passed | Fully verified artifacts | Build-budget timeouts |
| --- | --- | ---: | ---: | ---: |
| General checks plus legacy dependencies | 5, 4, 3 | 1/3 | 1/3 | 1/3 |
| Same checks plus snapshot order | 3, 4, 4 | 1/3 | 0/3 | 1/3 |

Only treatment repeat 2 requested the ordering check, twice. Its first
call exposed a false cycle error on a dependency-free input. The worker
edited `workboard/store.py`, and the next check passed. This is an observed
repair of a defect exposed by the fixture, not an observed repair of wrong
ordering. The final build passed all four independent product checks, but
the worker reached the cap before delivering `README.md`.

Treatment repeat 3 never requested the ordering check and failed independent
migration on unsorted imported items. Availability did not ensure that the
worker selected the relevant check. The baseline's sole fully verified
artifact was also captured at the build cap. With migration at 1/3 in both
arms and no pair of verified artifacts, the matrix does not establish a
migration or delivery-time benefit from adding the check. A separate
intervention to evaluate is recommending checks from contract links when
the worker touches an operation, then observing whether it uses them.

## Contract-guided check selection

Three paired local Qwen4 runs used the same check catalog, operation-reporting
prompt, seed 47, 600-second cap, and independent verifier. Only the treatment
appended recommendations derived from the public operation-to-rule map.
Both arms depended on workers reporting scope in a check request.

| Interface | Acceptance checks by repeat (out of 5) | Migration passed | Fully verified builds | Build-budget timeouts |
| --- | --- | ---: | ---: | ---: |
| Same catalog and scope field, no recommendations | 1, 0, 2 | 0/3 | 0/3 | 3/3 |
| Contract-linked recommendations | 5, 3, 1 | 2/3 | 1/3 | 2/3 |

Guidance was delivered in two treatment runs (13 and 3 responses). Both
workers ran the two recommended checks and passed independent migration.
In repeat 1, a scoped smoke result recommended `snapshot_order`. The next
call ran it and found that version-1 import rejected the `state` field.
The check passed later in the same trajectory, and the build passed all
five acceptance groups in 446.156 seconds. The third treatment worker did
not report scope, received no recommendations, and failed migration.

The baseline in repeat 1 also independently selected `snapshot_order` and
turned its initial ordering failure into a pass, but failed the independent
migration group. The catalog already supported diagnosis without guidance.
Two of three baseline workers made at most one check request. With three
pairs and no pair in which both builds verified, these results support an
observed path from suggestion to useful feedback, not a delivery-time claim
or a reliable estimate of how much the recommendation improved outcomes.

## Inferred operation scope

Both arms recommended checks for reported scope. Only the treatment also
used recognized changed Python definitions when a check request omitted
scope. The catalog, prompt, verifier, seed 47, and 600-second cap matched.

| Scope source | Acceptance checks by repeat (out of 5) | Migration passed | Fully verified | Build-budget timeouts |
| --- | --- | ---: | ---: | ---: |
| Worker report only | 5, 5, 2 | 2/3 | 2/3 | 0/3 |
| Worker report plus inferred fallback | 5, 5, 4 | 3/3 | 2/3 | 0/3 |

The fallback delivered recommendations in all three treatment runs (8, 4,
and 7 responses). It was sometimes redundant: in repeat 1 both targeted
checks had already passed before the first inferred recommendation. In
repeat 2 the fallback surfaced both snapshot checks on an unscoped smoke
request before the worker ran them; a subsequent legacy check uncovered a
foreign-key failure and later passed. In repeat 3 the treatment passed
migration but failed HTTP startup. The baseline on that repeat passed both
public snapshot checks during development but failed independent migration
with a foreign-key error. Public check passes did not imply full contract
coverage or that the same behavior held at final verification.

Verified treatment builds took 220.719 s and 257.925 s versus 565.301 s
and 341.389 s for the matched baseline runs, observed differences of
−344.582 s and −83.464 s. The first baseline made 276 tool calls versus
60 in its paired treatment run. With two verified pairs and substantially
different trajectories, these differences are not a reliable estimate
of time saved by inference. Full verification tied at 2/3, while migration
passed one additional treatment build. This fixture-specific symbol
heuristic does not establish a general code-graph effect.

## Recommendations that account for passing checks

Both arms used inferred scope and recorded check results against workspace
fingerprints. Only the treatment acknowledged relevant checks that had
already passed on the same fingerprint instead of recommending them again.
Explicitly requested checks still ran in both arms.

| Guidance | Acceptance checks by repeat (out of 5) | Fully verified | Check calls | Same-check reruns on an unchanged fingerprint | Reruns after a pass on that fingerprint |
| --- | --- | ---: | ---: | ---: | ---: |
| Inferred scope | 5, 5, 5 | 3/3 | 51 | 3 | 1 |
| Inferred scope plus current pass evidence | 5, 4, 5 | 2/3 | 50 | 0 | 0 |

Treatment responses acknowledged current passes nine times across the three
runs (5, 3, and 1 responses). None of the six builds timed out. The single
baseline rerun after a same-fingerprint pass took 0.141 seconds of check
execution. The mechanism changed the guidance, but the observed opportunity
to avoid rerunning an already passing check was small; total check counts
were nearly identical. In the two verified pairs, treatment execution took
154.279 and 133.400 seconds longer. These are observed differences, not a
reliable estimate of the cost of remembering passes.

Treatment repeat 2 passed four groups but failed independent migration: a
legacy import into a populated database hit a foreign-key error. The public
legacy dependency check uses a fresh database, so its passing result does
not establish that replacing existing data works. The useful follow-up is
to distinguish the empty-database and replace-existing cases in the contract
evidence rather than relying on the current-pass label for a broader claim.

Follow-up on the retained checkout isolated the cause: replacement succeeded
with a dependency-free incoming item, even when the existing database held
dependent items. The importer sorted incoming items by ID and inserted each
item's dependency rows immediately. A prerequisite that sorted later was
therefore missing when SQLite checked the foreign key. A fresh-database
probe with a later-sorting prerequisite reproduced the error; the reference
passed both probes. Database population was not necessary for the failure.

## Forward-dependency check

Three local Qwen4 runs per arm used the same replacement check, inferred
scope, verifier, seed 47, and 600-second cap. The treatment also exposed
`legacy_forward_dependency`.

| Available checks | Acceptance checks by repeat (out of 5) | Migration passed | Fully verified artifacts | Build-budget timeouts |
| --- | --- | ---: | ---: | ---: |
| Legacy replacement | 2, 5, 5 | 2/3 | 2/3 | 1/3 |
| Legacy replacement plus forward dependency | 5, 4, 5 | 2/3 | 2/3 | 1/3 |

All three treatment workers ran the new check. All four calls passed; no
live run showed a failure-to-pass sequence on that check. One verified
treatment artifact was captured at the time cap. In the sole pair where
both builds verified, the treatment took 300.596 seconds longer. These
runs do not establish an acceptance or timing benefit from the added check.

Treatment repeat 2 passed the targeted check during development but failed
final migration. Rerunning the **same** targeted check on the retained
checkout reproduced the failure: the final validator checked dependency
references against an `item_ids` set it never populated. This was stale
passing evidence after further edits, rather than a gap in the public
fixture. It motivates testing a completion-time check for stale evidence
separately from offering the check during implementation.

## Completion-time rechecks

Three paired local Qwen4 runs used the same public checks, guidance,
independent verifier, seed 47, and 600-second cap. The treatment refreshed
stale passing contract evidence after a successful worker turn, with one
same-session repair available if a refreshed check failed.

| Route | Acceptance checks by repeat (out of 5) | Migration passed | Fully verified artifacts | Build-budget timeouts |
| --- | --- | ---: | ---: | ---: |
| Checks during implementation only | 5, 5, 5 | 3/3 | 3/3 | 1/3 |
| Plus completion-time rechecks | 0, 5, 4 | 2/3 | 1/3 | 1/3 |

The first treatment run timed out before the recheck could start. The
other two refreshed seven checks in total, all passing, with 1.027 seconds
of recorded check execution. Neither triggered a repair. The third
treatment run passed migration but failed HTTP startup, outside the scope
of the refreshed snapshot checks. The third baseline artifact verified
despite being captured at the time cap.

In the only verified pair the treatment took 60.180 seconds longer overall,
while its three completion checks took 0.461 seconds. The overall difference
is not a measure of recheck overhead. The earlier replay confirmed that the
mechanism can catch the known stale-evidence regression, but this matrix
did not observe such a regression in a recheck and does not establish a
repair or delivery benefit. A controlled post-pass regression would exercise
the repair path directly, alongside separate whole-build measurements.

## Controlled recovery from a stale pass

All six local Qwen4 runs started from the same regressed workspace fingerprint.
The fixture recorded a real pass, then introduced legacy dependency loss. A
completion recheck detected the loss in setup for both arms. All workers were
told that a regression had occurred and had the same on-demand checks and
180-second repair budget. Only the feedback arm received the failure output
up front. Final targeted and independent checks ran after the repair turn.

| Repair prompt | Targeted regression cleared | Fully verified artifacts | Worker finished with a verified artifact |
| --- | ---: | ---: | ---: |
| Regression notice only | 1/3 | 1/3 | 1/3 |
| Regression notice plus recheck output | 3/3 | 3/3 | 2/3 |

The feedback arm repaired the fault in all three retained checkouts; in
repeat 3 the repaired artifact verified after the worker was cancelled at
the cap. In the notice-only arm, repeat 2 timed out with the injected line
still present. Repeat 3 finished and reported a repair to duplicate-ID
error handling, but the injected line remained and both final migration
checks failed. The targeted evidence distinguished the actual regression
from a different issue the worker chose to fix.

Both workers finished and verified in repeat 1: 58.586 seconds with feedback
versus 19.977 seconds without it (+38.609 seconds). There is no speed benefit
in that pair. The recovery difference is measured for this one injected
fault and three pairs; it does not establish how often completion rechecks
help greenfield builds or other regressions.

Local artifacts:

- Original matrix and trajectories: `/tmp/opencode/workboard-qwen4-matrix.d4QXBA/run/report.json`
- Sandbox-corrected verification: `/tmp/opencode/workboard-recheck.nKtPDb/report.json`
- Unmodified developer suite under a diagnostic cap: `/tmp/opencode/workboard-suite-diagnosis.zTxyDf/suite.log`
- Developer suite teardown probe: `/tmp/opencode/workboard-cleanup-probe.ozpFsr/cleanup.log`
- On-demand project-check pilot: `/tmp/opencode/workboard-project-checks.ETi4UN/run/report.json`
- Post-build repair matrix: `/tmp/opencode/workboard-repair-matrix.KQALsR/run/report.json`
- Matched test-capable interfaces: `/tmp/opencode/workboard-test-capable.tyHsQ5/run/report.json`
- Legacy dependency check matrix: `/tmp/opencode/workboard-legacy-check.1QMqfv/run/report.json`
- Snapshot-order check matrix: `/tmp/opencode/workboard-snapshot-order.b2086f/run/report.json`
- Contract-guidance matrix: `/tmp/opencode/workboard-contract-guidance.P7CZyh/run/report.json`
- Inferred-scope matrix: `/tmp/opencode/workboard-inferred-scope.VtD3zG/run/report.json`
- Current-evidence matrix and per-run check logs: `/tmp/opencode/workboard-current-evidence.VXSMGL/run/report.json`
- Forward-dependency matrix: `/tmp/opencode/workboard-forward-dependency.MQeaWA/run/report.json`
- Completion-recheck matrix: `/tmp/opencode/workboard-completion-recheck.lnxGIb/run/report.json`
- Controlled recovery matrix: `/tmp/opencode/workboard-recovery-probe.JppMiL/run/report.json`
