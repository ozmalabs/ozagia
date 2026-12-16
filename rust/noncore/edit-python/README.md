# Optional edit-lossless Python bridge pilot

This standalone Maturin project builds the versioned `ozagia_edit_v1` Python
extension over `ozagia-edit-lossless`. It is an opt-in packaging prototype;
the Ozagia Python package does not import it or route calls to it.

The extension uses PyO3 0.29.0 with the stable `abi3-py312` ABI. It supports
the bundled Python 3.13 runtime and requires Rust 1.83; this optional bridge
crate therefore has a higher MSRV than the pure core Rust crates. The bridge
returns `api_version() == 1`; consumers must check it before calling
operations.

Build the extension wheel from this directory with:

```sh
maturin build --locked --manifest-path Cargo.toml --out dist
```

`scripts/validate_api.py <extension-or-installed-wheel-directory>` checks the
v1 API against the shared B fixtures. `scripts/validate_facade.py` checks the
explicit facade and its Python compatibility path. The prototype wheel was
installed into a clean target directory and passed both checks on CPython
3.12. A local Zig build using Maturin 1.16.0 and `--manylinux 2014 --zig`
produced `cp312-abi3-manylinux2014_x86_64.manylinux_2_17_x86_64`. After the
upgrade to PyO3 0.29.0, the rebuilt wheel installs and passes the API and
facade validators on CPython 3.12 and 3.13. The upgraded wheel was installed
into the pinned CPython 3.13 Linux x64 bundle and the full bundle smoke passed,
including TUI, indexing, MCP, IaC, reinstall and uninstall; the manifest
wheel digest matches the built wheel. The release workflow now builds native
wheels for Linux x64/arm64 and macOS x64/arm64 and includes them in each
bundle; that four-runner workflow has not yet run. RustSec audit of the
locked 16-crate dependency graph reports no known advisories. Clean-install
and bundle smoke evidence for Linux arm64 and both macOS targets, build-input
provenance, explicit backend selection, and a tested rollback path remain
open.

Python strings containing unpaired surrogates cannot be extracted as Rust
`str`, and indices wider than signed 64-bit cannot be extracted as `i64`.
The explicit `RustLosslessText` facade delegates these cases to Python before
the extension call. This facade is not imported from the existing Python
implementation, so the production default remains Python.
