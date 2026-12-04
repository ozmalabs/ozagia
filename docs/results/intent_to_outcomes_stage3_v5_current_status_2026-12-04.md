# Stage 3 v5 current implementation status · 2026-12-04

The exact offline package remains pinned at manifest SHA-256
`e07129ba68abf736272f6eb650b6c5b3e3450ef90844fcd7f21c074b7dc6ec0d`.
The package README and the earlier readiness review are preserved as part of
that frozen artifact and describe the review snapshot from before the current
controller implementation. They are historical proposal material, not a
current claim that the controller is absent.

The offline v5 controller now exists. The CASE_B Phase 1 prompt and rubric
both require plateau velocity, interval and duration. A typed
`study.runtime_binding_committed` event stores the canonical binding, and
replay derives request hashes from it before accepting Phase 2 starts. Tests
cover co-mutated copied pins, altered embedded bindings, generic-evidence
downgrade and valid replay after artifact removal. Native response bodies and
diagnostic reads have explicit bounds; finish reasons are allowlisted before
persistence.

The CASE_B alignment agent verified package checksums and focused task-fit
tests. Focused transport/controller integration tests passed 12 native tests,
13 eval-driver tests and two mocked six-call integration cases. The replay
hardening passed the outcomes and resumption groups (161 tests), plus the
consolidated adversarial replay test. These are focused implementation checks;
the repository-wide current-tree result is recorded in the repository
verification report.

V5 remains unregistered and live dispatch remains disabled. A fresh exact-hash
independent Sol review of the package, controller replay and task fit is still
required before preregistration. Any later live call remains subject to the
existing approval and dispatch gates. No Stage 3 empirical comparison or exit
pass is claimed.
