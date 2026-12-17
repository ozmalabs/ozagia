# Project task journal contract

This crate is an offline contract for the B2/B3 project-task handoff. It is
not a production writer, authorization service, portfolio graph, or runtime
dispatch path. Python `OutcomeStore` remains authoritative.

## B3 public shapes

- `TaskAddress` is the four-part `(portfolio_id, project_id, plan_id, task_id)`
  namespace. Its journal key is the compact JSON serialization of those fields
  in declaration order. Equal local task IDs in different namespaces differ.
- `SourceRevisionVector` is a `BTreeMap<String, String>` of source identity to
  pinned source revision. Import and preview events retain the complete vector.
- Import preview v1 is a pure projection. It preserves source row order and
  `ready`, `unresolved`, and `rejected` rows, requires unique stable source IDs,
  and hashes the compact sorted-key JSON payload. It performs no journal write.
- `FileJournal::append` is the atomic claim boundary in this disposable
  implementation: lock, replay latest state, validate expected revision,
  preview or qualified paths, overlap, expiry, cancellation and generation,
  then append and sync one hash-chained record. A failed claim appends nothing.
- A low-level `Claim` requires a preview. The adapter's `QualifiedClaim`
  bundles the qualified address, queue snapshot digest, source revision vector, expected revision, paths, lease generation and stable receipt identity in one journal event. The exact event is idempotent across lost replies; conflicting reuse fails closed. A live
  claim cannot be displaced by a higher generation, and its paths cannot be
  changed. Cancellation is bound to the current generation; old-generation
  completion is cancelled/fenced. After expiry or cancellation, replacement
  requires a strictly newer generation.
- Restart replay reconstructs preview paths, claim state, cancellations,
  revisions, imports and receipt identities. New v2 records hash the caller's
  decision time so expiry/overlap replay uses the acceptance time. The reader
  retains the v1 envelope hash/replay path. Lost replies reconcile by retrying
  the exact idempotent event and return its original append receipt.
- `qualified_adapter::qualify_candidate` binds a candidate from an already-
  authorized B1 queue projection to a complete task address, a caller-pinned
  source revision vector, and an expected B2 revision. It refuses stale
  snapshots, out-of-scope/ambiguous/non-candidate rows, blockers and terminal
  work. Its `claim_event` constructs an atomic `QualifiedClaim`; `preview_event` is a
  separate low-level preview helper. `FileJournal` performs durable validation.
  This adapter cannot validate
  grants, host leases, or the upstream graph's authorization.

## B3 offline admission preflight

`admission_adapter::prepare_claim` consumes an already-authorized B1 queue
projection, the exact graph-export bytes, and caller-pinned source and journal
revisions. It checks snapshot/scope/candidate eligibility through the B1-to-B2
adapter, rejects stale graph or revision pins, missing approval references,
unknown or insufficient budget/capacity, and an expired decision window. It
returns one `PreparedAdmission` containing the atomic `QualifiedClaim` and the
decision time that must be supplied to `FileJournal::append` before dispatch.

The claim's optional `admission` evidence retains the operator and G2 approval
references, graph digest, original B1 readiness, and budget/capacity quantities
with their units. It is omitted from ordinary B2 claims, preserving their
serialized shape and hash. Approval references are provenance supplied by the
caller; this adapter does not authenticate them, grant access, check host
leases, reserve capacity, or dispatch. B1 remains the graph/queue owner.

`fixtures/admission-preflight.v1.json` pins the accepted and fail-closed cases.
It includes an `unknown` readiness case to prove the original B1 classification
is retained rather than upgraded by approval or admission. Raw-file SHA-256:
`ea159a3b7d0d6218ecf1af38b563bb20d3f41a0d701b7de78c840992635a7486`.

`admission_adapter::prepare_control` prepares per-task `pause`, `steer`,
`resume`, and `revoke` events from a replayed state. Each event pins the task
address, B1 snapshot, source revisions, task revision, next coordinator epoch,
approval reference, idempotency key and receipt. The journal checks the epoch
again under lock. Pause blocks new claims but leaves the current claim able to
finish; steering is accepted only while paused and remains in effect after
resume; revoke cancels the current generation and is terminal. Exact retries
return the original event and receipt. Safety actions pause and revoke remain
available when the caller's B1 snapshot has changed; steering and resuming
require the snapshot pinned by the paused state. Controls and the coordinator
read model are journal state only; callers still own authorization and effect
execution.

`fixtures/coordinator-control.v1.json` pins the transition order and fencing
boundary; its raw-file SHA-256 is recorded in the B3 handoff.

`fixtures/b3-public-contract.v1.json` is the machine-readable consumer
contract. Its SHA-256 is recorded in the B2 handoff. The separate
`fixtures/import-event.v1.json` and `fixtures/import-preview.v1.json` pin the
Window 8 import event and canonical preview projection.

Current raw-file SHA-256 for `fixtures/b3-public-contract.v1.json`:
`d01bce2e0b3f0c33e1d5e470042685c8782ac4466aba7906553a0ce5a2f3b725`.

The qualified B1 queue adapter fixture is
`fixtures/qualified-candidate.v1.json`; raw SHA-256:
`dc8808c608ff148067a044009fd7748d7adecc0184b418c664d07ffae4696eb1`.

## Known boundaries

The file journal is disposable and not connected to a project graph or runtime.
Windows filesystem access fails closed pending a native secure backend.
Filesystem-specific power-loss durability, production key/authentication
policy, consumer integration, package parity and rollback remain open. The
crate does not grant production authority or close G2/G3/G4.
