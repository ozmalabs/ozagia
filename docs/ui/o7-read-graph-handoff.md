# R8 explicit graph reader handoff

`ozagia_report::read_graph(path)` reads one explicit path, decodes UTF-8 JSON,
and requires an object. `GraphReadError` distinguishes missing files, other
read/UTF-8 failures, malformed JSON and non-object JSON. It performs no default
path discovery and is not wired to a runtime caller.

Shared fixture:
`rust/crates/ozagia-report/fixtures/read-graph/cases.json`, SHA-256
`468de097acfee0222047afd1b9f53f2ecb680efd5ec5797b0edcd7081dc26342`.
Six cases compare dev-memory and research values plus missing-path, read/UTF-8,
malformed-JSON and non-object categories with Python. Python oracle validation,
Rust `ozagia-report` tests on stable and Rust 1.70, formatting, diff checks, and
tests from the unpacked 19-file crate archive on both toolchains pass.

This remains partial. Serde JSON and OS diagnostic text can differ from
Python's messages; the path read is not root-confined or byte-bounded. The
reader must remain opt-in until those security and compatibility policies are
accepted and verified. No production routing or authority changed.
