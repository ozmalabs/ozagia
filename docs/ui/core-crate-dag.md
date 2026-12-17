# Candidate core crate execution DAG

This is a **provisional dependency plan**, derived from the current Python
module inventory and static import graph. Crate names and edges are candidates,
not approved Rust APIs. D1 is complete as an inventory baseline and G3
authorizes phased implementation; neither establishes behavioral parity or
authorizes cutover. The DAG does not authorize production wiring beyond the
individual ready nodes in `implementation-dag.md`.

## Required boundary refactors

The current assignments contain a seven-crate SCC:
`coordinator`, `index`, `outcomes`, `process`, `review`, `store`, and `work`.
The full edge evidence and import-site classification are in the
[module audit](module-audit.md) and
[module import ledger](core-module-import-edges.tsv). Break the cycle before
creating crates:

1. Introduce `ozagia-contracts` for stable records, errors/failure taxonomy,
   content hashes and protocol/schema values shared across domains.
2. Introduce `ozagia-fs` for bounded reads and path primitives. Move
   `core/bounded_read.py` out of index ownership so process/work can use it
   without depending on index.
3. Keep `ozagia-process` as the narrow Git/process adapter. Index may depend on
   this adapter for repository-shape discovery; process must not call index.
4. Keep persistence primitives in `ozagia-store`, with no dependencies on
   index, outcomes, review or work. Move `DevMemory`, goal/index orchestration,
   project backup, and cross-store registry/instruction workflows into an
   application/facade package above the domain stores.
5. Let `ozagia-outcomes` own outcome transitions. Publish the policy and
   transition API needed by work; move attention projection above outcomes if
   it needs work policy. Do not import private outcomes modules from work.
6. Keep review downstream of index, process and storage interfaces. Pass an
   application-owned graph/read interface instead of constructing `DevMemory`
   inside review code.

The outcomes subtree also has a 12-module internal import SCC. Keep those
modules together initially or resolve their module-level contracts before
splitting that crate.

The [cycle remediation review](crate-cycle-remediation.md) now proposes
ownership/API cuts for every inventoried edge in the seven-crate SCC and the
five module SCCs. It is a design proposal only: dynamic dependencies, outcomes
replay ownership and facade semantics remain unverified. Do not treat the
proposed layers below as accepted or build-validated until those assumptions
are reviewed against callers and compatibility fixtures.

## Candidate package nodes

An edge `A → B` means B cannot start its production port until A's contract is
accepted. Nodes at one level may be developed in parallel only after their
shared interfaces are frozen. This is a proposed order after the refactors
above, not the current import graph.

| Wave | Package or work package | Required predecessors | First exit evidence |
|---|---|---|---|
| 0 | `ozagia-contracts` | — | Versioned stable records, errors, hashes and wire/schema types; no domain or I/O dependencies. |
| 0 | `ozagia-fs` | `ozagia-contracts` | Explicit-root path confinement, bounded reads, symlink policy and platform fixtures; no configuration dependency. |
| 0 | `ozagia-config` | `ozagia-contracts`, `ozagia-fs` for scoped reads | Config/path and ordinary/scoped source-precedence fixtures; TOML section merge; bounded no-follow config reads; then project schema mapping and validation. No target-project imports or ambient environment. |
| 0 | `ozagia-security-policy` | `ozagia-contracts` | Pure principal grant and role projection; default-deny and scope fixtures, no ambient authority. |
| 0 | `ozagia-security-cbor` | `ozagia-contracts` | Strict bounded WebAuthn/COSE CBOR subset; malformed-input and allocation/depth bounds. |
| 0 | `ozagia-security` | `ozagia-contracts`, `ozagia-config`, `ozagia-fs` | Principal/scope/grant and secret boundaries; fail-closed behavior and compatibility fixtures. |
| 1 | `ozagia-process` | `ozagia-contracts`, `ozagia-config`, `ozagia-fs`, `ozagia-security` | Git/process allowlist, timeout, env, cancellation and platform parity. |
| 1 | `ozagia-store` | `ozagia-contracts`, `ozagia-config`, `ozagia-fs`, `ozagia-security` | Per-store schemas, one writer, locking, import/export, backup and crash recovery. |
| 1 | `ozagia-model-api` | `ozagia-contracts`, `ozagia-config`, `ozagia-security` | Request/response schemas, policy, redaction and provider compatibility. |
| 2 | `ozagia-index` | `ozagia-contracts`, `ozagia-config`, `ozagia-fs`, `ozagia-process`, read interfaces from `ozagia-store` | Graph snapshot/keys, parser availability and incremental ingestion parity. |
| 2 | `ozagia-outcomes` | `ozagia-contracts`, `ozagia-config`, `ozagia-store`, `ozagia-security` | Journal transition, signatures, replay, idempotency and recovery parity. |
| 2 | `ozagia-assets` | `ozagia-contracts`, `ozagia-fs`, `ozagia-store` | Asset catalog schema, discovery/path safety and cache recovery. |
| 2 | `ozagia-mesh` | `ozagia-contracts`, `ozagia-config`, `ozagia-store`, `ozagia-security` | Lease/session/mail state, identity mapping, replay and revocation. |
| 3 | `ozagia-work` | `ozagia-contracts`, `ozagia-config`, `ozagia-fs`, `ozagia-process`, `ozagia-store`, public `ozagia-outcomes` API | Work/task state machines, gate policy, receipts, interruption and reconciliation. |
| 3 | `ozagia-review` | `ozagia-contracts`, `ozagia-fs`, `ozagia-process`, read interfaces from `ozagia-store`, `ozagia-index` | Review inputs/findings, deterministic output, subprocess and secret boundaries. |
| 3 | `ozagia-research` | `ozagia-contracts`, `ozagia-config`, `ozagia-fs`, `ozagia-store`, `ozagia-index`, `ozagia-outcomes` | Research schemas, optional formats/providers, provenance and cache/database recovery. |
| 3 | `ozagia-intent` | `ozagia-contracts`, `ozagia-config`, `ozagia-fs`, `ozagia-process`, `ozagia-index`, `ozagia-work` APIs | Scope/patch safety, tool grants and analysis fixtures. |
| 3 | `ozagia-supply-chain` | `ozagia-contracts`, `ozagia-fs`, `ozagia-process`, `ozagia-security`, `ozagia-index` | Lockfile/registry policy, integrity and untrusted input handling. |
| 3 | `ozagia-profile` | `ozagia-contracts`, `ozagia-config`, `ozagia-fs`, `ozagia-store`, `ozagia-index`, `ozagia-outcomes` | Profile input/output formats, privacy and deterministic reports. |
| 3 | `ozagia-report` | `ozagia-contracts`, domain read APIs for report generation | Pure aperture definition validation is implemented as an early leaf contract; full generated output parity must distinguish derived reports from authoritative state. |
| 3 | `ozagia-federation` | `ozagia-contracts`, `ozagia-security`, `ozagia-mesh` | Trust, identity, signed messages and host compatibility. |
| 3 | `ozagia-capabilities` | `ozagia-contracts`, `ozagia-config`, `ozagia-process`, capability/read interfaces | Capability projection freshness and daemon protocol boundary. |
| 3 | `ozagia-graph-engine` | `ozagia-contracts`, `ozagia-security`, `ozagia-index`, read interface from `ozagia-store` | Graph query protocol, principal/scope cache partition, cancellation and async lifecycle. |
| 4 | `ozagia-coordinator` and `ozagia-runner` | Accepted domain APIs above | Session/run orchestration, permissions, process lifecycle and single dispatch. |
| 5 | CLI, daemon, HTTP, MCP, TUI and host surfaces | Coordinator plus the specific domain APIs each surface exposes | Route/command/schema parity, auth scope, packaging and rollback per subsystem. |

