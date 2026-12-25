# Ozagia project plan

**December 17 bootstrap order:** [Ozagia runs Ozma](2026-12-17_ozma_bootstrap.md).
Use B0–B6 to join the existing workstreams into one independently verifiable
workflow. The December 12 demonstration below is the single-task baseline.

Date: 2026-12-08. This is the sequencing baseline. Check the [release roadmap](../roadmap.md)
and [runner](../unattended_project_runner.md) before scheduling. It consolidates the roadmap (`docs/roadmap.md`), the plan-state audit,
the feature inventory (`FEATURES.md`), the codebase structure and the delivery
streams into one sequenced document.

Ozagia is an alpha local workbench for AI-assisted development, operations and
research. Its differentiators are the typed graph, transactional edit path,
provenance-aware evidence and honest degradation. The main risk is breadth
ahead of evidence. This plan orders work around **trust first, safety second,
operational breadth third, live external integrations last**.

---

## December 12 delivery review

This update at `05f8522` adds proposed acceptance work to the existing
release sequence. The [roadmap](../roadmap.md) governs release gates. Keep
the dated evidence in each plan and track new results against a specific
revision, environment and command.

### First end-to-end demonstration

Use one disposable repository and an approved synthetic change. Discover
its process without executing target code. Capture the goal, a plan and the
minimal supporting graph. Preview a two-file edit, change one base externally
and recover from the partial result. Checkpoint the unresolved work and
resume it with a revised instruction. Run the independent verifier in the
fixture and compare the final journal in terminal and browser.

Require the same scope, current authorization, preserved external bytes,
a single record per effective mutation and an explicit unresolved result if
verification cannot finish. Repeat with an unavailable optional adapter,
a restarted worker and a stale receipt. Report first verified state, final
state, time to stop, human corrections, peak memory and uncached input
separately. Keep the offline replay independent of live model runs.

### Workstream review order

| Area | First decision | Evidence to retain |
| --- | --- | --- |
| Evaluation | Which assistance improves verified delivery? | Matched task outcomes, costs including failures and independent holdout |
| Graph | Which work can be skipped safely? | Equal results, fresh identities, peak memory and p95 latency |
| Coordination | Can a second client recover the current decision? | Replay, stale revisions, user acceptance and recovery |
| Process | Does the adviser respect existing delivery practice? | Per-component provenance, explicit unknowns and package checks |
| Sessions | Can ownership survive interruption? | Grant, cancellation, redaction and storage accounting tests |
| Integration | Which exact consumer and provider combinations work? | Revision matrix, disclosure cases and offline behavior |
| Operations | Are observations and resource lifetimes accurate? | Isolated state comparisons, readiness and cleanup |
| Research | Can another reviewer reconstruct the claim? | Source versions, citation locations and contrary evidence |

Assign one owner per acceptance case. Link its dependency, input digest,
expected observation, failure case and evidence location to the work item.
Keep blocked live checks visible while independent offline work proceeds.
Use the [testing plan](../testing.md) and [release rehearsal](../release.md)
for changes crossing these areas.

### Detailed acceptance work

**Evaluation**

