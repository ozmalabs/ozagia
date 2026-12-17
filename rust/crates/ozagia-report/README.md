# `ozagia-report`

This crate starts the report-domain port with the pure aperture definition
validator from `ozagia.core.apertures`. `validate_aperture` normalizes one
JSON-compatible definition and returns field-specific errors without changing
the input.

The crate does not load TOML, discover built-in or repository apertures, merge
overrides, read graph snapshots, or produce graph views. Those operations
remain in Python until their own source, filesystem, and graph dependencies
have parity evidence. Python remains the runtime authority.

`serde_json` is the only normal dependency. The locked Rust workspace and a
Python source validator consume the same corpus at
`rust/crates/ozagia-report/fixtures/aperture-validation/cases.json`.

```sh
python3 rust/scripts/validate_aperture_fixtures.py
TMPDIR=/tmp CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-cargo-target \
  CARGO_BUILD_JOBS=2 cargo test --offline --locked -p ozagia-report \
  --manifest-path rust/Cargo.toml
```
