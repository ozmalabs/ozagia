# Ozagia interface reference · 01

**24 December 2026:** [Run the native workspace](../results/native-workspace.md) · [seventeenth integration run](../results/native-workspace-seventeenth.md) · [release dependencies](../plans/native-remaining.md) · [roadmap and product comparisons](../plans/2026-12-24_native_intent_workspace.md) · [baseline checks](../results/native-intent-workspace-baseline.md). U4 remains blocked.

**Terminal: an adaptive dashboard containing a conversation. Web: find what needs you, inspect the evidence, act and return.** Both should answer three questions without opening a log: What am I working on? What changed? What can I do next?

**[Modes and setup graph](modes.md)** · [Try the dashboard](index.html#terminal). Focus the dashboard and press **Shift+Tab** to cycle Ozagia management → Project management → Agentic → Auto. Switch the project sample to see different signals and Auto choices. The conversation stays in place across mode changes. OMP is the reference for interaction speed, not for removing dashboard information.

**[Open the screen gallery](index.html)** locally in a browser (`xdg-open docs/ui/index.html` from the checkout). No server, fonts or network required. Use the screen selector and theme switch; try Needs you → Review → View report, then the narrow terminal. These are linked, illustrative states, not a simulator. The outer selector and notes are review tools, not product chrome. In a source viewer, use the previews below.

| [Web specification](web.md) | [Terminal specification](terminal.md) |
| --- | --- |
| ![Proposed active run with one addressed editor and a secondary inspector](preview/web.png) | ![Proposed compact terminal with the editor in focus](preview/terminal.png) |

**[Full Rust migration DAG](implementation-dag.md)** · **[Migration inventory](migration-inventory.md)** — migrate every rebuilt Ozagia capability to Rust in dependency order. Leptos + Axum + Tailwind is the web stack; TUI, CLI, API, auth, graph, services and persistence also move to Rust. Python compatibility stays until parity, tests, packaging and rollback are verified. No broad Python rewrites.

**[Ozma integration plan](ozma-integration.md)** — use the pinned Ozma SDK application, interaction, web-service and optional WebMCP contracts as the shared presentation/service boundary. Ozagia’s task and authority model remains canonical; identify SDK gaps by named residual, with fixtures and a proposed contract change rather than a private divergent interpretation.

This is a proposed design standard, dated 16 December 2026. It builds on the [owner decisions and attention model](../plans/2026-12-10_web_console_redesign.md), [operator settings](../plans/2026-12-15_operator_settings_ux.md) and [web settings](../plans/2026-12-15_web_settings.md). Those contracts govern authority and ranking. These screens specify presentation. Examples use a fictional project, **Relay**, at different moments. They do not promise new routes, permissions, verification, steering, queueing or telemetry.

**[Intent-defined AI and Ozma UI migration plan](../plans/2026-12-22_ozma_intent_ui.md)** — resolve standing instructions, settings and inference routes into governed work, then present the same decisions and outcomes across hosts.

## Assessment

Heuristic review of the local working tree, including in-progress UI edits, not a production benchmark or a user study. Firefox, 1280 × 800, bundled console served by `web/e2e/serve_run_fixture.py` (scripted worker); tmux at 80 × 24 and 52 × 16 with an unregistered directory, no model request. The run capture is full-page: the horizontal goal bar was fixed to the bottom of the initial viewport. Different goal and request text come from the fixture, not evidence of a routing bug.

| Priority | Observation and consequence | Required change and reference |
| --- | --- | --- |
| P0 | [Finished run](baseline/run.png): “Finished”, “The turn has finished”, “Idle” and “Cancel run” precede the report. The fixed goal field is visible before “Send to this run”, which begins below 800px. A plausible reply can go to the wrong workflow. | One lifecycle label, outcome first, only the run editor. W3/W5/W8. Inspect `web/src/App.svelte`, `routes/Run.svelte`, `components/Composer.svelte`. |
| P0 | [Runs](baseline/runs.png): a request, model/time controls, run list and unrelated sticky goal input compete. There is no visual commitment to starting versus finding work. | List first, explicit New run, separate scoped start view W9. Preserve goal-bound launch and its instruction map. |
| P1 | [Needs you](baseline/home.png): an empty queue gives the most contrast to goal entry. The trailing coverage paragraph has to qualify “Nothing needs you”. | Put actionable rows first, explain coverage at the point of the claim and show a return path. W1. |
| P1 | [Inference](baseline/settings-inference.png): active routing, preparation, diagnostics and the goal bar share the page. Nearly identical outlines on inputs and actions make the effect hard to predict. | Group by active vs proposed, one filled action, no global composer. W7. |
| P1 | [Terminal comparison](terminal.md): absent goal and plan, idle coordinator and worklog tabs occupy six opening rows. At 52 columns the footer ends in `^W D`; `/res` crosses the divider and `/sessions` appears below unrelated matches. | Keep the dashboard. Replace empty panels with project signals, rank commands by name and replace hints atomically. T1–T3. |
| P2 | The browser has shareable object URLs, skip navigation, a command launcher and a useful project rail. The terminal already separates live activity from the worklog and has an editor, catalog and worker view. | Keep these affordances. Improve composition before changing framework or adding views. |

Scorecard: 0 = blocks the task, 1 = competing cues or extra recovery, 2 = clear in observed path, — = not exercised. Scores judge these samples, not feature completeness.

| Surface | Start / orient | Identify input destination | Read outcome | Compact layout | Discover commands |
| --- | --- | --- | --- | --- | --- |
| Terminal | 1 | 2 | — | 1 | 1 |
| Browser | 1 | 1 | 1 | — | 2 |

## Shared requirements

1. **Name the object and consequence.** Project = scope; goal = durable desired result; plan = revisioned tasks; session = conversation; run = execution context; turn = one request and its response; worker = participant; investigation = independent or goal-linked inquiry. Show friendly names first, stable IDs on inspection. A finished turn does not complete a goal. Never infer that a terminal session and browser run share an ID.
2. **One input owner.** Show the destination beside the caret. A draft belongs to principal, project, object and mode. Never carry it silently across targets. Preserve text, selection, focus, filters and reading position on return within the same session. Clear private state on sign-out. “New goal” always opens explicit review, even from commands.
3. **Tell the truth about evidence.** Use `Reported edit · retry.py` for worker testimony, `Changed · +4 −1` for an observed diff, `3 passed · local · rev 7` for a matching test result. Provide source, time, scope and revision when available. Never promote a report to verification or “no data” to zero. A newer revision marks old evidence as historical.
4. **Keep decisions bounded.** Show actor, target, effect, exclusions, revision, expiry if applicable, evidence, result of declining and required identity assurance. Review is read-only. Check permission and freshness again on commit; handle step-up, denial and conflicts. No preselected approval, implicit execution on priority change, or silent replay after reconnect. Show a receipt with actor, time and resulting status. W4 is illustrative; use the actual gate vocabulary.
5. **Respect attention.** Use the existing ranking and per-principal rules, with stable ordering for ties. New events update counts without moving a focused item. Announce additions; offer “Show 3 new”. Selecting, viewing, acknowledging, snoozing and resolving are distinct. Only offer actions backed by a capability. Never let a hidden tab acknowledge work.
6. **Keep data and actions distinct.** Do not infer authority from role labels, or service readiness from the existence of a saved conversation. Reserve the primary treatment for one next action per task. If unavailable, explain why and give a valid alternative. Escape, Back and closing a panel never grant consent.

### State and copy contract

| Condition | Example | Interaction |
| --- | --- | --- |
| Initial load / refresh | “Loading runs…” / “Refreshing · Last updated 14:08 UTC” | Reserve final geometry; retain known rows on refresh. No empty success before response. |
| No records / no matches | “No runs in Relay” / “No runs match ‘timeout’” | Start a run if allowed / Clear filters. Keep query editable. |
| Partial | “2 projects checked · 1 unavailable” | Keep visible results, identify failed source and retry only that read. |
| Active | “Running · Checking retry limits” | Replace transient progress in place. Stop targets only the named run; show Stopping until acknowledged. |
| Busy input | “Draft” → “Queued for next turn” → “Delivered” | Queue only on durable acknowledgement. Steering means delivery to *this* turn and needs a separate capability and receipt. Otherwise preserve draft; explain when Send returns. |
| Interrupted / unknown write | “Connection lost · Delivery unknown” | Retain draft, pause automatic actions, reconnect and reconcile by request identity. If unresolved show history, never blind retry. |
| Failed / stopped | “Test runner stopped · 1 edit reported” | Preserve partial changes, evidence and cause. Review before explicit retry; label a new attempt. |
| Blocked / stale | “Plan changed from 7 to 8” | Invalidate old review. Compare versions and reopen; do not silently rebase consent. |
| Read only / expired | “Only an approver can decide” / “Sign in again” | Show allowed inspection or return URL. Recheck identity and scope before restoring a draft. |
| Complete | “3 local checks passed · Staging untested” | Result, evidence, next action. Omit idle and stop controls. |

Use sentence case, concrete verbs and pluralisation (`1 edit`, `2 edits`). Use localised short times with absolute time and zone available. Say “Review plan”, “Start run”, “Reply to run 42”, never “Submit” across all three. Preserve technical names in paths and identifiers. Do not expose raw service payloads, secrets or stack traces in summaries or copied links.

## Acceptance and rollout

Establish parity baselines and fix release-blocking UX defects without broad rewrites. Build replacement functionality in Rust. Keep Python compatibility until the corresponding Rust slice passes parity, tests, package and rollback checks. Treat each row as a release check for the relevant increment; the design gallery is not evidence that the product passes.

| Rehearsal with fake data | Pass condition |
| --- | --- |
| Start Relay, add a draft during work, inspect worker, return, finish | Correct destination throughout; draft and caret survive. No Cancel after finish. Web at 1280 × 800 shows outcome and reply affordance without scrolling through metadata. |
| Incoming row while reviewing, revision changes during confirmation | Same item stays focused. Old decision cannot apply. Back restores the filtered queue. |
| Drop connection after sending, reconnect twice | One request at most, explicit unknown until reconciled; no false success. |
| Viewer opens a decision; approver opens it after expiry | Evidence still readable where permitted; no executable stale or unauthorised control. |
| Compare opposing sources, trace a check to a file, return to goal | Original source, revision and evidence status recoverable without parsing a raw log. |
| Keyboard-only and magnified review | Follow the platform checklists. Record viewport, fixture, theme, action sequence, before/after and exceptions. |

For human validation, give operators the tasks above without shortcut hints from a facilitator. Ask “What will Enter do?” and “What has actually been verified?” before action. Record wrong-target attempts, time to first correct action and recovery failures; any incorrect dispatch or approval blocks release. Pair with [existing accessibility findings](../results/2026-12-11_r7_accessibility.md) and the [session script](../results/2026-12-11_r7_user_sessions_script.md).

## Comparative references

| Reference | Borrow | Boundary |
| --- | --- | --- |
| [Oh My Pi](https://github.com/can1357/oh-my-pi) · local 19.7.0 | Prompt as anchor, inline completions, worker drill-down | Preserve Ozagia’s journal, key meanings and reviewed scope. |
| [Kiro queue steering](https://kiro.dev/docs/cli/chat/queue-steering/) | Distinguish next-turn queue from current-turn direction | Never imply a transport capability. |
| [Linear issue properties](https://linear.app/docs/issue-properties-home) | Priority separate from state; directional dependencies | A relation is not permission to start. |
| [GitHub Primer PageLayout](https://primer.style/product/components/page-layout/) | Primary content, optional pane, responsive navigation | One inspector, not a permanent dashboard of every subsystem. |
| [WCAG 2.2](https://www.w3.org/TR/WCAG22/) and [APG patterns](https://www.w3.org/WAI/ARIA/apg/patterns/) | Contrast, reflow, focus, keyboard and dialog expectations | Prefer native controls. Test actual assistive technology, not only automated checks. |
