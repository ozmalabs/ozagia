# CLI operation effects audit

**D1 source inventory · 2026-12-16. Read-only source review.** This audit
extends [the parser operation inventory](cli-operation-inventory.tsv) and
[positional dispatch routes](cli-dispatch-routes.tsv). It describes what source
inspection established and marks every untraced contract explicitly. No
commands were executed and no tests were run.

## Scope and interpretation

The parser inventory has 354 rows, including entrypoint and intermediate parser
snapshots. A `no-captured-descendant` row is only a candidate leaf: the bounded
help crawl does not prove that the parser is executable, enumerate dynamic
choices, or establish runtime behavior. Canonical leaf membership therefore
remains **unverified** for those rows. Every such candidate retains its
per-operation invocation in the TSV; this document does not silently promote
the heuristic to an authoritative leaf list.

The positional dispatch table contains 30 routes. These are canonical
dispatch-level operations where a selector is present, plus five routing
mechanisms that can reach multiple operations. For unresolved routes, the
explicit `unverified` field below applies separately to operation class,
authorization, effects, output, errors and rollback. CLI invocation itself is
not an authorization check; repository/API checks and host identity must be
traced before claiming an authorization contract.

## Directly traced project operations

Source citations use repository-relative paths and line numbers from the
current checkout.

| Canonical operation | Class | Authorization / gate | Effects | Output | Errors / exit | Rollback |
|---|---|---|---|---|---|---|
| `ozagia project list` | Read | No caller identity gate visible in CLI; owner root defaults via `repo_root()` | Reads registry; archived inclusion is argument-controlled | JSON to stdout; `--json` controls indentation | `ProjectRegistryError` and `ProjectBackupError` print to stderr and return 2; parser errors use argparse behavior | N/A; read-only |
| `ozagia project history` | Read | Same owner-root selection; no identity gate visible | Reads registry history and returns trailing `limit` entries; CLI enforces 1..500 | JSON to stdout | Registry/backup errors return 2; invalid limit invokes parser error | N/A; read-only |
| `ozagia project export` | Read/export | Same owner-root selection; no identity gate visible | Serializes project registry | JSON to stdout | Registry/backup errors return 2 | N/A; read-only |
| `ozagia project backup --verify DIR` | Read/verify | Owner root may be omitted for verify; no identity gate visible | Reads and verifies supplied backup | JSON to stdout | Backup errors return 2; mutually supplied `--output` is parser error | N/A; read-only |
| `ozagia project backup --output DIR` | Write/export | Requires owner root; no identity gate visible in CLI | Creates project-state backup at caller-supplied directory | JSON to stdout | Backup errors return 2; missing output is parser error | No restore/apply operation is implemented by this CLI; recovery/partial-copy semantics remain unverified |
| `ozagia project import --input FILE` | Conditional write/import | `--apply` selects application; no identity gate visible | Reads JSON bundle; `import_projects(..., apply=args.apply)` | JSON result to stdout | File/Unicode/JSON failures are wrapped as `ProjectRegistryError`; registry error returns 2; missing input is parser error | Atomicity and rollback on partial apply unverified |
| `ozagia project add ID --name NAME --repository PATH` | Write | Required CLI arguments; no identity gate visible | Adds project registration, optional state directory | JSON result to stdout | Missing required values are parser errors; registry/backup errors return 2 | Transaction/rollback unverified |
| `ozagia project update ID` | Write | Project ID required; no identity gate visible | Updates supplied name/repository/state-dir/default-state-dir fields | JSON result to stdout | Missing ID parser error; registry/backup errors return 2 | Transaction/rollback unverified |
| `ozagia project archive ID` | Write | Project ID required; no identity gate visible | Archives registry entry | JSON result to stdout | Missing ID parser error; registry/backup errors return 2 | Transaction/rollback unverified |
| `ozagia project restore ID` | Write/state transition | Project ID required; no identity gate visible | Reactivates archived registry entry; this is not project-backup restoration | JSON result to stdout | Missing ID parser error; registry/backup errors return 2 | Transaction/rollback unverified |

Evidence: `src/ozagia/cli.py:2133-2146` performs argv rewrites and selects
delegates/parsers; `src/ozagia/cli.py:2190-2202` dispatches project handling;
`src/ozagia/cli.py:2215-2267` contains project gates, calls, serialization,
and exception-to-exit mapping. The operation implementations are
`src/ozagia/core/project_registry.py:166,268-397` and
`src/ozagia/core/project_backup.py:286-445`. The precise persistence transaction,
filesystem confinement, durability, concurrency and crash behavior are not
established by the CLI branch alone. Backup has create and verify functions;
there is no backup apply/restore function in the traced CLI imports.

## Positional dispatch routes: operation-level disposition

`U` means unverified by static source tracing in this audit. The route inventory
records the current target and a short known-contract hint; those hints do not
prove the listed behavior’s full contract. Source ranges below establish the
dispatch path only, except where the project operations above are explicitly
traced.