- [Separate delivery failures from worker behavior](2026-12-11_reference_build.md#separate-delivery-failures-from-worker-behavior)
- [Route by required context and measured headroom](2026-12-11_context_continuity.md#route-by-required-context-and-measured-headroom)
- [Score omitted and altered requirements](2026-12-11_instruction_ir.md#score-omitted-and-altered-requirements)
- [Distinguish progress from voluntary stopping](2026-12-12_ocelot_shell_interpretation.md#distinguish-progress-from-voluntary-stopping)
- [Protect the review holdout](2026-11-18_deep_review_orchestrator.md#protect-the-review-holdout)

**Graph**

- [Measure savings at the caller boundary](2026-11-25_graph_engine_protocol.md#measure-savings-at-the-caller-boundary)
- [Charge speculation to useful work](2026-11-18_bounded_graph_prefetch.md#charge-speculation-to-useful-work)
- [Keep search metadata aligned with ranked hits](2026-11-17_federated_graphs.md#keep-search-metadata-aligned-with-ranked-hits)
- [Bound fan-out while retaining recall](2026-11-27_federated_code_search.md#bound-fan-out-while-retaining-recall)
- [Validate refresh against a clean rebuild](2026-11-23_rust_parity.md#validate-refresh-against-a-clean-rebuild)
- [Recover a partially applied change set](2026-11-14_graph_edit_and_session.md#recover-a-partially-applied-change-set)

**Coordination**

- [Reconcile interrupted work in one view](2026-12-08_coordinator_terminal.md#reconcile-interrupted-work-in-one-view)
- [Reuse evidence across stages without broadening its scope](2026-11-27_intent_to_outcomes_delivery.md#reuse-evidence-across-stages-without-broadening-its-scope)
- [Resolve a draft mismatch across clients](2026-12-06_tracker_ui_acceptance.md#resolve-a-draft-mismatch-across-clients)
- [Finish R7 with representative decisions](2026-12-10_web_console_redesign.md#finish-r7-with-representative-decisions)
- [Bound history reads and check client parity](2026-12-04_website_project_management_stream.md#bound-history-reads-and-check-client-parity)
- [Rehearse migration without assuming ownership](2026-12-04_dev_manager_cutover_runbook.md#rehearse-migration-without-assuming-ownership)

**Process**

- [Measure recommendations against project practice](2026-12-10_adaptive_development_release_process_library.md#measure-recommendations-against-project-practice)
- [Explain every effective setting](2026-12-10_organisation_project_graph_and_inheritance.md#explain-every-effective-setting)
- [Test false authority and missed workflows](2026-12-10_process_advisor_accuracy.md#test-false-authority-and-missed-workflows)
- [Verify the packaged adviser](2026-12-10_process_library_implementation.md#verify-the-packaged-adviser)

**Sessions**

- [Test expiry at every user-visible boundary](2026-11-17_session_secrets_ui.md#test-expiry-at-every-user-visible-boundary)
- [Recover a claim after a worker disappears](2026-11-26_session_mesh.md#recover-a-claim-after-a-worker-disappears)
- [Reconcile reservations with actual use](2026-11-26_resource_grants.md#reconcile-reservations-with-actual-use)
- [Bound scratch growth during repeated evaluations](2026-11-26_temp_space_improvements.md#bound-scratch-growth-during-repeated-evaluations)

**Integration**

- [Test the actual SDK client at both revisions](2026-11-16_ozma_integration.md#test-the-actual-sdk-client-at-both-revisions)
- [Reconcile a disconnected bridge](2026-11-26_ozma_mesh_bridge.md#reconcile-a-disconnected-bridge)
- [Keep workspace projections replaceable](2026-11-26_ocelot_workspace.md#keep-workspace-projections-replaceable)

**Operations**

- [Bound lifecycle recovery](2026-11-16_runtime_services_tunnels.md#bound-lifecycle-recovery)
- [Measure offline inventory fidelity](2026-11-16_iac_cloud_context.md#measure-offline-inventory-fidelity)

**Research**

- [Make a synthesis independently reproducible](2026-11-15_deferred_research_work.md#make-a-synthesis-independently-reproducible)
- [Validate citation locations before expanding extraction](2026-11-16_ocr_citations.md#validate-citation-locations-before-expanding-extraction)
- [Evaluate competing explanations on withheld evidence](2026-11-15_theory_competition.md#evaluate-competing-explanations-on-withheld-evidence)

## 1. Current architecture

### 1.1 What exists and works

| Layer | State | Evidence |
|---|---|---|
| **Graph and retrieval** | Files, symbols, tests, docs, imports, references, call edges; incremental reingest; repo map with confidence-weighted fusion; lexical + graph search; callers, callees, impact | Incremental versus clean graph tests in `tests/test_reingest_adapter_inputs.py` and retrieval eval on SWE-bench Verified stratified baseline (0.935/0.967/0.967 file recall at 500/900/1500 tokens) |
| **Languages** | Python by stdlib AST; tree-sitter tags for Rust, Lua, C, C++, Go, Java, JavaScript, TypeScript/TSX; optional LSP and SCIP | Rust parity bench (27 files, all targets met); live rust-analyzer tests |
| **Editing** | Preview-first transactions; Python AST/symbol, Rust/Lua CST, JSON path, Markdown section, HCL block/attribute, optional YAML path edits; base-hash checks; atomic write; backup | Transaction checks in `tests/test_edit_txn.py` cover the shared write boundary |
| **Review** | Deterministic change and whole-repo review; deep review with subjects, evidence excerpts, manifest, baseline deltas; optional model-pass (advisory only) | Synthetic fixture 4/4 TP, 8/8 labeled pairs; realistic corpus has 12 repo pins, 50 ranges, 62 reports but 0 human labels |
| **Tasks, goals, evidence** | Bounded tasks, machine-checkable goals, evidence store, task preflight, task profiles, critical-path primitives | Goals are repo-level, graph-keyed, checked against graph/tree/test record |
| **Sessions and integrations** | OpenCode plugin and TUI add-in; Codex, Kiro, Claude Code hooks/installers; agent harness and native loop; session profiles | OpenCode has live smoke runs; Codex, Kiro, Claude Code implemented but untested live |
| **Research** | Sources, references, claims, evidence, synthesis, theory, PDF/TEI, citation graph, manuscript bundles | Opt-in; research mode and combined mode |
| **Infrastructure** | Source-only Terraform/Kubernetes/Helm/CloudFormation/Pulumi/GitOps graph; offline IaC checks; operations graph; runtime services/relays/tunnels behind explicit gates | Experimental; live paths default off |
| **Federation** | Sibling/explicit-member snapshots, qualified identities, read-only cross-repo search, declared links | Opt-in; family ranking opt-in |
| **Model interface** | Contracts, read-only self-graph/capabilities, task preflight, evidence store, model-facing maps (M3), bounded structured edit/interaction (M4), offline prefetch planner/ledger, stateful graph-engine prototype | M0–M4 implemented; M5 partial; M6 has offline harness and one live run invalid for map arm |
| **Outcomes journal** | Durable `<state>/outcomes/` journal; edit/effect adapters; validation evidence; revision-bound gates; versioned view/CLI; disposable-Git recovery proof | Stage 1B local approval and application complete; Stage 2 local/offline exit passed |

### 1.2 Package layout

```
src/ozagia/
  core/           graph model, memory, keys, reingest, delta, repo map,
                  search, symbol graph, architecture, sessions, goals,
                  evidence, review, deep_review/, outcomes/, secrets,
                  settings, resources, tasks, task_library, task_preflight,
                  task_profile, critical_path, federation, supergraph,
                  repo_relations, repo_bridges, api_relationships,
                  infra_*, ops_*, runtime, relay, services, actions,
                  toolchain, profiles, project_registry, project_backup,
                  worktree, temp_space, assets, grant_lifecycle,
                  local_capacity, mesh, ozma_mesh, ozma_bridge,
                  research_projection, research_ui, model_graph,
                  model_sources, models, ocelot_code, module_build,
                  repo_scan, repo_shape, self_graph, preflight,
                  proactive_context, structural_intent, structured,
                  view, status, security, supply_chain, upstream,
                  trust_boundary, cross_repo, cross_config,
                  dependency_links, library_hints, log_inspect,
                  owners, manifests, inventory, failures, live,
                  adapter_state, apertures, bounded_read,
                  arm_graph, code_review, contracts,
                  project_invariants, reference_sync,
                  test_coverage, working_set
  index/          tree-sitter tag languages, SCIP import
  edit/           edit transaction (txn.py), lossless text, Python/CST/
                  JSON/Markdown/HCL/YAML edit adapters, dispatch
  languages/      per-language support packages (lang-python, lang-rust,
                  lang-lua, lang-typescript, lang-go, lang-java, lang-c,
                  lang-cpp, lang-kotlin, lang-swift)
  intent/         tool call -> intent -> graph operation -> rendered result;
                  harness-neutral; one renderer per target tool schema
  daemon/         per-workdir process holding the graph warm; Unix socket;
                  client, server, protocol, jobs, jobcli, autostart
  harness/        OpenCode driver, native loop, coordinator, terminal,
                  progress, review, paper_review, structured_output,
                  coordinator_admission, launch_status, terminal_*
  integrations/
    mcp/          MCP server (coding, research, combined modes)
    opencode/     plugin (JS, no npm dependencies) + daemon client
    claude_code/  hooks (partial capture)
    codex/        hooks, MCP server entry, AGENTS.md section
    kiro/         hooks, MCP server entry
    ocelot/       explicit, pinned Ocelot availability
    outcomes/     read-only contract boundary for outcome-journal integrations
    iac/          IaC context
    ozma/         Ozma protocol integration
  model_api/      model-facing maps (M3) and structured edit/interaction (M4)
  research/       portable research records, source discovery, mechanical checks
  eval/           retrieval eval, break/fix agent eval, index bench, HF benchmarks
  migration/      static Python-to-Rust migration overlay
  config.py       target root, state dir, project config
  adapters.py     per-project extensions (indexers, edit engines, MCP tools, graph queries)
  lsp.py          language-server bridge
  check.py        test runs mapped to symbol keys
  cli.py          the `ozagia` command
  console.py      standalone read-only console
  + 40+ CLI entry points (ozagia-memory, ozagia-status, ozagia-review, etc.)
```

### 1.3 Capability inventory

At `05f8522` on 2026-12-12, `ozagia capabilities list --json` reported
**118 capabilities in 15 domains and 194 declared surfaces** in `catalogue`.
The default page returned 25 items. Use catalogue totals for planning.
The wider generated inventory counts additional surfaces. The local
capability audit reported zero findings. Counts alone cannot establish maturity.

### 1.4 Test suite

The suite is hermetic and sharded. Job and admission tests inject small
test-only resource limits. `OZAGIA_TEST_SHARD=i/n` filters whole test files
into four roughly even shards. CI runs the four shards on Python 3.12 and
3.13. The full suite remains available unsharded. The historical target-enabled
full run (2026-12-04) passed **8,342 tests, 40 skipped, 6 multiprocessing
fork deprecation warnings** in 1,347.80s on Python 3.14.8. Ruff, generated
docs (47 pages), and `git diff --check` pass.

---

## 2. Release sequencing

The roadmap defines six releases. This plan does not re-sequence them; it
records what remains for each and what is genuinely blocked.

| Release | Theme | Status | Primary remaining work |
|---|---|---|---|
| **0.1.5** | Green and truthful | In development at `05f8522` (0.1.5.dev0) | Live Codex, Kiro, Claude Code and OpenCode Desktop sessions; network-gated bundle build/installer smoke; realistic deep-review quality result (0.2.0) |
| **0.2.0** | Evidence-grade review | Corpus acquired and pinned; noise audits done; 0 labels, no measured gate | Human labels on the frozen realistic corpus; precision/recall/noise/actionability results; go/no-go decision; SCA breadth decisions; semantic IaC validation |
| **0.3.0** | Safe, observable sessions | Secrets core implemented; OpenCode prompt hook landed; native UI not | Native secret dialog/pill; HTTP fallback; persistence/revoke/expiry UI; live-host canary; session instrumentation across all hosts; status expansion; cross-session ownership; temp-space management; bounded-prefetch decision |
| **0.4.0** | Connected repositories and model API | Federation base + declared links + family ranking landed; self-graph M5 partial; M6 offline | Representative real-query family evaluation; full node-union supergraph; incremental member cache; SCIP identities; org manifests/access control; M5 Ocelot/live-service integration; valid M6 matched-arm result; qualify further Ozma context consumer revisions |
| **0.5.0** | Guarded live operations | Offline IaC context and runtime/service/tunnel layer implemented | Live cloud/cluster providers behind explicit flags/policy/audit; semantic IaC validation; broader config families; real-host relay matrix; remote background services; Ozma mesh bridge to documented COORDINATION mesh |
| **0.6.0+** | Depth and research | Rust Phase 7 partial; research stages A–D landed | Normalized SCIP cache; Rust dataflow; `migrates_to` graph edges; cross-language test mapping; macro/cfg expansion; language expansion from measured demand; reproducible review package; labeled-literature evaluation; OCR/PDF limits |

### 2.1 Cross-cutting workstreams

| Workstream | Owns | Applies to |
|---|---|---|
| Verification and evals | retrieval, agent, deep review, matched-arm protocols, result files | 0.1.5–0.6 |
| Documentation truth | plan statuses, FEATURES, README, capability catalogue, integration matrix | every release |
| Security and privacy | secret refs, redaction, canaries, policy, audit | 0.2–0.5 |
| Host integrations | OpenCode (TUI/Desktop), Codex, Kiro, Claude Code, MCP clients | 0.1.5–0.4 |
| Distribution | bundles, pins, installer, self check/upgrade/uninstall, smoke | every release |
| Performance and freshness | index bench, cold/warm, reingest, prefetch accounting | 0.1.5, 0.3, 0.6 |

---

## 3. Two delivery streams

### Stream A: Intent-to-outcomes

The staged plan (`docs/plans/2026-11-27_intent_to_outcomes_delivery.md`)
governs. Stage 0, Stage 1A, the provisional local Stage 1B exit, the Stage 2
local/offline exit, and the stated Stage 5 exit are passed. The outcomes
journal remains the sole canonical workflow store.

| Stage | Status | Remaining exit evidence |
|---|---|---|
| 0 | Complete | — |
| 1A | Complete | — |
| 1B | Local approval/application complete; empirical characterization open | Pilot characterization; first three real Ozagia outcomes; conversational/attention/context/memory observations |
| 2 | Local/offline exit passed | Authenticated principal assignment; organization identity; remote provider write evidence; trusted human-decision path for MCP; join policies beyond all/any; revocation fan-out; broader mutation-surface parity |
| 3 | Open | Actual resumption episode with expertise; applicable held-out comparison; independently verified outcomes; real cost/time measurement; forecast/backtest and quota-calibration evidence. The v7 six-call Qwen4 study completed but two matched pairs showed equal rubric outcomes; no general expertise effect established |
| 4 | Open | Verified external event-source recovery; installed OS service supervision; named-human verification; concurrent peer recovery; remote fencing/reconciliation against the sole canonical journal; authenticated policy resolution; live event provider; full remote replacement contract; sourced staffing estimates |
| 5 | Stated exit passed (constrained local + single-remote-host) | General multi-host pool; production Ozma bridge; permanent loss of remote receipt state; execution inside no-op Podman container; cross-host outcomes-graph state transfer |
| 6 | Open | Cloud provider capacity receipts and cost; provider-backed lifecycle; billing receipts. Local Podman identity regressions reject containers above configured caps but do not prove provider lifecycle |
| 7 | Open | Trusted organization-level telemetry publication and fetch; organization-controlled key provisioning; publisher enforcement; disclosure/retention/opt-out policy; external fetch; cross-journal differencing controls |

### Stream B: Website and project management

The management stream plan
(`docs/plans/2026-12-04_website_project_management_stream.md`) governs.
Stream B is the Ozagia website and project-management experience intended to
replace Dev Manager. Both streams use the outcomes journal as the sole
canonical workflow store.

**Current readiness decision:** a single-operator local pilot for new,
explicitly reviewed work. This is not yet a Dev Manager cutover or shared team
replacement.

| Area | State | Remaining |
|---|---|---|
| B0: product and authority boundary | Local loopback single-user use needs no external identity provider. B0 interface map defines optional Authentik OIDC for future named/multi-user access | No identity work needed for local MVP. Before multi-user: configure Authentik if chosen; implement OIDC session, `(issuer, sub)` validation, audited project access registry, default-deny role checks, backup/export/restore coverage, role-denial tests |
| B1: project discovery and overview | Usable, not representative-accepted | Review real linked histories; complete manual screen-reader review; project-owner acceptance |
| B2: project administration and migration | Local metadata admin works; migration open | Pin actual Dev Manager export; review project/path scope; map 57 legacy task decisions; reconcile project-link IDs |
| B3: work, decision and evidence operations | Single-operator workflow functional; not a team workflow | Authenticated principal assignment; assignment fields upstream; queueing does not dispatch a worker |
| B4: operations and recovery | Local snapshot and disposable recovery path; deployment hardening open | Rehearse recovery on intended deployment; define backup cadence, off-host retention, monitoring, upgrade and support procedures |

---

## 4. Gaps and incomplete work

### 4.1 Verified gaps (code exists, evidence does not)

| Gap | What exists | What is missing | Release |
|---|---|---|---|
| **Live host integrations** | OpenCode plugin/harness with live smoke runs; Codex, Kiro, Claude Code hooks implemented | Live sessions against Codex, Kiro, Claude Code, OpenCode Desktop; integration matrix with pinned versions | 0.1.5 |
| **Deep-review quality** | 12 repo pins, 50 ranges, 62 reports, noise audits, label schema, scorer | Human labels; precision/recall/noise/actionability; go/no-go decision | 0.2.0 |
| **Secrets end-to-end** | Core broker, providers, redactor, session store, model-initiated request slice, OpenCode prompt-admission rewrite | Native prompt/pill; HTTP fallback; persistence UI; revoke/expiry UI; live-host canary; prompt-storage review | 0.3.0 |
| **Session instrumentation** | Core store, CLI, daemon events, OpenCode subscriber, TUI slot; Codex/Kiro/Claude hook capture offline | Live host verification; status/console rows for host lifecycle counters | 0.3.0 |
| **Federation evaluation** | Base delivery, declared links, family ranking, federated code search (62.5% hit@5 vs 0% graph search) | Representative real-query family evaluation; full node-union supergraph; incremental member cache; SCIP identities; org manifests | 0.4.0 |
| **Self-graph M5–M6** | M0–M4 implemented; M5 partial (linked/research/action joins, Ocelot research projection, secret boundaries); M6 offline harness | M5 Ocelot/live-service integration; valid M6 matched-arm result; opt-in rollout | 0.4.0 |
| **Rust depth** | Phases 0–6 done; Phase 7 partial | Normalized SCIP cache; Rust dataflow; `migrates_to` graph edges; cross-language test mapping; macro/cfg expansion | 0.6 |
| **Live IaC/cloud** | Offline source-only IaC context; offline runtime/service/tunnel layer | Live cloud/cluster providers; semantic IaC validation; broader config families; real-host relay matrix; remote background services | 0.5.0 |
| **Ozma mesh bridge** | Declared identity/card mapping; read-only status/check; typed messages; advisory claims; channels; subscriptions; inbox dedupe; blockers; host-approved wake modes | No live transport; production uses unavailable shim; `check --live` stays unavailable; wake claims never spawn a turn | 0.5.0 |

### 4.2 Design-only or deferred

| Item | Status | Condition to revisit |
|---|---|---|
| Bounded prefetch integration | Offline primitives implemented; MCP integration not adopted for 0.3 | Revisit only with larger-repository measurements and acceptance tests; current measured ceiling is small (~1.26s cache work on one synthetic tree) |
| Research P1 | Stages A–D landed | Reproducible review package; labeled-literature evaluation; OCR/PDF limits; optional semantic retrieval only if held-out queries justify it |
| Freshness watcher | Not started | Optional filesystem watcher with reconciliation fallback; measured cold/warm/update latency on larger repositories |
| Multi-file LSP refactor | Not started | One reviewed transaction |
| Durable database backend | Not started | Only if single-snapshot memory/update measurements demand it |
| Separate full agent UI or IDE replacement | Deliberately deferred | — |
| Bundling Ocelot, model, embedding model or vector DB | Deliberately deferred | — |
| [Adaptive routing](2026-12-17_adaptive_model_routing.md) | Bootstrap pilot: measure and replay first | B3–B5; existing routes remain explicit until opt-in |
| Blocking review or autonomous remediation | Deliberately deferred | — |
| Hosted review/search service or multi-tenant access control | Deliberately deferred | — |
| Bulk citation mirroring, paywall bypass, automatic support claims | Deliberately deferred | — |
| Importing historical Ozma protocol wholesale as normative runtime | Deliberately deferred | — |
| Adding languages or live providers ahead of measured demand | Deliberately deferred | — |
| Long-term plaintext secret storage or secret synchronization | Deliberately deferred | — |

### 4.3 Open decisions

1. **When is 1.0?** Suggested bar: 0.2's quality gate passed, secrets shipped,
   at least OpenCode plus one other host verified live, two consecutive
   releases without a schema break, and a documented upgrade path. Decide
   before 0.4.
2. **Which host is primary?** OpenCode is the only live-verified host. Codex is
   87% of observed tool calls but unverified. Fund verification by measured
   use, not by feature count.
3. **Build or integrate SCA and live cloud reads?** Prefer explicit local
   advisory files and existing CLIs; do not add a default network dependency.
4. **Does prefetch ever ship?** Only if 0.3's measurements show a real win.
5. **How much model-assisted review?** Model candidates remain advisory. A live
   quality study is a separate approved experiment, not a release requirement.
6. **Cadence.** 0.1.x shipped quickly; 0.2–0.4 are gated by human labeling and
   host APIs. Use pre-releases (`0.2.0rc1`) when the code is ready but the
   evidence is not.

---

## 5. Proposed next steps

Ordered by dependency and risk. Each step is scoped to one release or
cross-cutting workstream.

### Phase 1: Close 0.1.5 (green and truthful)

1. **Live Codex integration smoke.** Run `ozagia install codex` in a
   disposable repository with Codex CLI. Record what hooks fire, what context
   is delivered, and what the capability gap is versus OpenCode. Write the
   result to `docs/results/`. Update the integration matrix in
   `docs/integrations.md`.
2. **Live Kiro integration smoke.** Same as above for Kiro CLI hooks.
3. **Live Claude Code integration smoke.** Same as above for Claude Code
   hooks. Record the partial-capture gap (can add context after the built-in
   runs, cannot replace a built-in's result).
4. **OpenCode Desktop smoke.** Verify the add-in panel (graph, status,
   test-plan) against OpenCode Desktop. Record version and result.
5. **Network-gated bundle build/installer smoke.** Run the bundle build and
   installer with network access. Verify `self check`, `self upgrade` and
   `self uninstall` smoke tests. Record the result.
6. **Tag 0.1.5** after all five smokes are recorded and the suite is green.

### Phase 2: Deep-review quality (0.2.0)

7. **Human labeling protocol.** Recruit two independent labels plus an
   adjudicator. Use the frozen corpus (12 repos, 50 ranges, 62 reports).
   Publish label digests. Target: at least 10 repos, 50 ranges, three language
   families, a separate holdout.
8. **Run the comparison protocol.** Whole-repo and range reports, graph-aware
   vs graph-less, repeatability, budget and memory, stale/missing graph
   behavior.
9. **Evaluate `--model-pass`** with a fake runner first. One live-provider
   study only with explicit approval. Candidates stay advisory and never
   change exit status.
10. **Publish precision, recall, noise, subject-level results,
    actionability and operational bounds.** Record every miss and partial run.
    Add a stable "review quality" result page.
11. **Record go/no-go.** If gates are not met, revise explicitly with evidence.
    Default remains `--fail-on never`.

### Phase 3: Safe, observable sessions (0.3.0)

12. **Native secret dialog/pill.** Implement the OpenCode Desktop native
    `secret` prompt and pending-request composer pill. Verify that the value
    goes to `ozagia-secrets fulfill --stdin` without appearing in argv, RPC
    output, logs or plugin state.
13. **HTTP fallback and persistence UI.** Implement the fallback path and
    persistence/revoke/expiry UI.
14. **Live-host canary.** Run an end-to-end canary that establishes a secret
    never reaches model context. Record the result.
15. **Session instrumentation across hosts.** Complete tool lifecycle capture
    across OpenCode, Codex and Kiro. Bounded per-session store (model name,
    token counts, timing milestones, tool outcome counts; no prompts, paths
    or tool bodies). Status, console and TUI surfaces with stale/unknown
    states.
16. **Expand `ozagia-status`.** Sessions, jobs, admission refusals, provider
    connections, capability probes and snapshot size metrics.
17. **Cross-session ownership.** Who has uncommitted edits to a file, and
    which live session owns it.
18. **Temp-space management.** Register agent/eval/scratch directories with
    the session, reason and measured usage; isolate `TMPDIR`; give models a
    managed scratch workspace; expose read-only status; clean only owned,
    provenanced entries.
19. **Bounded-prefetch decision.** Integrate only if the offline acceptance
    tests show a real latency win without freshness risk. Otherwise close the
    plan as "measured, not worth it" and keep the planner primitives.

### Phase 4: Connected repositories and model API (0.4.0)

20. **Representative real-query family evaluation.** Adequate retrieval on
    real repositories.
21. **Full node-union supergraph.**
22. **Incremental member cache/freshness certification.**
23. **SCIP identities.**
24. **Organization manifests/access control.**
25. **M5 Ocelot/live-service integration.**
26. **Valid M6 matched-arm result and opt-in rollout.**
27. **Ozma context provider.**

### Phase 5: Guarded live operations (0.5.0)

28. **Live read providers (AWS CLI/Kubernetes)** behind explicit flags,
    policy and audit. Fake-provider contract tests first, then one approved
    live run per provider with the environment recorded.
29. **Semantic IaC validation** where it can be source-only and honest.
30. **Broader configuration families**, runbook/observability links and
    docs/API coverage.
31. **Runtime telemetry mapping** (`podman`/`journalctl`/`kubectl` output) to
    operations graph nodes in `after` context.
32. **Relay/tunnel live paths** (OpenSSH, SSM) on a real host with approval.
    Document timeouts, reconnects, cleanup and failure behavior.
33. **Live-state snapshots, diff and resume summaries** usable end to end.
34. **Secrets for live actions** resolve by reference only and never appear in
    receipts, traces or model messages.
35. **Ozma mesh bridge** to the documented COORDINATION mesh. Native Ozma
    transport first; A2A is a lossy interop adapter.

### Phase 6: Depth and research (0.6.0+)

36. **Rust precise layer:** normalized SCIP cache, Rust dataflow/trust-boundary
    analysis, `migrates_to` graph edges, cross-language test mapping,
    conservative macro/cfg reporting.
37. **Language expansion:** only languages found in real user repositories,
    each as a support package with a published capability matrix and install
    story.
38. **Research P1:** reproducible review package, labeled-literature
    evaluation, OCR/PDF limits, optional semantic retrieval only if held-out
    queries justify it.
39. **Freshness:** optional filesystem watcher with reconciliation fallback,
    measured cold/warm/update latency on larger repositories.
40. **Multi-file LSP refactor plans** as one reviewed transaction.
41. **Durable database backend** only if single-snapshot memory/update
    measurements demand it.
42. **Bounded prefetch integration** if 0.3's decision leaves it open.

### Stream A continuation: Intent-to-outcomes

43. **Stage 3:** New preregistration with fresh work IDs; actual resumption
    episode with expertise; applicable held-out comparison; independently
    verified outcomes; real cost/time measurement; forecast/backtest and
    quota-calibration exit evidence.
44. **Stage 4:** Verified external event-source recovery; installed OS service
    supervision; named-human verification; concurrent peer recovery; remote
    fencing/reconciliation; authenticated policy resolution; live event
    provider; sourced staffing estimates.
45. **Stage 6:** Cloud provider capacity receipts and cost; provider-backed
    lifecycle; billing receipts.
46. **Stage 7:** Trusted organization-level telemetry publication and fetch;
    organization-controlled key provisioning; publisher enforcement;
    disclosure/retention/opt-out policy; external fetch; cross-journal
    differencing controls.

### Stream B continuation: Website and project management

47. **B1 exit:** Representative-repository review; full browser workflow
    review; assignment and approval-request flows; organization identity/membership.
48. **B2 migration:** Pin actual Dev Manager export; review project/path scope;
    map 57 legacy task decisions; reconcile project-link IDs.
49. **B3 completion:** Authenticated principal assignment; assignment fields
    upstream; queueing dispatch.
50. **B4 hardening:** Recovery rehearsal on intended deployment; backup cadence;
    off-host retention; monitoring; upgrade and support procedures.

---

## 6. Release principles and gates

Every release satisfies these before tagging:

1. **Green on a clean host.** Full suite and `ruff check src tests` pass in a
   fresh environment with documented resource assumptions. No test depends on
   incidental `/tmp` size.
2. **Status truth.** Every plan is marked implemented, partial or design-only
   against the code; this roadmap and `FEATURES.md` are updated.
3. **Evidence or a label.** New behaviour ships with tests and a result file
   under `docs/results/`, or is explicitly marked untested with the version and
   environment it was not tested against.
4. **No new mandatory dependency.** The core remains standard-library only;
   parsers, language servers, models and network providers stay optional and
   degrade clearly.
5. **No hidden writes or calls.** Tests, status and review paths do not write
   outside the state directory or call a model/network without an explicit
   gate. Secret canaries are part of the suite.
6. **Capability catalogue updated.** `capabilities.py`, docs and MCP/CLI
   surfaces agree; an unavailable capability is not advertised as permitted.
7. **Upgrade and removal work.** The bundle, installer, `self check`,
   `self upgrade` and `self uninstall` smoke tests pass for the release.
8. **Changelog and rollback.** Release notes state what changed, what was not
   tested, and the previous version to return to.

---

## 7. How to keep this plan honest

- Update the plan-state audit when a plan lands or is closed; do not leave a
  "proposed" plan whose code already shipped.
- Put measurements in `docs/results/` with commit, environment, commands and
  limitations. A fixture score is not a realistic-corpus score.
- Prefer closing a plan as "measured, not worth it" over quietly enabling a
  speculative path.
- If a release misses its exit criteria, move the feature, not the bar.
- This plan is a consolidation, not a replacement. The dated files under
  `docs/plans/` remain the detailed designs; `docs/roadmap.md` remains the
  canonical release sequencing. When this plan and the roadmap disagree, the
  roadmap wins.
