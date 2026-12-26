# Migrate Ozagia to an intent-defined AI with an Ozma intent UI

[A5 evaluation](../results/intent-a5.md) records synthetic routing replay only. The [native workspace plan](2026-12-24_native_intent_workspace.md) covers the later client work. Keep the acceptance criteria below for live binding, human review and recovery. A preview cannot authorize dispatch.

**Proposed · 22 December 2026 · Ozagia `2af7a8e2`** · [UI reference](../ui/README.md) · [Rust DAG](../ui/implementation-dag.md) · [Ozma integration](../ui/ozma-integration.md)

## Product goal

People define what Ozagia should achieve and how it may work. They can express that once for a task or establish a standing instruction for future work. Ozagia resolves those instructions against current authority, evidence, settings and available resources. The resulting decisions drive both execution and what the Ozma UI offers. The same behavior must work headlessly through an authorized caller.

Use the [intent-to-outcome specification](../intent_to_outcomes_spec.md) for work and evidence, the [adaptive routing plan](2026-12-17_adaptive_model_routing.md) for choosing how to solve it, and the [operator settings design](2026-12-15_operator_settings_ux.md) for change ownership. The records below are proposed logical views over those systems. Map them to existing contracts first; version genuine gaps separately from the SDK's `InterfaceIntent` profile.

### First end-to-end example

> For this project, keep code on this machine. Prefer fast answers for questions. For changes, require an independent review and passing tests. Ask me before applying edits.

1. **Propose a standing instruction.** Show the project, affected tasks, effective dates, existing restrictions and proposed changes. Interpret “on this machine” as a strict host boundary covering model calls, tools, workers, logs and fallback. Distinguish that boundary from a trusted LAN or mesh. Show “fast” as a preference. Resolve ambiguous test or review requirements before depending on them.
2. **Preview consequences without spending.** Simulate a question, an edit and an unavailable local reviewer against the current catalog. Show which would run, which would wait and why. If the caller lacks project authority, allow a narrower personal proposal where permitted or send the proposal for review. Never label an unapplied proposal active.
3. **Apply through the appropriate owner.** Bind approval to the exact diff and base revision. Report which changes are effective now, on the next assignment or after restart. The instruction survives a provider or model change. Show an unsatisfied requirement if no suitable resource remains.
4. **Use the instruction.** “Why did the build fail?” may be answered from fresh local test evidence with no inference. “Fix it” may require a local model, an isolated candidate patch, tests and a separate qualified reviewer. If review is unavailable, preserve the candidate and report the blocker. Never send code elsewhere or approve the patch automatically. Applying the reviewed patch requires fresh approval and the existing edit transaction checks.
5. **Explain the result.** Show the cause, proposed or applied changes, verification evidence, actual route and spend where known, and any unmet conditions. “Why this model?”, “What if I allow the team mesh?” and “Undo my setting” resolve against the same decision history. A hypothetical change has no effects.

## AI behavior and configuration

| Logical view | Required information | Accountable component |
|---|---|---|
| Work intent | Original request, revision, outcome, subject and scope, allowed effects, explicit means, deadline, budget, acceptance evidence and unresolved assumptions | Ozagia outcome owner; retain provenance of user statements versus inferred proposals |
| Standing instruction | Typed constraint or preference, applicability by task and scope, source, issuer, effective period, revision, override rights and expiry | Existing settings and policy owners; ordinary language and structured controls edit the same proposal |
| Effective policy | Applicable rules with source and reasons, conflicts, remaining budget, allowed data destinations, tools, worker limits and approvals | Deterministic policy evaluation under the current principal; a model may suggest interpretations only |
| Assignment and route | Task, required capabilities, authorized context references, eligible alternatives, rejection reasons, selected deployment or non-model action, expiry and fallback envelope | Ozagia planner plus Ozma SDK inference resolution; dispatch stays with the authorized host |
| Outcome record | Intent and policy revisions, assignment attempts, actual resources used, costs, receipts, artifacts, verification and remaining obligations | Existing journals and outcome store; project redacted views by audience |

### Settings become inspectable standing instructions

