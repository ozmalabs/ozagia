# `ozagia-view-cli`

An opt-in Rust command-line consumer for the `ozagia-report` graph projection
and renderers. The executable supports aperture listing, JSON and HTML output,
scope selection, and explicit graph paths.
The `--depth` parser follows Python's default 4300-digit limit and valid
`PYTHONINTMAXSTRDIGITS` process overrides, including `0` to disable the limit.

The crate does not refresh or mutate the graph, invoke models, access the
network, or change Python runtime routing. Python remains the compatibility
authority while the Rust parity, security, platform, integration and rollback
gates remain open.

Run the focused workspace tests from the repository root:

```sh
cargo test --offline --locked --manifest-path rust/Cargo.toml -p ozagia-view-cli -p ozagia-report
```
