# Cart-pendulum candidate: source convention audit

Date: 2026-12-03. Status: **prompt corrected; independent human review still
required before preregistration**.

The official MIT OCW [Recitation 8 cart-and-pendulum notes] explicitly choose
the rod angle as clockwise-positive from the downward vertical and derive the
kinetic-energy cross term with positive sign. The [PSet 10 solution] says the
rod is at static equilibrium when hanging straight down and uses the PSet 6
kinetic energy; it also explicitly says PSet 10 Problem 1 uses PSet 6 Problem
1's results.

The candidate's prior Phase 1 prompt said counterclockwise-positive, while its
expected kinetic energy, mass-matrix coupling and signed mode ratios used the
clockwise-positive convention. That was an actual prompt/oracle inconsistency.
The frozen Phase 1 prompt now says clockwise-positive. Phase 2 depends on the
Phase 1 continuation note and therefore retains the corrected convention
through that saved state. The energy, equations and matrices in the candidate
card already used the clockwise-positive signs; their numeric mode results do
not need recalculation. Reversing the angular coordinate would negate the
cross terms and angular mode components while leaving frequencies unchanged.

The earlier blind model-agent review predates the prompt correction. Keep it as
historical evidence, but do not treat it as independent review of the corrected
candidate. Recheck the prompt hashes and obtain fresh human review before
canonical preregistration or any model dispatch. No model or canonical journal
was used for this audit.

[Recitation 8 cart-and-pendulum notes]: https://ocw.mit.edu/courses/2-003sc-engineering-dynamics-fall-2011/180785b4c12d502ff69d08f46f0d9302_MIT2_003SCF11_rec8notes1.pdf
[PSet 10 solution]: https://ocw.mit.edu/courses/2-003sc-engineering-dynamics-fall-2011/d90a6d5c2abe51c09cb6e67e2dc27da9_MIT2_003SCF11_pset10Sol.pdf
