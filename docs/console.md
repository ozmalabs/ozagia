# Local project console

For conversation-first work, run `ozagia agent` in a terminal. It opens a
full-screen workspace with a conversation, a composer, and a collapsible
scope sidebar. **Ctrl+P** opens commands, **Ctrl+J** adds a line to your message,
**Enter** sends, **Page Up/Down** scrolls, **Esc** stops an agent turn, and
**Ctrl+Q** quits. The scope sidebar hides on narrow terminals. Ask a question in the current
workspace, then use `/scope` to see the workspace, graph readiness, and any
recorded goal evidence. `/save` previews a standalone goal. `/projects` and
`/link PROJECT` let you organize that same goal under a project that shares its
journal. `/work` lists active goals; `/open GOAL` reopens one and reuses its
OpenCode conversation when a session was recorded. `/reference PROJECT`
attaches a tracker item ID, URL, and optional observed revision to a linked
goal. These references are local records and do not require credentials.

The conversation shows the coordinator's plan and concise report. OpenCode
tool output and full worker replies stay in worker sessions.
Use `/status` to see work, pending decisions, evidence and any recorded outcome
for the current revision of a saved goal. A backend turn ending does not
establish that the goal was achieved.

Enter a request directly (or use `/coordinate REQUEST`). The coordinator shows
its plan and starts eligible work automatically. Attempts are recorded in the
outcome journal, and required gates and active hard quota windows apply to
dispatch. The terminal can reserve `worker-steps` when a window uses that unit;
it defers under a cap it cannot enforce. A plan above its recorded steps forecast
or remaining allowance goes to a separate tool-free reviewer. The reviewer may
recommend a cheaper plan or approve the proposed work within the existing cap.
The coordinator journals the review and rechecks admission before dispatch.
Type `estimate` with a saved goal open
to view its comparable-run forecast without a model call when sufficient
evidence exists. Other estimates are labeled heuristic. Investigations use
read-only workers; implementation uses one local editing worker. **Ctrl+W** shows worker transcripts; **Tab**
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
project intents, append reviewed work, record operator-confirmed evidence,
start and finish attempts, and cancel queued work through the outcomes store.
Other views are read-only: the console does not edit repository files, run tests, apply host actions, build
the graph, call a model or make network requests.

```sh
PYTHONPATH=src python -m ozagia.console --root . --port 0 --open
```

Persist repositories for the project workspace with the owner-local
registry, then start the console normally:

```sh
PYTHONPATH=src python -m ozagia project add ozagia --name Ozagia --repository .
PYTHONPATH=src python -m ozagia project add ocelot --name Ocelot --repository ../ocelot
PYTHONPATH=src python -m ozagia.console --root . --port 0 --open
```

The registry lives under the owner's configured Ozagia state directory at
`projects/registry.json`. It stores project metadata only; project work remains
in each repository's outcomes journal. Use repeatable `--project` arguments
as a process-local override when needed. Each value is `ID|NAME|ROOT` with an optional
`|STATE_DIR`; relative roots are relative to the current working directory,
and relative state directories are relative to that repository:

```sh
PYTHONPATH=src python -m ozagia.console --root . --port 0 --open \
  --project 'ozagia|Ozagia|.' \
  --project 'ocelot|Ocelot|../ocelot'
```

The project ID must match the ID used by canonical outcomes project links.
If a registry exists, the console uses its active registrations, including an
empty set; if no registry exists, `--root` is shown as project `local` for a
first-run view. The console supports local project registration, metadata
updates, archive and restore; `--project` overrides disable registry controls.
The CLI supports `project list|history|add|update|archive|restore|export|import`;
metadata changes have a bounded local audit history. Exports omit workflow
history. Import prints a validation preview and writes only with `--apply`.
Imported repository paths must exist on the receiving host, so review and edit
paths in the JSON before applying a cross-machine import. Membership,
organization login, and multi-user authorization are not implemented.

The command prints a URL of the form:

```text
http://127.0.0.1:<port>/?token=<random-url-safe-token>
```

Ctrl-C stops the server. With `--open`, the default browser is asked to open
that exact URL. `--port 0` chooses an ephemeral port.

## Backup and recovery for local use

The console has no backup scheduler or restore command. For the initial
single-operator deployment, back up the owner state containing
`projects/registry.json` and each registered project's canonical
`outcomes/` directory. `OutcomeStore(root, state_dir=...).directory` is the
authoritative location for each outcomes store; a project may keep this state
outside its repository. Preserve directory permissions and the journal's
complete bytes. Keep backups outside the repositories and outside any state
directory being backed up.

Take a consistent filesystem copy only after stopping the console and any
other process that can write to those journals. Record the registry export,
the project IDs and resolved state paths with the backup. The registry export
is useful for review and migration, but it is metadata-only and is not a
backup of workflow state.

