# `ozagia-report`

This crate starts the report-domain port with the pure aperture definition
validator from `ozagia.core.apertures`. `validate_aperture` normalizes one
JSON-compatible definition and returns field-specific errors without changing
the input.

`read_graph` reads one caller-supplied path, decodes UTF-8 JSON, and requires an
object. It returns typed error categories for missing paths, other read errors,
malformed JSON, and non-object JSON. The shared fixture compares those
categories with Python; parser and OS diagnostic text can differ. The helper
does no default-path discovery and is not wired to a runtime caller.

The crate does not load TOML, discover built-in or repository apertures, merge
overrides, or produce graph views from a filesystem source. Those operations
remain in Python until their own source, filesystem, and graph dependencies
have parity evidence. Python remains the runtime authority.

`serde_json` is the only normal dependency. The locked Rust workspace and a
Python source validators consume the same corpora at
`rust/crates/ozagia-report/fixtures/aperture-validation/cases.json` and
`rust/crates/ozagia-report/fixtures/read-graph/cases.json`.

```sh
python3 rust/scripts/validate_aperture_fixtures.py
TMPDIR=/tmp CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-cargo-target \
  CARGO_BUILD_JOBS=2 cargo test --offline --locked -p ozagia-report \
  --manifest-path rust/Cargo.toml
```
