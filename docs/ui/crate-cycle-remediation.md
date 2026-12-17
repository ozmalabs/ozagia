# Proposed core crate cycle remediation

This is a source-level ownership proposal for the cycles enumerated by
[core-crate-dag.md](core-crate-dag.md) and
[module-audit.md](module-audit.md). The edge evidence is from the corrected
[module import ledger](core-module-import-edges.tsv), whose line numbers below
are ledger rows (not source line numbers); each row preserves the source module,
target module and source line(s). Source module names resolve under
`src/ozagia/core/`. This document proposes interfaces only. It does not assert
that the resulting Rust workspace has been built or that dynamic/runtime
dependencies have been exhausted.

## Ownership rules that remove the seven-label SCC

Use one-way foundational ownership and put composition above domain packages:

1. `contracts` owns dependency-free records and error/value types: content
   digest, graph key, failure kind, outcome record/event envelope, project
   reference, and stable workflow/gate inputs. It owns no persistence,
   project scan, Git, or policy execution.
2. `fs` owns bounded reads, confined paths, and file metadata. `process` may
   call `fs`; it may not call index. `index` may call `process` through a
   Git/repository-discovery port.
3. `store` owns only independent persistence primitives and schema-specific
   serializers. It accepts/returns contract values and exposes narrow
   read/write ports. It does not open `DevMemory`, compute a repo map, run a
   review, choose work policy, or coordinate another store.
4. `index` owns graph keys, repo map, search, symbol graph and ingestion
   algorithms. The application supplies graph snapshots/readers; index does
   not depend on `DevMemory` as a facade.
5. `outcomes` owns journal replay and legal state transitions. Its public
   API accepts contract command values and returns transition/read results;
   neither work nor application code reaches into its journal implementation.
6. `work` owns task and gate policy and depends on the public outcomes
   transition port. Outcomes does not depend on work. Attention projection
   that combines outcome state with gate policy belongs in application.
7. `review` depends on index/process/read ports. An application-provided
   `GraphRead`/`ReviewInput` supplies the snapshot and immutable keys. Review
   never constructs `DevMemory` or writes its persistence.
8. `coordinator` and an `application` facade compose stores, index,
   outcomes, work, review and process. Move `DevMemory`, project backup,
   instruction/registry composition, goal evaluation and cross-domain
   orchestration here. Coordinator may depend on outcomes' public command
   API, never its private store, quota, or workspace modules.

Suggested stable interfaces (names illustrative):

```text
contracts: ContentDigest, GraphKey, FailureKind, ProjectRef,
           OutcomeCommand, OutcomeRecord, OutcomeSnapshot, GateInput
fs:        ConfinedRoot, BoundedRead, FileStamp
process:   GitRepositoryPort, ProcessRequest, ProcessResult
store:     GraphSnapshotReader, StateRepository<T>, ProjectRegistryPort
index:     IndexSnapshot, GraphRead, RepoMapQuery, CodeSearchQuery
outcomes:  OutcomeJournal::append(command) -> TransitionReceipt
           OutcomeReader::snapshot(intent) -> OutcomeSnapshot
work:      GatePolicy::evaluate(GateInput) -> GateDecision
review:    ReviewInput { snapshot, diff, repository facts }
application: MemoryFacade, GoalService, ProjectBackupService,
             AttentionProjection, AgentCoordinator
```

`OutcomeCommand` should be a stable, versioned command envelope, not a generic
escape hatch around validation. Journal-specific validation, event ordering,
idempotency, locking, replay and recovery remain exclusively in outcomes.
Similarly `StateRepository<T>` is an architectural boundary, not a mandate to
make every store generic; concrete stores should expose schema-specific
interfaces and preserve single-writer ownership.

## Seven-label crate SCC: edge-by-edge disposition

Every currently inventoried cross-label edge inside the SCC is listed below.
The first column is source label/module → target label/module. The final column
gives the imported source lines recorded in `core-module-import-edges.tsv`.

