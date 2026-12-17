# B2 project task journal contract handoff

**Consumer:** Ozma bootstrap Window 8 (bootstrap MVP and shared graph)
**Plan pin:** `ozagia-bootstrap` commit `e5afafa5872656b0e22153818a513297027e5e99`, `docs/plans/2026-12-17_ozma_bootstrap.md`
**Status:** isolated Rust file-backed replay contract; no production writer, graph writes, or runtime dispatch.

## Writer and authority

The current canonical writer is Python `OutcomeStore` in
`src/ozagia/core/outcomes/store.py`, which appends to the checkout-local
`<state>/outcomes/journal.jsonl`. `_execute` takes the journal lock, recovers a
torn tail, replays state, checks a request's idempotency key and request hash,
validates the transition, and appends/fsyncs one or more records. Attempt
claiming is serialized per intent/work item. Replaced workers must use the
current lease generation when finishing. This remains the compatibility
authority; the pilot adds no second writer.

No project-wide task-journal writer was found in the inspected Rust workspace.
`project_registry.py` is project metadata storage and `project_workspace.py` is
read-only. The outcome journal does not claim paths across repositories or
worktrees. Thus concurrent task claims for overlapping paths across
worktrees, import receipts, and a project-level expected-revision transaction
remain missing. Mesh leases are advisory and cannot close this gap.

The bootstrap plan refers to D5/D6/C1, but those labels have no definitions in
the pinned source document or the inspected Ozagia DAG. This handoff maps them
to B2's explicit requirements only: identify writer/gap, state transaction
and threat boundary, and specify the import/claim/replay contract. Confirm
label mapping with the DAG owner when that DAG is available; do not imply the
labels are already satisfied.

## Contract slice

`rust/noncore/project-task-journal` is an opt-in disposable JSONL replay
contract. New journal envelopes use `ozagia.project-task-journal.record.v2`
and integrity-hash schema, sequence, previous digest, event, and decision time.
The reader preserves v1 hash validation and replay semantics; the public v1
canonical hash fixture is unchanged. The shared `fixtures/import-event.v1.json` pins the Window 8
consumer payload. It models preview against an expected task revision, path overlap
exclusion, expiring claims, cancellation, monotonic fencing generations,
commit idempotency and a single receipt. A duplicate retry with the same key
and receipt returns the prior receipt; reuse with a different receipt
conflicts. File replay reconstructs revision, claim and receipt state after
reopen; it truncates an incomplete final record and rejects malformed complete
records. Import events key on the complete
`(portfolio, project, plan, local task ID)` address and carry a source
revision vector, event ID, role/route ID, attempt, phase, transition, and
evidence references. The qualified task address forms the revision key, so
same-named tasks in different projects do not collide. Imports produce one
receipt; duplicate delivery replays the receipt without advancing the
revision, while changed source facts conflict. The model never opens the real
graph or task journal and must not be wired to a runtime or treated as a
production writer.

B2/B3 direct claim-check (December 17): the offline integration command
`cargo test --offline --locked --manifest-path
/applications/data/projects/ozmadev/integration/ozagia-claim-check/Cargo.toml`
initially reproduced four failures. Claims now require a preview; a higher
generation cannot take over an unexpired active claim; a path-changing preview
is refused while that task has a live claim; and new v2 records hash the
caller-pinned decision time so expired overlapping claims replay against the
time at which each event was accepted. The existing v1 schema/hash remains
readable with its historical replay behavior. The current B3 journal suite
passes 53/53 on stable and Rust 1.70. The stable external claim-check suite
passes 6/6, including all four reproductions, race/restart, and cancel/lost-
reply. Its manifest resolves the journal dependency from `ozagia-i0o-hardening`
commit `2177379f9244e6678fde21b39c5dbdbe3c220601` and the queue from the
separate `ozagia-bootstrap` checkout at
`9a758d99b4663b6449c59a4e32e8b239f17c9a88`; it therefore verifies that
B2/queue join, not the later B3 branch contents. Cargo 1.70 cannot parse that external crate's
version-4 lockfile, so its cross-version probe stops before compilation.
B3-specific route, allocation and admission behavior is covered by the current
branch's own 53 tests on stable and Rust 1.70; a cross-checkout test joining the
B3 branch to B1 is a separate consumer check.