Inventory each existing setting by owner, scope, type, default, allowed values, persistence, enforcement point, restart behavior and rollback. Start with `src/ozagia/core/settings.py`, `core/inference_profiles.py`, `settings_cli.py` and `integrations/outcomes/settings_skill.py` under `src/ozagia/`. Keep deployment secrets and endpoint binding in the trusted host. Preserve existing files, CLI flags, manual model selection and host-managed catalogs during migration.

| Operator intent | What the system must resolve |
|---|---|
| “Keep client data private.” | Clarify allowed destinations and data classes; enforce at retrieval, context assembly, tools, inference, delegation, retention and export. |
| “Spend at most $2 on this run.” | Reserve across parallel workers, retries and verification. Require enforceable bounds before dispatch. Unknown cost cannot satisfy a hard cap. |
| “Use the fastest suitable model; use this exact model for review.” | Rank eligible deployments by latency for ordinary work. Treat an explicit review pin as mandatory. Explain unavailability. |
| “Work autonomously until a write is needed.” | Define permitted reads, sandboxes, tools, parallelism, stop conditions and approval boundaries; enforce at every effect owner. |
| “Only interrupt me for decisions or blocked deadlines.” | Resolve audience, urgency, channels and quiet hours while retaining mandatory approvals and an inspectable history. |

**Resolution rules.** Intersect applicable mandatory constraints and grants. A narrower scope can tighten limits; relaxing a rule requires its authorized owner. Empty intersections block the affected action. For overridable preferences propose task/run → project → personal → host default precedence, subject to existing setting-specific rules. Surface unresolved ties. Record whether each value was explicit, inherited, inferred, overridden or unavailable. Keep presentation preferences separate from execution policy.

**Change lifecycle.** Inspect → propose typed diff → simulate representative work → review when required → revalidate and apply → read back effective state → audit. Bind changes to a scope and lifetime (once, run, project, personal or deployment). Never silently promote a one-off instruction. Reject stale concurrent edits. For multiple owners, report partial application and remediate each change explicitly. Undo is a newly authorized revision. Recheck tightened restrictions before the next effect, suspend unsafe pending work and invalidate affected consent. Relaxations never retroactively authorize work. Preserve actual execution history.

### Resolve the work before routing inference

1. **Ground the request.** Bind the current subject, authorized context and evidence freshness. Ask only for missing information that could change a consequential choice. A model-assisted interpretation is itself a governed inference request; use the existing effective policy before evaluating proposed changes. Provide a deterministic structured path when no model is available.
2. **Choose the next useful action.** Compare answering from evidence, deterministic tools, clarification, human review, a model call or a bounded set of assignments. Stop when acceptance evidence is sufficient. Include planning, retrieval, generation, review and verification in the same budget and deadline. Make a new assignment only when it serves a named obligation.
3. **Build demand per assignment.** Derive task type, expertise, context size, modalities, tool support, output bounds, trust, independence and remaining time. Use `core/model_graph.py` for discovery and `integrations/ozma/inference_mesh.py` for SDK demand and offers. Keep prompt contents out of route metadata. Validate that the live driver supports the requested interaction.
4. **Filter, then rank.** Reject incompatible or unauthorized deployments, including mesh workers, before scoring. Check data locality, pins, capabilities, authorization, availability, price bounds and deadlines. Rank survivors using task-specific evidence, expected quality, latency, cost and user preferences. Record uncertainty and stable tie-breaks. Start with deterministic policy and manual choices; require offline evidence before adaptive scoring. One eligible deployment is sufficient. No paid exploration by default.
5. **Separate preview from execution.** Adapt the bridge's `resource.read` path for previews. Treat `resource.propose` as a separate step; verify its owner and effect contract before use. At dispatch recheck current policy, catalog revision, lease, budget and consent. The host resolves the exact input, endpoint and credentials. A route recommendation conveys no permission.
6. **Handle changes.** Re-resolve on material changes at assignment boundaries or before a retry. Use alternatives only within the authorized envelope. If a request may have been accepted, reconcile its effect and spend before retrying. Preserve checkpoints on cancellation or worker loss. Report a blocked outcome with the smallest actionable choices when no route qualifies.
7. **Verify and learn.** Compare results with the stated acceptance conditions. Distinguish answer, proposed artifact, applied change and verified outcome. Keep task-specific, permission-filtered performance evidence separate from standing preferences. A successful run never edits policy. Evaluate routing changes offline against the existing default, manual pin and simple per-task baselines.

