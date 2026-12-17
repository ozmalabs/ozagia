# `ozagia-portfolio-view`

Rust read-only projections over an already-authorized `ozagia.portfolio.v1` JSON snapshot.

```sh
cargo run --locked --offline --manifest-path rust/noncore/portfolio-view/Cargo.toml -- brief '<qualified-task-id>' < graph.json
cargo run --locked --offline --manifest-path rust/noncore/portfolio-view/Cargo.toml -- impact '<search terms>' < graph.json
```

The library preserves the B1 snapshot digest, task fields, evidence-derived blockers, same-plan brief consumers, and declared cross-project impact traversal. Impact accepts searchable summary text or an exact qualified task ID, and refuses ambiguous matched or affected IDs rather than selecting a row by input order. Briefs also refuse duplicate qualified task IDs. Impact edges accept only `declared` or `unresolved`; declared edges must resolve both endpoints inside the snapshot. Empty/punctuation-only searches are invalid.

This crate does not read manifests or checkouts, resolve grants, write the journal, admit work, or dispatch. The caller must authorize and export the graph before passing it on stdin. The CLI is not yet integrated as an `ozagia` subcommand.