**GE12 replay/projection checkpoint (December 17).** Route evidence replay
restores task revision, attempt, phase, route ID and recipient operation ID,
and retains decisive warning/exclusion codes. It distinguishes a lost
acknowledgement when a recipient effect is verified from an effect that has
not been observed. Neither an acknowledgement nor a replayed route decision
alone proves an effect. The B3 public contract fixture pins these fields and
distinctions. B3's own tests cover preview requirements, live-claim fencing,
conflict preservation, restart/race, expired-overlap replay, cancellation,
lost-reply idempotency, operation identity and warning preservation. The
separate six-case external claim-check must not be cited as evidence for these
B3-only projection additions.

Allocation projection does not estimate recipient outcomes, contribution or
alternative cost; it preserves readiness and decisive warnings without
claiming fulfilment. Those measures remain explicitly not observed/not
estimated/not compared in the B3 fixture and are deferred to B6's observed
evaluation. Before adaptive routing evaluates alternatives or selects
automatically, honor the inquiry rule: compare against doing nothing and report
inquiry cost and actual recipient outcomes separately. No outcome inference,
paid exploration, graph write, dispatch or authority transfer is introduced.
The checkpoint command used `TMPDIR=/tmp`, a disk-backed
`CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-cargo-target`,
and `CARGO_BUILD_JOBS=2`.

The disposable `FileJournal` takes an OS-level exclusive lock while it replays,
validates expected revision and claim/path conflicts, and appends/fsyncs one
SHA-256 chained record. A duplicate commit event with the same idempotency key
returns without a second record. Recovery repairs only a torn final record;
malformed complete records and hash mismatches fail closed. Threaded
contention tests prove one winner for expected-revision appends and overlapping
worktree path claims. A subprocess contention test proves the OS lock fences a
stale commit across processes. A timeout after append remains
an unknown reply resolved by receipt/event ID replay.

Claim paths must already be canonical repository-relative `/`-separated paths;
the model rejects absolute paths, traversal components, drive/ADS syntax,
Windows reserved device names and forbidden filename characters, trailing
dots/spaces, and repeated separators. Overlap checks fold case conservatively.
The current `ozagia-fs` public API is safe root-relative reading only; it does
not yet provide safe journal writes.

This is still not the canonical project writer. On Unix, every parent path
component is traversed with `openat` and `O_NOFOLLOW`; each opened directory
handle stays pinned through lock, replay, append and truncation. Shared-writable
non-sticky directories fail closed. Journal and lock opens use
`O_NOFOLLOW|O_CLOEXEC`; new files use mode `0600`; existing files must be
regular, owned by the effective user, single-link and owner-only. Threat tests
reject symlinked parent/journal/lock paths, shared-writable parents, hard links
and permissive journal modes, and verify that replacing an opened parent path
does not redirect writes. Unix append syncs the record and then the pinned
parent directory. Failures after append begins return `CommitUncertain` for
receipt reconciliation. An injected post-file-sync parent-sync failure test
replays the committed event and proves an idempotent retry returns the same
receipt without a second append. Windows journal access now fails closed with `UnsupportedPlatform` before
filesystem access. Native Windows handle-relative path traversal, reparse-point
protection, locking and durable append semantics are not implemented or tested.
These checks do not qualify real power loss or filesystem-specific durability;
same-user processes remain outside this disposable proof. Each record is bounded at 1 MiB and replay input at 64 MiB; oversize append/replay and sparse oversized journals are tested. A subprocess test
races two writers at one expected revision and simulates a child exiting after
append but before its reply; the parent replay returns the original receipt.
Rust 1.70 Windows GNU and MSVC test code passes `cargo check --tests`; journal access is explicitly unsupported on Windows until a secure handle-relative backend is implemented and qualified. MSVC test linking is not available here because `link.exe` is absent.
Import preview must retain stable source IDs, source revision vector, and explicit
unresolved/rejected rows. Graph/code facts stay in each checkout's graph; the
project journal stores intent, decisions, claims, transitions and evidence
references. The portfolio graph is a rebuildable read projection.

