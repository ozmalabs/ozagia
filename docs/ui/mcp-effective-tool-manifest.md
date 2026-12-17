# MCP effective tool manifest (D1 source inventory)

Static source reconciliation of names, schema definition sites, registration
conditions, dispatch handlers, likely effects and authorization. This is not a
runtime `tools/list` capture. “Likely” effects describe source paths reached by
the handler; indirect service behavior and exact filesystem boundaries remain
unverified where stated. No tests or runtime commands were run.

## Effective registration rules

| Surface | Registration and condition | Handler/schema source | Effect and authorization summary |
|---|---|---|---|
| `engine` | `DevMemoryServer.__init__`, `server.py:1578-1589`; requires memory; all modes accepted; returns early. Allowlist then filters. | `core/graph_engine.py:ENGINE_TOOLS`, one tool `graph`; handler is `GraphEngine.handle`. | Graph query/projection against loaded snapshot; reads workspace-derived state as implemented by engine. No general MCP principal or per-call authorization; memory and surface selection are the boundary. Exact path effects need handler-level review. |
| `graph` | Only coding/combined with memory; `server.py:1590-1607`; returns early. Graph tools plus federation; adapters, outcomes; research tools only in combined. | `graph_surface.py:GRAPH_TOOLS` and `GraphSurface.handlers`; federation schema in `server.py` and `_federation_handlers`. | Read graph tools; `edit` and `create` can write when their apply/preview conditions permit; `check` executes project tests. Adapter effects vary. No generic authenticated principal. |
| `full`, coding/combined | `_TOOLS`, filtered against the handler map; coding/combined only. `dev_seed` and `dev_rule` removed when corresponding memory node type absent (`server.py:1660-1666`). Providers then appended. | Static schemas in `server.py:80-1490`; direct handlers in constructor map `server.py:1613-1660`; provider registrars below. | Mixed reads, state writes, edits, job/process operations, optional network. Individual effect classification below is partial; actor labels/environment are not authentication. |
| `full`, research | Research provider (106 names); `research_fetch` in all full modes; outcomes excluded; no coding static catalog. | `research/mcp.py:OPERATIONS`, `TOOLS`, `call_research_tool`; fallback in `research/fallback.py`. | Research-session reads/writes; selected research operations may call network/processes or write output. Exact per-operation effect rows are not completed here. |

`tool_allowlist` applies to discovery and direct invocation and rejects names
unavailable in the selected effective set (`server.py:1731-1753`). CLI
`--deny-all-tools` is an independent deny surface. `memory`, node types,
`--test-python`, mode and surface change registration. Adapter tools are
available on full and graph coding/combined paths when memory exists; graph
surface returns before SRE and project-test registrars. Registration details
are in `server.py:1697-1729`, `_load_adapter_tools`, and `adapters.py`.

## Static `_TOOLS` name-to-handler ledger (85 specifications)

Schema source for every row below is the tool's same-name dictionary in
`src/ozagia/integrations/mcp/server.py` at the cited definition range; its
`inputSchema` is the advertised schema. Runtime enforcement is only the
shallow top-level behavior summarized in `mcp-effective-contract-audit.md`.
Per-tool schema keyword comparison and exact handler effects are **not yet
audited** unless explicitly noted. Handler names are from the constructor map
at `server.py:1613-1660` and `_federation_handlers`.

