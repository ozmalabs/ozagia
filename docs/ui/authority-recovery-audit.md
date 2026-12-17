# Persistent authority and recovery audit

**D1 source inventory · 2026-12-16.** Read-only source tracing. This document
adds evidence for project backup/restore and several high-impact persistent
authorities. Line references point to the current checkout and can move as
source changes. No tests, crash drills, or restore drills were run.

## Project backup and the two meanings of restore

`core/project_backup.py` exposes `create_project_backup` and
`verify_project_backup` only (`src/ozagia/core/project_backup.py:374-380,
286-287, 552-553`). The CLI's `project backup --verify` invokes the latter;
plain `project backup --output` invokes creation
(`src/ozagia/cli.py:2215-2240`). No function in that module applies a snapshot
to live stores. The source-wide search for backup/restore references found no
backup restore/apply implementation; similarly named restore functions are
separate operations described below. A verified snapshot therefore proves
integrity of its copied files, not that Ozagia can recover a live installation
from it.

### Snapshot contents and consistency

- The manifest identifies schema `ozagia.project_backup.v1`, owner root,
  registry path/revision, project metadata, optional cutover-review presence,
  and a file inventory (`project_backup.py:30, 489-499`). It snapshots the
  owner project's registry, optional `dev_manager_cutover` tree, and each
  registered project's outcomes directory; missing outcomes directories are
  recorded absent (`:378-380, 434-498`). It does not claim to capture the
  complete `.ozagia` state, repositories, settings, caches, sessions, or
  external service state.
- The registry lock is acquired before reading the registry. Existing
  outcomes locks are acquired in sorted path order before copying
  (`:414-429`). The outcomes lock file is omitted from the copy
  (`:458-462`). Cutover-review files receive a before/after tree-signature
  check (`:438-444`); each copied regular file is checked for a stable inode
  identity and metadata during copy and fsynced (`:46-81`).
- Copy rejects symlinks and unsupported file types (`:83-104, 462-475`),
  creates private stage/target permissions, writes a hash/size/mode inventory,
  fsyncs files and directories, and publishes with a no-replace rename
  (`:430-432, 489-519`). If failure occurs before publication, the staging
  tree is removed (`:541-547`). A post-publication parent-directory fsync
  failure is reported as durability unconfirmed even though the backup has
  already been published (`:521-539`). Atomic publication is platform-gated:
  missing `renameat2` causes failure (`:132-148`).
- The destination must not exist and must lie outside registered repository
  roots and relevant state/store paths (`:116-130, 390-428`). Verification
  rejects unsafe manifest paths, symlinks and unexpected files; it checks
  permissions, sizes, modes, hashes and the registry/manifest relationship
  (`:286-371`). This is an integrity verifier, not a restore planner or
  authorization check for replacing live state.

### Registry restore is not backup restore

`core.project_registry.restore_project` merely changes an archived registry
row to `active`, updates its timestamp, appends `restored` history, then writes
the registry under its lock (`src/ozagia/core/project_registry.py:343-359`).
The CLI branch `project restore PROJECT_ID` calls this function
(`src/ozagia/cli.py:2262-2269`). It neither reads nor applies a backup. This
name collision is a CLI/documentation risk for a future recovery interface.

### Required recovery gate

Before backup can count toward Rust cutover or rollback, specify and implement
an explicit restore/apply transaction: supported backup schema versions;
target owner/root identity checks; dry-run plan and conflict policy; complete
set of included stores; lock ordering; staging and atomic activation across
stores; handling of absent stores and live writes; permission/symlink checks;
rollback if activation partially fails; audit/receipt; and post-restore
verification. Then rehearse restore into an isolated copy and recovery from
interruption, including platform behavior where no-replace rename is
unavailable. Rust/Python compatibility also needs a versioned shared fixture
and demonstrated read/write parity. Until these gates pass, backup creation
and verification are not rollback evidence.

## Other persistent authorities traced

These are source observations, not a claim of exhaustive writer discovery.

| Authority | Writer and source evidence | Recovery/rollback gate left open |
|---|---|---|
| Graph snapshot and memory journal | `core/memory.py:1736` defines the snapshot writer; `DevMemory.write_snapshot` at `:2235` calls it. `DevMemory.journal_append` is at `:4239`. Snapshot and journal are separate formats and write paths. | Snapshot replacement durability/concurrency and journal append serialization, torn-tail handling, and replay behavior need parity fixtures and interruption evidence. Do not infer one writer's guarantees from the other. |
| Goals store | `core/goals.py:412` writes the store; `locked_store` at `:429` is the coordination boundary. The broader state audit records thread/process locking and fsync/replace behavior. | No backup/recovery drill or old-generation restoration evidence was established. Verify migration of schema, lock protocol and unknown fields against copied state. |
| Canonical outcomes journal | `OutcomeStore` begins at `core/outcomes/store.py:1070`; `append_event` at `:4277` is a public append path (module wrapper at `:6000`). | Journal transitions, hash/replay validation, artifacts and instruction maps span distinct files. Cross-file partial commit, repair, and rollback need explicit lifecycle evidence. |
| Task run state | `core/tasks.py:1227` has JSON persistence; `_EventLog` begins at `:1365`; `TaskRunner` at `:1673`. | Manifest/artifact/output replacement and event append can diverge on interruption. Define run-level recovery, duplicate/replay rules and lock scope before choosing Rust ownership. |
| Settings | `core/settings.py:2060` implements `_atomic_write`; its exact-byte rollback helper starts at `:2618`. | Settings have multiple destinations (project/user/state) and approval/preview flows. Confirm caller coverage, writer lock parity, retained preimages, and recovery when destination changes during apply. |
| Development sessions | `core/session.py:140` defines atomic JSON replacement. | Atomic replacement alone does not prevent concurrent read-modify-write loss. Identify all callers, lock/revision semantics and stale-session reconciliation. |
| Files, trash and created-file ledger | `core/files.py:441` appends ledger records; `_write_json` at `:711`; cleanup apply starts at `:1571`; restore starts at `:2306`. | File moves, trash manifests, ledger and audit are separate effects. Specify a recoverable transaction/reconciliation state machine for crashes between move and metadata writes; test conflict and partial-compensation paths. |

The existing [state-writer audit](state-writer-audit.md) records additional
authorities, formats and observed coordination, including research SQLite,
WebAuthn, action tokens, console audit, agent sessions and host installers.
That inventory remains partial: dynamic callers and indirect writes have not
all been resolved to a single owner.

## D1 and migration gates

D1 remains open. This source pass does not close the inventory of all state
readers/writers, effects, runtime assets, or external authorities. Before
subsystem implementation or Python retirement, add tests/fixtures and evidence
for format and behavior parity, authorization/security, package inclusion,
interrupted writes, recovery, and paired-version rollback. Keep each authority
single-writer during cutover; do not dual-write Python and Rust state. No
production Rust implementation is authorized by this inventory-only finding;
the implementation DAG's D1/G2/G3 constraints still apply.
