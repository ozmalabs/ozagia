# Local project console

For conversation-first work, run `ozagia agent` in a terminal. It opens a
full-screen workspace with the goal at the top, a **Status** pane, a tabbed
**Worklog**, and a composer at the bottom. There is no startup prompt to dismiss.
**Ctrl+P** opens commands, **Ctrl+J** adds a line to your message,
**Enter** sends, **Page Up/Down** scrolls, **Esc** stops an agent turn, and
**Ctrl+Q** quits. Ask a question in the current
workspace, then use `/scope` to see the workspace, graph readiness, and any
recorded goal evidence. `/save` previews a standalone goal. `/projects` and
`/link PROJECT` let you organize that same goal under a project that shares its
journal. `/work` lists active goals; `/open GOAL` reopens one and reuses its
OpenCode conversation when a session was recorded. `/reference PROJECT`
attaches a tracker item ID, URL, and optional observed revision to a linked
goal. These references are local records and do not require credentials.

The full-screen workspace needs a UTF-8 terminal with at least **34×13**
cells; start at **80×24** for more space. `NO_COLOR=1` uses monochrome, and
`OZAGIA_REDUCED_MOTION=1` suppresses the animated spinner without hiding the
activity state. Mouse input is optional. A dumb terminal or redirected I/O
uses the line-oriented interface. Right-to-left text shaping depends on the
terminal; Ozagia does not implement its own bidirectional rendering.

Both terminal interfaces submit requests to the same local agent workflow:
goal lookup, project planning, admission, worker execution, and outcomes
journaling do not depend on the display mode. The full-screen client renders
live events and offers reviewed continuations interactively. The line client
prints reports and does not start proposed continuations automatically. The
line client runs it in-process. The optional [agent service](agent_service.md)
runs the same workflow independently. The full-screen client connects to it
when present and supports detaching without stopping the turn.

The conversation shows the coordinator's plan and concise report. OpenCode
tool output and full worker replies stay in worker sessions.
Use `/status` to see work, pending decisions, evidence and any recorded outcome
for the current revision of a saved goal. A backend turn ending does not
establish that the goal was achieved.

Enter a request directly (or use `/coordinate REQUEST`). The coordinator shows
its plan and starts eligible work automatically. Explicit local terminal icon,
logo, or branding edits and `/implement TASK` can go straight to one editing
worker. Use `/coordinate REQUEST` to ask for a planning turn first. Attempts
are recorded in the outcome journal. Required gates and active hard quota
windows apply to dispatch. The terminal can reserve `worker-steps` when a window
uses that unit; it defers under a cap it cannot enforce. A plan above its recorded
steps forecast or remaining allowance goes to a separate tool-free reviewer.
The reviewer may recommend a cheaper plan or approve the work within the existing cap.
The coordinator journals the review and rechecks admission before dispatch.
Type `estimate` with a saved goal open
to view its comparable-run forecast without a model call when sufficient
evidence exists. Other estimates are labeled heuristic. Investigations use
read-only workers; implementation uses one local editing worker, or a dependency
graph (DAG) of editing tasks for a large or multi-stage request. The planner
includes prerequisite ids, parallel branches and join dependencies in the full
plan, and asks for confirmation before any work starts. Reply yes to run every
task in dependency order; a failed or unreviewed task stops the graph and
reports the remaining tasks as not started.

Set `OZAGIA_WORKER_CONTEXT_LIMIT` to the selected model's usable context in
tokens (at least 8192) to enable context handovers for local investigation and
implementation workers. Set it in the agent service's environment when using
that service. Ozagia counts cached and uncached tokens, reserves at least a
fifth of the window, and stops at a completed tool step when it reaches that
reserve. A tools-off turn records progress, decisions, failed approaches, and
pending verification. The successor re-forks the planning checkpoint when it
fits, or starts fresh with the handover. The same attempt and remaining step
budget apply; an unpinnable or changed checkout pauses the transfer. The journal
links the outgoing and successor sessions. Worker claims are not verification.
See the [context continuity plan](plans/2026-12-11_context_continuity.md) for
the routing defaults, evidence, and remaining qualification work.

The upper **Status** pane shows the coordinator's current activity and the active
request's tool-call and successful edit-operation counts. **Ctrl+O** folds or
unfolds the plan; use **↑/↓** to read longer plans. The lower **Worklog** has
**Project** and **Agents** tabs (**Ctrl+T**). Project shows the welcome prompt
when empty, the interpreted goal (**None set** before one is saved), and
outcome reports. Agents shows each worker's current or last activity, counts,
and recent edit reports. An edit count is not verification of the outcome.
In mouse-capable terminals, click the plan to fold it, click a tab to switch,
click an agent to open its transcript, or use the wheel to scroll a pane.
**Ctrl+W** opens full worker transcripts; **Tab**
opens saved coordinator sessions. Enter resumes a saved session or observes
one open in another local terminal; **N** starts a new coordinator with the
same worker references. Worker processes currently belong to their launching
terminal. A reviewed follow-up can continue after ten seconds in a clean
Git checkout. Enter starts it immediately; Esc, typing, paste, or opening
another view cancels the timer.

`/projects-view` browses registered projects, goals, and tasks. On a task,
Enter shows dependencies, **R** prepares a read-only investigation in the
current workspace, **P** cycles personal priority, and **S** previews recording
a manual start. Personal priority is local UI metadata; it does not affect
worker scheduling. A manual start records an attempt without launching a worker.
At 96 columns or wider, the right-hand **Projects** pane lists the projects
registered for this workspace and marks those linked to the current goal.
Click the pane to browse them. Narrower terminals show project names in the
header instead.
Ask in plain language to build a project plan to create native milestones and
queued tasks, not a Markdown file. Ozagia uses the goal's project link or the
only registered project matching the workspace and journal. The planning
agent reads the repository; it does not edit source or start the planned tasks.
On an imported roadmap goal, ask **`Review R1`** (or use another roadmap item
ID). Add `: ...` to supply a question or observations. The review agent sees
the pinned item and supplied context with its tools disabled. The report is
recorded against the work item as an unverified observation; it does not
change delivery status or serve as release evidence.
Use `Review R2 using docs/openapi-controller.json, .github/workflows/controller-openapi.yml`
to include up to three explicitly selected text files. Ozagia reads bounded,
line-numbered excerpts from the plan's pinned commit, not the working tree,
and records the source paths and digests without storing the excerpts again.
Only name files you intend to share with the configured model. `/status`
shows source paths and identifies partial excerpts. Select specific lines with
`scripts/gen-controller-openapi.py#L91-L130` (up to 45 lines per selection).
Use `/refresh ITEM` with a mapping ID from `/scope` to fetch a GitHub or Jira
item's title, state, and observed revision. GitHub reads an issue or pull request
on github.com (optionally set `OZAGIA_GITHUB_TOKEN` for private repositories).
For Jira Cloud, set `OZAGIA_JIRA_ORIGIN` to the issue site's HTTPS origin and
set `OZAGIA_JIRA_EMAIL` and `OZAGIA_JIRA_TOKEN` for authenticated reads. A failed
refresh retains the last successful observation and marks it stale.
`/draft ITEM` previews the exact destination and text, then keeps the update
locally if confirmed. It records the observed revision with the draft and does
not publish it. `/drafts` lists the open goal's drafts. `/review-draft ID`
shows the text, cited evidence, and changes since drafting. After posting
manually in GitHub or Jira, use `/record-post ID` to journal the comment
permalink as an operator report. `/verify-post ID` can then read the reported
comment and record whether it matches the saved draft. Comments using Jira
formatting that Ozagia cannot compare remain unverified.

`python -m ozagia.console` serves a local project workspace over registered
repositories and their canonical outcomes journals. It can create and link
project intents, revise linked intents with immutable revision history,
request required approval gates, append reviewed work, record
operator-confirmed evidence, queue worker-assigned attempts, start and finish
attempts, cancel queued work, and stop active work through the outcomes store.
Other views are read-only: the console does not edit repository files, run tests, apply host actions, build
the graph, call a model or make network requests.

```sh
PYTHONPATH=src python -m ozagia.console --root . --port 0 --open
```

### Watch an unattended run

Open **Live Runs**, then select the runner's project. The tab refreshes every
five seconds while visible. It shows the controller lock observation, approved
slot limits, blocked dependencies, attempt generations, inference/preparation,
the verifier queue, and verification results and timings. A verifier pass
awaiting reconciliation is not shown as verified delivery. A held lock is an
observation, not a controller health check. This is a read-only progress view,
not a live terminal or a worker transcript, and it requires a console token.
The **Outcomes activity** section shows ordinary journaled attempts, including
research. Active entries are shown first. These are recorded states: they do
not establish worker liveness or independent verification. Dedicated runner
slots and verifier phases remain separate.
In a hosted read-only console, an explicitly trusted SSO proxy can grant
Live Runs access instead of a console token. The console checks the direct
proxy peer and expected hostname, not forwarded identity headers. The proxy
must authenticate that hostname and must not forward another, unprotected
route to the console with the same Host header.

The project must point to the runner's actual outcomes journal. To watch an
isolated pilot without changing your project registry, give the console its
checkout and the directory containing its `journal.jsonl`:

```sh
python -m ozagia.console --root . --port 0 --open \
  --project 'bigville|Bigville pilot|/path/to/base|/path/to/state/outcomes'
```

Older approvals may not record slot limits; their journaled attempts and
verifier receipts still appear. Refreshing the browser never starts, retries,
or settles work.

For the Ozma workspace, register the primary checkouts in the owner-local
registry, then start the console normally. Run these from the Ozagia checkout:

```sh
PYTHONPATH=src python -m ozagia project add ozagia --name Ozagia --repository .
PYTHONPATH=src python -m ozagia project add ozma --name Ozma --repository ../../ozma
PYTHONPATH=src python -m ozagia project add ozma-ai --name 'Ozma AI' --repository ../ozma-ai
PYTHONPATH=src python -m ozagia project add ozmaconnect --name OzmaConnect --repository ../ozmaconnect
PYTHONPATH=src python -m ozagia project add ozma-widgets --name 'Ozma Widgets' --repository ../ozma-widgets
PYTHONPATH=src python -m ozagia project add ozma-website --name 'Ozma Website' --repository ../website
PYTHONPATH=src python -m ozagia.console --root . --port 0 --open
```

If these projects are already registered, inspect them with
`PYTHONPATH=src python -m ozagia project list` instead of adding them again.
The console opens on Projects. A missing outcomes journal is shown as an
unknown/empty source; it does not mean that the repository has no existing
work. To begin tracking reviewed work, open **Add a goal** in that
project card, enter its requested outcome and success criteria, review the
preview, and submit it. Submission creates an intent and a project link in
that repository's canonical outcomes journal. It does not import or infer
existing tasks. Add planned work under the resulting linked intent after
reviewing its current revision. Expand an intent and choose **Load recent
journal events** to inspect up to 50 canonical records on demand; increase the
query limit to 100 through the read-only API when more context is needed. The
viewer reports the total event count and whether older records were omitted.

For a larger registry, use **Go to project** above the project cards to jump
to a registered project's overview. Opening a project focuses its card and
hides the other cards until you choose **Show all projects**. Linked goals can
show **Tracker references** on demand. Manually attached references are marked
**Not verified**; the console does not contact the tracker.
Each reference also shows recent operator-reported posts and comment checks
recorded for that project. Close and reopen the section to refresh from the
journal. Use **Load recent journal events** for older records.

