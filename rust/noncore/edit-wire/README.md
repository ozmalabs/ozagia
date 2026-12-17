# edit-wire

Standalone, contract-only JSON schema for the `ozagia.edit.lossless` leaf. It
has its own Cargo workspace and is intentionally not included in `rust/`'s
workspace. It performs no text operations, I/O, Python bridging, parsing,
dispatch, or writes.

Requests contain `version: 1`, an `op`, and operation-specific fields.
Unknown fields and explicit `null` in place of a typed field are rejected.
The supported operation names are `from_lines`, `from_leaves`, `from_python`,
`render`, `replace`, `insert`, `delete`, `cst_records`, `stats`, and
`capabilities`; this crate validates their request shapes only. Capability
discovery is a zero-argument operation; the host reports its own tokenizer
availability in the response. Successful responses echo `op`; the closed
result schema is checked against that operation, and unknown payload fields
are rejected. Errors may omit `op` when a request cannot be parsed.

Offsets and record boundaries count Unicode scalar values, matching Python
`len(str)`, and are signed 64-bit integers. Shared fixtures specify exact text
and leaf records, stats, stable error codes/messages, and capability reporting.
The Rust tests check strict request and response round trips and bind each
success payload shape to its operation. The Python validator independently
exercises all `LosslessText` fixtures, including Python token leaves and exact
range and round-trip errors. For `LosslessText` failures it also checks the
shared wire error category (`range_out_of_bounds` or `invalid_leaves`) against
the failure operation. The Python capabilities oracle probes
`LosslessText.from_python` by tokenizing the shared sample and checking its
rendered text, leaves, and stats; the Rust fixture's `from_python: false`
remains the pure crate capability declaration.

Dependencies are pinned to serde 1.0.215 and serde_json 1.0.133 for Rust 1.70.
The standalone lockfile also pins compatible transitive proc-macro dependencies
so the fixture tests build on that baseline.
