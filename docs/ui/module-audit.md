# Python module migration audit

Read-only static audit of the current Ozagia checkout. File-level paths and
candidate Rust ownership are in [module-inventory.tsv](module-inventory.tsv).
Direct `core/` module assignments and confidence are in
[core-module-assignments.tsv](core-module-assignments.tsv).
Command entrypoints are in [command-contract-audit.md](command-contract-audit.md),
HTTP surfaces in [interface-matrix.md](interface-matrix.md), and distribution
capabilities in [packaging-audit.md](packaging-audit.md). Principal
persistence and external write paths are in
[state-writer-audit.md](state-writer-audit.md).
This audit classifies migration candidates; it does not establish behavior
parity or authorize Python retirement.

## Coverage

The ledger contains all **555** `*.py` files under `src/ozagia` (526
non-package-marker modules and 29 `__init__.py` package markers). The current
package metadata includes the full `src/ozagia` package, so wheel inclusion
does not distinguish product code from support code. Proposed crate names
remain subject to dependency and API review.

| Source area | Files | Candidate Rust boundary |
|---|---:|---|
| Package root | 56 | CLI, config, security, work/process, console/API, reports, integrations, lifecycle, files, quality, federation, diagnostics; see per-file ledger |
| `core/` | 199 | Store, config, security, work, process, index and intent domains; `deep_review` → review, `outcomes` → outcomes, `profile` → profile |
| `integrations/` | 70 | MCP, Ocelot, outcomes backends, IaC, Ozma SDK, host hooks and per-host adapters |
| `research/` | 55 | Research core with optional network, document, PDF/OCR, semantic and export features |
| `eval/` | 50 | Evaluation and benchmark support; preserve explicit live-agent opt-ins |
| `harness/` | 33 | Coordinator, runner, session, TUI, host-adapter and outcomes boundaries |
| `intent/` | 23 | Intent analysis, planning and process/edit boundaries |
| `edit/` | 16 | Edit transaction, dispatch and format adapters |
| `languages/` | 12 | Language/toolchain support; optional parsers and external servers |
| `deepseek_recipe/` | 10 | Recipe API, CLI, request/response streaming, tokenizer and optional image feature |
| `model_api/` | 9 | Model schemas, policy, project context, edit request and cache |
| `daemon/` | 8 | IPC protocol, lifecycle, jobs and request routing |
| `migration/` | 7 | Migration inventory, tasks, reports and transaction-backed scaffold |
| `index/` | 5 | Text nodes, language tags, Rust symbols and SCIP |
| `brand/` | 2 | Static assets or packaging; runtime ownership unresolved |

## Important contracts found

- The 41 installed command names and targets are listed in `pyproject.toml`;
  this module audit did not capture every command's arguments, output streams,
  exit codes, callers and effects.
- Console HTTP, read-only engine HTTP, newline-framed daemon IPC, MCP stdio,
  LSP subprocess JSON-RPC and host hook protocols are separate compatibility
  surfaces. They need independent protocol and authorization parity evidence.
- State includes JSON/JSONL, SQLite and cache formats. Goal/evidence stores
  have locking and recovery behavior; journals, research stores and daemon jobs
  have separate authorities. A Rust cutover needs one writer per store,
  reproducible import/export, interrupted-write handling and rollback.
- Edit operations cross into target repositories. Preserve authorization,
  preview, base-hash checks, path confinement, atomic replacement and backups.
- Optional parser, language-server, PDF/OCR, semantic, keyring, cloud, image,
  and research capabilities need explicit Rust features or external-tool
  contracts. Missing optional components must keep their current clear/fail
  closed behavior.
- Evaluation and benchmark modules are support capabilities, but several have
  installed commands and can use network, subprocesses, Git or live agents.
  Preserve their opt-in and isolation boundaries.

## D1 status

The path ledger now gives every current source file a candidate Rust target;
there are no unassigned paths. The 135 direct `core/` modules have a separate
[one-row-per-file assignment table](core-module-assignments.tsv) with rationale
and confidence: 98 high, 25 medium, and 12 low. These are proposals, not
approved crate APIs. A follow-up review revised ten previously low-confidence
owners; package markers and some other package trees still need boundary
review, and `brand/` ownership is unresolved. Static file enumeration does
not close D1. Remaining evidence includes:

