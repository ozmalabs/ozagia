# Non-core Rust implementation order

This is a source-evidenced proposal for the non-core portion of the Rust
migration. It complements the [core crate DAG](core-crate-dag.md). The top-level
[implementation DAG](implementation-dag.md) now authorizes P1 as a bounded,
standalone pilot only; it does not authorize a production port or change the
G2/G3 gates. Edges mean
the predecessor's contract and acceptance evidence must be settled before the
dependent capability is ported. Rust becomes authoritative per capability only
after parity, security, packaging, and rollback gates pass. Until then the
existing Python behavior remains available through an explicit compatibility
boundary.

P1's std-only `edit-lossless` algorithm pilot is complete. The isolated B
library is also implemented on `codex/ozagia-o2-reducer` at `7ca9c23`: nine
Rust tests pass on stable and Rust 1.70, shared line/replacement fixtures pass
against Python, and the crate has no normal dependencies. B is an opt-in library
without a runtime bridge or caller; Python remains authoritative. Package A's
edit-wire fixture parity still has bounded follow-ups, and the daemon codec is
framing-only. Production B still requires the versioned compatibility bridge,
package/clean-install, security, compatibility-window, and rollback evidence.

## Evidence and boundary constraints

- [module-inventory.tsv](module-inventory.tsv) maps the non-core modules to
  daemon, edit, index, research, eval, harness, integrations, and console
  targets. It marks most as shipped runtime capabilities, not disposable
  support code. The inventory is a path/ownership map, not a dependency proof.
- `daemon/client.py` imports `daemon/protocol.py`; `daemon/autostart.py`
  imports `config.state_path` and daemon protocol. The [host protocol
  audit](host-protocol-audit.md) records newline-delimited JSON, limits,
  lifecycle, caller-supplied harness/session identity, and the missing peer
  credential check. Do not make the daemon an early Rust authority before
  identity and protocol compatibility are resolved.
- `edit/lossless.py` depends only on the standard library at import time, while
  `from_python()` lazily imports `edit.py_tokens`. `edit/txn.py` imports
  `config.state_path`; `span_edit.py` depends on core key generation, code-edit
  limits/errors, and that transaction layer. The [format and adapter
  matrix](format-adapter-matrix.md) requires exact round-trip behavior and
  transaction-backed writes, refusal when a parser is absent, and no text
  patch fallback.
- `index/text_nodes.py` imports core keys, edit code-edit and transaction
  interfaces, and tag-language support. Tree-sitter grammars and SCIP protobuf
  are optional; the [packaging audit](packaging-audit.md) requires explicit
  feature and unavailable-capability behavior. Index therefore follows
  contracts, filesystem/process access, and stable read/store interfaces.
- `research/__init__.py` immediately imports `research.graph`; the inventory
  maps a broad research subsystem with optional document, OCR, math, media,
  and provider dependencies. The core DAG likewise places research after
  store, index, and outcomes APIs. Research cannot be treated as an isolated
  leaf merely because it is a separate package.
- `eval/fulfillment_build.py` imports `harness.tools`; the inventory marks
  eval as retained public commands/effects. Evaluation is support-facing but
  some commands invoke agents, processes, repositories, or networks. Keep
  live-model execution behind the existing explicit opt-in and approval gate.
- `console.py` imports config, many core domains, outcomes, harness activity,
  and an integration tracker. The [HTTP route outcome matrix](http-route-outcome-matrix.md)
  and [MCP effective contract audit](mcp-effective-contract-audit.md) show
  that a surface port must preserve route/method/auth/error and dynamically
  registered behavior, not only render pages.
- The [distribution evidence audit](distribution-evidence-audit.md) verifies
  Python assets in a disposable build but leaves Rust distribution and
  rollback evidence open. [web/README.md](../../web/README.md) says the current
  Svelte/Vite build is committed under `src/ozagia/console_web/` and Node is a
  development dependency. The [migration contract](migration.md) requires
  paired executable/assets, supported targets, clean installs, and prior
  release recovery before cutover.

## Proposed non-core DAG