### What the UI exposes

The primary views are **What I asked for**, **How Ozagia will work**, **What needs me** and **What happened**. Expose effective settings and their sources at the decision they affect. Let users inspect excluded alternatives, simulate a change, change just this run, or propose a standing rule. Keep advanced catalog, individual model, mesh and restart controls available to authorized operators. Display predicted and actual routes separately. Never expose hidden resource names through rejection explanations.

Project these views into the application tasks and interface rules below. The AI planner chooses work and resources. The Ozma interface resolver chooses how to present authorized actions. Neither can override the other's mandatory constraints. Resizing a terminal cannot reroute inference; losing a model can change the available actions on every surface.

### Optional project management presentation

Let a person open the same work as a conversation, an individual assignment or a [Project management dashboard](../ui/modes.md). A team can use the dashboard as its everyday project management system, including for entirely human work with inference disabled. A one-off question requires no project, board or planning ceremony. Allow a saved landing view per person and project without changing execution settings.

| Presentation | Projection of shared work | Supported interaction to verify |
|---|---|---|
| Overview | Goal, milestones, progress, blockers, next decisions and evidence | Drill into why progress is blocked and who can act. Distinguish incomplete coverage from no blockers. |
| Backlog or board | The same work items grouped by state, priority or assignee | Triage, assign and reprioritize. Dragging and keyboard commands preview the same typed change. Moving a card to Done cannot bypass acceptance checks. |
| Timeline and dependencies | Dates, prerequisites and sequencing where recorded | Inspect downstream impact and propose a revised date. Keep estimates distinct from commitments. |
| My work and team review | Human and AI assignments, pending approvals and handoffs | Accept work, attach evidence, request review or return a task with a reason. Assigning a person never launches an AI worker. |

Use one work identity, revision, permission model and history across views. A board column is a grouping over shared state. Filters, sorting, navigation and changing view are local and effect-free. A change to priority, owner, dependency or status uses the same authorized operation from conversation, CLI or dashboard. Show when a change may affect scheduling; preserve separate dispatch guards. Keep inference details available on inspection, out of the default human planning view.

At A0 map each interaction to existing project operations and mark missing domain capabilities explicitly. At A2 render a read-only backlog from the same fixtures used for conversational status. At A4 enable reviewed changes only where the owner supports them. Never store missing work state in a board-specific database or infer a durable status from a model response.

**Acceptance test:** with inference disabled, create or select work, assign it to a person, record a blocker, reprioritize, attach evidence and complete review. Switch between backlog, conversation history and terminal; verify identical IDs, revisions, outcomes and access filtering. A stale concurrent edit must prompt a refresh. Expect zero model calls and no duplicate tasks. Separately verify a standalone question remains usable without opening a project.

## Execution DAG

Each row names all immediate predecessors. Start independent rows together. Implement and test in isolation before integration; downstream experiments may use reviewed fixtures, but production promotion requires all upstream release gates. U0–U5 refer to the numbered UI steps below. Keep the project presentation optional throughout.

| Node | Depends on | Deliverable |
|---|---|---|
| A0 | — | Inference and settings inventory, offline scenario pack |
| U0 | — | Project decision owner traces and recovery inventory |
| P0 | — | Human-only project operations inventory and fixtures |
| A1 | A0 | Typed intent, effective policy and settings preview |
| U1 | U0 | Versioned intent rules and host admission tests |
| P1 | P0 | Authorized read-only backlog and human-only presentation |
| A2 | A1 | Shadow routing, CLI explanations and scenario replay |
| U2 | U1 | Isolated live owner bridge and event capture |
| U3 | U2, A2, P1 | Independent host realizations and trace parity |
| A3 | A2 | Bounded opt-in local assignment and recovery |
| P2 | P1, U2 | Reviewed human work changes and cross-view consistency |
| A4 | A3, U2 | Reviewed settings changes and governed execution expansion |
| U4 | U3, P2, A4 | Independent qualification, packaging and rollback drill |
| U5 | U4 | Repeat qualification for remaining workflows |
| A5 | U5 | Evaluate ranking and rollout against frozen baselines |

### Execution record · 22 December 2026