1. Command-by-command argument, output, exit, caller and side-effect contracts;
   runtime help/registry reconciliation is still needed.
2. Full route × method × role × status, MCP tool-schema and host-protocol
   matrices, including stream revocation and platform behavior. See the
   [MCP boundary audit](mcp-boundary-audit.md); it records registration and
   protocol behavior but lacks a complete per-tool effective schema/effect
   manifest. The [host protocol audit](host-protocol-audit.md) records daemon,
   LSP, hooks, OpenCode, adapters and Ocelot contracts, while qualification,
   peer identity and malformed-frame matrices remain open.
3. Complete reader/writer and authority mapping for every persistent format,
   including indirect writes, locks, backups, recovery and rollback.
4. Per-module import/capability dependencies and explicit product/support
   disposition for shipped evaluation and fixture helpers.
5. Optional dependency and supported-platform mapping, plus runtime checks of
   dynamic adapters and external consumers.

### Low-confidence ownership review integrated

The independent module review changed these candidate owners. The rationale
comes from current responsibilities and consumers; it does not settle API or
dependency direction.

| Module | Revised candidate | Source responsibility |
|---|---|---|
| `core/__init__.py` | No Rust crate; compatibility marker only | Empty package initializer; no implementation responsibility. |
| `core/agent_bridge.py` | `ozagia-coordinator` | Console bridge to agent service and run authorization. |
| `core/assets.py` | `ozagia-assets` | Durable external asset catalog and safe discovery/metadata policy. |
| `core/graph_engine.py` | `ozagia-graph-engine` | Graph query protocol, session cache and async speculation service. |
| `core/library_hints.py` | `ozagia-review` | Changed-symbol/library-first advisory consumed by review, repo scan, CLI and daemon. |
| `core/mesh.py` | `ozagia-mesh` | Local session, lease, mail, link and delegation coordination state. |
| `core/owners.py` | `ozagia-coordinator` | Session ownership policy derived from liveness and Git state. |
| `core/self_graph.py` | `ozagia-capabilities` | System capability projection over declarations, inventory and daemon operations. |
| `core/services.py` | `ozagia-contracts` | Pure shared service contracts; no file, socket or process effects. |
| `core/supply_chain.py` | `ozagia-supply-chain` | Dependency supply-chain analysis exposed by dedicated CLI/MCP surfaces. |

Other reviewed candidates remain in the assignment table with their current
confidence; notably, `core/assets.py`, `graph_engine.py`, `mesh.py`, and
`self_graph.py` introduce domain labels that need explicit API and package
dependency review before Rust workspace construction.

A source-derived crate aggregation is available in
[core-crate-import-edges.tsv](core-crate-import-edges.tsv). Resolving all
`core/` module paths from `module-inventory.tsv` produced 544 import
occurrences across 62 directed crate-owner pairs (22 proposed crate labels);
there are 384 distinct source-module/target-module pairs. That initial
aggregation incorrectly treated the empty `core/__init__.py` compatibility
marker as an implementation crate and included import references to it. The
corrected [module-level edge list](core-module-import-edges.tsv) excludes that
marker: it covers 198 implementation modules, 379 internal import targets,
308 distinct module pairs and 42 directed owner pairs across 21 proposed
crates. An earlier paragraph in this audit stated 377 edges without a
reproducible extraction method; that figure is retired. The current 379-target
count was independently reproduced using the documented module resolution
rule. Dynamic imports, runtime calls and public API dependencies are not
represented.

At the proposed crate-label level, the static graph has a strongly connected
component across `ozagia-coordinator`, `ozagia-index`, `ozagia-outcomes`,
`ozagia-process`, `ozagia-review`, `ozagia-store`, and `ozagia-work`. For
example, store imports index, outcomes, review and work; those domains also
import back into store or index. These labels are candidates, not finalized Rust crates, so the cycle is
a boundary warning rather than proof that Rust cannot compile the design.
Before assigning implementation order, inspect module-level edges and split
shared contracts or adjust ownership until the crate DAG is acyclic.

The detailed cycle review classifies important candidate edges as follows:

| Proposed edge | Current imports | Boundary implication |
|---|---|---|
| coordinator → outcomes | `agent_bridge` imports outcome errors, project registration, quota helpers and `OutcomeStore` at module load | Keep coordinator downstream; expose a narrow outcomes API instead of private store details. |
| outcomes → work | `attention` lazily imports `auto_gates` | Move attention projection above outcomes or depend on a small gate-policy interface. |
| work → outcomes | `auto_gates` imports effects, gates, records, workspace and store at module load | Outcomes should own transitions behind a public policy API, or auto-gating belongs in an application service. |
| review → store | Review paths lazily construct `DevMemory`; Ocelot review also reads keys | Pass an application-owned graph/read interface; keep review downstream. |
| review → index/process | Review lazily uses index services and imports Git safety at module load | Keep index downstream as a dependency; process may expose narrow Git-safety primitives. |
| store → work/review/index | Goal/working-set code lazily imports failure taxonomy and repo-review data; `DevMemory`, goals and reingest call index services | Move orchestration/facade above persistence; put stable failure classes and hashes in contracts. |
| store → outcomes | Instruction store, project backup and project registry import outcomes records/errors/locks/registration types at module load | Put shared types in contracts; keep cross-store backup/registry workflows in application services. |
| index → store/process | Inventory imports `content_hash`; repo-shape imports Git execution helpers | Move hash contracts to foundations; allow a narrow process adapter for Git-backed discovery. |
| process → index | Four process modules import `bounded_read` | Move bounded reads to the `fs` foundation so process does not depend on index. |

The review found no listed cycle edge that disappears merely as a type-only
import. Some calls are lazy, but Rust still needs a valid one-way API graph.

The corrected module graph also has five cyclic components: a 12-module
outcomes component (`calendar_events`, `calendar_notifications`,
`consultations`, `effects`, `expertise`, `portable_checkpoint`, `quota`,
`state`, `store`, `telemetry_membership`, `telemetry_queue`, `worker`) and
two-module cycles `repo_map`/`search`, `adapter_state`/`memory`,
`expertise_package`/`expertise_package_signing`, and `goals`/`working_set`.
These are direct static import cycles and require source-level API ownership
review before crate extraction; lazy imports, type-only dependencies and
shared state responsibilities need separate classification.

### Candidate dependency order after boundary changes

The import review classifies several SCC edges as broad runtime dependencies
and several as lazy orchestration calls. Lazy calls still require an acyclic
Rust API. Candidate changes are:

- Create a small `contracts` crate for stable records, failure classes,
  content hashes and wire/schema types; move bounded filesystem reads into an
  `fs` crate. This removes utility dependencies currently assigned to store,
  index and work.
- Keep Git/process execution behind a narrow process adapter. Index may depend
  on that adapter for repository-shape discovery; process should use `fs`
  rather than import index for bounded reads.
- Keep persistence primitives below domain workflows. Move `DevMemory`,
  project backup, instruction/registry composition and goal orchestration into
  an application/facade layer instead of letting store depend on index,
  outcomes, review and work.
- Let outcomes own outcome transitions through a narrow public API. Move
  attention projection or auto-gating to an application layer if it requires
  work policy; do not have foundational store or work modules depend on
  private outcomes modules.
- Keep review downstream of index/process/storage interfaces. Pass an
  application-owned graph interface instead of constructing `DevMemory` from
  review code.

A candidate sequence is `contracts/config/fs` → process/Git → index and
storage primitives → outcomes → review and work (parallel) → application,
coordinator and `DevMemory` facade → CLI/HTTP/MCP/TUI/integrations. This order
depends on those ownership changes; it is not yet an accepted crate DAG. Keep
the outcomes 12-module SCC together or resolve its imports before ordering
outcomes internals. See the [full source classification](core-module-import-edges.tsv).

Accordingly D1 remains open and downstream implementation gates remain
unchanged. Do not use this static audit as evidence of migration parity.

## Audit basis

Five parallel read-only package audits covered core/brand, root modules and
integrations, research/eval/recipe, harness/intent/edit/model API/daemon, and
index/languages/migration. Separate audits covered interfaces, CLI entrypoints
and persistence writers. Findings describe current source and metadata; no
tests or live host workflows were run for these audits.