The disposable file test uses append+sync, reopen, threads and subprocesses,
but does not simulate a power loss or qualify directory-entry durability under
power loss. Unix path hardening does not qualify Windows path behavior. Those
requirements must be completed
before B2 can close. Python remains the compatibility authority; no dual write
is allowed.

## Disposable evidence

**B3 public contract fixture:**
`rust/noncore/project-task-journal/fixtures/b3-public-contract.v1.json`
SHA-256 (raw file bytes including final LF):
`16f115d4f46b009fb0fa2497574f9886d96ec10c28050e9236f0161ee2ccd7ef`.
The fixture is loaded by a Rust test and pins `TaskAddress` field order and
journal key, `SourceRevisionVector`, preview shape and statuses, atomic claim
invariants, cancellation and fencing outcomes, v1/v2 restart behavior,
receipt identity, and the non-production/G2-G3-G4 boundary. See the crate
README for the consumer-facing contract summary.

Builds use the disk-backed `/applications/data` ZFS target directory above
with Cargo limited to two jobs. Test temporary files use `/tmp` on ext4; the
repository worktree path is intentionally rejected by the journal path policy
because its ancestors are shared-writable. No build uses `/dev/shm`.

Commands:

```sh
export CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-cargo-target
export CARGO_BUILD_JOBS=2
export TMPDIR=/tmp
cargo test --offline --manifest-path rust/noncore/project-task-journal/Cargo.toml
cargo +1.70 test --offline --manifest-path rust/noncore/project-task-journal/Cargo.toml
python3 rust/scripts/validate_journal_record_fixture.py
python3 rust/scripts/validate_import_preview_fixture.py
python3 rust/scripts/validate_process_intent_fixtures.py
cargo +1.70 check --offline --manifest-path rust/noncore/project-task-journal/Cargo.toml --tests --target x86_64-pc-windows-gnu
cargo +1.70 check --offline --manifest-path rust/noncore/project-task-journal/Cargo.toml --tests --target x86_64-pc-windows-msvc
cargo fmt --manifest-path rust/noncore/project-task-journal/Cargo.toml -- --check
git diff --check
```

Stable and Rust 1.70 each pass all forty-four tests. They cover the consumer
fixture and versioned record schema, stale preview
revision, overlapping-path competing claims, claim expiry, lost-reply retry
and conflicting idempotency reuse, cancellation, stale generation fencing,
file-backed state reconstruction, torn-tail truncation, oversized event/journal rejection, malformed complete
record rejection, duplicate import with idempotent receipt replay, hash-chain
tamper detection, path alias rejection, case-folded overlap, threaded and subprocess contention, and lost-reply
reconciliation after a writer process exits. Rust 1.70 Windows GNU/MSVC test code passes `cargo check --tests`; MSVC test linking requires `link.exe`, which is unavailable on this host. This is process-restart replay over disposable
state, not a power-loss or native-Windows runtime test. G2/G3/G4 and parity,
platform, packaging and rollback gates remain unchanged.

## Window 0 B2/I4 acceptance carry-forward

Acceptance source: bootstrap `27c813594759fc72b90bffd0462effdf8ad5a60b`,
`docs/plans/2026-12-17_rust_intent_handoff.md`; offline oracles
`archive/ozagia-intent-replay@efc6f56` and `feat/ozma-bootstrap-b4@c342d42`.

`src/route_evidence.rs` is an additional offline replay projection, separate
from task-journal imports. It preserves decision/start/finish/verdict structure
and stable event IDs, collapses exact duplicate IDs, rejects conflicting reuse
and stale/unlinked verdicts, and preserves started-without-finish as
`uncertain`. A `reopened` verdict withdraws observation credit while retaining
the attempt and verdict ID; a later verdict must supersede that exact ID. The
import contract retains qualified task, attempt, phase, original event ID,
route ID, source revision vector, evidence references and returned receipt
identity. Tests cover these replay properties.

### Process-intent candidate and remaining acceptance

