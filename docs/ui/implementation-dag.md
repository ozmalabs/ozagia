# Rust implementation DAG evidence

This worktree is based on `a5cdbdc` and does not contain the broader
implementation DAG from the active migration checkout. This record captures
the completed node evidence available on this branch; it does not imply
production authority or close later parity, security, packaging, or rollback
gates.

| Node | Status | Evidence | Remaining gate |
| --- | --- | --- | --- |
| I0f: config section byte parsing and merge | Implemented, opt-in | `ozagia-config::parse_config_section`; shared TOML byte fixtures in `rust/fixtures/config-section/manifest.tsv`; Rust unit test and `rust/scripts/validate_config_section_fixtures.py` compare merged values, key origins, raw source tables, and stable error categories against `src/ozagia/config.py`. Formatting, workspace tests, dependency audit, Python validators, and diff check are recorded in the change review. | No runtime dispatch. TOML diagnostics are implementation-specific; Rust `toml::Value` numeric limits and platform packaging need their own parity/release review. Python remains authoritative. |
| I0l: named project model schema | Implemented, opt-in slice | `legacy_models.rs` plus `legacy_relays.rs`, `legacy_runtime.rs`, and `legacy_migration.rs`; typed parsing is explicit about table order, cross-file reference names, and migration filesystem facts. Fixtures: 12 model cases, 8 relay cases (detailed projection and error text), 8 runtime cases (acceptance and successful projections), and 21 migration cases (acceptance and successful projections) against Python `_parse`. Python validators pass. `cargo test --workspace --offline` and `cargo +1.70 test --workspace --offline` pass (38 tests total); Rust formatting and `git diff --check` pass. | Opt-in APIs only; no loader or production dispatch. Runtime and migration rejected cases compare acceptance rather than exact diagnostics; add comprehensive malformed/security edge fixtures and diagnostic parity before I0o. TOML order remains explicitly caller supplied. |
