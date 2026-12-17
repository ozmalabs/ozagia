# Rust implementation DAG evidence

This worktree is based on `2acc60c` and carries isolated Rust report and
project-task-journal slices. This record captures completed node evidence
available here; it does not imply production authority or close later parity,
security, packaging, or rollback gates.

| Node | Status | Evidence | Remaining gate |
| --- | --- | --- | --- |
| I0f: config section byte parsing and merge | Implemented, opt-in | `ozagia-config::parse_config_section`; shared TOML byte fixtures in `rust/fixtures/config-section/manifest.tsv`; Rust unit test and `rust/scripts/validate_config_section_fixtures.py` compare merged values, key origins, raw source tables, and stable error categories against `src/ozagia/config.py`. Formatting, workspace tests, dependency audit, Python validators, and diff check are recorded in the change review. | No runtime dispatch. TOML diagnostics are implementation-specific; Rust `toml::Value` numeric limits and platform packaging need their own parity/release review. Python remains authoritative. |
| I0l: named project model schema | Implemented, opt-in slice | `legacy_models.rs` plus `legacy_relays.rs`, `legacy_runtime.rs`, and `legacy_migration.rs`; typed parsing is explicit about table order, cross-file reference names, and migration filesystem facts. Fixtures: 12 model cases, 8 relay cases (detailed projection and error text), 8 runtime cases (acceptance and successful projections), and 21 migration cases (acceptance and successful projections) against Python `_parse`. Python validators pass. `cargo test --workspace --offline` and `cargo +1.70 test --workspace --offline` pass (38 tests total); Rust formatting and `git diff --check` pass. | Opt-in APIs only; no loader or production dispatch. Runtime and migration rejected cases compare acceptance rather than exact diagnostics; add comprehensive malformed/security edge fixtures and diagnostic parity before I0o. TOML order remains explicitly caller supplied. |
| I0m: cross-file merge and adapter provenance | Implemented, opt-in slice | `legacy_merge.rs` exposes `validate_then_merge`, which calculates shared reference-name sets, invokes source validators in Python order (legacy then registry), and only merges after both pass. Merge preserves flat legacy precedence, whole named-entry replacement, sorted unmapped union, source paths, active path, and `_adapter_base` selection. Five shared merge fixtures are checked by both Rust and the Python oracle, including empty legacy adapter modules and explicit registry-path selection. A shared negative case proves a shadowed invalid registry command still fails with its registry source path. | Opt-in only; I0o must wire all real validators through `validate_then_merge`, retaining explicit model order and source diagnostics. No runtime dispatch. |
| I0n: config signatures and cache | Implemented, opt-in slice | `legacy_cache.rs` computes SHA-256 source signatures from explicit paths, metadata, and bytes; `ConfigCacheKey` includes root and both source signatures, and `ConfigCache` preserves `Arc` identity for hits. Six shared signature fixtures match Python `_source_signature`; Rust tests cover cache hit identity and invalidation for source creation, same-size content edits, path, timestamp, and root changes. The Python oracle exercises loader cache identity and invalidation for creation, same-metadata edit, `OZAGIA_CONFIG` path switch, and root switch. `sha2 0.10.9` and locked transitive dependencies compile under Rust 1.70. | No ambient filesystem or env access in Rust API. I0o must supply selected paths, stat facts, and bounded bytes when composing loader/cache behavior. No runtime dispatch. |
| I0o: project loader boundary | Partial, opt-in crate | New `ozagia-config-loader` composes explicit source selection, `ozagia-fs` bounded no-follow reads, registry mapping/value validation, legacy flat/model parsing, cross-file validation/merge, security/secrets resolution, adapter provenance, signatures, and cache. `select_and_load_scoped` uses injected root/env/cwd/home inputs; `load_scoped_sources` and cached variant read through `read_scoped_config_sources` (2 MiB per source). Six loader tests cover selection, scoped loading, cache identity, injected-fact cache bypass, exact size limits, and fixture projections. Six Python differential fixtures cover precedence, registry-only config, shadowed unsafe registry command, invalid versioned security, malformed TOML, and invalid UTF-8; policy origins and unmapped output remain checked. Stable and Rust 1.70 loader tests each pass (6); formatting and Python fixture validation pass. The fs/config-loader/report/CLI dependency set cross-compiles on Rust 1.70 for Windows GNU and MSVC (compile checks only); Unix helper dead-code warnings on Windows were removed. Internal path dependencies now declare version requirements. Stable offline package archive verification passes with temporary local patches for unpublished internal crates. The extracted archive compiles and all six tests pass on Rust 1.70 with its verification lockfile and local patches. A fresh `cargo +1.70 package` verification resolves Serde 1.0.230 (MSRV 1.71) and fails; workspace locked tests use Serde 1.0.219. Registry-only MSRV resolution remains open; dependency pins and declared MSRV are unchanged. Fixture SHA-256 `6ca2fdc485ea40316eaad3825ca42278f4ca8ea0dfeb1b6adbfb0ba45a460e6d`; loader source SHA-256 `218bcd6445f785e3198b6979dc1457031e875452f3007423da6e8028ebaf6882`; Python validator SHA-256 `1824c94f370cab7af55a32fca12d4203094431fd5f1a63a6b476e5df5250663a`; fs source SHA-256 `911a1cb6fd2e0c1da0058dc0abfa3175a459b58da6f8d5a6189bfac0d080ce1b`; config manifest SHA-256 `b99c604dae32ba33ab0596b0c6c79ea969dab6e09a0a7a25838bf5d87bc4f2d1`; security manifest SHA-256 `3912e924ddd30111dcb50adf7df6e1f90f64c0f86397eebef8f8fb184418a6fe`; loader manifest SHA-256 `f35b4cacc45bf29652b11d974a8f63793e2f470fbc6019a4f1547bb4ae7534cd`. | Caller must provide model order, root facts, migration filesystem facts, and security env snapshot. Non-Unix filesystem reads deliberately fail closed; native platform behavior, registry-only MSRV install, broader diagnostic parity and rollback remain open. No production dispatch; Python remains authoritative. |
| A-edit: edit wire contract | Implemented, opt-in contract; no bridge | `rust/noncore/edit-wire` defines strict v1 request/response shapes and shared fixtures. Rust tests preserve `from_python: false` as the crate's own capability statement. `rust/scripts/validate_edit_wire_fixtures.py` checks Python `LosslessText` error code and message categories and proves Python tokenizer capability by running the shared probe and comparing render, leaves and stats. Stable and Rust 1.70 tests (5 each), Python semantic validator, formatting, dependency tree and diff checks pass; commits `77d62c0` plus follow-up `d8f7a8b`. | No bridge or production route. Serde parser wording remains implementation-specific; host capability wiring, package/security, broad parser diagnostics and rollback gates remain before routing. Python remains authoritative. |
| A-daemon: frame and deadline contract | Partial contract, no server | `rust/noncore/daemon-wire` defines v1 NDJSON framing, object envelopes, opaque fields, byte caps on encode/decode, blank/error frames, missing/null/mismatched reply IDs, and strict pre-dispatch `tool`/`after` deadline behavior. JSON integer envelopes retain arbitrary-precision integer values, and deadline comparison avoids `f64` rounding for integer deadlines. Shared Python fixtures validate frame/reply behavior, including exact preservation of `18446744073709551617`, and compare 19 fixed-time deadline cases against `daemon.server._expired`, including values around 2^53, signed/unsigned 64-bit boundaries and larger integers. Stable and Rust 1.70 each pass 7 tests; both Python validators and format/diff checks pass. Source SHA-256 `c6007f70fc4cf2398dbf07c92dc5a73871713e9468f7bbc8decd40cad29e3e3a`; dependency manifest SHA-256 `61370882a9c951a3e7b65f923ba43f9cdd8921a40df1d6e856c68568a39e3c34`; frame fixture SHA-256 `cef5478fc87090ccbc52e52f0f8e0092104d5bb66f4393b2de05ffda1ebc0c6e`; deadline fixture SHA-256 `3c1cea542e8a76d045f148f6245ba5bff8aabd3a9412adb3522478fffa0670d0`; deadline validator SHA-256 `7f81dd68084fe3fee63d58570410b2c3dc4d421b9d1d0acc393a5db8864613fb`; wire validator SHA-256 `47e3a808f3dea845963cad195d68c1196f86fd372379c1c4eb75c879baf18ac2`; README SHA-256 `90ac810d47f58eb2d21418ab07490f789aaae12cf67f93c76176d0e41dc6078d`. | CPython and serde JSON diagnostics can differ. No cancellation protocol: after possible dispatch, timeout/disconnect means unknown outcome and requires reconciliation before retry. No socket lifecycle, dispatch, auth, protocol-version/capability negotiation or runtime route. Deadline predicate only models expiry before dispatch; no authority. |
| B: `edit-lossless` pure leaf library | Implemented, opt-in library; no production bridge | `rust/noncore/edit-lossless` is a standalone std-only crate checked against `src/ozagia/edit/lossless.py`. Shared line, replacement, snapshot and error TSV fixtures validate exact resulting leaf boundaries, ordered CST/stats (including empty leaves and key collisions), malformed constructors, and range failures in both languages. Stable and Rust 1.70 `cargo test --locked` pass (11 tests); `cargo fmt --check`, dependency tree (empty), Python shared-fixture validator, and `git diff --check` pass. | `from_python` remains Python tokenizer-only. No FFI/runtime bridge or production routing. Bridge must explicitly handle unpaired surrogates and Python arbitrary-size integers. Packaging/clean-install, security review, compatibility window, and rollback gate remain open; Python stays authoritative. |
| B2/B3: project task journal and qualified adapter | Implemented, opt-in disposable contract; no production writer | `rust/noncore/project-task-journal` plus lockfile and the B3 public contract fixture. Stable and Rust 1.70 each pass 53 tests; Rust 1.70 test code checks pass for Windows GNU/MSVC. Current six-case B2/B1 claim-check passes after updating its synthetic queue rows with required `source_revision_state: current`. GE12 replay retains recipient operation identity and decisive warnings and separates a lost acknowledgement with observed effect from an unobserved effect. | Python `OutcomeStore` remains authoritative; project-wide writer and safe integration are absent. Windows journal I/O is unsupported; power-loss durability, production authorization, consumer-owned cross-checkout qualification, packaging and rollback remain. G2/G3/G4 unchanged. |
| O2: interaction reducer, Widget IR, event adapter and presenters | Partial, std-only pilot | `ozagia-interaction` owns canonical modes and explanations, redacted snapshots, principal-bound requests, per-mode selection, scoped pending reviews, typed outcomes/effects and deterministic Auto resolution. Twenty-four interaction tests cover reducer and CLI projection. `ozagia-widget-ir` exposes four typed widgets with full selected/effective scope/target/action/rationale/ambiguity, stable accessible labels/order, and omission of internal identity; four tests cover ordered projection, effect-free conversion, shared web/terminal/CLI event traces, ID-free review index mapping, and host-only submit intent. CLI, Ratatui and Leptos SSR render the complete explanation with terminal/HTML escaping and redaction. Ratatui has ten TestBackend/key-binding tests at 34×20/52×24/80×30; Leptos has three SSR tests. Stable and Rust 1.70 workspace/Ratatui tests and stable Leptos tests pass; formatting and dependency checks pass. Commits `2d87c42`, `6fc6e71`, `67a2409`, `3a6ed0b`, `af41f38`, `129b790`, and `7db00b9`, `8c82025` (focus-safe BackTab mode cycle). | Browser/CLI bindings, terminal event-loop/PTY, CLI entrypoint, true cross-renderer trace/effect parity, real PTY/piped-JSON, full compact-status presentation, packaging and rollback remain. SSR Leptos requires Rust 1.89 and is not hydrated. No production dispatch; G2/G4 remain waiting. |

