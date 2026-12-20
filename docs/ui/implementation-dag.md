# Interface redesign and full Rust migration · implementation DAG

**Status:** session-local execution plan. **Owner:** project maintainer. **Date:** 2026-12-16. **Plan ID:** `ozagia-ui-001`. **Target:** all rebuilt Ozagia functionality in Rust. **Companion design:** [reference](README.md) · [migration inventory](migration-inventory.md) · [Ozma integration](ozma-integration.md) · [modes and graph](modes.md) · [web screens](web.md) · [migration](migration.md) · [terminal](terminal.md).

**Ozma SDK integration:** use the [pinned SDK-specific plan](ozma-integration.md) and its O1–O4 dependencies. Ozagia consumes shared application/service/UI contracts and reports concrete residuals to SDK; no duplicated divergent UI contract. Integration means portable standalone Rust first, optional Ozma host binding second, with explicit grants and no ambient authority.

## Goal and boundaries

**2026-12-17 session handoff:** for D5/D6, I4 and I6 use the B2–B5 acceptance
cases in `feat/ozma-bootstrap:docs/plans/2026-12-17_rust_intent_handoff.md`.
Require process-intent and test provenance parity (`efc6f56`), lost-edit
reconciliation and independent replay/route evidence (`c342d42`, `757231c`).
Unknown or competing receipts remain unresolved; passing output alone cannot
authorize acceptance. These are open integration checks, not completed ports.

**B2/B3 journal consumer handoff (2026-12-17):** use the isolated checkpoint
`codex/ozagia-b3-admission` at `e664f9e` and machine-readable fixture SHA-256
`16f115d4f46b009fb0fa2497574f9886d96ec10c28050e9236f0161ee2ccd7ef`. The
journal suite passed 53 cases and the external claim-check passed all six,
including cancellation, stale-epoch fencing and lost-reply deduplication.
Interpret a lost acknowledgement separately from an absent recipient effect;
replay restores operation identity, and projections retain decisive warnings.
A fresh retest against current `ozagia-bootstrap@8c6707b` and
`ozagia-i0o-hardening@2177379` found the shared disposable claim-check fixture
stale: tasks A/B omit the portfolio queue's required
`source_revision_state: "current"`, so all six tests fail admission before
journal behavior. The shared fixture was left untouched. A scratch-only copy
adding that current revision fact passes all six tests under
`TMPDIR=/tmp`, disk-backed `CARGO_TARGET_DIR`, offline and two Cargo jobs; its
`tests/claims.rs` SHA-256 is
`0947d3160116d0c2272ecd6d71343c31c77fdeaba0851302674fbd3a14377db5`. This is
the current journal evidence for D5/D6 and I4/I6 consumers, not production
authority or a replacement portfolio graph. B4 inquiry routing remains subject
to the adaptive-model inquiry rule when a routing decision is in scope.

**B2/B3 current consumer retest (2026-12-18):** revalidated
`codex/ozagia-b3-admission@6b88370c` with `TMPDIR=/tmp`, a disk-backed target
under `/applications/data`, offline locked Cargo, and two jobs. The journal
suite passes 54/54; package verification and `cargo fmt --check` pass. The
public-contract fixture remains SHA-256
`16f115d4f46b009fb0fa2497574f9886d96ec10c28050e9236f0161ee2ccd7ef`, and
`route_evidence.rs` is
`cf88651546e539b3b1dc1a0db182b027481d91bb82cd271405f7d7bde11048e0`. The
six-case disposable claim-check passes against current
`ozagia-i0o-hardening` and `ozagia-bootstrap` paths, using a scratch copy whose
`tests/claims.rs` SHA-256 is
`0947d3160116d0c2272ecd6d71343c31c77fdeaba0851302674fbd3a14377db5` because
the shared fixture still lacks the required current source-revision facts.
Cases verify preview admission, active-claim fencing, preservation of live
conflicts across re-preview, race/restart, expired-overlap replay, and
cancellation/fencing/lost-reply deduplication. Existing route-evidence replay
tests separately verify that acknowledgement loss is not treated as evidence
of a missing recipient effect and preserve operation identity, receipt
identity, uncertain/reopened outcomes and decisive warnings. This is a local
consumer qualification only; no production authority or gate changed.

**GE12 recipient decision handoff (2026-12-17):** carry the replay/projection
boundary from `ozagia-b3-admission@e664f9e` into Rust routing and evaluation
consumers. Treat a lost acknowledgement separately from whether the recipient
effect was observed; retain task/attempt/phase/route/operation identity and
decisive warnings on replay. Record recipient outcome, contribution, and
alternative cost as separate evidence dimensions. B2 allocation preview does
not estimate those measures; B4 supplies recipient outcome observations, while
B6 owns adequacy, contribution and relative-cost evaluation. Before adaptive
routing evaluates alternatives or selects automatically, first reuse valid
task evidence, ask only for missing decisive information, and compare with
doing nothing; report inquiry cost separately from actual recipient outcome.
The B4 oracle is
`feat/ozma-bootstrap@c342d4241af1834c869ed858c22678ca9deb50c0`
(`test_bootstrap_b4_lost_edit_reply`). The B3 public-contract fixture remains
SHA-256
`16f115d4f46b009fb0fa2497574f9886d96ec10c28050e9236f0161ee2ccd7ef`.
This is a consumer rule and offline evidence only; it adds no inference,
dispatch, graph write or authority and leaves G2/G3/G4 unchanged.

**B4 inquiry completeness follow-up (2026-12-18):** after the required
`doing_nothing` baseline was added, review against the adaptive routing plan
found the Rust inquiry still omitted the deadline. Isolated worktree
`/applications/data/projects/ozmadev/ozagia-b4-deadline@codex/b4-inquiry-deadline`
now requires and projects an explicit deadline statement; callers may state
“No fixed deadline,” while missing or blank values fail closed. The focused
full `ozagia-route-policy` crate suite passes 34/34 on stable and Rust 1.70.
Handoff:
`docs/results/2026-12-18_b4_deadline_handoff.md` in that worktree. Recipient
outcome, contribution and alternative cost remain separate; no production
authority or gate changed.

The same checkpoint's route-policy package now gives its local queue
dependency the explicit `=0.1.0` version requirement. Stable and Rust 1.70
`cargo package --offline --locked` archive verification pass with an explicit
local patch for the unpublished queue crate. Registry resolution still needs
the queue dependency published or vendored; no publication occurred. Package
metadata still warns about missing docs/homepage/repository. Tests from the
unpacked archive pass 34/34 on each toolchain with the same patch; stable and
Cargo 1.70 archive SHA-256 values are `b3c799407c65c6bf3cbf74076d34834af6ed7dc38a3c0710f76a7ae85b1e950e` and
`bdd88372d8aa1fb0141cacbc97991451fb6ad620e084fd611f70eea923da0c34`.

**O2 atomic DOM binding follow-up (2026-12-18):** isolated worktree
`/applications/data/projects/ozmadev/ozagia-o2-atomic-bindings` makes attach and
patch ID-map replacement atomic. A generated-ID collision now revokes and
hides the projection rather than leaving partially rewritten bindings. The
focused Vitest suite passes 5/5, `svelte-check` reports zero diagnostics, and
the four local Firefox cases pass. Handoff is recorded in
`docs/ui/interface-intent-dom-pilot.md` in that worktree. This remains a
fake-owner pilot; real Python-owner integration, captured T2/T3 traces,
independent review, A4, packaging and rollback remain open.

**B4 inquiry baseline follow-up (2026-12-18):** the Rust portfolio preview
previously accepted any nonempty alternatives map, so it could omit the
required comparison with doing nothing. Isolated worktree
`ozagia-b4-inquiry@codex/b4-do-nothing-baseline` now rejects that omission and
includes a nullable-cost baseline in its example. The 25-case
`portfolio_preview` suite passes offline with `--locked`; formatting and diff
checks pass. Handoff: `docs/results/2026-12-18_b4_do_nothing_baseline.md` in
the isolated worktree. Recipient outcomes remain unverified unless reported;
contribution remains unestablished by this preview; cost components remain
separate caller inputs. No route selection, provider dispatch, graph write or
authority change occurred; Python remains authoritative and G2/G3/G4 remain
unchanged.

Migrate Ozagia entirely to Rust in dependency order. All new or rebuilt production functionality, including TUI, HTTP/API, agent orchestration, graph projection, persistence, auth and web UI, targets Rust. Preserve an adaptive management dashboard containing a conversation, the four mode concepts and model-readable setup graph. Keep legacy Python as a compatibility implementation only until each Rust subsystem passes parity, security, test, packaging and rollback gates.

This DAG records work **in this document and isolated worktrees for this session only**. A session goal was set, but no authoritative Ozagia project task-DAG writer is available; this does not represent project-journal state. The user expressly asked to execute using subagents. Three isolated Rust pilots and one inventory procedure were produced; outputs remain independent unless intentionally integrated.

Existing uncommitted changes are present across the working tree, including major Svelte and Python modifications. Preserve them; do not regenerate the web build, clean assets, reset, rebase or overwrite the worktree as part of this plan. Before any later implementation, identify which changes are user-owned, agree the intended branch/worktree, and agree how the plan should enter the project’s authoritative journal. The `docs/ui` reference artifacts are in this tree, but are not a substitute for journal-backed progress.

## DAG rules

```text
Dependency direction: predecessor ──► successor
Ready: all blocking predecessors accepted; review-only input is labelled.
Exit: objective-specific evidence below, reviewed by the named owner.
Change: update this plan, status and edges before executing newly scoped work.
Blocked: stop dependent nodes; preserve output, record exact dependency.
```

Independent nodes may run in parallel only when they neither edit shared files nor depend on unreviewed output. The delivery waves are design constraints, not invitations to start agents. G0 is the governance gate; it has no automatic transition into implementation.

## Node register

**Ozma integration (2026-12-16):** use the [SDK and web service migration contract](ozma-integration.md)
at SDK candidate `f0126b9469547e53af94a0a4a62b209da45ff3f0`. The existing pilots
are evidence for their own scope only. O1–O4 below are plan-local IDs, not
controller or OzmaOS gates. Standalone Rust reducer work may proceed under O2;
SDK-facing projection waits for the pinned schemas/fixtures. No change to G2/G3
production authorization.

