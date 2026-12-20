# Portfolio admission adapter

A Rust-first boundary from a read-only B1 graph snapshot to the B2 journal claim
API. The adapter runs the B1 Rust queue projection directly over supplied graph
JSON and checks its exact-byte SHA-256 against the approval envelope before
projection. This catches accidental or malicious artifact mutation relative to
the pinned approval; it does not replace a trusted authorization issuer or
recompute B1's source-derived snapshot digest. This crate deliberately has no
dependency on a worktree-local copy of the journal crate. `ClaimJournal` is the
narrow adapter contract; a host must bind it to the approved B2
`State`/`FileJournal` implementation and preserve atomic append/replay. The
adapter crate itself does not claim durable ownership.

## Admission invariants

`scoped::admit_scheduled` is the offline host integration boundary. The host
supplies the schedule, trusted issuer, verified grant lookup, accepted writer
inventory, clock and current lease through a single `LockedAuthority`
transaction. The request must equal the entire verified envelope, including
its original decision time and receipt. Retry retains that envelope and
checks expiry against current host time. Distinct operator and G2 references
are mandatory. Each exact path must belong to the selected project writer;
an overlapping rival, including a case-insensitive ancestor, prevents append.
The backend must authenticate the independent reviews, resolve physical
paths safely, reserve capacity and revalidate the grant and lease under the
same fence as the journal append. A stale or revoked grant cannot fall back
to another writer. The only backend here is an integration-test fixture.

Existing `admit`, `commit` and `cancel` remain low-level offline contracts.
Do not expose them as live endpoints or treat a returned capability as a
credential. The CLI remains an unverified preview. No trusted issuer,
production writer, operational lease or live dispatch is installed here.

- Every call requires an explicit operator approval and independent G2 approval
  for the exact qualified `project:plan:local_id`, `TaskAddress`, B1 snapshot
  digest, source revision vector, workspace path set, owner, generation and
  expiry. The host must construct these fields from the reviewed approval; the
  booleans are assertions, not cryptographic authorization tokens.
- Current snapshot and source revisions must exactly match the approval before
  the atomic claim event. `ensure_qualified_claim` maps to B2's one
  `QualifiedClaim` event: expected revision and idempotency key are validated
  together with the address, graph snapshot, source revisions, paths, owner,
  generation and expiry. Exact event retries after lost replies succeed;
  conflicting reuse fails closed.
- Workspace paths use B2's portable canonical rules: relative, nonempty slash-
  separated components; no traversal, controls, Windows-forbidden punctuation,
  trailing dot/space, reserved device stems, or duplicate paths ignoring case.
  The adapter validates this before proposing a claim so B2 replay cannot
  reject an otherwise prepared request on path spelling alone. This
  constrains journal scope; the host still must authorize the checkout root.
- Queue candidacy alone does not admit work. `unblocked_unknown` remains
  `unblocked_unknown` in the returned capability. Admission records operator
  intent; it does not assert CI/readiness or authorize model execution.
- Only candidates with a nonempty, non-`unknown` task status and no blockers can
  be presented for approval. The address's project, plan, and source-local task
  ID must also exactly match the unique graph task identity. Blocked, absent,
  ambiguous, mismatched, and out-of-scope tasks are refused by the B1 queue or
  this adapter.
- The host operation maps to one B2 `QualifiedClaim` event. The adapter exposes
  its exact tagged JSON shape through `ApprovedClaim::qualified_claim_event_json`
  and its typed interface through `ClaimJournal::ensure_qualified_claim`.
  B2 atomically binds `TaskAddress`, snapshot digest, source revision vector,
  expected revision, paths, owner, generation, expiry, idempotency and receipt.
  The B2 event does not persist this adapter's exact graph-artifact digest,
  operator/G2 approval booleans, or approval evidence refs. A host must persist
  and verify those through its authorized approval/provenance channel before
  submitting the event; this adapter is not that authority. Cancellation and
  commit delegate to B2. A claim is not an SDK host lease.
- There is no dispatch API. The SDK worker remains responsible for its shared
  host lease; neither this adapter nor a B2 claim replaces that contract.

The sibling `ozagia-project-task-journal` crate remains an external pilot
contract, not a production-ready dependency: its own module documentation says
its writer is disposable and not a production authority. The six-case Linux
claim-check harness exercises its B2 append/replay behavior separately. A
production host must supply the `ClaimJournal` implementation only after that
journal contract is accepted; this crate cannot manufacture that authority.

## Schedule-to-claim proposal boundary

`prepare_scheduled_claim` is an optional read-only API composition: it runs the
B1 queue and deterministic schedule preview over the same graph bytes, requires
the explicitly approved qualified task to appear in `scheduled`, then applies
the normal exact-graph, snapshot, source-revision and approval checks before
constructing the B2 `QualifiedClaim` proposal. Invalid or mismatched schedule
inputs and tasks not selected by the preview are refused. An unknown capacity,
budget, or task cost cannot select work.

This composition is not an admission operation. Schedule values are caller
assertions; the returned claim still requires a trusted host to authenticate
operator/G2 evidence and submit it to B2's locked journal. No capacity is
reserved, no journal is written, and no SDK host lease or dispatch is performed.

## Read-only CLI

Build and run the proposal command against an authorized B1 graph export and an
operator-supplied approval envelope:

```sh
cargo run --offline --locked --manifest-path rust/noncore/portfolio-admission/Cargo.toml --bin ozagia-portfolio-admission < admission-input.json
```

The input is one JSON object with `graph_json`, `current_snapshot_digest`,
`current_source_revisions`, `approval` (the serialized `Approval` struct), and
`schedule_inputs` (the same explicit `ScheduleInputs` contract used by the
portfolio queue preview). The approved task must be selected by that preview
before the CLI emits its claim proposal; unknown limits or cost defer it.
The command validates the exact graph bytes, snapshot, source revisions, task
scope/readiness, approval flags and paths; stdout contains the prepared
`QualifiedClaim` event, a read-only capability, and the exact caller-supplied
approval envelope under `unverified_approval_envelope` (including event, route,
attempt, phase and evidence references). This field is explicitly unverified;
round-tripping it preserves provenance for a host without upgrading its
authority. The command performs no journal append, claim, lease operation or
dispatch. The flags in this input are claims from the caller, not
cryptographically verified approval. A trusted host must authenticate and
persist operator/G2 evidence before using the emitted event.
Input is bounded at 20 MiB.

## Offline checks

```sh
cargo fmt --manifest-path rust/noncore/portfolio-admission/Cargo.toml -- --check
cargo test --offline --locked --manifest-path rust/noncore/portfolio-admission/Cargo.toml
TMPDIR=/tmp cargo test --offline --locked --manifest-path /applications/data/projects/ozmadev/integration/ozagia-claim-check/Cargo.toml
```