| Tool names (definition ranges in `server.py`) | Handler mapping | Likely effects; authorization/effect confidence |
|---|---|---|
| `dev_context`, `dev_brief`, `dev_overview`, `dev_repo_map`, `dev_impact`, `dev_architecture`, `dev_code_search`, `dev_scip` (80-206) | `_context`, `_brief`, `_overview`, `_repo_map`, `_impact`, `_architecture`, `_code_search`, `_scip` | Read memory/repository/index. No general auth. Read-only likely; exact disk/network effects **uncertain**. |
| `dev_search`, `dev_file`, `dev_symbol`, `dev_outline`, `dev_query`, `dev_ast` (207-293) | `_search`, `_file`, `_symbol`, `_outline`, `_query`, `_ast` | Read repository or graph. No general auth. Read-only likely; path filtering/side effects require source review. |
| `dev_edit`, `dev_span_edit`, `dev_key_edit`, `dev_replace` (294-437) | corresponding `_edit`, `_span_edit`, `_key_edit`, `_replace` | Potential source writes; preview/apply, transaction, path and rollback behavior differs by handler and is **not established by name/schema**. No general MCP auth. Must inspect before Rust parity. |
| `dev_tests` (438-448) | `_tests` | Reads test graph/record; does not itself establish execution. No general auth. |
| `dev_seed`, `dev_rule`, `dev_node`, `dev_neighbours`, `dev_stats`, `dev_changed`, `dev_refresh`, `dev_record` (449-532) | corresponding `_seed`, `_rule`, `_node`, `_neighbours`, `_stats`, `_changed`, `_refresh`, `_record` | Reads graph/state; refresh/record/seed/rule can mutate local index/session state. `dev_seed`/`dev_rule` conditional on node types. Exact writes and rollback **uncertain**. |
| `dev_session_start`, `dev_session_record`, `dev_session_state`, `dev_session_next`, `dev_session_finish`, `dev_session_list`, `dev_who`, `dev_recent` (533-615) | corresponding `_session_*`, `_who`, `_recent` | Session operations read/write `.ozagia` session records. Mutation for start/record/finish; no authenticated actor established. Persistence/recovery details **uncertain**. |
| `federation_status`, `federation_search`, `federation_node`, `federation_check` (616-714) | `_federation_handlers` | Reads local federation configuration/index; `federation_check` may perform checks. No general auth; network/process effects **uncertain**. |
| `dev_lsp_status`, `dev_definition`, `dev_references`, `dev_callers`, `dev_callees`, `dev_symbol_impact`, `dev_rename_preview`, `dev_diagnostics`, `dev_hover`, `dev_document_symbols` (715-780) | LSP bridge methods | Reads/queries language server; rename is preview by name/description. May start/connect a local process; external effects and process policy **uncertain**. |
| `dev_symbol_callers`, `dev_symbol_callees`, `dev_symbol_graph_impact`, `dev_symbol_resolve` (781-858) | corresponding `_symbol_*` | Graph/index reads; no general auth. Read-only likely. |
| `job_start`, `job_wait`, `job_list`, `job_log`, `job_stop` (859-933) | corresponding `_job_*` | `job_start` launches process; wait/log/list read job state; stop signals process. Process execution is consequential; command/path allowlist and rollback **not inventoried here**. No caller principal. |
| `dev_secrets`, `dev_working_set` (934-988) | `_secrets`, `_working_set` | Reads sensitive repository/environment metadata; exact redaction and process effects **uncertain**. No general auth. |
| `dev_mesh_status`, `dev_mesh_inbox`, `dev_ozma_flight` (989-1037) | corresponding methods | Reads local mesh/flight context; may expose messages or remote-derived state. Environment labels are not authenticated identity; network effects **uncertain**. |
| `dev_files_list`, `dev_files_explain`, `dev_tmp_list`, `dev_tmp_status`, `dev_assets_list`, `dev_assets_status` (1038-1136) | corresponding methods | Reads workspace/state and possibly inspects artifacts. Possible path/process exposure; exact effects **uncertain**. |
| `dev_review_repo`, `dev_deep_review`, `dev_supply_chain`, `dev_profile`, `dev_environment`, `dev_tools`, `dev_migration`, `dev_capabilities`, `dev_resource_grants`, `dev_maps` (1137-1364, 1458-1490) | corresponding `_review_repo`, `_deep_review`, `_supply_chain`, `_profile`, `_environment`, `_dev_tools`, `_migration`, `_dev_capabilities`, `_resource_grants`, `_dev_maps` | Read repository/configuration and potentially execute scanners/tools or write review reports (review output explicitly writes under `.ozagia/reviews`). Process/network effects and gate specifics **uncertain** per handler. Grants/capability tools report policy; they do not establish MCP caller identity. |
| `goal_list`, `goal_show`, `goal_check`, `goal_add`, `goal_from_review`, `goal_claim` (1365-1457) | corresponding `_goal_*` | Read and mutate goal journal; `goal_add`/claim and import-from-review likely writes. Existing policy/evidence checks are not caller authentication. Exact transaction/rollback **uncertain**. |