| ID | Status | Work and deliverable | Acceptance evidence | Blocking dependencies | Execution authorised |
|---|---|---|---|---|---|
| **G0** | Done · updated scope | Record user direction: entire application migration to Rust; coexist until parity. | Goal state updated; full Rust target stated above. | — | Yes |
| **R1** | Done · advisory | Independent review of modes/setup graph, graph authority and permission scope. | Findings integrated below; no file changes. | G0 | Yes, review only |
| **R2** | Done · advisory | Independent review of Leptos migration boundaries, feasibility, cutover and rollback. | Findings integrated below; no file changes. | G0 | Yes, review only |
| **R3** | Done · pure contract slice; report port continues | Port `core/apertures.py::validate_aperture` as the first `ozagia-report` Rust contract. TOML loading, built-in definitions and graph projection remain separate work. | Isolated commit `/applications/data/projects/ozmadev/ozagia-o3-status@193c7498d320176a3684f7b7166d49de9457ac11` adds `rust/crates/ozagia-report::validate_aperture`. Its shared fixture SHA-256 is `06261a109adcfeea96df70d69f352d05b3b70bd3bf0944f31561040abf389b7b`; 29 cases cover normalization, defaults, ordered map collision, integer boundaries, exact errors and input immutability. Python validator and Rust fixture test pass. The full root workspace passes 86 tests across 25 targets on stable and Rust 1.70; cargo package verification includes the fixture and unpacked package tests pass on both toolchains. Normal runtime dependency is `serde_json`. No runtime dispatch changed; Python remains authoritative. | D1, G3, I0 | Yes · isolated library; no route/runtime dispatch |
| **R4** | Partial · isolated pure projection implemented | `ozagia-report::build_view` ports `core/view.py::build_view` over explicit graph JSON and a validated aperture. Shared five-case fixture `rust/crates/ozagia-report/fixtures/view/cases.json` (SHA-256 `73e875461b5d2e9d7c77aaf051f5b500075311b7fe1a9a4408de27102ac88191`) covers full dev-memory/research output, deterministic duplicate edge IDs, scope/depth, caps, omission warnings, falsey attribute group retention, provenance, separate lost acknowledgement and missing recipient-effect fields, restored operation identity and decisive warning retention, malformed graph/depth refusals, and input immutability. Rust fixture tests and Python oracle validator pass; workspace suites pass on stable and Rust 1.70; stable `cargo package` verification and tests from the unpacked package pass on both toolchains; formatter and diff checks pass. | Old Cargo 1.70 `cargo package` verification itself re-resolves transitive versions and selects Serde 1.0.230 despite the archive lock; the packed artifact includes the workspace lock and passes unpacked tests on 1.70. No runtime dispatch; Python remains authority. | D1, G3, I0, R3 | Yes · isolated library only |
| **R5** | Implemented · isolated timeline helper | `ozagia-report::node_dates` ports `core/view.py::node_dates` for caller-supplied projected nodes. Shared ten-case fixture `rust/crates/ozagia-report/fixtures/node-dates/cases.json` (SHA-256 `620c532ca4b6b03f869b3aa1157636ac51619c4441834d77681f68b283e781c2`) covers ordered date-field precedence, timestamp truncation, compact digit dates, Python Unicode `isdigit` behavior, structural-only date recognition, empty attributes and input immutability. The same checkpoint corrects Python truthiness for empty arrays/objects and grouping of false, zero, empty-list and empty-object attribute values in R4 (six projection fixture cases; SHA-256 `73e875461b5d2e9d7c77aaf051f5b500075311b7fe1a9a4408de27102ac88191`). Python validators and Rust crate/workspace suites pass on stable and Rust 1.70; stable package verification and unpacked package tests pass on both toolchains; formatter and diff checks pass. Isolated commit `ozagia-o4-report-dates@5292194725360058cd5b33d4b44f24ccbdb76440`. | Pure library only; Python remains authority. No route/runtime dispatch. | R4 | Yes · isolated library only |
| **R6** | Implemented · isolated deterministic serializer | `ozagia-report::render_json` ports `core/view.py::render_json` with recursive key sorting, two-space indentation, UTF-8 string output, Python float thresholds/exponent padding, and final newline. Six shared cases (SHA-256 `290c86a92ac2e1e9e8f77890b9f4deba91135cf19794a14cf54d33e9bce24d50`) compare exact bytes across nested objects, Unicode/control strings, empty containers and non-finite float refusal; an additional 168 programmatic IEEE-754 values cover exponent boundaries, extrema and deterministic random finite values. Python validator, stable/Rust 1.70 workspace suites, stable package verification, and unpacked package tests on both toolchains pass. Isolated commit `ozagia-o5-report-render@80bd85004af767b50f1c9c44057daf41ce320be9`. | Pure library only; no runtime dispatch, Python remains authority. | R4, R5 | Yes · isolated library only |
| **D1** | Done · inventory baseline; subsystem gates carry residuals | Inventory Python modules, entrypoints, APIs, state formats/writers, integrations and packaging; classify Rust target/compatibility. | Current-tree reconciliation accounts for all 555 Python modules and 114 runtime assets (669 paths). Core has per-module candidate ownership for 135 direct modules; remaining package modules have per-file target/area dispositions. All 41 entrypoints and 44 root CLI subcommands have help snapshots. CLI, HTTP, MCP, state-writer, adapter/format, and packaging audits enumerate behavior or explicitly mark unresolved details; no unresolved item is represented as passed parity. Python 3.13 baseline: 10,051 passed, 104 skipped, one external Ocelot GLIBC 2.43-on-2.39 failure. Wheel/sdist include all 114 assets and the temporary installed-wheel resource check passed, while the sdist leak is recorded as a release blocker. Detailed operation schemas/effects, route cross-products, authority recovery, published artifacts and compatibility remain acceptance gates on the relevant implementation nodes; see [D1 residual-to-gate map](d1-residual-gates.md). | G0, R1, R2 | Yes; inventory frozen, per-slice gates required |
| **D2** | Pilot contract complete; validation pending | Define canonical names and scope for all four modes. | Four choices, canonical naming and transitions specified; user/task research remains. | R1 | Yes, design |
| **D3** | Pilot contract complete; validation pending | Define deterministic Auto routing and resolution display. | Precedence, multi-target handling, explicit scope resolution and no silent consent specified. | D2 | Yes, design |
| **D4** | Pilot contract complete; implementation pending | Define stable-work and input interaction contract. | Draft/focus/scroll, pending review and browser/terminal key boundaries specified. | D3 | Yes, design |
| **G1** | Done · pilot scope | Allow bounded pilots in named isolated worktrees. | Separate worktrees verified; primary uncommitted application paths untouched; Leptos extra file preserved for owner review. | G0 | Yes, bounded pilots |
| **D5** | Pilot contract complete; production contract pending | Specify setup graph/services in Rust, temporary Python compatibility only. | Pilot exists; production sources, serializer and real authorization remain unspecified. | R1 | Yes, pilot only |
| **D6** | Contract specified; implementation pending | Specify graph operations and transaction lifecycle. | Shared preview API and failure/reconcile lifecycle specified; exact authoritative operation selection still pending. | D5 | Yes, design |
| **D7** | Pilot sample validated; user research pending | Validate adaptive dashboard and mode interaction. | Gallery/browser checks plus state-machine tests; PTY, integrated web, Auto-conflict scenarios and blind user trials remain. | D2, D3, D4 | Yes, bounded validation |
| **G2** | Gate · waiting | Approve graph, threat model and transaction before any graph-backed writes. | Production source, capability policy, writer and transaction not verified. | D1, D5, D6 | No · pilot read-only only |
| **I1** | Done · isolated pilot | Rust-first TUI mode state-machine pilot. | `rust-pilot/terminal-mode`; Rust std-only; `cargo fmt --check` and 4 unit tests passed. State transitions, Auto label/rationale, draft and selection preservation; no TUI/input integration. | G1, D2, D3, D4 | Yes, bounded |
| **I2** | Done · isolated pilot | Rust-first read-only setup graph contract/projection. | `rust-pilot/setup-graph`; `cargo fmt --check`, `cargo test` passed (4 unit, doc-tests pass). Typed provenance, bounded projection, principal/scope/capability/request cache and authorization-before-cache. No production integration. | G1, D5 | Yes, bounded |
| **I3** | Done · isolated pilot | Rust-first Leptos/Axum SSR skeleton. | `web-rs-pilot/` in assigned worktree; restrictive CSP header, GET mode selector, `/healthz`; fmt/check/test exit 0; 1 test passed. Related sibling untracked `server/` outside workspace is preserved. | G1, R2 | Yes, bounded |
| **P1** | Done · bounded algorithm pilot | Implement pure `edit-lossless` leaf operations in an isolated Rust library; no Python bridge, filesystem access, parser integration or authority transfer. | Source-reviewed against `edit/lossless.py`; Rust tests cover line boundaries, Unicode-scalar edits, empty leaves, range errors, CST offsets, `stats()` collisions/order; direct Python output comparisons agree. `cargo fmt --check`, `cargo test` (7), `cargo tree -e normal` (no deps) pass. Rust `str`/`i64` limits are documented for future bridge design. Python remains sole production implementation. | G1; D1 source inventory for `edit/lossless.py`; non-core DAG proposal | Yes, bounded pilot only · `/home/matt/.codex/worktrees/8300/ozagia`, branch `codex/ozagia-p1-edit-lossless` |
| **B** | Partial · opt-in Rust library; no bridge | Implement the production-target pure `edit-lossless` leaf library from the Python source contract. | Standalone std-only crate in `/home/matt/.codex/worktrees/ozagia-o2-reducer`, branch `codex/ozagia-o2-reducer`, commits `7ca9c23`, `9e6ffb9`. Shared line, replacement, snapshot and error fixtures are checked by Rust and Python; 11 Rust tests pass on stable and Rust 1.70; formatter, empty normal dependency tree and diff checks pass. Python remains authoritative. | A-edit pure request/result/error/capability fixtures are complete (`d8f7a8b`); versioned runtime bridge, surrogate/integer representation policy, package/clean-install, security, compatibility and rollback gates remain | Yes, opt-in library only; no production routing |
| **B-bridge** | Partial · PyO3 package and security gates advanced; no production route | Define and verify a versioned Python boundary for B while keeping the original Python implementation default. | Isolated branch `/applications/data/projects/ozmadev/ozagia-edit-pyo3-pilot`, commit `d373690`, builds an `abi3-py312` Maturin wheel with patched PyO3 0.29.0 (optional bridge MSRV 1.83; pure core Rust remains 1.70). A locked Maturin 1.16.0 + Zig 0.17.1 Linux x64 build produces manylinux2014/2.17 tags; `readelf` shows GLIBC symbols through 2.14. API and facade fixture validators pass on CPython 3.12 and 3.13. The rebuilt wheel is bundled with pinned CPython 3.13; full install/TUI/index/MCP/IaC/reinstall/uninstall smoke passes and manifest SHA-256 matches the wheel. Release suite: 18 passed; Ruff and diff checks pass. RustSec audit exits 0 with no findings in the 16-crate lockfile, resolving two advisories in PyO3 0.22.6. Boundary review found no bridge I/O, authorization, or Rust `unsafe`. Release preparation rehearsal confirmed app/extension PEP 440, Cargo and lock versions, prerelease tag; a locked prerelease wheel build succeeded. The release workflow now builds platform-native wheels for its Linux x64/arm64 and macOS x64/arm64 runners. The explicit `RustLosslessText` facade preflights surrogate and wide-integer inputs into Python; `lossless.py` imports no bridge and remains default. | prerequisite review pending | Four-platform GitHub matrix not yet run. Clean-install and bundle smoke evidence for Linux arm64 and macOS x64/arm64, build-input provenance, paired compatibility window, explicit app selection, and rollback drill remain. No production routing; Python remains authoritative. |
| **G3** | Done · continue phased Rust migration; no cutover | Decide whether to continue whole Rust migration, preserving Python until per-subsystem gates pass. | User explicitly directed completion of the Rust migration with Python compatibility until parity/security/package/rollback gates pass. Evidence includes R1/R2 reviews, I1–I3 pilots, P1 pure library, prescribed Python 3.13 baseline, and identified packaging/platform risks. This authorizes phased implementation only; G4 still controls cutover and Python retirement. | D1, I1, I2, I3 | Yes · phased implementation; no cutover |
| **I0** | Done · isolated pure contract | Create `rust/` workspace and `ozagia-contracts` crate; port pure `core/keys.py` format/parse/file lookup as the first reusable Rust contract. No persistence, graph write, FFI, or Python dispatch in this slice. | Same 21 pipe-delimited golden rows are consumed by Rust `include_str!` tests and a Python source validator. Alias and qualname separators, empty parts, file extraction, text keys and exact failures agree. `cargo fmt --check`, `cargo test --workspace` (1), `cargo tree --workspace -e normal` (std-only), Python fixture validator and `git diff --check` pass. Rust integer/string limits are documented. Opt-in; Python remains runtime authority. Isolated worktree `/home/matt/.codex/worktrees/ozagia-i0-contracts`, branch `codex/ozagia-i0-contracts`, commit `baca622`. | D1, G3, P1; core-cycle proposal reviewed for contracts ownership | Yes · isolated worktree, read-only contract |
| **I0a** | Done · isolated path contract | Add `ozagia-config` path primitives for `state_dir`, `state_path`, `state_rel`, taking explicit root and injected override. Keep Git discovery, TOML, ambient env access and production wiring out of this slice. | Seven shared path rows are consumed by Rust and Python validators; test covers default/empty/relative/absolute overrides, dot segments, `link/../state` ordering, external-state result and plain path joining. Rust/Python tests, formatting, dependency audit and diff check pass. Resolver uses filesystem metadata/canonicalization; platform, dangling-symlink, inaccessible-path and non-UTF-8 differences are documented. `state_path` is explicitly not confinement. Python remains runtime authority. Isolated branch `codex/ozagia-i0-contracts`, commit `2a623b7`. | I0; config boundary review; core crate DAG Wave 0 | Yes · isolated path contract |
| **I0b** | Done · bounded Linux pilot; broader platform gate open | Add `ozagia-fs` port of `core/bounded_read.py` (`open_regular`, `read_bytes`) using descriptor-relative no-follow opens and final regular-file verification. Keep production callers on Python. | Shared differential fixtures cover root/path validation, regular bytes and exact limit boundaries, explicit errors, directories/FIFOs and leaf/ancestor symlinks. Unix stress test swaps an ancestor between a directory and outside symlink; no outside bytes observed. `rustix 0.38.44` safe `openat`; `NOFOLLOW`, `CLOEXEC`, `NONBLOCK`, `fstat`; no direct unsafe FFI. Linux tests, macOS and Windows cross-target checks, Rust formatting, Python source validators, dependency tree and diff checks pass. Windows fail-closed test compiles but was not executed. Native behavior is verified only on Linux; macOS runtime, Windows packaging, and cross-platform compatibility remain open. Python remains authoritative. Isolated worktree commit `a7b4bd2` plus current uncommitted continuation on `codex/ozagia-i0o-loader-hardening`. | I0, I0a; core crate DAG Wave 0; bounded-read security review | Yes · isolated, opt-in Rust API |
| **I0c** | Done · pure access policy | Port `Grants` role lookup, rank comparison, project visibility and system/everything flags from `core/access.py`. Keep registry parsing, persistence, locking and mutations in Python. | 38 shared fixtures exercise Rust and Python source for default deny, viewer < contributor < approver < owner, everything override, system access and visibility order/duplicates. Rust tests also cover duplicate project IDs and named defaults. Workspace formatting/tests, std-only crate audit, all fixture validators and diff check pass. Strong `Role` enum differences for invalid Python strings are documented. No I/O or dispatch. Isolated branch `codex/ozagia-i0-contracts`, commit `db4ee0e`. | I0; core access policy source review; no registry writes | Yes · isolated policy contract |
| **I0d** | Done · isolated strict decoder | Port `core/cbor.py` WebAuthn/COSE subset: bounded exact decode and prefix decode; integers, bytes/text, arrays, integer/text/byte map keys, booleans/null; refuse tags, floats, indefinite/reserved values, duplicates, invalid UTF-8, truncation, excess depth/items/bytes. | 50 shared fixtures compare normalized decoded values, insertion order, exact messages and prefix offsets. Paired exact/over MAX_DEPTH and MAX_ITEMS checks, exact/+1 MAX_BYTES, unsigned/negative 64-bit endpoints, duplicate int/text/byte keys. Rust tests and Python source validator pass; `cargo fmt --check`, workspace tests, dependency audit and diff check pass. Std-only, no unsafe/I/O. Typed API difference is documented. Opt-in; Python remains runtime authority. Isolated branch `codex/ozagia-i0-contracts`, commit `5f90aa8`. | I0; core CBOR source contract; security slice review | Yes · isolated pure decoder |
| **I0e** | Done · read-only config source selection | Port ordinary (non-scoped) `config_sources` / `config_path` selection with injected root, environment snapshot, cwd and home inputs. Include env-config validation, state/root/repo precedence and versioned-file identity handling. Keep TOML parsing, scoped reads, ambient env, Git discovery and runtime dispatch out of scope. | 11 shared fixtures compare resolved root, exact active/path list, precedence and kinds against Python, including relative root/env, state override, both layers, env=repo and exact missing-env error. Read-only filesystem probes. Workspace tests, formatting, dependency audit, all five Python fixture validators and diff check pass. `~user` and platform-specific path behavior documented. Python remains authority. Isolated branch `codex/ozagia-i0-contracts`, commit `a5cdbdc`. | I0, I0a; core config boundary review; core crate DAG Wave 0 | Yes · isolated read-only selection |
| **I0f** | Done · pure TOML section merge | Port `load_config_section`'s value parsing/merge contract for supplied repo and legacy bytes: TOML tables, per-key origins, raw per-source tables, absent/non-table sections, malformed UTF-8/TOML errors. Keep source discovery (I0e), filesystem reads/scoped reads and project-wide mapping/cache out of scope. | Six shared Python/Rust fixtures compare normalized values, origins, raw source tables and stable error categories; legacy values override repo values; wrong section type gives exact error; invalid UTF-8 and syntax failures are attributed to the correct source. `cargo fmt --check`, Rust workspace tests (11), all seven Python fixture validators, dependency-tree/MSRV audit (resolved packages declare Rust ≤1.70), and `git diff --check` pass. `toml 0.8.19` and transitive lock versions retained at the workspace MSRV. No runtime dispatch; Python remains authoritative. Isolated branch `codex/ozagia-i0-contracts`, commit `8827d1b`. | I0e; std-only key/path foundations; config parse boundary review | Yes · isolated pure bytes-to-section contract |
| **I0g** | Done · scoped config selection/read | Port the `scoped_reads=True` source path rules with injected root/environment/cwd/home inputs, and add a Rust boundary that reads the selected config files only through `ozagia-fs::read_bytes` with the existing 2 MiB limit. Preserve the Python distinction for ignored out-of-root `OZAGIA_CONFIG`, lexical absolute roots, scoped state overrides, source precedence and versioned-file identity. Keep full project schema validation, cache, ambient environment and runtime wiring out of scope. | Ten shared differential fixtures compare root, legacy/repo/active paths, precedence, kinds and source path lists. Rust reads use the no-follow bounded filesystem crate; tests cover external env fallback, aliases, relative/absolute state overrides, symlink rejection and exact/+1 2 MiB boundaries. `cargo fmt --check`, workspace tests (15), all eight Python fixture validators, normal dependency tree/MSRV audit (≤1.70), and `git diff --check` pass. Account-specific `~user` expansion requires an injected home map; unknown homes fail closed. Linux only; non-Linux safe reads fail closed pending platform verification. No runtime dispatch; Python remains authoritative. Isolated branch commit `3ef17d1`. | I0b, I0e, I0f; config scoped-read boundary review | Yes · isolated, opt-in config read boundary |
| **I0h** | Done · versioned config mapping | Port the pure single-file registry mapping and normalization boundary (`_project_config_values`, `_map_project_value`) from parsed versioned TOML values into the legacy-shaped settings record, including sorted unmapped reports and source-attributed mapping failures. Preserve aliases and values intentionally skipped for defaults. Do not partially reimplement `core.settings.validate_file_value`; full per-key registry validation is I0i. Exclude legacy schema parsing, cross-file merging/references, root-derived model defaults, cache signatures, adapter-base choice and runtime wiring. | Eleven shared Python/Rust fixtures cover aliases, normalized choices, skipped/default-producing values, unknown groups/keys, duplicate target aliases, nested/model sections, error categories and source attribution. A source validator checks the Rust mapping key/target table against every Python `_PROJECT_CONFIG_KEYS` entry. `cargo fmt --check`, Rust workspace tests (16), all eight Python fixture validators, dependency tree/MSRV audit (≤1.70), Ruff for the new validator and `git diff --check` pass. No registry-value validation or runtime dispatch. Python remains authoritative. Commit `491bbb7`. | I0f, I0g; config schema boundary review | Yes · isolated, pure versioned config mapper |
| **I0i** | Implemented · settings registry value validation | Port strict TOML value validation for the supported mapped registry keys and dynamic tables used by `settings.validate_file_value`, as a pure API over explicit key/value inputs. Match type checks, normalization, constraints, dynamic tables and source-attributed errors; no environment reads, file reads/writes or runtime wiring. | 70 shared Python/Rust fixtures cover all I0h mapped keys, both settings aliases, validator families, normalization, limits, bool/integer distinction, number boundaries, dynamic harness names/policies, and invalid values. Rust exposes both context-free and source-attributed APIs. `python3 rust/scripts/validate_config_registry_validation_fixtures.py`, `rustfmt --check`, `cargo test --offline -p ozagia-config` (9), and `git diff --check` pass. Preserves Python's current permissive `pkg..module` adapter-name behavior. Python remains authoritative. Isolated commit `210c000`. | I0h; settings registry validator boundary review | Yes · isolated, pure validation contract |
| **I0j** | Implemented · security/secrets policy resolution | Resolve already parsed `[security]` and `[secrets]` values from repo and legacy sources plus explicit environment values into effective policy settings, per-key origins and bounded diagnostics. Preserve security's strict repo/forgiving legacy distinction and secrets' separate precedence/validation/redaction behavior. Exclude file reads, cache, secret reference/provider resolution, grant registries, scanning/enforcement and runtime wiring. | Shared policy-value fixtures cover every security/secrets key, normalization, invalid types, limits and boundaries; Python validator calls the existing registry/secret parsers and Rust tests consume the same TSV. Rust tests also cover defaults, repo-over-legacy validation and legacy precedence, Python-compatible legacy scalar/list coercion, effective max-findings cap, environment precedence and invalid fallback, malformed sources, sorted unknown secret keys, bounded diagnostics and canary redaction. Python validator, `rustfmt --check`, full offline workspace tests (29), Rust 1.70 workspace tests (29), dependency tree and `git diff --check` pass. No runtime dispatch. Python remains authoritative. Isolated commits `38a132f`, `060431b`. | I0f, I0g; security/secrets policy boundary review | Yes · isolated, opt-in policy value contract |
| **I0k** | Implemented · legacy flat config schema | Port flat legacy-shaped settings (`index`, `memory`, `adapters`, `reads`, `jobs`, `tests`, `lint`, `iac` roots/globs, `review`) into typed normalized Rust values with explicit root facts. Preserve defaults, path normalization, deduplication, type distinctions, bounds, and source-attributed errors. Exclude named model tables, `iac.remote_states`, cross-file merge, cache, adapter loading, and runtime dispatch. | Sixteen shared JSONL cases compare full normalized `LegacyFlatConfig` projections and valid/error outcomes against Python `_parse`, including root-derived `import_roots`, defaults, deduplication, flat field values, wrong types, path traversal, globs and unknown keys. Python differential validator, Rust crate tests (10), formatting, stable and Rust 1.70 full workspace tests (29), and diff checks pass. Python remains authoritative. Isolated commits `29cbba2`, `c6dcf3c`. | I0h, I0i, I0j; flat schema boundary review | Yes · isolated pure schema contract |
| **I0l** | Implemented · named project model schema | Port IAC remote states, environments, services, relays/specs, runtime services/tunnels, and migration paths/pairs as opt-in Rust types. Inputs make root facts, cross-file reference names, model order, and migration filesystem facts explicit. | Shared Python/Rust fixtures: 12 model cases, 8 relay cases, 8 runtime cases, and 21 migration cases. Stable and Rust 1.70 workspace tests (51), all config Python validators, formatting, and diff checks pass. Explicit order is required because the TOML map type sorts keys. | I0k; schema boundary review | Yes · isolated, opt-in; no dispatch |
| **I0m** | Implemented · cross-file merge and adapter provenance | Validate each source before merge with cross-file environment/relay names; preserve flat legacy precedence, whole named-entry replacement, sorted unmapped union, source paths, active path, and `_adapter_base` rules. | Five shared merge fixtures plus a negative shadowed-invalid registry command case pass through Rust and Python. Stable and Rust 1.70 workspace tests (51), Python validators, formatting, and diff checks pass. | I0k, I0l, I0h, I0i, I0j, I0g | Yes · isolated, opt-in; no dispatch |
| **I0n** | Implemented · config signatures and cache | Explicit root/source signatures include path, mtime, byte length, and SHA-256; cache hits preserve `Arc` identity. | Six signature fixtures match Python. Rust tests cover source creation, same-size content edits, path, timestamp, root, and hit identity; Python loader cache checks cover content, environment source, and root changes. Rust 1.70 compile and dependency-tree checks pass. | I0m, I0g | Yes · isolated, opt-in; no dispatch |
| **I0o** | Partial · opt-in config loader; malformed/security, input-boundary, automatic source-order and cross-target compile coverage expanded | Harden the opt-in configuration loader. | Commits `544f3af`, `4a093d4`, `4df8c03`, and `8401b6c` on isolated branch `codex/ozagia-i0o-loader-hardening` add shared malformed/security/runtime cases, reject oversized inputs before signature hashing/cache lookup, expand the shared loader oracle to 14 cases, and add setting names to strict `[security]` type errors. Current uncommitted continuation captures table order directly from source TOML with `toml_edit`; regular and inline forms are checked against shared Python `tomllib` fixtures for environments, services, relays, runtime services and tunnels. An independent review found and the follow-up fixed inline-table rejection; an end-to-end loader assertion now verifies output ordering for all five inline collections. Optional supplied snapshots must match every order-sensitive table exactly. Full Rust workspace tests pass on stable and Rust 1.70; 207 Python config/secrets tests and all config/security/source-order fixture validators pass, as do Ruff, formatting, dependency-tree and diff checks. Release `cargo check` for `ozagia-config-loader` and `cargo check --tests` pass for macOS ARM64 and Windows GNU. A nested-ancestor rename regression keeps two directory handles live through leaf access; Linux tests pass, Windows GNU tests compile and MSVC `cargo check --tests` passes. MSVC test linking is unavailable here (`link.exe` missing), and native Windows runtime remains unverified. Existing loader evidence includes cache identity, injected-fact cache bypass, no-follow scoped reads, exact size boundaries, and path selection. | I0g, I0h, I0i, I0j, I0k, I0l, I0m, I0n | Yes · isolated, opt-in; no production dispatch. TOML parser wording remains implementation-specific; native cross-platform scoped-read behavior, packaging and release rollback remain open. |
| **I0p** | Done · isolated pure contract; no production routing | Implement Python-compatible secret-reference parsing and a masked secret-value type in `ozagia-security`. Provider access, session storage, scanning, redaction registry and production wiring stay downstream. | 41 shared reference fixtures cover all six providers, valid percent decoding for env/pass, whitespace, encoded environment traversal, exact 1,024-character acceptance as an allowed absolute file path and 1,025-character rejection, canonical percent encoding, malformed encoding, stable errors and valid projections. Five shared warning-variant cases match Python's redactor for JSON, URL, shell and base64 forms, including control characters and extended Unicode; Python `SecretValue` is sealed after construction, and both implementations scrub those variants. Session reference formatting masks tokens; explicit `original`, `segments`, `path`, `name` and `canonical` access is documented as sensitive for session refs. The 41-case Python validator passes; `tests/test_secrets.py` passes (93); Rust security crate tests pass (16), with workspace, Rust 1.70, formatting, dependency and diff checks passing. Independent security reviews found and drove fixes for token formatting, warning echo/mutation and accessor documentation. Worktree `codex/ozagia-i0o-loader-hardening` also contains uncommitted I0o and I0r work; Python remains authoritative. Production wiring, package and rollback gates remain open. | I0, I0b, I0j; `core/secrets.py` source and tests | Yes · isolated pure contract |
| **I0q** | Done · isolated pure redactor; no runtime routing | Port `core/secrets.py::Redactor` bounded registration and redaction operations into `ozagia-security`, reusing I0p value-variant semantics. Limit Rust projection API to strings, arrays and string-keyed JSON-like objects; Python retains authority for arbitrary objects, tuples and cyclic graphs. Rust limits accept `usize`; a Python bridge must apply Python `int()` coercion at its boundary. No provider access or runtime wiring. | Nine shared scenarios cover lower-bound clamping, trivial filtering (including U+001C whitespace and pre-trim distinct-character behavior), LRU refresh and non-refresh eviction, 8192/8193-character bounds including Unicode code-point counting, duplicate/overlapping values and variant generation/pattern ordering, key collisions, nested arrays/objects and the depth boundary. `validate_secret_redactor_fixtures.py` matches Python; six Rust crate tests pass. Full Rust workspace tests pass on stable and Rust 1.70; `tests/test_secrets.py` passes (93), as do reference/warning fixture validators, Ruff, formatting, normal dependency audit and diff checks. Redactor debug exposes entry count only; no I/O or ambient state. Independent review found no remaining implementation issue in the reviewed scope. Work remains isolated in `codex/ozagia-i0o-loader-hardening`; Python remains authoritative, with broader provider, packaging and rollback gates open. | I0p; Python `Redactor` source/tests; security redaction boundary review | Yes · isolated pure contract |
| **I0r** | Partial · opt-in in-memory capture and lookup | In isolated worktree `/applications/data/projects/ozmadev/ozagia-i0o-hardening`, `ozagia-security` provides bounded session capture, injected clock, `SystemEntropy` backed by `getrandom` with no fallback, SHA-256 fingerprints, TTL/byte limits, FIFO entry/session eviction, scoped resolve/status/status projection/list/forget/clear/prune, redacted formatting, and a mutex facade matching Python’s serialized access. Shared JSON fixtures are consumed by Rust tests and a Python `SessionSecretStore` validator, covering Unicode byte limits, expiry defaults, positive-infinity TTL capping, NaN/zero rejection, invalid context/label errors and fingerprint parity. Sixteen Rust security crate tests pass on stable and Rust 1.70, including OS entropy use, forced token-collision exhaustion, session LRU refresh, concurrent capture/lookup and poisoned-lock fail-closed behavior. Independent security follow-up confirms TTL/status parity fixes and found no remaining high-risk issue in entropy, scoping, formatting or synchronization. Full Rust workspace, `tests/test_secrets.py` (93), and Python fixture validators pass. `cargo check` passes on stable and Rust 1.70 for macOS ARM64, Windows GNU and Windows MSVC; native entropy execution was exercised on Linux only. Runtime wiring is absent. Runtime dependencies are `getrandom` and `sha2` plus their transitives. | Remaining: native runtime qualification on supported non-Linux targets. Python remains authoritative; model-initiated requests, scanning, providers, daemon/runtime wiring, persistence, packaging and rollback remain out of scope/open. | I0p, I0q; `SessionSecretStore` capture/lookup source and focused tests; entropy and secret-lifetime boundary review | Yes · isolated pure contract, no production routing |
| **I0s** | Partial · metadata-only model-initiated secret request lifecycle | In isolated worktree `/applications/data/projects/ozmadev/ozagia-i0o-hardening`, `ozagia-security` provides bounded metadata-only request creation/deduplication, listing/status, decline, expiry, cleanup and trusted local fulfillment into I0r capture. All public request/dedup/list/status/decline operations require the capture store; fulfilled requests expire and clear their reference when capture is forgotten, evicted or cleared. Request state never stores the supplied value and has no effects. | Focused tests cover stale-reference invalidation on list, status, duplicate reuse, retry and the concurrent facade. An independent security review verified the capture-aware API and found/fixed a missing `req_` prefix validation mismatch. The request, capture, reference and redactor Python fixture validators pass; `tests/test_secrets.py` passes (93). Full Rust workspace tests pass offline on stable and Rust 1.70 (27 `ozagia-security` tests); all config Python validators pass; formatting and diff checks pass. | I0p, I0q, I0r; `SessionSecretStore` request methods and lifecycle tests (`tests/test_secrets.py`) | Yes · isolated pure contract; Python remains authoritative; no runtime routing |
| **I0t** | Partial · read-only persistent access-registry projection | In isolated worktree `/applications/data/projects/ozmadev/ozagia-i0o-hardening`, `ozagia-security::access_registry` reads `access/registry.json` under the caller-supplied state root through I0b bounded no-follow reads. It validates principal fields/roles and projects typed `Grants`; there are no write, lock, audit or runtime APIs. Missing registry denies by default; omitted principals remains distinguishable from an omitted registry. Debug output redacts principal data and revision values. | Eleven shared Python/Rust fixtures cover missing/valid registries, extension fields, roles/system access and malformed schema/rows/fields. Rust tests cover 1 MiB+1 rejection, symlinked parent refusal, missing versus omitted principal collection and debug redaction. Independent security review found no actionable path or grant issue; follow-up checks confirmed null-container failure and redaction fixes. Python access fixtures pass; `tests/test_console_oidc.py` and `tests/test_gate_policy_runs.py` pass (128). Full workspace tests pass on stable and Rust 1.70; `ozagia-security` has 32 tests. Windows GNU/MSVC and macOS ARM64 test compilation, formatting and diff checks pass; all config/security Python fixture validators pass. Native Windows/macOS execution, package/rollback and production routing remain open. | I0b, I0c, I0j; `core/access.py` read/validation and `tests/test_console_oidc.py` | Yes · opt-in read-only contract; G2 and production routing unchanged |
| **I0u** | Partial · opt-in Rust access-registry mutations; no runtime routing | The isolated worktree `/applications/data/projects/ozmadev/ozagia-i0o-hardening` adds `ozagia-security::access_registry` grant, revoke and system-access mutations with revisioned before/after history and bounded JSON writes. Unix uses pinned no-follow directory traversal, owner-only files, a stable exclusive lock, descriptor-relative atomic replacement and file/directory sync; post-replacement sync failure is `CommitUncertain`. Threat tests reject shared-writable ancestry and symlinked access/lock paths. Windows storage is implemented using pinned handle-relative operations, reparse rejection, owner-only DACLs, bounded reads, a stable `LockFileEx` lock and replacement; GNU/MSVC test targets compile. A Wine 9 x64 smoke executed 33 Windows-target tests: 28 passed and five registry filesystem tests failed with `PermissionDenied`; Wine reported missing 32-bit components. This emulator result is diagnostic only and does not qualify native Windows behavior. The full stable and Rust 1.70 workspace suites pass with injected post-replacement directory-sync and Rust-output compatibility cases; `ozagia-security` passes 42 tests on both toolchains. The mutation validator passes 10 shared cases plus a disposable rollback replay: Rust output exactly matches `rust/fixtures/access-registry-mutations/rust-python-rollback.v1.json` (SHA-256 `6849c37211a2b9eafe0b8377d0999d9292b7ae9515228d01506e66ddc807a49b`), then legacy Python reads it, grants/revokes, and replays revision 3. The separate access validator passes 11 fixtures; the focused Python security/auth regression set passes 221 tests; formatter and diff checks pass. The worktree remains uncommitted and Python remains authoritative. | Native Windows ACL/reparse/lock/replacement and commit-ambiguity behavior are unverified; directory-entry power-loss durability is unqualified. A disposable Python continuation/replay rollback rehearsal now passes; caller-route rollback drill (required before any route switch) and production caller parity remain open. `ozagia-security` gives its internal path dependencies explicit 0.1.0 version requirements. Source-checkout `cargo package --offline --locked` cannot resolve unpublished `ozagia-fs`; in a disk-backed scratch workspace with local path patches, stable `cargo package --offline` verified the crate and the unpacked library passed `cargo check`. Archive SHA-256: `b94402f2fa2bf6dfafc16b958f845c46174bd4ab2dc925c2223061ccefba7bab`. Rust 1.70 package verification fails because the unlocked package resolver selects `serde 1.0.230` (MSRV 1.71), although the workspace locked suite passes on Rust 1.70. Package resolution/MSRV policy, package-as-workspace-app and release checks remain open; nothing was published. Keep opt-in and unrouted; G2 and existing approval gates remain unchanged. | I0t, I0b; `core/access.py::_mutate`, `_locked`, `_write`, `grant`, `revoke`, `set_system` | Yes · isolated opt-in only; no production routing or authority transfer |
| **I4** | Backlog | Implement one existing journal-backed operation in Rust via shared API. | Same preview API for model/direct UI; target, before/after, effects, blockers, time/revision parity; authority, idempotency, receipt, partial failure and reconciliation. | G2, I2, D6 | No |
| **I5** | Backlog | Integrate explicit modes, explained Auto and project adaptation in Rust UI. | Native focus traversal, explained scope, conflict confirmation, no auto-execution, principal isolation, stub tests. | G3, D2, D3, D4, D7, O2 | No |
| **I6** | Backlog | Port TUI, CLI, runs, goals/decisions, research, system, settings, APIs, agent services and integrations in dependency order. | Route/role/data parity, accessibility, responsive, reconnect, data migration and operation reconciliation per subsystem. | G3; I4 for writes; I5 for adaptive UI; O3 for web services | No |
| **G4** | Gate · waiting | Canary, paired-version rollback and cutover decision. | Platform package, active run, pending/stale decision, unknown commit, account/route switch, renderer crash, rollback drill. | G3, I4, I5, I6; O4 for Ozma-host cutover | No |
| **I7** | Backlog | Retire Svelte/Vite only after target adoption and rollback window. | Clean install needs neither Rust nor Node at runtime; prior version deployable; bundle, CI, docs, fixtures and hashes updated together. | G4 | No |
| **V1** | Ready · checklist | Human validation with unfamiliar operators. | Blind tasks starting in each mode; measure wrong scope, unresolved Auto switch and recovery failures. No wrong dispatch/approval. | D1; final acceptance also depends on I5 | No |
| **C1** | Blocked · writer gap confirmed | Import node/status/receipts into the project’s canonical goal/task DAG. | Ozagia currently writes repo-local goals to `.ozagia/goals/goals.json` through `core/goals.py` (locked atomic replacement) and task-run events to `.ozagia/tasks/<run-id>/events.jsonl` through `core/tasks.py`; `docs/task_profile.md` describes read-only report adapters. These stores do not implement the shared project `TaskAddress` journal. `rust/noncore/project-task-journal` is an opt-in Rust contract with no application integration. A canonical project writer/access path, plan ID and dependency mapping remain unidentified. | G0 | No · missing integration |
| **A1** | Done · isolated audit procedure | Document reproducible interface, module and writer inventory process. | `docs/ui/inventory-audit.md` integrated; local links pass; completeness boundary explicit. | G0 | Yes, docs only |
| **O1** | Contract baseline verified; route residuals inventoried | Map SDK service, task and web bindings to Rust contracts. | Pinned SDK checkout verified; parent conformance probe 3 passed in 3.16s; SDK residual file enumerates 53 pairs. Full semantics and integrations remain open. | D1 | Yes, audit |
| **O2** | Partial · shared reducer, Widget IR, CLI event-binding and interface-intent DOM pilots | Shared Rust reducer and Ozma Widget IR presentations; compare Leptos, Ratatui and CLI. | `ozagia-interaction` exposes canonical modes, explained summaries and a redacted deterministic snapshot. Twenty-four interaction tests cover reducer and CLI behavior, including snapshot order/redaction/effect-free reads, Auto/conflict explanations, principal isolation, pending review scope, revalidation/stale replies, SDK local-slot projection, full CLI explanation, control escaping and terminal safety. `ozagia-widget-ir` adds four typed read-only widgets with stable accessible IDs/labels, source ordering, full selected/effective scope/target/action/rationale/ambiguity, and omission of principal/session/internal IDs; four tests prove ordered projection, no mutation/effects, shared event traces, ID-free review indexes and host-only submit intent. CLI, Ratatui and Leptos SSR presenters render full explanations with control escaping and redaction. Ratatui has ten TestBackend/key-binding tests at 34×20/52×24/80×30, including full explanation visibility and focus-safe BackTab cycling with no effects; the status-footer follow-up adds aggregate pending/review/outcome state counts, keeps them visible at 34×20 and at the 34×13 minimum, and redacts identifiers/messages. The Ratatui crate has ten renderer/input tests plus a non-TTY entrypoint test, all passing on stable and Rust 1.70; formatter, diff and disposable 34×13/80×24 PTY checks pass. Leptos has three SSR tests. Stable and Rust 1.70 root workspace/Ratatui suites pass; the isolated TUI loop and PTY cleanup checks pass; Leptos passes stable (Rust 1.89); dependency checks pass. Remaining: production browser/runtime binding and host invalidation, full TUI keyboard/editor/service journeys, broader cross-renderer semantic/effect parity, piped-JSON, packaging and rollback. No production dispatch. Isolated Ratatui status/TUI slice: `/home/matt/.codex/worktrees/ozagia-o2-ratatui`, latest commit `28f037ebcfafd045d76d8c7eea2f1c8cc3cfdbf6`. An isolated CLI binding pilot at `/applications/data/projects/ozmadev/ozagia-o2-cli-binding`, commit `f7e63aa839182d5519f0f7d306aecbca482d8383`, adds typed actions for canonical mode keys, draft, per-mode selection, visible review indexes and submit intent, routed through `ozagia-widget-ir::reduce_renderer_event`. Three tests prove direct-renderer state/effect parity, fail-closed mode parsing and that private review IDs do not escape. Stable and Rust 1.70 full workspace suites each pass (82 tests), with formatting and diff checks passing. An isolated interface-intent candidate on `/applications/data/projects/ozmadev/ozagia-o2-dom-intent`, commit `d131481aa51e826c0fd10ecf808eb32b0fcbdba4`, mounts a Svelte review component in jsdom and a dedicated Firefox test page. Its machine trace SHA-256 is `8c4b692a2a3c419a31c7bff07f5ab70983afa26027833f10d2c5da2ca23fe429`; four focused tests cover opaque instance/scope/generation IDs, reorder, stale events, revocation/value hiding, explicit confirmation, separate lost-ack versus no-effect reconciliation, retained operation identity and one effect. `npm run check` has zero warnings; all 309 web tests pass, and four isolated Firefox 1509 headless Playwright cases pass on Node 20.5.1, including permission, focus, property, DOM and reconnect invalidation. It is not imported by a production route and uses a fake owner. Real Python owner integration and host event producers, cross-runtime T2/T3 traces, independent review, A4, packaging and rollback remain open. The CLI binding remains a library pilot; separate CLI and Ratatui executables are local read-only pilots, with no project IO or production dispatch. | I1, I2, I3, D2, D3, D4 | Yes · bounded Rust pilot only |
| **O3** | Partial · isolated read-only route contracts | Extend the isolated Axum surface one route at a time, with trusted auth and per-route source behind injected interfaces. Current surface includes `GET/HEAD /api/status`, `/api/apertures`, and `/api/resources`. | Latest isolated checkpoint `/applications/data/projects/ozmadev/ozagia-o3-status@9f0ddca0c87f37262c531a9f174f24798fa7a93f`. Adds `/api/resources` through `ResourceSource` and `OptionalReadSources`, so the host can mount it alongside apertures under the same auth middleware. Tests cover empty-query behavior, typed auth ordering, GET/HEAD representation, method refusal, source failure and no source calls on denied/invalid paths. Offline standalone suite passes 12 tests on Rust 1.100.1; formatter and diff checks pass. The Python handler delegates to `core_resources.status(root)`; Rust does not implement host probes, policy loading or resource history. GE12: payloads are delivered observations, not evidence of recipient outcomes or contribution; relative migration cost remains unmeasured. Python remains production authority and comparator. | G3, O1; D1 `_ROUTES` inventory and `core_resources.status`. G2/I4 remain required for any write. | Yes · isolated pilot; no production routing |
| **O3-auth-residual** | Open · contract dependency identified | O3 per-project auth residual (2026-12-18): Python `GET /api/projects` returns caller-visible projects and checks viewer role for `project_id`; the isolated Axum auth result admits system token/system OIDC and rejects non-system OIDC before per-route sources run. A system-only Rust copy would not preserve the Python visibility contract. | Port requires a host-authenticated caller identity plus project-scoped viewer authorization in an injected boundary, with tests proving denied principals never call the project source. No route was added. | G3, D1 route/role inventory, trusted caller/role contract | No route exposure until permission contract is reviewed |
| **O3-view-route** | Partial · opt-in read-only route and source composition | O3 graph view route (2026-12-18): Isolated `codex/o3-view-route@7f13bf02303e76ccdc61d389af8a3a39e35bacc7` adds `/api/view` with typed query input, GET/HEAD, typed source failures and route-level auth. Signed-in non-system OIDC and host-confirmed `PublicReadOnly` may access this route; anonymous/signed-out callers are denied; existing status/aperture/resource routes remain system-only. `ReportViewSource` composes bounded `ozagia-fs::read_bytes` with `ozagia-report::build_view`, using caller-supplied project/state roots, graph-relative path, byte limit and aperture catalog. Nineteen in-process tests cover auth/source ordering, query semantics, a shared Python/Rust view fixture, missing/oversized/malformed/non-object graph inputs, symlink refusal and source error mapping. Stable offline locked suite passes 19/19; formatting and diff checks pass. | Host must implement state-root discovery, credential verification, complete Python payload parity, runtime mounting, platform/package and rollback gates. No production route is mounted. | D1 `/api/view`, R4/R8, G3; project routes separately require project-role contract | Yes · opt-in isolated pilot only |
**O3 aperture catalog follow-up (2026-12-18):** isolated checkpoint
`codex/o3-aperture-catalog@f796aa00acd2c3110d56602686ed820a0a05c7a4` adds a
checked-in built-in catalog and pure Rust
`resolve_apertures`, which validates TOML overrides, merges tables recursively,
replaces lists/scalars, and applies filename ordering deterministically. The
catalog fixture SHA-256 is
`f097bdf1f181360ef32bf7b1661950ccc8359c5446e73546a9629e708a82867b`; resolver
source SHA-256 is
`7a9b216656ea2f20b1482e9eea323cccbcb433b6b9f26bbba24328c641b3971c`. Python
parity passes all 29 aperture validation cases and all five built-ins; Rust
report tests pass 8/8 on stable and Rust 1.70, formatting passes, and stable
offline package verification passes. The workspace lock keeps the report
crate's Rust 1.70 tests passing; standalone archive resolution with Cargo 1.70
remains unverified. The initial archive check exposed incompatible transitive
Serde/Ryu selections; direct pins that fixed packaging conflicted with Axum's
serde-core graph, so the service and pure report dependency constraints were
aligned without a forced Serde pin.