| Order | Work package | Required predecessors | Boundary and exit evidence |
|---|---|---|---|
| A | Partial · edit and daemon wire contracts | Core `contracts`, `config`, `fs` contracts | `rust/noncore/edit-wire` defines strict version 1 edit request/response shapes and operation/result matching; shared fixtures validate Rust and Python lossless behavior. The Python semantic validator checks `LosslessText` error code/message categories and probes tokenizer capability; Rust's `from_python: false` remains its crate capability statement (follow-up `d8f7a8b`). `rust/noncore/daemon-wire` defines pure v1 NDJSON frame and opaque envelope helpers, encoded/decoded 16 MiB byte caps, blank/error frames, reply-ID behavior and the strict pre-dispatch `tool`/`after` deadline predicate. Stable and Rust 1.70 tests (5 edit, 7 daemon), Python fixture validators (including direct comparison to Python `_expired`), Ruff, formatting, dependency-tree and diff checks pass. Edit contract commit `77d62c0` plus standalone manifest/lock restoration `681d53f`; daemon contract `4ab82c2`, cap follow-up `b35a337`, deadline helper `69e9c5e`, timeout boundary clarification `6d040dd`. Daemon framing errors preserve envelope class but serde parser diagnostics may differ from CPython. Connection lifecycle, deadline execution/cancellation, daemon protocol/capability negotiation and production Python bridges remain open. No authority or persistence. |
| B | Partial · `edit-lossless` leaf library and bridge feasibility | A-edit pure request/result contract; no domain store or parser dependency | `rust/noncore/edit-lossless` in isolated branch `codex/ozagia-o2-reducer`, commits `7ca9c23` and `9e6ffb9`, ports the pure leaf model and line operations. Shared line, replacement, snapshot and error fixtures check resulting leaf boundaries, Unicode scalar offsets, line boundaries, empty leaves, range errors, CST records and ordered stats against Python; stable and Rust 1.70 tests (11), Python validator, format, dependency-tree and diff checks pass. Separate PyO3 wheel/facade feasibility is commit `79b45a2` in `codex/ozagia-edit-pyo3-pilot`; its clean combined-wheel install passes shared API/facade checks on CPython 3.12. No production caller or routing. Four-platform package, glibc baseline, supply-chain, app selection, security and tested rollback gates remain; Python stays default. |
| C | Edit transaction and format adapters | A, B, core `config` + `fs`, security/path policy | Port `txn` first, then span/JSON/Markdown/HCL/Python/Rust/YAML adapters by parser feature. Prove confinement, symlink behavior, base-hash check, atomic write, backup/recovery, encoding/newline fidelity, parser-missing refusal and no fallback. Each format is a separately selectable capability. |
| D | Index parser and text-node primitives | A, core `config` + `fs` + process/Git + store read contracts; B/C transaction interfaces only where edits are coupled | Split read-only extraction from edit dispatch. Port bounded text nodes and key/line mapping before optional tag grammars, Rust symbols, SCIP and incremental ingestion. Feature-gate grammars/protobuf; verify unavailable reporting, limits, deterministic graph and cache rebuild. |
| E | Daemon wire codec and client compatibility | A, core config/fs; host identity contract review | Implement protocol codec/client first, retaining Python server and handlers. Differential framing, limits, pipelining, ordering, deadlines and error fixtures. No authority transfer until peer identity, caller-supplied labels, version negotiation and socket permissions are resolved and reviewed. |
| F | Harness tools and runner services | A, core security/process/store/outcomes/work APIs, E's accepted identity/protocol contract | Port pure tool validation/projections, then runner/session/coordinator state machines and process execution. Preserve permission preflight, idempotency, interruption, receipts, recovery, terminal behavior, and one-writer semantics. Keep provider-specific executors behind explicit interfaces. |
| G | Host integrations and adapters | A; E/F for daemon-backed hooks; D for index adapters; C for edit adapters; domain APIs for outcomes/Ocelot | Migrate host hook cores and each Codex/Claude/Kiro/OpenCode adapter independently. Keep Python entry points and configured adapters behind a documented trusted compatibility bridge until replacement ABI, versioning, failure isolation, collision checks, and host-version matrices pass. Outcomes/Ocelot integrations follow their domain authorities, not the hook wave. |
| H | Research domain and services | A, core store/index/outcomes/security APIs; D; external-tool and optional-feature map | Port deterministic graph/provenance and offline transforms first, then fetch/providers, PDF/OCR/media, formula/Lean and MCP surfaces by optional feature. Preserve provenance, bounded input, network opt-in, native-tool absence behavior, data assets and recovery. |
| I | Evaluation and benchmark tooling | A, F tool interfaces and the Rust capabilities under evaluation; H/D as relevant | Port offline fixtures/scorers/reporting before live agent drivers. Keep Python evaluation callable during migration. Differential corpus/version evidence; network/model execution remains explicitly gated; evaluation tools never become production authorities. |
| J | Console service/API and web UI | Accepted APIs from C–H as each route requires; core security/auth/session/store; HTTP contract matrix | Port public routing/auth/API/streams before feature-complete UI. Preserve methods, route precedence, roles/scopes, error/status outcomes, CSP, downloads, event ordering and dynamic surfaces. Leptos/Axum pilots are scaffolds only. Keep Python service and paired Svelte assets selectable until full capability parity and rollback. |
| K | Packaging, installer, updates and retirement | Each released Rust capability plus J and G4-style release gate | Build signed/verified per-platform artifacts with exact assets/features; test clean install, upgrade interruption, data import/export, downgrade/recovery, offline and missing-optional-dependency behavior. Retire Python only after the relevant compatibility window and two release candidates pass. |

