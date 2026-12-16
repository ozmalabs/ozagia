# edit-wire

Standalone, contract-only JSON schema for the `ozagia.edit.lossless` leaf. It
has its own Cargo workspace and is intentionally not included in `rust/`'s
workspace. It performs no text operations, I/O, Python bridging, parsing,
dispatch, or writes.

Requests contain `version: 1`, an `op`, and operation-specific fields.
Unknown fields are rejected. The supported operation names are `from_lines`,
`from_python`, `render`, `replace`, `insert`, `delete`, `records`, `stats`,
and `capabilities`; this crate validates their request shapes only.

Offsets and record boundaries count Unicode scalar values, matching Python
`len(str)`, and are signed 64-bit integers. Response result payloads are opaque
JSON at this boundary. Shared fixtures specify exact text and leaf records,
stats, stable error codes/messages, and capability reporting. The Rust tests
check strict request and response round trips. The Python validator
independently exercises `LosslessText` against successful text operation
fixtures.

Dependencies are pinned to serde 1.0.215 and serde_json 1.0.133 for Rust 1.70.
The standalone lockfile also pins compatible transitive proc-macro dependencies
so the fixture tests build on that baseline.
