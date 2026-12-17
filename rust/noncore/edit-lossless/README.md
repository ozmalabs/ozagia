# `ozagia-edit-lossless`

Pure Rust leaf operations corresponding to `src/ozagia/edit/lossless.py`.
This standalone library has no normal dependencies, filesystem access, parser,
FFI, or production caller. It is not part of Python dispatch; Python remains
the production default.

`from_lines`, leaf construction, rendering, replacement, insertion, deletion,
CST records, and stats follow the Python leaf model. Offsets count Unicode
scalar values, matching Python `len(str)` for strings representable by Rust
`str`. `from_python` is excluded because it depends on Python's tokenizer.

Shared line, replacement, snapshot, and error TSV fixtures are checked by
both Rust unit tests and `scripts/validate_fixtures.py`, including resulting
leaf boundaries, ordered CST/stat records, and stable error messages. The
pilot's representation limits remain:
unpaired Python surrogates cannot be represented, and a future bridge must
check arbitrary-size Python integers before narrowing to the `i64` method
arguments. These facts must be addressed before any runtime bridge is enabled.

Run `cargo test --locked` and
`python rust/noncore/edit-lossless/scripts/validate_fixtures.py` from the
repository root. Stable and Rust 1.70 are supported.
