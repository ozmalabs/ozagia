# Reviewing an inventory without granting writes

Use `python -IB -m ozagia.inventory_review_cli STATE GRAPH --subject-only` from the
clean deployed checkout. The export reconstructs both reports, checks the runtime
and compares the pinned source of each writer. Recreate it after any change to
the portfolio, gate packet, evidence or runtime. `run` must match even when the
inventory content digest is unchanged.

An independent host supplies a trusted policy outside the event directory. Its
JSON keys are `scope`, positive integer `epoch`, `writer`, `designation`, `review`,
`valid_from`, `expires_at` and `revoked` (a list of revoked ledger points). Each
role contains `principal` and `key` (lowercase hex Ed25519 public key). The host
must authenticate policy provenance and currency, establish distinct identities
and key custody, and supply a trustworthy system clock. Times are Unix seconds.
Never derive this policy from a submission. Use separate identities for the
writer, designating authority and independent reviewer.

The `--events` input is a JSON object with `designation` and `review` OzmaDelta
envelopes signed by the respective policy principals. The first ledger kind is
`org.ozagia.inventory-designation/1` with no parents. The second is
`org.ozagia.inventory-review/1` with only the first point as parent. Both use the
policy scope. Each `ref` contains exactly the exported fields plus `writer`,
`epoch`, `issued_at`, `expires_at` and `decision`. The decisions are respectively
`designate` and `accept_inventory`. Do not include private keys or grants.

Supply `--policy POLICY --events EVENTS --sdk SDK_REPO` instead of `--subject-only`
to compare a pair. This needs Linux bubblewrap, the pinned SDK object and system
Python with cryptography. A successful match is a read-only observation. It never
changes B0, acquires a lease, approves G2, publishes or dispatches. A local policy
file alone cannot establish an independent trust root or detect policy rollback.