**O3 bounded aperture source follow-up (2026-12-18):** isolated commit
`codex/o3-aperture-catalog@d9d8f056f2b61f0912ac904a6360528497c8e768`
adds `ozagia-fs::read_directory_names`, which opens each directory component
with no-follow semantics, sorts names and enforces an entry cap; Unix tests
cover symlink refusal, root escape and bounds. `FilesystemApertureSource`
composes it with bounded reads (512 entries, 128 TOML files, 64 KiB each, 4
MiB total), strict UTF-8 and `resolve_apertures`; missing directories return
the built-in catalog, while unsafe or malformed inputs fail closed. The route
suite passes 20/20 on stable; filesystem (3) and report (8) tests pass on stable
and Rust 1.70. Python parity passes all 29 validation cases and five built-ins;
format checks and stable offline report package verification pass. The
optional service remains Rust 1.89; no runtime route is mounted. Host selection
of the process state-dir override, credential verification, full payload parity, platform
qualification, runtime mounting and rollback remain open. This read-only view
does not assess recipient outcome, contribution or alternative cost; those
remain separate GE12 evidence dimensions.
**O3 view projection parity follow-up (2026-12-18):** isolated commit
`codex/o3-aperture-catalog@95bb84c54e821c339c9dacf6a19bdb396d9b532e`
expands the shared Python oracle corpus from 5 to 25 complete projection
cases. It exercises all five built-in apertures against both dev-memory and
research bundles, plus empty output, metadata/provenance, scope, node/edge
caps, degree/ID truncation, duplicate/dangling edges, collapse rules and
invalid inputs. Fixture SHA-256:
`356595cfde6d80db666dca4bb6936bfbbef1d7ae51a37e1650445cc714ff01e4`.
Python differential validation passes all 25; the Rust report suite passes
8/8 on stable and Rust 1.70. This proves the pure projection cases in the
fixture, not full Python console payload parity or runtime integration; those
gates remain open.
**O3 state-root contract follow-up (2026-12-18):** isolated commit
`codex/o3-aperture-catalog@cda50689966c042d374e18a492feba0b1380034c`
adds `ReportViewSource::for_project_root`, which calls the existing
`ozagia-config::state_dir` using an explicitly supplied state override value.
It does not inspect process environment; the trusted host must supply the
selected override. Tests cover default `.ozagia`, a relative override and an
absolute external state directory. The route suite passes 21/21; the existing
config source validator passes 8 state-path and 11 ordinary-source fixtures,
and `ozagia-config` passes 26 tests. Rust 1.89 remains required for the Axum
service. This wires path derivation only; authenticated host selection and
runtime integration remain open.
**O3 filesystem route composition follow-up (2026-12-18):** isolated commit
`codex/o3-aperture-catalog@025c6d2354c44ca05ea5b90a0110bc961e918bbf`
adds `router_with_filesystem_view`, which shares one file-backed aperture
source between `/api/apertures` and `/api/view`. The end-to-end in-process
request test loads an override and graph from a disposable project and compares
the complete `/api/view` response with the shared Python fixture, substituting
only the expected absolute source path. It also confirms the listed catalog
contains that same override. The 22-case locked route suite passes on stable.
`/api/view` remains opt-in and unmounted;
credential verification, host root selection, full Python console payload
parity, production packaging/platform qualification and rollback remain open. The read
projection makes no GE12 recipient outcome, contribution or alternative-cost
claim.
**O3 local archive qualification follow-up (2026-12-18):** isolated commit
`codex/o3-aperture-catalog@c7103c5821023f5e20976dd3aba5ce802444aa86` fixes the
archive test boundary by copying the single route oracle case into the API
crate, instead of using a source-tree-relative report fixture. The offline
`cargo package --locked --allow-dirty` archive verifies with command-scoped
local patches for the unpublished config, filesystem and report crates; the
unpacked archive then passes all 22 HTTP/source tests with those same patches.
Archive SHA-256 is
`0b43f067083e8650de58cb233347dca57deeaadaedfabe10d71b6fddddf4f585`; the
packaged route fixture SHA-256 is
`25182bcfe3d6921d13a025cf1123fa75e013c9e3cea739645a560c37b1845db9`. This is
local archive evidence only; no dependency was published, and registry-ready
packaging, runtime mounting and rollback remain open.
| **O4** | Backlog | Ozma and OzmaOS host integration and paired rollback. | Desktop, standalone, WASM and optional host evidence; scoped tools only, no ambient grants. | O2, O3, I6 | No |