## B2/B3 project task journal (2026-12-17)

The canonical writer found in the current Python source is
`OutcomeStore` at `<state>/outcomes/journal.jsonl`. No Rust project-wide task
journal writer exists in the active runtime, and the outcome journal does not
claim paths across projects or worktrees. The copied
`rust/noncore/project-task-journal` crate is an independent, opt-in file-backed
contract; it is not connected to that writer, a portfolio graph, or runtime
dispatch.

Its public fixture
`rust/noncore/project-task-journal/fixtures/b3-public-contract.v1.json` has
SHA-256 `16f115d4f46b009fb0fa2497574f9886d96ec10c28050e9236f0161ee2ccd7ef`.
It pins four-part `TaskAddress`, source revision vectors, import preview,
revision checks, atomic claims, cancellation, fencing, receipts, and restart
behavior. V1 record hashes remain compatible; V2 authenticates decision time
so expired overlapping claims replay at acceptance time. Stable and Rust 1.70
each pass 53 crate tests, including replayed operation identity, warnings,
uncertain/reopened outcomes, lost-reply deduplication and the distinct
recipient-effect states. Windows GNU and MSVC test code passes Rust 1.70
compile checks, while journal filesystem access remains explicitly unsupported.

The six-case external claim-check originally failed against the current queue
because its synthetic tasks lacked the queue-required
`source_revision_state: current`. After updating only those synthetic fixture
rows, the direct offline command passes all six cases against the current B1
queue and this candidate journal crate. No queue, lock pin, or production
graph was modified. See
[`2026-12-17_b2_project_task_journal_handoff.md`](../results/2026-12-17_b2_project_task_journal_handoff.md)
for writer/gap details, exact commands, B3 contract limits, and the historical
external retest reconciliation.