The 85 count is the static `_TOOLS` catalog, not 85 always-effective tools.
Static omissions caused by the handler map, node-type conditions and surface
selection apply as above. This ledger provides schema *source* per tool but
does not duplicate every JSON schema body; it does not yet meet the requested
exhaustive schema/effect row standard.

## Provider and dynamic families

| Family and exact source-derived coverage | Schema/handler source and condition | Effects and authority; coverage status |
|---|---|---|
| Graph: `find`, `node`, `expand`, `impact`, `edit`, `create`, `check`, `note` (8) | `graph_surface.py:79-183`; `GraphSurface.handlers`; graph surface or full graph exposure as described above. | Read graph; `edit`/`create` can write; `check` invokes pytest. Create defaults `apply=false`, excludes `.git`/state paths and uses exclusive-link write; post-write indexing/journal can fail. Edit and note exact write/rollback semantics remain to audit. |
| Engine: `graph` (1) | `core/graph_engine.py:136-145`; engine surface only, memory required. | Snapshot graph query; details of underlying reads remain uncertain. |
| Outcomes: 27 `outcomes_*` | `outcomes.py:91-1030`, factory returns specs and closures; full coding/combined and graph surface; excluded from full research and engine. | Canonical outcomes store read/write. Read names: `outcomes_list`, `outcomes_show`, `outcomes_events`, `outcomes_return_to_work`, `outcomes_forecasts`, `outcomes_quota`, `outcomes_settings_preview`, `outcomes_expertise_check`, `outcomes_attempt_queue`, `outcomes_consultation_status`. Other names can record evidence, add/interrupt/cancel/retry work, set workflow, start/finish attempts, validate effects, select branches, request/resolve gates, or apply/rollback settings. Fixed actor labels are audit metadata, not authentication; operation-specific canonical checks and approval semantics must be examined. |
| SRE: 12 `dev_*` names | `sre.py:26-300`, `sre_tools(memory)`; full coding/combined with memory only. Not registered on graph surface. | Exact names: `dev_environments`, `dev_check_iac`, `dev_ops_record`, `dev_ops_resume`, `dev_live_import`, `dev_live_diff`, `dev_live_save`, `dev_aws_cli_check`, `dev_relay_plan`, `dev_preflight_plan`, `dev_runtime_status`, `dev_runtime_logs`. Mostly offline per module contract; `dev_live_save` persists imported snapshot; IaC checks read repo; relay plan dry-run. Process/network behavior of AWS/runtime checks and remaining handlers **uncertain**; not MCP-authenticated. |
| Project test: `dev_plan_tests`, `dev_run_tests` | `project_tests.py:18-32`; plan always appended in coding/combined full; run only when `test_python` set and coding/combined full. | Plan reads workspace; run launches local pytest via `LocalExecutor`, may execute project code/change workspace and writes receipt under state. Interpreter must be supplied/trusted; this is a capability gate, not per-caller authorization. |
| Research: 106 `research_*` | `research/mcp.py:OPERATIONS` (operation names, properties, required fields), `TOOLS` (`inputSchema` construction), `call_research_tool`; coding+combined? Actual `_load_research_tools` is called for research and combined; on graph surface only combined. Full research and combined. | `ResearchService.call` dispatches into broad service modules. Operations include local record/link/inspect/trace/execute/check/export, citations/retrieval, review and manuscript workflows. Some network, local executable, output-file and durable research-state effects are explicit in operation descriptions; per-operation mapping is **not completed**. `research_fetch` is a separate fallback tool in all full modes and can access network. No general auth. Exact names are generated by prefixing each of the 106 `OPERATIONS` keys with `research_`; exhaustive key list is **not reproduced** here. |
| Combined helper: `research_dev_context` | `server.py:1846-1889`; combined only, full surface. Schema is inline; handler composes coding context and research context. | Reads both contexts; no write expected, but handler/service side effects not fully traced. |
| Fallback: `research_fetch` | `server.py:1816-1827`; appended for full surface in every mode; `research/fallback.py`. | Network access only when called, bounded fetch per contract. No caller auth; URL/host constraints and exact file effects remain unverified. |
| Adapters (dynamic, count unknown) | Entry point group `ozagia.adapters`, project `.ozagia.toml`, `OZAGIA_ADAPTERS`; loader in `adapters.py` / `_load_adapter_tools`. Schemas and callables provided by plugins. Coding/combined with memory on full/graph. | Arbitrary in-process Python can read/write/process/network with host privileges. No sandbox or auth. Built-in collisions ignored; registration failures logged. Exact names/schema/effects are unknowable without the installed entry points, project config and environment. |