R1/R2 and inventory subagent returned advisory findings. User explicitly authorised isolated Rust-first pilots I1–I3; all three returned. Workers did not edit primary source paths by design. They do not change journal state or remove Python compatibility.

## Ozma SDK integration

**Pinned source:** `/applications/data/projects/ozmadev/ozma-sdk-application-ir` at `f0126b9469547e53af94a0a4a62b209da45ff3f0`, clean at inspection. Reviewed `web-service.md`, `application-interaction.md`, `webmcp.md` and [O1–O4](ozma-integration.md). Independently ran the SDK console provider probe: 3 passed in 3.16 seconds. Static residual inventory: 16 method/path pairs bound and 53 unbound/inventory-only. No live Ozma/OzmaOS host was tested.

`application-interaction.md` makes the key portability contract clear: app defines tasks, interaction is a local typed transition, hints are optional/non-authoritative, and tasks must not run implicitly on selection/view/draft change. Local drafts, mode switching, navigation, and terminal/browser presentation belong to the shared Rust reducer. The web service contract keeps Ozagia as domain/grant/journal owner, uses validated task bindings, host auth/CSRF/origin, operation effects/reconciliation and independent snapshot SSE. WebMCP is optional browser-local presentation, not general MCP, and must preserve pinned task rights and approval. Existing `repository-context/draft-1`, graph-only inference v1, MCP, and agent socket remain separate transports/contracts.

