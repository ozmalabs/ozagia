# Local project console

`python -m ozagia.console` serves a local project workspace over registered
repositories and their canonical outcomes journals. It can append a reviewed
project work item through the outcomes store. Other views are read-only: the
console does not edit repository files, run tests, apply host actions, build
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

`GET` and `HEAD` are read-only. The `POST` routes are `/api/work/add` and
`/api/project-registry`; both require the token or cookie, a same-origin
`Origin`, and a loopback listener. The work operation appends one work item through
`OutcomeStore.add_work` with the exact current intent revision, active project
link and idempotency key. Stale revisions and invalid project links fail
closed. Registry operations edit owner-local project metadata and are recorded
in its bounded audit history. The registry actor label is local-operator
metadata, not an authenticated user identity. `PUT`, `PATCH`, `DELETE` and
`OPTIONS` get `405`.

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
| `/api/projects?project_id=ID&limit=N` | `core.outcomes.project_workspace.project_workspace` | Journal-backed linked and standalone intent rows for registered repositories. Bounded to 100 intents per project by default; each source reports its own journal state, cursor and read time. |
| `/api/project-registry` | `core.project_registry` | Owner-local project metadata, recent audit history and presence/revision. `POST` accepts add, update, archive and restore operations in local single-operator mode. |
| `POST /api/work/add` | `OutcomeStore.add_work` | Appends one queued work item with an exact intent revision, active project-link ID and idempotency key. |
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
  project-linked and standalone intents, work and dependencies, attempts,
  blockers, decisions, and verified or pending evidence. Linked intents have
  a reviewed queued-work form that shows the exact revision and project link
  before appending to the journal. Project administration can add, edit,
  archive and restore local registrations. Each repository is
  read independently; cursors are not globally ordered. Project metadata is
  loaded from the owner-local registry, with a command-line override; the
  work-add form is the only workflow mutation currently exposed by the web UI.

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
- writes workflow state except through the explicitly reviewed outcomes work-add operation;
- creates state as a side effect of a read (work-add may initialize the journal);
- builds, refreshes or edits the graph;
- starts, stops or signals a daemon, service, tunnel or job;
- runs tests or applies an action;
- calls a model, installs packages or makes a network request;
- serves arbitrary files from the repository or filesystem.

It reads existing graph, status, worktree, resource, ledger, research, action
and outcomes state. The project workspace uses canonical journal views and
does not create missing journals. Read endpoints do not create `.ozagia/`; the
explicit work-add operation creates or appends only through `OutcomeStore`.

## Loopback and remote warning

The default and only recommended mode is loopback:

```sh
python -m ozagia.console --root . --port 0
```

A non-loopback host such as `0.0.0.0` is refused unless both
`--allow-remote` and an explicit `--token` are supplied. Remote mode is not a
supported secure deployment: the console has no TLS, user accounts or
multi-user authorization. Work mutations are disabled in remote mode and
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
traversal responses, read API paths, missing graph and investigation errors,
CORS absence, request/query limits, shutdown, and the CLI. The work-add web
operation is a newer surface and still needs dedicated security and journal
integration verification.

## Deliberately absent

- Mutations beyond reviewed project work addition. Decision recording remains
  on the existing gate-specific CLI path, which requires an interactive typed
  confirmation. Action preview does not apply host actions.
- A bounded task launcher, settings editing, graph building, index refresh,
  test execution, file cleanup and "Open in OpenCode" integration.
- Web-based project administration, membership, multi-user accounts, TLS,
  remote deployment hardening, static-file serving and a plugin API.
- A live-reloading or WebSocket transport; tabs fetch on demand.

These are gaps, not hidden behavior. The console is a local project workspace
over journal-backed reports with one deliberately narrow work mutation.
