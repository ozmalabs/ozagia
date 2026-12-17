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
readable with its historical replay behavior. The journal suite passes 44/44;
the stable external claim-check suite passes 6/6, including all four reproductions,
race/restart, and cancel/lost-reply. Cargo 1.70 cannot parse that external
crate’s version-4 lockfile, so its cross-version probe stops before compilation;
the journal crate itself passes all 44 tests on Rust 1.70.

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
`d01bce2e0b3f0c33e1d5e470042685c8782ac4466aba7906553a0ce5a2f3b725`.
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

### GE12 recipient-outcome reconciliation

At a material routing decision, frame the recipient, requested operation,
acceptance evidence, and alternatives (continue/reconcile, deterministic effect
inspection, recipient inquiry, or reroute). Assess recipient outcome,
contribution, and alternative cost separately; do not combine incomparable
costs into a scalar. A lost acknowledgement and a missing recipient effect are
separate outcomes. B2 now accepts optional caller-supplied `operation_id` and
`decisive_warnings` on decision events, plus distinct `acknowledgement`,
`recipient_effect`, and `recipient_effect_evidence` observations on finish
events. A non-unknown recipient effect must carry non-empty references in the
dedicated finish-event field. Replay
restores the explicit operation ID and warning values; it leaves identity
absent when older events do not carry an operation ID, instead of misusing the
event ID. Tests replay a lost acknowledgement alongside both `observed` and
`missing` effect states and prove neither is inferred from the other. These
references are caller-supplied provenance, not independently authenticated
recipient receipts; the journal append receipt also remains separate from
recipient-effect observation. Process-intent replay retains the original
`call_id` and receipt. This is a contract improvement and consumer handoff, not
new dispatch authority. Apply the B4 inquiry rule from
`ozagia-bootstrap/docs/plans/2026-12-17_adaptive_model_routing.md` when the
missing recipient evidence could change the choice; preserve original evidence
and reassess dependent decisions.

**December 18 refresh:** the journal crate passes 48/48 tests on stable and
Rust 1.70. The external Linux claim-check passes 6/6 against bootstrap
`242dc14c59f2d1f09a2b77d7ea9ae335e6384a72` and journal branch
`2177379f9244e6678fde21b39c5dbdbe3c220601`; its disposable
`tests/claims.rs` SHA-256 is
`e54a28ab4fa72ee2ce6653ab2a232978d8e70ad734ec0a9ec6630e089b436abc`. The test
fixture pins `source_revision_state: current` for candidate queue rows. These
remain offline contract tests with synthetic approval and private temp state;
no graph write or production authority.

The GE12 machine-readable replay fixture is
`rust/noncore/project-task-journal/fixtures/route-outcome-ge12.v1.json`,
SHA-256 `5cd412a116b91b2a0c18ae40b2bcaaf4b4b838230d242a371d3543ea10c19491`.
The crate test consumes it and covers both lost-acknowledgement plus
observed-effect and lost-acknowledgement plus missing-effect cases, preserved
operation IDs, and decisive warnings. `route_evidence.rs` SHA-256 is
`0bec6a08f2f4ed798772d70c61d245e9c7034860a65bd6ff1fb62d78fd76f7e9`.
Stable Cargo verifies the 16-file crate archive and Cargo 1.70 verifies the
15-file archive from a clean disk-backed scratch copy; both include this
fixture and use no repository build targets.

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
`dc8808c608ff148067a044009fd7748d7adecc0184b418c664d07ffae4696eb1`.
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
## Windows journal backend checkpoint (December 18)

The formerly fail-closed Windows `JournalAccess` now has a separate
`src/journal_windows.rs` implementation. It accepts drive-letter paths only,
normalizes traversal without escaping the volume, opens components relative to
pinned handles with `FILE_OPEN_REPARSE_POINT`, denies delete sharing, rejects
reparse entries and multiply-linked files, validates every ancestor's owner and
DACL mutation grants, and does not rewrite parent directory ACLs. Journal and
lock files are opened relative to the pinned parent and set to protected
owner-only DACLs. Journal file opens for replay, append and truncation deny
other handles while the cross-process lock is held; lock-file DACL hardening
first excludes concurrent writers, then opens the stable handle for
`LockFileEx`. Append seeks to EOF under that lock, then flushes the file.
Directory-entry power-loss
durability is not claimed because Windows lacks a portable parent-directory
flush here. UNC paths remain unsupported.