GPT-6 Luna subagents worked on all 15 nodes. **U4 blocked release.** U5 and A5 ran offline only. No new production route or live dispatch was enabled. Validate the graph with `python3 scripts/intent_dag.py`; `--done` accepts a dependency-closed set of node IDs and lists ready successors. Readiness here means work can start, never permission to release.

| Track | Evidence | Remaining boundary |
|---|---|---|
| AI | [A0 inventory](../results/intent-a0.md), [A1 policy](../results/intent-a1.md), [A2 preview](../results/intent-a2.md), [A3 assignment](../results/intent-a3.md), [A4 settings](../results/intent-a4.md), [A5 replay](../results/intent-a5.md) | Trusted live authority and dispatch integration, shared budget and recovery, verified outcome and baseline records |
| Project | [P0 inventory](../results/intent-p0.md), [P1 backlog](../results/intent-p1.md), [P2 journal changes](../results/intent-p2.md) | Membership and write authorization, human review completion and interactive integration |
| UI | [U0 owner](../results/intent-u0.md), [U1 admission](../results/intent-u1.md), [U2 bridge](../results/intent-u2.md), [U3 renderers](../results/intent-u3.md), [U4 qualification](../results/intent-u4.md), [U5 workflow views](../results/intent-u5.md) | Browser assurance, shared owner trace across hosts, native SDK qualification, durable reconciliation and rollback drill |

Focused verification: `PYTHONPATH=.:src:tests .venv/bin/python -m pytest -q tests/test_intent_[apu][0-5].py` passed 64 tests. The three Rust pilot tests passed separately. Reopen U4 when the upstream gaps above have evidence; repeat U5 and A5 before considering promotion.

### Follow-up implementation

- [Policy limits and scenario CLI](../results/intent-policy-limits.md): intersect allowed destinations, require bounded costs under mandatory caps and replay the standing instruction across all six cases.
- [Decision recovery](../results/intent-bridge-recovery.md): persist uncertain outcomes across restart and reconcile before retry. A malformed receipt also leaves the operation uncertain. [Local process locking](../results/intent-bridge-concurrency.md) serializes cooperating writers sharing a state file. Cross-host exclusion remains open.
- [Shared budget](../results/intent-shared-budget.md): reserve bounded deployment costs in one SQLite ledger by principal and policy revision. Unknown and revoked work stays charged pending owner reconciliation.
- [Host parity](../results/intent-host-contract.md): Python and a headless Rust Ratatui renderer consume the same project decision fixture in four admission cases. This does not qualify an interactive writer.
- [Local backlog CLI](../results/intent-backlog-cli.md): inspect registered work, assignments, priorities and blockers without inference. The CLI is read-only.

- [Reviewed project changes](../results/intent-work-owner.md) recheck membership and use a journal cursor to reject intervening edits. [Budget recovery](../results/intent-budget-recovery.md) accepts trusted readback for unsettled spend.
- [Decision snapshots](../results/intent-host-contract.md) use the same project gate in local HTML and interactive terminal inspection. [Graph programs](../../web/src/lib/graph-programs/README.md) power both code exploration and the worker activity monitor.

### Studio experience handoff