For recovery, stop writers, preserve the damaged state as a separate copy,
restore the chosen backup into the same owner and project state paths, then
validate each journal with `OutcomeStore(...).recover()`. Recovery truncates
only a torn final record; it rejects interior corruption and hash-chain
damage. Review `truncated_bytes` before accepting a recovered copy. Confirm
that the project registry loads, the project workspace shows expected journal
cursors and records, and a fresh backup can be read before resuming normal
work. This procedure has not yet been rehearsed end-to-end; it is not a tested
disaster-recovery guarantee.

For each restored project store, inspect first with
`ozagia outcomes recover --root PROJECT_ROOT [--state-dir STATE_DIR]`. This is
a read-only preview. After preserving the damaged copy and reviewing the
reported state, apply canonical torn-tail recovery with the same command plus
`--apply`. Re-run without `--apply` and confirm the tail is clean.

## Options

```text
python -m ozagia.console [--root ROOT] [--host 127.0.0.1] [--port 0]
                         [--token TOKEN] [--open] [--allow-remote]
                         [--project ID|NAME|ROOT[|STATE_DIR]]...
```

| Option | Meaning |
| --- | --- |
| `--root` | Repository root (default: the current git checkout). It must exist. |
| `--host` | Bind address (default `127.0.0.1`). Loopback is enforced unless overridden. |
| `--port` | Bind port (default `0`, an ephemeral port). |
| `--token` | Explicit token. The default is `secrets.token_urlsafe(32)`. |
| `--open` | Open the token URL in the default browser. |
| `--allow-remote` | Allow a non-loopback bind. It requires an explicit `--token`. |
| `--project` | Override the registry with one project for this process; repeat to show several repositories. An optional state directory overrides the repository's default outcomes location. |

Project registry commands:

```text
ozagia project list [--root OWNER_ROOT] [--include-archived]
ozagia project history [--root OWNER_ROOT] [--limit 50]
ozagia project add ID --name NAME --repository PATH [--state-dir PATH]
ozagia project update ID [--name NAME] [--repository PATH] [--state-dir PATH]
ozagia project archive ID
ozagia project restore ID
ozagia project export [--root OWNER_ROOT] > projects.json
ozagia project import --input projects.json [--apply] [--root OWNER_ROOT]
```

`GET` and `HEAD` are read-only. The `POST` routes are `/api/intent/create`,
`/api/decision/record`, `/api/evidence/record`, `/api/work/add`,
`/api/work/start`, `/api/work/finish`, `/api/work/cancel`, `/api/project-link`
and `/api/project-registry`; all require the token or cookie, a same-origin
`Origin`, and a loopback listener. Intent creation appends a canonical
`intent.submitted` record followed by a project link; both operations use
separate stable idempotency keys, so an interrupted link can be retried or
completed from the standalone-intents list. The work operation appends one work item through
`OutcomeStore.add_work` with the exact current intent revision, active project
link and idempotency key. A standalone intent can be linked to a registered
project through `OutcomeStore.link_project`; retries are idempotent. Stale
work revisions and invalid project links fail closed. Queued work can be
cancelled after review with a reason and exact work revision; the store checks
expected state and revision atomically. Running work remains behind existing
attempt interruption contracts. Starting and finishing use the canonical
attempt operations; each route verifies that the work item has an active link
to the selected project before calling the store. The project view only offers
start, finish and cancel controls for intents linked to that project. Success
requires same-intent current-revision evidence;
unresolved effects block successful finishing. A current required gate can
be reviewed and a decision requested from the project view; the server
delegates to `decide_gate` and blocks for the same exact `APPROVE <gate>` or
`REJECT <gate>` TTY confirmation used by the CLI. A noninteractive console
cannot record a decision. Evidence claims can be reviewed and recorded for a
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
that project.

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
| `/api/project-registry` | `core.project_registry` | Owner-local project metadata, recent audit history and presence/revision. `POST` accepts add, update, archive and restore operations in local single-operator mode. |
| `POST /api/intent/create` | `OutcomeStore.submit_intent`, `OutcomeStore.link_project` | Creates an intent with criteria and a project reference, then appends its active project link using a second idempotency key. A failed link leaves a visible standalone intent that can be linked on retry. |
| `POST /api/decision/record` | `core.outcomes.gates.decide_gate`, local TTY confirmation | Records a current linked intent's pending-gate decision after exact gate/revision review and the existing TTY phrase; terminal access is required. |
| `POST /api/evidence/record` | `OutcomeStore.record_evidence`, local TTY confirmation | Records an operator-supplied claim for a linked intent at its exact current revision after digest-bound terminal confirmation. It does not verify the referenced artifact. |
| `POST /api/work/add` | `OutcomeStore.add_work` | Appends one queued work item with an exact intent revision, active project-link ID and idempotency key. |
| `POST /api/work/start` | `OutcomeStore.start_attempt` | Starts an attempt against the exact revision; canonical prerequisite, quota, pin and study checks still apply. |
| `POST /api/work/finish` | `OutcomeStore.finish_attempt` | Requires a note; successful attempts require current-revision evidence and cannot finish through unresolved effects. |
| `POST /api/work/cancel` | `OutcomeStore.transition_work` | Cancels queued work with a required reason, exact work revision and atomic expected-state check. |
| `POST /api/project-link` | `OutcomeStore.link_project` | Links one existing intent in a registered repository to that project. The web flow confirms the exact intent and project before appending the link record. |
| `/api/status?top=N` | `core.status.status` | `N` is 0-50. |
| `/api/apertures` | `core.apertures.available_apertures` | Built-ins plus repository overrides. |
| `/api/view?aperture=ID&depth=N&node=ID` | `core.apertures.get_aperture`, `core.view.build_view` | Reads `<state>/graph.json`; a missing graph is `404`, not an empty view. |
| `/api/worktree?base=main` | `core.worktree.check` | Read-only git checks. |
| `/api/resources` | `core.resources.status` | Host memory, disk, load, pressure and history. |
| `/api/testing/plan?base=HEAD&head=REF&task=CLASS` | `core.testing.plan` | Selects tests; never executes them. |
| `/api/research?investigation=ID&view=VIEW` | `core.research_ui.load_state`, `build_research_view` | Views: `library`, `fetch`, `screening`, `evidence`, `consensus`, `citation`. |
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