| Current edge | Proposed disposition / API cut | Source evidence (`src/ozagia/core/`) |
|---|---|---|
| coordinator `agent_bridge` → outcomes `errors`, `project_workspace`, `quota`, `store` | Use contract failure values, `ProjectRef`/registration port, public `OutcomeAdmission`, and `OutcomeJournal`/`OutcomeReader`; coordinator never constructs private outcomes storage. | `agent_bridge.py:54-57` |
| outcomes `attention` → work `auto_gates` | Move cross-domain attention projection to application; outcomes owns raw view, work owns gate policy. | `attention.py:43` |
| work `auto_gates` → outcomes `effects`, `errors`, `gates`, `project_workspace`, `records`, `store` | Consume contract inputs/results and a public transition API; work owns gate policy, outcomes validates and journals decisions. | `auto_gates.py:41-46` |
| review `code_review` → store `memory` | Application supplies immutable `GraphRead` or `ReviewInput`; review does not construct `DevMemory`. | `code_review.py:928` |
| work `critical_path` → store `contracts` | Move graph key/contract values to dependency-free contracts; ownership of foundation values must not sit in store. | `critical_path.py:67` |
| review `deep_review` local advisories → index `manifests` | Index exports a small immutable `ManifestRead`; review consumes facts through that API. | `deep_review/analyzers/local_advisories.py:97` |
| review `deep_review` orchestrator → process `git_safety` | Consume narrow `GitRepositoryPort`/safe-diff values; no process↔review callback. | `deep_review/orchestrator.py:16` |
| store `goals` → work `failures` | Move stable failure classes to contracts; goal evaluation orchestration moves to application. | `goals.py:1274` |
| store `goals` → index `ops_graph`, `repo_map`, `symbol_graph` | `GoalService` above store resolves graph criteria through `GraphRead`; goal persistence stores records only. | `goals.py:1498,1104,1105` |
| store `goals` → review `repo_review` | Application evaluates review-resolved criteria through `ReviewRead`; persistence stores criterion result only. | `goals.py:657,798,826,843,1130,1415,1467,1815` |
| store `instruction_store` → outcomes `outcomes`, `errors` | Application workflow composes the independent stores; common failure values live in contracts. | `instruction_store.py:48-49` |
| index `inventory` → store `contracts` | Move content hash and stable graph values to foundational contracts (current ownership is backwards for a foundation). | `inventory.py:34` |
| store `memory` → index `architecture`, `bounded_read`, `infra_discovery`, `repo_map`, `search`, `symbol_graph` | Move `DevMemory` facade and orchestration to application; index exposes snapshots/query APIs; bounded read moves to `fs`. | `memory.py:78,2439,3671,3724,3741,3956,3979` |
| store `memory` → coordinator `owners` | Coordinator/application computes ownership and passes `OwnerSnapshot`; store does not call coordinator. | `memory.py:4256` |
| review `ocelot_code` → store `keys`, `memory` | Inject graph read and stable key values in review input; specialized review does not construct the memory facade. | `ocelot_code.py:892,1003` |
| outcomes `expertise_package`, `expertise_package_signing`, `state`, `telemetry_baseline`, `telemetry_membership` → store `contracts` | Move canonical digest/JSON and stable schema/identity values to dependency-free contracts; never let contracts depend on stores. | `outcomes/expertise_package.py:15`; `outcomes/expertise_package_signing.py:15`; `outcomes/state.py:17`; `outcomes/telemetry_baseline.py:21`; `outcomes/telemetry_membership.py:17` |
| outcomes `telemetry_baseline` → store `evidence_store` | Move telemetry/evidence coordination to application over an evidence port. | `outcomes/telemetry_baseline.py:22` |
| process `process_discovery`, `process_interop`, `process_organisation`, `process_platform` → index `bounded_read` | Replace all four dependencies with `fs::BoundedRead`. | `process_discovery.py:40`; `process_interop.py:26`; `process_organisation.py:68`; `process_platform.py:10` |
| store `project_backup` → outcomes `store` | Backup orchestration belongs above domains and calls each owner's export/snapshot API. | `project_backup.py:19` |
| store `project_registry` → outcomes `project_workspace` | Application composes registry and workspace lifecycle ports around `ProjectRef`. | `project_registry.py:22` |
| store `reingest` → index `infra_discovery` | Move reingest orchestration to application/index ingestion service; persistence exposes snapshots only. | `reingest.py:644,1068,1246` |
| review `repo_review` → index `architecture`, `ops_graph`, `repo_map` | Index generates immutable facts in `ReviewInput`; review does not query/construct index services. | `repo_review.py:1050,1889,1051` |
| review `repo_review` → store `fingerprint`, `memory` | Fingerprint primitive moves to contracts/fs and `GraphRead` is injected. | `repo_review.py:2691,577` |
| index `repo_shape` → process `git_safety` | Index calls a narrow process `GitRepositoryPort`; process does not call index. | `repo_shape.py:48` |
| work `task_exec`, `task_preflight`, `tasks` → store `memory` | Application injects graph and state ports; task policy consumes snapshots, not `DevMemory`. | `task_exec.py:1042`; `task_preflight.py:1429,1563,2125`; `tasks.py:1771` |
| work `task_profile` → store `contracts` | Move shared profile values/schema to foundational contracts. | `task_profile.py:48` |
| work `testing` → store `keys`, `memory` | Use contract graph keys and injected graph/test-record readers. | `testing.py:642,579` |
| store `working_set` → work `failures` | Move shared failure taxonomy to contracts. | `working_set.py:684,1182,1203` |