The [executable Studio DAG](https://github.com/ozmalabs/ozmastudio/blob/main/plans/graph-experience.md) owns portable programs, the graph/aperture input contract, geometry and rendering. Ozagia retains domain access checks, project and index adapters, polling, navigation and private drill-down. The worker monitor uses local observation numbers because independent project journals have no common revision. Each node retains its own sequence where available. Scope changes reset the baseline, incomplete counts remain unknown, and failed reads discard the presentation. The original code explorer's Focus mode remains a compatibility view.

Run `python3 scripts/studio_graphs.py --check` to check the offline consumer. Run Studio G6 against this checkout for source-build parity. The Studio schema is a prototype pending SDK review. No SDK pin was changed.

Studio G7–G9 add bounded history, observed transition classification and local focus. The [worker monitor](../../web/README.md#worker-activity-and-reusable-graph-programs) consumes these programs using read-only local samples. Historical playback is independent of execution and never replays an owner operation. The sample index is not a journal cursor. A deterministic host test covers sampling, replay, focusing and lost access.

Studio G10–G12 provide graph aggregation with membership and link counts, observed-link animation and single-scope recording export and playback. The console restricts exports to one selected project after explicit confirmation. Files retain identifiers and labels and cannot be revoked. The data source remains sampled; a new relationship does not establish that a transfer occurred.

G13–G15 add perspective projection, semantic zoom and local preset authoring. A display preset can change geometry and colors without changing the active mode's record types or granting access. Recording and preset exports remain separate. The embedded editor is a first host for the Studio format; it does not provide a general-purpose Studio project editor.

G16–G19 introduce Studio's revision-bound graph patch reader, opt-in audio cues, bounded file adapter and standalone loopback workspace. **Save delta capture** serializes the selected project's existing samples as a JSONL base and patches. It adds no live subscription and requires no new backend permission. A disposable Firefox round trip exported two observations from the Ozagia fixture and opened both in Studio, with 12 nodes and 11 links at the second observation. Coverage counts remained unknown as reported by the source.

These changes leave U4 blocked. Keep live routing and new browser writes disabled pending owner integration and qualification.

## Integrated migration order

This sequence governs the full migration. The UI steps below are a parallel workstream. Use **standing instruction → route preview → governed assignment → verified outcome** as the first product slice; use project decision review to qualify the shared approval interaction.

| Milestone | Deliverable | Release gate |
|---|---|---|
| A0 · Trace today's behavior | Alongside UI step 0, inventory all inference entry points including fallback, workers, review, settings assistants and direct callers. Record current settings precedence, enforcement and journal boundaries. | Redacted fixtures for the example above, a manual pin, empty catalog and a conflicting instruction. Identify any bypass before claiming coverage. |
| A1 · Resolve intent offline | Map work intent and standing rules onto existing records. Build a pure effective-policy evaluator and explainable settings diff. | Equivalent structured and conversational proposals resolve identically after confirmation. No model, network, write or credential required for structured preview. |
| A2 · Shadow routing | Replay A0 fixtures using current resource snapshots. Compare proposed and existing routes without a second execution. Expose read-only results through UI steps 1–3 and CLI. | All differences explained; no forbidden candidates, leaked metadata, extra calls or silent weakening of pins. Test no-model answers and no eligible deployment. |
| A3 · Govern one real assignment | Enable a single opt-in, bounded local read-only task after A2. Record reservations, actual route, evidence and outcome. | Test timeout, lost acknowledgement, revocation, budget exhaustion and restart. Confirm parity across headless and interactive callers. |
| A4 · Apply scoped settings and extend execution | Add reviewed changes through existing owners, then sandboxed edits, independent review, approvals, tools and mesh delegation one capability at a time. | Demonstrate the full example, including a denied remote fallback, stale approval, simultaneous workers competing for budget, rollback and durable restart behavior. |
| A5 · Expand and optimize | Follow UI steps 4–5 by workflow. Introduce measured adaptive ranking only after baseline comparison. | Track verified outcomes, time, cost, interventions and policy violations by task. Require zero authority violations and duplicate effects; define quality and cost tolerances before rollout. |

Roll back UI, routing and settings changes independently. Restore a prior resolver only where it can enforce every active restriction; otherwise suspend the affected dispatch. Keep receipts, reservations, effective rules and unresolved operations intact. Never revert privacy policy as a side effect of switching UI versions.

**First deliverable:** one offline scenario pack covering the standing instruction, effective policy with provenance, simulated settings diff, three route decisions (reuse evidence, local inference, blocked reviewer), expected owner effects and outcome evidence. Run it through the headless path first, then each UI realization. This gives the two workstreams one acceptance test.

## UI workstream: what changes for the operator

Start with **Needs you → inspect evidence → record a project decision → see the outcome → return**. On a wide browser, the queue can stay beside the review. On a narrow terminal, the review can replace the queue and restore the selected item on return. Both must make the project, decision target, proposed action and consequences clear at confirmation. If the terminal cannot show the required context together, keep inspection available and explain why recording is unavailable. Never silently change the target to make a layout fit.

The UI workstream is complete when a new host can realize a supported task from the same application contract and intent rules without reading Svelte markup or implementing its own workflow. Demonstrate this by adding a previously untested host/theme combination with **no changes to task definitions, authorization or the reducer**. A faithful refusal counts as safe behavior, not as delivered task coverage.

## Starting point and boundaries

- The shipped Svelte console and Python owner are the behavior baseline. Trace `web/src/components/ops/EvidenceAndGates.svelte` through `POST /api/decision/record` to `_record_project_decision` in `src/ozagia/console.py`. Recording a decision and executing downstream work are distinct effects. Verify the actual eligibility and recovery rules before enabling any new writer.
- The [DOM pilot](../ui/interface-intent-dom-pilot.md) tests a fake owner. Reuse `web/src/lib/interface-intent.ts` and `web/fixtures/interface-intent-dom.v1.json` for bridge tests. Its generic confirmation is not yet evidence of a valid project decision binding.
- Extend `rust/crates/ozagia-interaction` for shared local transitions. Its mode, draft and review state already exist. `ozagia-widget-ir` currently projects a read-only description. Keep its redaction guarantees; prove compatibility with the SDK before claiming native Ozma output.
- Review baseline: `ozmalabs/ozma-sdk` checkout `fb2e773`, `spec/prose/profiles/interface-intent.md` and `docs/interface-intent-plan.md`. The profile is draft. Reconcile with the [existing SDK pin](../ui/ozma-integration.md), lock exact compatible revisions and record unsupported features before implementation. Keep draft experiments isolated until reviewed distribution support exists.

## One application, several realizations

1. **Ozagia owner** resolves instance, principal, grants, project and revision. Filter content, counts and operations before projection. Keep session credentials, private paths and unrestricted evidence outside generic presentation records. Python remains the owner until the corresponding Rust service passes its own migration gates.
2. **Application and Interaction IR** names exact versioned tasks, typed arguments, outcomes and local transitions. The Rust reducer owns presentation state: mode, selection, draft, pending identity and focus intent. It emits typed requests. Only the owner authorizes and commits them.
3. **InterfaceIntent** references those tasks and entities at matching revisions. Author content roles, controls, phases, groups and conditional rules once per workflow. Validate references offline. Reject ambiguous IDs, cycles, incompatible vocabularies and unresolved required references. Keep opaque binding handles separate from display text.
4. **Ozma resolution** combines authorized state with host capabilities, accessibility needs, theme, policy and preferences. Check all active `must` rules first; unknown evidence cannot pass. Rank eligible alternatives by `should`, then stable tie-break; `may` grants no authority. Record the chosen mapping, satisfied rules, omitted preferences and reasons for refusal. Use SDK semantics; report gaps upstream with fixtures.
5. **Hosts** realize native Ozma Widget IR, accessible Leptos DOM with local WASM, Ratatui bindings or typed CLI operations. Verify actual focus, visibility, input paths and writer count before arming controls. The live Svelte bridge is a separate compatibility path. Preserve standalone operation without a controller. Piped CLI output can report status without claiming interactive confirmation.

### First intent record: project decision

| Element | Proposed obligation | Evidence |
|---|---|---|
| Content | Scope, stable target, evidence availability, proposed decision and consequences. Distinguish unavailable, unknown and empty. | Compare projections for approver, viewer, revoked user and incomplete data. |
| Phases | Browse → select → inspect → draft → review → explicitly confirm → pending → recorded, rejected or unknown. Return restores valid selection. | Selecting B while A is active, typing, navigating and changing mode cause zero writes or model calls. |
| Must | At confirmation, perceive target, scope, decision and consequences together. Require a distinct confirmation bound to the reviewed arguments. Allow only one active writer for that review across surfaces. | Check actual accessible names, keyboard paths, clipping, narrow viewport and handoff. Editing the decision invalidates consent. |
| Should / may | Prefer evidence beside the decision and stable focus. Allow an authorized read-only status mirror. | Explain a stacked layout; a mirror cannot submit. |
| Outcome | Only an owner receipt establishes success. A lost reply leaves the operation unknown. | Reconcile against durable owner state. Block retries while unresolved; never infer success from a dismissed dialog. |

On scope, authority, revision or host changes, disarm invalid bindings immediately and clear unauthorized data. Apply validated patches atomically against the exact base and generation; resnapshot on gaps or conflicts. Retire old writers before activating replacements. Preserve drafts only for unchanged identity, meaning and disclosure. Reject delayed events and late replies. At dispatch recheck principal, instance, target, normalized arguments, revision, policy and operation identity at the owner. Never replay a write on reconnect.

## Delivery order and exit criteria

| Step | Deliverable and dependency | Exit test |
|---|---|---|
| 0 · Baseline | Console and SDK maintainers map the first journey to actual reads, decision payload, grant checks, durable record, error paths and SDK task references. Capture sanitized legacy traces on disposable projects. | Document missing semantics and recovery gaps. If the owner cannot distinguish absent, committed and unknown effects, block new writes until it can. |
| 1 · Author intent | After 0, add a versioned application fixture, companion rules and positive/negative host examples beside the interaction tests. Map existing reducer events explicitly; keep submit and decision confirmation distinct. | SDK validation and independent fixture checks reject dangling tasks, stale revisions, invented grants and insufficient host evidence. Resolve wide, compact and inspection-only variants deterministically. |
| 2 · Connect the live bridge | After 0, in parallel with 1, wire the real Python owner and Svelte event sources on an isolated test route. Start read-only. After 1 and recovery checks, permit explicit decisions on disposable state. | Compare legacy and intent-driven runs on separate equivalent fixtures. Exercise focus/property changes, reorder, duplicate events, remount, revocation and reconnect. Exactly one authorized decision record, zero unintended effects. |
| 3 · Prove independent rendering | After 1, render the same fixture through native Ozma and Ratatui, then Leptos/WASM. After 2, replay the real owner trace on each. Add typed CLI input/output vectors. | Compare selected identity, scope, guards, outcome and effect count across hosts. Test 34/52/80-column PTYs, browser zoom, keyboard and assistive technology. Demonstrate the unseen host/theme test. Record unsupported combinations. |
| 4 · Qualify and release one journey | After 2–3, independently review traces, packaging, accessibility and rollback. Shadow only authorized reads, then opt in one cohort with a single writer. | Compare completion, navigation steps, wrong-target attempts, recovery and latency with step 0. Set budgets before rollout. Require zero disclosure, wrong-target or duplicate-effect failures and a successful rollback drill. |
| 5 · Expand by workflow | Repeat 0–4 for each row below. Track task, owner, modes, host support, losses, parity evidence and fallback in the [interface matrix](../ui/interface-matrix.md). | Retire a legacy path only after all supported callers and packaged builds pass parity and recovery checks. Record intentional exclusions with an owner. |

Coordinate SDK evidence with its delivery plan: T2 needs T0/I1; T3 needs T1/T2/I3 and includes a typed CLI source and cross-target round trip. Feed live bridge evidence to A4 and browser evidence to A5. Track independent qualification separately. A passing local fixture does not close an SDK gate. Keep UI rollout independent of unrelated backend rewrites; avoid switching renderer and effect owner in the same release.

### Expansion after the first release

| Order | Workflow | Extra requirement |
|---|---|---|
| 1 | Needs you, project status, reports, graph and research reads | Preserve object URLs and return paths, filtered counts, coverage and freshness. Keep setup graph, code index and research distinct. |
| 2 | Conversation, goal preview, new run and follow-up | One visibly addressed editor. Setup, Project, Agentic and Auto share the conversation. Explain Auto; stop on ambiguous scope. Pending work retains its original scope. |
| 3 | Live runs, requests, cancellation and withdrawal | Reauthorize streams; preserve truncation and reconnect semantics. Verify each operation’s own guard and recovery contract. |
| 4 | Setup, settings, inference and mesh management | Separate active from proposed configuration. Keep credential entry and privileged host operations private where required. |

## Release and rollback

Use a server-controlled switch per workflow and host, default off. Pin the selected writer for an in-flight operation. On a safety failure, stop new dispatch, invalidate bindings, reconcile outstanding identities through the original owner, then restore the previous entry point with a fresh authorized snapshot. Keep unresolved operations read-only across rollback. Never dual-submit or copy consent between versions.

For every release retain redacted traces, revision pins, host capability snapshots, rule evidence, failure cases and the rollback result. Run focused reducer and adapter tests, the [repository checks](../../AGENTS.md), packaged console asset verification and a clean-install smoke test. Include lost replies both before and after commit, sign-out during review, offline drafts and a deliberately corrupted trace that the independent checker must reject.

**First UI change:** a test-only project-decision trace and binding inventory from step 0, with the approver, unauthorized viewer, stale review and lost-reply cases. Leave production routes, generated assets and SDK dependencies unchanged until those gaps are understood.