O1–O4 are added as integration edges, not additional release authority: inventory/O1 → reducer/UI O2 and Axum/API O3; O2+O3 → host/deployment O4. O2 joins shared modes/widgets with Leptos, Ratatui and CLI while preserving standalone behavior. O3 needs per-method parity and stream revocation/recovery. O4 is required only for Ozma-host cutover. SDK `confirmation` and hints never grant rights; G2 remains required before writes. See [SDK-specific plan](ozma-integration.md).

**Interface-intent handoff (2026-12-17).** SDK commit `3b832d0` adds
[T2/T3 delivery work](../../../ozma-sdk-coherence/docs/interface-intent-plan.md)
and the [draft interface-intent profile](../../../ozma-sdk-coherence/spec/prose/profiles/interface-intent.md).
T2 (live Svelte/DOM bridge) depends on SDK T0/I1; T3 (round-trip through
Ozma to another target and back) depends on T1/T2/I3. Their evidence feeds SDK
gate A4, which remains open along with all prerequisites. Ozagia’s bounded
non-production slice starts with a read-only pending-operation review and
explicit confirmation flow, as specified in [O2 integration](ozma-integration.md):
stable IDs scoped to instance, authority scope and binding generation;
revision-checked atomic patches; revocation and stale-event invalidation;
focus, property, DOM and reconnect invalidation; reconciliation after lost
replies; and exactly one owner effect. The original Ozagia runtime remains
the state, authorization, journal and effect owner. Implement only after SDK
T0/I1 and the O2 reducer/event mapping prerequisites are accepted; capture the
shared trace and exactly-one-effect owner receipt for A4 review. The isolated
jsdom/Firefox candidate and normalized fixture are recorded in O2; they use a fake
owner and do not qualify a browser-host bridge or satisfy A4. No production
dispatch, release, merge or pin change is recorded. O2 browser bindings, O3
and O4 remain distinct gates, and existing approval gates are unchanged.

**O3 bounded scope (2026-12-17).** The isolated pilot now includes read-only
`GET/HEAD /api/apertures`, using an injected catalog source. The D1 inventory
records it as a system-scoped `_ROUTES` entry; its query allow-list is empty
(apart from the host-consumed token), and the Python handler delegates to
`core_apertures.available_apertures(root)`. Its pure field normalizer is now
ported under R3, but file discovery and definitions remain Python-owned. The Rust slice covers trusted auth
ordering, empty-query refusal, GET/HEAD representation, wrong-method refusal,
source-failure handling and zero source calls on denied/invalid paths. R3 now
matches pure aperture definition validation; file parsing, built-in discovery
and repository-source parity remain open. No graph writes,
SSE, production routing, release, or change to G2/G3/G4 is authorized.

The third O3 slice adds read-only `GET/HEAD /api/resources`. Its D1 inventory
contract is a system-scoped `_ROUTES` entry with no query parameters; the Python
handler delegates to `core_resources.status(root)`. Host probes, policy loading
and resource history stay behind an injected source. Tests cover the shared
trusted-auth and method boundary, empty-query refusal, GET/HEAD representation,
source failure and zero calls on denied/invalid requests. This is transport
evidence only, not a port of resource monitoring or a claim of GE12 recipient
outcome/contribution. No mutation, SSE, production routing, release, or change
to G2/G3/G4 is authorized.

**R3 checkpoint (2026-12-17).** Commit `ozagia-o3-status@193c7498d320176a3684f7b7166d49de9457ac11` adds a pure Rust `ozagia-report` aperture definition validator matching `core/apertures.py::validate_aperture`. A shared machine-readable corpus (SHA-256 `06261a109adcfeea96df70d69f352d05b3b70bd3bf0944f31561040abf389b7b`) covers 29 normalized outputs and exact failures; the Python source validator and Rust fixture test pass. The full workspace passes 86 tests across 25 targets on stable and Rust 1.70. Cargo package verification and tests from the unpacked package pass on both toolchains. No runtime dispatch changed; Python remains authoritative. File loading, built-ins, repository overrides and graph projection remain open, and full reports still depend on accepted graph/read APIs.

**R4 bounded scope (2026-12-17).** Port the deterministic in-memory projection from `core/view.py::build_view`, taking an explicit graph JSON object and validated aperture definition. Include output normalization, unresolved-type retention, scope/depth selection, node/edge caps, omission counts and warning text, grouping/color legend, snapshots and provenance. Keep `read_graph`, aperture name lookup, built-in/repository definitions, CLI/HTML rendering and HTTP route wiring out of this slice. Compare the full output and errors to Python using a shared fixture; Python remains runtime authority.

**R5 bounded scope (2026-12-17).** Port `core/view.py::node_dates` as a pure helper over projected node data for timeline layouts. Preserve Python field order (`date`, `day`, `created_at`, `updated_at`, `at`, `timestamp`, `head_date`), first-match behavior, ten-codepoint structural date slicing, eight-digit formatting using Python Unicode `str.isdigit`, and omission of nodes without plausible values. It performs no freshness or chronology assessment and does not add route wiring. Compare exact maps and input immutability with a shared Python fixture; Python remains runtime authority.

**R6 bounded scope (2026-12-17).** Port `core/view.py::render_json` for already-built JSON view values. Recursively sort object keys, preserve array order and Unicode text, use Python-compatible two-space pretty formatting and float spelling, append one newline, and reject out-of-range floats as Python `allow_nan=False` does. Compare exact UTF-8 bytes and refusal against Python; do not add file output or route wiring. Python remains runtime authority.

## Topological execution order

Integration edges: D1 → O1 (per slice); G3 + O1 → O2/O3; O2 joins I5,
O3 joins I6, and O4 is required for G4 Ozma-host cutover. No SDK fixture
authorizes I4 writes. Keep the independent journal gate C1 explicit.

**A · edit-wire contracts partial (2026-12-17).** In isolated worktree
`/home/matt/.codex/worktrees/ozagia-a-edit-contracts`, commit `77d62c0`
(carried onto O2 branch as `dfcc59e`), added strict version 1 edit requests
and responses, operation/result validation, and shared JSON fixtures. Rust
tests validate both the unavailable Rust `from_python` response and its
successful Python tokenization fixture; the Python validator checks exact
lossless output and expected `LosslessError` failures. Stable and Rust 1.70
tests pass (5 each), as do Python fixture validation, Ruff, formatting,
`cargo tree -e normal` (serde and serde_json only), and `git diff --check`.
Independent review findings were resolved and the follow-up found no blocker.
This closes only edit-wire shapes; daemon framing, cancellation, capability
negotiation and a production bridge remain open. No runtime dispatch changed.

**A · daemon wire contract partial (2026-12-17).** Commit `4ab82c2` adds a
standalone v1 codec for newline-delimited JSON frames, the 16 MiB byte cap,
blank frames, object envelopes, opaque fields and client reply-ID behavior.
Commit `b35a337` also enforces the cap for encoded frames with exact/+1 tests.
Commit `434d348` adds the strict pre-dispatch `tool`/`after` deadline
predicate, matching the Python server under fixed-clock fixtures for booleans,
missing/wrong values, wrong operations, and integer/float past/equal/future
deadlines. Python fixtures, stable and Rust 1.70 tests (7 each), formatting,
dependency tree and diff checks pass. Independent review found no remaining
daemon codec blocker. `serde_json` parse diagnostic text can differ from
CPython. Socket lifecycle, multi-frame handling, dispatch, deadline execution
and cancellation, response-size fallback, authentication and runtime routing
remain outside the codec.

**O2 · framework-neutral Widget IR partial (2026-12-17).** Commit `349f04d`
(integrated as `2d87c42`) adds a read-only projection from the shared
interaction snapshot into four typed widgets. Commit `6fc6e71` preserves the
full selected/effective mode, scope and target, action, rationale, and
ambiguity explanation. Stable accessible IDs/labels and source ordering are
preserved; principal/session and internal request/review/outcome identifiers,
revisions and free-form outcome messages are omitted. Two tests cover ordered
projection, complete explanation, redaction and effect-free conversion.
Independent review found and prompted closure of the explanation omission;
the combined stable/Rust 1.70 workspace tests pass. This is presentation data
only; event handling, renderer parity, CLI/PTY/piped-JSON behavior, packaging
and rollback remain open. A framework-neutral event mapping was added in the
separate O2 event slice below; concrete presenter bindings remain open.

**O2 · framework-neutral renderer event mapping partial (2026-12-17).** Commit
`5c17c00` (integrated as `67a2409`) maps mode, draft, selection, review
revalidation and explicit submit intent into a shared typed event surface.
Only the host can turn submit intent into a resolved/authorized reducer event;
renderer navigation and edits emit no submit effects. Review mappings expose
an index, not an internal ID; reduction checks the index against a fresh
snapshot and fails closed on stale/reordered state. Tests compare web/terminal/
CLI semantic traces and effects, assert no dispatch from renderer events, and
check redaction. Independent review found no actionable defects; combined
stable/Rust 1.70 workspace tests, formatting, dependency tree and diff checks
pass. Framework presenters do not yet bind this adapter, and real PTY,
piped-JSON and cross-renderer parity checks remain open.

**O2 · CLI full explanation partial (2026-12-17).** Commit `3a6ed0b` updates
the existing deterministic CLI presenter to render the complete selected and
effective mode, scope, target, action, rationale, ambiguity and confirmation
requirement. User-visible text escapes terminal controls; principal, session,
request, review, revision and outcome identifiers/messages remain omitted.
Focused tests cover full explanation, hostile controls, redaction and
determinism. Independent review found no issues; stable and Rust 1.70 workspace
tests, formatting, dependency-tree and diff checks pass. This is still a
read-only presenter, not a CLI entrypoint or production dispatch path.

**O2 · Ratatui and Leptos full explanation partial (2026-12-17).** Ratatui
commit `e41ed40` (integrated as `af41f38`) consumes Widget IR and renders the
full selected/effective scope, target, action, rationale, ambiguity and
confirmation state. It escapes terminal controls and omits internal IDs; five
TestBackend tests pass on stable and Rust 1.70. Leptos SSR commit `26ff906`
(integrated as `129b790`) renders the same fields as escaped text; three SSR
tests pass, including hostile summary/draft text and internal-ID redaction.
Both slices passed independent review and dependency/format checks. Follow-up
commit `7db00b9` keeps the full summary visible at 34×20, 52×24 and 80×30
TestBackend sizes and asserts every mode and explanation field. Follow-up
commit `2c9b796` moves pending, review-state and outcome-state counts to a
wrapped, dynamically sized, read-only footer; the 34×20 test confirms the
counts remain visible and private details stay redacted. The presenters remain
read-only; neither adds browser hydration, terminal input-loop
integration or dispatch. Framework event bindings and cross-presentation
semantic/effect parity remain open.

**O2 · Ratatui reverse-Tab binding partial (2026-12-17).** Commit `66f88ce`
(integrated as `8c82025`) binds Crossterm BackTab/Shift+Tab to the shared mode
event only while dashboard focus owns traversal. Nested editor, picker, form,
modal, approval and question focus retain their keys; paste, release, and
modified/unrelated keys are ignored. Stale mode snapshots fail closed. Ten
TestBackend/input tests pass on stable and Rust 1.70; independent review found
no actionable issue. This adapter does not add an event loop or task dispatch;
actual PTY behavior and browser/CLI bindings remain open.

**O2 · shared interaction reducer partial (2026-12-17).** In isolated worktree
`/home/matt/.codex/worktrees/ozagia-o2-reducer`, branch
`codex/ozagia-o2-reducer`, added the std-only `ozagia-interaction` crate. It
owns four modes, draft and per-mode selection, principal-bound requests,
session-bound outcomes, scope-captured pending requests, typed outcomes, and
explicit submit effects. `Mode` provides canonical `setup`, `project`,
`agentic`, and `auto` keys, full/compact labels, and cycle order; `ModeSummary`
projects Auto's effective mode, scope, action, rationale, and ambiguity for
any renderer. A deterministic read-only `InteractionSnapshot` gives renderers
mode choices, selected mode, summary, draft, selections, pending requests,
reviews, and outcomes without exposing principal/session identity. Principal
identity is private and set only through a trusted host API; renderer events
cannot submit outcomes, which use a separate
trusted-adapter API. Navigation and widget hints cannot emit effects;
unresolved scope is rejected. Unauthenticated edits are discarded;
principal changes clear drafts, selections, pending requests and outcomes; late
responses from older sessions are ignored even after request-ID reuse. Session
generation exhaustion fails closed. Authenticated disconnected drafts stay
local. Pending reviews retain the request scope/revision and require explicit
revalidation after leaving the mode or changing its selection. A monotonic
scope generation also requires revalidation when a mode or selection changes
away and back while its original submit is still pending.
Validation attempts have monotonic IDs so older replies cannot complete a newer
check. Stable and Rust 1.70 `cargo test --workspace` each pass (67 tests). Auto follows the
documented precedence and an ambiguous or unauthorized higher-priority target
stops before fallback; the result includes its action and rationale. `cargo fmt
--all -- --check` and the crate's normal dependency tree pass. This does not resolve
renderer integration, and does not integrate task bindings, production
authorization, packaging, or rollback. Commits `f7b1a65`, `251fc4a`,
`1bf4615`, `73ba4b6`, `0db9abe`, `83be942`, and `a4160f8` contain the isolated
pilot. Production dispatch remains unchanged; G2 and G4 remain waiting.

**O2 · pinned SDK binding review.** At SDK commit
`f0126b9469547e53af94a0a4a62b209da45ff3f0`, the Ozagia fixture provides local
slots only for mode, draft, selected project, and selected run. Widget IR can
present text/accessibility labels and named `ActionRef` keys, but does not define
effective mode, scope, target, rationale, ambiguity, pending review, or typed
outcomes. `ModeSummary` remains a local projection; mapping an action key to a
task still requires a reviewed app task catalog and argument binding. Hints and
Widget IR permissions remain descriptive. No SDK tasks or renderer adapter
were changed by this pilot.

