# Optional edit-lossless Python bridge pilot

This standalone Maturin project builds the versioned `ozagia_edit_v1` Python
extension over `ozagia-edit-lossless`. It is an opt-in packaging prototype;
the Ozagia Python package does not import it or route calls to it.

The extension uses PyO3 0.22.6 with the stable `abi3-py312` ABI. That release
supports Python 3.13 and has Rust 1.63 MSRV, so the bridge preserves the
workspace's Rust 1.70 baseline and covers the bundled Python 3.13 runtime.
The bridge returns `api_version() == 1`; consumers must check it before
calling operations.

Build the extension wheel from this directory with:

```sh
maturin build --locked --manifest-path Cargo.toml --out dist
```

`scripts/validate_api.py <extension-or-installed-wheel-directory>` checks the
v1 API against the shared B fixtures. `scripts/validate_facade.py` checks the
explicit facade and its Python compatibility path. The prototype wheel was
installed into a clean target directory and passed both checks on CPython
3.12. The Linux wheel produced on this host is tagged
`manylinux_2_34_x86_64`; the minimum supported glibc baseline is not yet
established. Production distribution still needs per-target wheels for Linux
x64/arm64 and macOS x64/arm64, clean-install and ABI tests on those targets,
supply-chain evidence, bundle integration, explicit backend selection, and a
tested rollback path.

Python strings containing unpaired surrogates cannot be extracted as Rust
`str`, and indices wider than signed 64-bit cannot be extracted as `i64`.
The explicit `RustLosslessText` facade delegates these cases to Python before
the extension call. This facade is not imported from the existing Python
implementation, so the production default remains Python.