`process_intent::project_call` now projects captured `Read`, `run_tests`, and
a strict direct-pytest command subset into typed intended-result, input,
pipeline, interpreter, output, side-effect, call-ID, and workspace-digest facts.
Unobserved values remain explicit `Unknown`; test output and possible test side
effects remain unknown until structured receipts and workspace reconciliation.
Unsupported, compound, inline-code, and shell-control syntax stays unknown. The
projection has no permission or dispatch field and ignores descriptions/prose.
Six tests cover direct pytest, document-read provenance, saved-report shell
text, compound/inline/unsupported commands, unverified runner facts, invalid
call IDs, and the 16-case shared fixture. `Event::ProcessIntentEvidence` now
persists that structured projection with task, expected revision, attempt,
phase, call ID, workspace digest facts, and an explicit receipt ID. Call ID is
the idempotency key: exact retries return the original append sequence, hash,
and receipt; conflicting reuse fails closed. Evidence is revision-bound, does
not advance task revision, and has no permission or dispatch effect. Replay
reconstructs the call-index and receipt, and tests cover restart, lost reply,
conflicting retry, stale revision and malformed provenance. The fixture
validator compares the
Python `call_kind` function extracted from pinned commit
`efc6f561a2cc5be9d01bd79195ce481283151bea` against the same expected kinds
asserted by Rust. Stable and Rust 1.70 each pass all forty-four crate tests;
Rust 1.70 Windows GNU test compilation passes. The MSVC target reaches linking
but cannot complete on this host because `link.exe` is unavailable. Cargo used
`/applications/data/projects/ozmadev/.ozagia-cargo-target`, `TMPDIR=/tmp`, and
two build jobs; no `/dev/shm` build storage was used.

`Event::RouteOutcomeEvidence` now persists original structured route events under the qualified task and scope, retaining task revision, attempt, phase, event ID and receipt identity. Each append validates the accumulated stream through `route_evidence::replay`; restart reconstructs the projection. Tests prove decision+start remains uncertain after reopen, exact lost-reply retry returns the prior receipt, and accepted → reopened → superseding accepted preserves the final event while crediting only its ID. The journal is still a disposable contract; no production writer or graph is connected.

The Python oracle at `archive/ozagia-intent-replay@efc6f56` remains the reference.
This is a candidate projection, not full process-intent parity: broad shell AST
coverage beyond the 16-case call-kind matrix, complete pipeline/effect
modeling and consumer integration remain open. Prose must never
authorize a shell operation. This gap does not invalidate the separate Rust
journal replay or structured-receipt evidence below.

`bind_native_test_exit` now binds only one unique structured `run_tests` call
whose input is empty, runner is `sandbox_python`, suite and integer exit match,
timeout is false, and workspace digest matches. Duplicate IDs, mismatched
suite/exit/workspace, timeouts, and records without a structured receipt are
rejected. This proves execution evidence only; it does not establish
independent acceptance. Identical prose or saved reports must not stand in for
structured receipts.

**B3 offline graph smoke note:** policy simulation consumes an authorized
decision snapshot and replayed attempt states only. Scope filtering is not
access control; append order is authoritative and timestamps are provenance;
invalid input fails closed; graph discovery and `models.resolve` stay
independent. The fixture has no concurrent writers, durable journal, torn-row
repair, or effect admission. No graph write or graph smoke was performed.

The B2 import-preview slice now has a pure `import_preview::build_preview`
projection. It preserves row order, stable source IDs, qualified task address,
source revision vectors, and ready/unresolved/rejected status with required
detail for non-ready rows. Duplicate source IDs fail closed instead of
silently merging; the preview digest uses compact sorted-key JSON and changes
when source revisions change. Empty/control-bearing provenance and malformed task
addresses are rejected. Building the preview performs no journal write. This is an import contract fixture,
not the portfolio graph importer or a readiness decision.

Stable and Rust 1.70 pass all forty-four tests. New bounds tests reject oversized writes and records and stop replay at 64 MiB. Unix threat tests cover
symlinked ancestors/parents and files, parent rename/path replacement after open,
shared-writable directories, hard links and permissive journal files. The shared import-preview fixture digest matches Python canonical JSON SHA-256
(`rust/scripts/validate_import_preview_fixture.py`); the record envelope serialization and hash also match a shared Python canonical-JSON fixture (`rust/scripts/validate_journal_record_fixture.py`). Three import-preview tests, six process-intent tests, five route-reducer tests, and a journal replay test cover
duplicate identity, conflicting IDs, uncertain attempts, reopen withdrawal,
supersession, stale workspace linkage, scope filtering, and structured native
receipt binding. `cargo fmt --check` and `git diff --check` pass. Platform and
production gates listed above remain open.

