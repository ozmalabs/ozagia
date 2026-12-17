# B3 disposable B1-admission to B2-journal integration

2026-12-17 · `ozagia-bootstrap-01` · temporary Linux-only offline acceptance harness.

An uncommitted harness under `/tmp/ozagia-bootstrap-b3-join` depends by local path on this branch's `rust/noncore/portfolio-admission` and the sibling `ozagia-i0o-hardening/rust/noncore/project-task-journal`. It implements the admission `ClaimJournal` trait by decoding the adapter's `QualifiedClaim` JSON wire event into B2's distinct `Event` type and calling the actual `FileJournal` append/replay operations. This directly exercises the explicit handoff rather than introducing another in-repo journal or writer. The first run exposed B2's secure private-parent requirement; the harness uses mode 0700 state dirs and `TMPDIR=/tmp` because this environment sets TMPDIR to a shared recovery directory. The bridge preserves B2 cancellation error `Cancelled` and revision semantics.

Exact verification:

```sh
cargo fmt --manifest-path /tmp/ozagia-bootstrap-b3-join/Cargo.toml
TMPDIR=/tmp cargo test --offline --manifest-path /tmp/ozagia-bootstrap-b3-join/Cargo.toml
cargo fmt --manifest-path /tmp/ozagia-bootstrap-b3-join/Cargo.toml -- --check
```

Result: 4 tests pass. They establish: (1) admission's exact qualified-claim event appends to actual B2 and replays across `FileJournal` reconstruction; retrying the exact event is idempotent and does not duplicate it; (2) stale snapshot refusal appends no event; (3) cancellation fences old completion and a strictly higher generation can replace the claim at the unchanged B2 revision; (4) actual B2 refuses an overlapping path across different task addresses, accepts a non-overlapping path, and exactly one concurrent claim wins for the same task identity. The initial race mistakenly used two task IDs and two paths; it correctly admitted both, so the fixture was tightened to same-task contention. That is positive evidence for B2's intended path-scoped concurrency, not an implementation change.

## Limits and gates

This is disposable test evidence, not a production adapter deployment. The harness is outside both repositories and is not committed; it has no grant/authentication issuer, secure path-to-checkout authorization, SDK host-lease integration, durable production writer, coordinator, dispatch or recovery process. The claim stays a B2 journal claim, not a host lease or task completion. Operator/G2 assertions and graph artifact pinning remain caller-provided and require trusted-host provenance. No sibling file was edited; all journal writes were in private `/tmp` test directories. No live driver/model, active transfer, production graph write, release, push or merge.
