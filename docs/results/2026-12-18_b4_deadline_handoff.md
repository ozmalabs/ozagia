# B4 explicit deadline handoff (December 18)

The Rust portfolio inquiry now requires a non-empty `deadline` statement and
preserves it in the assessment projection. The adaptive routing plan requires
the brief to state its consequence, affected parties, deadline and acceptance
evidence. Callers can explicitly say there is no fixed deadline; omission or
whitespace fails closed. This builds on the preceding B4 fix requiring the
`doing_nothing` alternative.

The full `ozagia-route-policy` crate suite passes 34/34 (26 portfolio-preview
and 8 replay tests) on stable and Rust 1.70, offline with `--locked`.
Formatting and `git diff --check` pass. Cargo build
targets are disk-backed under `/applications/data`; `TMPDIR=/tmp`, two jobs.

This is a preview contract only. Recipient outcomes remain unverified unless
reported; contribution remains unestablished by the preview; alternative cost
components remain separate caller-provided values. No route is selected, no
provider is called, no graph is written, and Python remains authoritative.
G2/G3/G4 and release/rollback approval gates are unchanged.

SHA-256:

- `src/portfolio_preview.rs`: `4cc377ee80e07a1aa3fa8f46ebd0c742e3cbebc75f7c9a900e05cab93c01014e`
- `tests/portfolio_preview.rs`: `59b352efeddb55779df20f433dd2efeb9b3d3a0da5f43e11a929875935c931b7`
- `portfolio-preview.example.json`: `fa1cd938961c489da77136ad809fcc7a04a7ad56ec86c690d7a712c5c166d387`
