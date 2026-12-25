# `ozagia-report`

This crate ports the aperture validator, built-in catalog and deterministic
repository override merge from `ozagia.core.apertures`. `validate_aperture`
normalizes one JSON-compatible definition. `builtin_apertures` validates the
checked-in built-in catalog, and `resolve_apertures` merges caller-supplied
TOML contents by sorted filename, recursively merging tables while replacing
lists and scalar values.

The resolver performs no file discovery or file reads. The opt-in
`ozagia-status-api::FilesystemApertureSource` composes it with the bounded
no-follow `ozagia-fs` API for `<root>/ozagia/apertures/*.toml`. This crate does
not discover graph/state roots or mount a runtime route. Python remains the
runtime authority until source, filesystem, parity, packaging and rollback
gates pass.

The locked Rust workspace and a Python source validator consume the same
corpus at
`rust/crates/ozagia-report/fixtures/aperture-validation/cases.json`.
The Python validator also checks
`rust/crates/ozagia-report/fixtures/builtin-apertures.v1.json` against the
authoritative built-in catalog. Complete view projections are compared using
`rust/crates/ozagia-report/fixtures/view/cases.json`, including every built-in
aperture against both supported graph shapes.
`project_snapshot` assembles one journal-backed project summary from explicit
list-view, materialized-state and cursor inputs. Its shared Python oracle
fixture is `rust/crates/ozagia-report/fixtures/project-workspace/cases.json`;
it covers linked and standalone intents, current-revision work, dependency
blockers, attempt evidence, evidence freshness and stale-cursor detection. A
second case verifies the 64-work and 5-attempt display caps, exact omitted and
attempt counts, and 4,000-character description clipping.
The function does not read or replay the journal; those remain upstream
dependencies for the future Rust project source.
`compact_outcome_list_row` ports the Python list-row compaction after a detail
projection has been built. Its shared fixture covers current versus historical
outcomes, compact work and gate fields, evidence deduplication, operation
availability, event fallback and omission of unrecognized detail fields. The
full detail builder and journal page producer remain separate work.
`discover_outcome_intents` and `build_outcome_list` port the bounded list scan
projection over caller-supplied active/follow pages and detail rows. Their
fixture checks deterministic ordering, pagination gaps, fallback events,
truncation and list limits.
`replay_outcome_history` accepts journal bytes, validates them with
`ozagia-outcome-journal`, and replays revision transitions, materialized work
and attempt rows, effect receipts, and outcome, evidence, gate and decision
history for one intent, with a 64 MiB input bound.
It verifies revision hashes against the canonical content hash, preserves
non-approved decisions and non-current evidence as warnings, and returns
sequence/type references for events it does not semantically replay. Work and
attempt rows cover add, transition/stale, interruption, queue, start and finish
events. Interruption projects its atomic work/attempt terminal state after
checking the Python-compatible payload keys, schema, and authenticated request
hash. Project links are tracked by active ID and project; work rows and scope
grants require a matching active link. Backend terminal receipts must match a
prepared effect and update the latest effect row. Interruption refuses work
with an unresolved latest effect; scope revoke and unlink refuse unresolved
project-backend effects. Full link provenance, mapping authorization and effect
lifecycle semantics remain partial. These events remain listed as unreplayed
because full transition, cancellation, revocation, quota and study rules are
not ported. The
`state_complete` flag is false whenever such events remain. This is a partial,
read-only reducer, not a replacement for Python `OutcomeStore`; it performs no
filesystem access, repair, authorization or writes. Its disposable fixtures
compare the replay projection against `OutcomeStore.inspect` for eight
materialized cases, including reconciliation before a later scope revocation.

Run from the repository root with cached dependencies. Use Cargo's
default target directory or set `CARGO_TARGET_DIR` to a private writable
build directory. Follow the host's temporary-space policy.

```sh
python3 rust/scripts/validate_aperture_fixtures.py
PYTHONPATH=src python3 rust/scripts/validate_project_workspace_fixtures.py
PYTHONPATH=src python3 rust/scripts/validate_outcome_list_fixtures.py
PYTHONPATH=src python3 rust/scripts/validate_outcome_list_view_fixtures.py
  CARGO_BUILD_JOBS=1 cargo test --offline --locked -p ozagia-report \
  --manifest-path rust/Cargo.toml
```

## O7 graph reader and HTML report

`read_graph(root, relative_path, max_bytes)` reads only an explicitly selected
root-relative path through `ozagia-fs::read_bytes`. It decodes UTF-8 JSON,
requires an object, and returns typed categories for missing paths, read errors,
malformed JSON, non-object JSON, root escapes, negative limits and oversized
files. The Unix backend rejects symlinks and non-regular files. Other platforms
currently fail closed in `ozagia-fs`. The shared fixture compares ordinary
success/error categories with Python; Rust security tests cover root escape,
size limits, negative limits and symlinks. Parser and OS diagnostic text can
differ. The helper does no default-path discovery and is not wired to a runtime
caller.

The report crate does not infer a root or default graph path, and it does not
wire graph loading, aperture selection, or rendering into a runtime. The
`render_html` output is self-contained, uses deterministic force/layered/
timeline/matrix/table layouts, escapes markup and script JSON, and includes no
external resources. Non-Unix filesystem support, runtime dispatch and
platform packaging remain separate gates. Python remains the runtime
authority.
