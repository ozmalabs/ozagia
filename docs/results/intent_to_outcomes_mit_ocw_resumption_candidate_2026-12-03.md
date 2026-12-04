# Structured learning resumption candidate: angular kinematics

**Independent Sol model-agent review complete for the frozen prompts and
corrected rubric.** The candidate is now preregistered in the paired study; model dispatch remains pending. See the
[dated independent review](intent_to_outcomes_stage3_mit_ocw_sol_review_2026-12-03.md).

## Source and fit

- Source: MIT OpenCourseWare, *8.01SC Classical Mechanics*, Fall 2016,
  Week 3, Worked Example 10.3, [Angular Position from Angular Acceleration](https://ocw.mit.edu/courses/8-01sc-classical-mechanics-fall-2016/pages/week-3-circular-motion/10-3-worked-example-angular-position-from-angular-acceleration/).
- The source asks for angular position and arc length from a time-varying
  angular acceleration, radius and initial tangential velocity. It is a stable
  course/version/example reference.
- The OCW page links to a worked-solution video. Keep the source page and video
  out of the worker context through the first attempt. The [earlier blind
  model-agent review](intent_to_outcomes_mit_ocw_resumption_candidate_2026-12-03/independent-review-2026-12-03.md)
  confirmed the derivation on the interval evaluated in Phase 2. The Sol
  review also checked the unrestricted Phase 1 distance formula.
- MIT OCW content is CC BY-NC-SA 4.0. Any redistribution of adapted task
  materials must preserve attribution, noncommercial use and share-alike terms.
  This card paraphrases the task and does not copy the source solution. Review
  MIT's current [reuse requirements](https://support.learn.mit.edu/hc/en-us/articles/42909882604315-What-are-the-requirements-of-use-for-MIT-OpenCourseWare)
  before publishing or redistributing artifacts. This is an inference-time
  study candidate, not training data.

## Frozen two-phase task draft

This is the proposed sequence, not yet a canonical intent. The UTF-8 prompt
files with trailing newlines are the frozen text for source review; verify
their hashes again when registering a canonical intent.

| Phase | Prompt file | SHA-256 |
| --- | --- | --- |
| 1 | [`phase1-prompt.txt`](intent_to_outcomes_mit_ocw_resumption_candidate_2026-12-03/phase1-prompt.txt) | `7c0402e68afb3f4997c79bd2408da48af2ed1248666f97e0a86340ce6aa168a4` |
| 2 | [`phase2-prompt.txt`](intent_to_outcomes_mit_ocw_resumption_candidate_2026-12-03/phase2-prompt.txt) | `43510d0d283baa242dd39fa26ca1bacc4320044ac4c3df5ab38fc0b3d069495a` |

The prompts and blind review record are also covered by the
[`SHA256SUMS.txt`](intent_to_outcomes_mit_ocw_resumption_candidate_2026-12-03/SHA256SUMS.txt) manifest.

### Phase 1: derive and save a continuation state

See the exact prompt text in [`phase1-prompt.txt`](intent_to_outcomes_mit_ocw_resumption_candidate_2026-12-03/phase1-prompt.txt).

The continuation note must retain the formulas, initial conditions, parameter
mapping and units. The interruption is recorded after Phase 1 and before any
time-specific evaluation. No answer key is shown to the worker.

### Phase 2: resume from the saved state

See the exact prompt text in [`phase2-prompt.txt`](intent_to_outcomes_mit_ocw_resumption_candidate_2026-12-03/phase2-prompt.txt).

The follow-up deliberately omits the parameter values and definitions. It
tests whether the worker's restored canonical context supplies the useful
continuation state. It remains possible to reconstruct the answer from the
source or general knowledge, so success alone is not proof of resumption; the
study must record which exact continuation evidence was delivered to each arm.

## Independently derived expected outcomes

Integrating `alpha(t)` and using `omega(0) = v0/r` gives the following
expressions. `d(t)` denotes signed displacement along the circle and `s(t)`
denotes total distance traveled.

```text
omega(t) = v0/r + A*t/r - B*t^2/(2*r)
theta(t) = theta0 + v0*t/r + A*t^2/(2*r) - B*t^3/(6*r)
d(t)     = r*(theta(t) - theta0)
         = v0*t + A*t^2/2 - B*t^3/6
s(t)     = integral from 0 to t of abs(v0 + A*u - B*u^2/2) du
```

The MIT worked example defines its arc quantity as signed `d(t)`. For the
positive constants in the frozen prompt, the particle moves forward until
`t_turn = (A + sqrt(A^2 + 2*B*v0))/B`. Thus `s(t) = d(t)` through `t_turn`, and
`s(t) = 2*d(t_turn) - d(t)` afterward. Either the speed integral or the
equivalent piecewise expression satisfies the symbolic distance criterion.

At `t = 4.00 s`, using the frozen constants:

| Quantity | Expected value | Acceptance |
| --- | ---: | --- |
| `omega(4)` | `10.30 rad/s` | Absolute error at most `0.05 rad/s` |
| `theta(4)` | `26.0333 rad` | Absolute error at most `0.05 rad` |
| `s(4)` | `51.4667 m` | Absolute error at most `0.10 m` |

Phase 1 requires correct integration constants and a continuation note with
the values and meanings of `r` (radius, m), `A` (initial tangential acceleration,
m/s²), `B` (positive rate of decrease of tangential acceleration, m/s³), `v0`
(initial tangential velocity, m/s) and `theta0` (initial angular position,
rad). Phase 2 requires correct substitutions, units and agreement between
the direct arc calculation and `r*(theta - theta0)`. The tangential velocity
is positive throughout `0 <= t <= 4.00 s`, so the signed and traveled arcs
agree on this interval.

```text
omega(4) = 3/2 + 6*4/2 - 0.8*4^2/(2*2) = 10.30 rad/s
theta(4) = 0.3 + 3*4/2 + 6*4^2/(2*2) - 0.8*4^3/(6*2)
         = 26.0333 rad
s(4)     = 2*(26.0333 - 0.3) = 51.4667 m
```

## Study boundaries and prerequisites

- This single source is one candidate case, not the two independent held-out
  cases required for the Stage 3 exit.
- The worked-example source includes its solution. Use the independently
  checked rubric to score the worker's output and record the continuation
  evidence separately from mathematical correctness.
- The later arithmetic is modest. Preserve the source parameters in Phase 1,
  omit them from Phase 2, and record the exact return-to-work payload for each
  arm so a correct recomputation cannot be mislabeled as context restoration.
- Use isolated intent snapshots with the same frozen inputs and acceptance
  rubric for both arms. Do not expose the source solution before each first
  attempt. Record authoring, interruption, recovery, corrections, elapsed time
  and directly observed operator attention separately.
- Before dispatch, define attribution and permitted internal use for the
  intended setting; do not redistribute the adapted prompt or solution outside
  the applicable license terms.
- The common Phase 1 source has now been run once successfully with local
  HyperQwen; an earlier capped call failed. Its output passed an independent
  digest-bound agent review recorded in the primary canonical journal as
  `or-00000077-f5659072eec4`; this is not human sign-off.
  No Phase 2 paired arm ran, no expertise was activated, and no outcome,
  attention, cost or productivity claim is made by this candidate card.