GE12 is applied at the route consumer: a lost acknowledgement with an observed
recipient effect stays distinct from an effect that was not observed; replay
restores operation identity; decisive exclusion warnings survive projection.
Do not turn these into a single success score. Recipient outcome, contribution
and alternative cost remain separate measures, and inquiry cost is reported
separately when B4 evaluates alternatives. Follow the B4 inquiry rule by
reusing authorized task evidence and asking only for missing decisive
information. This preview does not estimate those values. Python remains the
compatibility writer; G2/G3/G4 and all runtime approval gates remain intact.

## R9 built-in aperture data checkpoint (2026-12-17)

`ozagia-report::builtin_apertures()` now exposes the five Python built-ins as
embedded JSON, validates them through `validate_aperture`, and returns them by
stable ID without runtime Python imports or repository reads. Fixture
`rust/crates/ozagia-report/fixtures/builtin-apertures.json` is generated from
`core.apertures::builtin_apertures`; the Python oracle script checks complete
definitions and the Rust integration test checks normalized output and IDs.
Fixture SHA-256: `cf3edaec5532c2d919401b04edcce2c6d010d457ff56a86f325ee717b9d0d9b1`.

This is an embedded-data leaf only. It does not load repository TOML overrides,
discover an aperture from ambient state, wire a runtime route, or grant
production authority. Those source and dispatch dependencies remain in Python;
platform packaging, broad runtime parity and rollback gates remain open.