The 21 owner labels found in the core inventory are represented above. The
empty `core/__init__.py` is a compatibility marker, not a Rust crate. The
application/facade layer for `DevMemory` and cross-domain workflows is an
additional work package because it does not fit cleanly in the current
21-label candidate map.

The first security implementation is split into `ozagia-security-policy`, a
pure value layer for `Grants` role lookup and projection. Persistent access
registry parsing, locking, auditing and mutation remain in the downstream
`ozagia-security` adapter and retain their writer/recovery gates. This cut
avoids making a pure policy contract depend on filesystem capabilities it does
not use. The strict CBOR codec is another dependency-free security leaf under
`ozagia-security-cbor`; credential and WebAuthn flow integration remains in
the broader security package.

The `ozagia-report` package starts with the pure
`core/apertures.py::validate_aperture` contract at isolated commit
`ozagia-o3-status@193c7498d320176a3684f7b7166d49de9457ac11`. Twenty-nine shared
cases compare normalized values and exact errors to Python. This validator
consumes neither graph nor store APIs. A pure `core/view.py::build_view`
projection over caller-supplied JSON graph data and a validated aperture, plus
the pure timeline date projection `core/view.py::node_dates`, and deterministic
JSON rendering `core/view.py::render_json`, are implemented as contracts before
graph/store source integration;
runtime use still depends on accepted graph/read interfaces. Built-ins,
filesystem discovery, repository override merging, report generation and
route integration remain downstream of their respective accepted
dependencies.

## Gate and parallel work rules

- D1's inventory baseline is complete. The remaining command, route, writer,
  adapter, runtime data and packaging evidence is tracked as hard per-slice
  acceptance gates in [D1 residuals](d1-residual-gates.md).
- G2 remains required for graph-backed writes. G3 authorizes phased migration;
  it does not imply parity or cutover. I4/I5/I6 dependencies from the
  [implementation DAG](implementation-dag.md) remain in force.
- In a future authorized wave, agents may work in parallel only on disjoint
  crates after predecessor contracts are accepted. The application facade,
  API authority and shared renderer remain single-owner integration points.
- Each crate must pass its own parity, security, packaging and rollback gate
  before Python compatibility can be retired for that capability. No dual
  writers for journals or mutable state.

This graph has not been build-validated. The edge table is a source-level
design proposal and still needs review against all 555 Python files, dynamic
imports, runtime calls and non-core package dependencies.

The public `core/view.py::graph_kind` helper is also ported at isolated
checkpoint `codex/ozagia-o6-graph-kind@c4c0af7392fd98d6ddd83bba5215a2913e312cb1`.
Its shared eight-case fixture covers Python-compatible nested-bundle
unwrapping and errors (SHA-256
`fb05f54ec4d4b45584d6012eade5b4401d869541da0f2febcc34ce4c5796ad81`). This
remains classification over caller-supplied JSON, not graph loading or an
outcome/contribution/cost evaluator.
