# Ozagia Rust migration inventory · initial map

[DAG](implementation-dag.md) · [Audit procedure](inventory-audit.md) · [Rust target](migration.md) · [Current repository layout](../../AGENTS.md)

**Purpose:** inventory migration units and their boundaries before replacing implementations. This is a static map from the current repository and `pyproject.toml`; it is **not a complete module/route/data-flow inventory** and does not certify parity. Existing uncommitted Python, Svelte and generated-asset changes are user work and remain untouched. Subagents add isolated Rust pilots only; no broad Python rewrite.

The repository currently packages Python `ozagia` with a standard-library core, optional extras, a Svelte/Vite browser app, generated web assets, curses coordinator and multiple integrations. Rust migration target is an application workspace with explicit crate boundaries; Python may remain only as versioned compatibility for capabilities not yet retired.

| Capability | Current Python/source boundary | Rust target unit | First verification / compatibility seam | Priority |
|---|---|---|---|---|
| CLI and package entry | `src/ozagia/__main__.py`, `cli.py`, 41 installed scripts in `pyproject.toml:81–123` | `ozagia-cli` + application subcommands | Map every name, args, stdout/stderr, exit, side effect and consumer; aliases until parity | P0 inventory |
| Config, project registry, paths | `config.py`, `adapters.py`, project roots/state dir | `ozagia-config` plus a dependency-light `ozagia-fs` candidate for bounded reads/path primitives | Config fixtures, path confinement, no target-project imports | P0 |
| Persistence and journal | `core/memory.py`; `harness/session.py` journals; native transcripts/summaries; OpenCode logs; goals/tasks, jobs, outcomes, research/cache | `ozagia-store` + versioned migrations | Enumerate formats, each reader/writer/authority, backup/import/export; single writer | P0 |
| HTTP routing/API | `console.py`; `web/src/lib/api.ts`; page/static/unknown/download/stream handling | Axum gateway + typed Rust API | Route/method/status × role/auth matrix; origin, SSE, errors and request-ID parity | P0 |
| [Ozma SDK integration](ozma-integration.md) | Console, `engine_http.py`, `integrations/ozma`, existing CLI, MCP and application views | `ozma-interaction` types + Ozagia Rust service and host adapters | O1–O4; verify 16 bound routes and explicitly disposition 53 residual method/path pairs, repository context, inference and UI trace | P0 |
| Identity and security gates | OIDC, cookies, access, WebAuthn, CSRF, rate limits, secrets, assurance | `ozagia-auth` + `ozagia-security` | Token/OIDC/step-up/expiry/origin/secrets/grant boundary tests | P0 |
| Web application and Ozma UI projection | `web/src`, `web/e2e`, generated `console_web/`; SDK application-interaction, web-service, webmcp and Widget IR | Shared Rust application/reducer + Leptos; optional Widget IR adapter | SDK task contract; hints remain non-authoritative; portable routes first; legacy fields retained; WebMCP optional and distinct from MCP | P1 |
| TUI workspace and terminal graph | `harness/terminal.py`, `terminal_screen.py`, `terminal_layout.py`, `terminal_workspace.py`; SDK terminal graph profile | Shared Rust reducer + Ratatui; optional terminal graph adapter | Presentation/access/resize/style semantics; PTY 80/52/34 columns, restoration; report unsupported profile clauses | P1 |
| Coordinator/session/execution | `harness/` workflows, admission, review, reports, session/native/runner; `agent_bridge.py` | `ozagia-coordinator`, `ozagia-runner` | Stub protocol, process lifecycle, state writers, permissions/cancel and single dispatch | P0 security |
| Shared contracts | Stable records, failure taxonomy, hashes and wire/schema types currently imported across store/index/work/outcomes/process | Candidate `ozagia-contracts` | Freeze versioned public APIs before implementing dependent crates; no shared private-module imports | P0 dependency foundation |
| Graph query service and capability projection | `core/graph_engine.py`, `core/self_graph.py`; HTTP and MCP consumers | Candidate `ozagia-graph-engine`, `ozagia-capabilities` over index/config/contracts | Session/cache authorization, protocol boundaries, capability freshness and daemon dependency direction | P0; candidate boundaries require import-graph review |
| Asset catalog and local mesh coordination | `core/assets.py`, `core/mesh.py`, Ozma bridge and mesh consumers | Candidate `ozagia-assets`, `ozagia-mesh` | Durable state authority, lease/session recovery, host identity and external asset path confinement | P0 security; candidate boundaries require import-graph review |
| Model API/providers | `model_api/` schema, negotiation, policy, project/edit/errors/cache; provider config | `ozagia-model-api` + optional provider crates | Request/response schema, provider auth/policy, cache ownership and redaction | P0 |
| Work/process management | goal/task/library/preflight/process/jobs commands; `task_specs/`, `process_specs/`, daemon | `ozagia-work`, `ozagia-process` | State machine, DAG rules, format and journal writer contract | P0 |
| Host integrations/extensions | OpenCode, Codex, Ocelot, MCP, LSP, hooks, editor adapters, federation/mesh/relay | Rust host adapters and protocol crates | Host file edits, protocol/version, grants, installer update/rollback, trust | P1 |
| Security, secrets, supply chain, outcomes | access/security/secrets/supply-chain commands, `core/supply_chain.py`, signed outcomes | `ozagia-security`, `ozagia-supply-chain`, `ozagia-outcomes` | Trust roots, verification/signature formats, backend and redaction parity | P0 safety |
| Edit transactions | `edit/txn.py`, dispatch, language/CST and format adapters | `ozagia-edit` transaction API + optional parser crates | Atomic writes, base hashes, backups, preview, optional-dependency parity | P0 safety |
| Intent/repository analysis | `intent/` search, impact, paths, patch checks, shell/filesystem, ledger | `ozagia-intent` | Path/patch safety, tool grant, analysis fixtures | P1 |
| Index, languages and derived graph | `index/`, core symbol/API relations, repo maps/search/projections, `languages/`, SCIP/tree-sitter | `ozagia-index` + feature-gated parsers | Ingestion, graph schemas/freshness, supported languages and absent parser behavior | P1 |
| LSP bridge | `lsp.py` | Rust LSP client/bridge crate | Framing, lifecycle and optional server tests | P2 |
| Research | 55-file `research/`: readers/PDF/Markdown, retrieval, screening, review, citations, contradictions, formulas, MCP/service | `ozagia-research` + opt-in format/provider features | Provenance, network boundary, format and missing-extra fixtures | P1 |
| Profile/view/report | `core/profile/`, status, overview, profile and HTML views | `ozagia-profile`, `ozagia-report` | Generated artifact vs authoritative state; output fixtures | P2 |
| Daemon/jobs/maintenance | `daemon/`, `jobs.py`, install/update and process helpers | `ozagia-daemon` + maintenance | Ownership, locks, restart, signals and restore | P1 |
| Eval and testing | `eval/`, `tests/`, browser E2E, benchmarks | Rust unit/integration/PTY + cross-runtime fixture runner | Preserve Python compatibility suite until retired; comparative results | P1 |
| Distribution | `pyproject.toml`, wheel data, `console_web` embedded assets | Rust binaries/assets for supported platforms; installer decision unresolved | Wheel/sdist/installer matrix, signed artifacts, core-only transitional package | P0 blocker |

