# Offline scoped journal

This crate joins scheduled admission to the existing disposable B2 file
journal. It has no CLI, credential source, dispatch path or production
writer. The caller must supply an independently authenticated view and hold
the authority transaction through return. Lock order is external authority
first, journal second. The recheck callback runs under the journal lock and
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
The six integration tests use synthetic authority and real file-backed
append/reopen. They cannot demonstrate an enrolled issuer or live lease.

`append_scoped` requires three detached Ed25519 signatures. The host supplies
`Trust` separately, with a nonzero epoch, issuer ID and three distinct public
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