The ledger contains additional within-label edges, which do not contribute to
this seven-label SCC. This list includes each currently inventoried
cross-label edge among the seven labels; if the ledger changes, regenerate
this table before treating the order below as current.

## Five module SCCs: concrete cuts

The SCC edges below are direct import edges. A type-only import is not a Rust
cycle solution: ownership of the referenced type and the callable direction
must change.

| Module cycle and exact edges | Source evidence | Proposed ownership/API | Cycle removed |
|---|---|---|---|
| `repo_map` → `search`; `search` → `repo_map` | `repo_map.py:965`, `search.py:38`. `search.py` imports `MAX_FILE_BYTES`, `_index_workers`, `graph_prior`, `update_tag_cache`. | Put shared limits and worker policy in `index_support` (or index crate private module). Make repo-map own tag-cache extraction and graph-prior calculation. Search calls an injected `TagCacheReader` and `GraphPrior` query API; repo-map must not call search. The import at `repo_map.py:965` is moved to an application-level combined query that invokes map then search, or removed if only search-facing convenience. | One-way `search → repo_map` (or both depend on support); remove repo-map's reverse call. No index crate cycle remains. |
| `adapter_state` → `memory`; `memory` → `adapter_state` | `adapter_state.py:37`, `memory.py:1820`. `adapter_state.matches`/watch helpers call private memory glob/state/path helpers; memory imports overlay reconciliation API. | Extract pure `GlobSet`, `StatePath`, and `Overlay`/`AdapterSnapshot` values to a narrow `index_support`/`store`-neutral module. Adapter state transforms snapshot values only; memory orchestrator loads state and invokes adapter reconciliation. Replace private `_glob_regex`, `state_rel`, `_skipped` access with explicit `GlobMatcher`/`ProjectLayout` inputs. | `memory` may depend on adapter-state data transform, but adapter_state has no dependency on memory; or both depend on support types only. |
| `expertise_package` → `expertise_package_signing`; reverse edge | `outcomes/expertise_package.py:253`, `outcomes/expertise_package_signing.py:18`. Package imports signature validation/attachment helper; signing imports package maximum size and validator. | Package layer owns `PackageEnvelope`, `MAX_PACKAGE_BYTES`, canonical validation and digest. Signing layer depends on package validation and returns a detached `SignatureEnvelope`; package layer must not invoke signing. Put signature attachment/verification orchestration in outcomes application/API facade. | `expertise_package_signing → expertise_package` only. |
| `goals` → `working_set`; reverse edge | `goals.py:1090,1218`, `working_set.py:1631`. Goal descriptions and working-set brief/hints cross-reference durable goal functions. | Store owns `GoalRecord` and CRUD; working-set owns session brief and test record. Extract `GoalRead`/`GoalSummary` contract. Application `GoalService` composes criteria evaluation and `WorkingSetRenderer` receives a bounded list of summaries. Store must not import renderer; renderer reads through `GoalRead` port. | `working_set → GoalRead` if kept as consumer, with goal persistence below; no `goals → working_set`. Better: both consume contracts, application composes them. |
| 12-module outcomes SCC | The participating internal edges are enumerated in the following outcomes edge table; key back edges include `calendar_events → store/worker`, `state → calendar_notifications/consultations/expertise/checkpoint/quota/telemetry_membership`, `store → expertise/checkpoint/quota/worker`, and `worker → effects/expertise/checkpoint/store`. | Keep outcomes as one Rust crate initially, but break module ownership cycles: (a) extract pure `OutcomeRecord`, `OutcomeKind`, workflow/protocol validation inputs and error enums into `outcome_contracts` under `contracts`; (b) make `OutcomeState::apply(record)` the sole replay dispatcher, with subordinate projection functions owned below the dispatcher and no reverse import from state into feature facades; (c) move calendar notification scheduling, telemetry membership/queue orchestration, portable checkpoint import/export, and expertise package orchestration to application adapters over `OutcomeReader`/`OutcomeJournal`; (d) store depends on state replay and pure transition handlers, while feature modules depend only on `OutcomeCommand` and projection/read values. | At module level: one direction `commands/feature adapters → journal API → state replay → pure projections`; no feature module calls back into store. If current state replay requires feature-specific validators/projections, retain one internal engine boundary until contracts are explicit; do not claim an acyclic module DAG until all listed internal edges are reassigned. |

### Outcomes SCC edge ledger

For traceability, the internal cycle-bearing imports (not every acyclic
outcomes import) are:

| From → to | Source line(s) in `src/ozagia/core/outcomes/` |
|---|---|
| `calendar_events → state, store, worker` | `calendar_events.py:21,20,1065` |
| `calendar_notifications → calendar_events, store` | `calendar_notifications.py:62,163; 9` |
| `consultations → state, store` | `consultations.py:418,554; 26` |
| `effects → state, store` | `effects.py:54,55` |
| `expertise → state, store, worker` | `expertise.py:607,21,564` |
| `portable_checkpoint → store, worker` | `portable_checkpoint.py:21,331,486,667; 646` |
| `quota → state, store` | `quota.py:27; 28,296,372` |
| `state → calendar_notifications, consultations, expertise, portable_checkpoint, quota, telemetry_membership` | `state.py:416,802,2634,2942,2945,2948,2953,2958,2963,21,2623,2971` |
| `store → expertise, portable_checkpoint, quota, state, worker` | `store.py:2090; 1876,2389,4310,4342,4347,4352,4357; 2081,3731; 37; 3915,4072` |
| `telemetry_membership → store, telemetry_queue` | `telemetry_membership.py:225,346,405; 20` |
| `telemetry_queue → store` | `telemetry_queue.py:180,341` |
| `worker → effects, expertise, portable_checkpoint, store` | `worker.py:15,243,387,330,17,349` |

The SCC membership includes all 12 names listed in `module-audit.md`; this
edge table focuses on edges that participate in the cyclic component. It is
not a proposal to move journal authority out of outcomes.

## Acyclic dependency order after these cuts

Arrows in the allowed-dependencies column mean “may depend on” (the opposite
convention from the wave table in `core-crate-dag.md`). Proposed topological
layers:

| Layer | Packages / modules | Allowed dependencies |
|---|---|---|
| A | contracts, config | standard library only; config may consume contract path/value types |
| B | fs, security | contracts, config |
| C | process | contracts, config, fs, security |
| D | store primitives, model API | contracts, config, fs, security |
| E | index; outcomes journal engine | contracts, config, fs; index may use process and store read ports; outcomes may use store primitives only where store does not import outcomes |
| F | review; work; assets, mesh and other domain packages | their direct foundations; review consumes index/process/read ports; work consumes outcomes public command/query API |
| G | application services and `DevMemory` facade | any accepted domain API; owns cross-domain goals, backup, reingest, instruction/registry workflows, attention projection and review input construction |
| H | coordinator/runner | application and domain APIs; coordinator owns dispatch, not domain persistence |
| I | CLI, daemon, HTTP, MCP, TUI and integrations | coordinator plus explicitly exposed domain APIs |

This ordering depends on three specific constraints: `store` has no domain
imports; `outcomes` has no dependency on `work`; `application` is the sole
cross-domain composition layer. `index → process` is permitted only through
the process port, while `process → fs` replaces all four bounded-read edges.
With those constraints, the seven-label SCC reduces to the one-way dependency
paths: `review` depends on `index` and `process`; `index` may depend on
`process` and a read-only `store` port; `outcomes` may depend on `store`, and
`work` may depend on `outcomes`; domain packages flow upward to application,
then coordinator and surfaces. No return edges are allowed.

## Unresolved assumptions / validation required

- Ledger evidence is syntactic import evidence. Dynamic imports, callbacks,
  runtime service lookups, non-core imports and serialized/public API
  compatibility still require review.
- The exact division between `contracts`, `outcome_contracts`, and
  `index_support` needs API and schema review. Types must not acquire filesystem
  or domain-policy behavior merely to reduce imports.
- `DevMemory` currently combines persistent graph state, ingestion, queries,
  configuration and session-adjacent behavior. Its facade split must preserve
  single-writer semantics, cache invalidation, graph freshness and legacy
  call/exception behavior.
- Goal criteria currently consult graph, test, review and working-set evidence.
  The proposed `GoalService` must preserve stale/unknown semantics and avoid
  changing criterion authority.
- Outcomes is a very large journal/state machine. Extracting its 12-module SCC
  into separate crates before defining replay, validation, idempotency and
  transaction boundaries would be unsafe. A single crate is acceptable; an
  internal acyclic module design still needs full edge-by-edge mapping beyond
  the cycle-bearing imports shown here.
- The listed outcomes edges from state into feature modules may represent
  replay dispatch, not accidental coupling. The proposal assumes dispatch can
  be inverted to state-owned registration/dispatch or shared pure projections;
  verify event compatibility and exhaustive replay before implementation.
- Package signing depends on the optional crypto extra; keep cryptographic
  APIs optional and preserve fail-closed validation without making
  `contracts` depend on that extra.
- Git safety and repository-shape behavior must preserve subprocess policy,
  timeout, cancellation and hostile-repository handling at the new process
  port.
- The core crate DAG remains provisional. No Rust was written and no build,
  tests, dynamic dependency scan, or runtime parity check was performed for
  this proposal.
