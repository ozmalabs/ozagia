# Web · a workspace for decisions and work

[Reference](README.md) / [Visual specimens](index.html) / [Route inventory](../../web/src/lib/routes.ts) / [CSS tokens](reference.css)

**Implementation target:** [Leptos + Axum + Tailwind migration](migration.md). Svelte is the compatibility baseline during rollout. The specimens define visual and behavioural outcomes, not a component library to port verbatim.

**Adaptive workspace:** use the [shared mode and setup graph contract](modes.md) for conversational work. Show a mode menu with Auto resolution next to the destination, keep native browser reverse tabbing, and adapt secondary signals to the project. A mode change never navigates away from the current object. The original W3 specimen illustrates run hierarchy; the T1 mode study supplies the additional selector states.

## Shell

Use the existing URLs. Keep **Needs you, Projects, Runs, Research** as work destinations; group **System** and **Settings** at the foot of the rail. Put identity, access and sign-out in the account menu. The gallery shows a subset for a single project. A breadcrumb gives the parent and current object, not the entire navigation tree. One page title, one primary task, optional right inspector. Commands (Ctrl/⌘ K) are always available by button. Replace the global bottom goal bar with **New goal** in the queue, project and palette. Use the reclaimed space for the current object.

| Available width | Layout | Behaviour |
| --- | --- | --- |
| ≥1120px | 216px rail, 56px breadcrumb, main up to 1184px including 32px padding. Optional 288px inspector, 32px gap. | Keep at least 480px for central work; otherwise stack. Reserve inspector for secondary facts. |
| 800–1119 | Rail, single main column. | Details follow content in a disclosure, with a jump link near the title. Preserve open item across resize. |
| 320–799 | Brand + Menu, 16px gutters, 24px title. | In-flow navigation, single column, labelled key/value rows. Decisions and editing get their own full-width view. Return to trigger on close. |

One document scroll by default. For live runs, a sticky reply area may occupy at most 30% of the visual viewport with equivalent reserved space; fall back to inline with “Jump to reply” when the keyboard opens or height is limited. Never cover the last message, focused control or receipt. Follow the tail only while already at it. Use native Back for view changes; restore the originating row, filters, scroll and selected lens. Authorised object links survive reload. No credentials, drafts or private prompt text in URLs.

## Screen contracts

