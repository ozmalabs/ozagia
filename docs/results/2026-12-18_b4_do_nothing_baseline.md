# B4 inquiry baseline handoff (December 18)

The offline Rust `ozagia-route-policy` portfolio preview now requires an
explicit `doing_nothing` entry in the inquiry alternatives map. Previously any
nonempty alternatives set passed validation, allowing a routing inquiry to
omit the baseline required by `docs/plans/2026-12-17_adaptive_model_routing.md`.
The baseline's costs remain independent, nullable caller inputs; this change
does not estimate economics or infer that an unknown residual loss is zero.

The machine-readable example carries the baseline, and a regression test proves
that removing it fails closed. The focused `portfolio_preview` integration
suite passes 25/25 offline with `--locked`; formatting and `git diff --check`
pass. Build scratch used `/applications/data/projects/ozmadev/.ozagia-cargo-target`,
`TMPDIR=/tmp`, and two Cargo jobs.

This closes the inquiry-input omission only. Recipient outcome remains
`unverified` unless reported, then `reported_not_independently_verified`;
contribution remains `not_established_by_preview`; alternative cost components
remain separate caller supplied values. No model was called, no route was
selected, and no provider dispatch, graph write, production authority, or
approval gate changed. Python remains authoritative.

SHA-256:

- `src/portfolio_preview.rs`: `18734766b17347e92d64284a03b634b3d7e91db9dec68e747c012f09a9433159`
- `tests/portfolio_preview.rs`: `8f1de186bd640ecc9a346c19ab2fc686ceea7c13741a59d42a1f6a37c6b982ca`
- `portfolio-preview.example.json`: `e0ccda9c6f5296ea5a64000ced0ef4147f81538889c577d2f8e1c2601dac2187`
