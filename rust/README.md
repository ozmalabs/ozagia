# Rust contract pilot

`ozagia-contracts` is an opt-in, std-only Rust implementation of the stable key
helpers in `src/ozagia/core/keys.py`. Python remains the runtime authority;
this crate has no production callers, IO, persistence, FFI, or dispatch wiring.

`ozagia-config` is an opt-in path-value pilot for `state_dir`, `state_path`,
and `state_rel`. It consumes explicit root and state-directory override values;
it does not read environment variables, discover Git roots, parse config files,
or perform filesystem writes. Path resolution does inspect existing path
components to follow symlinks. Its unit test and
`rust/scripts/validate_config_fixtures.py` consume the same
`rust/fixtures/config-paths.tsv` cases against Rust and the Python source.
The fixtures cover empty override as unset, relative and absolute overrides,
state-relative paths, joining path parts (including retained `..` in
`state_path`), and symlink-root resolution on Unix where supported.

## Config path parity limits

This is not full `Path.resolve` compatibility. Rust resolution canonicalizes an
existing prefix and lexically normalizes the remainder on the host platform;
inaccessible paths, dangling symlinks, Windows drive and UNC semantics, and
filesystem races may differ from Python. `state_path` intentionally mirrors
Python's plain join and does not normalize or confine caller components; `..`
and symlinks can escape the state directory. `state_rel` uses Rust path prefix
rules and returns a UTF-8-lossy slash-normalized string, so non-UTF-8 paths and
platform-specific case behavior can differ. Environment lookup, Git discovery,
config source precedence, TOML parsing, security confinement, packaging, and
rollback behavior remain outside this pilot. Python remains authoritative for
all runtime behavior pending their separate parity and release gates.

Run `cargo fmt --check`, `cargo test --workspace`, and
`cargo tree --workspace -e normal`. Run
`python3 rust/scripts/validate_key_fixtures.py` and
`python3 rust/scripts/validate_config_fixtures.py` to check the 21 key and 7
shared configuration rows against Python source (plus a Python-only symlink
ancestor probe). The Rust unit tests read those
same fixture files via `include_str!`, so the cases are checked by both
implementations without serde or other third-party crates.

## Semantic limits

Rust APIs accept string components; they cannot reproduce Python's `str()` on
arbitrary tuple members. `text_key` uses signed 64-bit line numbers while Python
accepts any integer convertible by `int()`. Rust strings cannot represent
unpaired Unicode surrogates. Errors are exposed as `KeyError`, with `Display`
matching Python's strings for fixture-covered cases; `Debug` is Rust-specific.
