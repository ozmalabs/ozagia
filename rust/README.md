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

The config crate also implements ordinary `config_sources` / `config_path`
selection with explicit root, `OZAGIA_CONFIG` and `OZAGIA_STATE_DIR` snapshot
values, cwd, and home. It only probes `is_file`; it does not read TOML, access
ambient environment variables, discover Git roots, perform scoped reads, or
write files. Legacy env, root, then state sources precede the versioned repo
source; when the env selector names the versioned file, it is classified as
repo schema. The shared `rust/fixtures/config-sources.tsv` has 11 rows and is
run by the Rust unit test and Python source validator, comparing the ordered
`paths` list as well as active source and precedence. Relative roots and
relative env paths use injected cwd. `~` and `~/...` use the
injected home. `~user` expansion is not implemented (Python consults the user
database); Rust treats it as a relative path. Symlink resolution follows the
host filesystem through the existing-prefix resolver. Windows drive/UNC,
case-folding, inaccessible paths, dangling symlinks, and concurrent namespace
changes are not established as Python-compatible. Python remains authoritative
until platform and packaging gates pass.

Run `cargo fmt --check`, `cargo test --workspace`, and
`cargo tree --workspace -e normal`. Run
`python3 rust/scripts/validate_key_fixtures.py` and
`python3 rust/scripts/validate_config_fixtures.py` to check the 21 key and 7
shared configuration rows against Python source (plus a Python-only symlink
ancestor probe), and 10 config source rows. The Rust unit tests read those
same fixture files via `include_str!`, so the cases are checked by both
implementations without serde or other third-party crates.

## Semantic limits

Rust APIs accept string components; they cannot reproduce Python's `str()` on
arbitrary tuple members. `text_key` uses signed 64-bit line numbers while Python
accepts any integer convertible by `int()`. Rust strings cannot represent
unpaired Unicode surrogates. Errors are exposed as `KeyError`, with `Display`
matching Python's strings for fixture-covered cases; `Debug` is Rust-specific.

`ozagia-fs` is an opt-in bounded-read pilot corresponding to
`src/ozagia/core/bounded_read.py`. On Unix it uses rustix 0.38 safe
descriptor-relative `openat` calls. Every traversed directory and the leaf
use `NOFOLLOW`; directory and leaf descriptors use `CLOEXEC`; the leaf also
uses `NONBLOCK` and is checked with `fstat` before reads. It preserves the
Python path error strings, limit-plus-one check, and non-regular-file error.
`ReadError::NegativeLimit` and `ReadError::ExceededLimit` preserve Python's
`ValueError` distinction; filesystem failures are `ReadError::Io`.
`rust/fixtures/bounded-read.tsv` is checked by the Rust tests and
`rust/scripts/validate_bounded_read_fixtures.py` against Python source. The
fixtures include byte outcomes, limits, path errors, missing files, symlinks,
directories, and a FIFO when the host supports creating one.

The Rust suite also repeatedly swaps a path ancestor between a real directory
and an outside symlink while reading. Every successful read must return the
inside sentinel; lookup errors are allowed while the link occupies the path.

The Unix implementation depends on rustix 0.38 and its platform syscall
backends; review the resolved dependency tree and test each supported Unix
platform before dispatch. Non-Unix builds fail closed with
`safe bounded read unavailable`. This race test is stress evidence, not a
formal concurrency proof. Python remains authoritative; there are no
production callers or dispatch changes. The `read_bytes` limit is signed
64-bit in Rust, while Python integers are unbounded. The platform may also
expose different OS errors for missing, permission, or traversal failures, as
the Python implementation does.

`ozagia-security-policy` is an opt-in, std-only port of the pure `Grants`
value behavior in `src/ozagia/core/access.py`. It provides a typed `Role`
enum, project-role values, role-rank comparisons, ordered visible filtering,
and system access checks. An empty grant denies all projects and system access
by default. `everything` grants `Owner` for every project and allows system
access. The shared `rust/fixtures/grants.tsv` cases run in Rust and through
`rust/scripts/validate_grants_fixtures.py`, which extracts only the Python
`Grants` class and role definitions without importing its dependencies.
`Grants::local_operator()` and `Grants::nobody()` construct values equivalent
to Python's `LOCAL_OPERATOR` and `NOBODY`; this slice does not expose global
singleton constants.

The Rust API accepts only valid `Role` enum values and `allows` takes a typed
minimum role; Python accepts role strings and raises `KeyError` for unknown
values. Rust construction also uses typed roles, so malformed role entries
that Python's unvalidated `Grants` value can hold are not representable.
Duplicate project IDs supplied to the Rust constructor use the last role,
matching mapping construction. This crate does not parse registries or perform
I/O, locking, audit, or grant mutations, and has no production callers.
Registry validation normally rejects invalid role strings before they reach
`Grants`; direct Python construction can still hold them, while Rust's typed
`Role` deliberately makes such values unrepresentable. The workspace MSRV is
Rust 1.70; the role comparison implementation uses `Option::is_some_and`, which
is available since Rust 1.70.

`ozagia-security-cbor` is a std-only, no-unsafe port of
`src/ozagia/core/cbor.py`. `Value` represents integers as `i128`, preserving the
full unsigned and negative argument ranges of CBOR's 64-bit argument encoding.
Maps are insertion-ordered `Vec<(Key, Value)>`; a set is used only to detect
duplicates. The shared TSV contains normalized values, exact errors, consumed
prefix offsets, and depth/item/byte boundary cases. Rust tests and
`rust/scripts/validate_security_cbor_fixtures.py` both evaluate those rows;
the Python validator extracts and executes the authoritative decoder source.
No WebAuthn/authentication flow or production dispatch is wired to this crate.

The typed map key enum excludes booleans, matching Python's explicit bool
rejection before insertion (and avoiding Python's `True == 1` dictionary-key
collision). Rust exposes errors as `CborError(&'static str)` with the source
error strings. Python's `decode_prefix` also accepts `bytearray` and
`memoryview`; Rust accepts a byte slice. Python returns arbitrary Python object
types, while Rust uses the documented `Value` enum. Both support the same
accepted CBOR data and limits in the fixture corpus.