## B3 qualified adapter checkpoint (December 17)

`qualified_adapter::qualify_candidate` consumes the JSON serialization of an
already-authorized `ozagia.portfolio-queue.v1` projection. Given the expected
snapshot digest, a full `TaskAddress`, caller-pinned `SourceRevisionVector`,
and expected B2 revision, it binds exactly one candidate row to its
`project_id`/`task_id`, checks queue scope, and refuses stale snapshots,
ambiguous IDs, blocked/non-candidate rows and terminal work. Its `claim_event` returns one `QualifiedClaim` carrying the address, snapshot
digest, source revision vector, expected revision, paths, generation, expiry,
idempotency key and receipt ID. `FileJournal.append` validates and persists
that one claim event atomically; exact lost-reply retries return the original
sequence/hash/receipt, and conflicting key reuse fails. `preview_event` remains
a separate low-level helper. The adapter performs no append itself, grants
check, host-lease check, graph lookup, quota reservation, or dispatch. The source revision vector is
caller-provided because the read-only B1 queue format does not own revisions.
The authorized snapshot and grant/lease context remain caller responsibilities.

Machine-readable adapter fixture:
`rust/noncore/project-task-journal/fixtures/qualified-candidate.v1.json`;
raw-file SHA-256 (including final LF):
`c192ce2f4720d7e1e4ff47b21bb8aa7affb171be82502f75332875c21c57623b`.
Its Rust fixture test covers one accepted and five rejected qualifications,
atomic path reservation, overlapping claim refusal, exact lost-reply receipt
recovery and conflicting idempotency reuse.
At this checkpoint, stable and Rust 1.70 each pass all 45 journal tests; the
external B2/B3 integration suite passes 6/6, including race/restart, preview,
scope/generation fencing, cancellation and lost-reply deduplication. Both
Windows target test checks and the journal/import/process-intent fixture
validators pass. Linux commands use `TMPDIR=/tmp`, Cargo target scratch under
`/applications/data`, and two jobs. The integration checkout was tested but
not modified; its owner is independently testing the cross-checkout join.

Checkpoint source commit for the B2 contract:
`7886453ce8843dd7513a1e11b9b3e20d36f71154`. The qualified adapter is a
follow-up local commit. It does not close B3 admission, G2, or any production
routing gate. Python `OutcomeStore` remains the canonical writer; the portfolio
graph remains the existing B1 source.

## B3 offline admission preflight checkpoint

`admission_adapter::prepare_claim` consumes a caller-authorized
`ozagia.portfolio-queue.v1` projection and exact graph-export bytes. It checks
the graph digest, queue snapshot and task scope through the existing B1-to-B2
adapter, caller-pinned source and journal revisions, operator and G2 approval
references, decision expiry, and known sufficient budget and capacity. Resource
quantities retain caller-supplied units. It returns one `PreparedAdmission`
with a single atomic `QualifiedClaim` event and the decision time to pass to
`FileJournal::append`. The journal then performs locked revision, path,
overlap, expiry and generation checks before writing.

The optional `AdmissionEvidence` on that claim records the approval references,
graph-export digest, original B1 readiness, and budget/capacity quantities and
units. It is omitted from ordinary B2 claims, preserving their serialized
shape and the v1/v2 hash behavior. The machine-readable admission fixture
contains accepted and rejected cases for stale graph/source/journal pins,
missing approvals, unknown or insufficient budget/capacity, expiration and
stale queue snapshots. Its unknown-readiness case proves that operator/G2
approval does not rewrite B1 readiness.

Fixture:
`rust/noncore/project-task-journal/fixtures/admission-preflight.v1.json`;
raw-file SHA-256 (including final LF):
`a0756a5ca4c20bac0346bfb612a29ea1fecca4847ca2b35186cc1de398310ce3`.
Stable and Rust 1.70 each pass all 48 journal tests. This includes event
serialization compatibility for B2 claims without admission evidence and
append/restart/exact-retry reconstruction for a claim carrying approval
provenance. Formatting and diff checks pass.