The [tracker UI acceptance walkthrough](plans/2026-12-06_tracker_ui_acceptance.md#human-acceptance-walkthrough-and-remaining-checkpoints)
covers draft review, changed tracker state, and keyboard navigation with
disposable data.

The workspace begins with portfolio counts for journal availability,
project-linked intents, active current-revision work (queued, running or
waiting), pending decisions, blockers and verified/pending evidence
references. It lists active work across projects with each project's journal
cursor and dependency readiness, plus linked blockers, pending decisions and
pending evidence claims needing review. Standalone intents are excluded from
these project counts, and each project's journal cursor remains local to that
source. Counts come from bounded snapshots: the overview also flags sources
with incomplete or uncertain coverage and the cards show omitted-row, scan,
sequence-gap, event-truncation, bounded-work, stale-snapshot and torn-journal
details. The project cards below retain the underlying per-project details
and warnings. A project's recent-activity table includes only project-linked
intents. Standalone intents from that journal remain accessible in a collapsed
“Standalone work (not linked to this project)” section and do not count as that
project's backlog or activity until an operator reviews and links them.

The registry lives under the owner's configured Ozagia state directory at
`projects/registry.json`. It stores project metadata only; project work remains
in each repository's outcomes journal. Use repeatable `--project` arguments
as a process-local override when needed. Each value is `ID|NAME|ROOT` with an optional
`|STATE_DIR`; relative roots are relative to the current working directory,
and relative state directories are relative to that repository:

```sh
PYTHONPATH=src python -m ozagia.console --root . --port 0 --open \
  --project 'ozagia|Ozagia|.' \
  --project 'ozma|Ozma|../../ozma' \
  --project 'ozma-ai|Ozma AI|../ozma-ai' \
  --project 'ozmaconnect|OzmaConnect|../ozmaconnect' \
  --project 'ozma-widgets|Ozma Widgets|../ozma-widgets' \
  --project 'ozma-website|Ozma Website|../website'
```

The project ID must match the ID used by canonical outcomes project links.
If a registry exists, the console uses its active registrations, including an
empty set; if no registry exists, `--root` is shown as project `local` for a
first-run view. The console supports local project registration, metadata
updates, archive and restore; `--project` overrides disable registry controls.
`OZAGIA_STATE_DIR` applies to the console owner repository. A registered owner
with no explicit state path uses that configured directory; any other
registered repository without an explicit `state_dir` uses its own
`<repository>/.ozagia/outcomes` directory. Explicit registry or `--project`
state paths (the outcomes directory) remain authoritative. This keeps each
project's outcomes journal separate even when the console owner uses an
external state directory.
The CLI supports `project list|history|add|update|archive|restore|export|import|backup`;
metadata changes have a bounded local audit history. Exports omit workflow
history. Import prints a validation preview and writes only with `--apply`.
Imported repository paths must exist on the receiving host, so review and edit
paths in the JSON before applying a cross-machine import. Membership,
organization login, and multi-user authorization are not implemented. For a
future authenticated deployment, Authentik OIDC is the preferred option,
initially for one user; no external identity is required for the local single-user
pilot. The optional project-scoped RBAC design is in the [B0 interface map](results/website_project_management_b0_interface_map_2026-12-04.md).
The Authentik client and server-side enforcement are needed only for a named-user,
remote or multi-user deployment.
For a legacy Dev Manager transition, use the
[`project cutover worksheet`](plans/2026-12-04_dev_manager_cutover_runbook.md)
to map project identity and current work to Ozagia intents; the registry import
does not ingest legacy task or review history.
Before treating the registered repositories as baselined, use the
[`six-project owner review worksheet`](results/ozma_project_owner_baseline_review_2026-12-05.md)
to record each owner's confirmed boundary, representative current state and
source references. Missing journals and candidate rows remain unknown until
their source scope has been reviewed.

The command prints a URL of the form:

```text
http://127.0.0.1:<port>/?token=<random-url-safe-token>
```

Ctrl-C stops the server. With `--open`, the default browser is asked to open
that exact URL. `--port 0` chooses an ephemeral port.

## Backup and recovery for local use

The CLI can create an on-demand, hash-indexed snapshot:

```sh
ozagia project backup --root OWNER_REPOSITORY --output /secure/backups/ozagia-2026-12-05
```

The destination must be new and must not be a symlink. Its parent directory
must already exist, and it must be outside every registered repository and
outcomes state directory.
The command does not create destination parent directories. The snapshot
contains the owner registry, optional `dev_manager_cutover/` review
artifacts, and each registered project's
`outcomes/` directory, including archived projects when their stores exist.
`MANIFEST.json` records project paths, registry revision, journal cursors and
SHA-256 hashes for every copied file. Missing outcomes stores are recorded as
absent and are not created. The copy is taken under the registry and outcomes
locks and files are stored with owner-only permissions.

Before recovery, verify a snapshot with:

```sh
ozagia project backup --verify /secure/backups/ozagia-2026-12-05 --json
```

Verification fails if a file is missing, changed, unindexed, unsafe or has
non-private file/directory permissions. It also checks the manifest project
mappings against the stored registry and journal cursors against the stored
journals. Keep writers stopped while restoring.
Preserve the current owner and project state trees first, then copy
`owner/projects/registry.json` to the owner's
`.ozagia/projects/registry.json`, `owner/dev_manager_cutover/` to the owner's
`.ozagia/dev_manager_cutover/` when present, and each
`projects/PROJECT_ID/outcomes/` directory to the registered project's
`OutcomeStore(root, state_dir=...).directory`. The manifest lists the resolved
state directory for each project. Review an absent store entry before
restoring; it means the snapshot had no outcomes directory for that project.
Run the recovery preview below for every restored outcomes store and confirm
the registry, cursor and expected records before resuming writers.

This is a local snapshot tool, not a scheduler, restore command or general
disaster-recovery guarantee. Keep the destination on protected storage and
copy it off-host separately when needed. The backup command holds the registry
and all existing outcomes locks while copying those stores. It does not
coordinate writers of the optional `dev_manager_cutover/` review-artifact
tree; avoid changing those files during backup or recovery. A manual filesystem
copy should be taken only after stopping writers. The registry export is useful
for review and migration, but it is metadata-only and is not a backup of
workflow state.

For recovery, stop writers, preserve the damaged state as a separate copy,
restore the chosen backup into the same owner and project state paths, then
validate each journal with `OutcomeStore(...).recover()`. Recovery truncates
only a torn final record; it rejects interior corruption and hash-chain
damage. Review `truncated_bytes` before accepting a recovered copy. Confirm
that the project registry loads, the project workspace shows expected journal
cursors and records, and a fresh backup can be read before resuming normal
work. A disposable-data rehearsal restored the owner registry and a separate
project outcomes directory together, then confirmed the active project, clean
journal cursor and linked work through the project workspace. The rehearsal
record is in [`docs/results/website_project_management_backup_restore_rehearsal_2026-12-04.md`](results/website_project_management_backup_restore_rehearsal_2026-12-04.md).
A separate automated disposable restore test also recovers the generated
snapshot layout's nested cutover review artifact, owner registry and external
project journal.
It did not test host loss, cross-filesystem restore, permissions under another
account or concurrent writers, so it is not a general disaster-recovery
guarantee.

For each restored project store, inspect first with
`ozagia outcomes recover --root PROJECT_ROOT [--state-dir STATE_DIR]`. This is
a read-only preview. After preserving the damaged copy and reviewing the
reported state, apply canonical torn-tail recovery with the same command plus
`--apply`. Re-run without `--apply` and confirm the tail is clean.

## Options

```text
python -m ozagia.console [--root ROOT] [--host 127.0.0.1] [--port 0]
                         [--token TOKEN] [--open] [--allow-remote]
                         [--public-read-only] [--ui next]
                         [--project ID|NAME|ROOT[|STATE_DIR]]...
                         [--auto-decide-interval SECONDS]
                         [--agent-service PATH]
```

| Option | Meaning |
| --- | --- |
| `--root` | Repository root (default: the current git checkout). It must exist. |
| `--host` | Bind address (default `127.0.0.1`). Loopback is enforced unless overridden. |
| `--port` | Bind port (default `0`, an ephemeral port). |
| `--token` | Explicit token. The default is `secrets.token_urlsafe(32)`. |
| `--open` | Open the token URL in the default browser. |
| `--agent-service` | Socket of the owner's agent service. Off by default. The Run lens uses it on request and never starts it. Refused with `--public-read-only`. See [Run lens](#run-lens-agent-service). |
| `--allow-remote` | Allow a non-loopback bind. It requires an explicit `--token`. |
| `--ui` | `next` is accepted for compatibility with existing deployments. The packaged site is the only UI, and `/classic` redirects to `/system`. If the bundle is unavailable the console answers 503 with build instructions. |
| `--public-read-only` | With `--allow-remote`, allow unauthenticated GET/HEAD reads. All remote POST operations remain forbidden; cannot be combined with `--token`. |
| `--project` | Override the registry with one project for this process; repeat to show several repositories. An optional state directory overrides the repository's default outcomes location. |
| `--auto-decide-interval` | Off by default. Every SECONDS (at least 15), approve the pending gates whose project policy is automatic and whose `automatic-v1` conditions hold. It needs a console that accepts writes: a local token console, or `--oidc-issuer` with `--allow-remote-writes`. It is refused on a `--public-read-only` console. See [Automatic](#automatic). |

Project registry commands:

```text
ozagia project list [--root OWNER_ROOT] [--include-archived]
ozagia project history [--root OWNER_ROOT] [--limit 50]
ozagia project add ID --name NAME --repository PATH [--state-dir PATH]
ozagia project update ID [--name NAME] [--repository PATH] [--state-dir PATH]
                          [--default-state-dir]
ozagia project archive ID
ozagia project restore ID
ozagia project export [--root OWNER_ROOT] > projects.json
ozagia project import --input projects.json [--apply] [--root OWNER_ROOT]
ozagia project backup --root OWNER_ROOT --output NEW_DIRECTORY [--json]
ozagia project backup --verify BACKUP_DIRECTORY [--json]
```

When changing a project's repository path, specify `--state-dir` to keep its
existing outcomes store (or select another explicit store), or pass
`--default-state-dir` to intentionally switch to the new repository's default
store. The console's **Use repository default state directory** checkbox is
the equivalent explicit choice. This prevents a path edit from silently
making an existing journal appear to vanish behind a new empty default.

`GET` and `HEAD` are read-only. The current-revision detail route is
`/api/intent/revision-detail?project_id=ID&intent_id=ID`; the project-scoped
journal history route is
`/api/project/intent-events?project_id=ID&intent_id=ID&limit=50` (maximum 100).
The `POST` routes
are `/api/intent/create`, `/api/intent/revise`,
`/api/approval/request`, `/api/decision/record`, `/api/evidence/record`, `/api/work/add`,
`/api/work/queue-attempt`, `/api/work/start`, `/api/work/finish`,
`/api/work/cancel`, `/api/work/interrupt`, `/api/project-link` and `/api/project-registry`; all require the token or cookie, a same-origin
`Origin`, and a loopback listener. Intent creation appends a canonical
`intent.submitted` record followed by a project link; both operations use
separate stable idempotency keys, so an interrupted link can be retried or
completed from the standalone-intents list. The work operation appends one work item through
`OutcomeStore.add_work` with the exact current intent revision, active project
link and idempotency key. A standalone intent can be linked to a registered
project through `OutcomeStore.link_project`; retries are idempotent. Stale
work revisions and invalid project links fail closed. Queued work can be
cancelled after review with a reason and exact work revision; the store checks
expected state and revision atomically. A worker-assigned attempt can be
queued with a worker reference, stable assignment reference and exact intent
revision. This only records a canonical queued attempt: it does not dispatch a
worker or run a model. The view can start that queued attempt while preserving
its worker and assignment references. Active linked work and queued worker
assignments can be stopped with a required reason and exact current intent revision through
`OutcomeStore.interrupt_work(cause="operator_stop")`; the canonical operation
refuses stale work, unresolved effects, and generic interruption of protected
v5 study attempts, and may signal a cooperative executor in this process. It
does not forcibly terminate an external worker process. Starting, finishing
and stopping verify that the work item has an active link to the selected
project before calling the store. The project view only offers start, finish,
stop and cancel controls for intents linked to that project. Success
requires same-intent current-revision evidence;
unresolved effects block successful finishing. A current required gate can
be reviewed and a decision requested from the project view; gate creation
uses canonical `create_gate` and requires an expected base plus current passed
validation evidence. Invalid evidence is refused before a gate is appended.
The server delegates decisions to `decide_gate` and blocks for the same exact `APPROVE <gate>` or
`REJECT <gate>` TTY confirmation used by the CLI. A noninteractive console
cannot record a decision. A required approval gate can be requested from a
linked intent at its exact current revision by recording a target, action
digest/reference, expected base, policy version, detail and current passed
validation evidence through `create_gate`.
Creating a gate does not approve it; decisions still need exact TTY
confirmation. Evidence claims can be reviewed and recorded for a
currently linked intent at its exact current revision. The terminal prints
the complete claim and requires the same digest-bound `RECORD EVIDENCE`
phrase as the CLI. A noninteractive console cannot record evidence; the
operator-supplied source and references remain claims and are not independently
verified by the web form. Registry operations edit owner-local project
metadata and are recorded in its bounded audit history. The registry actor label is local-operator
metadata, not an authenticated user identity. `PUT`, `PATCH`, `DELETE` and
`OPTIONS` get `405`.

The console sections use semantic tabs. Tab focuses the selected section; the
arrow keys move between sections, and Home/End move to the first/last section.
The project view exposes work and evidence actions only for intents linked to
that project. It can load a linked intent's current revision and criteria,
then submit a reviewed revision with its exact expected revision and a
required reason. The canonical `revise_intent` operation handles terminal
state, unresolved effect, idempotency and stale revision checks and marks
queued work on the previous revision stale.

## Token and cookie authentication

Every `/api/*` request needs either:

- `?token=<token>` in the query string, or
- the cookie set after a successful token use:
  `ozagia_console=<token>; Path=/; HttpOnly; SameSite=Strict`.

The cookie is `HttpOnly` and `SameSite=Strict`, not `Secure` because the
console speaks plain HTTP on loopback. The token is a bearer credential. It is
printed in the start URL and may remain in browser history; do not share it or
paste the URL into another host's browser.

A successful token use on `/` or `/api/*` sets the cookie. A wrong or missing
token on `/api/*` returns `401` with a JSON error envelope. The `/` shell can
be fetched without a token so the page can explain how to authenticate, but it
contains no repository data and every data fetch still requires the token.

The server sends no CORS headers, has no external asset or static-file route,
and answers unknown paths and traversal attempts with `404`. Every response
carries `X-Ozagia-Read-Only: true`. Request logs redact `token=` values.

## Named sign-in (OpenID Connect)

For a shared or hosted console, sign-in replaces the token. People sign in
with an OpenID Connect provider such as Authentik, and what they can see and
change follows the owner's access registry:

```text
python -m ozagia.console --host 0.0.0.0 --port 8080 --allow-remote --ui next \
    --oidc-issuer https://auth.example.org/application/o/ozagia/ \
    --oidc-client-id ozagia-site --oidc-client-secret-file /run/secrets/ozagia-oidc \
    --public-url https://ozagia.example.org
```

- **Provider setup.** Register a confidential client with the authorization
  code flow, PKCE (S256), and the redirect URI `<public-url>/auth/callback`.
  The client secret comes from `--oidc-client-secret-file` or
  `OZAGIA_OIDC_CLIENT_SECRET`; it is never logged.
- **Network calls.** At start the console reads the issuer's discovery
  document. If the provider cannot be reached, or answers with a server error,
  the console still starts. Sign-in pages then say sign-in is unavailable, and
  discovery is retried in the background (5 s, doubling up to 5 minutes). A
  configuration problem stops the console at start: another issuer, endpoints
  on another host, or no PKCE. Nothing ever falls back to a weaker mode. At each sign-in it calls the token endpoint. Both go over HTTPS
  with certificate verification. Every endpoint must be on the issuer's own
  host, and redirects from the provider are refused, never followed.
- **ID tokens.** The ID token arrives directly from the token endpoint over
  verified TLS, so the console checks its claims rather than its signature
  (OpenID Connect Core 1.0, section 3.1.3.7, step 6). It checks issuer,
  audience, authorized party, expiry, issue time and nonce.
- **Principals.** A principal is the token's `(iss, sub)`.
- **Access is default-deny.** A signed-in person with no grant sees no
  project. Grant roles with `ozagia access`:

  ```text
  ozagia access grant --issuer ISSUER --subject SUB --project ozagia --role approver --label Matt
  ozagia access system --issuer ISSUER --subject SUB --allow
  ozagia access list
  ```

  Roles are viewer, contributor, approver and owner. Each includes the ones
  before it:

  | Role | Adds |
  | --- | --- |
  | viewer | Read the project and its gate policy |
  | contributor | Create and change goals and work, record evidence at its assurance level, request approval |
  | approver | Record gate decisions at their assurance level |
  | owner | Change the project's gate assurance policy |

  `system` access allows the operator views (graph, status, worktree,
  testing, actions, files, live runs) and project registry
  changes. The registry is `<state>/access/registry.json`, mode 0600, with a
  bounded change history. If it cannot be read, everyone is denied.
- **Sessions.** Sessions live in memory: a restart signs everyone out. A
  session ends after an hour idle or 12 hours in total.
  - The session cookie is `HttpOnly; SameSite=Lax`. With an HTTPS public URL
    it is `__Host-ozagia_session` and `Secure`.
  - Sign-in state is single-use, expires after 10 minutes, and is bound to
    the browser that started it.
  - The return path after sign-in must be a plain site path; anything else
    returns to `/`.
  - Signing out works even on a console that refuses writes.
- **Writes.** Every write needs the session's CSRF token in the
  `X-Ozagia-CSRF` header and an `Origin` equal to `--public-url`.
  - A signed-in console refuses every write unless `--allow-remote-writes` is
    given, whatever address it is bound to. Behind a TLS proxy the bind is
    usually loopback, so the bind cannot decide.
  - The journal records each signed-in change with the actor
    `oidc:<subject>@<issuer>`, so the journal itself says who made it.
  - Write attempts that pass the origin and CSRF checks are also appended to
    `<state>/access/audit.jsonl`, allowed or refused. Refusals from people
    with no grant at all are not logged. The log keeps one previous file
    once it passes 10 MiB.
  - Evidence and decisions on a signed-in console follow the project's gate
    assurance policy, described in [Gate assurance](#gate-assurance-signed-in-console).
    A level the signed-in console cannot give (Terminal, or Physical without a
    registered security key) is refused, and no decision or evidence is
    recorded at a weaker level.
- **Rate limits** are counted per principal when signed in, so people behind
  one proxy do not share a limit.
- **Read-only checkouts.** A hosted console often mounts project repositories
  read-only. Sign-in still needs two writable directories in the owner state
  directory: `access/` (registry and audit log) and `attention/` (per-person
  snoozes). In a container, mount writable volumes at
  `<owner>/.ozagia/access` and `<owner>/.ozagia/attention`. Leave
  `OZAGIA_STATE_DIR` unset there: it would also move the owner's journals and
  graph. Run `ozagia access` inside the container so it writes to the mounted
  registry.
- **Authentik subjects.** With the `hashed_user_id` subject mode, `sub` is
  the user's `uid` field in Authentik's admin API, so you can grant access
  before the person first signs in.

## Gate assurance (signed-in console)

Each project has a gate assurance policy. It sets the level a gate decision
or an evidence record needs. The policy is stored owner-side and changed
with the CLI or, for owners, from the site.

| Level | Signed-in console | Local token console |
| --- | --- | --- |
| Automatic | The policy approves the gate when `automatic-v1` holds. A person may also decide it, at Confirm | Not used |
| Confirm | Records after the approver confirms the previewed binding | The terminal phrase |
| Re-authenticate | Records after a fresh sign-in for that exact binding, once | The terminal phrase |
| Physical | Records with a security key's assertion for the exact binding. Refused with a reason when no key is registered or the library is missing | The terminal phrase |
| Terminal | Refused: the typed phrase needs the console's terminal | The terminal phrase |

The policy is `decision` (gate decisions, default `confirm`), `evidence`
(default `confirm`) and `gates` (per-gate overrides, which may only be as
strict as `decision` or stricter). Levels, weakest first: automatic,
confirm, reauthenticate, physical, terminal.

- **Policy store.** `<state>/access/gate_policy.jsonl` is an append-only,
  hash-chained journal of changes, each with its policy version
  (`<project>.vN`), the full policy, the actor and the assurance it was made
  at. `<state>/access/gate_policy.json` is the reference copy: the current
  policy per project, written after each journal line. Every read checks the
  chain and that the reference copy matches the journal. If either check
  fails, decisions and evidence on every project are refused with
  `gate_policy_unavailable` until `ozagia access policy repair` rebuilds the
  reference copy from a valid chain. `repair` refuses if the reference copy
  names a change the journal no longer holds (for example, lost final lines),
  because rebuilding would roll the policy back; restore the journal from a
  backup instead. It prints each project's version before and after. A
  project with no entry uses the defaults, `default.v0`. File errors on the
  policy store are also answered with `gate_policy_unavailable`.
- **Binding.** The site shows the level, the `assurance_policy_version` and
  a `binding_digest`. The digest is SHA-256 over the canonical JSON of the
  project, intent, gate, revision, action digest, target, expected base, the
  gate's own `policy_version`, the decision and the assurance policy version.
  Evidence binds the project, intent, revision, the evidence claim digest and
  the assurance policy version. A write that names a different digest or
  policy version is refused with `409 stale_assurance`.
- **Re-authentication.** `POST /api/assurance/reauth` with a `binding_digest`
  starts a sign-in with `max_age=0` and `prompt=login`, and returns its
  `login_url`. The callback must come from the same principal with a later
  `auth_time` than the session that asked, or nothing is granted; a provider
  that skips the login prompt therefore cannot produce a grant. On success the console replaces the session and gives the new one
  a grant for that digest: single use, valid five minutes. A decision or
  evidence record that needs the grant takes it in one step before writing,
  so two requests cannot share it; if the write then fails, sign in again. A
  retry of a recorded request with the same idempotency key needs no grant.
  Audit lines carry `duplicate` and `reauth_grant_used`, so such retries are
  visible.
- **Changing the policy.** Owners change it on the project page. The level a
  change needs is the strictest of the old and new values it touches (a
  gate override counts by its effective level). Raising the decision level to
  Re-authenticate needs a fresh sign-in; lowering a Terminal level needs the
  CLI at a terminal. A change that makes any level automatic (the decision
  level, the evidence level, or a gate override) needs at least
  Re-authenticate, so Confirm alone cannot turn on policy decisions. The site refuses a change the signed-in console cannot
  make with `terminal_confirmation_unavailable`.
- **Per-gate overrides name a gate ID.** Contributors choose gate IDs when
  they request approval, so the same action requested under a new ID gets
  the project's `decision` level, not the override. Use the project level
  for anything that must always be strict. Overrides by effect class wait
  until gates declare one.
- **Physical (security keys).** The approver's security key signs a
  challenge for one binding. Ozagia does not restrict the authenticator:
  any registered WebAuthn credential that performs user verification counts,
  a roaming key or a platform authenticator. The site needs the optional
  `site` extra (`pip install 'ozagia[site]'`, which provides `cryptography`)
  and an https public URL, or loopback http for local testing. The details
  are in "Security keys" below.
  A Physical gate is refused with `no_security_key` when the approver has
  no key, and with `physical_unavailable` or `physical_origin_unavailable`
  when this console cannot verify one. It is never downgraded to a lower
  level.
- **Automatic.** A gate whose policy level is automatic is approved by the
  policy when every condition of `automatic-v1` holds. The rules are below.
  Switching any level to automatic needs a fresh sign-in (see "Changing the
  policy").
- **Fences.** A stale binding, or a policy version that moved since the
  preview, is refused with `409`. The site keeps a parked request in its tab's
  session storage while it signs in again and reopens it on return with the
  same idempotency key. It sends what the form shows at that moment, so a
  rationale edited after the sign-in is the one recorded. A parked request
  belongs to the person who parked it and is discarded on sign-out or when
  someone else signs in on that tab.

### Automatic

A gate at the automatic level is decided by the project's gate policy, not by a
person. The evaluator (`src/ozagia/core/auto_gates.py`) approves it when every
condition of the fixed set `automatic-v1` holds. It never rejects. A gate whose
conditions do not hold stays pending, and the reason is reported.

The conditions are read from the current journal and the current policy:

- **Gate state.** The gate is required, pending, and bound to the goal's current
  revision. Staleness and expiry come from `gate_status`.
- **Goal and link.** The goal is in an active state (accepted, running or waiting
  for a decision) and linked to the project. An unlinked goal is not considered.
- **Validation evidence.** The gate names at least one evidence reference, and
  each reference resolves to current, passed validation for the current
  revision. The check is the same one the satisfaction path runs
  (`_validation_records` in `core/outcomes/gates.py`), which also hashes the
  target. A gate with no evidence references never qualifies. The console
  refuses evidence records with the validator's source
  (`ozagia.outcomes.validation`), so such evidence only comes from the
  validator.
- **Applied change.** An applied (or reconciled-as-applied) effect on this
  goal, for the current revision, has the gate's target and action digest.
  Effects come only from the edit and worker machinery, never from the site,
  so a contributor cannot pair a self-requested gate with borrowed
  validation.
- **Ordinary gate.** The gate's own policy label is `stage1-policy.v1` or
  `project-operator.v1`. Integration gates, such as telemetry baseline
  reviews, carry other labels and are never decided automatically.
- **Effects.** The goal has no effect waiting for reconciliation
  (`_unresolved_effects` in `core/outcomes/store.py`).
- **Policy.** The policy in force, read with integrity verification, still says
  automatic for this gate.

The evaluator reads the policy under the policy lock and checks the conditions
again on a fresh read, at the time of writing. It records the approval while it
still holds the lock, so a policy change cannot land between the check and the
write. Inside the journal lock, as the approval is appended, it checks once
more that the goal is on the same revision, active and linked, that nobody has
decided the gate meanwhile, and that no effect needs reconciliation. A person's
decision that lands first stands. A failed check or an
unreadable policy records nothing and reports the reason.

Each approval is an ordinary journaled decision with these properties:

- Its actor is `policy:<project>@<policy version>`, so the decision history
  shows "Gate policy proj.v3", not a person.
- Its rationale says it was approved automatically and which validation
  it relied on.
- Its idempotency key is derived from the project, goal, gate, revision and
  policy version. A repeated pass records nothing more.
- It appends a line to `<state>/access/audit.jsonl` with route
  `policy:auto-decide`, `assurance_level: automatic`, the assurance policy
  version, the binding digest and the status (201 recorded, 409 or 503 refused
  at the write).

Automatic does not satisfy the goal. Finishing the goal is still a separate
step, as it is for a person's decision.

- **A person at an automatic gate.** The preview reports level `automatic` and
  `available: true`. The person's decision is recorded at Confirm, as its own
  decision with its own actor. The site says it was approved automatically when
  its conditions hold, and that the person may decide it too.
- **Evidence.** Evidence has no automatic form. A person records it at Confirm,
  even when the evidence level is automatic.
- **Running it.** `ozagia access policy decide [--project ID] [--dry-run]`
  runs one pass over the registered projects from a terminal, with no
  confirmation phrase. It prints each approval, each pending gate with its
  unmet conditions, and each error. `--dry-run` records nothing.
  The console runs the same pass every `--auto-decide-interval` seconds (at
  least 15) when it is started with that flag. It runs in a background thread,
  logs each approval, and stops when the server stops. It is off by default.
- **What choosing Automatic means.** No approver is involved. Once a worker's
  change and its validation pass, the approval follows, whoever requested the
  gate. A per-gate override also applies to every other gate for the same
  target and action digest (for people and for the evaluator), because gate
  IDs are chosen by whoever requests approval.
- **Attention.** A decision by a policy actor in the last seven days appears
  in the Needs you inbox as an aware entry (at most 50 per project, newest
  first). Aware entries do not count toward the Needs you badge or the tab
  title; the summary reports them as `aware_count`. Each entry is titled "Approved automatically by
  policy <version>" and links to the goal. It ranks after stale work, is never
  urgent, and never causes a browser notification. A person can acknowledge or
  snooze it like other entries, in their own attention log.
- **Not built yet.** Effect-class defaults and spending budgets are not
  conditions. Gates have no effect class yet, so `automatic-v1` does not check
  one.

### Security keys

Anyone signed in adds keys on the **Security keys** page, reached from the
user menu. Physical can apply to evidence, which contributors record, so the
page is not limited to approvers. The page lists each key with its label, when it was added and when
it was last used, and offers Remove.

- **Adding or removing a key needs a fresh sign-in** for that action. The
  console issues a single-use grant for the digest of ("webauthn-register",
  issuer, subject), or of ("webauthn-remove", issuer, subject, credential ID),
  valid five minutes, in the same way as Re-authenticate. A stolen session
  cookie alone cannot enrol a key.
- **Once an account has a key, one of its keys must also approve** adding
  another (`webauthn` on `register/begin`, an assertion over the register
  digest) or removing one (`webauthn` on `credentials/remove`; the key being
  removed may approve its own removal). Without this, anyone who passed the
  identity provider's sign-in could enrol a software key and then approve at
  Physical. The first key needs only the fresh sign-in.
- **Lost keys.** Someone who has lost every key cannot remove them from the
  site. The owner removes them at the terminal:
  `ozagia access keys list` and
  `ozagia access keys remove --issuer ISS --subject SUB --credential=ID`
  (write it with `=`: a credential ID can start with `-`),
  which asks for the typed phrase `REMOVE KEY <first 12 characters>`.
- **Registration** is WebAuthn with user verification required, attestation
  `none`, algorithms ES256, EdDSA and RS256 (at least 2048 bits), and up to
  16 keys per principal. Credential IDs longer than WebAuthn's 1023 bytes and
  public keys over 2 KiB are refused. A ceremony run inside another site's
  frame (`crossOrigin: true`) is refused.
  Each key's public key is stored; the attestation statement of any other
  format is not verified, because Ozagia does not restrict authenticator
  types. The browser's signed origin must equal the public origin exactly,
  and the relying party is the public host.
- **Approval.** For a decision, evidence record or policy change at Physical,
  the site asks the console for a challenge
  (`POST /api/assurance/physical/begin`). The challenge is
  `SHA-256("ozagia-physical-v1" || binding digest || 32-byte server nonce)`,
  it is single use, and it expires after five minutes. The key signs it; the
  request then carries `webauthn: {id, rawId, response: {clientDataJSON,
  authenticatorData, signature, userHandle?}}`. The console checks that the
  credential belongs to the signed-in principal, the type, challenge and
  origin, the RP ID hash, user presence and verification, the signature with
  the stored key, and that the signature counter advances whenever either
  the stored or the new counter is non-zero (checked again under the store
  lock, so two assertions from a copied key cannot both pass). It then
  records the new counter
  and `last_used_at`, spends the challenge, and writes the record. A retry of
  a recorded request needs no new assertion.
- **Audit.** Each write records `credential_id` in the access audit log.
  Registrations, removals and approvals are all listed there.
- **Storage.** `<state>/access/webauthn.json`: owner-only (0600, directory
  0700), replaced atomically under a lock file, and refused if it is a
  symbolic link or cannot be parsed. An unreadable store answers
  `webauthn_unavailable` (503) and pauses Physical approval; it never
  downgrades. A registration that would make the file larger than the 1 MiB
  the reader accepts is refused with `security_key_registry_full` (409).

```text
ozagia access policy show [--project ID] [--json]
ozagia access policy set --project ID [--decision LEVEL] [--evidence LEVEL] \
    [--gate GATE=LEVEL ...] [--clear-gate GATE ...]
ozagia access policy repair
ozagia access policy decide [--project ID] [--dry-run]
```

`set` needs an interactive terminal. It prints the current and proposed
policy and the level the change needs, asks for the exact phrase
`CHANGE POLICY <project>`, and records assurance `terminal` with the actor
`local-tty-uid:<uid>`. It uses the policy version it displayed, so a change
made meanwhile is refused. `repair` exits 0 whether it repaired the reference
copy or found it already matching. `set` does not check that the project is
registered, because a hosted console names its projects on the command line;
check the spelling against `policy show`. `--clear-gate` on a gate with no
override is an error.

Assurance API (signed-in console; writes need the same CSRF header and origin
as other writes):

| Endpoint | Role | Purpose |
| --- | --- | --- |
| `POST /api/assurance/physical/begin` | a role on some project | Body `{binding_digest}`. Returns `publicKey` (request options) for one challenge. Answers 200 and records nothing else |
| `POST /api/webauthn/register/begin` | any named sign-in | Body `{}` or `{webauthn}`. Needs a fresh sign-in for registration, and an existing key's assertion when the account has one (see Security keys). Returns `publicKey` (creation options). Answers 200 |
| `POST /api/webauthn/register/finish` | any named sign-in | Body is the registration (`id`, `rawId`, `response`) plus an optional `label`. Spends the registration grant and stores the key. Answers 201 |
| `POST /api/webauthn/credentials/remove` | any named sign-in | Body `{credential_id, webauthn}`. Needs a removal grant and an assertion from one of the account's keys; audited. Answers 201 |
| `GET /api/webauthn/credentials` | any named sign-in | The principal's keys (no public keys or counters), `max_credentials`, and `physical.reason` for this console |
| `GET /api/webauthn/binding?purpose=register` or `purpose=remove&credential_id=` | any named sign-in | The digest to re-authenticate for, and `reauth_ready` |

| Endpoint | Role | Purpose |
| --- | --- | --- |
| `GET /api/gate/assurance?project_id&intent_id&gate_id&decision` | approver | Level, `available`, `reason`, `reauth_ready`, `assurance_policy_version`, `binding` and `binding_digest` for one gate decision |
| `POST /api/evidence/assurance` | contributor | The same for an evidence claim (the record body; the key is ignored). Answers 200 and records nothing |
| `GET /api/gate/policy?project_id` | viewer | The policy, its version and whether this session may edit it |
| `POST /api/gate/policy/preview` | owner | Level the change needs, `available`, `reason`, `reauth_ready` and the policy-change `binding_digest`. Answers 200 and records nothing |
| `POST /api/gate/policy` | owner | Records the change. Body `{project_id, policy, expected_policy_version, binding_digest?}`; the digest is optional at Confirm, and if given must match the preview; at Re-authenticate the grant for that digest is what authorizes it |
| `POST /api/assurance/reauth` | a signed-in principal with a role on some project | Body `{binding_digest, return}`; returns `login_url`. Refused on a read-only console |

Records: `POST /api/decision/record` and `POST /api/evidence/record` take
the existing body plus `assurance_policy_version` and `binding_digest`. Their
reply names `assurance_level`, `assurance_policy_version` and `binding_digest`.
Error codes: `stale_assurance` (409), `reauthentication_required` (403),
`terminal_confirmation_unavailable` (403), `assurance_unavailable` (403),
`gate_policy_unavailable` (503), `stale_policy_version` (409),
`invalid_gate_policy` (400). Physical adds `no_security_key` (403),
`physical_unavailable` (403, the `site` extra is missing),
`physical_origin_unavailable` (403, no https public URL), `webauthn_required`
(403), `webauthn_challenge_missing` (403, expired, spent or never issued),
`webauthn_challenge_mismatch` (403, issued for another binding),
`webauthn_challenge` (403, the signed challenge is not the issued one),
`webauthn_origin`, `webauthn_rp_id`, `webauthn_type`, `webauthn_user_presence`,
`webauthn_user_verification`, `webauthn_signature`, `webauthn_credential`
(403, not this principal's key), `webauthn_sign_count` (403, counter did not
advance), `webauthn_user_handle`, `webauthn_algorithm`, `webauthn_malformed`,
`webauthn_unavailable` (503),
`unexpected_webauthn` (400, the field sent below Physical), and
`too_many_security_keys` or `security_key_exists` (409) at registration.

Each signed-in write attempt in `<state>/access/audit.jsonl` also records
`assurance_level`, `assurance_policy_version` and `binding_digest` where they
apply. Previews are not audited. The outcomes journal schema is unchanged:
a decision's actor is still `oidc:<subject>@<issuer>`.

## Who may run agents

Runs start from the site only if the project's run policy lets them. The
policy is part of the gate policy, so it has the same journal, reference copy,
versioning and fail-closed checks. Nothing is granted by default beyond the
owner.

**Three intents, one set of fields.** A preset writes four fields. A preset is
a shortcut, not a mode: any combination of the fields is valid, and the editor
shows the combination in one sentence.

| Preset | Who may start | Approval | Level the sender meets | Operator intent |
| --- | --- | --- | --- | --- |
| `single-user` (default) | owner | none | Confirm | One person runs the project. The owner starts a run in one click; nobody else can start one. |
| `team` | contributor | approver | Confirm | A team. Contributors send run requests for an approver to decide; approvers and owners start runs directly, with a Confirm step. |
| `open` | contributor | none | Confirm | An open team. Any contributor starts a run directly. |

**The fields.**

- `start`: the lowest role that may start or continue a run from the site:
  `owner`, `approver` or `contributor`. A viewer never starts one. System
  access does not stand in for the role.
- `approval`: `none` (the person who sends the run is the starter) or
  `approver`. Under `approver`, a person below the approver role sends a
  request that waits for an approver other than the requester to decide.
  Approvers and owners start runs directly at `level`; a single owner who has
  only contributors on the project is never blocked.
- `level`: the assurance the starter (approval `none`) or the approver
  (approval `approver`) must meet to send the run. `confirm` is one click on
  the preview, `reauthenticate` is a fresh sign-in for that run, and `physical`
  is a security key tapped over it. Automatic and terminal are not offered for
  runs.
- `quota_required`: refuse site runs unless a quota window is active for the
  project (`off` by default). The check reads the project's quota record and
  refuses when it cannot be read.

Fields not written in the journal have their defaults, so journals written
before runs existed stay valid and keep their hashes.

**Setting it.** Use the CLI, which records the change at terminal assurance
(a typed phrase):

```bash
ozagia access policy set --project PROJECT --runs-preset team
ozagia access policy set --project PROJECT --runs-start contributor --runs-level physical --runs-quota-required
ozagia access policy show --project PROJECT
```

A preset is applied first and field flags override it. The owner can also
change the policy in the project's Gate assurance editor, under Who may start
runs. A signed-in owner who loosens the run policy needs a fresh sign-in, as
for any loosening. Tightening needs Confirm.

**At setup and when people are added.** A project starts as `single-user`, so
nothing changes until someone else is granted a role. When
`ozagia access grant` gives a second principal a role on a project whose runs
are still `single-user`, it asks at the terminal whether to switch that
project to `team`; answering `y` makes the change (recorded at terminal
assurance), and anything else keeps `single-user`. Without a terminal it
changes nothing and says to pass `--runs-preset`. `grant --runs-preset team`
grants and switches in one step, which also suits setup scripts. The grant is
recorded before the run step, so it stands if that step fails and the run
policy is unchanged. A failed offer is only a warning (exit 0); a
`--runs-preset` you asked for that could not be written exits 1, so a setup
script notices. On the site,
an owner of a single-user project that has two or more people sees a
**Switch runs to team** button on the project's gate policy. It opens the
editor with the team preset chosen; the change still needs a fresh sign-in,
like any loosening.

**Rules for changing it.** Loosening the run policy (moving `start` to a lower
role, dropping `approval`, lowering `level`, or dropping `quota_required`)
needs at least `reauthenticate`, or the stricter of the old and new run level
if that is higher. Tightening needs `confirm`. The preview on the site shows
the level a change needs before it is made.

**What a sender does.** On the site the composer previews the run first. The
preview gives the level and a digest of the run: the project, the session (or
new), the SHA-256 of the request text, the time limit and the policy version.
The digest is what the sender confirms, so a change to the text, the policy or
the session makes it stale.

- `confirm`: the Start button is the confirmation. The site sends the digest
  it previewed.
- `reauthenticate`: the site sends the person to sign in again. The sign-in
  grants one use for that digest, for five minutes. Then the run is sent.
- `physical`: the person's security key signs a challenge over the digest. The
  key must be registered on the account (Security keys).

Under `approval: approver`, a person below the approver role sees "Send for
approval" on the Start button, and the request is stored with its text. An
approver or owner sees "Start run" and starts at `level`, as under
`approval: none`. The requester sees the request's status on the Runs page and
can cancel it while it waits. Approvers see pending requests on the Runs page,
under "Waiting for your decision", and in the inbox as decisions. Each card
shows the requester's label and a short principal ID, the time limit, whether
the request starts a new run or continues one (and whose), the level, and a
warning if the text holds hidden or reordering characters.

Approval happens in three steps, and no service call is made under the request
lock. The request is marked `approving`; the service is asked; the request is
then closed as `approved`. If the service refuses (busy, draining, or a run
that no longer exists), the request goes back to `pending`. If the service may
have taken the run but did not answer in time, the request is closed as
`unconfirmed` and the run is recorded under the requester, so nobody can start a
second run from it. A request left `approving` after a crash becomes
`unconfirmed` after two minutes, when the record is next read or written.

At approval the requester's role is checked again, with their current grants:
the start role, the slash-command rule and, when the policy asks for it, an
active quota window. A requester who no longer has the role is closed as
`revoked` ("Closed: the requester no longer has access") with
`409 requester_not_allowed`. A continuation also needs the requester's current
right to use that run, as on the direct path. If the policy changed after the
request was made, the request is bound to the current policy when it is
decided: the decision shows the current level, and approving uses it. A request
can always be rejected. A request expires after 24 hours. An approver cannot
decide their own request. A continuation is checked when it is made, and again at
approval, so a contributor cannot ask to continue an owner's terminal session or
another person's run. If the service is busy when an approver approves, the
approval fails with `agent_busy` and the request stays pending.

The decision is bound to what the approver confirms. Its digest covers the
decision (`purpose` is `approve` or `reject`), the request ID, the requester's
principal key and the run as the current policy would start it. An approval's
digest cannot be sent as a rejection, and neither equals the digest of a direct
start of the same text. Every digest carries a `purpose` (`start`, `approve`
or `reject`).

Requests are bounded so that one person cannot fill the store. A requester has
at most five pending requests, and may create six requests an hour. Text may
not contain control characters or bidirectional overrides (tab and newline are
allowed), and is stored at no more than 32 KiB. The store holds 500 requests in
at most 16 MiB and keeps 1 MiB free, so that deciding and cancelling always
write. Closed requests are evicted oldest first when the store is full. Overdue
pending requests are expired in the record on the next write.

**The local token console.** The local console has one operator, who is the
owner. Its runs are not governed by the policy and need no digest. It is the
same single user as `single-user`.

**Commands from the site.** Plain text and `/coordinate` are open to any
principal with the start role. Every other slash command runs owner-only work
in the owner's checkout: `/work`, `/open`, `/scope`, `/drafts`, `/review-draft`,
`/implement` and any command not listed here. The site sends these to the
service only for a principal with the owner role. Anyone else gets
`403 owner_command_refused`, from a new run, a follow-up, or a request.

**Follow-ups.** A follow-up from the run page is previewed, assured and sent
like a new start: the same level, the same digest, and the time limit chosen on
the page. Under `approval: approver` a person below approver sends the
follow-up as a request. The page then says "Sent for approval" and shows the
request as waiting. It does not say the run continued, and the run takes no turn
until an approver agrees. A follow-up whose service answer was lost is replayed
only when the service has the turn; otherwise the same key sends it again.

**Not done.**

- Journal attribution: writes made by a site-started run (goals, events, plans)
  are recorded under the service's default actor. The ownership record and the
  audit line name the principal; the journal does not yet.
- A contributor is not told when an owner continues their run, from the site or
  the terminal. The owner's turn is visible to them.

## Run lens (agent service)

The Run lens is the site's view of the owner's agent service: start a run,
watch its output, send a follow-up to a run you started, or cancel it. The
console connects to the service only when `--agent-service PATH` names its
socket. Without the flag the page says "No agent service is connected to this
console", and the run routes answer `404`.

```bash
python -m ozagia.console --root REPO --agent-service REPO/.ozagia/agent-service/service.sock
```

The console never starts a service. If the socket is missing, refuses
connections, speaks another protocol, or reports a workspace other than the
console's `--root`, the Run lens says so and no run starts. The service works
on one workspace, so the bridge maps it to the registered project whose root
is that workspace. With no match, or two matches, the lens is unavailable and
says why, to the local operator only. A signed-in person without a role on the
service's project gets `403` before any call to the service, and learns nothing
about the service: not whether it runs, why it cannot be used, or how its
workspace is registered.

**What it shows.** The TUI's Status and Worklog for a service session, mapped
as follows. Rendering happens in `core/agent_bridge.py`; the browser never
receives a raw service record.

| TUI (`terminal_screen.py`) | Run lens |
| --- | --- |
| Goal line under the title (`Goal: …`) | `goal.label` (the intent's interpretation or requested outcome), with its state |
| Status: `COORDINATOR · Working/Waiting/Idle · N active` | `status.coordinator`, `status.active_workers` |
| Status: phase line (`activity_phase`) | `status.phase`, while the turn runs |
| Status: active agent line `role · calls · edits` and `title — detail` | `status.active_agent` |
| Status: `Agent totals · calls · edits` | `status.totals` |
| Plan, folded (`PLAN Ctrl+O · goal`), with `Blocked:` and assignments | `plan` (goal, kind, boundary, workers, follow-up), in a closed `details` element |
| Worklog, Project tab: messages without `Backend`, `Ozagia`, `Tool report`, `Turn result`, `Task activity`; `Agent-reported changes`; plan messages once a plan exists | `messages` |
| Worklog, Project tab: `Project status:` line | `project_status` |
| Worklog, Agents tab: title · status, role, calls · edits · detail, the last three edit reports | `agents` (worker session IDs are not shown) |
| Hints: `Esc Stop` | Cancel run, shown only to whoever may cancel |
| (no TUI equivalent) | `turns`: who sent each request, when, its length and a short SHA-256 |

Worker transcripts (Ctrl+W) are not shown. The service keeps them in the
owner's `coordinator-workers` records, and the Run lens does not read them.

**Roles.** A run belongs to the project whose root is the service's
workspace. The table applies to that project. System access alone is not a
project role, so the lens needs at least a viewer grant, like every project view.

| Action | Own run (started from the site by you) | Another principal's run, or an owner session (started in the TUI) | Local token console |
| --- | --- | --- | --- |
| See status, busy or idle | viewer | viewer | yes |
| See the run list | contributor | owner or system access | yes |
| See a run's contents (`/api/runs/session`, live output) | contributor | owner or system access | yes |
| Start a run (`/api/runs/submit`, no session) | the policy's start role (owner by default), with its level or approval | not applicable | yes |
| Send to a finished run (`session` given) | the start role, and the rule for the run's owner | owner, or system access together with the start role | yes |
| Cancel a running run (`/api/runs/cancel`) | contributor | owner or system access | yes |
| Preview a start (`/api/runs/preview`) | any role (refusals come back as `available: false`) | not applicable | yes |
| Request a run for approval, and cancel your own request | the start role, and below approver, under `approval: approver` | not applicable | not applicable |
| Approve or reject a request (`/api/runs/requests/decide`) | approver, and not the requester | not applicable | yes |

Viewers see that the service is busy, but not which run is running or what it
says. A denied run returns `403 run_not_visible`. An unknown ID returns
`404 run_not_found`. Drain, resume, stop and mesh are not exposed to the site.

**Ownership.** The service has no principals, so the bridge keeps
`<owner state>/access/agent_sessions.json` (mode `0600`, directory `0700`,
replaced atomically under a lock file). Each entry records the creator
(issuer and subject, or `local-token` for the token console), the project, the
creation and last request times, and up to 20 turns: who sent each one, when,
its length and SHA-256. The request text is never stored in this file or the
audit log. The entry is written only after the service accepts the run, so a refused run
leaves the file unchanged. A
run that the TUI started has no entry and is an owner session. Continuing an
owner session from the site records a turn but does not make the continuer
its creator, so the run stays an owner session. The map holds at most 2,000
entries and 16 MiB. When a new entry would not fit, the bridge evicts the
oldest finished entry of the principal with the most entries, so a busy
principal loses its own old runs before anyone else's. An evicted run becomes
an owner session, labelled as an owner whose identity is unknown when it is
older than the run history. A run request is stored in
`<owner state>/access/agent_run_requests.json` with the same modes and locking,
and it holds the request text, which approvers read. Both files wait at most
two seconds for their lock and refuse with `503` after that.

**Starting, continuing and cancelling.** A submit takes a request of 1 to
8,000 characters, an optional run ID, an optional `timeout_seconds` (default
1,800, at most 3,600) and an `idempotency_key`. The same key from the same
principal within 10 minutes returns the first result without a second submit;
the same key with other text is `409 idempotency_conflict`. Each principal may
start or continue at most six runs an hour (`429` with `Retry-After`). The
service runs one turn at a time: a second submit while one runs is
`409 agent_busy`, and a draining service is `409 agent_draining`. A turn that
the service may have accepted but did not confirm within two seconds returns
`503` and keeps its idempotency record, so a retry with the same key replays
it instead of starting a second run. Cancelling a run that is not running is
`409 run_not_active`.

**Live output.** `GET /api/runs/events?id=RUN` is a Server-Sent Events stream
(`text/event-stream`, no caching, `X-Accel-Buffering: no`). All streams on one
run share one poll of the service, about every 0.5 seconds, and each stream
renders its own view from it, after checking its own access. A stream sends a
`snapshot` only when its rendered view changes, a `: heartbeat` comment every 15 seconds, and a final `end`
event when the turn stops running, with its reason. A stream closes after
10 minutes; the browser's `EventSource` reconnects and gets a fresh snapshot.
A stream re-resolves the caller every 60 seconds, so a revoked grant or a
signed-out session ends it with `end` reason `access_ended`. A stream that is open
when the server shuts down ends with `server_stopping`. A temporary service
outage is sent as a `problem` event while the stream keeps trying. The site
falls back to polling `/api/runs/session` every two seconds when `EventSource`
is unavailable. Streams are limited to four per principal and 32 in all, of which the last four are kept for owners and operators; more
get `429`.

**Audit.** A signed-in write adds a line to `<owner state>/access/audit.jsonl`
with the route, project, status and a `run` object: `session`, `outcome`,
`approval`, `level`, `policy_version`, `binding_digest` (for a start the
sender confirmed, or a decision; a decision's digest has `purpose` approve or
reject), `request_id`, `decision`, `request_length` and `request_sha256`.
Outcomes: `started`, `continued`, `replayed`, `refused` by the service,
`unconfirmed`, `started_unrecorded` (the service accepted the run but its owner
could not be written; the response says so), `requested`, `request_replayed`,
`approved`, `rejected`, `cancelled`, `not_active`, `requester_not_allowed` (the
request was closed as revoked). A refusal by the console's own checks has no
outcome. The request text is never logged.

**Limits.** A run request is up to 8,000 characters; the body limit for
`/api/runs/*` is 128 KiB, enough for 8,000 characters escaped as JSON. The
bridge answers the service with a two-second timeout, and waits at most two
seconds for the ownership or request record's lock; a lock that is still held
is refused with `503`, not waited for. The
run list shows at most 50 runs the caller may see. With the service's `list`
op, the service reads at most 100 of its record files for it, and the bridge
reads no record file itself. Without `list`, the bridge reads at most 50 record
files, each up to 1 MiB, and reads only those for runs the caller may see. A rendered message is capped at 2,000
characters, a worker's title at 80, its detail at 400, and each edit report at 300,
with the last three shown. The site does not poll the list faster than every five seconds.

**Service protocol and feature detection.** The protocol number stays 1. The
service reports its optional additions in the `features` list of its `status`
reply: `list`, `turn_id` and `requested_by`. The bridge uses only what the
service reports, so a service without them works as before.

- `list` returns up to 100 recent sessions of the workspace, newest first, with
  `state`, `updated_at` (milliseconds), `turns` (the turn count) and `title`.
  The bridge uses it for the run list, and reads record files when it is absent.
- A submit may carry `turn_id`, a 32-character hex ID the caller chooses. The
  service returns the ID it used (its own when none was sent) and records it on
  the session's turns. A submit whose turn ID the session already has starts
  nothing and replies `duplicate: true`. The bridge sends a turn ID with each
  start, records it on the turn, and uses it to decide a replay: a turn the
  service lists is replayed, and one it does not list is sent again with the
  same turn ID and session. Without turn IDs (an older service, or a turn
  recorded before this change) the replay check still looks for the request
  text among the session's last 50 messages.
- A submit may carry `requested_by`, at most 200 characters. The bridge sends
  `oidc:<subject>@<issuer>` for a signed-in person, and `local-token` for the
  token console. A subject too long for the limit is replaced by a digest of it.
  The service records it on the turn and gives it to the workflow as the
  journal actor for that turn.

**Journal attribution.** The workflow makes its journal writes through the
workspace's store. For a turn that carries `requested_by`, every write the
workflow makes through that store has the requester as its actor: the goal,
its plan, work items, attempts, events and evidence. Writes by the terminal's
own runners and tools keep their names. What is not attributed: turns from the
terminal (`local-terminal-operator`); turns from an older service, which
carries no `requested_by`; and an approved request, where the actor is the
person who asked, not the approver. The approver is recorded on the turn
(`approved_by`) and in the audit line, not in the journal. Records written
before this change are not changed. The audit line of a start records
`attributed: true` when the service reports the `requested_by` feature.

**Attention for runs.** The inbox shows the runs you started from the site.
Each entry is derived on each poll, and nothing is stored for it.

- A run that failed, or was interrupted by anything other than your own cancel,
  is an action entry, "Run stopped". Cancelling it yourself is not reported.
- A run that finished is an aware entry, "Run update". Aware entries are quiet.
  They never notify, and they do not count toward Needs you.
- When someone else sends a turn on your run, you get an aware entry naming
  them, for example "Boss continued your run". The run page marks each turn
  that someone else sent as "Sent by Boss, not you", and your own as "You sent".
- Under `approval: approver`, the approved and the rejected outcome of each of
  your run requests is one aware entry, "Your run request was approved" or
  "... rejected".

Entries come from the ownership map, the service's record files and the run
request file. The bridge reads each file again only when its stat changes, and
it never calls the service for the inbox. It considers the 50 newest runs you
started and the 50 newest decided requests. Turn-based entries and request
outcomes older than the seven-day Aware window are not shown. Occurrence IDs
are `run:<session>:<turn>:<outcome>` and `runrequest:<request>:<status>`, where
`<turn>` is the turn ID, or the turn's time and text hash for turns recorded
before turn IDs existed. A repeated poll gives the same IDs, so a snooze holds.

Not in the inbox: runs the terminal started (owner sessions), so an owner sees
their terminal runs only in the Runs list; and turns sent from the terminal on
a run that came from the site, because the bridge learns of a turn only when it
is sent through the site. Listing the terminal's runs would need a read of every
record file on each poll, and was left out.

**Not done.** Worker transcripts are not shown. The terminal's runs are not in
the inbox (see above).

**What a run may do.** A run started from the site has what the owner has from
the terminal, without the terminal's interactive confirmations (the service
refuses anything that would ask). Planning spends model time; the run creates
its own goal, which has no gates; workers edit the owner's checkout as the
owner, with `opencode run --auto`. The run policy decides who may start one,
and what they must meet first (see [Who may run agents](#who-may-run-agents)).
Starting a run from the site therefore edits files and spends model budget as
the owner, after the sender meets the policy's level. Gates apply only to goals
that already have them.

## Research

The Research pages read investigations from each registered project's own
research folder. The owner's repository takes `OZAGIA_STATE_DIR`; every other
project uses `<root>/.ozagia/research`. Reads are bounded and checked as
described in the endpoints table. Goals can link investigations; a link is an
event in the goal's journal, so it is attributed and fenced to the goal's
revision.

**Racing links.** Two requests to link the same investigation to one goal can
both pass the check before either appends. Both events are then in the journal.
The first changes the link and replies `changed: true`. The second replies
`changed: false, duplicate: true` and `linked: true`. Replay counts the link
once, and an unlink removes it, as before. The same check applies to unlinks;
no test runs two unlinks at once.

**Header.** The Investigation page loads `GET /api/research/investigation` for
its header, so opening one investigation no longer reads the project's whole
listing.

**Inbox.** The research conditions of a goal are derived from its links. The
links are replayed once for each change to the goal's journal, keyed by the
journal's size, inode and modification time, and the replay is kept for up to
64 projects. A change to the journal makes the next poll replay it again.

## Endpoints

All errors use a JSON envelope:

```json
{"ok": false, "error": {"code": "missing_graph", "message": "..."}}
```

Successful endpoints return the source module's report directly (`/api/status`
returns the `core.status` report, for example). The console does not wrap or
rewrite core reports.

| Endpoint | Source | Notes |
| --- | --- | --- |
| `/api/projects?project_id=ID&limit=N` | `core.outcomes.project_workspace.project_workspace` | Journal-backed linked and standalone intent rows for registered repositories. Bounded to 100 intents, 64 current-revision dependency candidates and five attempt summaries per work item; each source reports its own journal state, cursor and read time. |
| `/api/project/intent-events?project_id=ID&intent_id=ID&limit=N` | `OutcomeStore.inspect()` | On-demand, read-only intent history from the selected project's journal. Returns at most 100 events, event count, cursor and truncation state; intents linked only to another project are hidden. |
| `/api/project/return-to-work?project_id=ID&intent_id=ID&after=CURSOR` | `return_to_work_summary()` | Current work, blockers and decisions, plus a bounded page of intent updates after the exclusive journal cursor. Uses the same project visibility rules as history. |
| `/api/site/summary` | `_site_summary()` | Registered project IDs and names, whether each outcomes journal exists (checked by stat, never read), and whether this console accepts writes. No repository paths. The new site paints its shell from this. |
| `/api/runs` | `core.agent_bridge` | The Run lens: service status (available or the reason it is not), the project, your role, and the runs you may see, newest first (at most 50). Reports `available: false` with `reason: not_configured` when no service is connected. |
| `/api/runs/session?id=RUN` | `core.agent_bridge` | One run as the Run lens renders it (see the mapping table). `403 run_not_visible`, `404 run_not_found`. |
| `/api/runs/events?id=RUN` | `core.agent_bridge` | Server-Sent Events for one run: `snapshot`, `heartbeat`, `problem`, `end`. Authorization is checked before the first byte and again every 60 seconds. |
| `POST /api/runs/submit` | `core.agent_bridge` | Starts a run, or continues one with `session`. Needs `request` and `idempotency_key`; takes `timeout_seconds`. Signed-in writes need CSRF and the public origin, and `--allow-remote-writes` on a signed-in console. |
| `POST /api/runs/cancel` | `core.agent_bridge` | Cancels a running run: `{"session": RUN}`. |
| `/api/attention` | `core.attention.inbox()` | The Needs you inbox: decisions, failed current work, blockers that need an operation, stale work and automatic approvals (aware, for seven days) on project-linked goals, ranked and grouped per goal, with this principal's snoozes and notification presentations applied; running attempts; and any source whose state makes the list incomplete. Conditions are recomputed from journals on each call. |
| `/api/goal?project_id=ID&intent_id=ID` | `_goal_payload()` | One goal for the site's goal page, read from a single validated snapshot: current revision and criteria, evidence, gates and decisions, every work item with its dependencies and latest attempts (newest 500), project link IDs, tracker references, and whether this console accepts writes. A goal linked only to other projects is not visible; an unlinked goal in this journal is. |
| `/api/intent/revision-detail?project_id=ID&intent_id=ID` | `OutcomeStore.materialize()` | Returns current outcome text and criteria only when the intent is actively linked to the selected project. |
| `/api/project-registry` | `core.project_registry` | Owner-local project metadata, recent audit history and presence/revision. `POST` accepts add, update, archive and restore operations in local single-operator mode. |
| `POST /api/intent/create` | `OutcomeStore.submit_intent`, `OutcomeStore.link_project` | Creates an intent with criteria and a project reference, then appends its active project link using a second idempotency key. A failed link leaves a visible standalone intent that can be linked on retry. |
| `POST /api/intent/revise` | `OutcomeStore.revise_intent` | Revises an actively linked nonterminal intent at its exact expected revision, requires a reason and idempotency key, and records stale queued work. |
| `POST /api/approval/request` | `core.outcomes.gates.create_gate` | Creates a required gate for an actively linked intent at its exact current revision. Requires expected base and current passed validation evidence. It does not approve the request; decision still needs terminal confirmation. |
| `POST /api/decision/record` | `core.outcomes.gates.decide_gate`, gate assurance | Records a current linked intent's pending-gate decision after exact gate/revision review. A local token console uses the terminal phrase; a signed-in console follows the gate's assurance level (see Gate assurance). |
| `POST /api/evidence/record` | `OutcomeStore.record_evidence`, gate assurance | Records an operator-supplied claim for a linked intent at its exact current revision. A local token console uses the digest-bound terminal phrase; a signed-in console follows the evidence assurance level. It does not verify the referenced artifact. |
| `POST /api/work/add` | `OutcomeStore.add_work` | Appends one queued work item with an exact intent revision, active project-link ID and idempotency key. Accepts an optional `description` for scope and expected delivery. |
| `POST /api/work/queue-attempt` | `OutcomeStore.queue_attempt` | Queues an attempt with worker/assignment references at the exact revision; does not launch a worker. |
| `POST /api/work/start` | `OutcomeStore.start_attempt` | Starts an attempt against the exact revision, optionally starting an existing queued attempt; canonical prerequisite, quota, pin and study checks still apply. |
| `POST /api/work/finish` | `OutcomeStore.finish_attempt` | Requires a note; successful attempts require current-revision evidence and cannot finish through unresolved effects. |
| `POST /api/work/cancel` | `OutcomeStore.transition_work` | Cancels queued work with a required reason, exact work revision and atomic expected-state check. |
| `POST /api/work/interrupt` | `OutcomeStore.interrupt_work` | Records an operator stop for current-revision linked running/waiting work or a queued assignment; unresolved effects and protected study attempts fail closed. |
| `POST /api/project-link` | `OutcomeStore.link_project` | Links one existing intent in a registered repository to that project. The web flow confirms the exact intent and project before appending the link record. |
| `/api/status?top=N` | `core.status.status` | `N` is 0-50. |
| `/api/apertures` | `core.apertures.available_apertures` | Built-ins plus repository overrides. |
| `/api/view?aperture=ID&depth=N&node=ID` | `core.apertures.get_aperture`, `core.view.build_view` | Reads `<state>/graph.json`; a missing graph is `404`, not an empty view. |
| `/api/worktree?base=main` | `core.worktree.check` | Read-only git checks. |
| `/api/resources` | `core.resources.status` | Host memory, disk, load, pressure and history. |
| `/api/testing/plan?base=HEAD&head=REF&task=CLASS` | `core.testing.plan` | Selects tests; never executes them. |
| `/api/research?investigation=ID&view=VIEW` | `core.research_ui.load_state`, `build_research_view` | Views: `library`, `fetch`, `screening`, `evidence`, `consensus`, `citation`. |
| `/api/research/investigations?project_id=ID` | `core.research_index.list_project`, `core.research_links.replay_by_intent` | The Research list. Investigations per visible project (or one, with `project_id`; viewer role), with counts, open contradictions and the goals each is linked to. Each project reads its own folders: the owner's repository takes `OZAGIA_STATE_DIR`, every other project reads `<root>/.ozagia/research` (and the legacy `var/ocelot_research`). Every read checks each path component with `O_NOFOLLOW`, reads regular files only, validates the graph and caps the size at 16 MiB. A malformed file is `invalid_graph` for that investigation, listed as skipped. 500 per project; `projects_truncated` says when the project list is capped at 32. Public read-only mode lists the projects its goals are public for (every registered project, the same grants as `/api/goal`). |
| `/api/research/view?project_id=ID&investigation=ID&view=VIEW` | `core.research_ui.build_research_view` | One of the six research views for the site, in the shared envelope (`note`, `not_assessed`, `truth_assessed: false`). Viewer role on the project. `provenance.source` is project-relative; no server path is sent. A graph view's snapshot has no `root`. |
| `/api/research/node?project_id=ID&investigation=ID&node=NODE` | `core.research_ui.build_node_detail` | One record with its fields (long text cut) and its typed neighbours in both directions, at most 100 edges. Viewer role. `404 research_node_not_found` for an unknown node. |
| `GET /api/research/investigation?project_id=ID&investigation=ID` | `core.research_index.summarise`, `core.research_links.replay_by_intent` | One investigation's header: its summary (question, mode, counts, file size) and the goals it is linked to. It reads that one file, not the project's listing. Viewer role. `404 missing_investigation` for an unknown ID. |
| `POST /api/research/link` | `core.research_links.set_link` | Links an investigation in the project to a goal: body `project_id`, `intent_id`, `investigation_id`, `expected_revision_hash`, `idempotency_key`. Records an `investigation.linked` event in the goal's journal. Contributor role. The link must name a readable, valid investigation (`404 investigation_not_found`, `409 investigation_unavailable`). Linking an investigation already linked changes nothing. A stale revision answers `409 stale_revision`. A key used by another principal, or for another request, answers `409 idempotency_conflict`. Replies: `linked`, `changed`, `duplicate`, `record_id`, `superseded_by_concurrent`. `linked` is the state after the append, read again from the journal. `changed` is true only when this event changed the link. A request that finds the link already in that state (a repeat, or a concurrent request that linked first) replies `changed: false, duplicate: true`. `superseded_by_concurrent` is true when a concurrent change left the link in the other state. A read-only journal answers `503 journal_read_only`. Each write is audited with `intent_id`, `investigation_id` and `outcome` (`recorded`, `duplicate` or `refused`). |
| `POST /api/research/unlink` | `core.research_links.set_link` | The same body and reply, recording `investigation.unlinked`. Unlinking an investigation that is not linked answers `409 investigation_not_linked`. An unlink never reads the investigation's file, so it works after the file is removed or damaged. The investigation's file is never changed. |
| `/api/files?classification=C&status=S&limit=N` | `core.files.list_files`, `orphans`, `ledger_path` | Returns `records` (also `list`), `orphans`, ledger presence and counts. `limit` is 1-1000; orphan rows are capped at 200. |
| `/api/actions` | `core.actions.list_actions` | A JSON list of actions; no apply. |
| `/api/actions?action=NAME&...` | core action preview dispatch | Returns a preview without issuing a confirmation token. |

Action preview arguments are bounded: `name`, `scope` (`project` or `user`),
`max_bytes`, `wait`, `idle_timeout`, `live` and `network`. Core validation
still decides which arguments are valid for a given action. `apply` is not
available.

`/api/actions?action=...` is deliberately not `core.actions.preview`: that function writes
a pending one-time token under the state directory. The console calls the same
canonical argument validation and preview dispatch but skips token issuance. A
preview therefore has `confirmation: null`, `apply_available: false` and a note
explaining that applying is unavailable.

## UI

In **Projects**, press `/` to find a goal by title or ID, and use **Show goals**
to narrow the list to active, attention-needed, or closed work. Click a goal
in the project table or attention list to open its detail. The detail puts the
next step and recorded outcome above dependencies, attempts, and evidence;
**Blocked by** and **Blocking** describe opposite directions. The dependency
table covers the displayed work, whose bounds are reported in the detail.
Use **Add planned work** to specify scope and expected delivery, including for
research or milestone items, and select their prerequisites.
**Catch up on this goal** reads the canonical updates since the browser tab's
first snapshot or the previous catch-up page, including after reloading the
tab. It shows current active
work and open decisions, and leaves the checkpoint in place if journal coverage
is incomplete. Use the event history for earlier records.

**Catch up on this goal** reads the return-to-work summary since the last
checkpoint seen in this page. The checkpoint advances only when the page has
no journal gap or truncated tail.

Refreshing preserves open goals and in-page new-goal drafts. A failed refresh
leaves the last snapshot visible and marks it stale. Submitting a reviewed
goal opens the new canonical record. If the response is lost, reviewing and
resubmitting the unchanged draft after a project refresh reuses the same
request identifiers. Active goals can open **Live Runs**, and an activity entry
can return to its goal when the goal is in the Projects workspace. Hosted views
show journal context with mutation controls hidden; use a loopback console for
reviewed edits. The evidence and decision confirmation rules still apply.

The one HTML document at `/` is self-contained: inline CSS, inline JavaScript
and no external stylesheet, font, image, script or CDN. It has seven tabs:

- **Projects**: registered project summary, source journal state and cursor,
  project-linked and standalone intents, all current-revision work items,
  dependency readiness, and up to five attempt summaries per work item,
  blockers, decisions, and verified or pending evidence. Linked intents have
  a reviewed queued-work form that shows the exact revision, project link and
  selected same-intent dependencies before appending to the journal. Standalone
  intents can be linked to the current project. Each project card can create
  an intent with success criteria and link it to that project. Queued work can
  be started after confirmation or assigned to a worker reference and stable
  assignment reference. Queueing is journal-only and does not dispatch a
  worker. Running attempts can be finished with a note; success
  also requires current-revision evidence. Linked intents can record evidence
  claims after exact preview and TTY confirmation. Queued work can be cancelled after
  confirmation and a reason.
  Project administration can add, edit,
  archive and restore local registrations. Each repository is
  read independently; cursors are not globally ordered. Project metadata is
  loaded from the owner-local registry, with a command-line override; the
  intent creation/linking, approval-gate requests, evidence recording, work
  addition, worker-attempt queueing, attempt start/finish, queued-work
  cancellation and TTY-confirmed gate decisions are the
  current workflow mutations.

- **Graph**: aperture, optional depth and node scope; deterministic grid SVG
  (up to 250 nodes) and complete node/edge tables; snapshot freshness,
  provenance, groups, omissions and truncation.
- **Status**: section states, errors, degraded reasons, raw section reports and
  the created-file ledger with orphans.
- **Worktree**: expected branch, drift, dirty counts, operation and findings,
  with filesystem facts in the raw report.
- **Testing**: mode, fallback, selected tests, changed files, graph freshness,
  omissions, cap state and `not_assessed`; it states that no test was executed.
- **Research**: a recorded research view with columns, rows, provenance,
  omissions and `not_assessed`.
- **Actions**: the action list and a preview form with preconditions, risks,
  current state and an explicit "no apply" warning.

Freshness, provenance, omissions and truncation are only ever what the source
reports. The console does not compute freshness, infer missing data or turn a
projection into a truth claim.

## Write boundary

The console never:

- writes to repository files;
- writes workflow state except through explicitly reviewed canonical outcomes operations;
- creates state as a side effect of a read (mutation routes may initialize their stores);
- builds, refreshes or edits the graph;
- starts, stops or signals a daemon, service, tunnel or job;
- runs tests or applies an action;
- calls a model, installs packages or makes a network request;
- serves arbitrary files from the repository or filesystem.

The only other local write is personal attention state. `POST /api/attention/snooze`
(`{occurrences, until}`; `until: null` presents them again now) and
`POST /api/attention/presented` (`{occurrence, surface: "notification", replay_of}`)
append to `<state>/attention/local-operator.jsonl`, mode 0600. They use the same
loopback, token and same-origin checks as the workflow routes. The log records
snoozes and that a notification was shown; it never records that anyone saw an
item, and it never changes workflow state. A remote or read-only console has no
personal state and refuses these routes.

It reads existing graph, status, worktree, resource, ledger, research, action
and outcomes state. The project workspace uses canonical journal views and
does not create missing journals. Read endpoints do not create `.ozagia/`; the
explicit work operations use `OutcomeStore`, and project administration uses
the separate metadata registry.

## Loopback and remote warning

The default and only recommended mode is loopback:

```sh
python -m ozagia.console --root . --port 0
```

A non-loopback host such as `0.0.0.0` is refused unless `--allow-remote` is
supplied. By default, remote mode also requires an explicit `--token`.
`--public-read-only` permits unauthenticated remote GET/HEAD requests and
rejects every POST, including project, work and decision journal writes. The
console has no TLS, user accounts or multi-user authorization; terminate TLS
at a trusted reverse proxy. Local mutation requests require a token and a
same-origin browser request.

The deployed `ozagia.hrdwrbob.net` hostname uses Authentik forward-auth at
NPM. Authentik currently grants access through the `Ozagia Admins` group; the
application still rejects remote writes after a successful login.
The hosted Live Runs view uses `--runner-proxy IP|HOSTNAME` and a separate
`--runner-project ID|NAME|ROOT|STATE_DIR` registration so the pilot journal
does not appear in general project APIs. The direct proxy peer is pinned;
if the proxy's container address changes, update the pin before expecting
Live Runs to work. Keep the console's backend port unpublished. The current
hosted Bigville pilot registration reads the completed qualification journal
from a read-only mount; register the next pilot's journal before starting it.

Even on loopback, the token is a bearer credential. Treat the URL like a
password.

## Limits

| Limit | Value |
| --- | --- |
| Query string | 4 KiB; at most 32 parameters; names 64 characters; values 1 KiB. |
| Request target | 8 KiB. |
| Request body | Mutation JSON is capped at 16 KiB; other routes reject bodies. |
| Rate limit | 240 requests per 10 seconds per client, then `429` with `Retry-After`. |
| Run requests | 1-8,000 characters, no control or bidirectional characters (tab and newline allowed); time limit 1-3,600 seconds (default 1,800); six started runs per principal per hour; six requests per requester per hour and five pending; idempotency keys remembered for 10 minutes; 500 requests in 16 MiB, with 1 MiB kept free for decisions. |
| Live run streams | Four per principal, 32 in all. Owners and operators may use the last four; others stop at 28. 0.5-second polling, 15-second heartbeat, closed after 10 minutes. |
| View depth | 0-32; aperture caps still apply (typically 250-500 nodes and 900-1500 edges). |
| Status top process groups | 0-50. |
| Ledger records | 1-1000 per request; orphan rows capped at 200. |
| Research rows | Capped by `core.research_ui` and reported in `omitted`. |
| SVG nodes | 250; larger views fall back to the complete table with a warning. |

The server uses `ThreadingHTTPServer` with daemon request threads. A per-request
socket timeout is 20 seconds. `serve_forever` uses a short poll interval and
`shutdown()` closes listening sockets and stops accepting connections.

## Tests

```sh
cd /home/matt/ozmadev/ozagia-wt/standalone-console
PYTHONPATH=src /home/matt/ozmadev/ozagia/.venv/bin/python -m pytest -q tests/test_console.py
/home/matt/ozmadev/ozagia/.venv/bin/ruff check src tests
```

Gate assurance is covered by `tests/test_gate_policy.py` (journal chain,
tamper detection, fail-closed reads, repair, required levels and the policy
CLI) and by the signed-in cases in `tests/test_console_oidc.py` (each level,
binding and policy-version fences, re-authentication with a fake provider,
single use, expiry, principal mismatch, integrity failure and token mode).

Physical approval is covered by `tests/test_webauthn.py` (CBOR bounds, each
registration and assertion check, the sign-count rule, the store's privacy,
locking and refusals, and the relying-party rules) with a software authenticator
from `tests/webauthn_authenticator.py`, and by the Physical cases in
`tests/test_console_oidc.py`. On the site, `web/tests/webauthn.test.ts` covers
the byte conversions and the cancelled or unsupported paths. Playwright covers
the Security keys page and the no-key message on Firefox. `web/e2e/physical.spec.ts`
drives a virtual key through Chromium's DevTools protocol and runs only with
`OZAGIA_E2E_CHROMIUM=1`.

Existing tests cover token and cookie authentication, unauthorized and
traversal responses, same-origin enforcement, read API paths, missing graph
and investigation errors, CORS absence, request/query limits, shutdown, and
the CLI. The project workflow suite also covers idempotent intent creation,
project linking, TTY-confirmed gate decisions, work start/fail/cancel,
cross-project scope refusal and stale-revision refusal, plus authentication
and origin rejection before writes. Project evidence tests cover
noninteractive refusal and a TTY-confirmed canonical record. Successful
attempt completion with evidence remains covered by the canonical outcomes
tests. A Firefox headless rehearsal on disposable data exercised intent
creation/linking, evidence recording, work creation, attempt start and
successful finish; it stubbed TTY confirmation and did not use representative
project data. See
[`docs/results/website_project_management_browser_rehearsal_2026-12-04.md`](results/website_project_management_browser_rehearsal_2026-12-04.md).

## Deliberately absent

- Workflow mutations beyond reviewed project intent/work operations, evidence
  recording, attempt start/finish/interruption, queued-work cancellation and
  gate decisions.
  Evidence and gate recording require the existing interactive typed terminal
  confirmation.
  Stopping work does not forcibly terminate an external worker process.
  Action preview does not apply host actions.
- A bounded task launcher, settings editing, graph building, index refresh,
  test execution, file cleanup and "Open in OpenCode" integration.
- Project membership, multi-user accounts, TLS,
  remote deployment hardening, static-file serving and a plugin API.
- A live-reloading or WebSocket transport; tabs fetch on demand.

These are gaps, not hidden behavior. The console is a local project workspace
over journal-backed reports with a bounded set of reviewed work mutations.

## Goal instruction map

The goal page's Overview has an "Instruction map" panel. It shows the goal's
map as a readable rendering, whether it is a proposal, confirmed or carried
forward, who recorded it, its digest, its checks and what changed. A
contributor confirms a pending proposal with "Confirm this map". The
confirmation is fenced to the goal's current revision and names the proposal's
digest. The route is `POST /api/instruction/confirm`, and follows the same role,
origin, CSRF, remote-write and audit rules as the other goal writes. Maps are set
from the command line with `ozagia instruction`. The schema, the storage and the
binding are in [`instruction_map.md`](instruction_map.md).

### Carried-forward maps

When a goal is revised and the new revision has no map, but an earlier revision
had a confirmed map, that map is carried forward to the new revision as a
proposal. A revision made on this site is recorded at once: the journal gets an
`instruction.map_set` proposal whose `derived_from` names the earlier revision
and digest. A revision made elsewhere has no record yet. The panel then shows
the map as "Carried forward", with what the goal revision changed since the
source revision (outcome, criteria, project, interpretation). Reading the panel
records nothing. "Confirm for this revision" records the offer and confirms it
in one request.

Until a carried map is confirmed:

- a run for that goal says in its text that no confirmed map applies to this
  revision, and names the previous map's digest; the run's binding has no map
  digest, the same as a goal with no map;
- a gate decision's preview says it binds to no map;
- `ozagia instruction show` reports the carried map and the command that
  confirms it.

### Checks before dispatch

Confirming a map runs the dispatch checks (`dispatch_check` in
`ozagia.core.instruction_map`). A **blocking** finding stops the confirmation.
The panel lists each finding and names the decision that resolves it: a
decision whose `conflicts_with` names the items in the finding. Warnings are
listed and do not stop anything. A run for a goal whose confirmed map has a
blocking finding is refused, which can only happen when the stored map changed
outside the normal path. `ozagia instruction check FILE` or `--goal ID` prints
the same findings, and exits 1 on a blocking finding.

The rules and their lexicon are in [`instruction_map.md`](instruction_map.md#checks-before-dispatch).

### Runs for a goal

A run started from a goal's Runs page (`/p/<project>/g/<goal>/run`, linked from
the goal's Overview) sends the goal's confirmed map after the person's message.
Follow-ups in the Run lens do not name the goal yet. The composer shows, as you type, how
many characters the map adds and the 8,000-character limit. A request whose
map and message together exceed the limit is refused before it is sent, with
both sizes. The one alternative offered is "Send without the map". It sends the
person's message alone, and the composer says so. The map is never trimmed or
dropped silently.

### Worker briefs

The coordinator's workers take the goal's confirmed map at dispatch. Each
worker's brief is its assignment's task, then the map's requirements. An
implementation worker may write only the map's write scope (or the narrower
paths it was given), and its edit permission is limited to those paths. A worker
whose given paths are wider than the map's write scope, or a map with a blocking
finding, does not start: its report line gives the reason, and no attempt is
admitted. Without a confirmed map, the brief is the assignment's task, as before.
When the revision has only a carried-forward proposal, the brief adds one line
saying no confirmed map applies to the revision. The proposal is not applied.
The map's digest is written to the worker's record in the coordinator's worker
directory. The journal does not record it. Roadmap-review and project-plan workers
do not get the map.

