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
  source revision vector, and an expected B2 revision. B1 queue row IDs use the
  canonical `project:plan:local_id` form; the adapter compares all three parts
  and requires `source_revision_state: current`, so equal local IDs in separate
  plans remain distinct. It refuses stale snapshots, out-of-scope/ambiguous/
  non-candidate rows, blockers and terminal work. Its `claim_event` constructs
  an atomic `QualifiedClaim`; `preview_event` is a separate low-level preview
  helper. `FileJournal` performs durable validation. This adapter cannot
  validate grants, host leases, or the upstream graph's authorization.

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
`a0756a5ca4c20bac0346bfb612a29ea1fecca4847ca2b35186cc1de398310ce3`.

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

`allocation_preview::preview` is a pure deterministic allocation projection
over the already-authorized B1 queue's sorted candidates. Caller-pinned budget
and capacity estimates share two explicitly unit-labeled pools; each candidate
consumes both pools or neither. Unknown estimates and resource refusals remain
visible as per-task warning codes. The projection carries B1 blocked, unknown,
verified-done and ambiguous rows unchanged, and retains candidate readiness
without upgrading it. It does not reserve, persist, dispatch or infer recipient
effects, contribution or alternative cost. See
`fixtures/allocation-preview.v1.json` and the allocation section in
`fixtures/b3-public-contract.v1.json`.

The route replay tests also assert that task/attempt/phase/route identity,
operation IDs and decisive exclusion reasons survive projection. A lost
acknowledgement with a verified recipient effect remains distinct from an
unobserved recipient effect. B4's existing scripted recovery evidence is
linked in the B2/B3 handoff; B6 still owns measured adequacy, contribution and
relative cost.

Current raw-file SHA-256 for `fixtures/b3-public-contract.v1.json`:
`16f115d4f46b009fb0fa2497574f9886d96ec10c28050e9236f0161ee2ccd7ef`.

Raw-file SHA-256 for `fixtures/allocation-preview.v1.json`:
`f11f6a789b3b8dfab1c6de932d725c3321faaa14f411d604e89c93ff7bf9fa55`.

The qualified B1 queue adapter fixture is
`fixtures/qualified-candidate.v1.json`; raw SHA-256:
`c192ce2f4720d7e1e4ff47b21bb8aa7affb171be82502f75332875c21c57623b`.

## Known boundaries

The file journal is disposable and not connected to a project graph or runtime.
Windows filesystem access fails closed pending a native secure backend.
Filesystem-specific power-loss durability, production key/authentication
policy, consumer integration, package parity and rollback remain open. The
crate does not grant production authority or close G2/G3/G4.

## Independent read verification

The audit_reader module independently verifies v1/v2 journal snapshots
without opening, repairing, locking, or writing files. Its projection can be
compared with FileJournal::replay at the same cursor; it carries qualified
claim and structured route evidence plus receipt identity. This reader remains
an offline verifier and adds no journal authority.
