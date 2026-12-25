# Ozagia release roadmap

This is the release sequence. The plan-state audit below is a **4 December
snapshot**. Check [release evidence](release.md) and [host verification](integrations.md)
before claiming availability. The latest release tag in the reviewed repository
is `v0.1.4`; `pyproject.toml` identifies development version `0.1.5.dev0`.
Use [installation](install.md) for release setup and [testing](testing.md) for a source tree.

## Choose the right work record

- [Bootstrap](plans/2026-12-17_ozma_bootstrap.md) sets the initial engineering order.
  [Project runner](unattended_project_runner.md) describes the operating boundary.
  Use the project journal for attempts and outcomes. A plan is not a live queue.
- [Console](console.md) covers use. [Interface studies](ui/README.md) contain
  design states and proposed changes. [Web acceptance](plans/2026-12-10_web_console_redesign.md#finish-r7-with-representative-decisions)
  distinguishes automated checks from human acceptance.
- Dated workstream plans retain their original scope. The completed project split
  and v2/v3 plans are historical. Keep their evidence; start new work from a
  current gap and the release gates below.
- [Native workspace](plans/native-remaining.md) has independent delivery gates. The [span plan](plans/ozmaspan-dag.md) separates observation from execution.
- The [human experience study](plans/human-experience.md) is a disposable preview. Keep personal preferences, example role changes and real project authorization distinct.

## December 17 execution priority: Ozagia runs Ozma

Use the [bootstrap DAG](plans/2026-12-17_ozma_bootstrap.md) for near-term
engineering order. Deliver one shared project graph and a restartable native
coding workflow across repositories before broadening subsystem coverage.
The milestones below remain release gates, not a requirement to finish the
entire Rust migration before using Ozagia to coordinate that migration.
The [adaptive model routing pilot](plans/2026-12-17_adaptive_model_routing.md)
starts with outcome logging and offline policy replay alongside B3–B5.

## December 12 integration priorities

The [project review](plans/2026-12-08_project_plan.md#december-12-delivery-review)
links the detailed work for each stream. Retain the release gates and the
historical plan audit below. No release or live operator approval follows
from this update.

1. **Restore reproducibility.** Verify the package in a clean environment,
   check the staged repository reference and publish per-host smoke results.
   Automate the [development checks](testing.md#development-checks-proposed-after-the-december-12-review)
   and [rollback rehearsal](release.md#candidate-evidence-and-rollback-rehearsal).
2. **Measure one task through completion.** Join the goal revision, graph
   inputs, worker decisions, transactional edits, independent verification
   and operator-visible journal. Separate progress, verified delivery and
   voluntary stopping. Preserve unsuccessful attempts in every comparison.
3. **Optimize measured costs.** Start with duplicate federation reads,
   bounded ranking, test shard imbalance and unnecessary prompt history.
   Require identical scope and correctness before accepting speedups.
4. **Expand by demonstrated need.** Qualify one SDK client, workspace
   adapter, research package and offline operations fixture independently.
   Keep model experiments, external effects and release publication subject
   to their existing approval and evidence rules.

## Where we are

### What has shipped

The 0.1.x line delivered the core platform and then Rust parity:

| Area | State at 0.1.4 |
| --- | --- |
| Graph and retrieval | Files, symbols, tests, docs, imports, references and call edges; incremental reingest; repo map with confidence-weighted fusion; lexical + graph search; callers, callees and impact |
| Languages | Python by stdlib AST; tree-sitter tags for Rust, Lua, C, C++, Go, Java, JavaScript, TypeScript/TSX; optional LSP and SCIP |
| Rust | Structurally at Python parity (tags, symbols, modules, imports, edits, LSP, `cargo test`, migration overlay) except the normalized SCIP cache and a Rust dataflow analyzer |
| Editing | Preview-first transactions, symbol/CST/JSON/Markdown/HCL/YAML edits, base-hash checks, backups |
| Review | Deterministic change and whole-repo review, security, dependencies, operations, docs; deep review with subjects, evidence excerpts, manifest and baseline deltas |
| Tasks, goals, evidence | Bounded tasks, machine-checkable goals, evidence store, task preflight, task profiles and critical-path primitives |
| Sessions and integrations | OpenCode plugin and TUI add-in; Codex, Kiro and Claude Code hooks/installers; agent harness and native loop; session profiles; status, console and read-only views |
| Research | Sources, references, claims, evidence, synthesis, theory, PDF/TEI, citation graph, manuscript bundles |
| Infrastructure | Source-only Terraform/Kubernetes/Helm/CloudFormation/Pulumi/GitOps graph, offline IaC checks, operations graph, runtime services/relays/tunnels behind explicit gates |
| Federation | Sibling/explicit-member snapshots, qualified identities, read-only cross-repo search and declared links |
| Model interface | Contracts, read-only self-graph/capabilities, task preflight and evidence store, task profile/critical path, model-facing maps (M3), a bounded structured edit/interaction path (M4), an offline prefetch planner/ledger, a stateful compact graph-engine prototype with supervised, resource-bounded fork-isolated background speculation and a thread fallback, and partial M5 linked/research/action joins with optional Ocelot research projection; M6 has an offline harness and one live run invalid for the map arm |

At `05f8522` on 2026-12-12, `ozagia capabilities list --json` reported
**118 capabilities in 15 domains and 194 declared surfaces** in `catalogue`.
The default page returned 25 items. Use catalogue totals for planning.
The wider generated inventory counts additional surfaces. The local
capability audit reported zero findings. Counts alone cannot establish maturity.

### What the evidence actually supports

| Claim | Evidence | Confidence |
| --- | --- | --- |
| Incremental indexing and graph queries are fast on a small crate | Rust parity bench, 27 files, all targets met | Good for that crate; not a scale benchmark |
| Repo-map retrieval is useful | 23-task SWE-bench Verified stratified baseline: 0.935/0.967/0.967 file recall at 500/900/1500 tokens; 10-task Django holdout | Moderate: file localization only, one model-free instrument |
| Graph assistance helps an agent | Small local-model pilots (12 + 12 sessions; 12/13 vs 12/13 assertions; descriptive wall-time medians) | Weak: small N, agent-scored, not human-verified, not generalizable |
| Deep review is high quality | Synthetic fixture score only: 4/4 true positives, 8/8 labeled pairs; no false positives in the declared scope. The realistic corpus now has 12 verified repository pins, 50 assigned ranges and 62 deterministic reports, but no human label or score. | Weak for production: no completed human labels, no realistic score, no go/no-go decision |
| Rust edits/LSP/tests work | Live rust-analyzer tests and `cargo test` capture; parity bench | Good on the test crate; dataflow and macro/cfg expansion remain absent |
| Live host integrations work | OpenCode has live smoke runs. Codex, Kiro and Claude Code are implemented and untested live. OpenCode Desktop is untested. | Weak: integration status is the largest untested surface |
| Secrets never reach the model | Reference broker, providers, redactor, in-memory session store, metadata-only model-initiated request slice and OpenCode prompt-admission rewrite landed (`core/secrets.py`, daemon `secrets`, `ozagia-secrets`, OpenCode tool/hook); runtime/job/daemon boundaries resolve refs only. The prompt hook is verified against the plugin host fixture, not a live session; the native prompt/UI capture flow and end-to-end live canary coverage are not implemented. | Partial: boundary, request and host-fixture prompt code is tested; the full session guarantee is not established |

Two problems distorted the picture at the start of this audit. Both were
corrected on 2026-11-24:

1. **Plan statuses had lagged the code.** The bounded-prefetch plan said
   "design only" although the planner/ledger exist (integration does not); the
   self-graph/service plan said "proposed" although M0–M4 had landed; the
   session-profile plan had no status but the module, CLI and daemon hook
   existed; the usage-features plan had no completion marker although most waves
   landed. The dated plans and this table now record what is implemented,
   partial or design-only.
2. **The suite was not hermetic on a small `/tmp`.** Job and admission tests
   inherited the production job budget, so `test_codex_integration.py` failed
   when `/tmp` had ~4.5 GiB free. They now inject small test-only limits and
   zero floors/reserves; production admission is unchanged. The suite also has
   whole-file sharding (`OZAGIA_TEST_SHARD=i/n`), used by CI and release as four
   shards. Verified in the declared `.venv`: full suite `6436 passed, 29
   skipped` in 441 s; shard collections summed to 6461, the full collection,
   and all four shards passed. A bare system Python with only `PYTHONPATH`
   remains unsupported for tests that spawn an isolated interpreter.

### The strategic position

The delivery target is Ozagia as the **local, inspectable workflow and agent
system that replaces Dev Manager**. It owns intent, work, context, execution
adapters, evidence and review in one recoverable lifecycle; it can still
connect to external agents where useful. Its differentiators are the graph,
transactional edit path, provenance-aware evidence and honest degradation.
The main risk is over-claiming breadth before the evidence exists.

Therefore the releases are ordered around **trust first, safety second,
operational breadth third, live external integrations last**. New surface area
is not a release theme.


Stage 2 evidence provenance now requires TTY confirmation for CLI operator
claims, bound to the full claim digest and local OS UID; the manual adapter
rejects such claims, and MCP accepts only fixed-validator evidence. The focused
manual/CLI evidence suites pass 38 tests. At that audit point, the target-enabled full run
passed 8,132 tests, skipped 31 and emitted 6 multiprocessing fork warnings in
837.19s on Python 3.14.8 with worker `192.168.40.19`; the December 3 refresh
below supersedes that snapshot. Shared fixed Python-effect
validation now serves MCP and manual callers; focused validator parity passes
29 tests and cross-surface error parity passes 12. Organization identity
and independent provenance checks remain open. Stage 5 now journals exact
nonterminal cancellation requests, polls the canonical journal across
processes, freezes same-attempt effects (and same-link writes for revocation),
and finalizes only after a terminal remote receipt. Both actual-host
cancel-wins and commit-wins cases pass through `run_once`; network-partition
recovery remains open. A bounded journaled generation fence now precedes
assignment replacement on `matt@192.168.40.19`: the canonical store records
the exact request and host receipt before accepting the next lease, and a
pending fence blocks dispatch, finish and other intent events. The focused
portable-checkpoint/SSH adapter/executor group passes 56 tests, including
timeout, dropped-response retry, prior-receipt replay and stale-digest refusal.
This closes the single-host replacement fence slice, not arbitrary partition
reconciliation or distributed worker-pool continuity.

Stage 2 now also exposes durable attempt assignment through the manual adapter,
CLI and MCP. The focused 93-test surface group verifies metadata replay and
consistent refusal of dependency-blocked claims. The selected-worktree OpenCode
MCP smoke exercises queue/start/failed-finish and journal reopen without a
model or network call (3 focused tests). The integrated selected-worktree
mixed-domain harness now closes the local Stage 2 exit; authenticated
assignment authority and organization identity remain open.

Queue assignment also accepts an optional expected revision, checked atomically
before append across store, manual, CLI and MCP; stale callers receive
`outcomes.stale` with no journal change. Focused cross-surface checks pass, but
assignment authority is still unauthenticated. The Stage 3 scorer now reports
paired correctness and per-case time differences, requires a source reference
for each expected label, and includes case-keyed arm outcomes and evidence refs
in schema v3. CLI rendering supports v1–v3. The focused scorer, CLI and package
selection passes 27 tests; this remains analysis capability, not independent
empirical evidence.

A local Qwen3.5 9B runtime probe passed on CPU with immediate unload, leaving
the HyperQwen GPU allocation unchanged. It establishes a smaller-model option
for a future preregistered comparison, but provides no task, cost or expertise
effect evidence.

Stage 3 has two MIT OCW resumption cases with isolated baseline and
with-expertise intents in the primary outcomes journal. The tools-off task-fit
redesign is frozen and registered as protocol v3; an independent Sol review
passed both procedure fit and final controller dispatch checks. Both v3
expertise definitions are activated under agent
`stage3_treatment` (events `or-00000103-0766188bc7dd` and
`or-00000104-f022ef77f803`). The previous v2 Phase 2 work is stale; angular
expertise and baseline work completed, cart baseline failed, and cart expertise
remains queued. Initial guarded preflight failed because HyperQwen had
20.36/23.56 GiB free against the documented 21.91-GiB startup requirement
(`or-00000105-ba1cd10b3cba`). After the two authorized SillyTavern GPU
services were temporarily stopped, preflight passed. Both angular arms
succeeded; the cart baseline exhausted its 8,192-token cap without final text
(`or-00000120-2212484849b1`). Cart expertise was not dispatched. The angular
pair was separately scored as a one-case exploratory check; both responses
pass the frozen requested-interval criteria, but no two-case result or
expertise effect is established. No human review, attention measure or local
cost is claimed. See the [v3 preregistration](results/intent_to_outcomes_stage3_paired_preregistration_v3_2026-12-03.md),
[partial execution record](results/intent_to_outcomes_stage3_v3_partial_run_2026-12-04.md),
and [independent dispatch review](results/intent_to_outcomes_stage3_v3_dispatch_review_2026-12-04.md).
The read-only [policy audit](results/intent_to_outcomes_stage3_v3_policy_audit_2026-12-04.md)
finds v3 non-retryable after the failed cart baseline: the controller requires
a successful predecessor. A separate one-case exploratory review scored Pair
A: both responses pass all frozen requested-interval criteria for 0–4 s. Both
omit the general all-time speed-integral/post-reversal branch, which is not
required by the interval rubric. The scorer found no direct treatment identity
disclosure and no evidence of saved-state use. Labels are unsealed (X=baseline,
Y=expertise); treatment may be inferable from text, so condition-blindness is
not claimed. No effect or two-case result is established; Pair B remains
excluded. Cost, human review and operator attention are unknown/not collected.
See the [pre-score addendum](results/intent_to_outcomes_stage3_pair_a_exploratory_addendum_2026-12-04.md),
[score JSON](results/intent_to_outcomes_stage3_pair_a_exploratory_score_2026-12-04.json),
and review events `or-00000127-4d82d121a407` / `or-00000128-4e9344c8f320`.
A complete comparison needs a new preregistration version and new work IDs.

**Stage 3 v4 design proposal (2026-12-04).** The revised two-case proposal
uses fresh MIT OCW 8.01SC Fall 2016 Problem Set 1 tasks (car/bicycle catch-up
and elevator trip). It now specifies candidate worker prompts and exact input
composition, Phase 1-only acceptance, hidden Phase 2 scoring files, neutral
score packets and condition-key separation. The Phase 2 prompts omit source
facts needed for a unique result until the accepted continuation is supplied.
The draft also specifies balanced random condition order, terminal and skipped
successor handling, and upper bounds of four Phase 2 attempts, 12,288 total
completion tokens and 1,800 requested model-time seconds. The controller now
has a versioned spec scaffold with v3 preserved as the only registered/default
protocol; unconfigured v4 fails before I/O. Eight focused controller tests
pass, including selected-temperature forwarding; Ruff and `git diff --check`
pass. An independent Sol code review approves the v3 scaffold. No v4
configuration exists yet. The first exact artifact package received a revise
verdict before preregistration, bound to manifest SHA
`cb966b263b81421e5ad804814db1e86286de3fbf5a1d1007767cb5ed10ef2adf`. A
A 26-file revision 2 package with manifest SHA
`9a4470e43efe75ccb1fb65e4ed4ddde5f3769c2e93fcb89c8074c96773011646` removed
the worker-visible continuation digest and corrected the main leakage,
assembly, blinding and randomization issues. Its hash-bound review found the
design ready for implementation but not freeze-ready, requiring stronger
review/outcome semantics, source-revision and request-envelope binding, a
corrected Case B counterexample and aligned scoring/label timing. The current
28-file package has manifest SHA
`6893105ef05880900ac78c84cb3e97c1462292e2c7afdb6721df487f9eb89590` and
addresses those findings. Independent Sol review approves this exact manifest
for controller design and
implementation, but not package freeze, preregistration, dispatch or model
calls. Revision 4 amends the technical Phase 1 failure path and approves the
28-file package for controller implementation at manifest SHA
`32e1b9917f466c9ca2649620048162f4fea461a9659c3165e40d3e7b533046fc`; this is
not dispatch approval. `source_revision_id_sha256` stores the canonical
revision digest directly. At this pre-run proposal checkpoint, no canonical
registration or model call had occurred. Controller implementation and
independent review were still required at that point. MIT OCW terms discuss AI training/development and
general reuse; applying them to inference-only evaluation is an
interpretation, not explicit permission. Registration and dispatch are not
authorized. Stage 3 remains open. See the
[v4 proposal](results/intent_to_outcomes_stage3_v4_protocol_proposal_2026-12-04.md)
and the [design-level](results/intent_to_outcomes_stage3_v4_sol_review_2026-12-04.md)
and [package-level](results/intent_to_outcomes_stage3_v4_package_sol_review_2026-12-04.md)
Sol reviews, including the
[revision 2 review bound to its manifest](results/intent_to_outcomes_stage3_v4_package_sol_review_r2_2026-12-04.md).
See the [revision 4 package approval](results/intent_to_outcomes_stage3_v4_package_sol_review_r4_2026-12-04.md),
the [independent controller audit](results/intent_to_outcomes_stage3_v4_controller_independent_audit_2026-12-04.md),
and its [audit addendum](results/intent_to_outcomes_stage3_v4_controller_audit_addendum_2026-12-04.md).

**Stage 3 v4 controller implementation checkpoint (2026-12-04).** The
canonical store validates full registration pins and claim identity; Phase 2
claims recheck the current Phase 1 source, accepted review/output/report,
content-addressed runtime binding and request envelope; expertise claims
require the exact v3 procedure pin, current task-fit review and later
activation. Registration, two-arm skip, blinded packet release and blinded
score are dedicated replay-validated events. Packet release is globally
embargoed until all six works are terminal; it freezes exact controller
outcomes, neutral labels, returned answer and rubric pins, and checks ZIP
layout and metadata. The score API reopens the released answer/rubric and
validates the score arithmetic and mandatory gates under the journal lock.
Condition-key export waits until every returned answer has a canonical score.
The offline lifecycle fixture covers accepted Phase 1, both successful Phase 2
arms, technical Phase 1 failure, pair skips, two-answer and zero-answer packets,
two scores and delayed key release. `test_eval_resumption.py` passes **32
tests**; scoped Ruff and `py_compile` pass. CLI subcommands now cover
registration, reviews, binding, gated dispatch, packet release, score commit
and condition-key release. Live dispatch remains unapproved pending a fresh
independent review and root run confirmation. Stage 3 remained open at this
implementation checkpoint. No operational v4 registration, primary-journal
write or model request had occurred yet; the later guarded run is documented
in the v4 run report. See the
[journal lifecycle checklist](results/intent_to_outcomes_stage3_v4_journal_lifecycle_checklist_2026-12-04.md)
and [controller checklist](results/intent_to_outcomes_stage3_v4_controller_implementation_checklist_2026-12-04.md),
the [stable-checkpoint audit](results/intent_to_outcomes_stage3_v4_stable_checkpoint_audit_2026-12-04.md),
and its [addendum](results/intent_to_outcomes_stage3_v4_controller_audit_addendum_2026-12-04.md).
The required transport/controller changes and offline evidence are mapped in
the [controller implementation checklist](results/intent_to_outcomes_stage3_v4_controller_implementation_checklist_2026-12-04.md).

**Earlier target-enabled repository verification (2026-12-04).** The full suite passed
8,233 tests, skipped 31 and emitted 8 multiprocessing fork deprecation
warnings in 869.03s with worker `matt@192.168.40.19`. Full Ruff, generated
docs (47 pages) and `git diff --check` also pass. See the
[verification record](results/intent_to_outcomes_repository_verification_2026-12-04.md).

**Stage 4 provider revision search (2026-12-04).** A read-only search found
no public live feed with verifiable same-UID before/after event revisions and
a higher `SEQUENCE`. Cal.com issue #22779 records a repeated-reschedule
sequence bug but not a public event history. The PGDay Boston correction
remains the strongest concrete case, but its current ICS lacks sequence
metadata; history-normalized replay is not raw provider conformance. RFC 5546
confirms the revision rule, not behavior of a live feed. Stage 4 remains open.
See the [search record](results/intent_to_outcomes_stage4_revision_feed_search_2026-12-04.md).

The bounded HyperQwen 3.8-27B-to-MCP smoke was rerun against the live local
`qwen3.8-27b` endpoint: one allowlisted queue write, one read, then a reopened
temporary journal with no attempts, gates, decisions or effects. The report
and sanitized artifact digest are current; this remains a structural
conformance smoke, not a completed outcome or Stage 2 exit.

Stage 4 now has a bounded restartable ICS-file/loopback-ntfy supervisor with
explicit route maps, revision-bound notifications and fail-closed uncertain
delivery. Journaled handled items and unmapped occurrences no longer starve
later routes across timer activations, and the optional loopback-filtered user
systemd unit passes static verification. The supervisor/notification/ICS/CLI
group passes 36 tests; the unit remains uninstalled and no live calendar
provider is connected. A disposable subprocess regression now starts the
supervisor CLI twice against the same journal: the second process recovers the
sent receipt and does not send a duplicate. This proves CLI process
replacement, not shared user-manager/host restart or named-human response.

## Plan state audit

| Plan | Documented state | Actual state | What remains | Release |
| --- | --- | --- | --- | --- |
| `2026-11-23_rust_parity.md` | Phases 0–6 done; Phase 7 implemented with limits | Matches | Normalized SCIP cache, Rust dataflow, `migrates_to` graph edges, test mapping, macro/cfg expansion | 0.6 |
| `2026-11-18_deep_review_orchestrator.md` | Phases 0–1 done; 2 largely; 3–4 partial | Matches | Realistic corpus and human labels, broader SCA/IaC/config depth, model-pass quality evaluation, go/no-go | 0.2 |
| `2026-11-17_self_graph_service_unification_model_api.md` | Implementation plan; M0–M4 done, M5–M6 partial | M0–M4 implemented; M5 partial (linked/research/action joins, Ocelot research projection, secret boundaries); M6 has an offline harness and one live run invalid for the map arm | M5 Ocelot/live-service integration; a valid M6 matched-arm result and opt-in rollout | 0.4 |
| `2026-11-17_session_secrets_ui.md` | Request and prompt-admission slices implemented | Core broker, providers, redactor, session store, model-initiated request/fulfil/decline (daemon, CLI, OpenCode tool) and the OpenCode `prompt` hook (capture/rewrite plus mention remapping, verified against the host fixture) are implemented; the native UI is not, and the hook has no live-session run | Native prompt/pill, HTTP fallback, persistence UI, revoke/expiry UI, live-host canary and prompt-storage review | 0.3 |
| `2026-11-17_session-profile-instrumentation.md` | Implemented in part | Core store, CLI, daemon events, OpenCode subscriber and TUI slot exist; Codex/Kiro/Claude hook capture exists offline | Live host verification, status/console rows for host lifecycle counters | 0.3 |
| `2026-11-18_bounded_graph_prefetch.md` | Offline primitives implemented; MCP integration not adopted for 0.3 | Offline planner, safety checks and ledger implemented (`core/prefetch.py`); the 2026-11-25 decision keeps them unwired because the measured benefit is small and the lifecycle risk is high | Revisit only with larger-repository measurements and the acceptance tests | 0.3 decision |
| `2026-11-17_opencode_intent_graph_retrieval.md` | Stages A–C done; D partial; E initial offline check | Matches | Broader shell/task intent linking, richer paired and end-to-end evaluation | 0.4 |
| `2026-11-17_federated_graphs.md` | Base delivery plus declared-dependency, stable-identity, relation/API, bridge and supergraph slices | Discovery, explicit members, qualified identities, status/search/node inspection, cross-repo checks, declared dependency links, stable declared ids, repository families/relationships, contract-first API references, explicit API consumer/test edges, adapter-declared dynamic bridges, an optional persisted relationship supergraph, and opt-in family ranking landed | Representative real-query family-ranking evaluation, full node-union supergraph, incremental member cache/freshness certification, SCIP identities, org manifests/access control | 0.4 |
| `2026-11-27_repo_relationships.md` | Implemented 2026-11-27 | Matches; W5 bridges, W6 supergraph and opt-in W7 family ranking landed in the same batch; fixture, real-snapshot near-tie and curated-task robustness checks recorded | Representative real-query family evaluation with adequate retrieval; docs-derived API references; full node-union supergraph; organization manifests | 0.4 |
| `2026-11-27_batch_completion.md` | Complete 2026-11-27 | Matches; Ocelot second slice, Bigville integration, relations/API, bridges, supergraph and family arm are landed; 7,326 tests pass, generated docs and `REPO_SHAPE.md` current | Live Ocelot model-task eval (approval-gated); UI panel; representative real-query family evaluation | — |
| `2026-11-27_federated_code_search.md` | Complete 2026-11-27 | Opt-in `federation.code_search` over current member source, CLI/MCP modes, caches outside members, and a 62.5% hit@5 curated-task replay versus 0% for graph search; code mode is relevance-only | Broader federated retrieval evaluation; family-aware code ranking remains unproven and is not shipped | 0.4 |
| `2026-11-27_intent_to_outcomes_stage1.md` and [`delivery plan`](plans/2026-11-27_intent_to_outcomes_delivery.md) | Stage 0 historical baseline and Stage 1A local slice complete; Stage 1B native CLI/effect/reconciliation/replay, offline harness stub, local HyperQwen 3.8-27B graph-mode smoke and pre-registered paired-frame pilot (synthetic tasks), and deadline projection demonstrated; Stage 1B provisional exit passed for local/offline progression; the exact human-review gate for the real HyperQwen-managed outcome was approved and the exact proposal applied through the canonical primary-checkout journal (2026-12-02); empirical characterization remains open; Stage 2 local/offline exit passed (2026-12-02); Stage 5 stated exit passed on 2026-12-03; Stage 3 has two single-case real issue runs (pytest #15284 with DeepSeek V4.1 and NumPy #32401 with HyperQwen); both reproduce their reported defects but fail accepted-PR regression checks; the NumPy run bypassed the live-driver factory gate, a documented procedural deviation now blocked by the hardened dispatch guard; the NumPy baseline also independently passes selected full `numpy/ma` and core suites (see its dated result); Stages 3, 4, 6 and 7 remain open against their full exit criteria | Durable `<state>/outcomes/` journal, edit/effect adapter, validation evidence, revision-bound gates, versioned view/CLI and disposable-Git recovery proof are implemented. Added `outcomes effect-local` and `outcomes reconcile`; local apply, validation and idempotent replay passed in an isolated clone. The prior clean full suite passed 7,908 tests, skipped 30 and emitted 8 multiprocessing fork deprecation warnings in 770.16s on 2026-12-01. A later full run after retry parity passed 7,911, skipped 30, and had 3 graph-surface snapshot failures because the expected list omitted `outcomes_work_retry`; those snapshots were updated and `tests/test_graph_surface.py` passed 33. A fresh full run after the Stage 4 catch-up fix passed 7,915 tests, skipped 30, and emitted 8 multiprocessing fork deprecation warnings in 770.04s. A full run after the Stage 3 nullable unmetered-cost scorer, Stage 4 calendar/systemd/notification changes and the loopback-only notification CLI, Stage 5 actual-host lost-response reconciliation, Stage 6 capacity lifecycle and Stage 7 signed-package fetch lifecycle passed 8,048 tests, skipped 31, and emitted 8 multiprocessing fork deprecation warnings in 811.38s on 2026-12-02 (Python 3.14.8; target-enabled with worker 192.168.40.19). The prior clean run includes manual expertise authoring, settings policy, quota calibration, calendar import/due pages, stale-sequence and cancellation fencing, corrected MCP surface snapshots, the Stage 2 accessible list and interruption surfaces, and Stage 2 exact-link pinning and Stage 3–5/7 regressions. This supersedes older full-suite snapshots below. The focused core/graph/MCP/manual/mixed-domain run passed 181 tests in 7.12s after adding any-parent joins; a later MCP/graph-surface/harness run passed 125 tests in 39.02s for validator-generated evidence. The full-suite refresh above includes both changes. A focused MCP/graph-surface/harness run then passed 125 tests in 39.02s after adding validator-generated evidence; the full suite includes that tool too. The previous focused outcomes/MCP/graph/harness/host-client snapshot passed 630 tests, 1 skipped in 66.00s before the final settings-policy/quota-evaluator refresh after join readiness, snapshot-bound schedule catch-up, ambiguous-create reconciliation, wrong-gate confirmation refusal, the local worker handoff fence, revision-bound journaled consultation responses, gated resolution, CLI consultation responses bound to local OS UID, manual response API refusal without authenticated respondents, and read-only pending/proposed/resolved consultation status projections in manual/MCP/CLI, manual bounded list/event reads and work/graph mutations, MCP idempotent queued-work creation with dependency validation and bounded revision-checked typed graph persistence, paginated return-to-work and replay-validated forecast reads, CLI forecast recording from explicit measurement/attempt cohorts, a fake OpenCode integration proving the outcomes tools target the selected clone, TTY-confirmed current-revision operator evidence through CLI, with manual evidence claims refused and the shared fixed validator available through manual/MCP, atomic evidence-gated attempt start/finish through CLI/manual/MCP, held-out scoring with cost/time per verified outcome, logical shared-slot reuse/isolation, restart-safe telemetry cooldown, local due-occurrence execution, replay safeguards and bounded-backlog restart continuation, spawned-process graph peer completion, offline expertise-package transfer with CLI listing/scoring and confirmed activation/revocation, required-gate replay, and subprocess replacement resume; see the delivery plan for coverage. The Stage 5 portable-checkpoint suite now passes 23 tests, including replacement admission, local subprocess journal reopen/resume, refusal of stale-generation file effects, and cooperative same-process cancellation signaling; peer handoff over remote transport and remote fencing remain open. The settings preview/gate/apply/rollback surface is now also reachable through manual/MCP adapters, with approval recording kept in the interactive CLI; a selected-worktree harness test and 155 focused MCP/settings/graph/manual/harness tests pass. MCP rejects caller-asserted evidence because it cannot authenticate provenance; fixed-validator evidence remains available for journaled applied Python effects; the combined Stage 2/4/5 regression run passes 195 tests. The refreshed full suite passed 7,964 tests, skipped 30 and emitted 8 multiprocessing fork deprecation warnings in 791.86s on 2026-12-02; this includes the settings, evidence-recording, restart-cursor, first-useful-action capture, Stage 5 prohibited-fallback, Stage 7 payload guard and MCP signal-cleanup increments. The latest target-enabled full suite passed 7,992 tests, skipped 30, and emitted 6 multiprocessing fork warnings in 798.37s; all three actual-host SSH tests ran against 192.168.40.19, including gated branch execution and the sandbox-only stale-generation/base-hash fence prototype. A separately pre-registered local HyperQwen frame pilot passed its hidden outcome criterion 3/3 with caller evidence and 0/3 without it; its single related holdout passed 1/1. This is a one-task model-specific signal with unknown sampling default, not causal evidence or an Ozagia outcome. The Stage 3 first-useful-action path has 102 focused measurement/reachability/CLI tests; no real observations are claimed. Stage 7 enqueue now requires an unchanged `prepare_batch` payload to prevent accidental sparse-cohort bypass; it does not authenticate cohort membership. The prior full run exposed leaked MCP SIGTERM state; restoring the previous handler fixed it, and the new full run passes. Changed-file Ruff, generated-doc checks and `git diff --check` pass. Repo-wide Ruff still reports four pre-existing unused-variable/import findings in unrelated Dev Manager evidence tests. The scoped view and journal now have a direct reconciliation record covering status, blocker, evidence and gated operations. That clone also refused stale-base, revoked-grant and stale-revision effects without overwriting their targets. A separate disposable workspace demonstrated uncertain-effect reconciliation after journal reopen and duplicate replay without rewriting the target. A deterministic OpenCode harness stub exercised the local effect. A separate synthetic coding task completed through graph-mode with the local HyperQwen 3.8-27B model; no Ozagia outcomes lifecycle was recorded for that task, and the first-three-real-outcomes measurements remain open. The deadline projection has a fixed action menu and unknown/missed/admissible classifications, compared with two disposable journal histories and linked validation evidence. Bounded journal-backed operator measurements include a distinct directly timed `operator_attention` event summarized separately from run duration; the opt-in `ozagia agent --sample-process-tree` path captures RSS/PSS/process/thread data through cleanup. The approved pilot logs one decision request/record pair; real attention and context-regain observations remain uncollected. The exact-diff review gate and isolated outcome are finalized. The canonical store boundary is decided: retain the journal as the sole writer through Stages 1–3; Ocelot substrate adoption requires separate conformance evidence. Dev Manager is historical comparison and optional migration source, not a runtime or delivery dependency. The Stage 0 source-pin gap limits comparative claims only. Stage 2 local/offline and Stage 5 constrained stated exits are passed; Stages 3, 4, 6 and 7 remain open against their full exit criteria. Stage 2 local/offline implementation started on 2026-12-01 under the provisional gate and working contract. Its local/offline slice now validates and journals typed, revision-bound workflow graphs; supports exact-gated branch selection, shared-child readiness, typed prerequisites, all/any join readiness and skipped-work replay; exposes `work-add`, `workflow-set` and the three-step branch approval CLI; and provides outcomes list/view/event reads, idempotent work creation, bounded revision-checked graph persistence, and revision-bound branch gate/selection tools through MCP; CLI decisions now require typed gate-specific terminal confirmation, and MCP cannot record approvals; it now records only fixed validator-generated evidence for applied current-revision Python effects. Branch selection requires an independently recorded operator decision. A repository settings transaction workflow now journals preview, approval, apply/rollback starts, receipts and conflicts; stores owner-only preimages; performs digest-conditional writes; and reconciles after restart. Settings previews now pin the code-owned operator-approval policy; arbitrary weaker labels are rejected and every write requires a separate exact decision. Dynamic policy administration and organization identity remain open. Explicit 30-day-default artifact cleanup uses journaled crash recovery and preserves unresolved/open rollback transactions. Stage 3 has a pure empirical forecast/backtest calculator, journal-persisted forecasts with revision-pinned inputs and replay-verified output digests, and an offline quota calibration evaluator that groups supplied readings by pricing version, cache share and concurrency. `run_verified` requires current-revision start and finish measurements and evidence linked to that finish; `record_forecast_from_measurements` derives verified status and time from journaled starts and verification, while `record_forecast_from_attempts` derives from canonical attempt lifecycles and qualifies success only with current linked evidence; both pin and replay source refs. Cohort membership and follow-up remain caller-selected, and measurements are manual rather than authenticated or attempt-linked. Journal-atomic quota admission and settlement replay cover overlapping windows; active hard windows now require a fresh, one-attempt reservation at attempt start, including retries and scheduled local recovery, and replay enforces window coverage. Manual and CLI surfaces admit/list/settle quota reservations from bounded caller-supplied readings; MCP exposes only a paginated read-only projection. Caller-supplied cohorts/window readings, empirical held-out expertise comparison (the offline scorer now reports cost/time per verified outcome but has no empirical cases), real metering and calibration remain open. The `expertise-define` CLI records manual immutable expertise versions with provenance/applicability, inactive until separately terminal-confirmed activation; a reviewable resume-from-state candidate is documented. `expertise-check` and its manual/MCP read projections report dependency gaps, and attempt start resolves and pins active prerequisite closure with replay validation. Local executors receive active expertise pinned to running attempts; expertise revocation atomically cancels affected attempts and work, refuses unresolved effects, and signals a cooperative same-process cancellation event. It cannot forcibly terminate uncooperative or remote executors. Stage 4 journals synthetic occurrence/reschedule and data-only, revision-bound reevaluation decisions with work-scoped idempotency; snapshot-bound due-schedule catch-up excludes superseded or completed revisions. The read-only return-to-work summary projects milestones, decisions and blockers with continuation cursors and is exposed through paginated CLI/MCP reads. Synthetic due `proceed` occurrences can now start one journal-claimed bounded local executor; restart recovery also resumes current admissions committed before attempt/result, while preserving the unique executor-entry fence. No external calendar provider is read; an opt-in bounded ICS-file supervisor imports a user-maintained export and dispatches explicitly routed loopback ntfy notices with canonical holds and receipts, without starting work or resolving gates. The local `advisory-timeout` CLI records a replay-checked, configured `notify` timeout hold in the canonical journal without starting work. `calendar-import` atomically loads bounded local one-shot iCalendar exports, hashes source identity and UID provenance, and defaults to inspect-only scheduling; `calendar-due` pages a read-only queue snapshot across restart. Exact-link local project scopes now have journaled grant/revoke and effect-time checks; CLI scope commands are available. Remote provider writes (the local JSON CAS adapter and restart reconciliation are implemented, with an uncooperative-editor race remaining), authenticated policy resolution, authenticated consultation respondents/policy and read/status/error parity, and join policies beyond the implemented all/any readiness policies, live event provider, full remote replacement contract, a constrained remote JSON backend effect adapter with canonical prepare/complete/reconcile receipts now passes a disposable host smoke; general target/provider fencing remains limited, concurrent peer dispatch, provider capacity lifecycle, and telemetry publication/distribution remain open; sequential gated graph-branch execution and checkpoint resume now pass over SSH on 192.168.40.19, while remote peer recovery against the sole canonical journal is unproven; portable checkpoints persist and replay in the canonical journal, and a local handoff event now advances the attempt worker/lease while fencing stale finish and effect writes. A durable per-generation resume claim allows retry after handoff-before-claim, admits at most one executor per lease, and requires a newer generation to recover after a claimed executor is lost; revision, scope and effects are rechecked immediately before executor entry. The same-process resume contract and a subprocess reopening the journal after handoff are tested. A stale-generation local file effect is refused before target mutation. A bounded local `run_graph_peer` path now lets two distinct processes complete gated graph-only branches and a join over one canonical journal. Return-to-work summaries are exposed by paginated CLI/MCP reads; local forecast recording/listing is exposed in CLI, and replay-validated saved forecasts are readable through MCP. Sequential SSH execution of a gated graph branch and portable checkpoint resume are now tested against 192.168.40.19, but cross-host outcomes-graph state transfer, remote peer recovery against the sole canonical journal and concurrent peer handoff remain unproven. The fixed-path generation prototype is distinct from the constrained canonical-journal `SSHJsonBackendAdapter`; that adapter is limited to one disposable JSON target, and broader provider support remains unproven. The mesh has advisory messages/leases, and the Ozma bridge has no approved transport contract or live shim. Stage 6 has a journal-backed local slot lifecycle, a real opt-in rootless Podman create/inspect/drain/release run against a cached immutable image (no network/mounts/devices; enrolled-host claim preserved), an idempotent journal-receipt provider-contract simulation (including lost-create recovery), and replay validation requiring a matching create→drain→release lifecycle; cloud provider pool return, credits and billing receipts remain open. Stage 7 has the local privacy fixture plus an offline expertise package export/import path; package imports are compatibility-checked, provenance-pinned and inactive until explicit evaluation/activation; malformed Unicode input maps to a typed validation error, and detached Ed25519 signatures can authenticate imports against an explicitly pinned public key. There is still no publication or remote fetch path. Queue payloads are ephemeral, while an opt-in canonical-journal mode retains only coarse bucket dimensions, revision and a 30-day cooldown expiry across restart and opt-out. This does not authenticate cohort membership or coordinate independent publishers. Live/model and external effects remain approval-gated. See the [stage audit](results/intent_to_outcomes_stages2_7_readiness_2026-11-30.md), [Stage 2 contract](plans/2026-11-30_intent_to_outcomes_stage2_contract_draft.md) and [provisional starting baseline](results/intent_to_outcomes_starting_baseline_2026-12-01.md). See the [Stage 1B plan](plans/2026-11-27_intent_to_outcomes_delivery.md), [Stage 3 real-case preregistration](results/intent_to_outcomes_stage3_real_case_preregistration.md), [Stage 4 local systemd/ntfy report](results/intent_to_outcomes_stage4_systemd_local_notify_2026-12-02.md), [native pilot evidence](results/intent_to_outcomes_stage1b_native_pilot_2026-11-30.md), [managed HyperQwen pilot and pending human-review gate](results/intent_to_outcomes_stage1b_hyperqwen_managed_pilot_2026-12-02/README.md), [HyperQwen frame-smoke report](results/intent_to_outcomes_hyperqwen_frame_smoke_2026-12-02.md) and [optional adapter audit](results/intent_to_outcomes_stage1b_host_integration_audit_2026-11-30.md). | Add organization-level respondent authentication and organization-managed policy administration (the CLI response binds a TTY-confirmed response to the local OS UID; the manual adapter refuses respondent submissions because it cannot authenticate them, and low-level caller refs are not credentials; settings writes use a code-owned local approval rule); consultation, return-to-work and paged replay-validated forecast reads exist in CLI/MCP/manual; work interruption and failed-work retry now have manual/CLI/MCP entry points with exact revision/revocation checks; retry preserves prior failed attempts and does not launch work; the accessible terminal list/view includes evidence refs, operation proposals and generic fallbacks, assignment-driven accessible Home activity is verified across worker replacement and reopen with the journaled local capacity pool; graphical Home remains open; invalid-workflow validation, stale queued-work creation, stale attempt-start/finish and workflow-graph revision preconditions are consistent across store/manual/CLI/MCP; MCP list/show/events now return stable typed read-error codes like CLI/manual; broader error and mutation parity remains open; add join policies beyond the implemented all/any semantics, remote-provider write evidence and a trusted human-decision path for MCP; complete revocation fan-out across work and broad mutation-surface parity. Constrained same-host SSH effects now journal-poll cancellation requests; portable replacement/resume is fenced while a request is pending, and fake-SSH recovery passes when the remote receipt survives and becomes reachable; permanent loss of remote receipt state remains unresolved by design. Typed `depends_on` edges are enforced as all-parent prerequisites by readiness and queue/start; joins support all-parent and any-successful-parent policies, while other join policies and synthesized merge work remain unimplemented. Exact-link local project scope is implemented as a starting slice. Connect forecast cohorts and provenance to authenticated measurements; run and independently validate the held-out expertise comparison (the offline scorer is ready), plus allowance calibration against real metering. Stage 4 now has an optional persistent systemd timer that records conservative advisory holds in the canonical journal; it is not installed and does not send or resolve gates. Return-to-work summaries now render calendar execution and notification states with refs while omitting message content; a consultation node can pin named local TTY UIDs and reject other response accounts, but organization identity, delivery to a person, and provider reschedule recovery remain open. Finish the remaining Stage 4–7 exits: verified external event-source recovery, installed OS service supervision, named-human verification, concurrent peer recovery and remote fencing/reconciliation against the sole canonical journal (a constrained single-target remote effect adapter on 192.168.40.19 now passes a dropped-SSH-response recovery test: the remote write commits, its response is lost, and the canonical journal is reopened and reconciled from the remote receipt), local Podman drain/release crash-window recovery now passes fault-injection tests; provider-backed capacity receipts and cost remain open, authenticated privacy-gated cohort measurement and publication, before separately approved live adapters. Capture resume-to-first-useful-action separately from attention time, and collect conversational, attention/context and real-memory characterization across the first three real Ozagia outcomes; record one small model-specific frame pilot but keep its inference provisional; replicate on independent tasks, gather the first three real Ozagia outcomes, and make no productivity-gain claim. | — |
| `2026-11-16_sre_iac_extensions.md` | Offline workstreams implemented; live remains | Matches | Live cloud/cluster providers, semantic IaC validation, broader config families, real-host relay matrix, remote background services | 0.5 |
| `2026-11-16_iac_cloud_context.md`, `2026-11-16_runtime_services_tunnels.md` | Implemented offline | Opt-in source-only IaC context and the offline runtime/service/tunnel layer are implemented; live remote operations are not | Live cloud/cluster state, remote service ownership, measured savings | 0.5 |
| `2026-11-16_ui_and_agent_features.md` | Waves merged | Matches; "Not yet" list still open, except project-model config migration, which landed in 0.1.5 | Live Desktop smoke, live model/provider adapters, live security tool matrix/DAST | 0.1.5 / 0.3 |
| `2026-11-16_usage_features_plan.md` | Waves 1–4 implemented | Waves 1–4 implemented (Codex/Kiro, ledger, jobs, structured data, affected tests, lint, path resolution, ownership, replace, ops graph, research positions, fetch fallback) | Measure the claimed savings; live Codex/Kiro verification | 0.1.5 |
| `2026-11-16_v4_open_issues.md` | Implemented with review fixes | Matches | None required for this roadmap | — |
| `2026-11-17_cross_repo_checks.md`, `2026-11-17_env_failures_timing.md` | Implemented | Implemented | SCIP-precise identities, scale/live timing validation | 0.4 / 0.1.5 |
| `2026-11-16_ozma_integration.md`, `2026-11-16_proactive_context.md`, `2026-11-16_repo_review_and_goals.md` | Third delivery / implementation notes | Implemented, including an optional loopback HTTP transport for the engine and context provider; full Ozma protocol conformance, a general watcher, live benchmark and live goal runs remain | As listed per document | 0.4 |
| `2026-11-17_self_graph_ab_testing.md`, `2026-11-17_self_graph_execution.md` | Pilot partly executed; execution plan historical | Pilot partly executed; execution plan superseded | A frozen valid paired run before changing defaults | 0.4 |
| `2026-11-26_ocelot_workspace.md` | Implemented 2026-11-26 | Optional adapter, seed graph/impact, test plan, engine/worktree doctor, Rust/Python/seed bridge, seed validation, research map, preview-first seed editing, explicit boot/registry editing, agent context, OpenCode session hint, offline planner evaluation, MCP tools and CLI landed; live model-task gain remains unmeasured | Live Ocelot model-task gain; UI status panel not built | 0.2–0.3 candidate |
| Research plans (`reference_layer`, `deferred_research_work`, `paper_review`, etc.) | Landed stages A–D | Matches | Reproducible review package, labeled literature evaluation, OCR/PDF limits | 0.6 |
| `2026-11-15_*` research/position papers | Historical or re-homed | Not release work | Keep as design input | — |

**Intent-to-outcomes status (2026-12-02).** Stage 1B's local approval and
application milestone is complete: the user approved the exact proposal and
the primary checkout records its application in the canonical outcomes
journal. Empirical characterization remains open; keep the canonical outcomes
journal as the only workflow writer. A disposable local HyperQwen 3.8 27B
run now proves an instructed model can call outcomes work-add, receive its
result, inspect the journal through read-only MCP, and return a final summary;
it did not complete or authorize work. The supported `ozagia agent --mcp`
path now also has a server-enforced two-tool allowlist and a local HyperQwen
write/read smoke; an unavailable tool call was denied, and the reopened journal
still had no attempts or effects. A manual evidence-write mismatch is fixed:
the manual adapter enforces the same current-revision precondition as CLI/MCP.
Stage 4 also polls a bounded owner-checked local ICS export before each
supervisor cycle and imports it into the canonical journal; a reschedule
between polls was executed once after its due time. `outcomes
calendar-notify-local` exposes the one-shot journaled local ntfy dispatch through
the CLI; an actual loopback receipt survived canonical journal reopen while a
required gate remained pending.
Stage 5 also passes a concurrent local+SSH graph-peer test against one canonical journal. Stage 6 now has a real rootless Podman
provision/inspect/drain/release check with an immutable local image and no
 network. Stage 5 now has a constrained remote JSON effect adapter that records
prepare/complete receipts in the canonical journal and passed one disposable
write/reconcile smoke on `192.168.40.19`. These close local conformance gaps
only: the latest target-enabled full suite passed 8,132 tests, skipped 31 and
emitted 6 multiprocessing fork warnings in 837.19s on Python 3.14.8 with SSH
worker `192.168.40.19`. This clean run supersedes the preceding intermittent
actual-host SSH failure. Stage 2
local/offline exit passed on 2026-12-02 through mixed-domain parity in the
selected-worktree harness. Remaining full-exit evidence is: Stage 3 independent
expertise evaluation and real metering; Stage 4 live event/calendar provider,
user-manager activation and reboot recovery, named-human verification,
configurable identity/intake limits and fresh staffing inputs; Stage 5 general
network-partition fencing/reconciliation and managed-worker-pool Home
continuity (a bounded live local HyperQwen request through the gate-bound
runner returned HTTP 200 under a temporary journal; see the [smoke
record](results/intent_to_outcomes_stage5_hyperqwen_runner_smoke_2026-12-02.md).
Actual-host tests confirm exact old-request replay is blocked by its receipt
tombstone; the December 3 journaled fence additionally rejects new stale-
generation digests during constrained single-host handoff. Neither establishes
general partition recovery or a distributed worker pool); Stage 6 cloud cost/credit
receipts and provider-boundary pool return; Stage 7 authenticated cohort
membership/publication and a live download origin/consumer (the signed local
import, independent controls and pooled/local comparison path now pass focused
tests). HyperQwen here is the local Swift 1.5 Qwen3.8-27B W4A16
checkpoint served through the `qwen3.8-27b` API alias. The original paired-
frame smoke and a preregistered same-task exploratory replication used that
service: original full outcome A 3/3 vs B 0/3, replication A 2/3 vs B 0/3
(one A timeout). This repeats the direction on the same synthetic fixture;
it is not an independent-task or causal estimate, and sampling defaults remain
unknown. Independent-task replication and the first three real Ozagia outcomes
remain open. Setup/profile details are in
`~/code/setup/services/hyperqwen/README.md`. A host-gated Stage 5 test now
also exercises the constrained `replace_json` cancel/commit fence against
`matt@192.168.40.19`: cancel-first yields a typed no-write receipt and
canonical failed/no-write effect; commit-first returns applied and is not
relabeled cancelled (2 actual-host race cases passed). The event can be passed
to the adapter explicitly, but the production scope-revocation path does not
currently call it; in-flight revocation and partition recovery remain open.
Separately, the existing safe-task test confirms cooperative stop after
exact-scope revocation when SSH remains available. The disabled-by-default
website Worker cohort API contract has seven fake-D1 tests, including Worker
route integration and scheduled expiry cleanup; it has no configured binding/secret and does not
authenticate cohort membership. The worker still does not read workflow state; keep
`<state>/outcomes/` as the sole workflow store and do not add a worker-side
journal replica. The Stage 3 pilot assessment records why the existing
synthetic HyperQwen frame study cannot stand in for independent real-work
expertise evidence and defines the next defensible measurement path
([assessment](results/intent_to_outcomes_stage3_pilot_assessment_2026-12-02.md)).
Stage 2 now refuses manual-adapter approval writes because actor labels do not
authenticate a principal; the interactive TTY-confirmed CLI remains the only
human decision path. Stage 4's CLI calendar importer now uses the hardened
owner-checked snapshot reader, and optional systemd user units poll inspect-
only imports; they are uninstalled and do not dispatch work. Stage 5's local
disconnect regression preserves an uncertain attempt through reopen and
refuses automatic duplicate dispatch.
Stage 7 now has a bounded signed expertise-package fetch/import path: exact
host/version/digest pins and a local Ed25519 key are checked before the
inactive package enters the canonical journal. A disabled-by-default Worker
API provides publisher-token-gated immutable storage and public retrieval;
loopback/fake-D1 tests pass, but no public service was configured or contacted.
The exact evidence and limits
are in the [delivery plan](plans/2026-11-27_intent_to_outcomes_delivery.md)
and [readiness audit](results/intent_to_outcomes_stages2_7_readiness_2026-11-30.md).

### Intent-to-outcomes audit refresh (2026-12-03)

The delivery plan remains active: Stage 1B's local exact-proposal approval and
application are complete. Stage 3 now has two single-case runs on separate
open-source issues, neither using resume expertise. The pytest #15284 DeepSeek
V4.1 Flash run passes the issue reproduction but fails three accepted PR
conversion-count checks. The NumPy #32401 local HyperQwen run fixes the issue
reproduction and passes its added test but fails both accepted PR fill-value
tests; the exact accepted-merge control passes both. These are instrumentation
results, not a matched expertise comparison or exit pass. Stage 3 empirical
characterization remains open. Stage 2 local/offline exit passed on 2026-12-02; Stages
3–7 remain open against their full criteria. The delivery plan now defines a
completed-task selection and verification method, with separate uses and limits
for each stage; the pytest task is its first registered case. The NumPy task is
also registered in the canonical outcomes journal and its baseline evidence is
linked from the delivery plan. The method now
also admits frozen science/engineering repository work and textbook or
authoritative website exercises with published answers/rubrics. For Stage 3,
those sources qualify for a resume comparison only when the task has a
meaningful multi-step state to resume and independently reviewable acceptance
criteria; short answer-only exercises remain correctness/workflow checks.
OpenStax
University Physics Chapter 6 problems 25 and 37 are recorded as candidate
structured mechanics tasks; problems 25 and 37 each have a frozen prompt,
independent calculation, published answer and rubric. Local HyperQwen scored
problem 25 4/4 after an initial empty-response failure and problem 37 5/5; the
latter includes a provisional sampled GPU-board energy estimate. Neither run
measured expertise/resumption or operator attention, and local dollar cost is
unknown. The same resume expertise v1 is now defined inactive on both intents;
a cross-intent idempotency-key collision found during this setup was fixed, with
24 expertise/CLI tests passing. These are structured answer evidence, not Stage
3 expertise or operational productivity evidence. See the [task card](results/intent_to_outcomes_structured_science_task_2026-12-03.md). At this audit
refresh, the then-
latest target-enabled run passed 8,132 tests, skipped 31 and emitted 6
multiprocessing fork warnings in 837.19s on Python 3.14.8 after the Stage 5
journaled fence increment. The later December 3 verification below supersedes
that result. The run
includes the preceding 127-test bounded ICS notification/attempt-queue/CLI
group, the six-test opt-in actual Podman create-receipt-loss lifecycle, and the
56-test focused Stage 5 fence group; the local notification service uses
explicit route data and no cloud endpoint.
Stage 7's signed package fetch/import and
Worker publication contract have local test coverage, but no public fetch, D1
configuration or deployment occurred. See the [delivery plan](plans/2026-11-27_intent_to_outcomes_delivery.md)
and [Stages 2–7 readiness audit](results/intent_to_outcomes_stages2_7_readiness_2026-11-30.md)
for current evidence and remaining exit criteria. The canonical workflow store
remains the `<state>/outcomes/` journal. The latest focused Stage 2 checks pass
29 tests for shared manual/MCP validation and 12 for cross-surface error
parity. A local HyperQwen run produced a documentation proposal in an isolated
snapshot, which the user later approved by exact action digest and applied to
the primary checkout through `effect-local`; the current canonical journal
records the approved gate, decision, effect, validation, satisfied outcome and
intent transition. See the linked
[Stage 1B pilot report](results/intent_to_outcomes_stage1b_hyperqwen_managed_pilot_2026-12-02/README.md). Stage 7 has a local signed-package lifecycle regression (41 focused tests) and an offline roster/member-attestation verifier wired as a prerequisite to local estimator release (33 membership/baseline/queue tests). No real organization key is configured, no external publisher enforces membership, and no public deployment or live fetch lifecycle has been verified. Stage 3 history audit rejected past implementation commits as expertise held-outs because their task registrations, applicability and independent acceptance evidence are absent. Stage 6's cloud exit still needs a selected provider/Docker service, covered credit scope, approved spending cap, and real provider receipts/metering; local Podman fixtures cannot substitute for those.
Stage 2 now also fails closed on arbitrary MCP evidence claims; 99 focused MCP/graph/server tests pass, while org identity and broader parity remain open.

After the prior 8,132-test snapshot, Stage 5 gained the canonical request/receipt
fence for SSH assignment replacement. The request is journaled before remote
I/O, the acknowledged receipt is journaled before accepting the new lease, and
pending handoffs block dispatch, finish and other intent events. The focused
portable-checkpoint/SSH adapter/executor suite passed 56 tests against
`matt@192.168.40.19`, including timeout, lost-response retry, exact old receipt
replay and stale-digest refusal. This is bounded single-host recovery evidence;
general partition recovery and distributed worker-pool continuity remain
open. The repository-wide rerun completed successfully at 8,132 passed, 31
skipped and 6 warnings in 837.19s.

Stage 4 now also has one bounded transient systemd integration: a local ICS
snapshot produced a required pending review gate, a loopback ntfy 2.38.3 notice
was sent, and journal reopen confirmed the matching receipt and no authorized
attempt/effect. The required gate remained visible in the return-to-work
summary. This does not establish a persistent supervisor, live calendar
recovery or a verified human decision. See the [Stage 4 report](results/intent_to_outcomes_stage4_systemd_local_notify_2026-12-02.md).

## Roadmap at a glance

| Release | Theme | Outcome | Primary plans |
| --- | --- | --- | --- |
| **0.1.5** | Green and truthful | Every claim has a test or an explicit "untested"; main is green on a clean host; plan statuses match code | Usage feature measurement, UI "Not yet", integration matrix |
| **0.2.0** | Evidence-grade review | Deep review has a reproducible, human-labeled quality result and a published go/no-go; blocking remains caller-selected | Deep review Phase 2–4 |
| **0.3.0** | Safe, observable sessions | Secrets never enter model context; session/usage/job data is visible without content | Session secrets UI, session profile, status expansion |
| **0.4.0** | Connected repositories and model API | Multi-repo context and the model-facing API are proven on fixtures and matched evaluations, still opt-in | Federation follow-ons, self-graph M5–M6, Ozma context provider |
| **0.5.0** | Guarded live operations | Live AWS/Kubernetes/relay paths are usable under explicit approval, policy, audit and redaction | SRE/IaC extensions, relay backends |
| **0.6.0+** | Depth and research | Precise Rust layers, evidence-driven language expansion, auditable research packages | Rust Phase 7 leftovers, research P1 |

Rough sequencing, not commitments. 0.1.5 is a short stabilization release;
0.2–0.4 are multi-week efforts gated by external evidence and host APIs. No
calendar date is promised.

## Release principles and gates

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

## 0.1.5 — Green and truthful

**Outcome:** a new user can trust the install and the documentation; a
maintainer can trust a green suite.

**Progress (2026-11-24, re-run 2026-11-25):** suite hermeticity and four-way
sharding landed (6461 collected items; full suite `6436 passed, 29 skipped` in
441 s; all four shards green); plan and feature statuses reconciled against
code and tests; the integration matrix and doctor/status health landed;
`ozagia config migrate` copies the four project-model tables; security
hardening added exact static-finding allowlisting and removed reference false
positives; release verification is recorded in
`docs/results/release_check_0.1.5_2026-11-24.md`. The tree is committed as
`4d3ff1f` (no tag), and the committed-delta review has no blocking findings;
see `docs/results/self_review_2026-11-24.md`. Remaining: live Codex, Kiro,
Claude Code and OpenCode Desktop sessions; a network-gated bundle
build/installer smoke; and a realistic deep-review quality result (0.2.0).

**Scope**

- Make the suite hermetic and bounded:
  - inject resource policy/limits into daemon and job tests instead of relying
    on host disk/memory (the current Codex job test fails on a 15 GiB `/tmp`);
  - split or shard the suite so the default run fits the CI budget; keep the
    full run available;
  - add a release-gate job that reports the exact test count and duration.
- Reconcile plan and feature statuses: bounded prefetch (primitives only),
  self-graph M0–M4, session profile, usage waves, deep-review phases, Rust
  Phase 7 limits, migration limits. Link each to code and tests.
- Publish a live-integration matrix with pinned versions: OpenCode TUI and
  Desktop, Codex hooks, Kiro hooks, Claude Code hooks, pyright and
  rust-analyzer. Each entry is `verified <version>` or `untested`.
- Tighten `ozagia doctor` / `ozagia-status`: missing tool vs unknown, snapshot
  freshness, integration version outside the tested range, capability
  catalogue drift.
- Fix the "Not yet" list where it is cheap: `ozagia config migrate` for
  `[environments]`, `[services]`, `[relays]`, `[runtime]`; document the
  remaining live-only gaps.
- Release notes and a short "what 0.1.x established / what it did not" page.

**Exit criteria**

- Full suite green on a clean host within the CI budget; no known red.
- Every active plan has an accurate status line.
- README and FEATURES state the same integration truth as the matrix.
- No user-visible feature change that requires a migration note.

**Non-goals:** new review logic, new languages, new live providers, secrets UI.

## 0.2.0 — Evidence-grade review

**Outcome:** `ozagia deep-review` is defensible in caller-selected CI, with
published per-subject quality and a recorded go/no-go. It still does not block
by default.

**Progress (2026-11-24):** candidate manifest (12 repositories, 50 slots),
reviewer/adjudicator label schema, offline verification, explicit-network
acquisition, deterministic scoring and a synthetic dry run landed. The corpus
is now acquired and pinned: 12 repositories verified at release-tag commits
with tree/archive digests and verified licenses, 50 real ancestor `base..head`
ranges assigned, and 62 deterministic whole-repo/range reports collected with
blank reviewer packets (external to this repository). No human label exists and
no gate is measured; score status remains `not_measured`.

On 2026-11-25 an internal noise audit of those 62 reports sampled the
highest-volume categories, fixed six generic false-positive or
duplicate-emission patterns (test-name fallbacks, internal workspace path
dependencies, explicit non-security hashes, cookie-jar receivers, trust-flow
code duplicates and deleted-binary duplicates), and regenerated all reports and
packets from the same pins (3,407 -> 3,234 report entries). The sample evidence,
holdout exclusion and remaining noise are recorded in
`docs/results/deep_review_noise_audit_2026-11-25.md`. A follow-up on the same day
fixed two more generic defects: documentation/API import checks now ignore
fenced, indented and inline code examples while still checking prose, and
non-source deletions (docs, images, generated assets) use the non-breaking
`non_breaking_change` type instead of `breaking_change` while source, config and
executable deletions stay breaking. Reports and packets were rebuilt again
(3,234 -> 3,218 entries; 69 breaking-change entries became 18 breaking plus 51
non-breaking). This is a noise/quality work note, not a quality result: there
are still 0 labels, no precision/recall and no measured gate.

On 2026-11-25 local-advisory SCA breadth gained Python PEP 440 range matching:
`introduced`/`fixed`/`last_affected` events now use PEP 440 ordering (epoch,
release, pre/post/dev/local) with the existing alternation and limit
validation. This is local, explicit-data-only functionality; no advisory feed
or provenance source was added. Ruby, Composer and Maven still support exact
pins only.

**Scope**

- Build the frozen realistic corpus and labeling protocol from the go/no-go
  proposal: at least 10 repositories and 50 change ranges, multiple sizes and
  three language families, a separate holdout, two independent labels plus an
  adjudicator, and published label digests.
- Complete the deterministic subjects that remain partial:
  - SCA breadth: decide build-vs-integrate for Python/Ruby/Composer/Maven
    range matching; Python PEP 440 ranges are implemented, while
    Ruby/Composer/Maven exact-pin limits remain; do not add a network advisory
    feed by default;
  - semantic IaC validation only where it can be source-only and honest;
  - broader configuration families, runbook/observability links and docs/API
    coverage already started.
- Run the comparison protocol: whole-repo and range reports, graph-aware vs
  graph-less, repeatability, budget and memory, stale/missing graph behavior.
- Evaluate `--model-pass` with a fake runner first; one live-provider study
  only with explicit approval. Candidates stay advisory and never change exit
  status.
- Publish precision, recall, noise, subject-level results, actionability and
  operational bounds. Record every miss and partial run.
- Add a stable "review quality" result page and link it from README, deep-review
  docs and `ozagia-status`.

**Exit criteria**

- The proposed gates are either met or explicitly revised with evidence.
- No stale or missing graph can produce a clean graph-dependent subject.
- Deterministic IDs and findings reproduce from frozen inputs.
- Every subject publishes coverage and unknowns; no aggregate hides a weak
  subject.
- The default remains `--fail-on never`.

**Non-goals:** enabling a blocking default, automatic fixes, hosted review,
model-only conclusions.

## 0.3.0 — Safe, observable sessions

**Outcome:** a user can answer a secret request without the value reaching the
model, and can see what a session actually did without storing its content.

**Scope**

- Implement the session-secret design:
  - `secret://session/<opaque>` refs and provider refs (`keyring`, `op`,
    `pass`, `.env` with explicit opt-in);
  - OpenCode prompt rewrite at the earliest hook plus the HTTP fallback;
    native secret dialog rather than a custom form;
  - daemon resolves only at the process boundary; tool output, chat, logs,
    profiles, jobs and maps carry refs only;
  - decline, cancel, expiry and revoke; rotation instead of reveal;
  - MCP clients use URL/out-of-band flow, never a form schema containing a
    secret;
  - canary tests across chat, logs, traces, edits, jobs and model-review
    artifacts.
- Finish session instrumentation:
  - complete tool lifecycle capture across OpenCode, Codex and Kiro;
  - bounded per-session store (model name, token counts, timing milestones,
    tool outcome counts; no prompts, paths or tool bodies);
  - status, console and TUI surfaces with stale/unknown states.
- Expand `ozagia-status` with sessions, jobs, admission refusals, provider
  connections, capability probes and snapshot size metrics, keeping the
  existing envelope and absent-vs-unknown rule.
- Surface cross-session ownership: who has uncommitted edits to a file, and
  which live session owns it.
- Manage temporary space: register agent/eval/scratch directories with the
  session, reason and measured usage; isolate `TMPDIR`; give models a
  managed scratch workspace; expose read-only status; clean only owned,
  provenanced entries.
- Decide bounded prefetch: integrate only if the offline acceptance tests show
  a real latency win without freshness risk. Otherwise close the plan as
  "measured, not worth it" and keep the planner primitives. **Decision
  (2026-11-25):** not adopted for 0.3; the measured ceiling is about 1.26 s on
  one synthetic tree and the lifecycle risk is high. Keep the primitives and
  revisit after larger-repository measurements.

**Progress (2026-11-25, status slice).** The read-only `ozagia-status` expansion
landed without changing the envelope or the absent-versus-unknown rule:

- `jobs`: bounded rows from the running daemon's `job_list` (state, pid,
  timing, exit/signal, peak memory/disk, log size); command/argv/paths/log text
  are omitted, and status never starts or attaches to a job.
- `admissions`: job/resource refusal and kill counters from the running
  daemon's existing `stats`, not a new probe.
- `providers`: secret-provider availability/readiness from the running daemon's
  `secrets` status; configuration alone is never reported as a connection, and
  no model/network connection state is invented.
- `snapshot`: size, mtime/age, freshness and node/edge counts reused from
  doctor's existing snapshot load; no build or rewrite.
- `sessions`: metadata-only summary of `.ozagia/session_profiles/` (count,
  newest age, models, token/tool/phase counters, capture diagnostics) with no
  prompt, path, tool body, source content or full session id.
- `ownership`: bounded dirty files with uncommitted journaled edits by a
  session, live/committed state and age, from the existing owner/journals.

**Progress (2026-11-25, host profile slice).** Codex, Kiro and Claude Code
command hooks now write bounded metadata-only `profile_event`s through the
existing daemon op and store:

- session start/end/compact and the host model name when the payload has one;
- tool started/terminal outcome counts and a duration only when the host
  supplies a numeric one;
- no prompt, source, path, command, tool input/output or secret value. Host
  payloads without a tool id use an opaque digest only for replay dedupe;
- fail-open: a missing daemon or malformed event drops the profile event and
  never blocks the tool call. Kiro's session-end hook is V3-only.

Token counts and turn timestamps are recorded only if a host supplies them;
none of these command-hook payloads currently does, so those fields stay
`null`. `ozagia-status` still reads the profiles with an unchanged summary
shape.

**Progress (2026-11-25, session-secret request slice).** A model can request a
named secret without its value entering chat:

- `SessionSecretStore` keeps bounded metadata-only request records (pending,
  fulfilled, declined, expired) alongside session captures, bound to
  `(harness, session)`; default 300 s pending TTL (600 s cap), 16 pending per
  session, duplicate requests reused and fulfilled requests idempotent.
- the daemon `secrets` op adds `request`, `request_list`, `request_status`,
  `request_fulfill` and `request_decline`. Status/fulfil/decline require the
  same harness and session; cross-session access is `request_mismatch`. Only
  the trusted CLI sends a value (`request_fulfill`), and the response carries
  only the session ref, fingerprint and expiry. Declined/expired records carry
  no ref.
- `ozagia-secrets request/requests/fulfill/decline` implements the handle,
  list, `getpass` (or explicit `--stdin`) capture and decline flows; no value
  is accepted in argv or printed.
- the OpenCode `ozagia_secret_request` tool uses the session context of the
  tool call, returns a pending handle and local `fulfill` instructions, and
  returns typed `session_unavailable`/`refused`/`unavailable` results. It never
  opens a native dialog in this slice.
- MCP is unchanged: `dev_secrets` stays read-only because an MCP server does
  not learn the harness session id, and accepting one from model arguments
  would let a model claim another session.

**Progress (2026-11-25, prompt-admission slice).** A value pasted into an
OpenCode prompt is rewritten before the model sees it. This is verified against
the plugin host fixture and the daemon protocol, **not** a live OpenCode
session:

- setup registers `ctx.session.hook("prompt", ...)` when the host exposes it;
  a registration failure is ignored and never breaks plugin setup;
- the hook requires a string prompt text and session id, then sends
  `{op: "secrets", action: "capture_text", text, harness, session}` over the
  existing bounded local socket with a 2 s timeout;
- an `ok` reply with captured `secrets` replaces `prompt.text` with the
  daemon's rewritten text; an empty capture leaves the prompt untouched;
- mentions in `prompt.files`, `prompt.agents` and `prompt.skills` are remapped
  from the reply's `start`/`end`/`ref` spans: after a replacement they shift by
  its length delta, and an overlapping mention is removed. Other prompt fields,
  `metadata`, `delivery` and the ids are preserved;
- daemon absence, timeout, an error response, a malformed reply or a bad
  mention list is fail-open: the prompt passes through unchanged, the hook
  does not throw and nothing is logged. Only daemon-returned refs can appear
  in the rewritten prompt;
- the tests use a fake daemon, assert that the only capture request is
  `capture_text` with text/harness/session, that mentions shift/are removed,
  and that a raw secret canary is absent from the returned model-facing event.

**Progress (2026-11-26, native dialog slice).** The OpenCode Desktop GUI
add-in now exposes pending secret requests in a `ComposerPill` and provides
`Provide secret…` / `Decline secret…` commands:

- the value is read only by the host's native
  `ctx.dialogs.prompt({secret: true})`, stays a local variable, and goes
  directly to the RPC call;
- the add-in sends it to `ozagia-secrets fulfill --stdin` over a pipe, never
  argv; display strings, error envelopes, RPC responses, logs and plugin
  state carry only the reference, fingerprint and expiry;
- the harness is fixed server-side to `opencode`; session/request ids, TTL
  and value length are bounded before spawn;
- 60 add-in tests, `tsc --noEmit` and the rebuilt GUI bundle pass.

The actual Desktop dialog, host RPC-body logging and host storage ordering
remain **unverified live**; this slice makes no claim that the host's own
storage is erased.

The HTTP provider-request fallback, keychain/`pass`/`op`/`.env` persistence UI,
and revoke UI beyond `forget` remain open.

**Progress (2026-11-26, temporary-space slice).** Temporary paths now carry
provenance and a safe cleanup path:

- `ozagia tmp` creates or adopts directories with `{harness, session}`,
  reason, optional model/run labels, TTL, bytes/files and tmpfs state.  A
  per-directory marker proves ownership after a restart; the registry is one
  atomic file per entry.  Cleanup is a dry run by default and deletes only
  owned entries whose marker matches; unowned, unmarked, symlinked and
  protected paths are kept.  `ozagia tmp audit` is read-only.
- Default agent runs register their run root and get an isolated per-run
  `TMPDIR` plus a disk-backed `OZAGIA_SCRATCH_ROOT`; `--tmp-ttl` and opt-in
  `--clean-logs` control retention.  Eval run roots and native log dirs are
  registered too.  Explicit `--runs-dir` runs stay unmanaged.
- The daemon `tmp` op and the OpenCode `ozagia_scratch` tool create a
  session/reason-bound scratch directory after a write-permission check.  A
  missing session, daemon or permission means no directory, and there is no
  `/tmp` fallback.  `dev_tmp_list`/`dev_tmp_status` are read-only MCP tools;
  creation is not exposed over MCP.
- Daemon socket lock files are removed with the socket on stop, failure and
  cancel, while a live lock is left alone.
- A read-only audit on this host found 959 legacy artifacts (~60 MB) from
  before the registry.  They are reported, not silently deleted; a
  conservative `clean-legacy` path requires an explicit `--apply`. The
  reviewed plan removed 512 stale artifacts (~61 MB) with zero errors; recent,
  live, held and unowned paths remained.
- The native Desktop dialog and the scratch tool are offline-tested; live
  Desktop verification remains open.
- A [prior-art survey](research/temp_managers.md) compares systemd-tmpfiles,
  tmpwatch/tmpreaper, OpenCode tool-output, ccache/Bazel/BuildKit/Gradle,
  package managers, Nix, restic/borg and journald. Its main open lessons are
  allocated-byte/inode accounting, `flock` leases, size/inode budgets and an
  idle/end-of-session GC hook. The follow-up
  [temp-space improvements plan](plans/2026-11-26_temp_space_improvements.md)
  sequences them as: accounting/discovery, then leases/pinning/budgets, then
  lifecycle/cache/hardening.
- All three stages are implemented (2026-11-26): allocated/apparent bytes,
  inodes and hardlink dedupe with filesystem inode pressure; `flock` leases,
  pin/unpin, global/session byte and inode budgets and `min_free`; ordered
  `tmp gc`; `tmp run`; `cache` entries with `CACHEDIR.TAG` and `touch`;
  deletion-time `st_dev`/`st_ino` rechecks. Residual: the final path-resolution
  window needs `openat2`/descriptor-relative deletion.

Still open in 0.3: live host verification of the native dialog and
revoke/expiry flow; live Codex, Kiro and Claude Code sessions to verify the
installed hooks (the
store and event paths are tested offline); model-provider connection probes
(only secret-provider readiness is local and authoritative); and the prefetch
keep/drop decision. Live OpenCode prompt-storage order and RPC-body logging
also remain unverified. Live integration and model/network probes remain out
of scope for the read-only command.

**Exit criteria**

- A secret canary never appears in model context, state files, logs, profiles,
  job output or errors.
- Profile data survives daemon teardown and is content-free by construction.
- Status distinguishes absent, unknown, stale and configured for every new
  section.
- Prefetch has a written keep/drop decision with measurements.

**Non-goals:** secret sync between machines, a plaintext long-term store,
automatic third-party authentication, inferred critical paths.

## 0.4.0 — Connected repositories and model API

**Outcome:** multi-repository context and the model-facing API are useful on
real fixtures, provenance-preserving and still opt-in.

**Scope**

- Federation follow-ons:
  - version-aware cross-repository relationships from declared dependencies or
    precise SCIP identities (no name-matching inference);
  - repository-level relationships: declared family/lineage/integration links,
    package-derived consumer → provider edges, contract-first API references
    and explicit API consumer/test edges, dependency cycles, topological order
    and reverse dependencies (implemented 2026-11-27; see
    [`2026-11-27_repo_relationships.md`](plans/2026-11-27_repo_relationships.md));
  - adapter-declared dynamic bridges with explicit provenance and evidence
    (implemented 2026-11-27; no automatic import inference);
  - a persisted relationship supergraph with source-hash freshness and atomic
    writes (implemented 2026-11-27; full node-union and per-member incremental
    refresh remain);
  - opt-in federated code search over current member source with caches outside
    members and CLI/MCP mode selection (implemented 2026-11-27; 62.5% hit@5 on
    the curated Bigville tasks versus 0% for snapshot-only graph search);
  - opt-in family-aware federation ranking with fixture, real-snapshot near-tie
    and curated-task robustness checks (implemented 2026-11-27; the curated-task
    replay showed much of that task set falls outside federated lexical recall,
    and a representative real-query paired evaluation is still required before
    any default change);
  - persistent identities across membership changes through declared member
    ids;
  - incremental member caching and freshness certification;
  - organization manifests and access control boundaries.
- Complete model API M5:
  - linked services and research projections in preflight and maps;
  - optional Ocelot adapter for one narrow, documented operation;
  - declared service/process/tunnel actions through the existing preview and
    confirmation semantics;
  - secrets by reference only at execution boundaries.
- Complete M6:
  - matched arms: plain, well-prompted baseline, existing Ozagia, Ozagia plus
    map/service path;
  - fixed tasks, repositories, models, permissions and independent checks;
  - at least one smaller and one larger model, cold and warm indexes, repeats;
  - headline measures: time to verified outcome and verified tasks per hour;
  - report component and amortized costs, including prefetch waste.
- Ozma context-provider proof of concept (the product review's P1):
  - versioned, read-only, typed API with pagination, errors, provenance and
    authorization before network exposure;
  - multi-service fixture proving endpoint → schema → consumer → test
    traceability, freshness after edits and checkout changes, and explicit
    unknowns.
- External reference assets: catalog datasets, model weights/metadata,
  corpora, installed checkouts and long-lived caches with owner, scope,
  source/revision, checksum, licence, size/inodes, pinning and an explicit
  GC policy. Ocelot's own data (for example a Wikipedia parquet set) is
  external/unowned and must never be treated as temp or deleted by default.
- Resource grants: named local VM, VM-capable host, cloud account/service and
  container entitlements with permissions, budget, lifetime, approval and
  teardown. Admin permission and unbounded spend are explicit human-approved
  grants, never model defaults; claims record spend and cleanup evidence.
- Session mesh: local peer discovery, bounded addressed messages and leases on
  worktrees, branches, merge targets, paths and grants. No leader: lease order
  is the only authority. Peers negotiate a worktree each; whoever is ready
  takes the exclusive merge lease, merges and releases. Stale sessions and
  leases are reported, with heartbeat/TTL takeover recorded. Core/CLI works
  without a model; read-only peer/topology awareness is opt-in, and only an
  explicitly enabled session may send, request leases or accept a sub/super
  link. Supervision is mutual and advisory, never self-approved.
- Expand shell/task intent linking and richer paired usefulness evaluation from
  the OpenCode intent plan.
- Orientation reference: one deterministic repository-shape page
  (`ozagia overview`, alias `shape`; MCP `dev_overview`) that composes identity,
  package metadata, bounded layout, module docstrings, entry points, a
  documentation map, test links and commands without importing or running the
  target. A separate observed environment block keeps git/snapshot/cache facts
  out of the stable hash and `--check`. For this repository it is generated as
  `REPO_SHAPE.md`.

**Implementation status (2026-11-26, resource grants).** A separate
[resource-grants plan](plans/2026-11-26_resource_grants.md) defines named
entitlements for local VMs, VM-capable hosts, cloud accounts and containers.
The read-only schema/readiness slice, the bounded claim/release ledger, and
task/eval/harness integration are implemented: task specs may declare
`resources.grants`, the host supplies approval flags, preflight refuses an
unready/unapproved grant before work, claims are taken in order and released in
`finally` (including exceptions/timeouts), and run manifests/results record
claim ids, budgets, observed values (or unknown), cleanup and release warnings.
Per-claim host approval is required for admin/unbounded and keep policies,
expiry is reported as orphaned rather than auto-deleted, and release is a
dry-run unless applied. The optional `resources run` wrapper and live
provider/identity/permission probes remain open. Host admission
(`core.resources`) remains a separate capacity check.

**Implementation status (2026-11-26, session mesh).** The
[session-mesh plan](plans/2026-11-26_session_mesh.md) is implemented through
the opt-in model coordination layers:

- repo/mesh-scoped filesystem registry, PID/boot/heartbeat liveness, bounded
  redacted mailboxes, durable advisory leases with queues/TTL/takeover;
- worktree/merge requests over existing worktrees; merge remains advisory;
- 1:1 `sub`/`peer`/`super` links with mutual accept/decline/revoke and
  derived roles; separate scoped delegations;
- `ozagia agent --mesh` registers a runner, heartbeats, cleans up and provides
  a compact untrusted topology summary;
- a daemon `mesh` op and opt-in `ozagia_mesh` tool at `coordinate` exposure
  for bounded send/lease/worktree/merge actions, and at `supervise` exposure
  for link/delegation negotiation and topology, with per-actor rate limits and
  metadata-only audit;
- read-only `status` mesh section and `dev_mesh_status`/`dev_mesh_inbox` MCP
  tools.

Conflict warnings citing live leases, task/eval mesh records and the Ozma
bridge remain open.

An [Ozma mesh bridge plan](plans/2026-11-26_ozma_mesh_bridge.md) follows it:
flights of agents join the documented Ozma `COORDINATION` mesh through typed
message/claim/channel/inbox mapping and an optional A2A adapter. Stages F and G
(identity, config, read-only status, typed messages, advisory claims, durable
bounded outbox/inbox, dedupe, channels/subscriptions and a fake-shim seam) and
Stage H (flight/role/workunit view, handoff lifecycle, advisory blockers, A2A
loss reporting and host-approved wake primitives) are implemented as a closed
**declared** envelope. No live transport exists: `check --live` and `sync` stay
unavailable, wake claims never spawn a turn, and a host runner is still needed.
Signed Agent Cards, an approved shim/client, live conformance and a TUI remain
open and host-approved.

**Implementation status (2026-11-26, external assets).** The
[external-assets plan](plans/2026-11-26_external_assets.md) is implemented as
`ozagia assets`:

- a user-level catalog for datasets, models, corpora, installs, caches and
  tools with owner, scope, source/revision, licence, digests, allocated and
  apparent bytes, inodes and pins;
- known-root discovery for Ocelot managed installs, HF benchmark revisions,
  deep-review corpus checkouts, model metadata and research caches;
- explicit `--from-hf-metadata` for datasets such as Ocelot's Wikipedia set:
  it records the HF revision and per-shard SHA-256 without opening or hashing
  the parquet;
- read-only MCP `dev_assets_list`/`dev_assets_status`;
- reference-aware, dry-run GC; `gc --apply` is refused behind the explicit
  ownership/deletable/unpinned/verified/unreferenced/approval gate.

On this host the 36 GiB Ocelot Wikipedia set is registered as
`owner=ocelot`, pinned and non-deletable, with `license=unknown`; no Ocelot
data was copied or marked.

**Implementation status (2026-11-25):** the first version-aware federation slice
landed as declared dependency links: `ozagia federation check` and
`federation_check` report a `dependency_links` section built from Python, Rust,
Node and Go manifests in `core/dependency_links.py`, with fixture tests for
satisfied, mismatched, unknown, ambiguous and unresolved cases. It is
deliberately direct-manifest only. A following slice added declared stable
member ids in `.ozagia/federation.json` (`{"path": ..., "id": ...}`), used as
the qualified-key prefix by status, search, node, links, check and dependency
links, with derived identities for unannotated and explicit roots. Invalid,
reserved, duplicate and colliding ids are reported as member errors; a declared
id is preserved when a checkout path moves. Incremental member
caching/freshness certification, precise SCIP package identities, and
organization manifests/access control remain open, as does the matched-arm
model-API evaluation.

The orientation reference also landed as an explicitly bounded first slice:
`core/repo_shape.py` composes the existing README/package metadata, a bounded
walk, Python AST module docstrings, `[project.scripts]`, the read-only tag-cache
architecture report, graph test links and Markdown commands. The hash and
`--check` cover only the stable checkout/source projection; in a Git checkout
that projection is read from the index blobs (`git ls-files --stage` plus
`git cat-file`), so neither untracked notes nor uncommitted working-tree edits
to tracked files can drift the committed reference. Git HEAD, snapshot
state/counts/time, tag-cache availability, untracked count/sample and
tracked-dirty count/sample are shown in a clearly labelled "observed; not
checked" environment block; non-Git directories fall back to the bounded walk. The CLI writes only on an explicit
`--out` (atomic), and MCP exposes `dev_overview` plus `ozagia://overview`
resources. It deliberately does not claim a model-written summary, full
documentation-to-code traceability beyond cheap links/path mentions, or
freshness beyond HEAD and the recorded snapshot head. Those, plus richer usage
examples and a larger-repository budget study, remain follow-on work.

A first **stateful graph-engine prototype** also landed (2026-11-25):
`OZAGIA_SURFACE=engine` exposes one `graph` tool with `hello` sessions, compact
tabular rows, hard estimated-token budgets, op-scoped `known` find/outline/
context deltas (`{op,key,hash}`, with legacy `{key,hash}` fallback) and bounded
background speculation (`spec`/`fetch`). Column headers are
included on every response by default; callers that track columns can opt into
per-session reuse with `cols:false` or an explicit `compact:true`. Computation and parent
application are separate: a supervised forked child per engine computes
`(handle, payload)` results and a parent IPC listener applies them after
validating snapshot, freshness, scope, generation, expiry and child epoch. The
supervisor uses liveness plus an idle heartbeat, restarts an unexpectedly dead
child with bounded exponential backoff, and enforces a hard per-job watchdog
that kills and replaces a child whose call overruns the worker budget plus
grace. The child applies per-child `RLIMIT_AS`/`RLIMIT_CPU` where supported
(2 GiB / 300 s defaults). A thread worker is the fallback when fork is
unavailable, the child cannot be restarted, or restarts are exhausted; thread
mode cannot preempt. `OZAGIA_ENGINE_SPEC=0` disables speculation;
`OZAGIA_ENGINE_SPEC_PROCESS=0` forces the thread worker;
`OZAGIA_ENGINE_SPEC_MS`, `OZAGIA_ENGINE_SPEC_GRACE_MS`,
`OZAGIA_ENGINE_SPEC_RESTARTS`, `OZAGIA_ENGINE_SPEC_BACKOFF_MS`,
`OZAGIA_ENGINE_SPEC_MEM_MB` and `OZAGIA_ENGINE_SPEC_CPU_S` tune the bounds.
`stats: true` adds a bounded worker summary (`st.w`: mode, restarts, crashes,
kills, timeouts, queue, job/deadline, last error and applied limits) with no
graph content. `bye`/engine close stop and reap the supervisor, child and
listener, with a 300 ms worker deadline (plus 250 ms default hard-timeout
grace), 30 s entry expiry and bounded 250 ms fetch waits. Supervised restart,
hard timeout, resource reporting, duplicate/stale discard and close during a
job/restart are test-covered; the earlier corpus measurement predates them and
is not re-run here. The protocol is in
`docs/plans/2026-11-25_graph_engine_protocol.md`, the guide in
`docs/graph_engine.md`, and the prototype measurements in
`docs/results/graph_engine_prototype_2026-11-25.md` and
`docs/results/graph_engine_speculation_2026-11-25.md`. The tiny fixture remains
374 tokens / 4 round-trips versus 637/4 for the graph surface and 1,707/5 for
the `dev_*` sequence (multi-turn 578/5 versus 684/5). On the larger local
corpus, engine wire/readiness results were fd 1,432/5 vs 3,952/5, flask
2,979/5 vs 10,311/5, httpx 3,214/5 vs 12,185/5, and this repository 2,672/5 vs
12,055/5 at a 150 ms think; the last run missed the fetch window because one
candidate took about 1.2 s, and was ready later (1,500 ms think: 3,131/5,
hit_rate 1.0). These are wire/overlap measurements, not model-task gains. An
approved live run on the local 27B endpoint then exposed a real interface defect
(repeated `shape` calls). After a column fix the engine arm used 36,585 tokens
versus 19,626 for the stateless control and accepted 4/6 versus 6/6. A follow-up
optimized the model-facing interface (conditional `fetch`, inline ready
payloads, a smaller schema and explicit shape file paths) and reran the same
tasks and checks counterbalanced: 18,118 versus 17,762 tokens, 6/6 both, 20 tool
calls each, with the legacy interface at 35,752. The optimized interface
narrowed rather than beat the control; see
`docs/results/graph_engine_live_2026-11-25.md` and
`docs/results/graph_engine_live_2026-11-25_optimized.md`. A broader run on the
pinned `pallets/flask` checkout at `22d92470` kept 6/6 acceptance in all three
arms but reversed the ranking: the optimized arm used 122,405 tokens versus
114,899 for the control (+6.5%, same 34 tool calls), while the legacy interface
used 108,750 (−5.4% vs control). The tiny-fixture gap did not generalize; see
`docs/results/graph_engine_live_broader_2026-11-25.md`. An optional loopback
HTTP/JSON transport now serves the same engine
(`POST /v1/graph`) and the existing `task_context` provider
(`POST /v1/ozma/context`), with a required bearer token, a 127.0.0.1 default, a
64 KiB body limit, four concurrent calls, stable JSON errors and graceful
SIGINT/SIGTERM shutdown; it is a local transport, not full Ozma protocol
conformance. The remaining server-side `known` identity limitation is fixed:
the engine keys remembered hashes by `(op, key)` and the live driver now stores
`{op,key,hash}`, so a find hash survives an outline of the same key. The
op-scoped repeated-find saving is deterministic (20-row synthetic: 1,390 →
158 engine tokens, net −3,330 B including the larger request); the 21.8% live
model-token result predates the op tag and was not rerun. A reusable stdlib
`GraphEngineClient` (`src/ozagia/engine_client.py`) now owns the session,
injects op-scoped `known` deltas for repeated `find`/`outline`/`context`,
follows `n` pages, exposes typed budget/withheld/auth/transport errors and
reports compact request/byte/token counters; 12 fixture tests
(`tests/test_engine_client.py`, mostly over the real loopback server) cover it,
including the deterministic 20-row repeat (1,390 → 158 estimated tokens and
5,496 → 609 response bytes). The client also wraps the provider endpoint as
`task_context(...)`: it posts to `/v1/ozma/context` without calling `hello` or
touching session/`known` state, validates task/budget/max-items/staleness
before sending, maps `invalid_context_request` to `EngineContextError`, and
returns the versioned provider result; `examples/ozma_context_client.py` runs
it offline against an indexed checkout. The serving surfaces are now **auto-known**: the
MCP `engine` surface and `ozagia engine serve` apply the session's remembered
`(op,key)` hashes when a request omits `known`, so a model gets `u` handles on
a repeated `find`/`outline`/`context` without storing hashes; `known: []` is
the full-refresh opt-out and direct `GraphEngine` callers keep the old
`auto_known=False` default. A live repeated-find A/B on flask (2026-11-26)
measured 28,276 tokens for auto-known versus 28,284 for explicit-known and
36,068 for the stateless control, all 6/6 accepted; see
`docs/results/graph_engine_auto_known_2026-11-26.md`. Live
evidence also shows speculation is a net cost in these workloads (prepared
payloads went unfetched and `q` handles added tokens), so it stays opt-in and
is **not** recommended as a default. Next: a long-lived shared worker, in-call cancellation
or splitting of expensive operations, broader hit/waste and timeout evaluation
across models/repositories, live inline-delivery coverage, TUI/Desktop
exercise, and a full Ozma shim/protocol contract if a caller needs one.

**Exit criteria**

- Two-repository and research fixtures show provenance, stale/unknown states
  and no cross-repository writes.
- Compare-map and compare-service paths never promote unavailable or
  unauthorized services to allowed.
- Published matched-arm evaluation; if the well-prompted baseline wins, say so
  and keep the reproducibility findings.
- No automatic model routing, compressed wire format or blocking review.

**Non-goals:** general cross-repo semantic inference, mutating HTTP APIs,
coordinated multi-repo actions, organization-wide ingestion.

## 0.5.0 — Guarded live operations

**Outcome:** an operator can use live read paths for AWS, Kubernetes and relay
targets under explicit approval, with audit, redaction and rollback.

**Scope**

- Implement live read providers (AWS CLI/Kubernetes) behind explicit flags,
  policy and audit; fake-provider contract tests first, then one approved live
  run per provider with the environment recorded.
- Complete semantic IaC validation and the broader config families; keep
  source-only analysis the default.
- Map runtime telemetry (`podman`/`journalctl`/`kubectl` output) to operations
  graph nodes in `after` context.
- Verify relay/tunnel live paths (OpenSSH, SSM) on a real host with approval;
  document timeouts, reconnects, cleanup and failure behavior.
- Make live-state snapshots, diff and resume summaries usable end to end.
- Ensure secrets used by live actions resolve by reference only and never
  appear in receipts, traces or model messages.
- Bridge the local session mesh to the documented Ozma `COORDINATION` mesh for
  flights of agents: identity/cards, typed messages, advisory claims, channels,
  subscriptions, inbox dedupe, blockers and host-approved wake modes. Native
  Ozma transport first; A2A is a lossy interop adapter. Claims and merge leases
  remain advisory, and no model may self-approve wake, claim, merge or admin.

**Exit criteria**

- Dry-run output and live output are diffable; every live action has a receipt
  and an explicit coverage/unknown statement.
- No live provider is enabled by configuration alone.
- Secret canaries pass across receipts, logs and snapshots.
- Documented rollback for every mutating action.

**Non-goals:** autonomous remediation, continuous cluster reconciliation,
credential storage, unattended cloud writes.

## 0.6.0+ — Depth and research

**Outcome:** depth where users actually work, chosen from measured demand.

**Candidate work**

- Rust precise layer: normalized SCIP cache, Rust dataflow/trust-boundary
  analysis, `migrates_to` graph edges, cross-language test mapping, conservative
  macro/cfg reporting.
- Language expansion: only languages found in real user repositories, each as
  a support package with a published capability matrix and install story.
- Research P1: reproducible review package (protocol, search strings, decisions,
  hashes, locators, flow counts), labeled-literature evaluation, OCR/PDF
  limits, optional semantic retrieval only if held-out queries justify it.
- Freshness: optional filesystem watcher with reconciliation fallback, and
  measured cold/warm/update latency on larger repositories.
- Multi-file LSP refactor plans as one reviewed transaction.
- A durable database backend only if single-snapshot memory/update measurements
  demand it.
- Bounded prefetch integration if 0.3's decision leaves it open.

**Exit criteria:** each item has a measured use case, a fixture, and a result
file; otherwise it stays on the backlog.

## Cross-cutting workstreams

| Workstream | Owns | Applies to |
| --- | --- | --- |
| Verification and evals | retrieval, agent, deep review, matched-arm protocols, result files | 0.1.5–0.6 |
| Documentation truth | plan statuses, FEATURES, README, capability catalogue, integration matrix | every release |
| Security and privacy | secret refs, redaction, canaries, policy, audit | 0.2–0.5 |
| Host integrations | OpenCode (TUI/Desktop), Codex, Kiro, Claude Code, MCP clients | 0.1.5–0.4 |
| Distribution | bundles, pins, installer, self check/upgrade/uninstall, smoke | every release |
| Performance and freshness | index bench, cold/warm, reingest, prefetch accounting | 0.1.5, 0.3, 0.6 |

## Deliberately deferred

These are not on the release path:

- a separate full agent UI or IDE replacement;
- bundling Ocelot, a model, an embedding model or a vector database;
- default-on live routing for existing installations, automatic blocking review or autonomous remediation;
- a hosted review/search service or multi-tenant access control;
- bulk citation mirroring, paywall bypass or automatic support claims;
- importing the historical Ozma protocol wholesale as a normative runtime;
- adding languages or live providers ahead of measured demand;
- long-term plaintext secret storage or secret synchronization.

## Open decisions

1. **When is 1.0?** Suggested bar: 0.2's quality gate passed, secrets shipped,
   at least OpenCode plus one other host verified live, two consecutive
   releases without a schema break, and a documented upgrade path. Decide
   before 0.4.
2. **Which host is primary?** OpenCode is the only live-verified host. Codex is
   87% of observed tool calls but unverified. Fund verification by measured
   use, not by feature count.
3. **Build or integrate SCA and live cloud reads?** Prefer explicit local
   advisory files and existing CLIs; do not add a default network dependency.
4. **Does prefetch ever ship?** Only if 0.3's measurements show a real win. The
   current measured ceiling is small (~1.26 s of cache work on one synthetic
   tree) and the race surface is large.
5. **How much model-assisted review?** Model candidates remain advisory. A live
   quality study is a separate approved experiment, not a release requirement.
6. **Cadence.** 0.1.x shipped quickly; 0.2–0.4 are gated by human labeling and
   host APIs. Use pre-releases (`0.2.0rc1`) when the code is ready but the
   evidence is not.

## How to keep this roadmap honest

- Update the plan-state audit when a plan lands or is closed; do not leave a
  "proposed" plan whose code already shipped.
- Put measurements in `docs/results/` with commit, environment, commands and
  limitations. A fixture score is not a realistic-corpus score.
- Prefer closing a plan as "measured, not worth it" over quietly enabling a
  speculative path.
- If a release misses its exit criteria, move the feature, not the bar.


**Intent-to-outcomes status refresh (2026-12-03).** The latest target-enabled
repository suite passed **8,166 tests, 31 skipped, and 8 warnings in 833.32s**
on Python 3.14.8 with worker `matt@192.168.40.19`; see the delivery plan and
[Stages 2–7 readiness audit](results/intent_to_outcomes_stages2_7_readiness_2026-11-30.md).
The Stage 5 assignment-driven accessible Home list criterion is covered across
worker replacement and store recovery with a journaled local capacity pool;
controlled transport partition and lost-ack recovery is also tested. The
Stage 2 local/offline exit and Stage 1B approved exact change are complete.
Stages 3–7 remain open for their remaining empirical and external exit
evidence. One canonical `<state>/outcomes/` journal remains the workflow
authority; external integrations keep their explicit approval gates.


A December 3 Stage 4 increment adds a provenance-labelled, freshness-checked
staffing snapshot to critical-path what-if estimates. Human concurrency is
bounded by unbooked staff; stale or fully booked inputs refuse. The focused
critical-path suite passes 45 tests. The input remains caller-supplied and
unauthenticated, so live calendar booking provenance and identity verification
remain Stage 4 exit gaps.


The December 3 follow-on slices add provenance/freshness-checked staffing
what-if estimates, Podman recovery sandbox revalidation, and a gated offline
pooled-baseline estimator-input boundary. Their focused results are 45, 12
(with 1 opt-in skip), and 11 passing tests respectively. They strengthen local
contracts but do not change the stage status: real held-out work evidence, live
calendar/staff identity, cloud receipts/cost, and trusted organization
publication/fetch/consumer deployment remain open.


The Stage 4 local policy now permits independent narrowing of calendar and
notification input limits and an optional local TTY UID allowlist for
consultation/cached-notice responses. Invalid policy is refused before store
initialization; defaults preserve current behavior. Focused coverage passes 82
tests. This remains local configuration, not organizational identity or live
calendar provenance.


**Intent-to-outcomes snapshot (2026-12-03).** The
target-enabled full suite passed **8,188 tests, 31 skipped, and 8 warnings in
827.06s** with worker `matt@192.168.40.19`. Stage 4 now has local independently
configurable TTY UID and intake limits plus provenance/freshness-aware staffing
what-if inputs. Stage 6 revalidates the isolated Podman sandbox on recovery.
Stage 7 has a gated offline pooled-baseline input boundary. Ruff, generated CLI
docs (47 pages), and diff checks pass. These are local contract increments;
Stage 5 is passed for the documented constrained local plus single-remote-host
scope, including managed-pool/Home recovery and the adapter fence register.
Stages 3, 4, 6 and 7 remain open for empirical cases, live service/human
evidence, cloud receipts/cost, and organization trust/publication.

The Stage 5 managed-pool Home check is now also covered by an opt-in local
Podman integration: lost-create recovery, assignment, portable replacement,
journal reopen, active slot/work count and accessible list rendering share one
canonical journal. The cached-image test passed and cleanup left no Ozagia
container; it does not claim task execution inside the no-op container or
multi-host pool continuity.


**Stage 5 status update (2026-12-03).** The plan's stated Stage 5 exit is
passed for the constrained local plus single-remote-host scope. The integrated
opt-in Podman test passes on the cached image and leaves no disposable
container. The adapter fence/reconciliation register is recorded in the plan.
A general multi-host pool and production Ozma bridge remain outside the proven
scope.

The Stage 5 Ozma inference deliverable now has a local v1 request/result
contract, stdlib validator, and shared conformance vectors for success, denial,
partial/unavailable results, freshness, bounded scope, zero model calls/spend,
replay, and conflicting request-ID reuse. Local Python conformance tests pass.
The Ozma side has not reviewed or run the fixture, so upstream agreement and
wire conformance remain open; `UnavailableShim` remains fail-closed and no
production transport was enabled. See the [contract verification record](results/intent_to_outcomes_stage5_ozma_inference_contract_v1_2026-12-04.md).
The local plus single-host pass does not cover a general
multi-host pool, permanent loss of remote receipt state, production transport,
or execution of the graph task inside the no-op Podman container. Upstream
agreement does not change the constrained local plus single-host exit.


**Target-enabled verification (2026-12-03).** The full repository suite
passed **8,191 tests, 31 skipped, and 6 warnings in 825.82s** on Python 3.14.8
with worker `matt@192.168.40.19`. Stage 5 is passed for the documented
constrained local plus single-remote-host scope after the integrated opt-in
Podman/Home test and adapter fencing register. Stages 3, 4, 6 and 7 remain
open. The local Podman test used a cached immutable image and left no
disposable container. Ruff, generated docs (47 pages), and `git diff --check`
pass.


**Stage 7 local telemetry review and estimator CLI (2026-12-03).** The
offline `telemetry-baseline-review` command loads explicit local config,
signed aggregate, observations and membership bundle, compares cohorts,
records or reuses verified membership, and requests the exact required gate.
`telemetry-estimator-inputs` revalidates the exact approved inputs and emits
paired conservative buckets. Neither command makes network requests. The
generated-key end-to-end path verifies pending then approved gate state, hides
principal IDs from output, and refuses changed inputs or mismatched cohorts
without journal mutation. Its 39 focused telemetry CLI/config/baseline/
membership/queue tests and scoped Ruff pass. Local membership trust events do
retain stable opaque pseudonymous principal IDs in the canonical journal for
replay/duplicate checks; the queue, comparison manifest and estimator result
do not contain them. Stage 7 remains open for trusted organization key
provisioning, publisher enforcement, external fetch and cross-journal
differencing controls.


**Stage 4 systemd timer catch-up update (2026-12-03).** A temporary
runtime-enabled instance of the checked-in notification service and
`Persistent=true` timer ran under the actual user manager. After stopping the
timer across a due event and two boundaries, re-enabling caused immediate
catch-up and one local ntfy delivery. Reopened journal evidence shows the
required gate pending, zero decisions/attempts/effects, and replay without a
duplicate. The test cadence was accelerated and did not simulate host or
manager restart, external calendar recovery, or a named-human response; Stage
4 remains open. The user manager warned it could not enforce `IPAddressDeny`/
`Allow` without root, so the adapter's fixed loopback URL—not an OS firewall—
was the active destination restriction. See the [persistent catch-up
result](results/intent_to_outcomes_stage4_systemd_persistent_catchup_2026-12-03/README.md).


**Target-enabled verification (2026-12-03).** With worker `matt@192.168.40.19`, the repository suite passes **8,196 tests, 31 skipped and 8 warnings in 850.03s** on Python 3.14.8. This includes Stage 7's generated-key local telemetry review, exact gate approval and estimator-input CLI path. Full-repository Ruff, generated docs (47 pages), and `git diff --check` pass. Stage 2 local/offline and Stage 5 stated exits are passed; Stages 3, 4, 6 and 7 remain open for empirical observations, live service/human evidence, provider receipts/cost and trusted organization publication/fetch.

**Stage 7 local membership overlap hardening (2026-12-03).** The canonical
journal verifier now refuses a second same-organization, same-period release
that reuses a member principal or signing key under a different cohort scope.
Replay enforces the same constraint; disjoint-group and roster-rotation
controls confirm independent cohorts remain releasable while principal-ID
aliasing cannot bypass the guard. The focused membership suite passes 13 tests;
this is local journal protection only. Cross-journal differencing, trusted
organization key provisioning and authenticated publication/fetch remain open.

**Stage 7 offline opt-out audit (2026-12-03).** Focused queue tests establish
that local opt-out clears payloads and blocks enqueue until explicit re-opt-in;
organization-policy denial also clears queued data. No upload transport exists,
so remote publication opt-out and deletion have not been exercised.

**Stage 4 local reschedule/catch-up integration (2026-12-03).** The actual
user systemd manager's transient `Persistent=true` timer recovered an ICS
`SEQUENCE:1→2` reschedule after the old due time and kept the revised
occurrence in the future without notification or work. It used an isolated
journal with an exact required gate that remained unresolved. Provider-backed
recovery, manager/host restart and a
named-human response remain open. See the [reschedule result](results/intent_to_outcomes_stage4_reschedule_catchup_2026-12-03/README.md).


**Open exit evidence register (2026-12-03).** The delivery plan names the
remaining inputs rather than treating synthetic/local fixtures as exit proof:
Stage 3 has two preregistered external issue/PR cases and independent
verification, but neither fresh run used resume expertise and both patches
fail reference regression checks. A separate OpenCode Go DeepSeek baseline on
NumPy #32401 passed both accepted PR tests from an accepted-merge checkout
with its fix reverted, using an abbreviated prompt; it is a single baseline
variant, not a matched resumption result. The local HyperQwen run on NumPy
#32401 fixed the issue reproduction but failed the two accepted PR tests; the
exact merged control passes both. Stage 3 still needs an actual resumption
episode, an applicable held-out comparison, independently verified outcomes,
and real cost/time measurement. Stage 4 now has a selected public VIC
subscription feed and a 42-event HTTPS import into an isolated canonical
journal, and now also has a separate source-side date correction confirmed from a
PostgreSQL event calendar curator's dated announcements and current event ICS.
That feed omitted `SEQUENCE`, so the bounded same-UID import correctly failed
closed; this is a real source correction, not successful reschedule processing.
The VIC feed re-poll remained unchanged at 18,130 bytes and 42
`SEQUENCE:20260921` events. Service recovery and a named approver response
remain open. See the [provider correction audit](results/intent_to_outcomes_stage4_provider_correction_2026-12-03.md). Stage 6 has a user-specified OpenCode Go / DeepSeek
V4.1 model-run ceiling of $10; this does not identify the credit-covered
container/cloud capacity provider or its lifecycle receipts. Stage 7 now has
an identified organization contact, Matthew Parslow (`matt@ozmalabs.com`),
with further details pending; the organization-controlled key, publisher and
disclosure policy remain open. Stage 2 local/offline and the stated
constrained Stage 5 exit remain passed. No Stage 3/4/6/7 exit is inferred from
the current local implementation evidence.


**Target-enabled verification after the expertise scope fix (2026-12-03).**
The expertise/CLI focused suites pass 24 tests and full Ruff passes. The full
target-enabled suite completed with **8,195 passed, 31 skipped, and one failed**
in 869.93s. Its only failure was `test_concurrent_waits_on_one_reader` in
`tests/test_daemon_jobs.py`; an isolated rerun passed. `git diff --check` also
passes. This newer run is not fully green and does not supersede the prior
8,194-pass green result as a passing verification.


**Final-code target-enabled verification after expertise key fix (2026-12-03).**
With `OZAGIA_SSH_WORKER_TARGET=matt@192.168.40.19`, the repeated full suite
passed **8,196 tests, 31 skipped and 8 warnings in 850.03s** on Python 3.14.8.
The earlier isolated concurrency failure did not recur. Focused expertise/CLI
tests now pass 25 after adding shared-journal revocation-isolation coverage.
Full Ruff, generated docs (47 pages), artifact checksums and `git diff --check`
pass.


**Stage 3 blind review of structured science runs (2026-12-03).** A fresh
review agent, limited to the frozen prompts and raw model-run JSON, independently
derived and confirmed the OpenStax problem 25 (4/4) and problem 37 (5/5)
answers. It assessed problem 37 as multistep but self-contained; neither task
as run tests genuine interruption/resumption. This strengthens independent
answer scoring but is model-agent review, not human review, and does not create
a matched expertise result. The review is retained in the
[structured task result](results/intent_to_outcomes_structured_science_task_2026-12-03/independent-review-2026-12-03.md).


**Stage 3 structured-learning resumption candidate (2026-12-03).** MIT OCW's
8.01SC Fall 2016 Worked Example 10.3 now has frozen Phase 1 and Phase 2 prompt
files, an independently derived algebraic/numeric answer, rubric and license
notes. Phase 1 saves an angular-kinematics derivation and parameter map; after
an interruption, Phase 2 requests a numeric result without repeating those
inputs. The source links to a worked-solution video, so it must remain hidden
from the worker through its first attempt. The independent Sol review corrected
the scoring rubric to account for direction reversal in the symbolic distance
calculation. Canonical preregistration remains open. See the
[candidate card](results/intent_to_outcomes_mit_ocw_resumption_candidate_2026-12-03.md).


**Stage 3 state-dependent engineering exercise candidate (2026-12-03).** MIT
OCW 2.003SC Engineering Dynamics, Fall 2011, PSet 6 #1 → PSet 10 #1 is a
second structured-learning sequence; the latter explicitly depends on the
former energy derivation. Frozen phase prompts and a matrix-based scoring
oracle are in the [candidate card](results/intent_to_outcomes_mit_engineering_dynamics_resumption_candidate_2026-12-03.md).
The independent Sol review found that the course diagram uses
counterclockwise-positive theta and corrected the scoring oracle to use the
frozen prompt's clockwise angle. The signed coupling and mode components
were reversed. The review verified the characteristic polynomial from the
official matrices and resolved the printed coefficient discrepancy. The
prompt hashes still verify. See the
[dated model-agent review](results/intent_to_outcomes_stage3_mit_ocw_sol_review_2026-12-03.md).


**Independent science repository case identified (2026-12-03).** Astropy's
`reproject` issue [#199](https://github.com/astropy/reproject/issues/199) and
merged [PR #589](https://github.com/astropy/reproject/pull/589) provide a
non-pytest astronomy-data task around small-pixel flux-conservation accuracy,
with accepted regression tests and 25 passing checks. The PR has no formal
review record. This is a candidate, not yet a preregistered or verified case:
the pre-fix base and executable reproduction still need to be frozen and
checked before Stage 3 use.

**Preferred reviewed numerical-library candidate (2026-12-03).** NumPy issue
[#32401](https://github.com/numpy/numpy/issues/32401) and merged
[#32423](https://github.com/numpy/numpy/pull/32423) have a concrete
MaskedArray reproduction, two formal maintainer approvals, reviewer-driven
test and behavior revisions, and 88 passing checks. The exact pre-fix base
reproduces the reported TypeError, and the two PR-added tests pass against a
build of the exact accepted merge commit. Follow-up PRs addressed adjacent
fill-value casting paths, so this candidate keeps its acceptance boundary to
the original dtype-changing-ufunc case. It is preregistered in the canonical
journal and has one local HyperQwen baseline attempt. The issue reproduction
and agent-added test pass, but both accepted PR tests fail; the accepted merge
control passes both. A separate prompt review found and removed a mild
acceptance hint that came from the PR review rather than the issue. This is
single-case instrumentation, not a Stage 3 exit.
See the [candidate report](results/intent_to_outcomes_stage3_numpy_maskedarray_candidate_2026-12-03.md).

**Stage 7 cross-journal boundary audit (2026-12-03).** The local roster-pinned
membership guard enforces one-release-per-organization/period and rejects
overlapping principal or signing-key identities across scopes during API
validation and replay in the canonical journal. A fresh audit confirmed that
independent journals cannot coordinate this rule without an
organization-controlled shared release coordinator; a second local store
would violate the store boundary and an untrusted caller-supplied registry
cannot establish uniqueness. Stage 7 therefore still needs the organization
to designate the publisher/coordinator, provision and govern its trust key,
and define disclosure, retention and opt-out policy. See the
[cross-journal boundary audit](results/intent_to_outcomes_stage7_cross_journal_boundary_2026-12-03.md).

**Stage 7 policy proposal (2026-12-04).** A review draft proposes offline-by-
default sharing, explicit opt-in and queue purge on withdrawal, minimized
aggregates, a coordinator-wide release ledger and formal privacy accounting
before cross-organization release. Proposed queue and aggregate-input
retention periods remain unapproved. No publisher, transport or network path
was enabled. The draft is a starting point for the organization owner, not an
approved policy or Stage 7 evidence. See the
[policy proposal](results/intent_to_outcomes_stage7_privacy_policy_proposal_2026-12-04.md).

**Stage 3 independent Sol review complete (2026-12-03).** Both MIT OCW
resumption candidates passed independent model-agent review after corrections
to their scoring rubrics. Independent agent reviews also passed both captured
Phase 1 outputs and were recorded in the primary journal as `or-00000077-f5659072eec4`
and `or-00000078-b65bb5854ab7`. The expertise-fit audit recommends against
activating the current v2 definitions for these tools-off tasks because the
worker cannot access the canonical state they instruct it to inspect. Phase 2
is deferred pending a task-fit treatment. The guarded tools-off driver and
canonical study controller pass 111 eval-agent tests and 4 controller tests;
dollar cost is unknown. See the
[dated model-agent review](results/intent_to_outcomes_stage3_mit_ocw_sol_review_2026-12-03.md).

**Stage 3 OpenCode Go DeepSeek baseline (2026-12-03).** The gated eval harness
ran one no-expertise baseline on NumPy issue #32401 using the user-selected
`opencode-go/deepseek-v4.1-flash` model. The two accepted PR tests passed, as
did the model-reported `numpy/ma` suite (4,425 passed, 2 xfailed); the diff
changed one tracked file. This was an abbreviated-prompt variant on the
accepted merge with only its production fix reverted, not an exact replication
of the frozen pre-fix task. OpenCode reported $0 session cost, but Go allowance
consumption is not metered in dollars in this artifact. No expertise was
activated, so the result does not close Stage 3. See the
[run artifact](results/intent_to_outcomes_stage3_numpy_maskedarray_deepseek_go_2026-12-03/README.md).

**Stage 4 public calendar source selected (2026-12-03).** The Global School
Calendar Victoria subscription feed returned 42 events over bounded,
allowlisted HTTPS; `HTTPSICSCalendarSource` and the
`calendar-notify-supervise-local --ics-url` path imported the snapshot into
isolated canonical journals and repeated live fetches were idempotent. The CLI
smoke used empty routes and caused no notifications or workflow effects. Its
repoll was unchanged. A separate PostgreSQL community event feed documented
PGDay Boston moving from 2027-04-12 to 2027-04-10 in the curator's dated public
posts; the current bounded HTTPS ICS matched the corrected date and UID. That
ICS omitted `SEQUENCE`, so same-UID correction import correctly failed closed.
This confirms a real source correction, not successful provider-backed
reschedule processing. The separate local named-unit test below proves timer
downtime catch-up; user-manager/host restart recovery after a live source
change, a named-human response and the provenance-linked staffing estimate
remain open. See the [VIC feed
run](results/intent_to_outcomes_stage4_live_public_feed_2026-12-03.md) and
[provider correction audit](results/intent_to_outcomes_stage4_provider_correction_2026-12-03.md).

## Intent-to-outcomes current status (2026-12-04)

## Two delivery streams (2026-12-04)

The intent-to-outcomes staged plan remains **Stream A** and continues its
current work and stage exit criteria. **Stream B** is the Ozagia website and
project-management experience intended to replace Dev Manager for project
coordination and operations. It may start with read-only projections and
project/interface discovery in parallel with Stream A. Its work is tracked in
the [management stream plan](plans/2026-12-04_website_project_management_stream.md).

Both streams use the outcomes journal as the sole canonical workflow store.
Project metadata and membership can be persisted separately, but workflow
status, attempts, decisions, approvals and evidence remain journal-backed;
website operations use Ozagia's authorized APIs and existing approval gates.
Stream B's status is **in progress**: B0 is recorded; the owner-local project
registry and console now support project intent creation/linking, reviewed
work and attempt operations, queued cancellation, TTY-confirmed decisions,
and explicit recovery preview/apply. These mutations use the canonical
outcomes journals. Focused HTTP/workflow tests cover auth/origin refusal and
the exercised lifecycle routes. B1 exit and B3 completion remain unclaimed:
representative-repository and full browser workflow review, assignment and
approval-request flows, and organization identity/membership are still open.
The current readiness decision is a **single-operator local pilot for new,
explicitly reviewed work**; this is not yet a Dev Manager cutover or shared team
replacement. Five registered repositories have no outcomes history, legacy
candidate decisions and mappings are still unset, and shared identity and
deployment controls remain unresolved. See the [2026-12-05 readiness
assessment](results/website_project_management_mvp_readiness_2026-12-05.md) for
the project-by-project evidence, verification results and rollout gates.
Stream A's status and open Stages 3, 4, 6 and 7 are unchanged.

This refresh supersedes the earlier same-day proposal and no-dispatch
checkpoints above. Stage 0, Stage 1A, the provisional local Stage 1B exit, the
Stage 2 local/offline exit, and the stated Stage 5 exit are passed. The
outcomes journal remains the sole canonical workflow store; Dev Manager is a
historical comparison, not a runtime dependency.

Stage 3 remains open. The guarded HyperQwen v4 run is inconclusive: CASE_B's
prompt/rubric mismatch is preserved as a protocol issue, and CASE_A returned
no text at its 2,048-token cap. No expertise effect is established. V5 has a
versioned, hash-pinned offline package and receipt-bound controller. The
repository suite passed **8,394 tests, skipped 40, and emitted six Python 3.14
multiprocessing fork warnings** on 2026-12-04 after the console, recovery,
native-deadline, capability-catalogue and repo-shape changes. The
outcomes/resumption groups passed 161 tests and the consolidated replay
adversarial test passed; the latest native/mock integration checks also
passed. Phase 1 registration and Phase 2 runtime-binding pins are validated
during replay, and v5-reachable package, caller-input and canonical
study-artifact reads use bounded no-follow helpers. An independent audit found
no remaining v5-specific unbounded reads in the scanned paths. Pure replay
relies on atomic store validation of binding hashes rather than reopening the
binding artifact. Live dispatch stays disabled and v5 unregistered.
Live dispatch stays disabled and v5 unregistered. See the [current v5 status](results/intent_to_outcomes_stage3_v5_current_status_2026-12-04.md),
[receipt hardening record](results/intent_to_outcomes_stage3_v5_receipt_hardening_2026-12-04.md),
[replay-pin hardening record](results/intent_to_outcomes_stage3_v5_replay_pin_hardening_2026-12-04.md),
[v4 result](results/intent_to_outcomes_stage3_v4_local_run_2026-12-04.md),
[v5 review](results/intent_to_outcomes_stage3_v5_independent_review_2026-12-04.md),
and [proposal](results/intent_to_outcomes_stage3_v5_revision_proposal_2026-12-04.md).

Stage 4 remains open. The public ACV feed's higher-sequence update was imported
as occurrence revision 2 under inspect-only policy, and a named temporary
systemd timer recovered a bounded import after timer downtime. A later isolated
run fetched the ACV feed through the HTTPS notification supervisor after
seeding the clearly labeled reconstructed baseline; it recorded a revision-2
notify reevaluation, kept the required gate held, sent one receipt-bearing
notice to a local ntfy 2.38.3 service, and deduplicated the repeat poll. This
proves current-feed-to-local-reevaluation behavior with a reconstructed prior
revision, not archived provider history. User-manager/host restart recovery,
a named human's response, identity/intake configuration, and provenance-linked
staffing estimates remain open. Stage 6 remains open for cloud provider capacity receipts and cost; local
Podman identity regressions now reject containers above the configured memory,
CPU and PID caps, but local fixtures do not prove provider lifecycle or billing
([exit audit](results/intent_to_outcomes_stages6_7_exit_audit_2026-12-04.md)).
Stage 7 remains open for trusted organization-level telemetry publication and
fetch; local fixtures do not satisfy that external exit. The final
repository-wide current-tree run passed 8,342 tests with 40 skipped and 6
multiprocessing fork warnings in 1,347.80 seconds; the target-enabled SSH
executor suite separately passed 20 tests in 29.15 seconds; Ruff, generated
docs, and `git diff --check` passed. See the [delivery
plan](plans/2026-11-27_intent_to_outcomes_delivery.md) and [verification
record](results/intent_to_outcomes_repository_verification_2026-12-04.md).

**Current-tree verification and bounded completion diagnostics (2026-12-04).**
Native tools-off text calls now retain only an allowlisted provider
`finish_reason` in run summaries and canonical attempt evidence; arbitrary
provider strings collapse to `other`, and response bodies are not added.
Focused native-text and v4 resumption suites passed (11 and 60 tests). The final
repository tree passes **8,342 tests, 40 skipped, 6 multiprocessing fork
deprecation warnings** (1,347.80 seconds), plus the target-enabled SSH
executor suite (20 passed), Ruff, generated-doc checks (47 pages), and
`git diff --check`. This cannot explain the recorded v4 CASE_A failure or
authorize a live run. V5 now has an offline package/controller with pinned
request hashes and bounded v5 package, caller-input and canonical study-artifact
reads. Independent audit found no remaining v5-specific unbounded reads in the
scanned paths. Live dispatch remains disabled and v5 unregistered; pure replay
still relies on atomic store validation of binding hashes rather than
recomputing them from the binding artifact. See the [verification
record](results/intent_to_outcomes_repository_verification_2026-12-04.md),
[v5 proposal](results/intent_to_outcomes_stage3_v5_revision_proposal_2026-12-04.md),
and [independent review](results/intent_to_outcomes_stage3_v5_independent_review_2026-12-04.md).

**Stage 4 live sequence revision (2026-12-04).** The public
conferences.computer.science ACV 2026 page and dataset retain the paper
deadline as announced on May 6 and extended to May 20 (14 days). Its current
series feed publishes that same UID with `SEQUENCE:1` and the new date. A
baseline `SEQUENCE:0` ICS was reconstructed from the source's explicit
announced-date field, not claimed as an archived feed response. The primary
`.ozagia/outcomes` journal's allowlisted HTTPS importer advanced the same
occurrence to revision 2 (`rescheduled`) under `inspect` policy; the intent
has 12 records and no attempts, effects or decisions. Baseline, live import,
reschedule and corrected audit refs are `or-00000166-4fb404ce42e3`,
`or-00000169-af6c638233aa`, `or-00000170-ec567ac3ff76` and
`or-00000177-47a2086883dd`. See the
[source revision result](results/intent_to_outcomes_stage4_live_sequence_revision_2026-12-04.md).
This verifies live higher-sequence import and projection; work reevaluation,
installed-service recovery, notification, named-human response, identity and
intake configuration, and sourced staffing remain open for this inspect-policy
primary-journal import. The separate disposable notify-policy follow-up is
recorded in the [provider reevaluation result](results/intent_to_outcomes_stage4_live_provider_reevaluation_2026-12-04.md).
Stage 4 does not pass.

**Stage 3 v4 final controller review (2026-12-04).** A fresh independent Sol
review approved one guarded local HyperQwen v4 study run at the exact source
and package hashes in the [final review](results/intent_to_outcomes_stage3_v4_controller_final_review_2026-12-04.md).
The reviewer independently passed 60 focused controller tests, scoped Ruff,
and `git diff --check`, and verified the authenticated local model-list
preflight for `qwen3.8-27b` at `127.0.0.1:18020`. This approval covers the
reviewed local run under the user's existing authorization; it does not cover
hosted calls or cloud effects. No operational v4 registration or completion
request had occurred at this checkpoint. Stage 3 remains open; after the suite
passes, the next step is fresh preregistration in the canonical primary
journal, then the guarded study and independent blinded reviews.

**Stage 3 v4 endpoint correction and task-fit gate (2026-12-04).** The
readiness audit caught that offline Phase 2 binding attempted to construct the
guarded live driver just to inspect its endpoint. Binding now reads the
configured native base URL directly and requires an exact preregistered
endpoint match; it performs no I/O and both live dispatch gates remain intact.
A fresh Sol review approved the correction and regression test; 60 focused
controller tests passed. A fresh independent Sol task-fit review passed both
exact Phase 2 prompts and the pinned procedure; see the
[task-fit report](results/intent_to_outcomes_stage3_v4_task_fit_review_2026-12-04.md).
The repository suite, started before the endpoint correction, passed **8,293
tests, skipped 40, and emitted 8 multiprocessing fork deprecation warnings in
885.16s**. After the correction, the independent focused suite passed all 60
controller tests. Current full Ruff, generated docs (47 pages), package
validation (29 artifacts), and `git diff --check` pass. This cleared the
pre-registration review gates for one guarded local
HyperQwen run. **Execution update (2026-12-04):** registration
`or-00000142-db859cce59fa` and the run are complete. CASE_B Phase 1 was
rejected under its rubric for omitting an explicit duration field. A post-run
audit found the prompt requested velocity and interval only; the answer's
`[T,5T]` interval implies `4T`, so the rejection reflects a prompt/rubric
mismatch, not a model inference failure. CASE_A Phase 1 ended with
`stopped=error` and `text session response has no nonempty text` after 12.207
seconds; no provider finish reason was recorded, so the cause is unknown. It
was not retried.
The controller skipped all four Phase 2 works, released no-answer packets for
both cases, and released an empty condition key with zero scores. See the
[registered run report](results/intent_to_outcomes_stage3_v4_local_run_2026-12-04.md).
This is inconclusive and does not close Stage 3. A future package should
explicitly request the plateau's velocity, interval, and duration separately;
a larger token cap is only a possible mitigation for CASE_A. Any future run
requires a newly reviewed protocol/package revision and fresh approval.

**Stage 4 installed named-unit timer catch-up (2026-12-04).** A temporary,
uniquely named systemd user service and persistent timer imported one local
synthetic ICS event into a disposable canonical journal in `inspect` policy.
The timer was stopped across a five-second calendar boundary and restarted;
systemd immediately ran the service again. The second import was idempotent:
the canonical journal remained four records with identical SHA-256. The exact
temporary units and project state were removed after the run. Only
`daemon-reload` was used; the degraded shared user manager was not restarted
or re-executed and no desktop/audio services were touched. This verifies
installed-unit timer downtime/catch-up, not manager/host restart, provider
rescheduling, named-human receipt/response or sourced staffing. Stage 4
remains open. See the [runtime evidence](results/intent_to_outcomes_stage4_installed_named_unit_catchup_2026-12-04_1165627-1796304606/README.md).

**Stage 4 follow-up revision-feed search (2026-12-04).** Fresh public-feed
queries and a focused MakeICS repository-history check found no provider-
published old/new event pair with trustworthy ordered revision metadata.
Generated feed history and RFC examples do not establish provider behavior.
The PGDay correction still lacks `SEQUENCE` and `LAST-MODIFIED` in its current
ICS, so ordered-revision conformance remains unproven. No notification or
workflow effect was triggered. See the
[follow-up search record](results/intent_to_outcomes_stage4_revision_feed_search2_2026-12-04.md).

**Stage 6/7 user inputs (2026-12-03).** The user set a $10 cap for OpenCode
Go DeepSeek V4.1 model-provider work. This is not the Docker/cloud capacity
provider required by Stage 6. The user identified Matthew Parslow
(`matt@ozmalabs.com`) as the Stage 7 organization contact; publisher/key and
disclosure details are still pending.

**Stage 4 URL-source CLI integration verification (2026-12-03).** The live
`calendar-notify-supervise-local --ics-url` path imported 42 events from the
selected VIC feed into a disposable canonical journal with empty routes and
zero workflow effects. The 23-test calendar URL/CLI/supervisor/systemd subset,
scoped Ruff, generated CLI docs, both MIT candidate manifests and
`git diff --check` pass. This closes CLI integration and canonical import
evidence; the feed has not changed an existing event, and a live service
recovery or named-human response is still absent. See the
[Stage 4 feed report](results/intent_to_outcomes_stage4_live_public_feed_2026-12-03.md).

**Stage 4 real calendar correction audit (2026-12-03).** The PostgreSQL
community calendar curator's public posts and current event-specific ICS
confirm a PGDay Boston date correction for the same UID. Because the current
ICS omits `SEQUENCE`, Ozagia's raw HTTPS same-UID importer rejected the changed
date without advancing the journal. A second disposable replay normalized the
curator's dated original and update posts to event-local `SEQUENCE:0→1` and
imported revision 2 at the corrected date, with no attempts, effects or
decisions. This demonstrates source-history-ordered replay, not raw provider
revision conformance or live provider-triggered reevaluation. The shared user
manager is degraded and runs desktop/audio services and unrelated timers; it
was inspected but not restarted. Authenticated current staffing and a named
approver response remain unverified. See the
[provider correction audit](results/intent_to_outcomes_stage4_provider_correction_2026-12-03.md).