This is a deterministic preflight, not an authorization service: approval
references, the graph export and source revision vector are caller supplied;
the adapter does not authenticate grants, check host leases, reserve live
capacity, append, or dispatch. Queue and graph projection remain owned by B1.
Python `OutcomeStore` remains the canonical writer. Durable pause/steer/resume/
revoke, B3 runtime integration, native platform qualification and G2/G3/G4
remain open.

## B3 durable coordinator controls

`admission_adapter::prepare_control` prepares durable pause, steer, resume and
revoke transitions for one complete `TaskAddress`. Each `CoordinatorControl`
event pins the B1 snapshot digest and source revisions, current task revision,
expected coordinator epoch, next epoch, approval reference, idempotency key and
receipt. `FileJournal::append` rechecks the task revision, snapshot, source
vector, status transition and epoch under its lock; replay reconstructs the
coordinator status and directive.

Pause blocks subsequent claims while leaving a current claim live. Steer is
accepted only while paused and its directive remains after resume. Revoke is
terminal, cancels the current claim generation, and fences its completion.
Exact retries return the original event and receipt, including after another
event advances the task revision. A journal test pauses task A, rejects its
replacement claim, and admits independent task B on a disjoint path. The
coordinator state is per task address;
it is not a portfolio-wide pause, auth grant, lease or dispatch mechanism.
Pause and revoke remain available when the caller's B1 snapshot has changed;
steer and resume require the snapshot pinned by the paused state.

Fixture:
`rust/noncore/project-task-journal/fixtures/coordinator-control.v1.json`;
raw-file SHA-256:
`61acf095896f6709390c5f88be5b54dae4478b32dc7d0730e6f807432a31c321`.
The fixture-driven transition test plus a lost-reply-after-revision test cover
pause, claim refusal, steering, resume, revoke, cancellation, terminal state,
stale epoch rejection and receipt identity. The complete crate suite now has 50
tests on stable and Rust 1.70; Windows GNU and MSVC test targets compile under
Rust 1.70. The external six-case claim harness passes against this worktree via
a disposable manifest copy. No external integration checkout was modified.

This advances only the offline B3 contract. B3 scope beyond one task address,
consumer authorization, native platform behavior, runtime integration,
production ownership, packaging and rollback remain open. G2/G3/G4 remain
unchanged.

## B2/B3 external retest checkpoint (December 17)

The external claim-check suite was rerun against the current B2 journal using
the fixture's private temporary directories, `TMPDIR=/tmp`, the disk-backed
Cargo target under `/applications/data`, and two build jobs:

```sh
CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-cargo-target \
CARGO_BUILD_JOBS=2 TMPDIR=/tmp cargo test --offline --locked \
  --manifest-path /applications/data/projects/ozmadev/integration/ozagia-claim-check/Cargo.toml
```

All six external cases pass: preview is required for low-level claims, a higher
epoch cannot steal an active claim, re-preview cannot remove a live conflict,
expired overlapping handoffs replay at their authenticated decision time,
cross-writer race/restart has one winner, and cancellation fences stale senders
while exact lost-reply retry deduplicates. The journal crate independently
passes 50/50 tests with `--offline --locked`. The failed-patch residue was
removed before testing; the tested worktree was clean before this handoff
update.

Consumer contract fixture:
`rust/noncore/project-task-journal/fixtures/b3-public-contract.v1.json`;
raw SHA-256 (including final LF):
`16f115d4f46b009fb0fa2497574f9886d96ec10c28050e9236f0161ee2ccd7ef`.
The frozen Rust crate and lockfile are in local history beginning at
`7886453ce8843dd7513a1e11b9b3e20d36f71154`; latest tested source before this
handoff-only update is `ffc0162aaef24cc27688616430833f3f23f42b28`.

This remains an offline adapter and replay contract. The integration checkout
was not modified, and no graph, production authority, release, push or merge
was performed. G2/G3/G4 remain intact; consumer-owned cross-checkout join,
native platform qualification, runtime integration, packaging and rollback
remain open.

## B3 allocation preview and B4 replay alignment (December 17)

