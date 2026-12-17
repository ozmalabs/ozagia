# R7 graph-kind projection handoff

**Checkpoint:** `codex/ozagia-o6-graph-kind` (based on the R6 report crate).
This adds `ozagia_report::graph_kind(&Value)` as a public pure helper over a
dev-memory snapshot or research bundle. It shares the detector used by
`build_view`, including optional `bundle` unwrapping and the Python-compatible
fallback when `bundle` is not an object.

The shared fixture is
`rust/crates/ozagia-report/fixtures/graph-kind/cases.json`, SHA-256
`fb05f54ec4d4b45584d6012eade5b4401d869541da0f2febcc34ce4c5796ad81`.
Eight cases cover dev-memory, research, nested bundles, malformed input,
unrecognized input, error parity, and input immutability. Both languages run
the same fixture.

GE12 consumer boundary: this projection classifies graph input only. The R4
view fixture already keeps lost acknowledgement separate from missing
recipient effect, restores operation identity, and retains decisive warnings.
Recipient outcome observation remains a B4 input; contribution and relative
alternative cost remain separate B6 evaluation dimensions. This helper does
not estimate or collapse them. For any future adaptive routing decision, reuse
valid task evidence, ask only for missing decisive information, compare with
doing nothing, and report inquiry cost separately from recipient outcome, as
specified by the adaptive-model inquiry rule.

Verification: Python parity validator passes; locked offline Rust workspace
tests pass with two jobs and disk-backed `CARGO_TARGET_DIR`; formatter and
diff checks pass. No runtime dispatch or authority change.
