# Offline scoped journal

This crate joins scheduled admission to the existing disposable B2 file
journal. It has no CLI, credential source, dispatch path or production
writer. The caller must supply an independently authenticated view and hold
the authority transaction through return. Lock order is external authority
first, policy directory second, journal third. The recheck callback runs under the journal lock and
must never re-enter it. Return `None` on revocation, changed inputs or
unavailable evidence. Do not reconstruct a grant from a journal receipt.

The qualified claim stores the two review references, resource facts and a
digest binding the issuer, inventory reference, selected writer, lease, exact
request and schedule. The digest is provenance only. Legacy events omit the
new field. The ordinary append path refuses scoped events. A duplicate must
still be active at the same revision and generation, with the original owner,
paths and scope. An expired, paused, steered, cancelled or consumed claim does
not become usable through receipt replay. No second journal is written.

Run `cargo test --locked --offline -- --test-threads=1` inside a private
Linux mount and network namespace with private scratch mounted at `/tmp`.
The twelve integration tests use synthetic authority and real file-backed
append/reopen. They cannot demonstrate an enrolled issuer or live lease.

`policy::PolicyStore::append` requires three detached Ed25519 signatures.
The policy contains a nonzero epoch, issuer ID and three distinct public
keys. Never load trust from an incoming claim. Each reviewer signs the exact
role-specific bytes returned by `review_bytes`. These include the key set,
policy epoch, grant references, lease, complete request, ordered inventory and
schedule. The current time is checked independently. The journal binds a
digest of all three reviewed messages and signatures; it stores no signing
keys. Changing the proof changes the claim identity. Never replay a legacy
unsigned claim as a signed one.

The host must check that the policy, lease, inventory and grant are still
current inside the locked callback. Key custody, identity verification,
enrollment, revocation and actual resource reservation are external. Public
test seeds are deliberately confined to `tests/recovery.rs`. Distinct keys
alone cannot establish independent human reviewers.

## Unix offline policy storage

Provision an absolute canonical private directory outside project and journal
storage. The sole reader accepts a regular single-link `policy.json` of at
most 65536 bytes, with no group or other write access. The JSON envelope has
`policy` (the `Policy` struct) and `signature` (64 octets). A fourth, distinct
root signs `Policy::review_bytes()`. Supply `Checkpoint` independently: the
root public key, current epoch and SHA-256 of the entire envelope. The reader
never creates a policy or learns the checkpoint from the envelope.

Administrators must serialize replacement with an exclusive lock on the same
directory, publish a fresh checkpoint for each revision, and retain revocations
when rotating keys. Hold the external authority fence first, then the policy
directory lock, then B2. The callback must check that the checkpoint and all
external inputs are still current. The reader checks the directory identity,
policy bytes, scope, receipt revocation and lifetime again before append.
Missing, suspended, stale, locked or changed policy blocks admission including
receipt retries. Restoring both the policy and its external checkpoint cannot
be detected locally. No operational checkpoint or signing service is provided.

## Scoped outcomes and restart

If the host retained the exact submitted event and successful append receipt
independently but crashed before persisting the new head, use
`JournalHead::recover_acknowledged` under the external fence. It checks one
adjacent idempotent record, the entire receipt and the strict journal tail.
Persist the updated head before releasing the fence. No event is appended
and no claim is activated. A lost acknowledgement, extra record or conflicting
history still requires independent reconciliation. Never use the journal
itself as the source of the expected event or acknowledgement.

The Unix facade enables the journal's `scoped` feature. Its raw locked append
is private. Once a task has scoped history, ordinary append can only record
cancellation and coordinator controls for it. Use `PolicyStore::append` with
the same signed inputs at each step: Claim, Decision, Start, Reconciled,
Verdict, Commit. Reopen the journal after interruption and inspect the last
record. Never repeat an edit on the strength of an earlier start or claim.

This contract covers one existing regular file (up to 65536 bytes), a named
attempt and a private, canonical workspace separate from policy and journal
storage. The host must exclude concurrent writers through return. Start checks
the base; reconciliation requires a changed product. A fifth distinct key
verifies the verdict over the exact claim, product digest, policy rubric digest
and result. Commit rechecks the product, signed result and verdict receipt.
A rejected attempt requires escalation or a fresh authorized claim. Commit
advances only a disposable journal revision. It does not publish a Git change.
The test's separate Python process checks fixture bytes. The fixture harness
owns all test keys and cannot demonstrate independent operational custody.

At a given task revision the journal permits one repair after a signed
rejection and explicit cancellation. The next grant must bind the same
snapshot, source revisions and path, increment generation by one, use a new
attempt and receipt, and include exactly one `repair:<verdict receipt>` in
`evidence_refs`. Start must match the rejected product. The reader rechecks
the previous verdict with the current verifier and rubric. Incompatible key
or rubric changes, missing evidence and a second failure require escalation.
The journal never generates successor grants or cancellation events.

## Journal continuity

Supply `PolicyStore.head` from a trusted host store separate from both the
journal and the policy checkpoint. Use `JournalHead::Genesis` only at the
explicit creation of a new empty journal. Missing host state must stop work.
Under the same external fence, call `confirm` on each new successful append
receipt, including controls and cancellation, then persist the head before
releasing the fence. A duplicate does not advance the head. The host owns
checkpoint integrity and durability; the sequence and parent hash guard
against confirming a skipped record or advancing from the wrong branch.

On restart, `JournalHead::recover` verifies the complete journal under lock.
Every scoped append independently repeats the comparison. A missing record,
unexpected extra record, torn write or checkpoint mismatch requires external
reconciliation. Never rebuild a lost checkpoint from the suspect journal.
Legacy replay still trims an incomplete tail after a valid unscoped prefix;
keep scoped and legacy journals separate. A partial first record is preserved.
The restart test uses a disposable checkpoint file and a fresh process. It
cannot detect simultaneous rollback of the journal and trusted host state.