## R10 repository aperture source projection (2026-12-17)

`ozagia-report::repo_apertures_from_sources` parses caller-selected TOML byte
sources, sorts them by path, ignores non-`.toml` names, uses the filename stem
when `id` is absent, recursively merges table overrides onto a matching
built-in, replaces arrays/scalars, and validates each resulting definition.
Repeated IDs follow sorted path order. Inputs are capped at 128 files, 1 MiB
per file and 4 MiB total. The shared two-case fixture
`rust/crates/ozagia-report/fixtures/repo-apertures/cases.json` is checked by
Rust and by `rust/scripts/validate_repo_aperture_fixture.py`; its SHA-256 is
`62bcc934c388f84dfa0e06b973d993de5254a65f5a64f5837d7fb9f1d4e6d089`.
Report-crate tests pass on stable and Rust 1.70; both Python aperture
validators, formatting and diff checks pass. Stable `cargo package` verifies
the crate with a local patch for unpublished `ozagia-fs`; tests from the
unpacked package pass on Rust 1.70.

This slice starts after embedded built-ins and does not select a root, enumerate
the repository directory, or open its files. The caller must pass safe bounded
bytes; `ozagia-fs` currently has secure file reads but no directory listing
contract. Python still owns repository discovery and runtime selection. Native
non-Unix filesystem behavior, wider diagnostic parity, runtime wiring,
packaging and rollback remain gates.

## R11 secure aperture directory discovery (2026-12-17)

`ozagia-fs::read_dir_names(root, path, max_entries)` opens each directory
component relative to a pinned descriptor with `O_DIRECTORY|O_NOFOLLOW`,
reads names through rustix `Dir`, excludes dot entries, sorts names and fails
when the entry cap is exceeded. The Unix test covers ordering, root escape,
entry bounds and symlink refusal. Non-Unix continues to fail closed.
`ozagia-report::repo_apertures(root)` now discovers only the fixed
`ozagia/apertures` child of an explicit root, enumerates at most 4096 entries,
then uses bounded no-follow reads and the R10 parser (128 TOML files, 1 MiB per
file, 4 MiB aggregate). Missing directories return an empty map; symlink and
other access errors remain errors. Tests cover missing directories, overrides,
ignored files, symlinked directories and symlinked TOML files. The combined
`ozagia-fs` and `ozagia-report` suites pass on stable and Rust 1.70; source
validators, formatting and diff checks pass. Stable package verification and
Rust 1.70 tests from the unpacked report package pass with the local unpublished
`ozagia-fs` patch. Runtime integration, non-Unix parity, full parser error
parity, default graph-path selection and rollback remain open.

## R12 deterministic report HTML renderer (2026-12-17)