## CLI and optional dependency inventory

`tomllib` parsing of this checkout’s `pyproject.toml` reports **41** `[project.scripts]` entries. These are compatibility contracts, not standalone binaries. Families include root CLI, memory/status/settings/tasks, research, edit/review/symbols, supply-chain/toolchain/languages, repository/worktree/files, Ocelot/MCP, console, and eval/benchmark/recipe. Map each name, args, outputs, exit code, side effect and consumer; other uninstalled scripts need separate inspection.

Declared extras (`pyproject.toml:24–79`) include tree-sitter, LSP and per-language `lang-*`; OpenAPI/IaC/edit YAML/HCL; research, keyring, outcomes signing/host, site, AWS; aggregate `all`/`dev`; and task extras PDF/OCR/image/Office/media/data/eval. `all` is not their union. System executables (language servers, OCR/media) are separate. Map each to Rust feature/crate or external tool, install boundary and missing-capability behavior; never bundle all into core by default.

Also map hosted-provider policy, instruction schemas, certificates, TOML/JSONL/YAML/HCL/Markdown/source/PDF/Office/image/media/eval formats and their lossless/unknown-field semantics, scanners, build integrity, benchmark datasets, updates, logging/redaction and Windows process/socket behavior.

## Migration contract per unit

For every row, record: public entrypoints and consumers; reads, writes and single authoritative writer; schema/protocol; roles and capabilities; optional dependencies; persistent data conversion; platform matrix; golden fixtures; parity evidence; compatibility lifetime; downgrade procedure. A source file is not a migration unit if another module shares its schema or writes. Use versioned domain APIs, not Python emulation embedded in Rust or broad transpilation.

### Data and coexistence

1. Snapshot/backup the current state formats and enumerate every writer before changing persistence.
2. Rust reads legacy data without destructive conversion first. Import/export and checksums must be reproducible.
3. For each cutover, exactly one implementation owns writes. Route old clients through the Rust authority or keep the previous whole release; never dual-write journals.
4. Preserve request IDs, evidence provenance, gate receipts, revisions and backups. Unknown fields survive round trips where compatibility requires.
5. Retire Python capability-by-capability only after read/write parity, adversarial tests, clean package install, rollback and compatibility-window evidence.

## Inventory gaps blocking broad migration

- A source scan in this checkout found **555 Python package modules** under `src/ozagia` and 29 `__init__.py` package markers. Map every module or document an explicit grouping/exclusion with rationale; package-family rows alone are not complete.
- No audited list yet of every route, status code, role/scope rule, event type or client request.
- No canonical catalog of all journal/database formats and current writer processes.
- Supported OS/architecture and pip/wheel/sdist/system package policy not settled for Rust runtime.
- Optional parser, LSP, OpenCode/MCP and research-provider compatibility matrix not reconciled.
- No complete module-by-module parity map or system performance/footprint baseline.
- Intent, model API, goals/process specs, security/outcomes, federation, profiles, editor hooks, package scripts and every state writer still need per-operation contracts.

Resolve these in D1 before delegating subsystem rewrites. Use the [audit procedure](inventory-audit.md). The three isolated pilots do not close these inventory gaps.