`allocation_preview::preview` adds a pure greedy preview over the existing
`ozagia.portfolio-queue.v1` projection. It requires the caller's expected
snapshot digest and unit-labeled shared budget/capacity pools, accepts
caller-pinned estimates keyed by project and task ID, and processes only B1's
sorted candidate rows. Each candidate consumes both pools or neither. Missing
estimates, insufficient resources and preserved unknown readiness appear as
explicit warning codes. Blocked, unknown, verified-done and ambiguous B1
categories pass through unchanged; dependencies are not recomputed and
candidate readiness is never upgraded. The result is marked
`preview_no_reservation`; it does not append, reserve, dispatch or write a graph.

Machine-readable fixture:
`rust/noncore/project-task-journal/fixtures/allocation-preview.v1.json`;
raw SHA-256:
`f11f6a789b3b8dfab1c6de932d725c3321faaa14f411d604e89c93ff7bf9fa55`.
It covers greedy shared-pool allocation, continuing past an unaffordable
candidate, preserving an `unknown` readiness, unknown estimates, unchanged
blocked/unknown/done/ambiguous classifications, stale snapshot refusal,
unsorted candidates, duplicate estimates and estimates for non-candidates.
The expanded public contract fixture SHA-256 is
`16f115d4f46b009fb0fa2497574f9886d96ec10c28050e9236f0161ee2ccd7ef`.

For B4 replay, the existing acceptance oracle is
`feat/ozma-bootstrap-b4@c342d4241af1834c869ed858c22678ca9deb50c0`,
`tests/test_harness_native.py::test_bootstrap_b4_lost_edit_reply`. It interrupts
after the edit transaction commits but before the tool acknowledgement, checks
the intended workspace hash and backup, and refuses to replay the stale edit.
The Rust route projection now restores task revision, attempt, phase, route ID,
and a structured recipient operation ID from replayed measurements. Tests
separately represent an acknowledgement lost after a recipient effect was
observed and a recipient effect not observed; neither earns an independent
verdict. The projection also retains decisive route exclusion reasons. These
are caller-supplied observations and are not authenticated by this offline
reducer.

The bootstrap inquiry rule is preserved from
`docs/plans/2026-12-17_adaptive_model_routing.md` (raw SHA-256
`ad66e4c139f9ad7b2a570c5cbb374daa84648c07b764f142eededcdac84c836e`): reuse
valid task evidence, ask only for missing decisive information, and reopen the
brief when commitments change. This B3 preview makes no recipient-outcome,
contribution or alternative-cost claim. B4 records recipient outcomes; B6
reports adequacy, contribution and relative cost independently. No model
selection or effect admission is introduced here.

Verification on Linux used `TMPDIR=/tmp`, Cargo target
`/applications/data/projects/ozmadev/.ozagia-cargo-target`, and two jobs.
Stable and Rust 1.70 each pass all 53 journal tests; the external B2/B3 claim
harness passes all 6 cases. The B1 queue source used for the contract is
`ozagia-bootstrap` commit
`a9e2af56589a66dba2277a83ffe1de2ee54b1bb8`. No `/dev/shm` use, graph write,
bootstrap checkout modification, or production authority was added. G2/G3/G4
and the existing platform, parity, packaging and rollback gates remain open.

## B3 producer-consumer identity correction (December 18)

The B3 qualification fixture had used local IDs such as `A`, while the actual
B1 `ozagia.portfolio-queue.v1` producer emits candidate IDs as
`project:plan:local_id` and preserves `source_revision_state`. Comparing only
the local ID could not bind a real B1 candidate, and could not distinguish the
same local ID in two plans. `qualified_adapter::qualify_candidate` now forms
and compares the full canonical B1 ID, rejects delimiter ambiguity in the
project/plan/local-ID components, and requires current source revision state.
The admission evidence test also locates rows by canonical identity. Fixtures
now use B1-shaped candidate IDs and current revision state, including the same
local ID in two plans; wrong-plan and stale/missing revision cases fail closed.

