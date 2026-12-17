# `ozagia-report`

This crate starts the report-domain port with the pure aperture definition
validator from `ozagia.core.apertures`. `validate_aperture` normalizes one
JSON-compatible definition and returns field-specific errors without changing
the input.

`builtin_apertures()` returns the five validated built-in definitions from
embedded data. Its shared fixture is checked against the Python source oracle
by `rust/scripts/validate_builtin_apertures.py`; it performs no filesystem or
research-package import at runtime.

`read_graph(root, relative_path, max_bytes)` reads only an explicitly selected
root-relative path through `ozagia-fs::read_bytes`. It decodes UTF-8 JSON,
requires an object, and returns typed categories for missing paths, read errors,
malformed JSON, non-object JSON, root escapes, negative limits and oversized
files. The Unix backend rejects symlinks and non-regular files. Other platforms
currently fail closed in `ozagia-fs`. The shared fixture compares ordinary
success/error categories with Python; Rust security tests cover root escape,
size limits, negative limits and symlinks. Parser and OS diagnostic text can
differ. The helper does no default-path discovery and is not wired to a runtime
caller.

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
