# `ozagia-portfolio`

One bounded, read-only Rust CLI for clients that already have an authorized B1
portfolio snapshot. It composes the existing Rust view and queue reducers; it
does not discover repositories, parse manifests, resolve access grants, read
checkouts, write a graph, or claim/admit/dispatch tasks.

```sh
cargo run --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml -- brief 'sdk:plan:S1' < graph.json
cargo run --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml -- impact 'SDK stable interface' < graph.json
cargo run --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml -- critical-path < graph.json
cargo run --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml -- queue < graph.json
cargo run --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml -- work 'intent:qualified-id' < .ozagia/outcomes/journal.jsonl
cargo run --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml -- schedule < schedule-request.json
```

The Python `ozagia portfolio graph --manifest … --json` exporter remains the
explicit manifest/access boundary. Pass its exact JSON bytes to this command;
brief, impact, critical-path and queue responses carry the same source snapshot
identity. A `brief` preserves direct same-plan prerequisite consumers in its
`consumers` array and reports the stable qualified IDs reached through declared
impact links and resolved dependencies separately in `impact_consumers`.
Neither array changes task readiness or asserts that a downstream task is
blocked by an impact-only relation. Both Python and Rust clients fail closed
when the selected task or any reached consumer identity is ambiguous. Scoped
Python export filters revoked members and links before the Rust client
traverses this graph; the Rust client is a read-only reducer, not an
authorization boundary. Critical-path ordering follows only `depends_on` edges; declared
impact relations are excluded. Duplicate qualified IDs and known cycles return
`state=unknown` without an ordered path; unresolved dependencies result in
`state=partial`, never an asserted complete path. Input
is limited to 16 MiB. Errors go to stderr and return status 2 without JSON
stdout. Queue rows are projections, not execution authorization.

`schedule` accepts a JSON request with exactly `graph_json` and `inputs`. The
embedded graph is the authorized B1 JSON snapshot; `inputs` carries the same
`snapshot_digest`, optional caller-supplied capacity and remaining budget, a
budget unit, and optional per-candidate costs. Output includes initial and
remaining input capacity/budget values; these totals are arithmetic projections,
not acquired or reserved resources. It schedules candidates in
qualified-ID order, subtracting one capacity slot and the supplied cost for each
selected row. Missing capacity, budget, or task costs defer rows explicitly;
blocked, unknown-readiness, and ambiguous rows are never scheduled. It rejects
snapshot mismatch and cost entries for non-candidates. All budget/capacity
values are unverified caller inputs: this is a deterministic read-only proposal,
not an admission, reservation, claim, verified capacity reading, or dispatch.

Check offline with:

```sh
cargo fmt --manifest-path rust/noncore/portfolio-client/Cargo.toml -- --check
cargo test --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml
```

The `journal` command is a read-only envelope/cursor inspector for the canonical Python outcomes JSONL format:

```sh
cargo run --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml -- journal < .ozagia/outcomes/journal.jsonl
```

It bounds input at 64 MiB, each record at 32 KiB, each payload at 16 KiB, and payload structure at the Python journal's depth/node limits. It requires complete canonical JSONL records and verifies the v1 envelope schema, known event vocabulary, bounded envelope fields, contiguous sequence, `record_id`, `record_hash`, and `prev_hash` chain. It emits only cursor, record/intent counts, event counts, and head hash. Torn tails and malformed/corrupt envelopes fail closed; this command never truncates or writes. It does not validate event-specific payload schemas or replay task/work state.

The `work INTENT_ID` command verifies that same complete envelope/hash chain, then projects a bounded subset of canonical lifecycle records into a read-only intent-state, work, evidence and active-attempt view. Evidence rows preserve their journal record ID, sequence, source, refs, detail text and revision hash, with `stale` indicating the pin differs from the final intent revision. Evidence may refer only to a revision actually submitted or revised in this journal. Evidence source and refs are bounded by the Python journal contract (64 unique refs at most); detail is limited to 2,000 Unicode characters. This is a raw read-only projection, not evidence qualification or acceptance. It recomputes each intent revision's semantic SHA-256 from its canonical payload before trusting the revision pin, validates intent state transitions against the canonical accepted/running/waiting-decision/terminal lifecycle, disallows revisions after terminal intent states, and refuses new work or attempts after terminalization. It enforces supported work/attempt pins and state transitions and refuses unsupported work-affecting event families. A queued attempt's lease generation must remain identical when it starts; mismatched-generation replay fails closed. A finished attempt must likewise carry the active attempt's generation before the reducer closes its resumable state. Its exact supported payload and request fingerprint are checked before applying the outcome; a re-signed but altered detail/evidence/outcome cannot silently rewrite the finish request. Generic `work.interrupted` replay requires the exact canonical payload field set and request fingerprint, current revision binding, and a matching active attempt ID/state/lease generation/outcome before closing work and attempt state. Scope revocation interruptions are refused because this projection does not yet join the canonical project-scope revocation evidence. Work and queued attempts pinned to a superseded intent revision are explicitly marked `stale: true`; attempt starts are refused unless their work pin equals the current intent revision. A queued attempt may remain visible in the historical projection after its work is stale, but it is not claimable. It does not create claims, renew host leases, perform tool effects, resume a coordinator, or accept/reject outcomes; it is not a full port of the Python reducer.
