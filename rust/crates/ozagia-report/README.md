# `ozagia-report`

This crate ports the aperture validator, built-in catalog and deterministic
repository override merge from `ozagia.core.apertures`. `validate_aperture`
normalizes one JSON-compatible definition. `builtin_apertures` validates the
checked-in built-in catalog, and `resolve_apertures` merges caller-supplied
TOML contents by sorted filename, recursively merging tables while replacing
lists and scalar values.

The resolver performs no file discovery or file reads. A host must enumerate
`<root>/ozagia/apertures/*.toml` and supply bounded, safely-read contents. This
crate also does not discover graph/state roots or mount a runtime route. Python
remains the runtime authority until those source, filesystem, parity, packaging
and rollback gates pass.

`serde_json` is the only normal dependency. The locked Rust workspace and a
Python source validator consume the same corpus at
`rust/crates/ozagia-report/fixtures/aperture-validation/cases.json`.
The Python validator also checks
`rust/crates/ozagia-report/fixtures/builtin-apertures.v1.json` against the
authoritative built-in catalog.

```sh
python3 rust/scripts/validate_aperture_fixtures.py
TMPDIR=/tmp CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-cargo-target \
  CARGO_BUILD_JOBS=2 cargo test --offline --locked -p ozagia-report \
  --manifest-path rust/Cargo.toml
```
