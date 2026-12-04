# Stage 3 v5 current implementation status · 2026-12-04

The current offline package revision is pinned at manifest SHA-256
`bde4aa0b154c608c3f1bea5f10134bec6b0562538e28a68d266b50f3d84eab1b`.
The earlier Sol review covered predecessor manifest
`e07129ba68abf736272f6eb650b6c5b3e3450ef90844fcd7f21c074b7dc6ec0d` and
found revisions required. Its findings and exact source snapshot are in the
[review report](intent_to_outcomes_stage3_v5_sol_review_2026-12-04.md).

The offline v5 controller now exists. The CASE_B Phase 1 prompt and rubric
both require plateau velocity, interval and duration. Phase 2 scoring now
requires the summed height equation. Registration recomputes Phase 1 request
hashes at commit and binds them to the content-addressed registration artifact;
journal replay verifies that artifact binding. Dispatch checks current package
bytes and can record a preclaim failure if they changed after registration. A typed
`study.runtime_binding_committed` event stores the canonical binding, and
replay derives request hashes from it before accepting Phase 2 starts. Tests
cover co-mutated copied pins, altered embedded bindings, generic-evidence
downgrade and valid replay after artifact removal. Native response bodies and
diagnostic reads have explicit bounds; finish reasons are allowlisted before
persistence.

The predecessor CASE_B alignment agent verified its package checksums and
focused task-fit tests; that rubric gap has been corrected in this package
revision. Earlier transport/controller integration checks passed 12 native
tests, 13 eval-driver tests and two mocked six-call integration cases. The
replay hardening passed the outcomes and resumption groups (161 tests), plus
the consolidated adversarial replay test. The current native transport now
enforces an absolute deadline through paced reads and requires a successful
`stop` completion for custom-system-prompt studies. The combined focused
regression batch passed 308 tests, and repository Ruff passed. The registration
review hold is still not enforced, and this revised package/controller has not
received exact-hash Sol review. No repository-wide suite was run in this
recovery check.

V5 remains unregistered and live dispatch remains disabled. The current
package revision has not received exact-hash review. Registration must stay
blocked until the approved package/controller review is current. Any later
live call remains subject to the existing approval and dispatch gates. No
Stage 3 empirical comparison or exit pass is claimed.
