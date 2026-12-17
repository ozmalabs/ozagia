# `ozagia-portfolio`

One bounded, read-only Rust CLI for clients that already have an authorized B1
portfolio snapshot. It composes the existing Rust view and queue reducers; it
does not discover repositories, parse manifests, resolve access grants, read
checkouts, write a graph, or claim/admit/dispatch tasks.

```sh
cargo run --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml -- brief 'sdk:plan:S1' < graph.json
cargo run --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml -- impact 'SDK stable interface' < graph.json
cargo run --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml -- critical-path < graph.json
cargo run --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml -- queue < graph.json
```

The Python `ozagia portfolio graph --manifest … --json` exporter remains the
explicit manifest/access boundary. Pass its exact JSON bytes to this command;
brief, impact, critical-path and queue responses carry the same source snapshot
identity. Critical-path ordering follows only `depends_on` edges; declared
impact relations are excluded. Duplicate qualified IDs and known cycles return
`state=unknown` without an ordered path; unresolved dependencies result in
`state=partial`, never an asserted complete path. Input
is limited to 16 MiB. Errors go to stderr and return status 2 without JSON
stdout. Queue rows are projections, not execution authorization.

Check offline with:

```sh
cargo fmt --manifest-path rust/noncore/portfolio-client/Cargo.toml -- --check
cargo test --locked --offline --manifest-path rust/noncore/portfolio-client/Cargo.toml
```
