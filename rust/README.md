# Rust contract pilot

`ozagia-contracts` is an opt-in, std-only Rust implementation of the stable key
helpers in `src/ozagia/core/keys.py`. Python remains the runtime authority;
this crate has no production callers, IO, persistence, FFI, or dispatch wiring.

Run `cargo fmt --check`, `cargo test --workspace`, and
`cargo tree --workspace -e normal`. Run
`python3 rust/scripts/validate_key_fixtures.py` to check the 21 shared
pipe-delimited fixtures against the source Python functions and exact error
strings. The Rust unit test reads that same fixture file via `include_str!`, so
each case is checked by both implementations without a JSON or other crate.

## Semantic limits

Rust APIs accept string components; they cannot reproduce Python's `str()` on
arbitrary tuple members. `text_key` uses signed 64-bit line numbers while Python
accepts any integer convertible by `int()`. Rust strings cannot represent
unpaired Unicode surrogates. Errors are exposed as `KeyError`, with `Display`
matching Python's strings for fixture-covered cases; `Debug` is Rust-specific.