Dependency sketch (parallelism is only within a row after shared contracts
are frozen):

```text
core contracts/config/fs ── A ── B ── C ──┐
                               └── D ───────┤
core security/process/store ────────────────┤
                               A ── E ── F ── G
                         D ───────── H ── I  │
                   accepted APIs ──────── J ── K
```

The sketch omits the core-domain edges for readability; the table defines
them. In particular, G integrations are not a single dependency unit: hook
plugins can follow E/F, index/edit extensions follow D/C, and outcomes/Ocelot
must follow their domain APIs.

## First bounded pilot and eventual production slice

P1 may implement the pure `edit-lossless` leaf operations as a standalone Rust
library pilot. `lossless.py` has no eager project imports or I/O, and only its
Python-token constructor loads another module lazily. The pilot can be tested
without project paths, journals, parser installation, a Python bridge, or
write authority. It proves algorithm and contract feasibility only; Python
remains the production implementation and there is no runtime dispatch.

The eventual production package B requires A's versioned request/response,
error and compatibility bridge contract. Then place the Rust leaf behind an
explicit capability/version switch, preserve the Python facade as default,
and retain a proven rollback path before routing production calls to Rust.

This slice is deliberately limited to leaf construction, rendering, and
range replacement, not file application. Its acceptance contract must define
whether offsets count Unicode scalar values or encoded bytes (the current
Python implementation uses Python string indices), preserve exact source
round-trip and error classes/messages where externally observed, and include
versioned request/response fixtures. It must not silently broaden into C:
filesystem writes remain in the existing transaction boundary until C proves
confinement, hash checking, backups and recovery. If the compatibility bridge
requires a new runtime dependency or makes per-capability rollback impossible,
freeze that bridge contract before implementation rather than widening the
slice.

## Execution and compatibility rules

1. Keep Python as the default for each unqualified capability. Select Rust by
   explicit capability/version configuration; never fall back after an
   uncertain mutation result.
2. During coexistence there is one writer for every mutable store. Read-only
   differential comparison may run against fixtures or snapshots; it must not
   issue duplicate live writes.
3. A slice exits only with source-derived contract coverage, differential
   parity, adversarial/security evidence appropriate to its effects, package
   inclusion and clean-install evidence, and a tested return to the prior
   Python implementation. Keep both versions available through the agreed
   compatibility window.
4. Parallel agents may implement disjoint table nodes only after predecessor
   interfaces are frozen and each has an isolated worktree. Console/API
   authority, transaction semantics, shared schemas and release assembly each
   have one integration owner.
5. This document does not close D1 or satisfy G2/G3. The non-core edges are
   proposed and need review against all import/caller sites, dynamic adapters
   and release configurations before production scheduling. P1's isolated
   pilot does not change those gate states.