| Entry / reference | First reading order | Action and return |
| --- | --- | --- |
| `/` [W1](index.html#inbox) | Attention count and coverage → ranked rows: reason, subject, scope, consequence, age → recently opened. | Open specific decision, failure or conflict, then return to the same queue. Empty: “No open requests in 3 linked projects” + Resume latest / New goal. Explain excluded sources under Coverage. |
| `/projects`, `/p/:project` | Searchable project names, open attention, last update → selected project’s goals and latest runs. | Open goal or New goal. Unregistered/no journal is “Not set up” with allowed setup instructions, never “0 complete”. |
| New goal / revise | Project → desired result → constraints → proposed wording and current vs proposed scope. | Review goal → explicitly record or revise. Show resulting goal and revision; starting execution is a separate action. Keep text on validation failure. |
| `/p/:project/g/:goal` [W2](index.html#goal) | Overview: desired result, state, next blocker, current instruction map, last verified outcome. Plan: ordered tasks and directional relations. History: dated changes, actor, evidence. Investigate: linked inquiry. | Keep lens in URL. Review instruction changes before a bound launch; show carried-forward vs confirmed. On narrow screens task selection opens detail with Back to plan. |
| `/runs` | Active and recent runs with project, title, state, owner and last activity. | Resume by name or New run. Disconnected service: keep available history, identify host state, offer reconnect. |
| `/p/:project/g/:goal/run` or standalone [W9](index.html#new) | Explicit goal or “Standalone”, request, effective instructions/model and human duration. | Start run once; wait for receipt and navigate to its URL. Keep override attribution and limit validation adjacent. Never silently downgrade a bound run to standalone. |
| `/runs/:session` [W3](index.html#run), [W5](index.html#done), [W8](index.html#offline) | Title, parent, one state, result or current step, conversation and addressed editor. Inspector: workers, files, checks, plan and activity graph on demand. | Stop only while cancellable. Keep active draft local when queue unsupported. Completed: Send follow-up only if permitted. Disconnected: show freshness and reconciliation. |
| Decision / operation [W4](index.html#review) | Question, affected scope, effect of yes/no, evidence and validity. | Use a labelled dialog for short reviews or full page for long diffs. First focus heading, not consent. Decline is a decision; Decide later closes. Return a durable receipt or actionable failure. |
| `/research`, `/r/:project/:id`, goal investigation [W6](index.html#research) | Separate standalone and linked investigations. Library: sources; Fetch: retrieval status; Screening: inclusion reason; Evidence: claim + locator; Consensus: agreement and dissent; Citation: supported wording + provenance. | Keep selected source through views. Compare conflicting passages side by side if space permits, else stack with repeated source labels. Mark inaccessible sources and unsupported claims. Preserve originating goal link. |
| `/system`, `/system/graph`, `/system/components` | Health exceptions first, scope and freshness, then subsystem details. Graph: query, selected node and labelled relationships. Components: available component inventory. | Diagnostics on demand. Offer a keyboard-readable node/edge list equivalent to the graph. Maintenance preview shows target, expected effects and confirmation separately. |
| `/settings`, `/settings/system`, `/settings/inference`, `/account` [W7](index.html#settings) | Separate personal preferences, system state, inference routing and identity. Distinguish effective, saved, proposed and host-managed values. | Explicit Save for persisted edits; clarify browser-only persistence. Prepare/download ≠ install. Preserve `/system/inference` alias. Warn on abandoning dirty fields. |
| Sign-in, denied, missing | Identify site and allowed method; explain unavailable access without leaking object details. | Return to requested safe internal path after authentication. Denied: switch account or return home. Missing: parent or search. Never auto-create. |

### Reusable examples

```text
Runs / Relay                                      [New run]
Filter by name…                    State: All    Owner: Me
Check retry policy        Running          You        14:08
Review release notes      Needs decision   Jin        13:57
Update usage guide        Stopped          You        12:21

Change review / src/retry.py                Reported by test runner
Observed diff · base 23ac → working tree                  +1 −1
  18 − if attempts > limit:
  18 + if attempts >= limit:
Local checks · 3 passed at 14:09 · staging untested

Review expired
Revision 8 replaced revision 7. No decision was recorded.
[Compare revisions]    Back to queue
```

## Component standards

- **Type:** system sans, title 28/36 weight 650, section 18/26 600, body 16/24 400, controls and metadata 14/20, code 14/21 system monospace. Use tabular numbers for counts. Prose ≤72ch. Wrap names; keep the distinguishing portion of IDs visible and provide full copyable values. Avoid uppercase status paragraphs.
- **Rhythm:** 4px base; 4 label/value, 8 related controls, 12 compact padding, 16 row inset, 24 groups, 32 sections. 6px controls, 8px editor/dialog corners. Prefer a rule or whitespace to nested cards. No shadow except floating overlays. One status per object at a time; show evidence separately.
- **Colour:** dark default, explicit light and system options. `reference.css` is the paired palette: canvas/rail/panel for elevation, ink/soft for readable text, line for decorative division only, accent/on for action, attention for unresolved decisions, danger for failure/destruction, focus for the keyboard ring. Use glyph + word for status, inset bar + weight for selection, outline for focus. Keep success distinct with `✓ Passed`. Never encode state by hue alone.
- **Controls:** One filled primary, outlined secondary, text navigation. Destructive controls use specific verbs and a separate position. Minimum 36px control height, 44px touch, at least 24 × 24 CSS px pointer targets except inline text. Inputs have persistent labels, units, hint and inline error; focus the first invalid field and associate messages programmatically. Preserve the entered value. Submit once while pending. Enter reviews a single-line goal, Shift+Enter inserts a line where supported. For multiline run requests Enter inserts a line, Ctrl/⌘ Enter invokes the labelled action. Never submit during IME composition.
- **Collections:** Real links for navigation, buttons for actions. Use lists for variable summaries and native tables for comparable columns; expose sorting and row headers. Never nest buttons in a row link. Use links with current-page indication for routed lenses. Use APG tabs with arrow navigation only for local panels. Disclosures expose expanded state. A palette filters by action/object; arrows change selection, Enter opens, Esc dismisses without changing the underlying draft.
- **Updates:** Loading takes the final row shape. Report writes beside their originating control. Toasts may duplicate receipts, never replace them. Announce important transitions once in a polite status region; reserve alerts for immediate errors. Animate optional transitions ≤160ms; disable under reduced motion. Do not animate reordering or stream tool chatter to a screen reader.

## Acceptance

Target WCAG 2.2 AA: 4.5:1 normal text, 3:1 large text and meaningful UI boundaries, visible 2px focus ring with ≥2px offset. Check both palettes, forced colours, keyboard-only, reduced motion and a screen reader. Skip link → main heading → local actions in document order. Trap focus only in modal dialogs; Esc and visible Close restore the invoking control. Ensure no focus is obscured. On navigation announce the new title, not the whole page.

Exercise 1440 × 900, 1280 × 800, 1024 × 768, 390 × 844, 320px and 400% zoom. No page-level horizontal scrolling; constrain code/diffs to named scroll regions and offer wrapping. Rehearse 100-character identifiers, 500 rows, empty and partial states, reconnect, identity expiry, virtual keyboard, a late incoming decision and a failing save. Run the repository web checks including Playwright and axe when implementing. The static study demonstrates hierarchy; its specimen controls are not production widgets.