Stable and Rust 1.70 each pass 48 Linux journal tests. `cargo check --tests`
passes for `x86_64-pc-windows-gnu` and `x86_64-pc-windows-msvc` on stable and
Rust 1.70. Stable `cargo package --offline --locked --allow-dirty` verifies
18 files. Cargo 1.70 package verification passes with a vendor directory
generated from the locked dependency set; its 16-file archive contains
`src/journal_windows.rs`. Two Windows-only tests cover append/replay/idempotent
retry and hard-link rejection. Stable and Rust 1.70 each pass all 44
Windows-target tests under Wine, including both Windows-only cases; this is
supplemental runtime evidence, not native Windows qualification. Native Windows
ACL inheritance, reparse, lock, concurrent writer, replacement and
commit-uncertainty tests remain required before platform parity. Windows runtime
routing remains closed; Python `OutcomeStore` remains the canonical writer and
no graph state changed.

`src/journal_windows.rs` SHA-256:
`5fcae25b2b03a4fc64bc67eeb0889e49636337b14656f61426c210721da81ecd`. A fresh
disposable copy of `integration/ozagia-claim-check` was retested offline against
this worktree and the local bootstrap path dependency: 6/6 pass, including
preview requirement, live-claim fencing, race/restart, expired overlap replay,
cancellation, and lost-reply deduplication. `tests/claims.rs` SHA-256 remains
`e54a28ab4fa72ee2ce6653ab2a232978d8e70ad734ec0a9ec6630e089b436abc`. Journal
source HEAD is `c2ee8677fe5529b932509ef746c99bfd47253d40` plus this uncommitted
Windows backend slice; bootstrap HEAD is
`941c048c3f60fcdae48e50f860bff2c5e90d79dc` with a docs-only dirty change and
untracked Cargo targets. This integration evidence exercises Linux behavior;
it provides no native Windows qualification.

### December 18 exact-worktree retest and GE12 review

The B2/B3 six-case claim-check was rerun from a disposable copy whose journal
dependency points directly to this `codex/b2-windows-journal` worktree (the
checked-in integration manifest otherwise points to the separate I0o
hardening worktree). All six cases pass: preview required, active-claim
fencing, live-conflict preview refusal, race/restart, expired-overlap replay,
and cancellation/lost-reply idempotency. The probe source SHA-256 remains
`e54a28ab4fa72ee2ce6653ab2a232978d8e70ad734ec0a9ec6630e089b436abc`.
The journal crate passes 48/48 stable Linux tests, including the B3 public
contract and GE12 replay fixture. Builds used `TMPDIR=/tmp`,
`CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-cargo-target`,
and two jobs; `/dev/shm` was not used.

GE12 replay retains operation identity and decisive warnings on the decision
projection. A lost acknowledgement remains independent from recipient effect:
the fixture demonstrates both observed and missing effects with explicit
evidence references. Recipient outcome, contribution, and alternative cost
remain separate projection dimensions; contribution and alternative cost are
unknown absent evidence. Where missing recipient evidence could change the
choice, the B4 inquiry rule applies before rerouting or retrying. This records
the current evidence boundary and grants no dispatch authority. The GE12
fixture SHA-256 remains
`5cd412a116b91b2a0c18ae40b2bcaaf4b4b838230d242a371d3543ea10c19491`; the B3
public-contract fixture SHA-256 remains
`d01bce2e0b3f0c33e1d5e470042685c8782ac4466aba7906553a0ce5a2f3b725`.

### December 18 Windows test addendum

Added disposable Windows-target tests for rejecting a parent directory that
grants `FILE_ADD_FILE` to Everyone and for rejecting a directory reparse point
without creating journal or lock files at its target. The ACL probe saves and
restores the fixture directory's original DACL. The reparse probe skips with
an explicit diagnostic when symlink creation or metadata is unavailable; Wine
reports successful creation but does not expose the symlink through
`symlink_metadata`, so that assertion did not execute under Wine and still
requires native Windows evidence.

Stable and Rust 1.70 each pass 46/46 Windows-target tests under Wine; the
Everyone ACL rejection and append/replay/idempotency/hard-link tests execute.
An initial Rust 1.70 Wine run encountered leftover fixture state after Wine
reused a process ID; the contention test now removes stale journal, lock and
gate files before setup, and the repeated complete run passes. Both toolchains
pass the 48-test Linux suite. Stable and Rust 1.70 package verification pass
(18 and 16 packaged files, respectively); Rust 1.70 uses the locked vendor
directory above. Formatting passes. These Wine runs remain supplemental and
do not qualify native Windows locking, ACL inheritance, reparse traversal,
replacement or commit-uncertainty behavior. The Windows backend remains opt-in.
MSVC-target test code passes `cargo check --tests` on stable and Rust 1.70.
Linking the MSVC test binary is unavailable because `link.exe` is absent on
this host.

