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
  preview, path overlap, expiry, cancellation and generation, then append and
  sync one hash-chained record. A failed claim appends nothing.
- A claim requires a preview. A live claim cannot be displaced by a higher
  generation, and its preview paths cannot be changed. Cancellation is bound
  to the current generation; old-generation completion is cancelled/fenced.
  After expiry or cancellation, replacement requires a strictly newer
  generation.
- Restart replay reconstructs preview paths, claim state, cancellations,
  revisions, imports and receipt identities. New v2 records hash the caller's
  decision time so expiry/overlap replay uses the acceptance time. The reader
  retains the v1 envelope hash/replay path. Lost replies reconcile by retrying
  the exact idempotent event and return its original append receipt.
- `qualified_adapter::qualify_candidate` binds a candidate from an already-
  authorized B1 queue projection to a complete task address, a caller-pinned
  source revision vector, and an expected B2 revision. It refuses stale
  snapshots, out-of-scope/ambiguous/non-candidate rows, blockers and terminal
  work. Its `preview_event` and `claim_event` methods only construct events;
  `FileJournal` performs durable validation. This adapter cannot validate
  grants, host leases, or the upstream graph's authorization.

`fixtures/b3-public-contract.v1.json` is the machine-readable consumer
contract. Its SHA-256 is recorded in the B2 handoff. The separate
`fixtures/import-event.v1.json` and `fixtures/import-preview.v1.json` pin the
Window 8 import event and canonical preview projection.

Current raw-file SHA-256 for `fixtures/b3-public-contract.v1.json`:
`a39c840896ebc7660e60d533e40233fa40f69b4c52082d2931fdaf77956c63ec`.

The qualified B1 queue adapter fixture is
`fixtures/qualified-candidate.v1.json`; raw SHA-256:
`3af97837309afe5822349b730624e91913516213ffc22902efccbcaac3ee18d2`.

## Known boundaries

The file journal is disposable and not connected to a project graph or runtime.
Windows filesystem access fails closed pending a native secure backend.
Filesystem-specific power-loss durability, production key/authentication
policy, consumer integration, package parity and rollback remain open. The
crate does not grant production authority or close G2/G3/G4.
