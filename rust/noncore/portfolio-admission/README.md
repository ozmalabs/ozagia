# Portfolio admission adapter

A Rust-first boundary from a read-only B1 queue snapshot to the B2 journal claim
API. This crate deliberately has no dependency on a worktree-local copy of the
journal crate. `ClaimJournal` is the narrow adapter contract; a host must bind it
to the approved B2 `State`/`FileJournal` implementation and preserve the journal's
atomic append/replay behavior. The adapter crate itself does not claim durable
ownership.

## Admission invariants

- Every call requires an explicit operator approval and independent G2 approval
  for the exact qualified `project:plan:local_id`, `TaskAddress`, B1 snapshot
  digest, source revision vector, workspace path set, owner, generation and
  expiry. The host must construct these fields from the reviewed approval; the
  booleans are assertions, not cryptographic authorization tokens.
- Current snapshot and source revisions must exactly match the approval before
  any journal operation. The expected journal revision is checked before the
  approval event is recorded.
- Queue candidacy alone does not admit work. `unblocked_unknown` remains
  `unblocked_unknown` in the returned capability. Admission records operator
  intent; it does not assert CI/readiness or authorize model execution.
- Only candidates with a nonempty, non-`unknown` task status and no blockers can
  be presented for approval. Blocked, absent, ambiguous, and out-of-scope tasks
  are refused by the B1 queue or this adapter.
- Journal `Import` records the approved `TaskAddress` plus source revision
  vector. `Preview` records paths at the resulting journal revision; `Claim`
  applies B2 overlap, expiry and generation fencing. Cancellation and commit
  delegate to B2. A claim is not an SDK host lease.
- There is no dispatch API. The SDK worker remains responsible for its shared
  host lease; neither this adapter nor a B2 claim replaces that contract.

The sibling `ozagia-project-task-journal` crate remains an external pilot
contract, not a production-ready dependency: its own module documentation says
its writer is disposable and not a production authority. The six-case Linux
claim-check harness exercises its B2 append/replay behavior separately. A
production host must supply the `ClaimJournal` implementation only after that
journal contract is accepted; this crate cannot manufacture that authority.

## Offline checks

```sh
cargo fmt --manifest-path rust/noncore/portfolio-admission/Cargo.toml -- --check
cargo test --offline --locked --manifest-path rust/noncore/portfolio-admission/Cargo.toml
TMPDIR=/tmp cargo test --offline --locked --manifest-path /applications/data/projects/ozmadev/integration/ozagia-claim-check/Cargo.toml
```