The one HTML document at `/` is self-contained: inline CSS, inline JavaScript
and no external stylesheet, font, image, script or CDN. It has seven tabs:

- **Projects**: registered project summary, source journal state and cursor,
  project-linked and standalone intents, all current-revision work items,
  dependency readiness, and up to five attempt summaries per work item,
  blockers, decisions, and verified or pending evidence. Linked intents have
  a reviewed queued-work form that shows the exact revision, project link and
  selected same-intent dependencies before appending to the journal. Standalone
  intents can be linked to the current project. Each project card can create
  an intent with success criteria and link it to that project. Queued work can be started
  after confirmation. Running attempts can be finished with a note; success
  also requires current-revision evidence. Linked intents can record evidence
  claims after exact preview and TTY confirmation. Queued work can be cancelled after
  confirmation and a reason.
  Project administration can add, edit,
  archive and restore local registrations. Each repository is
  read independently; cursors are not globally ordered. Project metadata is
  loaded from the owner-local registry, with a command-line override; the
  intent creation/linking, evidence recording, work addition, attempt start/finish,
  queued-work cancellation and TTY-confirmed gate decisions are the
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

A non-loopback host such as `0.0.0.0` is refused unless both
`--allow-remote` and an explicit `--token` are supplied. Remote mode is not a
supported secure deployment: the console has no TLS, user accounts or
multi-user authorization. All mutation routes are disabled in remote mode and
require a same-origin request in loopback mode. Do not expose it to an
untrusted network. Use an SSH tunnel if a remote browser is needed.

Even on loopback, the token is a bearer credential. Treat the URL like a
password.

## Limits

| Limit | Value |
| --- | --- |
| Query string | 4 KiB; at most 32 parameters; names 64 characters; values 1 KiB. |
| Request target | 8 KiB. |
| Request body | Mutation JSON is capped at 16 KiB; other routes reject bodies. |
| Rate limit | 240 requests per 10 seconds per client, then `429` with `Retry-After`. |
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

Existing tests cover token and cookie authentication, unauthorized and
traversal responses, same-origin enforcement, read API paths, missing graph
and investigation errors, CORS absence, request/query limits, shutdown, and
the CLI. The project workflow suite also covers idempotent intent creation,
project linking, TTY-confirmed gate decisions, work start/fail/cancel,
cross-project scope refusal and stale-revision refusal, plus authentication
and origin rejection before writes. Project evidence tests cover
noninteractive refusal and a TTY-confirmed canonical record. Successful
attempt completion with evidence remains covered by the canonical outcomes
tests; a full browser-driven workflow has not been rehearsed.

## Deliberately absent

- Workflow mutations beyond reviewed project intent/work operations, evidence
  recording, attempt start/finish, queued-work cancellation and gate decisions.
  Evidence and gate recording require the existing interactive typed terminal
  confirmation.
  Action preview does not apply host actions.
- A bounded task launcher, settings editing, graph building, index refresh,
  test execution, file cleanup and "Open in OpenCode" integration.
- Project membership, multi-user accounts, TLS,
  remote deployment hardening, static-file serving and a plugin API.
- A live-reloading or WebSocket transport; tabs fetch on demand.

These are gaps, not hidden behavior. The console is a local project workspace
over journal-backed reports with a bounded set of reviewed work mutations.