**O2 · SDK local-state adapter (2026-12-17).** Commit `f3d107c` adds an
opt-in, dependency-free typed projection to the SDK fixture's four local slots
(`mode`, `draft`, `selectedProject`, `selectedRun`). It validates slot
presence, local ownership, declared types, duplicates, and unexpected slots
before mapping. A fixture fingerprint plus per-slot checks pins the copied
fixture from the SDK checkout at the revision above. Tests cover missing,
service-owned, mistyped, duplicate, and unexpected slots. It exports no
principal or session state and does not interpret hints, bind tasks, or
dispatch work. Stable and Rust 1.70 workspace suites pass (69 each), as do
`cargo fmt` and `git diff --check`. Independent follow-up review confirmed
the declaration and fixture checks. Selected project/run strings remain
untrusted selectors, not authorized resources; downstream handlers must
validate access. O2 remains partial; renderer, parity, packaging, rollback,
and G2/G4 gates are open.

**O2 · CLI presenter partial (2026-12-17).** In isolated worktree
`/home/matt/.codex/worktrees/ozagia-o2-cli`, commit `495b439` added a
dependency-free, read-only deterministic text presenter over
`InteractionSnapshot`; integrated on the O2 branch as `3421412`. It shows
mode choices/explanation, draft, request/review status, and outcome status,
while omitting IDs, targets, action names and free-form messages. Draft
controls are escaped, mode names derive from the closed enum, and unit tests
cover status rendering, redaction and terminal injection resistance. Stable
and Rust 1.70 workspace suites pass (73 each), formatting, normal dependency
tree and diff checks pass. Independent follow-up review confirmed closed-mode
labels, the forged-label regression and terminal-control escaping. This is
not a CLI command entry point and has no PTY/piped-JSON evidence; it does not
dispatch tasks. O2 remains partial.

**O2 · CLI executable partial (2026-12-17).** Isolated worktree
`/applications/data/projects/ozmadev/ozagia-o2-cli-entrypoint`, commit
`1b3dbfd09737647209f591cc5d7b1b56456c1fa9`, adds the
`ozagia-cli` binary to the root Rust workspace. It accepts only canonical
`--mode` selection and prints the shared read-only CLI snapshot. Integration
tests cover selected-mode projection, invalid mode rejection and refusal of
unrecognized task/dispatch commands. Stable and Rust 1.70 workspace suites
pass (85 tests each); the binary adds no dependencies. It does not persist
state, access a project, establish a principal, edit drafts, or dispatch work.
The draft option was removed after verifying the reducer requires a trusted
principal before changing draft state. PTY/piped-JSON and service-backed
resolution remain open. No production authority changes.

**O2 · Ratatui and Leptos presenters partial (2026-12-17).** Independent
worktrees were used: Ratatui commits `c2de0ca` and `000ad0d`; Leptos commits
`f785346` and `ae37bc5`. Both are standalone crates outside the root
workspace and consume only `InteractionSnapshot`. Ratatui 0.24.0 renders a
read-only terminal view; four TestBackend tests cover redaction with a
populated ambiguous summary, forged mode metadata, control escaping, and
34/52/80-column viewports. Stable and Rust 1.70 tests pass. Leptos 0.4.10
renders accessible static HTML, with tests for labels, status, escaping, and
redaction. Its resolved SSR dependency graph requires Rust 1.89; the crate
declares that MSRV and passes stable and Rust 1.89 tests. The core workspace
remains Rust 1.70. Leptos also reports a future-incompatibility warning from
`leptos_macro`. Leptos remains a static presenter. The Ratatui follow-up at
`/home/matt/.codex/worktrees/ozagia-o2-ratatui`, commit
`28f037ebcfafd045d76d8c7eea2f1c8cc3cfdbf6` builds on the TUI entrypoint
commit `944e89b`. It compacts the mode/details area at 34×13, retains aggregate
status counts, and shows resize/quit guidance below minimum. Ten renderer/input
tests pass on stable and Rust 1.70, plus a non-TTY entrypoint test. Disposable
80×24 and 34×13 PTY runs verified Shift+Tab redraw, q exit, terminal cleanup,
minimum-size status visibility and termios restoration. This remains a local
mode-only pilot with no editor, project service, authorization, or task
dispatch. Broader keyboard journeys, browser
bindings, cross-renderer semantic/effect parity, packaging, and rollback remain
open.

```text
G0 → R1/R2 → D1 (inventory) ────────────────┐
       │                                      ├→ D2 → D3 → D4 → D7
       └→ reviews integrated                  │                    │
                                              └→ G1 (scope/isolation)┘
G1 + D1 + D7 → I1/I2/I3 (parallel isolated Rust pilots) → G3
D5 → D6 → G2 → future Rust write pilot I4 ──────────────────────┐
G3 + I4 + I5 (modes) + I6 (surfaces) → G4 → I7 (Python retirement)┘
V1: protocol may be designed after D1; final validation needs I5.
G0 → C1 [BLOCKED: journal integration unavailable]
```

Gate constraints: G1 precedes pilots and implementation. G2 precedes graph-backed writes. G3 precedes expanding pilots into product surfaces. G4 precedes retiring Python compatibility. Rejected gates pause successors. Current policy: all rebuilt functionality targets Rust; Python compatibility stays until subsystem parity, security, packaging and rollback are independently evidenced.

## Delegation and execution limits

- Advisory subagents may inspect code/docs and return a review. Do not pass them write authority to shared files. Parent session integrates, resolves conflicting recommendations and updates this DAG.
- After G1, owner may delegate isolated, non-overlapping implementation nodes in explicitly designated branches/worktrees with dedicated test scope. Never have multiple agents edit `App.svelte`, shared routes, API authority or the same renderer shell at once. Parallelism must follow the predecessor edges and integration gate.
- An implementation worker receives the exact node, allowed paths, out-of-scope files, acceptance commands, current uncommitted-change constraint and a requirement to report actual exit codes. Read AGENTS instructions in its worktree. No live model/agent workflow without the repository’s required live opt-ins and person approval.
- If no journal tools become available, use this file as an auditable human-readable plan only. Do not manufacture “journaled” statuses. On owner confirmation, import nodes and relations into the project’s canonical journal without rewriting historical receipts.

## Current verification and risks

**Plan-file validation:** local Markdown links resolved; 41 scripts parsed from TOML; I1/I2/I3 independently re-tested. Dependency edges manually reviewed for acyclicity; authoritative journal relation encoding unavailable. Product suites are not run by these pilot checks; no production integration has been made.

