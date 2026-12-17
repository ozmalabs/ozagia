# R8 bounded graph reader handoff

`ozagia_report::read_graph(root, relative_path, max_bytes)` uses
`ozagia-fs::read_bytes` to read an explicit root-relative graph file. It
requires UTF-8 JSON object input and distinguishes missing files, other read
errors, malformed JSON, non-object JSON, root escapes, oversized files and
negative limits. The Unix backend rejects symlink and non-regular targets;
non-Unix platforms currently fail closed.

Shared fixture:
`rust/crates/ozagia-report/fixtures/read-graph/cases.json`, SHA-256
`468de097acfee0222047afd1b9f53f2ecb680efd5ec5797b0edcd7081dc26342`.
Six Python/Rust cases compare dev-memory and research values plus ordinary
read/parse error categories. Rust security tests cover outside-root paths,
byte limits and symlink refusal. Python oracle validation, full workspace
tests on stable and Rust 1.70, formatting, diff checks and packaged-crate
verification pass. The archive tests pass on both toolchains with an explicit
local patch to the unpublished `ozagia-fs` dependency.

This remains opt-in. Serde and OS diagnostic text may differ from Python, and
the non-Unix `ozagia-fs` backend fails closed pending native platform support.
No default graph discovery, CLI/HTTP wiring, or production authority changed.
