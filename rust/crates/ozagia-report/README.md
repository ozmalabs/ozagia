# `ozagia-report`

This crate starts the report-domain port with the pure aperture definition
validator from `ozagia.core.apertures`. `validate_aperture` normalizes one
JSON-compatible definition and returns field-specific errors without changing
the input.

`builtin_apertures()` returns the five validated built-in definitions from
embedded data. Its shared fixture is checked against the Python source oracle
by `rust/scripts/validate_builtin_apertures.py`; it performs no filesystem or
research-package import at runtime. `repo_apertures_from_sources` parses and
merges caller-supplied TOML source bytes, but leaves root selection and secure
directory enumeration to its caller. It caps inputs at 128 files, 1 MiB per
file and 4 MiB total.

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

The crate does not discover repository aperture files or produce graph views
from a filesystem source. Root selection, secure directory enumeration,
runtime dispatch and platform packaging remain separate gates. Python remains
the runtime authority.

Normal dependencies are `serde_json`, `toml` and the local `ozagia-fs` crate.
The Rust tests and Python source validators consume shared corpora, including
`rust/crates/ozagia-report/fixtures/aperture-validation/cases.json`,
`rust/crates/ozagia-report/fixtures/builtin-apertures.json`,
`rust/crates/ozagia-report/fixtures/repo-apertures/cases.json`, and
`rust/crates/ozagia-report/fixtures/read-graph/cases.json`.

```sh
python3 rust/scripts/validate_aperture_fixtures.py
python3 rust/scripts/validate_builtin_apertures.py
python3 rust/scripts/validate_repo_aperture_fixture.py
TMPDIR=/tmp CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-cargo-target \
  CARGO_BUILD_JOBS=2 cargo test --offline --locked -p ozagia-report \
  --manifest-path rust/Cargo.toml
```