The disposable cross-check calls `ozagia_portfolio_queue::project` from the
current bootstrap checkout and feeds its serialized output directly to the
B3 adapter. It passes 1/1: both same-named tasks from separate plans qualify
to their exact addresses, while a nonexistent plan is rejected. B1 was at
`ozagia-bootstrap@3da06ae8a7623aaebbeca5a19460364644d6d1ca` during the fresh
build; `rust/noncore/portfolio-queue/src/lib.rs` SHA-256 was
`b179cca0b98bbd920deec45da5d5cda14a196cc8d1efda2b88dc8032e14625e6`.
The bootstrap checkout's existing dirty files were not modified. The B3
journal crate passes 54/54 tests on stable and Rust 1.70; formatting passes.
The updated qualified-candidate and admission fixture SHA-256 values are
`c192ce2f4720d7e1e4ff47b21bb8aa7affb171be82502f75332875c21c57623b` and
`a0756a5ca4c20bac0346bfb612a29ea1fecca4847ca2b35186cc1de398310ce3`.
The crate manifest now includes its package description and repository URL;
offline stable and Rust 1.70 package verification pass with 21 and 19 archived
files, respectively, without the previous metadata warning. `Cargo.lock` was
unchanged (SHA-256
`421e802c3fcad4fac9c1022fad9f3b50aa1357359696b43f51353c146c3283f7`).

This closes a queue-shape contract defect only. B1 remains the queue/graph
owner; this adapter still cannot authenticate authorization, verify the
caller-provided revision vector, append, or dispatch. No B1 files, graph state,
production authority, or branch pins changed. Python `OutcomeStore` remains
the canonical writer; G2/G3/G4 and packaging/platform/rollback gates remain
open.

### December 18 integrated O7+B3 retest

O7 and B3 were merged as separate histories in
integration/ozagia-rust-20261218. B3 source tip
6b88370cc339932172b76fc15fa2dad124459332 contributes 16 commits from the
common base. Reconciliation preserves the B3 admission/coordinator/allocation
contracts alongside O7's independent read-only journal verifier and supports
both nested B3 recipient measurements and explicit GE12 outcome fields.

The integrated standalone journal tests pass 58/58, and the disposable
six-case external claim-check passes 6/6 with its dependency redirected to the
integration journal source. It uses the read-only portfolio queue crate from
ozagia-bootstrap@a2514c2ecd2c713c9d2937cbd44e040aecf5bf3a; bootstrap files
were not changed. Config-loader fixtures pass 16/16 and daemon wire fixtures
pass 8 plus 3 reply-ID cases. All commands were offline, used TMPDIR=/tmp,
one Cargo job, and disk-backed targets under /applications/data.

Integrated source SHA-256 values: src/lib.rs
141540f818a38cb42e73f5473c56575665a307c2e6eb02fda6922346dda2359d;
src/route_evidence.rs
49273fa226aa5044c8529ce10252efe4810bc9fa578661c9c7edace6946e56f3.
The fixture hashes are recorded in the implementation DAG. This evidence
remains contract-level and does not grant graph authority, host leases, runtime
dispatch, or close G2/G3/G4, package/security, or rollback gates.

### B2 Windows backend integrated source evidence

The B2 Windows implementation from codex/b2-windows-journal at
fd5de0ea3ea54a73d8fd86045839af2ab57ba506 is present in this branch.
journal_windows.rs SHA-256:
5fcae25b2b03a4fc64bc67eeb0889e49636337b14656f61426c210721da81ecd. It uses
drive-letter-only paths and handle-relative NtCreateFile operations; pins
ancestors while rejecting reparse points and multiply-linked journal files;
checks directory owner and DACL mutation grants; protects journal and lock
files with owner-only ACLs; and serializes append, replay, and truncation with
LockFileEx. It does not rewrite parent ACLs. UNC/device paths are unsupported,
and power-loss durability for a newly created directory entry is not claimed.

The source-branch record reports Linux tests on stable and Rust 1.70, Windows
GNU/MSVC test compilation, stable/Rust 1.70 package checks, and Windows-target
tests under Wine. Wine cannot expose the created directory symlink through
symlink_metadata, so the reparse assertion did not execute. Native Windows ACL,
reparse, lock, replacement, concurrent-writer, and commit-uncertainty tests
remain required. The integrated B3 Linux tests and external claim-check are
reported above; they do not constitute native Windows qualification.
