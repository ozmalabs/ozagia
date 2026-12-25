# Ozagia site: one workspace for projects, agents and research

Status: **R0–R6 implemented; R7 automated checks and hosted recovery rehearsed; human acceptance remains.** Owner decisions are recorded below. See [R7 checkpoint](#r7-checkpoint-2026-12-11-acceptance) and [Finish R7 with representative decisions](#finish-r7-with-representative-decisions).

Builds on the [website and project management stream](2026-12-04_website_project_management_stream.md)
(Stream B) and replaces its current console UI. It keeps Stream B's authority
boundary: outcomes journals are the only workflow store, and the backend
checks every effect at the time it happens.

## Owner decisions (2026-12-10)

1. **Technology:** a lightweight front-end framework is acceptable.
   Selected: Svelte 5 with Vite (see [Front end](#front-end)).
2. **Visual direction:** dark and light themes, dark by default. Form follows
   attention first, then function.
3. **Scope:** `ozagia.hrdwrbob.net` becomes a full site. It must support
   authenticated writes and agent direction, not only a read-only window.
4. **Research and goals:** both. An investigation can be linked to a goal and
   can also stand alone as its own scope.
5. **Needs-you ranking:** accepted as proposed. It is built on the Ozma
   attention model in `ozma-sdk/spec/prose/core/attention.md`.
6. **Attention records:** both. Acknowledgements are journaled; snoozes and
   presentation records go in a per-principal attention log (see
   [Storage](#attention-model)).
7. **Roles:** viewer, contributor, approver and owner are enough for now.
8. **Gate decisions:** the assurance level is configurable, from automatic
   up to physical authentication (see [Gate assurance](#gate-assurance)).
9. **Browser notifications:** allowed, opt-in, for urgent attention requests.

## Problem

The current console is a proof of concept. It shows that the data and
operations work, but it is not built around what a person needs to do next.

Observed on 2026-12-10 against a local copy with three registered projects
(Firefox, 1440×900):

- The Projects view takes 5.6 s to load and renders 543 buttons, 232 tables and
  175 disclosures on one 3,700-pixel page.
- The first content after load is a diagnostics table ("Torn journals 0",
  "Stale snapshots 0"), shown before any work.
- The portfolio queue repeats the same intent title as a button on every row.
  Narrow columns wrap states mid-word ("que / ued", "suc / cee / ded").
- Journal mechanics are primary content: cursors, sequence numbers,
  "current-revision work".
- The tabs follow subsystems (Graph, Status, Worktree, Testing, Actions), not
  tasks. Research opens on an empty ID field with an error.
- The page footer lists 25 API endpoints.
- `console.py` holds the server and about 120 KB of JavaScript in one Python
  string.

The coordinator TUI (`src/ozagia/harness/terminal_screen.py`) has the better
structure and is the reference for the site:

| TUI element | What it does for attention |
|---|---|
| Goal line pinned under the title | The current purpose is always visible |
| Status pane: coordinator state, active agent, folded plan (Ctrl+O) | What is happening now, in two or three lines; detail on request |
| Worklog with Project / Agents tabs (Ctrl+T) | One stream of what changed, split by audience |
| Projects side pane, shown only at ≥96 columns | Context without competing with the main task |
| Composer always at the bottom ("Message Ozagia") | Intent is the entry point; structure is added later (`/save`, `/link`) |
| Command palette (`/` or Ctrl+P), fuzzy-filtered | Every action reachable without menus |
| Projects → Goals → Tasks drill-down with single-key actions | Navigation by object, actions where the object is |
| Hint bar that changes with state | Teaches the next useful key, not every key |
| Explicit confirmation before consequential steps | Authority stays visible |

## Attention model

The site adopts the Ozma attention model and maps it onto Ozagia records.

| Ozma concept | Ozagia meaning |
|---|---|
| **Condition** | A journal-derived fact that may need a person: a required gate awaiting a decision, a failed attempt needing review, a tracker draft whose destination changed, a research contradiction, stale work. Conditions are computed from journals and are never stored as UI state. |
| **Attention request** | A scoped request to make a principal aware of a condition: audience, reason, urgency, delivery window, permitted content, action links. |
| **Presentation** | How the site shows a request: inbox row, badge count, live strip, in-page alert, browser notification. Each presentation has its own identity and records whether it was deferred, suppressed, grouped or replayed. |
| **Receipt** | The strongest evidence actually available: rendered in an open page, explicitly acknowledged, or acted on. The site never records "seen". |

Rules taken from the spec and applied here:

- **A condition clears only through the workflow.** A gate stops needing
  attention when it is decided, not when its row is dismissed. Acknowledging
  means "I own this"; it neither clears the condition nor acknowledges it for
  anyone else.
- **Action buttons start separately admitted operations.** "Approve" on an
  inbox row opens the same reviewed decision flow as the goal page. The
  attention record grants no authority.
- **Least intrusive presentation that meets the urgency.** The default is an
  inbox row plus a badge. In-page alerts follow the WAI-ARIA alert pattern
  and do not take focus. Browser notifications are opt-in per user and
  device, and reserved for urgent requests within their delivery window.
  - First, the Notifications API while a site tab is open. This needs no
    third-party service.
  - Later, optional Web Push for closed tabs. Web Push delivers through the
    browser vendor's push service, so a push carries only a disclosure-safe
    summary ("Ozagia: 1 decision needs you"). The site fetches detail after
    the user opens it. Push subscription is a separate opt-in.
  - A notification click opens the item. It never approves or acts.
- **Delay, snooze and replay are separate.**
  - Snooze changes when a request is presented again; it does not move a
    deadline.
  - Replay is a new presentation linked to the original occurrence.
  - Reconnecting or refreshing rebuilds the list of active conditions without
    re-firing old cues.
- **Grouping keeps members.** Ten failed attempts on one goal can show as one
  row. Acknowledging the group does not acknowledge each member, and every
  member stays reachable.
- **Recurrence is a new occurrence.** If a condition clears and returns, the
  site shows the new occurrence and keeps the earlier one distinguishable.
- **Disclosure follows the viewer's access.** A presentation shows only what
  its audience may read. A shared or read-only surface can say "1 private
  decision waiting" without the title.

Ranking (owner-accepted): required gates and decisions, then failed attempts
needing review, then tracker drafts whose destination changed, then research
contradictions, then stale work. Within a rank, order by delivery deadline and
then age.

**Storage.** Conditions are derived from journals and never stored as UI
state. The records about attention are split by what they mean:

- **Acknowledgements are journaled** in the relevant project's outcomes
  journal as attributable, idempotent events ("principal P took ownership of
  occurrence O"). Other people can see who owns an item, and replay
  reproduces it. An acknowledgement changes no workflow state.
- **Snoozes, delays and presentation records** go in a per-principal
  attention log under the state directory. They are personal schedule and
  delivery history. Losing the log loses only that history.

The acknowledgement event type is a contract change to the outcomes journal,
so it is coordinated with Stream A before implementation.

### Scope limits (apertures)

Stream B already borrows Ozma's aperture vocabulary. The site uses the
`aperture.proto` distinction between limits that were **chosen**, **forced**
and **negotiated**, and the person's recourse (**relax**, **escalate**,
**propose**). Expanding **Review scope** to more repositories, links or
evidence must never expand authority. Every limit is stated with its recourse,
for example: "You can read REL-42. Posting requires Jira write access.
Keep a local draft, or request access."

## Visual system: attention first, then function

Visual weight is allocated by attention level. Each level has fixed tokens for
contrast, colour, size and motion. A component chooses its level from the
attention model; it does not choose colours directly.

| Level | Used for | Treatment |
|---|---|---|
| **Act** | Needs-you items that require a decision or response | Highest contrast, single accent colour, primary action visible |
| **Aware** | Running work, changes since last visit | Normal contrast, status chip, no accent |
| **Ambient** | Healthy state, history, counts | Low contrast, small type, no motion |
| **Recessed** | Provenance, journal records, diagnostics | Hidden in the inspector or System until requested |

- **Themes:** dark by default, light available, plus a system-preference
  option. Both themes meet WCAG 2.2 AA contrast at every level, including
  Ambient.
- **Colour carries meaning, never alone.** Every state also has text and a
  shape or icon. The single Act accent is not reused for decoration.
- **Motion only for change in progress.** A running agent may show a subtle
  live indicator. Motion respects `prefers-reduced-motion`, as the TUI
  respects `OZAGIA_REDUCED_MOTION`.
- **Calm is the resting state.** With nothing at the Act level, the home view
  shows one line ("Nothing needs you") and the Aware strip.
- **Brand:** take the Ozma and ozAGIa marks and palette from
  `src/ozagia/brand` and the TUI so the site and terminal feel like one
  product.
- **Type and density:** a system font stack, tabular numerals for counts and
  times, and comfortable and compact density settings. IDs and hashes use
  monospace and never wrap mid-token; they truncate with a copy action.

## Shared object model

The three surfaces meet at the **goal** (the canonical intent). Project
management, agent work and research are lenses on the same goal.

```
Project ─┬─ Goal (intent, revision, success criteria)
         │    ├─ Work items, dependencies, milestones         (Plan lens)
         │    ├─ Agent sessions, attempts, worker transcripts (Run lens)
         │    ├─ Linked investigations                        (Investigate lens)
         │    ├─ Decisions and gates
         │    └─ Tracker links and drafts
         └─ Standalone goals
Investigation ─ question, sources, references, claims, evidence, screening
                (standalone scope; may be linked to one or more goals)
```

An investigation-to-goal link is a journal-recorded operation, like a project
link: idempotent, revision-fenced and reversible by an explicit unlink. The
research graph keeps the investigation's content. The link records only the
association and who made it.

## Layout

```
┌──────────────────────────────────────────────────────────────────────┐
│ ozAGIa · Project ▾ · Goal: "What's holding up the release?"   ⌘K  ● │  top bar
├────────────┬───────────────────────────────────────────┬─────────────┤
│ Needs you 3│  Goal view                                │ Inspector   │
│ Running  2 │  [Overview] [Plan] [Run] [Investigate]    │ (on demand) │
│ ───────────│                                           │ evidence,   │
│ Projects   │  Since you were last here: 2 tasks done,  │ provenance, │
│ Goals      │  1 decision waiting.                      │ journal     │
│ Research   │                                           │ record,     │
│ System     │  …lens content…                           │ diff        │
├────────────┴───────────────────────────────────────────┴─────────────┤
│ › Message Ozagia…                         Enter send · / commands    │  composer
└──────────────────────────────────────────────────────────────────────┘
```

- **Home is "Needs you":** the ranked attention inbox across the projects the
  viewer can see, followed by the Running strip.
  People who can create goals have a labelled **Describe a goal** composer
  directly below the page heading, visible without scrolling.
- **Left rail:** scope (projects, goals, investigations) and System. It
  collapses to icons on narrow screens and becomes a sheet on mobile.
- **Goal view:** one header (outcome, state, project, last change) and the
  lens tabs. Overview is the return-to-work summary plus this goal's attention
  requests.
  - **Plan:** list or board grouped by milestone, with dependencies and
    blockers.
  - **Run:** the TUI's Status and Worklog in the browser: coordinator phase,
    active agents, the plan (folded by default), and a Project/Agents
    worklog. Worker transcripts open in the inspector.
  - **Investigate:** linked investigations, with the existing library,
    screening, evidence, consensus and citation views as sub-tabs.
- **Research section:** all investigations as standalone scopes, each with a
  "linked goals" panel.
- **Inspector:** a right-hand drawer for anything that explains or proves:
  evidence, revision diff, journal events, tracker history, provenance.
- **Composer:** creates a standalone goal or messages the coordinator for the
  open goal. On pages other than Home, it stays in the bottom dock. Same
  commands as the TUI.
- **Command palette (⌘K / Ctrl+K, `/` in the composer):** TUI command names
  (`/scope`, `/link`, `/draft`, `/review-draft`, `/open`, `/coordinate` …)
  plus navigation.
- **System:** operator tools (graph, status, worktree, testing, actions,
  source health, API reference), out of the daily path.
- **URLs:** every view and object has a stable, shareable URL
  (`/p/ozagia/g/<intent>/plan`, `/r/<investigation>/evidence`). Place
  (selection, scroll, open inspector) survives refresh.

## Full site: identity, authority and agents

Making the hosted site writable is the largest change. It completes the parts
of Stream B B0, B2 and B4 that were deferred for the single-user pilot.

- **Identity.** Authentik OIDC (authorization code with PKCE) issues a server
  session. A principal is `(issuer, sub)`, as designed in the B0 interface map.
  NPM forward-auth stays as an outer gate. Forwarded headers alone are not
  trusted as identity.
- **Authorization.** Default deny. The project access registry assigns roles
  (viewer, contributor, approver, owner) per project and is audited. Every
  read and write checks role and project scope on the server. Page access and
  visible controls grant nothing.
- **Operations.** Site writes call the existing canonical `OutcomeStore`
  operations with the principal as the attributed actor, using the same
  revision fences, previews and idempotency keys as today. Gate decisions
  follow the configured assurance level ([Gate assurance](#gate-assurance)).
- **Request safety.** CSRF tokens, same-origin checks, a strict CSP with no
  inline script, rate limits on writes, and an audit log per principal.
- **Agents.** The agent service currently listens on an owner-only Unix
  socket and runs as the owner. The site reaches it through a narrow,
  authenticated bridge:
  - Every call carries the principal.
  - The service enforces the principal's role for each operation (start,
    message, cancel, watch).
  - Workers keep running under the existing resource grants and approval
    gates.
  - Model spending and external effects stay behind those gates; a site role
    does not bypass them.
  - Live output streams to the browser over Server-Sent Events.
- **Deployment.** The container needs write access to the outcomes journals
  and attention store for the projects it serves, plus the agent bridge. The
  current read-only mounts and `--public-read-only` flag change only once the
  points above pass review. The deployment change lives in `~/code/setup` and
  is made there separately.

### Gate assurance

Each gate has an assurance level, set by policy. A decision is accepted only
if it meets the level in force when it is recorded.

| Level | Who or what decides | Binding |
|---|---|---|
| **Automatic** | The gate policy, when its stated conditions hold (for example current passed validation, within budget, no unresolved effects) | The decision is attributed to the policy and its version, not to a person. It is journaled and listed for review like any other decision. |
| **Confirm** | A signed-in principal with the approver role | In-page confirmation showing the gate summary, destination and digest |
| **Re-authenticate** | An approver who has just signed in again | A fresh OIDC login (`max_age`) and a confirmation bound to the gate revision |
| **Physical** | An approver holding any registered WebAuthn authenticator | A WebAuthn assertion with user verification, signed over a challenge derived from the intent, gate, revision and action digest |
| **Terminal** | The owner at a local TTY | The existing exact gate-specific phrase, unchanged |

- **Where levels are set:** per project, with defaults per effect class:
  repository write, model spending, external publication, organization
  publication. A gate can name a stricter level than its project default.
  The default for new projects is **Confirm**; **Automatic** must be chosen
  explicitly.
- **Changing the policy is itself gated** at the strictest level the change
  affects. Lowering external publication from Physical to Confirm needs a
  Physical approval. Each policy change records a new `policy_version`,
  which gates already carry.
- **Every level is fenced.** A decision is refused if the gate revision,
  action digest or policy version changed since it was presented. Retries
  are idempotent.
- **Physical binds to the content.** Authentik can require a security key at
  sign-in, but that proves the login, not this decision. The site therefore
  issues its own per-decision WebAuthn challenge. Verifying WebAuthn
  signatures needs a crypto library the standard library lacks. It goes in an
  optional `site` extra (for example `cryptography`). Without it, the site
  reports that the Physical level is unavailable and refuses those gates.
  It never falls back to a weaker level.
- **Automatic still produces attention.** An automatic decision creates an
  Aware-level entry ("Approved automatically by policy v3"), so automation
  stays visible without interrupting anyone.

## Front end

- **Stack:** Svelte 5 and Vite, as a single-page app with a small router. It
  compiles to plain static assets with no runtime framework server. Chosen
  over Preact for smaller output and simpler local state.
- **Location:** source in `web/`. Build output goes to package data under
  `src/ozagia/console_web/` so the Python package and container need no Node
  at runtime. The core keeps its standard-library-only rule; Node is a
  development and release dependency only.
- **Build output:** committed, with a check that a clean `npm ci && npm run
  build` reproduces it. The hosted container runs from the checkout, so the
  assets must be present there.
- **Pinning:** lockfile committed; the Node version is pinned in
  `.nvmrc`/`engines`. Node 20.5 is installed locally, which is older than
  current Vite needs; the pin must be chosen to match.
- **Server:** the existing stdlib HTTP server keeps the JSON API and serves
  the assets. New endpoints: bounded attention summary, SSE event stream,
  auth callback. Current endpoints remain until the new UI no longer uses them.
- **Tests:** component tests (Vitest), Playwright end-to-end tests against
  fixture journals in both themes, and axe accessibility checks in CI. The
  Python console tests continue to cover the API.

## Delivery

Each phase leaves a working site. The current console stays available at
`/classic` until R3. Until then `/` keeps serving it by default; the new
site is served at `/` only with `ozagia.console --ui next`, so the hosted
deployment does not change until it opts in.

| Phase | Scope | Exit |
|---|---|---|
| R0: foundation | `web/` scaffold, build into package data, design tokens for both themes and the four attention levels, base components (row, chip, inspector, palette, alert, empty state), Playwright and axe harness on fixture journals, current UI moved to `/classic`. | Shell renders in both themes; build is reproducible; console tests pass. |
| R1: shell and navigation | Top bar, left rail, composer, palette, inspector, stable URLs, persisted place, System section. | Keyboard-only walkthrough reaches every view; 320–1,920 px without overflow; first meaningful paint under 1 s with the six live projects. |
| R2: attention | Condition derivation from journals, attention summary API, Needs-you inbox and badges, journaled acknowledgement (after Stream A contract review), per-principal snooze/replay log, grouping, in-tab browser notifications. | The spec's acceptance cases pass (clear-then-recur, snooze without resolving, reconnect without stale cues, no "seen" claims). A first-time user can say what needs them and why. |
| R3: goal and plan | Goal header, Overview and Plan lenses, reviewed write flows from the current console, provenance in the inspector. `/classic` retired. | Every operation the current console offers is available, with the same previews and journal results. |
| R4: identity and authority | Authentik OIDC, principal sessions, project access registry, default-deny roles, CSRF/CSP, audit, gate assurance levels (Automatic, Confirm, Re-authenticate; Physical with the `site` extra), gated policy changes, optional Web Push. | Role-denial tests on every route; each assurance level refuses a stale revision, digest or policy version and never downgrades; hosted writes enabled in `~/code/setup` only after review. |
| R5: Run lens | Agent bridge with principal checks, SSE worklog, start/message/cancel from the browser. | Same information and controls as the TUI Status/Worklog; spend and external effects still gated. |
| R6: Investigate | Research section, investigation-to-goal link operation, research views as lenses, contradictions as attention conditions. | Open an investigation without typing an ID; move from claim to source to evidence in the inspector. |
| R7: acceptance | Representative user sessions (Stream B usability acceptance), full accessibility review, hosted recovery rehearsal. | Recorded in `docs/results/`. |

R4 can be built in parallel with R1–R3, but hosted writes stay off until it
passes.

### R0 checkpoint (2026-12-10)

Implemented:

- **Front end.** `web/` scaffold: Svelte 5.60, Vite 6.4, TypeScript, with
  exact pins and a lockfile. `npm audit` reports 0 vulnerabilities after
  moving Vitest 3 to 4.1.12, because 3.x pulled a critical `tinypool`
  advisory. The build goes to `src/ozagia/console_web/` (60 KB JS and 11 KB
  CSS before gzip; 23 KB and 3 KB gzipped).
- **Design tokens.** Dark (default) and light themes in
  `web/src/lib/tokens.css`, with Act, Aware and Ambient levels.
  `tests/tokens.test.ts` checks 76 WCAG AA contrast pairs. Breaking the
  ambient text colour made it fail as expected.
- **Components.** Row, Chip (text plus shape), Alert (WAI-ARIA alert
  pattern, no focus steal), Inspector (non-modal, Escape returns focus),
  Palette (native modal dialog with combobox/listbox and fuzzy filter), and
  EmptyState. They are shown at `/system/components`.
- **Shell.** Top bar, rail, history router with stable URLs, Ctrl/⌘ K
  palette, skip link, focus moves to the page heading on navigation, theme
  select, and the token removed from the address bar after the cookie is set.
- **Server.** `ozagia.console --ui classic|next`:
  - `/classic` always serves the classic console.
  - App paths fall back to the site index; `/api` never does.
  - Built files are served by an allow-list of names and types, with
    symlinks out of the directory refused.
  - Hashed assets are cached as immutable.
  - The site CSP is `script-src 'self'; style-src 'self'`.
  - If the site is not built, the console answers 503 with build
    instructions.
- **Tests.**
  - `tests/test_console_web.py`: 21 tests.
  - Vitest: 84 tests.
  - Playwright with axe (WCAG 2.2 A/AA) in Firefox, 16 tests: both themes
    on three pages, keyboard flow, focus return, deep links, CSP and page
    errors, and no overflow at 320–1,920 px.
  - `npm run verify-build` checks that the committed build matches a fresh
    build.

Known limits:

- **Chromium** e2e is opt-in (`OZAGIA_E2E_CHROMIUM=1`). On this host its
  headless shell crashes in the GPU process even with `--disable-gpu`.
- **Node 20.5** is the local runtime. npm 9 crashes resolving Vitest 4's
  peers, so the lockfile was produced with npm 10.9 (`npx npm@10 ci` also
  works). Playwright runs from a CommonJS `e2e/` folder on this Node.
- **Home** is an honest placeholder that links to `/classic`. No journal data
  is shown until R1/R2.

### R1 checkpoint (2026-12-10)

Implemented:

- **Shell.** Top bar with the current project, left rail (Needs you,
  Projects with each registered project, Research, System), a menu sheet
  below 48rem, and the composer docked at the bottom. `/` outside a text
  field or in an empty composer, and Ctrl/⌘ K, open the command palette.
  The palette lists navigation, every project and every goal already loaded
  on this visit.
- **Pages with stable URLs:**
  - Projects (`/projects`).
  - Project (`/p/ID`): linked goals, with a decision needed first, then the
    most recently changed. Unlinked goals are collapsed under "Not linked to
    this project". Source details are in the inspector.
  - Goal (`/p/ID/g/ID`): header, state, work list, and provenance in the
    inspector.
  - System (`/system`): console access mode, classic views, components and
    the endpoint list.
  - Research (`/research`): a placeholder that points to the classic
    console.
  - URLs percent-encode IDs, including `.`, so page paths never look like
    static files.
- **Composer.** Enter opens a "Save as a goal" review: outcome, optional
  success criteria (validated as the API requires), project, and the exact
  change ("two records added to the outcomes journal of …; no repository
  files change and no agent starts"). Saving calls the existing
  `/api/intent/create` with one request identity per review, so a retry
  cannot create a second goal. The composer is hidden when the console
  refuses writes, and a read-only notice is shown instead.
- **Place.** Scroll position per URL survives navigation, back and refresh
  within the tab. The last project is remembered for the composer default.
- **Server.** `GET /api/site/summary` lists registered projects and whether
  each journal exists, by stat only and with no repository paths, plus
  whether this console accepts writes. App page paths accept encoded
  segments.
- **Tests.**
  - `tests/test_console_web.py`: 22 tests.
  - Vitest: 90 tests.
  - Playwright with axe in Firefox, 32 tests: eight pages in both themes;
    rail → project → goal → inspector; encoded deep links and refresh;
    palette search; composer review, validation and save into the
    disposable journal; skip link; scroll restore; menu sheet at 375 px;
    no overflow at 320–1,920 px; shell paint under one second.

Measured on the live six-project registry (Firefox, loopback, read-only):

- The shell and the project list painted in **148 ms**.
- The Ozagia project page took **5.4 s**, all spent in the existing full
  journal projection (`/api/projects?project_id=`).
- The live journal's checksum was unchanged after the session.

The project-page time is the main R2 server task: the Needs you inbox and
the project page both need a bounded projection rather than a full replay.

### R2 checkpoint (2026-12-10)

Implemented:

- **Fast reads.** The project projection replayed the whole journal once per
  goal: 62 validated scans for 56 goals, 22 s on the Ozagia journal. Read
  paths now share one validated snapshot, keyed by the journal's identity,
  size, mtime and last 4 KiB, with a 5 s lifetime. Writes still rescan under
  the lock. The projection now takes 0.12 s and its output is unchanged.
- **Conditions** (`src/ozagia/core/attention.py`), recomputed from journals
  on each request and limited to project-linked goals:
  - pending decisions (urgent);
  - failed current work;
  - blockers that need an operation (finalize, uncertain attempt, waiting
    work, failed outcome);
  - work made stale by a revision with no current replacement.

  Occurrence IDs come from the records that opened them, so a recurrence is
  a new occurrence. Unlinked goals waiting for a decision are counted, not
  listed.
- **Inbox** (`GET /api/attention`): ranked by the agreed order, then age;
  grouped per goal and kind with every member kept; the running attempts;
  and only those sources whose state makes the list incomplete.
- **Personal state.** Snooze, show-now and notification presentations
  (including replays linked to the original) go to a per-principal log under
  the owner state directory. No route or file records "seen". Remote and
  read-only consoles have no personal state.
- **Site.**
  - The Needs you page shows one primary action per item (Review) and an
    item menu (snooze 1 hour, until tomorrow 9:00, notify again).
  - Snoozed items are collapsed. The calm state is a single line, and the
    Running strip is shown below.
  - The rail badge and the tab title show the count.
  - New items that arrive while the page is open are announced politely.
  - Opt-in browser notifications are per device, only for urgent items that
    first appear while the page is open and have never been presented.
- **Tests.**
  - `tests/test_attention.py` (16) covers the spec's acceptance cases:
    clear-then-recur, snoozing without resolving, a group snooze leaving
    other members, expiry, presentations without a seen claim, and sources.
  - `tests/test_console_attention.py`: 8 tests.
  - `tests/test_outcomes_read_cache.py`: 5 tests.
  - Vitest: inbox cue rules.
  - Playwright: 35 tests.

On the live registry, the inbox for six projects takes 96 ms. It lists the
one failed work item on the Ozagia project plan.

Not done in R2:

- **Journaled acknowledgement.** "I own this" waits for the Stream A review
  of the journal event, as the plan requires. With a single local operator
  it has no one to inform; it becomes useful with named principals (R4).
- **Tracker drafts and research contradictions** are not derived yet. The
  inbox states this. Drafts live in the coordinator's session state, and
  contradictions arrive with R6.
- **Web Push** for closed tabs waits for R4, as planned.
- **The console rate limiter** allows 240 requests per 10 s per client
  address. Behind the hosted proxy, every user shares one address; R4 must
  key the limit by principal.

### R3 checkpoint (2026-12-10)

Implemented:

- **Goal page** at `/p/ID/g/ID` with Overview, Plan and History tabs, each
  with its own URL (`/plan`, `/history`). It reads one new bounded route,
  `GET /api/goal`.
  - Overview: the next step or a pending decision with a Decide action;
    "Since you were last here" (the return-to-work summary since this
    browser's last visit to the goal); criteria; evidence; gates and
    decisions; and tracker references. Tracker links follow the classic
    console's rules: only HTTPS GitHub issues or pull requests and Jira
    Cloud browse URLs become links.
  - Plan: current work with dependencies, its latest attempt, one primary
    action per item and a More menu. Work from earlier revisions is
    collapsed.
  - History: journal events, newest first, with older pages on request.
    Each record opens in the inspector.
- **Every workflow write the classic console offers**, each as a reviewed
  operation that shows exactly what will be recorded and in which journal:
  - goal: revise (listing the work that goes stale), link to the project,
    record evidence, request approval, record a decision;
  - work: add (with dependencies), start by hand, assign to a worker, start
    an assignment, cancel queued work, stop work, finish an attempt;
  - projects: add, edit, archive and restore in the owner registry.

  Each dialog uses one idempotency key while it is open, so a retry cannot
  record twice. A 409 conflict tells the person to review the current state.
  Evidence and decisions keep the console's terminal confirmation: the
  dialog says which phrase to type, and nothing is written until it matches.
- **Tests.**
  - `tests/test_console_goal.py`: 9 tests.
  - Playwright: 45 tests, including add → start → finish as failed (which
    raises the Needs you count), a revision that lists stale work, evidence
    refused without a terminal, linking an unlinked goal, history in the
    inspector, and add/archive/restore of a project. The fixture now uses a
    real disposable owner registry.

Changed exit: **`/classic` stays** for now. The workflow operations no longer
need it, but these operator views still live only there:

- Graph, Status, Worktree, Testing and Actions;
- Live Runs (R5);
- Research (R6).

It can be retired once those have a place under System. Two smaller gaps
also remain:

- The project page has no goal filter yet; the command palette's goal search
  covers that.
- The classic console's per-post tracker history table is shown only as a
  count and the time of the latest post.

### R4a checkpoint (2026-12-10): sign-in, roles and audit

R4 is split in two. R4a (this checkpoint) adds named sign-in and authority.
R4b adds the configurable gate assurance levels (Automatic, Confirm,
Re-authenticate, Physical, Terminal); Physical needs WebAuthn signature
checks and so the optional `site` extra.

Implemented:

- **Sign-in.** `ozagia.console --oidc-issuer … --oidc-client-id …
  --public-url …` adds OpenID Connect sign-in, standard library only
  (`src/ozagia/core/oidc.py`):
  - authorization code flow with PKCE S256 and a confidential client;
  - sign-in state that is single-use, bound to the browser and expires;
  - ID token claims checked as received over verified TLS (OIDC Core
    3.1.3.7, step 6);
  - no redirects followed when talking to the provider;
  - in-memory sessions with idle and absolute lifetimes, and a CSRF token
    per session.
- **Authority.** A principal is `(issuer, subject)`. The owner access
  registry (`src/ozagia/core/access.py`, `ozagia access
  list|grant|revoke|system`) holds per-project roles (viewer, contributor,
  approver, owner) and a `system` flag, with a change history.
  - Access is default-deny, and an unreadable registry denies everyone.
  - Every GET route checks the role it needs. Summaries, attention and
    project lists include only visible projects.
  - Every write checks its role: contributor for goals, work, evidence and
    approval requests; approver for decisions; system for the registry, the
    operator views and `/classic`.
- **Request safety.**
  - Writes need the session CSRF header and an `Origin` that exactly equals
    the public URL.
  - A signed-in console accepts writes only with `--allow-remote-writes`,
    whatever it is bound to.
  - Signed-in write attempts are appended to `<state>/access/audit.jsonl`.
  - Rate limits are per principal.
- **Site.**
  - A user menu with sign-out.
  - The composer offers only projects where the person can create goals.
  - Viewer-only goals show no change controls, and Decide needs the
    approver role.
  - Signed-in people with no grant get a "no access yet" page that shows
    the account ID to give an owner.
- **Security review.** An independent review of this code found four
  blocking problems, all fixed before commit:
  - the sign-in return path allowed header injection and open redirects;
  - sign-out failed where writes were off;
  - a loopback-bound signed-in console accepted writes without the flag;
  - the token request followed redirects with the client secret.

  It also raised hardening items, now done:
  - `__Host-` session and sign-in cookies on HTTPS;
  - endpoints pinned to the issuer host, and `azp` always checked;
  - non-ASCII credentials refused safely;
  - evidence and decisions refused when signed in;
  - each change journaled with the signed-in principal as its actor;
  - audit rotation under a lock, without refusals from principals with no
    grant.

  A second review confirmed the fixes and found no regressions in token or
  read-only mode.
- **Tests.**
  - `tests/test_console_oidc.py` (40) runs against a loopback fake provider.
    It covers redirects to sign-in, PKCE and client authentication,
    default-deny then grants, roles on writes, CSRF and origin, approver
    for decisions, single-use and browser-bound sign-in state, logout,
    return-path safety, per-principal limits, every ID-token claim check,
    re-authentication, refused HTTP issuers and redirects, and option
    combinations.
  - Playwright: 6 more tests in signed-in mode (`signin.spec.ts`, against
    `serve_oidc_fixture.py`), 51 in total.
  - Token mode and public read-only behave as before.

Not done in R4a:

- **Hosted deployment (done 2026-12-10, after R4a).** `ozagia.hrdwrbob.net`
  now serves the new site with Authentik sign-in (application
  `ozagia-console`, subject mode `hashed_user_id`). The client secret is a
  mounted file. The owner `access/` and `attention/` directories are writable
  mounts over the read-only checkout. Matt has owner on every registered
  project and system access. NPM forward-auth stays in front as an outer
  gate. `--allow-remote-writes` is still off, so the hosted site is read-only
  for everyone. The service files and notes are in
  `~/code/setup/services/ozagia/`. A headless sign-in with a principal that
  has no grant completed the code exchange and returned an empty summary.
- **Evidence and decisions** on a hosted console wait for R4b. The terminal
  confirmation cannot run there.
- **Anonymous sign-in exhaustion.** Up to 1,000 pending sign-ins are
  allowed, and anonymous clients behind the proxy share one rate limit, so a
  flood can delay others' sign-in by up to the 10-minute expiry. It cannot
  grant access.
- **Web Push.**

### R4b design (2026-12-10): gate assurance

The owner decided that the policy is stored twice: a journal holds the audit
trail and a file holds the reference copy.

**Storage.** Both live in the owner state directory beside the access
registry, because a hosted console mounts project repositories read-only:

- `<owner state>/access/gate_policy.jsonl` is the journal. It is append-only
  and hash-chained: each line has `seq`, `prev_hash`, `project_id`,
  `policy_version`, the full new `policy`, `changed_by`, the `assurance`
  level met, `at` and its own `hash`.
- `<owner state>/access/gate_policy.json` is the reference copy: the current
  policy per project with the `seq` and `hash` of the journal line that set
  it. It is written atomically after the journal line is appended.
- On read, the reference copy must match the journal tail for that project.
  If they disagree, or the chain is broken, signed-in decisions and evidence
  for every project are refused (`gate_policy_unavailable`) until
  `ozagia access policy repair` rebuilds the file from the journal. A
  project with no entry uses the defaults (`policy_version` `default.v0`).
- The outcomes journal schema does not change, so Stream A's contract is
  untouched. Each decision's level, assurance policy version and binding
  digest go to the access audit log, and the decision's actor stays
  `oidc:<sub>@<iss>`. Putting the assurance on the decision record itself is
  a Stream A follow-up.

**Policy v1.** Per project:

- `decision`: the level for gate decisions. The default is `confirm`.
- `evidence`: the level for recording evidence. The default is `confirm`.
- `gates`: per-gate overrides, which may only be stricter than `decision`.

Levels, weakest first: `automatic`, `confirm`, `reauthenticate`,
`physical`, `terminal`. The plan's per-effect-class defaults wait until
gates declare an effect class; today `gate.created` has none, so there is
nothing to classify on. That also needs Stream A.

**Phases.**

- **R4b-1:** the policy store, `ozagia access policy show|set|repair`, and
  the Confirm, Re-authenticate and Terminal levels for decisions and
  evidence on a signed-in console. Gated policy changes from the site.
  `automatic` and `physical` can be stored, but a gate at those levels is
  refused with `assurance_unavailable` and never downgraded.
- **R4b-2:** Physical. WebAuthn registration and per-decision assertions
  through the optional `site` extra (`cryptography`).
- **R4b-3:** Automatic. A policy evaluator decides pending gates whose stated
  conditions hold, attributed to the policy and its version, and raises an
  Aware-level attention entry.

**Fences.** The site shows a gate with its level, the
`assurance_policy_version` and a binding digest over project, intent, gate,
revision, action digest, target, expected base, decision and policy
version. A decision is refused if any of these changed since then. Retries
with the same idempotency key stay idempotent.

- **Confirm:** the request carries the binding digest the person saw.
- **Re-authenticate:** the site starts a fresh sign-in with `max_age=0` for
  one binding digest. The callback stores a single-use grant for that
  digest, valid for five minutes, and the decision consumes it.
- **Terminal:** refused on a signed-in console, as in R4a. A local token
  console keeps the typed phrase for every decision, whatever the policy
  says.

**Changing the policy** needs the owner role on the project. The change is
gated at the strictest level among the old and new values it touches, so
lowering `terminal` can only be done with the CLI at a TTY. The CLI asks for
a typed phrase and records `assurance: terminal`.

### R4b-1 checkpoint (2026-12-10)

Done in `862bcd5`, following the R4b design above:

- `src/ozagia/core/gate_policy.py` holds the policy journal and reference copy.
- `ozagia access policy show|set|repair` manages the policy from a terminal.
- A signed-in site records decisions and evidence at the Confirm and
  Re-authenticate levels, and owners can change the policy from the project
  page.
- Details: `docs/console.md` and `docs/results/2026-12-10_r4b1_task_report.md`.

An independent review (`docs/results/2026-12-10_r4b1_review.md`) found two
blocking problems, both fixed before commit:

- `repair` could roll the policy back from a journal that had lost its final
  lines.
- A resumed re-auth decision sent a stale rationale.

The hosted site runs this code. It is still read-only because
`--allow-remote-writes` is off.

Next:

- **R4b-2:** Physical (WebAuthn, `site` extra).
- **R4b-3:** Automatic. Switching a project to Automatic must then need more
  than Confirm.
- **Enable hosted writes:** add `--allow-remote-writes` in `~/code/setup`
  together with writable project journal mounts, once you agree.

### R4b-2 checkpoint (2026-12-11)

Done in `52e8d32`:

- The Physical level uses WebAuthn security keys (`src/ozagia/core/webauthn.py`,
  `src/ozagia/core/cbor.py`, the optional `site` extra with `cryptography`).
- Each approval signs a per-decision challenge.
- Security keys are managed on a page reached from the user menu, and the
  owner can remove lost keys at a terminal (`ozagia access keys`).

An independent review (`docs/results/2026-12-11_r4b2_review.md`) found two
blocking problems, both fixed before commit:

- Enrolling a key needed only a fresh sign-in. Once an account has a key, one
  of its keys must now approve adding or removing another.
- The key registry could outgrow its own size limit.

Hosted writes were enabled on 2026-12-11. The hosted image has `cryptography`,
and Physical is available there.

Not verified: a real authenticator, and the Chromium end-to-end test, which
crashes on this host.

Next: R4b-3 (Automatic, with a stricter level for switching to it), then
R5.

### R4b-3 checkpoint (2026-12-11)

Done in this checkpoint's commit: the Automatic level.

- **Evaluator.** `src/ozagia/core/auto_gates.py` approves pending gates whose
  fixed `automatic-v1` conditions hold, and never rejects. The decision is
  attributed to `policy:<project>@<version>`.
- **Where it runs.**
  - From a terminal with `ozagia access policy decide [--dry-run]`.
  - Optionally on a console timer, `--auto-decide-interval`. It is off by
    default, and off on the hosted site.
- **Switching a level to Automatic** needs at least Re-authenticate.
- **Inbox.** Automatic approvals appear as quiet aware entries outside the
  Needs you count.

An independent review (`docs/results/2026-12-11_r4b3_review.md`) found two
blocking problems, both fixed before commit:

- A person's rejection could be overwritten. A precondition now runs under
  the journal lock.
- A contributor could get approval with borrowed validation. Three fixes:
  - the site refuses validator-source evidence;
  - `automatic-v1` needs an applied effect matching the gate;
  - per-gate overrides cover every gate for the same action.

The outcomes store gained only an opt-in `precondition` on
`record_decision`/`decide_gate`; the journal schema is unchanged.

R4 is complete. Next: R5, the Run lens (agent bridge, live output over
Server-Sent Events).

### R5 checkpoint (2026-12-11): Run lens

Done in `55ac573`:

- **Bridge.** `src/ozagia/core/agent_bridge.py` links the console to the
  owner's agent service, behind `--agent-service`. It checks the protocol, the
  workspace root and the project, and never starts the service.
- **Run pages.** The Runs and Run pages show the same information as the TUI's
  Status and Worklog, and get live output over Server-Sent Events.
- **Ownership.** The bridge records who started each run. Runs started in the
  TUI are visible only to owners and system access.

Run authority is configurable per project (owner direction: "easy things
automatic, hard things easy, amazing things possible"):

- **Fields.** The gate policy holds `runs.start`, `approval`, `level` and
  `quota_required`. They combine freely, and loosening them needs a fresh
  sign-in.
- **Default `single-user`.** The owner starts runs with one Confirm step.
- **`team`.** Contributors request runs. Approvers and owners start directly,
  and an approver other than the requester approves each request.
- **`open`.** Contributors start runs directly.
- **Adding a second person.** `ozagia access grant` offers to switch the
  project to `team`, or takes `--runs-preset`. On the site, owners get a
  **Switch runs to team** button.

Three independent reviews passed with fixes before commit:

- an approved request could continue anyone's run;
- an ambiguous timeout lost a run's owner;
- the request store could be exhausted;
- run-page follow-ups failed when signed in;
- the site claimed approval gates applied to runs, which was false.

The site now states plainly what a run can do: it has the owner's terminal
authority, minus the interactive confirmations.

The hosted site has `--agent-service` with a read-only mount of the service
directory. Runs stay at the single-user default.

Follow-ups (done in `7386918`, report in
[`docs/results/2026-12-11_followups_task_report.md`](../results/2026-12-11_followups_task_report.md)):

- **Done.** Attention entries for runs. The creator of a site-started run gets
  an action entry when it failed or was interrupted (not by their own cancel),
  and an aware entry when it finished. Approved and rejected outcomes of their
  run requests are aware entries, once each. Not done: runs the terminal
  started (owner sessions). Listing them needs a read of every record file on
  each poll, so they stay out of the inbox and the docs say so.
- **Done.** Journal attribution for site-started runs. Every journal write the
  workflow makes through its workspace store carries the requester's name for
  that turn. Not attributed: terminal turns, older services, and the approver
  of a request (the approver is on the turn, not in the journal).
- **Done.** Protocol 1 additions: the `list` op, `turn_id` on submit (replies
  and turns record it), and `requested_by` on submit. The bridge uses them only
  when `status` reports them, and keeps the 50-message replay check for turns
  without IDs.
- **Done.** One shared live poll per session, with each stream's access
  re-checked and capped as before, and the poll stopped with the last stream.
- **Done.** Telling a contributor when someone else continues their run. The
  contributor gets an aware entry, "<label> continued your run", and the run
  page marks that turn "Sent by <name>, not you". Not done: continuations sent
  from the terminal, which never reach the bridge.

R6 leftovers (from `docs/results/2026-12-11_r6_task_report.md`):

- **Done.** The Investigation header reads one investigation
  (`GET /api/research/investigation`), not the project listing.
- **Done.** Attention replays a goal's investigation links once per journal
  change (keyed by the journal's stat), not on every poll.
- **Done.** Two racing link requests: the second reports `changed: false,
  duplicate: true`. A two-thread test covers it.

### R6 checkpoint (2026-12-11): Investigate

Done in `0e4a7a4`:

- **Research section.** Investigations are grouped by project and searchable.
  Each has a page at `/r/<project>/<investigation>/<view>` with the six
  read-only research views. Their "truth not assessed" framing is kept.
- **Investigate lens on goals.** Linking and unlinking are journaled as
  `investigation.linked` / `investigation.unlinked` events through
  `append_event`. They are revision-fenced and need the contributor role.
  The outcomes schema is unchanged.
- **Inspector.** It follows claim → source → evidence.
- **Attention.** Open contradictions in linked investigations appear in the
  inbox at the research rank.

All site reads go through one bounded loader (`research_index.load`), which:

- refuses symlinks at every path component;
- caps reads at 16 MiB;
- caches parsed graphs by stat.

Each project uses only its own research folder.

The review blocked on four issues, all fixed before commit:

- cross-project aliasing under an absolute `OZAGIA_STATE_DIR`;
- view routes that bypassed the loader;
- one malformed file breaking shared pages;
- unlinking a missing investigation.

Not done in R6: a signed-in browser test of the research pages (only token
mode is covered end to end), and creating investigations from the site.

Next: R7 acceptance. It has three parts:

- an accessibility audit of every page in both themes;
- a recovery rehearsal of the hosted owner state;
- user sessions with the owner, using a written script.

### R7 checkpoint (2026-12-11): acceptance

- **Accessibility (`bfddd54`).** `docs/results/2026-12-11_r7_accessibility.md`
  covers every route in both themes, both modes, narrow widths and 320 px.
  Keyboard, focus, contrast, reduced-motion and forced-colors checks run in
  `web/e2e/a11y*.spec.ts`. The violations found were fixed; each fix and the
  test that guards it is in the report.

  A human screen-reader pass is still to do; the report has a checklist for
  it.
- **Hosted recovery rehearsal.** `docs/results/2026-12-11_r7_recovery_rehearsal.md`
  records the rehearsal:
  - the owner state had no backup, because no snapshot covers
    `applications/data/*`;
  - a daily backup to `/bulk/backup/ozagia/` now runs from a systemd timer;
  - a restore was rehearsed;
  - failure drills were run.

  The owner handles host-wide snapshots.
- **Start without the identity provider (`2a7a141`).** The console starts
  while Authentik is unreachable and retries discovery in the background.
  A configuration error still stops it.
- **User sessions.** The script is
  `docs/results/2026-12-11_r7_user_sessions_script.md`. The sessions run
  later, with the owner.

After the sessions: move the classic operator views under System, then
retire `/classic`. The R5 and R6 follow-ups are listed in their
checkpoints.

## Status (2026-12-12, main at `05f8522`)

R0–R7 are built, reviewed and live on `ozagia.hrdwrbob.net`. The hosted site
has:

- sign-in through Authentik;
- signed-in writes, governed by roles and gate assurance (Confirm,
  Re-authenticate, Physical with WebAuthn, Automatic, Terminal);
- runs through the agent service, in single-user mode by default;
- the research lens;
- daily owner-state backups.

The agent service runs bundle `0.1.5.dev0-console-followups.7386918`.
`~/.ozagia/current` still points at the older bundle.

Since R7:

- **Follow-ups** (`7386918`): all done except the two items noted above.
- **Instruction maps on goals** (`98a7629`, I2 in
  [the instruction-IR plan](2026-12-11_instruction_ir.md)):
  - a goal panel shows the confirmed map and its digest;
  - gate and run approvals bind to that digest;
  - runs for such goals receive a requirements list.

  Carrying a map forward on revision, site runs using a goal's map, and checks
  before dispatch are in progress (I3).

Open:

1. **User sessions with the owner.** The script is ready
   (`docs/results/2026-12-11_r7_user_sessions_script.md`). The owner will run
   them later.
2. **A human screen-reader pass**, using the checklist in the R7
   accessibility report.
3. **System section.** The native System page starts with workspace health,
   puts diagnostics behind a disclosure, and groups worktree checks and test
   selection under **Review a change**. The packaged site is now the only UI;
   `/classic` redirects to System. The operator workflows are mapped below.
4. **Runs started in the terminal** are not in the inbox, and the bridge
   cannot see continuations sent from the terminal (see follow-ups).

The repository shape and expected MCP surface failures noted at `05f8522`
were addressed on main (`8625d60`, `c15dba1`).

## Open questions

None blocking R0. One needs an answer before R2: Stream A review of the
journaled acknowledgement event.

**Authenticator types (decided 2026-12-10):** Ozagia does not restrict the
kind of authenticator. Any registered WebAuthn credential that performs user
verification can satisfy the Physical level, whether it is a roaming hardware
key or a platform authenticator. Ozagia makes the level available; which
devices a person registers is their choice.

## Finish R7 with representative decisions

Use the existing R7 script to observe whether a participant can identify a blocked
goal, inspect supporting evidence, correct the scope and recover a draft without
coaching. Record success, time, misleading labels and keyboard or
assistive-technology barriers per task.

Retain the December 11 restore and failure drills as separate evidence.
[The December 14 browser recovery rehearsal](../results/2026-12-14_r7_browser_recovery.md)
covers a stale goal revision and a lost response to a committed revision. Reconnect
during a journaled acknowledgement still depends on the Stream A event review
and implementation. Representative hosted acceptance remains open.

### Operator workflows for classic retirement

| Operator question | Where it belongs | Remaining work |
|---|---|---|
| Is the workspace healthy? | System → Workspace health | Findings first; graph, resource, and created-file reports are available under health checks. |
| What changed, and what should I test? | System → Review a change | Worktree findings and test selection are available. Verify parity for comparison metadata and selection limits. |
| Which code and relationships explain this change? | System → Explore code relationships | Filter nodes by label, key or type, follow incoming and outgoing relationships, and narrow the aperture around a node. Verify behavior with representative graph snapshots. |
| What is running, and what is waiting? | Runs → Project runner activity | Project selection, current phases, blockers and attempt history are available alongside agent sessions. The view distinguishes journal records from process observations. Verify hosted access and representative run data. |
| What would this maintenance action do? | System → Workspace health → Preview workspace maintenance | Choose a component and see the expected effect, observed state, preconditions, and risks. The interface is preview-only. |

For individual coordinator sessions, **Run → Activity graph** follows the
live worker feed in the browser. In the terminal, `/activity` opens the same
kind of view as a tree of the coordinator, workers, and reported edits. Use
Ctrl+T to cycle worklog tabs, Page Up/Down to scroll, and Ctrl+W to inspect
worker sessions. Active lanes carry a quiet signal, with a brighter packet
when a worker reports new calls or edits. Signals stop on cancellation and
become static with `OZAGIA_REDUCED_MOTION=1`. Motion does not represent tool
throughput, and a reported edit does not establish that the outcome was verified.