Key risks: user work already in the index/worktree; unclear authority for creating project graph data; setup state spread across services; runner permissions are based partly on observed local peer/host rather than forwarded identity; request/approval freshness; graph disclosure across principal and project boundaries; browser vs terminal key conflict; nightly/WASM release/toolchain and supported platform integration. See [migration security contract](migration.md#request-and-deployment-contract) and [mode graph contract](modes.md#a-setup-graph-that-any-model-can-use).

## Review integration

**R1 · modes/setup graph — complete.** Recommendations: canonical mode names; deterministic Auto precedence and multi-target behavior; distinguish layout focus from dispatch; cache and authorise by principal/scope/capability revision; require per-node/edge provenance and no redaction side channels; define partial-write/reconciliation lifecycle and identical preview API; use explicit blind-task thresholds. Reflected in D2–D7 and I4. Schema remains proposed, not approved.

**R2 · migration — complete.** Python is the current public route/auth boundary. Explicitly test route precedence for APIs, auth, streams, downloads and unknown paths; secure transition transport; test release Wasm under enforced CSP; resolve installer/platform/artifact pairing; keep assets paired on rollback; test active work and unknown-commit recovery. Reflected in I3/G3/G4. Feasibility and packaging remain unverified.

**I1 · Rust TUI pilot — complete.** Isolated worktree `/home/matt/.local/share/opencode/worktree/87d505/ui-dag-terminal`, path `rust-pilot/terminal-mode`. Four modes; deterministic Auto label/reason; pure cycling preserving draft/selection without dispatch. Parent independently ran `cargo fmt --check` and `cargo test`: 4 passed. No curses/Ratatui event decoding, rendering, PTY resize, escape/back-tab compatibility or integration. Remains unmerged.

**I2 · Rust graph pilot — complete with explicit gaps.** Isolated worktree `/home/matt/.local/share/opencode/worktree/87d505/ui-dag-graph`, path `rust-pilot/setup-graph`. Parent independently ran `cargo fmt --check` and `cargo test`: 4 passed; doc-tests pass. Typed provenance, bounded projection and partitioned cache. Security limit: caller supplies `Authorization.can_read`; no real policy, scope-aware node filtering or production serializer. Not integrated or evidence of authorization parity.

**I3 · Leptos/Axum pilot — complete.** Isolated worktree `/home/matt/.local/share/opencode/worktree/87d505/ui-dag-leptos`, `web-rs-pilot/`. Parent reran `cargo fmt --check`, `cargo check --workspace`, `cargo test --workspace`: exit 0; 1 test passed. Minimal SSR, GET selector, `/healthz`, example CSP; not auth, persistence, API, WASM execution or production packaging. An extra untracked sibling `server/` is outside the tested workspace, contains another Leptos server and appears closely related; provenance/intent remains unknown, so it is preserved. Do not build at the worktree root (there is no root Cargo manifest); run from `web-rs-pilot/`.

**D1 · inventory baseline — partial.** Expanded [migration inventory](migration-inventory.md) by read-only reviews to include intent/repository analysis, model API, goals/process specs, outcomes/security, federation, profile/report, document/media formats, state writers and optional extras. [Module path ledger](module-inventory.tsv) enumerates all 555 files; [core assignments](core-module-assignments.tsv) gives one proposed crate and confidence for every direct core module. Other areas have family-level targets. [Command](command-contract-audit.md) includes Python 3.13 `--help` snapshots for all 41 installed entrypoints and 44 root subcommands (all exited 0); [HTTP](interface-matrix.md), [packaging](packaging-audit.md), and [state/writer](state-writer-audit.md) record static evidence from parallel audits. A heuristic 288-site write scan was reviewed into 246 operation groups and surfaced additional store authorities and edit-transaction bypasses. Still incomplete: operation-level CLI behavior, exhaustive route × role × method × status runtime validation, complete writer/authority mapping, adapter/platform and format matrices, and accepted-revision reconciliation. D1 stays open.

**D1 nested-help crawl — corrected evidence.** The initial set of 563 included 294 repeated parent-help files for `agent-service`, `project`, and `install`, whose actions are positional choices rather than subparsers. Those false paths were removed; 269 snapshots remain. Independent review found 16 intermediate parsers and 253 apparent leaf help snapshots by usage shape. The crawl reached 500 new probes with 385 candidates unprobed. See the command audit for limits.

**D1 parser operation index — evidence consolidated.** [Parser operation inventory](cli-operation-inventory.tsv) consolidates 41 installed entrypoints, 44 root subcommands and 269 remaining nested snapshots into 354 digest-bearing rows. Fifteen nested paths have a captured descendant; 254 do not in this bounded set. Independent source review identified one additional intermediate parser by usage shape. No-descendant rows are candidates, not proven leaves. The crawl does not enumerate positional-action operations or main-dispatch rewrites, and snapshots do not prove handler behavior, authorization or effects. D1 stays open.

**D1 parallel source audits — integrated, still partial.** Three read-only agents reviewed operation-level CLI behavior, state writers, and HTTP/API plus packaging/adapter coverage. CLI findings: alias rewrites, delegation, parse-known paths, action-specific behavior and exit/error cases require one row per canonical executable leaf and invocation route; help output is only parser evidence. Writer findings are now added to [state/writer audit](state-writer-audit.md): agent file tools, Ocelot reports, SQLite index builders, separate hook retry/log authorities, harness transcripts and project backup/restore. Interface findings confirm `_ROUTES` omits dispatcher branches; GET/HEAD, mutation POST, wrong methods, roles/scopes and engine HTTP need a route × method × identity/status reconciliation. Packaging gaps include optional feature mapping, wheel/sdist data, release targets, updates and rollback; adapter gaps include dynamic extension trust and per-format/parser parity. All were source reviews; no runtime checks were performed. D1 remains open.

**D1 route cross-product — first runtime slice scoped.** The follow-up review identified `/api/status` as the first bounded route for reconciliation: token GET/HEAD, missing authentication, non-system OIDC, POST and OPTIONS outcomes. The [HTTP inventory](interface-matrix.md#route-level-contract-slice-for-runtime-reconciliation) lists expected outcomes and existing test references as source evidence only; no tests were rerun. Expansion must cover the remaining fallback routes and explicit dispatch branches. D1 remains open.

**D1 positional CLI dispatch — source rows added.** The [dispatch route table](cli-dispatch-routes.tsv) records nine project actions, eleven agent-service positional operations, four installer targets, and root rewrites/delegates/delimiter forwarding. Current handlers and selected input constraints are source-derived; per-operation effects, gates, output/error behavior, callers and rollback are still unverified. Packaging review confirms the current four Python bundle targets, no complete Rust feature/target policy, wheel resource uncertainty and upgrade recovery gaps. The [format/adapter matrix](format-adapter-matrix.md) now maps edit refusals, parser availability, SCIP behavior and dynamic Python extension boundaries. Runtime parity remains unverified; D1 stays open.

**D1 SQLite authorities — source contracts expanded.** The [state audit](state-writer-audit.md) now names the FTS and semantic SQLite writers, state paths, schemas/metadata, transaction boundaries, WAL/busy-timeout behavior and read-only semantic opening. These are rebuildable caches with separate contracts; no app-level lock, generation swap, backup drill or concurrent recovery evidence is established. This closes the static writer identification gap for these two DBs, not their cutover gate.

**D1 console route literals — source/test references joined.** [Console route literals](console-route-literals.tsv) lists 69 literal paths from GET/HEAD dispatch, POST allowlisting/write handling and `_ROUTES`, records allowed methods/source lines, joins explicit write roles, and marks fallback endpoints system-scoped. A literal path search found test references for 62 paths and none for seven; this is discovery evidence only, not assertion coverage. Dynamic path families, helper-level gates and runtime route × method × identity outcomes remain unverified. D1 stays open.

**D1 route scopes and state recovery — source review integrated.** The route inventory now resolves system, signed-in, project viewer/contributor/approver/owner, runner proxy and helper-specific access scopes where source shows them. The state audit now records project backup's lack of any restore authority; it also details unlocked files/trash ledger writes, split move/manifest/audit transitions, action token/audit coordination, WebAuthn locking, and console audit best-effort behavior. Backup verification alone cannot satisfy rollback. These findings increase the open security/recovery requirements; D1 stays open.

**D1 MCP registration/protocol — source manifest added, detailed parity remains open.** The [MCP boundary audit](mcp-boundary-audit.md) covers full/graph/engine registration paths, mode-dependent tool sets, adapters, framing, version negotiation, schema enforcement differences, error/result semantics and representative test references. The [effective tool manifest](mcp-effective-tool-manifest.md) reconciles all 85 static names and handler families plus research (106), outcomes (27), SRE (12), graph/engine, test helpers and dynamic adapters by registration condition. The [effective-contract audit](mcp-effective-contract-audit.md) adds source-backed effects and authority findings, including graph-create partial failure and unauthenticated actor labels. Per-tool full schema enforcement, operation-level effects/approval/rollback for dynamic provider families, deployment-specific adapter manifests and runtime protocol matrices remain open. D1 remains open.

**D1 host protocols — source contract and trust gap recorded.** The [host protocol audit](host-protocol-audit.md) maps daemon JSON-lines, LSP byte framing, hook/OpenCode behavior, Python adapter trust, and Ocelot v1 context. The daemon uses a local 0600 socket but has no peer-credential authentication; harness/session identity is caller-supplied. Version negotiation, host qualification and malformed-frame matrices remain gaps. This is security input to G2 and does not authorize a port. D1 stays open.

**D1 runtime assets — inclusion confirmed; sdist scope defect found.** [Runtime assets](runtime-assets.tsv) lists all 114 current non-Python package resources. A disposable Hatchling build of the current dirty checkout found all 114 paths in both wheel and sdist, including the current console HTML/CSS/JS set. Installing that wheel in a temporary venv and checking via `importlib.resources` found all 114 paths (`checked=114 missing=0`). Tar inspection also found the 190 MB sdist includes ignored `addins/opencode/node_modules/` and evaluation-run payloads with embedded Python executables. Details and artifact hashes are in the [distribution evidence audit](distribution-evidence-audit.md). Do not use this sdist as a release candidate; establish an explicit file allowlist/exclusion and rebuild cleanly. These checks cover the current dirty artifacts only; clean release-commit reproducibility, installed entrypoint/feature-loader behavior, published artifact checks and Rust distribution/rollback evidence remain open. Existing user data was preserved. D1 stays open.

**D1 authority/recovery — backup boundary clarified.** The [persistent authority and recovery audit](authority-recovery-audit.md) confirms that project backup has create and verify functions but no backup apply/restore implementation. `project restore` only reactivates an archived registry record. Backup verification therefore cannot satisfy paired-version rollback. The audit adds source locations and recovery gaps for graph/journal, goals, outcomes, task runs, settings, sessions, and files/trash; it remains source-only and does not close the full writer inventory or recovery gate.

**D1 writer scan reconciliation — residual authorities identified.** The [writer scan reconciliation](writer-scan-reconciliation.md) relates the 288 syntactic candidates to the state and recovery audits and identifies additional authorities/writers: gate-policy journal/reference, security decisions, mesh events, runtime records/logs, Ozma bridge lifecycle state, SSH worker fences, and session-profile events; it also records shared-audit multi-writer locking differences and non-authoritative effects/caches. The artifact lists ledger rows and path/caller/schema/coordination/recovery details still required before D1 can close. This is a source-derived delta, not a complete writer ledger.

**D1 live path reconciliation — complete for current package paths.** Compared `rg --files src/ozagia` with the module-path and runtime-asset ledgers: 555 Python paths plus 114 runtime assets, 669 total, with no unlisted or stale package paths. This establishes path coverage for the current checkout only; package-distribution inclusion remains open.

**D1 CLI operation/effects — partial.** The [CLI operation/effects audit](cli-operation-effects-audit.md) source-traces all ten project actions, distinguishing backup verification from creation and registry restore from backup restore. The [core CLI audit](cli-core-operations-audit.md) traces eight query/index/edit/symbol entrypoints, their canonical parser leaves, direct callers, effects, visible gates, output/exit behavior and rollback gaps. Both leave runtime parity unverified; the core audit also notes possible cache writes on nominal read paths and language installation side effects. The parser-crawl candidates, other installed command families, dynamic caller-provided parsers and downstream behavior remain incompletely traced. D1 remains open.

**D1 host/service CLI behavior — representative source coverage added.** The [host operations audit](cli-host-operations-audit.md) traces console, MCP, hooks, security/secrets, toolchain, worktree, resources, files, actions, agent-service, integration dispatch and Ocelot. It captures consequential boundaries including local secret broker traffic, token-gated file/action operations, daemon socket permissions without peer-credential authentication, and installer rollback gaps. This is representative, not leaf-complete; deeper helper contracts and all runtime parity remain open.

**D1 research/evaluation CLI behavior — partial source coverage added.** The [research operations audit](cli-research-operations-audit.md) traces research, evaluation, benchmark, task-library/testing, session profile, settings, model catalog, recipe, supply-chain, review and upstream surfaces. It distinguishes explicit network opt-ins and writes from offline/read-only operations where source supports that distinction. Research/eval handlers, several dynamic operations, security details, rollback and runtime parity remain unverified; D1 stays open.

**D1 HTTP route outcomes — source matrix and test assertion references added.** The [HTTP route outcome matrix](http-route-outcome-matrix.md) covers console and engine shared request ordering, GET/HEAD/POST/wrong-method behavior, authentication precedence, literal and dynamic routes, roles/scopes and error classes. It separates source-inferred outcomes from selected existing test assertions; it does not claim exhaustive route × identity × method × status execution. Per-operation helper branches, omitted direct assertions and live deployment behavior remain open.

**D1 HTTP baseline tests — selected suites pass.** Ran `.venv/bin/python -m pytest -q` against seven console/OIDC/project-workflow/run-policy/web/engine HTTP test files in the shared Python 3.14.8 venv: 231 passed in 22.83s. Two `PytestUnknownMarkWarning` notices report unregistered `runs_default` markers. This is baseline evidence for those tests only; it does not exercise the complete route × identity × method × status matrix or Rust parity.

**D1 prescribed Python baseline — one external ABI failure.** Created a temporary Python 3.13.16 venv at `/tmp/ozagia-validation-py313`, installed `.[dev]`, and ran `/tmp/ozagia-validation-py313/bin/python -m pytest -q`: 10,051 passed, 104 skipped, 1 failed in 18m40s. The sole failure is `tests/test_research_ocelot_reconcile.py::test_ocelot_inprocess_matches_subprocess_shape_clusters`; sibling Ocelot's `_native.abi3.so` requires `GLIBC_2.43`, while the host provides glibc 2.39 (`ldd --version`, `readelf --version-info`). The same failure occurred in the pre-existing shared Python 3.14.8 `.venv` run (10,069 passed, 88 skipped, 1 failed in 17m43s), showing it is not tied to Python minor version. No Ocelot files were changed. Ruff passed under both environments. A documentation link check found 134 local links and no missing targets. This baseline is from the current dirty checkout and is not Rust parity; the external ABI failure remains an integration/platform gate.

**D1 proposed crate edges — cycle risk found; cuts proposed, validation open.** Ten low-confidence ownership proposals were revised. The first aggregation incorrectly gave the empty `core/__init__.py` marker an implementation crate, so it is now a compatibility marker excluded from Rust crate edges. Corrected evidence covers 198 implementation modules, 379 import targets, 308 distinct module pairs and 42 directed crate-owner pairs across 21 candidate crates. The candidate labels contain a seven-domain strongly connected component (`coordinator`, `index`, `outcomes`, `process`, `review`, `store`, `work`) and five module SCCs. The [cycle-remediation proposal](crate-cycle-remediation.md) maps their current imports to ownership/API cuts and a candidate acyclic order. It is source-level only; dynamic/runtime dependencies and `DevMemory`/outcomes replay contracts remain unverified. An earlier prose count of 377 had no reproducible extraction and is retired. See [module audit](module-audit.md), [crate edges](core-crate-import-edges.tsv), [module edges](core-module-import-edges.tsv), and the [candidate core crate DAG](core-crate-dag.md). This is not build-validated or accepted. D1 stays open.

The corrected module graph also identifies five import SCCs, including a 12-module outcomes cycle and four two-module cycles (`repo_map`/`search`, `adapter_state`/`memory`, `expertise_package`/`expertise_package_signing`, `goals`/`working_set`). The dependency review classified key cycle edges as runtime API dependencies or lazy orchestration calls; none disappear automatically in Rust. A candidate acyclic order after boundary changes is now in the [module audit](module-audit.md): contracts/config/fs → process/Git → index and storage → outcomes → review/work → application/coordinator → surfaces. The plan requires moving `DevMemory`, cross-store backup and workflows above persistence, and sharing narrow contracts/fs primitives. This is a proposal, not yet an accepted dependency DAG.

**Inventory subagent review — complete.** Read-only review identified additional explicit units (security/secrets/supply chain/outcomes, intent, model API, work/process specs, host hooks/extensions, profiles/reports), state writers and optional extras. Inventory now reflects these. It also highlighted that installed script count must be derived from TOML; current parsed value is 41. Does not close D1’s completeness gate.

**A1 · inventory audit procedure — integrated.** Parent reviewed and incorporated the worker-created procedure into this checkout and linked it from the migration inventory. Local references resolve. It is a checklist, not evidence of exhaustive runtime inventory.

**D1 source probe — partial evidence.** Current console has an explicit `_ROUTES` table plus additional GET/POST branches and separate event stream (`console.py` around lines 3603–4545); the model engine also has GET/POST endpoints (`engine_http.py` lines 528–531). This confirms that counting `_ROUTES` alone is insufficient. Route × method × role inventory remains open and requires runtime/API-test reconciliation.

## Isolated pilot locations

| Pilot | Worktree | New output path | Verification |
|---|---|---|---|
| I1 | `/home/matt/.local/share/opencode/worktree/87d505/ui-dag-terminal` | `rust-pilot/terminal-mode` | `cargo fmt --check`, `cargo test`: pass, 4 tests |
| I2 | `/home/matt/.local/share/opencode/worktree/87d505/ui-dag-graph` | `rust-pilot/setup-graph` | `cargo fmt`, `cargo test`: pass, 4 unit tests + doc-tests |
| I3 | `/home/matt/.local/share/opencode/worktree/87d505/ui-dag-leptos` | `web-rs-pilot/` | `cargo fmt --check`, workspace check/test: pass, 1 test |
| P1 | `/home/matt/.codex/worktrees/8300/ozagia` · `codex/ozagia-p1-edit-lossless` | `rust-pilot/edit-lossless` | `cargo fmt --check`, `cargo test`: 7 passed; `cargo tree -e normal`: no external dependencies; Python source/reference comparisons passed |

All pilot worktrees remain unmerged. The primary checkout’s pre-existing Python/Svelte changes were left untouched. The Leptos sibling `server/` appears related to the tested pilot but has no Cargo workspace at the worktree root; it remains preserved pending owner disposition, and only nested `web-rs-pilot/` was tested.

**G1 · isolation gate — verified for pilots.** Separate worktrees created: `/home/matt/.local/share/opencode/worktree/87d505/ui-dag-terminal`, `ui-dag-graph` and `ui-dag-leptos`. Primary checkout retains the pre-existing uncommitted modifications; pilots target only new paths. Full module-by-module inventory remains outstanding.

**P1 · pure lossless-text Rust pilot — complete.** Added P1 as a bounded DAG node based on the [non-core implementation order](noncore-implementation-order.md). In isolated branch `codex/ozagia-p1-edit-lossless`, the [pilot crate](</home/matt/.codex/worktrees/8300/ozagia/rust-pilot/edit-lossless/README.md>) implements line construction, rendering, Unicode-scalar range edits, CST records and ordered `stats()` without filesystem/parser/FFI dependencies. Seven unit tests pass; formatting passes; the normal dependency tree is empty; direct Python-reference comparisons agree for line splitting, Unicode edits, range errors and stats collisions/order. Rust `str` cannot represent unpaired Python surrogates and its API uses `i64` indexes; both require an explicit future bridge policy. The pilot has no production callers or Python dispatch, and Python remains authoritative. D1/G2/G3 are unchanged.

**P1 · cross-target compile evidence (2026-12-17).** On the same isolated branch, `cargo check --release --target aarch64-apple-darwin` and `cargo check --release --target x86_64-pc-windows-gnu` both pass using the installed Rust targets. The seven unit tests, doc tests and formatter also pass with Cargo outputs and temporary files redirected to `/dev/shm` because the root filesystem has no free space. This proves compilation for those targets only; it does not prove native runtime filesystem behavior or satisfy package, compatibility, production routing or rollback gates. The platform evidence is for P1 only and does not advance B-bridge's four-platform package gate.

**B · opt-in edit-lossless library — implementation complete; release gate open.** Commits `7ca9c23` and `9e6ffb9` on isolated integration branch `codex/ozagia-o2-reducer` provide a standalone std-only Rust library. Shared line, replacement, snapshot and error fixtures validate exact resulting leaf boundaries, ordered CST/stats (including empty leaves and key collisions), malformed constructors and range failures against Python. Stable and Rust 1.70 each pass all 11 tests; Python fixture parity, formatting, empty normal dependency tree and diff checks pass. The separate PyO3 bridge feasibility pilot is `79b45a2` on `codex/ozagia-edit-pyo3-pilot`; it does not change production dispatch. Python remains authoritative; per-platform package inclusion, security, compatibility, explicit app selection and rollback are still required before Rust can receive calls.

**D1/G3 execution clarification — 2026-12-16.** The node register's latest decision supersedes earlier chronological notes above that say “D1 stays/remains open” or “G3 waiting”: D1 is done as an inventory baseline, and G3 authorizes phased Rust implementation. Those notes remain valid evidence that operation behavior, exhaustive HTTP/MCP matrices, writer recovery, adapter/platform behavior and release packaging were not closed by inventory. These are now explicit subsystem acceptance gates in [D1 residuals](d1-residual-gates.md); G2 and G4 remain closed. I0 was the next ready dependency node at this point; its implementation is isolated at `/home/matt/.codex/worktrees/ozagia-i0-contracts` on `codex/ozagia-i0-contracts` and does not alter Python dispatch.

**I0 · contracts foundation — implementation reviewed.** Rust and Python now execute the same 21 golden key cases, including exact error text; formatting, Rust tests, std-only dependency audit and Python source comparison pass. This validates the pure key contract only. Cargo workspace source is in `/home/matt/.codex/worktrees/ozagia-i0-contracts` at commit `baca622`; Python dispatch remains authoritative. Configuration path and Git discovery behavior is being boundary-reviewed before selecting the next implementation slice. Filesystem, security and process implementation must follow the edges in [core crate DAG](core-crate-dag.md).

**I0a · configuration path boundary — implementation reviewed.** Source review found `repo_root` invokes Git with timeout/fallback behavior and should wait for the process boundary; `load_project_config` combines broad TOML validation, source precedence, caching and model mapping. The bounded slice implements `state_dir`/`state_path`/`state_rel` with explicit root and injected override; Rust and Python consume the same seven TSV rows. Review found and fixed a `link/../state` ordering mismatch before acceptance. Cargo formatting/tests, std-only dependency audit, both Python fixture validators and diff check pass. It does not establish `config_sources`, TOML parsing, path confinement or process parity. Implementation is in the isolated I0 branch; the resolver's remaining platform gaps are documented in its README.

**I0b · bounded-read security contract — bounded pilot complete.** The isolated `ozagia-fs` crate uses rustix descriptor-relative opens with `NOFOLLOW` on each directory and leaf, `CLOEXEC`, `NONBLOCK` and `fstat`. Shared Python/Rust cases cover bytes, limits, errors, path bounds, symlinks, directories and FIFO behavior. A concurrent ancestor swap stress test observed only inside bytes or lookup errors. Cargo tests and fixture validators pass. This does not establish a formal race proof or non-Linux platform support; no runtime caller was switched from Python.

**I0b · platform compile evidence (2026-12-17).** `ozagia-fs` release checks and test-target compilation pass for `aarch64-apple-darwin` and `x86_64-pc-windows-gnu`; Linux unit and symlink-race tests still pass. The non-Unix implementation now compiles only its fail-closed path helpers where needed and includes a Windows-only assertion that compiles under `cargo check --tests`. The Windows test was not executed, and the macOS filesystem behavior was not run natively. Packaging, native platform behavior, and Python parity remain open.

**I0c · access policy — bounded contract complete.** `ozagia-security-policy` implements the pure `Grants` value behavior and Python-compatible defaults using typed roles. Rust and Python consume the same 38 valid-grant fixtures. Invalid raw role strings are not representable in Rust and that API difference is documented; registry validation normally rejects them before construction. Registry parsing, locking, atomic writes, audit history, principal validation and grant mutations remain outside the slice. No runtime dispatch changed.

**I0d · strict CBOR decoder — bounded contract complete.** `ozagia-security-cbor` preserves map order, bounds input/depth/items/lengths, and matches 50 shared normalized value/error/prefix cases against Python. Exact and over-limit depth/item/byte behavior is checked. The crate handles CBOR values only; credential parsing, WebAuthn flows, grant authority and runtime integration remain outside this slice.

**I0e · configuration source selection — bounded contract complete.** The ordinary non-scoped selector takes explicit root, environment values, cwd and home; 11 shared fixtures compare exact resolved paths, source precedence and missing-env errors against Python. Scoped reads, TOML parsing, Git discovery and ambient environment remain open config work; no runtime route changed.

**I0f · TOML section merge — implementation reviewed.** Six shared fixtures compare the Rust `parse_config_section` implementation with Python for merged values, key origins, raw source tables, non-table sections, malformed TOML and invalid UTF-8. The Rust workspace suite passes (11 unit tests); all seven Python fixture validators, formatting, dependency tree and diff checks pass. Dependency metadata showed newer TOML transitive releases had raised the declared Rust 1.70 MSRV, so compatible `toml`, `toml_edit`, `indexmap`, `hashbrown`, serde and support versions are locked. This is an opt-in parser contract only: no file reads, scoped reads, project schema mapping, caching or runtime dispatch. Commit `8827d1b`; I0g completed, with I0h next.

**I0g · scoped config selection and bounded reads — implementation reviewed.** Ten shared source fixtures compare Python and Rust root, active, legacy/repo paths, precedence, kinds and path ordering. Rust reads selected sources only through `ozagia-fs::read_bytes` at the Python 2 MiB cap; the 2 MiB exact/+1, symlink rejection and external-env fallback checks pass. Workspace tests and all fixture validators pass. The implementation accepts an injected account-home map for `~user` paths and fails closed when a mapping is absent; the non-Linux read backend also fails closed. Scoped reads remain opt-in. Full project schema mapping is I0h; legacy validation/merge/cache and runtime dispatch are still open. Commit `3ef17d1`.

**I0h · versioned project mapping — implementation reviewed.** The opt-in Rust mapper ports `_PROJECT_CONFIG_KEYS`, model-section passthrough, aliases, choice normalization, skipped default-producing values, owned/unmapped reports and duplicate-alias errors. Eleven shared fixtures pass in Rust and the Python source validator; a separate declaration check confirms all configured key/target pairs are present. The settings registry's strict value validators remain a separate I0i node; legacy schema parsing, cross-file merge/reference behavior, root defaults, cache, adapter-base choice and runtime wiring remain open. Commit `491bbb7`.

**I0i · settings registry value validation — implementation reviewed.** Added a pure validator for each mapped key exposed by I0h, including canonical storage aliases and dynamic `reads.repeat_by_harness.<name>` leaves. Seventy shared TOML cases run through both Python and Rust; fixtures cover normalized values, limits, boundary/type failures and aliases. `validate_registry_value_at` adds explicit source/table context. Python differential validator, crate tests (9), formatting and diff checks pass; Python's existing `pkg..module` acceptance is intentionally retained. No runtime dispatch. Commit `210c000`.

**I0j · security/secrets policy resolution — implementation reviewed.** The opt-in `ozagia-security-config` crate resolves parsed source maps plus explicit environment values, with per-key origins, strict repo security errors, forgiving legacy security coercions, separate secret precedence, sorted unknown secret keys and bounded value-free diagnostics. A shared policy-value TSV exercises every security/secrets key against Python parsers; Rust tests cover resolution precedence, caps, malformed inputs, exact legacy list/number coercion and redaction canaries. Python validator, stable and Rust 1.70 workspace tests (29), `rustfmt --check`, dependency tree and diff checks pass. No runtime dispatch. Commits `38a132f`, `060431b`.

**I0k · legacy flat config schema — implementation reviewed.** Added a typed parser for flat legacy settings with explicit `root_has_src` and source inputs. Sixteen shared cases compare complete normalized projections and rejection outcomes to Python `_parse`; the corpus found and corrected default `map_dirs` coverage and state-directory exclusion mismatches. Python differential validator, crate tests (10), stable and Rust 1.70 workspace tests (29), formatting and diff checks pass. `iac.remote_states`, named model tables, merge/cache and runtime wiring remain open. Commits `29cbba2`, `c6dcf3c`.

**I0l–I0n · config migration slices reviewed.** The isolated branch `codex/ozagia-i0-contracts` now has relay/runtime/migration parsing (`ac48c79`), cross-file merge and provenance (`cbe7f81`), and SHA-256 cache signatures (`73f483b`). Python validators, stable workspace tests, Rust 1.70 tests, formatting, and dependency checks pass. These APIs remain opt-in.

**I0o · opt-in config loader partial.** Commit `9c581af` adds `ozagia-config-loader` over explicit selected sources, bounded scoped reads, registry and legacy validation, merge, policy resolution, signatures, and cache. No production dispatch changed. Root and migration facts and the security environment remain explicit inputs; TOML order is now captured from source bytes with a checked override. Malformed diagnostics, platform packaging, and rollback gates remain open.

**I0o · source-order capture (2026-12-17).** On branch `codex/ozagia-i0o-loader-hardening` in `/applications/data/projects/ozmadev/ozagia-i0o-hardening`, `toml_edit` now captures each order-sensitive table directly from the selected source bytes. Optional caller snapshots are accepted only when their keys and order match the source exactly. Tests confirm `[environments]` retains `zeta`, then `alpha` without caller metadata; reject incomplete and reordered overrides; and preserve source order for environments, services, relays, runtime services and tunnels. The full nine-crate workspace passes on stable and Rust 1.70; all 15 config/security Python fixture validators, formatter and diff check pass. This keeps source ordering correct in the opt-in composition only. Runtime wiring, cross-platform scoped reads, diagnostics beyond the fixture corpus, package/release and rollback gates remain open.

**I0o · cross-target compile evidence (2026-12-17).** With `ozagia-fs` and `ozagia-config-loader` dependencies included, release checks for `aarch64-apple-darwin` and `x86_64-pc-windows-gnu` pass, and the config-loader tests compile for Windows. These are compile checks only; native file-read behavior was not exercised on either platform. Platform package installation, runtime parity and release rollback remain open.

**I0o · Windows scoped-read design review (2026-12-17).** Independent platform review confirms a pathname walk using `CreateFileW` cannot safely preserve the Unix descriptor-relative no-follow contract under ancestor replacement. A Windows implementation needs handle-relative `NtCreateFile` traversal from an anchored volume root, rejecting reparse points at every component, plus explicit drive/UNC, device namespace and alternate-stream rules. Native Windows race/reparse tests and runtime CI are required; until then the current fail-closed backend remains the safe behavior. No filesystem code or production routing changed in this review.

### R7 checkpoint (2026-12-17): graph-kind projection

`ozagia-report::graph_kind(&Value)` is public at isolated commit
`codex/ozagia-o6-graph-kind@c4c0af7392fd98d6ddd83bba5215a2913e312cb1`. It uses
`build_view`'s detector, including nested `bundle` unwrapping and Python's
non-object-bundle fallback. Eight shared cases cover dev-memory, research,
nested bundles, malformed/unrecognized input, exact errors and input
immutability. Fixture SHA-256:
`fb05f54ec4d4b45584d6012eade5b4401d869541da0f2febcc34ce4c5796ad81`.
Python parity, locked offline workspace tests with two jobs on stable and Rust
1.70, formatting, diff-check and crate packaging pass. This remains a pure projection with no
runtime dispatch. GE12 outcome distinctions remain intact: B4 observes
recipient outcomes; B6 evaluates contribution and relative alternative cost
separately. Graph loading and report/runtime integration remain open.

### B2/B3 qualified journal adapter checkpoint (2026-12-17)

Reverified isolated branch `codex/ozagia-b3-admission` at
`e664f9e946c0776ec79c3ae143b01d0f45f89556`. The committed
`rust/noncore/project-task-journal/Cargo.lock` is present. Its 53 journal tests
pass with `cargo test --offline --locked` using two jobs and disk-backed Cargo
targets; `cargo package --offline --locked` completes its packaged-crate
verification, and `cargo fmt --check` passes. The B3 public contract fixture
SHA-256 is
`16f115d4f46b009fb0fa2497574f9886d96ec10c28050e9236f0161ee2ccd7ef`.
The qualified adapter binds the full `TaskAddress`, queue snapshot, revision
vector, expected revision and atomic claim; the journal contract supplies
cancellation and epoch fencing. The import-preview contract is pinned in the
B3 fixture. Replay tests retain operation and receipt identity, decisive warnings,
and uncertain/reopened outcomes; they distinguish lost acknowledgement from
missing recipient effect. This remains an opt-in journal contract: no
production authority, graph mutation, dispatch, or gate change. B4 routing
continues to reuse valid evidence, ask only for missing decisive information,
compare with doing nothing, and report inquiry cost separately from recipient
outcome when that decision is in scope.

### B4/MR1 inquiry-first consumer handoff (2026-12-17)

The offline Rust route-policy checkpoint is committed in
`ozagia-bootstrap@8166df7f850f888aff5888ed33976c5b198990f7`.
`rust/noncore/route-policy/src/portfolio_preview.rs` SHA-256 is
`a9f40c91dbb6b8cbcfbca17c8adf9097ad53bd865e61d0ae798b498abd62858e`;
`rust/noncore/route-policy/tests/portfolio_preview.rs` SHA-256 is
`561e85dcd37cbb006cea55d5d5cf79bb777d68682de44f6807200a4464f25d60`.
Stable and Rust 1.70 locked offline suites each pass 19 portfolio-preview and
8 replay tests; Python route-request/evidence tests pass (8), and formatting
passes. The MR1 preview reuses a common acceptable action when available;
model assistance is a candidate only when the intersection is empty and the
caller permits it. Recipient outcomes remain unverified unless reported,
contribution remains unestablished without a recipient-level comparison to a
stated alternative, and alternative costs remain separate caller inputs rather
than measured economics. No provider was called, no dispatch or graph write
occurred, and no authority or gate changed. This supplies the inquiry-rule
consumer behavior while retaining the independent B2 journal receipt and
reconciliation contract above.

**R8 security follow-up (2026-12-17).** Strengthen `core/view.py::read_graph`
with the existing `ozagia-fs` boundary: take an explicit root, root-relative
path and caller-supplied maximum byte count; reject escapes, symlinks and
non-regular files where the platform backend supports the contract, and fail
closed elsewhere. Keep the same JSON/object behavior and compare shared cases
with Python for in-root ordinary inputs. Test over-limit and outside-root
refusals separately as stricter Rust security cases. Parser/OS diagnostic text,
default graph-path discovery, built-in/repository aperture lookup, CLI/HTML
rendering and runtime dispatch remain separate gates; Python stays authoritative.

### R8 security checkpoint (2026-12-17): bounded graph reader

Implemented at isolated commit
`codex/ozagia-o7-read-graph@faa77e341f12b5d4d9e0e416719d5d774087ecf5`.
`ozagia-report::read_graph(root, relative_path, max_bytes)` uses
`ozagia-fs::read_bytes` for an explicit root-relative bounded read. It requires
UTF-8 JSON object input and distinguishes missing, read, malformed-JSON,
non-object, root-escape, over-limit and negative-limit failures. The Unix
backend refuses symlink/non-regular targets; non-Unix currently fails closed.
Six shared Python/Rust cases cover dev-memory, research and ordinary read/parse
categories; fixture SHA-256
`468de097acfee0222047afd1b9f53f2ecb680efd5ec5797b0edcd7081dc26342`.
Rust-specific security tests cover root escape, size bounds, invalid limits and
symlink refusal. Python validation, full locked workspace tests on stable and
Rust 1.70, formatting and diff checks pass. Stable package verification and
unpacked package tests on both toolchains pass using an explicit local patch to
the unpublished `ozagia-fs` dependency. Parser/OS diagnostic text can differ;
standalone publication and native non-Unix filesystem behavior remain open.
This is isolated and unrouted; Python remains runtime authority.

## Rust migration branch evidence at integration (18 December)

The source worktree was based on `a5cdbdc` and lacked the broader
implementation DAG preserved above. This record captures
the completed node evidence available on this branch; it does not imply
production authority or close later parity, security, packaging, or rollback
gates.
The O7 report and journal slices from `2acc60c` were subsequently integrated
at `1b9e4c69` with the same evidence boundaries.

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
| B-bridge: PyO3 packaging pilot | Feasibility verified; not production integrated | `rust/noncore/edit-python` builds a separate `abi3-py312` extension wheel using PyO3 0.29.0 (Rust 1.83 MSRV, Python 3.13 support) over B. The core std-only crates remain on Rust 1.70; this optional bridge crate declares Rust 1.83. A clean target installation passes shared API fixture parity. `RustLosslessText` is explicitly imported; `lossless.py` remains unchanged/default. The facade delegates unpaired surrogates and integers wider than `i64` to Python before Rust conversion. Locked `cargo test` builds pass on stable and Rust 1.85 (the crate currently has no Rust unit tests). A fresh locked local Maturin 1.16.0 + Zig 0.17.1 build with `--manylinux 2014 --zig` produced an abi3 wheel tagged `manylinux2014_x86_64` and `manylinux_2_17_x86_64`; `readelf --version-info` shows GLIBC symbols through 2.14. The rebuilt wheel installs and passes `validate_api.py` and `validate_facade.py` on CPython 3.12 and 3.13. A fresh bundle containing PyO3 0.29.0 was built against the pinned CPython 3.13 runtime; its manifest SHA-256 matches the wheel, and full `scripts/release/smoke.sh` passed (TUI, indexing, MCP, IaC, reinstall, uninstall). `tests/test_release.py` passes (18 tests), Ruff and `git diff --check` pass. RustSec `cargo audit` on the locked 16-crate dependency graph exits 0 with no advisories; this resolves the two advisories previously found in PyO3 0.22.6. `build_bundle.py` accepts a matching-version extension wheel, checks installed API version, and records wheel SHA-256 and API version in the bundle manifest. The release matrix pins Maturin 1.16.0, builds native extension wheels for Linux x64/arm64 and macOS x64/arm64, and release preparation aligns extension Python/Cargo/Cargo.lock versions with the application. A disposable clean git repository rehearsal ran release preparation for `0.1.6rc1`, verifying PEP 440 `0.1.6rc1`, Cargo `0.1.6-rc.1`, lockfile update, release commit, and tag; a second isolated `maturin build --locked` produced the matching `0.1.6rc1` wheel from those updated Cargo and lock files. Boundary review found no filesystem, network, subprocess or authorization behavior and no `unsafe` in the bridge's Rust source; the locked normal dependency tree is the pure leaf crate plus PyO3 and its transitive dependencies. | Prototype branch `codex/ozagia-edit-pyo3-pilot`; release-matrix workflow changes are not yet run on GitHub. Current clean-install and full bundle smoke evidence covers Linux x86_64 only; clean-install and bundle smoke for Linux arm64 and macOS x64/arm64 are still required. Build-input provenance, explicit app configuration, compatibility window, and end-to-end rollback remain before any runtime route. Python remains authoritative. |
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
