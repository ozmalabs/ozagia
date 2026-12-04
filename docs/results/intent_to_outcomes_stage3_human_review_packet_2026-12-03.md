# Stage 3 structured-learning candidate review packet

**Independent Sol model-agent review complete on 2026-12-03.** Canonical
preregistration remains open. The human reviewer fields below remain blank.
See the [dated model-agent review](intent_to_outcomes_stage3_mit_ocw_sol_review_2026-12-03.md).

This packet records the exact frozen prompts and source links for both
candidates. The dated review supersedes the earlier cart-pendulum convention
findings and documents the oracle corrections.

## Candidate A: angular kinematics

- Source: MIT OCW 8.01SC, Fall 2016, Worked Example 10.3, [Angular Position
  from Angular Acceleration](https://ocw.mit.edu/courses/8-01sc-classical-mechanics-fall-2016/pages/week-3-circular-motion/10-3-worked-example-angular-position-from-angular-acceleration/).
- Candidate card: [angular-kinematics resumption candidate](intent_to_outcomes_mit_ocw_resumption_candidate_2026-12-03.md).
- Exact prompts: `phase1-prompt.txt`, SHA-256
  `7c0402e68afb3f4997c79bd2408da48af2ed1248666f97e0a86340ce6aa168a4`; and
  `phase2-prompt.txt`, SHA-256
  `43510d0d283baa242dd39fa26ca1bacc4320044ac4c3df5ab38fc0b3d069495a`.
- Review: confirm the paraphrase matches the named exercise; independently
  derive the expected formulas and numeric answers; assess units and
  tolerances; confirm Phase 2 depends on information carried from Phase 1;
  check source and license fit for the intended internal study.
- Known caveat: the source page links to a worked-solution video. Keep the
  source and video hidden from the worker before its first attempt. The
  corrected oracle distinguishes signed arc displacement from distance after
  a change of direction.

## Candidate B: cart-pendulum dynamics

- Source: MIT OCW 2.003SC, Fall 2011, PSet 6 #1 followed by PSet 10 #1. The
  [PSet 10 solution](https://ocw.mit.edu/courses/2-003sc-engineering-dynamics-fall-2011/d90a6d5c2abe51c09cb6e67e2dc27da9_MIT2_003SCF11_pset10Sol.pdf)
  explicitly depends on the earlier energy derivation.
- Candidate card: [cart-pendulum resumption candidate](intent_to_outcomes_mit_engineering_dynamics_resumption_candidate_2026-12-03.md).
- Exact prompts: `phase1-prompt.txt`, SHA-256
  `06c1a35b410e92b7254d20244d7c02b1d0572e9b61f34f68ca26ea0cdf5c599c`; and
  `phase2-prompt.txt`, SHA-256
  `cc00fa98304faa11f364f99528dd81043ed2ea59c805199c4e652e150e6be945`.
- Review: confirm the clockwise-positive angle convention and source fit;
  independently derive/check the energy expressions, linearized matrices,
  frequencies, mode ratios and tolerances; adjudicate the official solution's
  printed characteristic-polynomial coefficient against its own matrices and
  final frequencies; confirm the discrepancy is clearly bounded in the
  scoring rubric; check license fit.
- The official solution uses the opposite angle
  convention, and its printed characteristic polynomial disagrees with its
  own matrices and reported roots. The candidate oracle uses the frozen
  clockwise angle and the matrix-derived polynomial.

## Reviewer record

Complete one record per candidate. A human reviewer should provide their name
or role, date, and concise reasoning for each decision. An unanswered field
does not count as approval.

| Candidate | Reviewer / date | Source and prompt fit | Expected answer and rubric | License / use fit | Decision and required changes |
| --- | --- | --- | --- | --- | --- |
| Angular kinematics | Pending | Pending | Pending | Pending | Pending |
| Cart-pendulum dynamics | Pending | Pending | Pending | Pending | Pending |

Preregistration must freeze the candidate inputs, scoring rubric, isolated
baseline/with-expertise arms, continuation payload, randomization,
measurements and cost treatment. The separate exact TTY gate still applies
before expertise activation or live dispatch.