### Outcomes names (count reconciliation)

The 27 exact names in `outcomes.py` are:
`outcomes_list`, `outcomes_show`, `outcomes_events`,
`outcomes_return_to_work`, `outcomes_forecasts`, `outcomes_quota`,
`outcomes_settings_preview`, `outcomes_settings_gate`,
`outcomes_settings_apply`, `outcomes_settings_rollback`,
`outcomes_expertise_check`, `outcomes_evidence_record`, `outcomes_work_add`,
`outcomes_work_interrupt`, `outcomes_work_cancel_request`,
`outcomes_work_cancel_finalize`, `outcomes_work_retry`,
`outcomes_workflow_set`, `outcomes_attempt_queue`, `outcomes_attempt_start`,
`outcomes_attempt_finish`, `outcomes_validate_python_effect`,
`outcomes_branch_gate`, `outcomes_branch_select`,
`outcomes_consultation_gate`, `outcomes_consultation_status`,
`outcomes_consultation_resolve`.

## Explicit coverage reconciliation and remaining work

| Audit claim/family | Effective manifest coverage | Still missing for exhaustive contract |
|---|---|---|
| 85 static `_TOOLS` | All 85 names grouped above; schema definition source and handler mapping locations given; effects/authorization coarse by family. | Per-tool full schema keywords/required/default/enum/bounds; one exact handler and effect/authorization/rollback row per name. |
| 106 research | Count, generated `research_` naming rule and schema/handler source identified. Representative names appear in `research/mcp.py`; exact 106-name set not transcribed. | Exact generated name list; 106 individual schema and handler/effect/network/process/write/auth rows; trace dispatch from each operation to service. |
| 27 outcomes | Exact names listed; common schema factory and handler-producing source range identified. | Individual schema and closure target/effect/approval/rollback rows (beyond common module contract). |
| 12 SRE | Exact names listed; factory/handler source and registration condition identified. | Individual effect and process/network authority rows for all 12. |
| 8 graph + 1 engine | Names, schema-source ranges, surface conditions and key write/test effects identified. | Full per-tool argument schema and exact authorization/rollback contract, especially edit/note/engine. |
| 2 test tools | Both names and exact conditional discovery identified. | Full schema and `LocalExecutor` policy/path isolation and partial effects. |
| `research_dev_context`, `research_fetch` | Names, registration condition and handler locator identified. | Exact schemas and fetch URL/redirect/host constraints; complete effect tracing. |
| Adapters | Source mechanisms and trust boundary identified. | Runtime-specific names, schemas and effects cannot be closed generically; inventory per deployment. |

The preceding audits' headline sets reconcile as 85 static + 106 research +
27 outcomes + 12 SRE + 2 project-test tools, plus 8 graph + 1 engine, two
research helpers and environment-specific adapter tools. These sets can overlap
by name or surface (notably SRE `dev_*` names and static names); do not add them
as a unique-name total without collision reconciliation. The static 88 literal
`name` strings include three resources, as recorded in
`mcp-boundary-audit.md`.

## Schema and authorization caveats

`server.py` validates required top-level keys, top-level `additionalProperties`,
primitive types and top-level enums; integer/boolean strings can be coerced.
Nested schemas, bounds and defaults are not uniformly enforced. Provider-level
validation may add stricter checks. `outcomes` errors may be returned as
`{"ok": false}` with successful MCP `isError:false`; thrown handler exceptions
produce `isError:true`. No MCP principal is propagated generally. Treat passed
actor, reviewer, approval, root, command or environment labels as untrusted
claims until a specific canonical service gate is demonstrated.

## Source and method

Inspected `server.py`, `graph_surface.py`, `core/graph_engine.py`,
`integrations/mcp/outcomes.py`, `sre.py`, `project_tests.py`, `research/mcp.py`,
and the existing `mcp-boundary-audit.md` / `mcp-effective-contract-audit.md`.
Names/counts are inherited from source-derived catalogs and factory definitions,
not live discovery. This document does not claim runtime schema validity,
handler parity, security or rollback verification. All rows marked uncertain
remain D1 inventory work.