### December 18 bootstrap checkpoint `25bf4b66563bf5484623721c6ffefcf57f8617e3`

Added `rust/noncore/project-task-journal/src/audit_reader.rs`, a separate
read-only parser for caller-supplied B2 journal bytes. It independently checks
v1/v2 canonical record lines, decision-time-aware SHA-256, sequence and
previous-hash continuity; it reports a torn suffix without truncating it. It
extracts qualified claim identity, snapshot/source revisions, owner/generation,
decision time, idempotency key and receipt, plus the route evidence records
with their sequence and receipt. It neither opens a path nor calls
`FileJournal::replay`, `append`, or the qualified adapter.

`independent_reader_verifies_qualified_claim_and_recovered_route_outcome_at_one_cursor`
appends a disposable snapshot-qualified claim, retries after the original
receipt (lost-reply deduplication), appends GE12 decision/start/finish facts,
then compares the independent reader's cursor and head hash with
`FileJournal::replay`. It replays the independently extracted route stream at
that exact cursor and verifies operation ID, decisive warning, lost
acknowledgement and observed recipient effect. The test is synthetic: its
snapshot digest and revisions are fixture references, not an authorized B1
manifest export or a live eligible task. The independent component is the
byte reader and chain verifier; outcome semantics still use the existing
`route_evidence::replay` reducer, so this is not a second reducer or adapter.

The full disposable journal crate suite passes 51/51 on stable and Rust 1.70
Linux with one Cargo job, disk-backed `/applications/data` target storage and
`TMPDIR=/tmp`.
The two new audit-reader tests also verify v1 compatibility, torn-tail
non-mutation and rejection of a damaged complete-record hash. No bootstrap
checkout files were changed.

The six external B2 claim acceptance cases were copied into a private
`/applications/data/projects/ozmadev/ozagia-current-claim-check.*` harness
whose journal dependency points directly to this checkout and whose queue
dependency points to the pinned bootstrap checkout. The current source passes
6/6: preview required, live-claim fencing, conflict-preserving re-preview,
race/restart, expired-overlap replay, and cancellation plus stale-sender
fencing/lost-reply deduplication. Probe source SHA-256:
`0947d3160116d0c2272ecd6d71343c31c77fdeaba0851302674fbd3a14377db5`.
For the requested exact alignment, reran the same probe against
`portfolio-queue` exported from bootstrap commit
`25bf4b66563bf5484623721c6ffefcf57f8617e3` into a private scratch directory;
the journal dependency still points to this checkout. It also passes 6/6 with
`CARGO_BUILD_JOBS=1`, `TMPDIR=/tmp`, and
`CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-cargo-target`.
The probe source hash is unchanged. No bootstrap checkout files were changed.
The pre-existing integration manifest was also run and passed 6/6, but its
journal path dependency targets `ozagia-i0o-hardening@c2ee867`, so that run is
separate evidence and is not counted as validation of this checkout. No
checkout outside Ozagia was edited.

The exact bootstrap integration gap remains: B2 `QualifiedClaim` stores the
portfolio/project/plan/task address, queue snapshot digest, source revision
vector, task revision, paths, caller owner, local generation/expiry and
idempotency receipt, but it carries no host lease ID/fencing token, authorized
operator/G2 proof, or authenticated digest/reference to the exact graph
artifact. `RouteOutcomeEvidence` stores task revision, attempt, phase, scope,
event ID, receipt and structured outcome, but does not bind that outcome to the
claim receipt/hash or host lease generation. Consequently the independent
reader can prove what the disposable B2 journal durably recorded at its cursor
and preserve recipient outcome independently from acknowledgement; it cannot
prove that a host-authorized, live lease owner performed that effect. The
bootstrap owner must specify the host lease/epoch binding, approval and graph
artifact provenance, and claim-to-outcome reference before joining B2 to real
queue admission. The exact exported candidate, owner, lease, G2 and graph
artifact are absent from checkpoint `25bf4b66`; the next proof is owned by the
bootstrap/B3 host integration, not another adapter in Ozagia.

`audit_reader.rs` SHA-256:
`2f0a9dc7618770de9e420d489e6c01ce0f8c99269c6d5461cd843889cb748b11`.

`src/lib.rs` SHA-256:
`38a76dd85415fd2708125d4de462dc3a25720190539d1319e45db09321169203`;
`Cargo.lock` SHA-256 remains
`421e802c3fcad4fac9c1022fad9f3b50aa1357359696b43f51353c146c3283f7`.
