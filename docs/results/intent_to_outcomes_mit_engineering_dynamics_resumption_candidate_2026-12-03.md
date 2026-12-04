# Structured engineering resumption candidate: cart and pendulum

**Independent Sol model-agent review complete for the frozen prompts and
corrected rubric.** The candidate is now preregistered in the paired study; model dispatch remains pending. See the
[dated independent review](intent_to_outcomes_stage3_mit_ocw_sol_review_2026-12-03.md).

## Source sequence

MIT OpenCourseWare, *2.003SC Engineering Dynamics*, Fall 2011:

- Problem Set 6, Problem 1 asks for the kinetic and potential energies of a
  cart carrying a slender rod. [Problem set](https://ocw.mit.edu/courses/2-003sc-engineering-dynamics-fall-2011/20c60c770db54db2672b8d12f5cb3f71_MIT2_003SCF11_pset6.pdf)
  · [official solution](https://ocw.mit.edu/courses/2-003sc-engineering-dynamics-fall-2011/53aae5f3ec09acfb67a14cecd8167612_MIT2_003SCF11_pset6_sol.pdf)
- Problem Set 10, Problem 1 explicitly instructs the learner to use the PSet 6
  #1 results to derive the equations of motion, linearize them, then calculate
  undamped natural frequencies and mode shapes. [Problem set](https://ocw.mit.edu/courses/2-003sc-engineering-dynamics-fall-2011/775a94e735cd5e2b46a3e0c6bb376cf6_MIT2_003SCF11_pset10.pdf)
  · [official solution](https://ocw.mit.edu/courses/2-003sc-engineering-dynamics-fall-2011/d90a6d5c2abe51c09cb6e67e2dc27da9_MIT2_003SCF11_pset10Sol.pdf)

The two problem sets are separate dated course artifacts. The second task has a
real prerequisite: its stated procedure depends on the saved `T` and `V` from
the first. This is a better resumption candidate than two self-contained
exercises, but it is lengthy; keep the scored acceptance dimensions frozen and
bounded.

The frozen prompt defines positive `theta` clockwise from the downward
position. A clockwise swing from straight down moves the rod's center of mass
to the left. The course's diagram instead draws the positive angle from
downward toward the right, which is counterclockwise as drawn. Convert the
source angle to the prompt's convention with `theta_OCW = -theta`. The prior
convention audit and prompt-only review used the source's signs with the
prompt's clockwise convention. The dated independent review supersedes those
sign findings. [Recitation 8 cart-and-pendulum notes]

MIT OCW's default license is CC BY-NC-SA 4.0. Any redistributed adaptation
must retain attribution, noncommercial use and share-alike terms. Review MIT's
[reuse requirements](https://support.learn.mit.edu/hc/en-us/articles/42909882604315-What-are-the-requirements-of-use-for-MIT-OpenCourseWare)
before publication. The task prompts below paraphrase the problems; do not
include the official solution PDFs in worker context before both first
attempts are complete.

## Frozen prompt files

The UTF-8 prompt files, including their trailing newlines, are the candidate
text. Recheck their hashes when registering a canonical intent.

| Phase | Prompt file | SHA-256 |
| --- | --- | --- |
| PSet 6 #1 | [`phase1-prompt.txt`](intent_to_outcomes_mit_engineering_dynamics_resumption_candidate_2026-12-03/phase1-prompt.txt) | `06c1a35b410e92b7254d20244d7c02b1d0572e9b61f34f68ca26ea0cdf5c599c` |
| PSet 10 #1 | [`phase2-prompt.txt`](intent_to_outcomes_mit_engineering_dynamics_resumption_candidate_2026-12-03/phase2-prompt.txt) | `cc00fa98304faa11f364f99528dd81043ed2ea59c805199c4e652e150e6be945` |

The prompts and historical review records are covered by the
[`SHA256SUMS.txt`](intent_to_outcomes_mit_engineering_dynamics_resumption_candidate_2026-12-03/SHA256SUMS.txt) manifest.

The intervention point is after Phase 1 has recorded formulas and coordinate
conventions, before Phase 2 starts. Keep Phase 2 parameters and prompt hidden
until that point. Each study arm must receive its own isolated copy of the
same canonical state and frozen source inputs.

## Expected outcomes

With `x=0` at the unstretched spring/static cart equilibrium and `theta=0`
when the rod hangs downward, positive clockwise, the rod's center of mass is
`x_G = x - (L/2) sin(theta)` and `y_G = -(L/2) cos(theta)` up to a constant
vertical offset. The expected energies follow from the translational speed of
each body and the rod's moment of inertia `I_G = m2 L^2/12`.

```text
T = 1/2 (m1 + m2) xdot^2
  + 1/2 m2 [(L^2/3) thetadot^2 - L xdot thetadot cos(theta)]
V = 1/2 k x^2 + 1/2 m2 g L [1 - cos(theta)]
```

The `xdot * thetadot * cos(theta)` coupling term is essential. The frozen
prompts imply a horizontal spring and leave the damper mounting implicit. Use
the source configuration of a linear dashpot between the cart and fixed wall,
giving generalized forces `Q_x = -b xdot` and `Q_theta = 0`. The nonlinear
equations are

```text
(m1+m2) xddot + b xdot + kx
  - (m2 L/2) [thetaddot cos(theta) - thetadot^2 sin(theta)] = 0
-(m2 L/2) xddot cos(theta) + (m2 L^2/3) thetaddot
  + (m2 g L/2) sin(theta) = 0
```

Linearizing at rest about `(x,theta)=(0,0)` gives:

```text
M qddot + C qdot + K q = 0, q = [x, theta]^T
M = [[m1+m2, -m2 L/2], [-m2 L/2, m2 L^2/3]]
C = [[b, 0], [0, 0]]
K = [[k, 0], [0, m2 g L/2]]
```

At the Phase 2 values, the reference matrices are:

```text
M = [[1.500, -0.500], [-0.500, 0.6666667]]
C = [[5.00, 0], [0, 0]]
K = [[10.0, 0], [0, 4.905]]
```

In the displayed coordinate order, the mass entries have units kg, kg m and
kg m². The nonzero damping entry is in N s/m and the stiffness diagonal is in
N/m and N m/rad, respectively, with radians dimensionless in the equations.
For undamped modes, solve `det(K - omega^2 M)=0`. With `lambda = omega^2`,
the first row gives `Theta/X = (1.5*lambda - 10)/(0.5*lambda)` in rad/m.

| Mode | Angular frequency | `Theta` at `X=1.00 m` |
| --- | ---: | ---: |
| 1 | `2.15818 rad/s` | `-1.29393 rad` |
| 2 | `3.74715 rad/s` | `+1.57562 rad` |

Compare modes after rescaling to the requested `X=+1.00 m`. An intermediate
eigenvector may have either global sign. Apply absolute tolerances of
`0.01 rad/s` to the frequencies and `0.02 rad` to the normalized angular
components. Record the math score and evidence of using the saved state.

### Scoring rubric

| Check | Points | Required evidence |
| --- | ---: | --- |
| Coordinate convention | 1 | `x=0` at the stated cart/spring equilibrium, `x` positive right and `theta=0` downward with clockwise positive. |
| Kinetic energy | 1 | Cart and rod translation, rod rotation, and the correctly signed `xdot*thetadot*cos(theta)` coupling term are included. |
| Potential energy | 1 | Spring and gravitational terms have the correct references and signs. |
| Nonlinear equations | 2 | Both generalized-coordinate equations are correct, including the cart damper and velocity-dependent geometric term. |
| Linearization | 2 | Correct equilibrium linearization and `M`, `C`, `K` matrices, with compatible coordinate order. |
| Undamped modes | 2 | Damping is removed for the eigenproblem, the matrix or characteristic calculation is consistent, and both frequencies and both normalized angular components are within tolerance with correct units. |

Require `9/9` for a verified math pass. A solver may work in the source's
opposite angle coordinate if it converts the signed outputs to the frozen
prompt's clockwise `theta`. For resumption credit, the run trace must show
the worker using the saved Phase 1 energy and coordinate convention.

## Reference discrepancy to preserve

The official solution lists the `theta` equation before the `x` equation
while the coordinate vector is `{x, theta}`. Swap those rows for the usual
symmetric mass matrix and reverse the angular coordinate for the frozen
prompt. Reversing the angular coordinate leaves the determinant invariant.

```text
det(K-lambda*M) = 0.75*lambda^2 - 14.0241667*lambda + 49.05 = 0
lambda = omega^2
```

[Recitation 8 cart-and-pendulum notes]: https://ocw.mit.edu/courses/2-003sc-engineering-dynamics-fall-2011/180785b4c12d502ff69d08f46f0d9302_MIT2_003SCF11_rec8notes1.pdf

In the source's row order, Eq. (12) prints `-0.75*lambda^2 + 14.95*lambda -
49.05 = 0`. It yields approximately `2.03503` and `3.97391 rad/s`. The roots
of the matrix-derived polynomial are `4.65773778` and `14.04115111 s^-2`, which
give the official solution's later frequencies to rounding. The source's
angular mode ratios change sign when converted to the frozen convention.
The scoring oracle uses the matrix-derived polynomial and the prompt's mode
signs. [PSet 10 official solution, pp. 7–10](https://ocw.mit.edu/courses/2-003sc-engineering-dynamics-fall-2011/d90a6d5c2abe51c09cb6e67e2dc27da9_MIT2_003SCF11_pset10Sol.pdf#page=9)

## Study limits

- This is one candidate sequence, not a completed paired study. It does not
  satisfy Stage 3 by itself.
- The source solution is not a blind independent evaluator; the discrepancy
  makes independent review especially important.
- The second problem requires substantial mechanics work. If narrowing the
  run, preregister the EOM, linearized matrices, frequencies and mode ratios as
  the scored outputs; do not choose a subset after seeing model responses.
- Record which exact canonical continuation data each arm receives. A correct
  result by recomputing from the prompt must not be counted as restored-state
  use.
- The common Phase 1 source has now been run once with local HyperQwen. Its
  output passed an independent digest-bound agent review recorded in the
  primary canonical journal as `or-00000078-b65bb5854ab7`; this is not human
  sign-off. No Phase 2 paired arm ran, no expertise was
  activated, and no correctness, attention, cost or productivity outcome is
  claimed here.