`ozagia-report::render_html` ports the Python self-contained report page,
including deterministic force/layered/timeline/matrix/table output, accessible
node selection, provenance and omission sections, script-context JSON escaping,
and no external resources. CSS and JavaScript are embedded from checked-in
assets; input is the already-built view model. The seven-case shared exact HTML
fixture covers all layouts, empty views, a custom title and hostile markup/data;
`rust/scripts/validate_html_fixture.py` verifies the same stored outputs with
Python. Fixture SHA-256 is
`f7c0639af7f6f8be1dc9b8f507e2c17c1498414ac9f69493aaf768afc032cc1a`.
Runtime routing, CLI parity, malformed-view diagnostics, non-Unix filesystem
support and rollback remain open.

## R13 opt-in report CLI consumer (2026-12-17)

`rust/crates/ozagia-view-cli` adds an unrouted `ozagia-view` executable over the
existing report APIs. It supports aperture listing, JSON/HTML selection, root
and graph paths, scope depth/node, stdout and atomic file output. The CLI
resolves `OZAGIA_ROOT` and `OZAGIA_STATE_DIR` with the Python config semantics,
uses bounded no-follow graph reads and repository aperture loading, and has
no refresh, model, network, or graph-write path. Seven process-level tests cover
help, invalid format status, built-in listing on a nonexistent root (including
Python's list-before-depth-validation order), relative state-directory
selection, and JSON/HTML projection plus file output from explicit graphs,
including a relative graph path resolved from the caller's working directory,
absolute and relative `OZAGIA_STATE_DIR`, and `--node`/`--depth` scope on a
nonempty graph. A Unix regression test also proves `--out` does not follow a
symlink at the old predictable temporary-file path: it reserves a unique
sibling with `create_new`, writes through the open handle, then renames it into
place. Graph paths are lexically normalized so `..` works like Python's
resolved graph paths without canonicalizing through symlinks; a CLI test proves
that explicit symlinked graph files remain refused. CLI `--depth` now accepts
Python-style signed decimal strings with
surrounding whitespace and digit separators, saturates arbitrarily large
positive values to the report API's platform bound, and rejects values beyond
Python's default 4300-digit conversion limit. Valid `PYTHONINTMAXSTRDIGITS`
overrides are honored, including the 640-digit minimum and `0` (unlimited);
shared differential cases compare 640 accepted digits, 641 rejected digits
and a 5000-digit value with the limit disabled. Unicode 15.0 decimal digits
and Unicode whitespace are handled. Shared cases also cover Arabic and
fullwidth digits, NBSP, 400-digit positive and negative values, separators and
the default over-limit error. Option-token values now match argparse's missing-value
behavior; negative integers are consumed as values, while negative decimal
tokens reach the integer conversion and fail there.
Stable and Rust 1.70 CLI/report verification each pass all 28 tests after
the Python-compatible diagnostic mapper allocation cleanup. The current
report API source SHA-256 is
`c41a6cac19028bbbc22fb90d39168943808d9b9a1831001edd71d818bfe55afd`;
the report view/diagnostic mapper SHA-256 is
`e6c324b97a70d4f068f5ef8d7b69d71bc2946eab12813d383dd6a348f7dc714c`. The
current CLI source SHA-256 is
`e0db0f9a5b17d92b07b5ec25a1b6c1e72b1ee8df1304a7fbe758ec09ca8fe366`; its
integration test SHA-256 is
`f5581c0bed5403c2f6d5ef1d6d5118291bf8f417dac9a22c0829201f418b0663`.
The report graph-reader diagnostic mapper in
`rust/crates/ozagia-report/src/view.rs` has SHA-256
`e6c324b97a70d4f068f5ef8d7b69d71bc2946eab12813d383dd6a348f7dc714c`.
Stable command:
`TMPDIR=/tmp CARGO_TARGET_DIR=/applications/data/projects/ozmadev/ozagia-o7-read-graph/.rust-target CARGO_BUILD_JOBS=2 cargo test --offline --locked --manifest-path rust/Cargo.toml -p ozagia-view-cli -p ozagia-report`;
Rust 1.70 command:
`TMPDIR=/tmp CARGO_TARGET_DIR=/applications/data/projects/ozmadev/ozagia-o7-read-graph/.rust-target-rust170 CARGO_BUILD_JOBS=2 cargo +1.70 test --offline --locked --manifest-path rust/Cargo.toml -p ozagia-view-cli -p ozagia-report`.
`cargo fmt --check` and `git diff --check` pass. Stable and Rust 1.70
`cargo package --offline --locked` verification succeeds with temporary local
patches for unpublished `ozagia-report` and `ozagia-fs`.

`rust/scripts/validate_view_cli.py` runs Python and Rust with matching isolated
roots and compares exit status, stdout, stderr, and generated file bytes for
help and parser errors, unique option abbreviations, `--option=value`,
ambiguous options, missing option values, negative numeric values, ASCII and
Unicode depth forms, aperture listing, JSON, HTML, scoped projection, unknown
aperture, missing/malformed/non-object graphs, repository
overrides, malformed repository aperture provenance, environment-selected
root, relative and absolute state directories, `..` path normalization,
explicit-root precedence, and HTML file output.
The output probe also verifies replacement of an existing destination symlink
without modifying its target.
Twenty-seven malformed JSON inputs now match Python's diagnostic text, line,
column and character position, including missing values/delimiters, malformed
literals/numbers, incomplete and invalid Unicode escapes, unquoted keys,
trailing commas/data and EOF contexts. Python's `NaN`, `Infinity` and
`-Infinity` scalar extensions now also match the non-object graph category.
The shared read-graph fixture SHA-256 is
`ac905f775f0f49552a092e3316e0fcb41624397705679dfca120a4cb0a644c42`.
Additional differential probes exposed and closed sorted-key listing,
unknown-aperture diagnostics, and full source-path attribution for malformed
repository apertures. The validator passes with both stable and Rust 1.70
binaries. TOML parser wording remains implementation-specific while error
status and source attribution match.
The CLI integration test SHA-256 is
`f5581c0bed5403c2f6d5ef1d6d5118291bf8f417dac9a22c0829201f418b0663`.
Validator SHA-256:
`453c28c9e92fce8667ae2a9395c9a7867f6bd4b8a9d0c8705b3fb81024adb398`.

The R13 graph reader maps UTF-8 failures to CPython diagnostics, retaining the
offending byte position and distinguishing invalid starts, invalid
continuations, and truncated sequences. It also preserves the directory error
as `EISDIR` and formats Python's path-bearing diagnostic. Shared fixtures and
both executable CLI differential runs cover these cases. Stable and Rust 1.70
each pass the fs/report/CLI suites; the Python fixture oracle, both CLI
differentials, formatting and diff checks pass. No-follow/root confinement is
unchanged. Current hashes: fs source
`cceb4206823d33eec0b3a8e48e0ada728903176757ec0e896f199c77afad6431`, report
source `e6c324b97a70d4f068f5ef8d7b69d71bc2946eab12813d383dd6a348f7dc714c`,
fixture `ac905f775f0f49552a092e3316e0fcb41624397705679dfca120a4cb0a644c42`,
Rust fixture test
`a9ca7e62e5ce5e14da7193cc3c0eeb2e5d0a4cd86d403db14b783f045ec05863`, Python
read validator
`c72d6b76fd5d5935c8cb9a86cfbef7203b38cb2fab55fda9c40c520fac048883`, and CLI
validator
`453c28c9e92fce8667ae2a9395c9a7867f6bd4b8a9d0c8705b3fb81024adb398`.

This is a consumer smoke slice, not full `view_cli.py` parity: decimal blocks
newer than Unicode 15.0, invalid or in-process Python integer-limit changes,
more filesystem error conditions, uncommon malformed JSON categories, nested
Python non-finite constants and broader argument/data fixtures still need
direct differential coverage. It remains opt-in and does not change Python
routing.

The CLI package gate verifies the generated archive locally. Its path
dependency on the not-yet-published `ozagia-report` includes an explicit
`0.1.0` version requirement. Stable `cargo package` packages and verifies
offline with temporary local patches for `ozagia-report` and `ozagia-fs`;
the staged package's three unit and eight CLI integration tests also pass
under Rust 1.70 with the same local patches. Rust 1.70 is the declared
minimum version. No publish was performed. Registry-only clean-install,
native platform packaging and rollback evidence remain open.
After the graph-reader UTF-8 and directory diagnostics changes, stable
`cargo package --offline --locked` again verifies both report and CLI
archives. Their extracted packages pass Rust 1.70 tests (17 report tests, 11
CLI tests) using the verification lockfile and local unpublished-crate
patches. This checks the archived code against locked dependencies; a fresh
Rust 1.70 resolver and registry-only install remain unverified.
GE12 applies at the task-journal consumer decision. Keep lost acknowledgement
separate from missing recipient effect; restore operation identity on replay;
retain decisive warnings in projections. Use existing task evidence and ask
only for missing decisive information. At recipient selection, assess recipient
outcome, contribution, and alternative cost separately, compare with doing
nothing, and report inquiry cost separately from the recipient outcome. This
read-only CLI does not collapse those dimensions into projection weights.

## Interface intent consumer handoff for T2/T3 (2026-12-17)

Carry the Ozagia consumer work from
`ozma-sdk-coherence@3b832d0:docs/interface-intent-plan.md` and its linked draft
`spec/prose/profiles/interface-intent.md` into T2/T3. The current plan defines
T2 as a live Svelte/DOM bridge on a non-production console slice, with T0 and I1
as prerequisites; T3 depends on T1, T2 and I3 and carries both translation
directions into A4. These remain candidate evidence gates and do not alter the
SDK delivery DAG, existing A4 approval, or production route.

The current shared trace fixture
`ozma-sdk-coherence/conformance/golden/interface-intent-i0.json` has SHA-256
`f8fe548623351207c2d6899e4bf29f54418210d2251eefb77ec7fb9fa3`. The independent
Node reader `conformance/suites/core/interface-intent-consumer.mjs` passes its
one fixture-invariant test; it explicitly does not test a renderer or provider.
Stable entity identity must include the scoped instance/entity identity and
binding generation, never a row position or label. Reorder and remount may
preserve display IDs only when that binding identity is unchanged. Permission
revocation invalidates old input, hides revoked values and requires fresh
owner-authorized state before reactivation. Confirmation/reconnect must
reconcile with the original runtime owner; retries cannot create another
effect. The observable acceptance trace is selection/draft/layout with zero
effects, disable-before-confirm refusal, stale-confirm refusal after
reenablement, one fresh activation, lost-reply owner reconciliation with one
effect total, then reused-row-ID remount and revocation with old input refused.

The O7 Rust worktree has no T2 consumer, but the existing isolated candidate
on `codex/ozagia-o2-dom-intent@d131481` already provides a live Svelte
component, DOM adapter and dedicated Firefox page. Its handoff is
`docs/ui/interface-intent-dom-pilot.md`. `InterfaceIntentAdapter` keeps owner
keys private, scopes random DOM IDs by application instance/authority scope/
binding generation, preserves IDs across reorder for the same entity, and
rejects stale revisions and generations. Permission loss, focus/property
changes, DOM mutation and reconnect revoke the view and remove exposed values.
Only explicit confirmation calls the injected owner; selection/rendering have
zero effects. Lost acknowledgements and absent effects require owner
reconciliation, reuse the same operation identity on a permitted retry, and
never produce duplicate effects. Late receipts cannot restore a revoked view.

That candidate has four jsdom Svelte tests and four dedicated Firefox browser
cases, including reorder with zero effects, one effect after confirmation,
revocation before/after confirmation, property/reconnect changes, DOM tamper
and focus loss. Fixture `web/fixtures/interface-intent-dom.v1.json` SHA-256:
`8c4b692a2a3c419a31c7bff07f5ab70983afa26027833f10d2c5da2ca23fe429`;
adapter SHA-256 `8b6eb780f4a333cd3b8d663b896a90d764d35f49a857774a8f35a729de0b2012`;
Svelte component SHA-256
`eef14e544bfe97925623a980cd708fce3480f244d8605183c9ac50e67406d98e`; browser
test SHA-256
`0a595dfcd356624a8ba05468cae9df174d94e3a6fa5bcc4bc14ee379cc1f3ac9`. The
candidate's recorded validation is zero `svelte-check` warnings, 309 web
tests, and four Firefox 1509 headless cases. This is isolated fake-owner
evidence; do not duplicate its slice in O7.

T2 remains a candidate, not qualified: no real original-runtime adapter or
host event wiring, no independently captured source-driven/Ozma-driven
cross-runtime traces, no T3 round trip, and no A4 review are present. Feed T2
evidence into A4 and wait for T1/I3 evidence before T3. Keep the Svelte bridge
non-production and pass all effect-bearing requests to the original runtime
for authorization and execution. Recipient outcome is measured only by the
fake owner receipt; contribution is the scoped adapter behavior; alternative
cost remains an unmeasured comparison to retaining the existing owner. Preserve
G2/G3/G4, publication, merge, tag and pin gates.

## Integrated B2/B3 consumer verification (December 18)

At integration checkpoint `af75d9e81d1f8893652df50795ba57add637aacd`, the
standalone project-task journal crate passes 51/51 tests using:

```sh
CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-cargo-target-integration \
CARGO_BUILD_JOBS=1 TMPDIR=/tmp cargo test --offline --locked \
  --manifest-path /applications/data/projects/ozmadev/ozagia-rust-integration-20261218/rust/noncore/project-task-journal/Cargo.toml
```

The independent six-case B2/B3 claim-check was copied to the disposable
`integration/ozagia-claim-check-rust-integration` harness and its journal path
was redirected to this integration checkout. It passes 6/6 with the same
single-job, offline, disk-backed build settings. The harness still consumes the
read-only bootstrap queue crate from `ozagia-bootstrap@a2514c2`; no bootstrap
files were changed. Journal source SHA-256:
`d16d665ba57e8be1503f7995a784ebfa7d60bcce0ef2330f8cad089bb6a177f3`.
Harness manifest SHA-256:
`7969904c2e5233e40606ea3e58a4cbe32e8a3c59d3e482615b7de9c03cb1a74c`;
tests SHA-256: `e54a28ab4fa72ee2ce6653ab2a232978d8e70ad734ec0a9ec6630e089b436abc`.
These checks establish the disposable journal/queue contract only. They do not
close host lease or G2/G3/G4 authority, runtime, packaging, security, or rollback
gates, and do not change Python `OutcomeStore` authority.

## B3 separate-history reconciliation (December 18)

codex/ozagia-b3-admission at 6b88370cc339932172b76fc15fa2dad124459332 is
integrated as a separate 16-commit history from its common base with this
branch. The merge retains its canonical B1 task-ID/current-source revision
qualification, admission preflight, atomic admission evidence, coordinator
pause/steer/resume/revoke controls with epoch fencing, and allocation preview.
It also retains the O7 independent journal byte reader and supports both the
B3 nested recipient measurement envelope and the explicit GE12 operation,
acknowledgement, effect, evidence, and decisive-warning fields during replay.

The integrated standalone journal crate passes 58/58 tests. This includes
B3 admission/coordinator/allocation tests, the six B2 external-claim cases'
underlying journal invariants, the independent audit reader, and GE12 replay
for both nested and explicit evidence forms. The external six-case claim-check
passes 6/6 against this exact journal source and the read-only queue dependency
from ozagia-bootstrap@a2514c2ecd2c713c9d2937cbd44e040aecf5bf3a.
Config-loader oracle fixtures pass 16/16 after unioning the O7 and B3 fixture
sets; daemon wire fixtures pass 8 plus 3 reply-ID cases.

Standalone journal command:

    CARGO_TARGET_DIR=/applications/data/projects/ozmadev/.ozagia-cargo-target-integration \
    CARGO_BUILD_JOBS=1 TMPDIR=/tmp cargo test --offline --locked \
      --manifest-path /applications/data/projects/ozmadev/ozagia-rust-integration-20261218/rust/noncore/project-task-journal/Cargo.toml

The disposable external harness is
/applications/data/projects/ozmadev/integration/ozagia-claim-check-rust-integration;
its manifest points at this branch's journal and bootstrap's queue crate.
Harness test source SHA-256:
e54a28ab4fa72ee2ce6653ab2a232978d8e70ad734ec0a9ec6630e089b436abc.
B3 contract, qualified-candidate, and admission-preflight fixture hashes are
16f115d4f46b009fb0fa2497574f9886d96ec10c28050e9236f0161ee2ccd7ef,
c192ce2f4720d7e1e4ff47b21bb8aa7affb171be82502f75332875c21c57623b, and
a0756a5ca4c20bac0346bfb612a29ea1fecca4847ca2b35186cc1de398310ce3.
No graph write, production authority, or dispatch was added. The B3 adapter is
still an offline preflight contract; G2/G3/G4, runtime, packaging, security,
and rollback gates remain open.

## B2 Windows backend merge (December 18)

The Windows backend from codex/b2-windows-journal at
fd5de0ea3ea54a73d8fd86045839af2ab57ba506 is retained in the integrated
journal. It uses drive-letter-only paths, handle-relative NtCreateFile opens,
reparse-point and hard-link rejection, pinned parent handles, owner/DACL
validation, protected owner-only journal and lock ACLs, exclusive journal
handles under LockFileEx, EOF appends under lock, and file flushes. It does not
modify parent ACLs or claim power-loss durability for a newly created name;
UNC/device paths remain unsupported. journal_windows.rs SHA-256:
5fcae25b2b03a4fc64bc67eeb0889e49636337b14656f61426c210721da81ecd.

The source-branch verification record reports stable and Rust 1.70 Linux
journal tests, Windows GNU/MSVC test compilation, packaged-crate checks, and
46 Windows-target tests under Wine. Wine does not expose its created directory
symlink through symlink_metadata, so the reparse assertion was skipped.
Native Windows ACL, reparse, lock, replacement, concurrent-writer, and
commit-uncertainty qualification remains open. This platform slice remains
opt-in and does not change Python OutcomeStore authority.