| Route(s) from `cli-dispatch-routes.tsv` | Class | Authorization | Effects | Output | Errors / exit | Rollback | Evidence / status |
|---|---|---|---|---|---|---|---|
| `project.list`, `project.history`, `project.add`, `project.update`, `project.archive`, `project.restore`, `project.export`, `project.import`, `project.backup.create`, `project.backup.verify` | Read, write, import/export or backup as individually classified above | CLI caller authorization U | As above; persistence internals U | JSON stdout directly visible | Parser errors plus caught domain errors as above | Only the absence of backup-apply is established; mutation rollback U | `cli.py:2215-2267`; registry and backup locations above |
| `agent-service.serve` | Service lifecycle | U | Starts server and resolves executable per inventory; process/filesystem effects U | U | U | Shutdown/crash recovery U | `src/ozagia/harness/agent_service.py:412,486` and inventory route row; handler flow contract U |
| `agent-service.status`, `agent-service.drain`, `agent-service.resume`, `agent-service.stop`, `agent-service.submit`, `agent-service.session`, `agent-service.cancel`, `agent-service.mesh`, `agent-service.list` | Read, state transition, submission/cancellation, or mesh operation per selector; exact effect class U | U; caller identity and protocol authorization U | U beyond inventory hints | U | U | U | `src/ozagia/harness/agent_service.py:486` establishes entrypoint only; route inventory; operation handler branches and service protocol must be traced |
| `agent-service.tui` | Interactive operation | U | Runs terminal screen; optional session validation is only inventory evidence | Terminal output; exact behavior U | U | U | `agent_service.py:486`; `src/ozagia/harness/terminal_screen.py` must be traced |
| `install.opencode`, `install.claude`, `install.codex`, `install.kiro` | Installer / external configuration write | U | Installer-specific files and side effects U | U | U | U | `cli.py:520` (`_cmd_install`) and integration entrypoints `src/ozagia/integrations/{opencode,claude_code,codex,kiro}/__main__.py`; installer implementations and rollback need separate trace |
| `dispatch.check-iac` | Alias/rewrite to `iac check` | Inherits target operation; U | Prefix rewrite only in router; target effects U | U | U | U | `cli.py:2137-2138` |
| `dispatch.profile-run` | Hidden alias to profile run | Inherits target operation; U | Delegates after adding `run`; target effects U | U | U | U | `cli.py:2139-2140`, `_profile_run_main` at `cli.py:241` |
| `dispatch.delegate` | Router for delegated command families | Per target operation; U | Delegates unchanged remaining argv; target effects U | Target-specific; U | Target-specific; U | Target-specific; U | `cli.py:271-272,2141-2142`; exact delegate set at `DELEGATES` definition, downstream mains not audited here |
| `dispatch.double-dash` | Argument forwarding for agent/relay/process | Inherits selected operation; U | Splits at `--`, forwards trailing argv; downstream effects U | U | U | U | `cli.py:2143-2146,2178-2180` |
| `dispatch.install-extra` | Installer argument forwarding | U | `parse_known_args`, forwards unknown arguments to installer | U | U | U | `cli.py:2147-2149`; `_cmd_install` at `cli.py:520`; target-specific contracts U |

For all rows marked U, “not found in the cited dispatch branch” is not evidence
that no gate, output, error, side effect or recovery exists downstream.

## Parser-candidate operation coverage

The canonical-operation audit cannot be considered complete while the parser
candidate set has not been joined to handler branches. The authoritative input
set is every `no-captured-descendant` row in
`cli-operation-inventory.tsv` (command path and invocation columns). For each
such candidate, the current evidence is:

| Contract dimension | Status for untraced parser candidates |
|---|---|
| Canonical leaf status | **Unverified**; help crawl heuristic only |
| Operation class | **Unverified**; help text and flags do not prove read/write/network/process behavior |
| Authorization and policy gates | **Unverified** |
| Persistent, external, and process effects | **Unverified** |
| Stdout/stderr schema and destination | **Unverified** |
| Error mapping and exit status | **Unverified** |
| Atomicity, rollback, recovery and idempotency | **Unverified** |
| Runtime parity, including aliases and direct module entrypoints | **Unverified** |

This explicit per-candidate disposition applies independently to every matching
row in the TSV; there are no implied family-level passes. Source-level anchors
for the principal root parser and dispatch are `src/ozagia/cli.py:1538-2033`
(parser construction) and `src/ozagia/cli.py:2133-2267` (root dispatch through
project operations). Specialized command modules, dynamic registrations and
their downstream stores were not exhaustively traced in this pass. Parser
snapshot digests and help success are documented in
`command-contract-audit.md`; they are not behavior evidence.

## Migration gate consequence

This audit advances D1 for project commands and records source-backed routing
for positional actions. It does not close operation-level CLI coverage. Before
Rust implementation or cutover for a command family, map every canonical leaf
to its handler and direct callers, then verify effects, authorization, output,
error/exit behavior, and rollback against implementation and runtime evidence.
Keep Python compatibility until those parity and security gates pass. No Rust
implementation is authorized by this inventory-only work.
