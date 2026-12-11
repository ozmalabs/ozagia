# R5 task report: the Run lens

Date: 2026-12-11. Branch `r5-run-lens`, worktree `.worktrees/r5`. Nothing is
committed. No live model call was made and the real agent service socket was
never connected to. Tests use a temporary socket with the real protocol-1
service and a scripted, time-bounded fake workflow.

## What was built

An authorized bridge from the site to the owner's agent service. The site can
start a run, watch its output live over Server-Sent Events, send a follow-up
to a run it started, and cancel a running run. The console enables it only
with `--agent-service PATH`. The console never starts the service.

## Files

| File | Change |
| --- | --- |
| `src/ozagia/core/agent_bridge.py` | New (stdlib plus the existing harness modules). Socket client, service checks, project mapping, the session ownership map, the one visibility rule, submit, cancel, bounded rendering, the SSE event generator, stream slots. |
| `src/ozagia/console.py` | `--agent-service` flag and `create_server`/`serve` parameter; `ConsoleState.agent_bridge`; `ConsoleServer.stop_streams` (set on `shutdown`/`server_close`); GET routes `/api/runs`, `/api/runs/session`, `/api/runs/events`; POST routes `/api/runs/submit`, `/api/runs/cancel` through the existing write path; `_stream_run` (SSE writer); audit `run` facts. |
| `src/ozagia/harness/agent_service.py` | **Not changed.** Protocol stays 1. |
| `src/ozagia/core/outcomes/**` | **Not changed.** |
| `src/ozagia/console_web/**` | Rebuilt (`index-BCiNkxJc.js`, `index-Db0CAQm3.css` replace the previous hashed files). `verify-build` passes. |
| `web/src/lib/runs.ts` | New. Pure helpers: labels, tones, unavailable copy, request and timeout rules, error copy. |
| `web/src/lib/run-stream.ts` | New. `watchRun`: EventSource with polling fallback; reports only changed views. |
| `web/src/lib/run-api.ts` | New. `loadRuns`, `startRun`, `cancelRun`. |
| `web/src/lib/types.ts` | Run types appended. |
| `web/src/lib/routes.ts` | `/runs`, `/runs/:session`; section `runs`. |
| `web/src/components/Rail.svelte`, `web/src/App.svelte` | Runs rail entry; route branches; "Go to Runs" palette command. |
| `web/src/routes/Runs.svelte` | New. Service status, unavailable states, Start a run composer, run list. |
| `web/src/routes/Run.svelte` | New. Status, folded Plan, Worklog (Project and Agents tabs), request list, Send, Cancel, live updates. |
| `web/tests/runs.test.ts` | New. 15 unit tests. |
| `web/e2e/runs.spec.ts`, `web/e2e/runs-disconnected.spec.ts` | New. Browser tests. |
| `web/e2e/serve_run_fixture.py`, `web/e2e/fake_agent_service.py` | New. Fixture console with a fake agent service on a temporary socket. |
| `web/e2e/playwright.config.ts` | Adds the run fixture (port + 2) and the `firefox-run` project. |
| `tests/agent_harness.py` | New. Shared fixtures: real protocol-1 service on a temporary socket, scripted workflow. |
| `tests/conftest.py` | Registers the two fixtures (one import line). |
| `tests/test_agent_bridge.py` | New. 71 tests. |
| `tests/test_console_runs.py` | New. 19 tests. |
| `docs/console.md` | Run lens section, flag, endpoints, limits. |
| `docs/results/2026-12-11_r5_task_report.md` | This report. |

`REPO_SHAPE.md` was not regenerated. No capability catalogue entry was added;
`tests/test_capabilities.py` does not enumerate modules.

## Endpoints

All errors use the console's envelope `{"ok": false, "error": {"code", "message"}}`.

**`GET /api/runs`** (viewer on the project; any signed-in principal otherwise
gets `403 forbidden`)

```json
{"schema": "ozagia.console.runs.v1", "available": true, "reason": null, "message": null,
 "project": {"id": "fixture", "name": "Fixture project"}, "role": "contributor",
 "can_start": true, "can_control_others": false,
 "service": {"release": "1.2.0", "draining": false, "busy": true, "active_session": "…or null"},
 "limits": {"request_max": 8000, "timeout_default_s": 1800, "timeout_max_s": 3600, "submits_per_hour": 6},
 "runs": [{"session": "32 hex", "state": "running", "title": "first request", "owner_session": false,
           "started_by": "Alice or null", "mine": true, "busy": true, "updated_at": 1786…,
           "controls": {"continue": false, "cancel": true}}],
 "runs_truncated": false}
```

When unavailable: `available: false` and `reason` one of `not_configured`,
`socket_missing`, `refused`, `protocol`, `root_mismatch`, `no_project`,
`ambiguous_project`, `timeout`, `malformed`, `service_error`.

**`GET /api/runs/session?id=RUN`** → `ozagia.console.run.v1`: `session`,
`state` (`running`, `finished`, `failed`, `interrupted`, `unknown`), `busy`,
`project`, `started_by` (`{label, mine}` or null), `owner_session`, `turns`
(`{at, by, mine, length, sha256}`), `controls` (`{continue, cancel}`), `goal`
(`{intent_id, state, label}`), `status` (`coordinator`, `phase`,
`active_agent`, `active_workers`, `totals`), `plan`, `project_status`,
`messages` (`{role, text}`), `agents` (`{id, title, status, detail, role, calls,
edits, changes}`).

**`GET /api/runs/events?id=RUN`** → `text/event-stream`:

```text
event: snapshot
data: {…the same view as /api/runs/session…}

: heartbeat

event: problem
data: {"code":"agent_service_unavailable","reason":"timeout"}

event: end
data: {"reason":"turn_finished","state":"finished"}
```

`end` reasons: `turn_finished`, `access_ended`, `not_found`, `server_stopping`.
The stream closes after 10 minutes without an `end`; `EventSource` reconnects.

**`POST /api/runs/submit`**
`{"request": "…", "idempotency_key": "…", "session": "optional RUN", "timeout_seconds": 1800}`
→ `201` `{"schema": "ozagia.console.run_submit.v1", "session": "RUN", "state": "running", "replayed": false, "timeout_seconds": 1800}`

**`POST /api/runs/cancel`** `{"session": "RUN"}` → `201`
`{"schema": "ozagia.console.run_cancel.v1", "session": "RUN", "cancelled": true}`

Error codes: `agent_service_not_connected` (404, no flag), `run_not_visible`
(403), `run_not_found` (404), `forbidden` (403), `agent_busy` (409),
`agent_draining` (409), `run_not_active` (409), `idempotency_conflict` (409),
`rate_limited` (429, `Retry-After`), `too_many_streams` (429, `Retry-After: 5`),
`agent_service_unavailable` (503), `session_map_unavailable` /
`session_map_full` (503), `invalid_run_request` / `invalid_run_session` (400).

## TUI to site mapping

Source: `terminal_screen.py` for a service session (`service_snapshot`, the
Status pane, the Worklog tabs).

| TUI | Site |
| --- | --- |
| Goal line under the title | Header line `Goal: …` from `goal.label` |
| `COORDINATOR · Working/Waiting/Idle · N active` | Status line, same wording |
| Phase line | `status.phase` while the turn runs |
| Active agent line and `title — detail` | Status; `agentLine` |
| `Agent totals · calls · edits` | Status, when no agent is running |
| Plan folded (`PLAN Ctrl+O`), `Blocked:`, assignments, follow-up | Closed `details` element; same content |
| Worklog Project tab: messages without `Backend`, `Ozagia`, `Tool report`, `Turn result`, `Task activity`; hides `Agent-reported changes` and plan messages once a plan exists | Worklog Project tab, same filter |
| `Project status:` line | Project tab |
| Worklog Agents tab: title · status, role, calls · edits · detail, last three edit reports | Agents tab |
| Esc Stop | Cancel run (when allowed) |
| Not in the TUI | Request list: who sent each turn, when, length, short SHA-256 |

Not shown: worker transcripts (Ctrl+W), worker session IDs, the TUI's
"Stopping the current work" phase (the site shows "Stopping…" only after it
asks to cancel).

## Roles

Applies to the project whose root is the service's workspace. The Run lens
needs at least a viewer grant. System access alone does not grant a project role.

| Action | Own run (started from the site by you) | Another's run, or an owner session (started in the TUI) | Local token console |
| --- | --- | --- | --- |
| Service status and busy/idle | viewer | viewer | yes |
| See the run list | contributor | owner or system | yes |
| See contents and live output | contributor | owner or system | yes |
| Start a new run | contributor | n/a | yes |
| Send to a finished run | contributor | owner or system | yes |
| Cancel a running run | contributor | owner or system | yes |

Draining, resume, stop and mesh are not exposed.

## Decisions where the brief was silent

1. **Ownership store.** `<owner state>/access/agent_sessions.json`, with a
   `.agent_sessions.lock` file, `flock` plus a process lock, and atomic
   replacement. Reads refuse symlinks (`O_NOFOLLOW`), and group- or
   other-readable files. Each entry holds the creator (issuer and subject, or
   `local`/`local-token` in token mode), the project, times and turns. Turns
   hold the sender's label, time, length, text SHA-256 and an idempotency-key
   digest. The text is never stored.
2. **Entry written after acceptance.** The entry is written only after the
   service accepts the run, so a refusal leaves the file unchanged. An
   ambiguous answer (timeout) keeps the turn, so a retry with the same key
   replays it. Replays do not start a second run.
3. **Continuing an owner session** records a turn but leaves the run as an
   owner session (no creator). A TUI run therefore never becomes "yours" by
   being continued.
4. **Eviction** at 2,000 entries removes the oldest entry that is not the
   running turn. That run becomes an owner session. The map refuses new runs
   only when it is full and the running turn is its only entry.
5. **Listing reads record files.** Protocol 1 has no list operation. For the run
   list only, the bridge reads `agent-service/<id>.json` read-only from the
   service's directory (`O_NOFOLLOW`, regular files, at most 1 MiB, root
   checked). Details still come over the socket. Adding a list op to the
   service would fix this, but the brief said to prefer no service change.
6. **Rate limit** counts recorded turns, so refused submits and replays do not
   count.
7. **Idempotency key is required** on submit. The window is 10 minutes per
   principal and key. A different text under the same key is `409`.
8. **Viewers see no contents.** They see busy/idle only. Owners see the run
   list, including other principals' runs.
9. **Stream event names.** The SSE error event is `problem`, not `error`, so it
   does not collide with the browser's own `EventSource` error event.
10. **Outcomes in the audit.** Refusals made by the console's own checks have no
    `outcome`. Refusals from the service do. `run.request_length` and
    `request_sha256` are present once the request has passed validation.
11. **Constants beyond the brief.** These bound the implementation and are not
    tuning choices: `MAX_TURNS=20` per entry, `MAP_BYTES=16 MiB`,
    `RPC_TIMEOUT_S=2.0` for each service call, `LIST_LIMIT=50` runs,
    `RECORD_MAX_BYTES=1 MiB`, `MESSAGE_MAX=2000`, `TITLE_MAX=120`,
    `WORKER_LIMIT=50`, `CHANGE_LIMIT=3`. Web: list refresh 5 s, fallback poll
    2 s, and `TIMEOUT_MAX` taken from the server.
12. **Session map concurrency.** Submit holds the map lock across the service
    call (at most 2 s), which serializes submits in this console. Reads do not
    lock.

## Tests

Commands and last lines (run in the worktree).

- `.venv/bin/python -m pytest -q --deselect tests/test_eval_resumption.py --deselect tests/test_repo_shape.py`
  → `1 failed, 8927 passed, 60 skipped, 98 deselected, 8 warnings in 961.51s`.
  The one failure, `tests/test_harness_opencode.py::test_sigint_to_the_harness_tears_everything_down`,
  is not in R5's code path. It also failed in the first baseline run, which I
  started before writing any code, and it passes alone (`1 passed in 1.10s`).
  It times out only under full-suite load.
- New tests: `tests/test_agent_bridge.py` 71; `tests/test_console_runs.py` 19.
- `.venv/bin/ruff check src tests` → `All checks passed!`
- `npm --prefix web run check` → `svelte-check found 0 errors and 0 warnings`
- `npm --prefix web run test` → `Tests 131 passed (131)` (`runs.test.ts`: 15)
- `npm --prefix web run build` → `built in 1.25s`
- `npm --prefix web run verify-build` → `committed build matches a fresh build (5 files)`
- `npm --prefix web run e2e` → `65 passed (44.6s)`. Run specs: 5 on `firefox-run`,
  3 on `firefox` (disconnected).

What the tests cover:

- **Availability:** missing socket, refused connection, wrong protocol, wrong
  root, no matching project, ambiguous project, running service.
- **Roles:** each row of the table, for own, other and owner sessions, for
  viewer, contributor, approver, owner, system and the token console.
- **Submit:** invalid fields (11 cases), ownership and rollback, busy, draining,
  continuing own, others' and owner sessions, idempotency (replay, conflict,
  other principal, expiry), rate limit with `Retry-After`, a failed turn.
- **Cancel:** rules, the active-only check, interrupted state.
- **Rendering:** the TUI mapping, bounds on text and lists, malformed activity
  skipped.
- **Live output:** changes only, heartbeat, end on finish, revoked grant ends the
  stream, server stop ends it, the stream cap, outage reported as `problem`,
  stream slots (4 per principal, 32 total).
- **Map:** file mode and symlink refusal, malformed and world-readable
  refusal, eviction order, full map, a failed transaction leaves the file unchanged.
- **Over HTTP:** flag refused with `--public-read-only`; empty socket path
  refused; CLI default off; no-flag `404`s and the not-configured payload;
  token-mode run, cancel and live stream; content type, cache and buffering
  headers; per-principal stream cap `429`; shutdown ends streams and frees
  slots; no-grant `403`; roles over HTTP; CSRF, origin and
  `--allow-remote-writes`; audit line with session and hash and no text;
  revoked grant and sign-out end a live stream.
- **Web unit:** labels, unavailable copy, request and timeout rules, error copy,
  routes, the stream client (changed-only, end, reconnect, fallback polling).
- **Browser (Firefox):** start, live update, finish, continue; Agents tab;
  cancel to interrupted; busy refusal with its reason; axe WCAG 2.2 AA on the
  list and a run page; not-connected states; rail link.

## Risks

- **Listing depends on the service directory.** The hosted container must see
  `<state>/agent-service/` (the socket and the record files). The map needs
  `<state>/access/` to be writable there. The supervisor's mount must include both.
- **Polling load.** Each open stream calls the service twice per 0.5 s. Thirty-two
  streams is about 128 connections a second to a single-threaded-per-connection
  Unix socket server. Load tests were not run.
- **Thread use.** Each open stream holds a server thread. The per-principal and
  total caps bound this.
- **Sensitive text.** Request text is in the service's own records, as before,
  and is visible to anyone the Run lens shows the run to: contributors on their
  own runs, owners and system access on others'. The audit log has no text. The
  turn record has no text.
- **Identity labels.** The sender label is the IdP display name when present,
  otherwise the subject. The label appears in run lists to owners and in turn
  records. It is not an email address.
- **Eviction** of finished runs happens after 2,000 entries, turning them into
  owner sessions. Unlikely at current volumes.
- **Build size.** The committed JS grew from 177 KB to 199 KB (gzip 67 KB).
- **Flaky harness test.** `test_sigint_to_the_harness_tears_everything_down`
  fails under full-suite load. It predates R5.

## Not done

- **Attention entries** for finished or failed runs (the Aware entry in the
  design). The list page refreshes every five seconds, and the rail has no
  badge for runs. This is a follow-up.
- **Worker transcripts** (Ctrl+W) and the TUI's "Stopping the current work" phase.
- **Keyboard tabs.** The Worklog tabs use Tab and Enter, not the arrow-key
  pattern.
- **Draining and session-not-visible states** are covered by Python tests and
  the page copy, but not by a browser test.
- **Chromium** e2e was not run (the headless shell crashes on this host, as noted
  in the R0 checkpoint).
- **Real service and real model:** not exercised. No live agent run was started.
- **Deployment:** `--agent-service` is not enabled on `ozagia.hrdwrbob.net`. That
  is the supervisor's change in `~/code/setup`.

## Open questions

1. Should system access alone open the Run lens without a project grant? The
   current rule says no, which follows how every other project view works.
2. Is reading `agent-service/*.json` for the list acceptable, or should R5 add
   an additive `sessions` op to protocol 1 in a follow-up (old clients would
   simply not use it)?
3. Should the Aware entry for finished runs be built now, with the Stream A
   attention contract, or after R5 is reviewed?

## Second pass: configurable run authority

Date: 2026-12-11. Same worktree and branch, still uncommitted. No live model call
was made, and the real agent service socket was never used. Owner direction: no
single answer for who may start runs. Each project chooses, the default is one
person, and switching to a team is one command or one choice in the editor.

### Files

| File | Change |
| --- | --- |
| `src/ozagia/core/gate_policy.py` | Policy v1 gains an optional `runs` object (`RunPolicy`), `RUN_PRESETS`, `RUN_PRESET_TEXT`, run validation, and the loosening rule in `required_level`. |
| `src/ozagia/core/run_requests.py` | New. The run-request store: a private file, locked with a process lock and `flock` (waits at most `LOCK_WAIT_S`), atomic writes, 24 h expiry, idempotency per requester. |
| `src/ozagia/core/agent_bridge.py` | Rewritten around the policy: `plan_start`, `preview`, `submit` (direct or request), `decide`, `cancel_request`, `requests`, `attention_items`, `overview` with the policy. Review fixes (a)–(j) in the same file. |
| `src/ozagia/core/attention.py` | `inbox(..., extra_occurrences, extra_titles)`; run requests are decision-rank items (`kind: run_request`). |
| `src/ozagia/console.py` | Routes `/api/runs/preview`, `/api/runs/requests` (GET), `/api/runs/requests/decide`, `/api/runs/requests/cancel`; assurance checks for runs (`_verify_run_assurance`); body limit `MAX_RUN_BODY` (128 KiB) for `/api/runs/*`; audit fields; attention hook. |
| `src/ozagia/access_cli.py` | `policy set` run flags, `policy show` run line, the grant hint. |
| `pyproject.toml` | Registers the `runs_default` pytest marker. |
| `tests/agent_harness.py` | The `service` fixture records the `open` preset unless a test is marked `runs_default`; `submit` passes the digest the policy requires. |
| `tests/test_console_runs.py` | Signed-in success paths preview first and echo the digest (`start_signed`). |
| `tests/test_gate_policy_runs.py` | New, 32 tests. |
| `tests/test_agent_bridge_policy.py` | New, 43 tests. |
| `tests/test_console_run_policy.py` | New, 19 tests, including physical approval with the software key. |
| `web/src/lib/types.ts`, `run-api.ts`, `run-policy.ts`, `run-copy.ts`, `assurance.ts` | Types, API calls, presets and the one-sentence copy, end reasons and owner labels, the `run` park kinds. |
| `web/src/routes/Runs.svelte` | Preview then start (one click at Confirm), "Send for approval", the policy line, "Waiting for your decision" (approve or reject), "Your requests" (cancel). |
| `web/src/routes/Run.svelte`, `web/src/lib/run-stream.ts` | End reasons shown as written, `server_stopping` restarts the watch, owner labels, approver on each request. |
| `web/src/components/ops/GatePolicy.svelte` | Runs section: three preset radios that fill the four fields, the four fields, one sentence for the effect, and the runs line in the dialog. |
| `web/src/components/InboxItem.svelte` | `run_request` items: "Decide" links to the Runs page. |
| `web/tests/run-policy.test.ts` | New, 7 tests. `web/tests/runs.test.ts` updated for `owner_known` and the end state. |
| `web/e2e/serve_signed_run_fixture.py` | New: signed-in console with a fake agent service; `--runs-preset` records a policy first. |
| `web/e2e/runs-policy.spec.ts`, `signed-runs.spec.ts`, `signed-runs-team.spec.ts` | New browser tests (see Tests). `web/e2e/playwright.config.ts` adds two servers and three projects. |
| `docs/console.md` | New section "Who may run agents"; roles, ownership, audit, limits and "What a run may do" updated. |

`REPO_SHAPE.md` was not regenerated. The committed bundle was rebuilt and
`verify-build` passes.

### Policy shape

Journal lines have the same chain and reference copy as before. `runs` is
written only when a field differs from its default, so lines written before
this change keep their hashes.

```json
"policy": {"decision": "confirm", "evidence": "confirm", "gates": {},
           "runs": {"start": "contributor", "approval": "approver",
                    "level": "physical", "quota_required": true}}
```

| Field | Values | Default | Meaning |
| --- | --- | --- | --- |
| `start` | `owner`, `approver`, `contributor` | `owner` | Lowest role that may start or continue a run from the site. System access does not substitute. |
| `approval` | `none`, `approver` | `none` | `approver`: a start waits as a request, and an approver other than the requester decides it. |
| `level` | `confirm`, `reauthenticate`, `physical` | `confirm` | Assurance the starter (approval `none`) or the approver must meet. `automatic` and `terminal` are refused for runs. |
| `quota_required` | true, false | false | Refuse site runs unless `active_hard_window_ids` reports a window for the project's journal. An unreadable quota record refuses too. |

### Presets

| Preset | `start` | `approval` | `level` | `quota_required` | What it means |
| --- | --- | --- | --- | --- | --- |
| `single-user` (default) | owner | none | confirm | false | One person runs the project. The owner starts a run in one click. |
| `team` | contributor | approver | confirm | false | Contributors send requests; an approver other than the requester approves each one. |
| `open` | contributor | none | confirm | false | Any contributor starts a run directly, with a Confirm click. |

Presets only write the fields. Field flags override a preset, and any
combination is valid. `contributor` + `physical` + quota is a normal policy.

### Required assurance for a change

`gate_policy.required_level(old, new)` keeps its existing rules for decisions,
evidence and gate overrides, then adds the run rule.

- A run change that loosens any field needs at least `reauthenticate`, or the
  stricter of the old and new run level if that is higher. A field loosens when
  `start` moves to a lower role, `approval` drops from `approver` to `none`,
  `level` drops, or `quota_required` goes from true to false.
- A run change that only tightens needs `confirm`.
- An empty change needs `confirm`, as before.

The CLI records every change at terminal assurance (typed phrase), so it always
meets the level. The site's preview shows the level a change needs.

### Endpoints

All errors keep the envelope `{"ok": false, "error": {"code", "message"}}`.
Each run route is also subject to the usual CSRF, origin, signed-in and
`--allow-remote-writes` checks.

**`POST /api/runs/preview`** (not audited) takes `request`, `idempotency_key`,
optional `timeout_seconds` and `session`. It answers `200` even when the start is
refused:

```json
{"schema": "ozagia.console.run_preview.v1", "available": true, "reason": null,
 "level": "confirm", "binding_digest": "64 hex", "policy_version": "proj.v1",
 "approval": "none", "requires": "starter", "reauth_ready": false}
```

`requires` is `starter` (send it at `level`), `approver` (it waits for an
approver), or `nobody` (the local token console, which has no policy). When
`available` is false, `reason` is an error code and `message` says why.

The binding digest is the SHA-256 of the canonical JSON of
`{"kind": "run_start", "project_id", "session": id or "new", "request_sha256",
"timeout_seconds", "runs_policy_version"}`.

**`POST /api/runs/submit`** takes the existing fields and, for a direct start by a
named principal, `binding_digest` (the preview's digest) and
`assurance_policy_version`. Under `confirm` the digest is the confirmation.
Under `reauthenticate` the single-use grant for the digest is spent. Under
`physical` the body also carries `webauthn` (the assertion over the digest),
which is accepted only at that level.

- Direct start: `201` with `ozagia.console.run_submit.v1`. It adds
  `recorded: false` and a message when the service accepted the run but the owner
  could not be written.
- Under approval `approver`: `201` with `ozagia.console.run_request_created.v1`
  and a `request` object. Nothing is sent to the service.

**`GET /api/runs/requests`** lists pending requests for approvers, and the
requester's own requests in any status. Each row has `id`, `status`, `requester`
(`label`, `mine`), `text`, `text_sha256`, `timeout_seconds`, `session`,
`created_at`, `expires_at`, `decided_by`, `run_session`, `policy_version`,
`can_decide` and `can_cancel`. For a pending request an approver also gets
`level`, `binding_digest` and `policy_current`.

**`POST /api/runs/requests/decide`** takes `id`, `decision` (`approve` or
`reject`), `binding_digest` (from the list) and, at physical level, `webauthn`.
It answers `201` with `ozagia.console.run_decision.v1`: `status` (`approved` or
`rejected`), `run_session`, `recorded`, `requester`.

**`POST /api/runs/requests/cancel`** takes `id`, by the requester only. It answers
`201` with `ozagia.console.run_request_cancel.v1`.

**`GET /api/runs`** adds `policy` (`version`, `start`, `approval`, `level`,
`quota_required`, `can_start`, `local`, `summary`), `can_start` (from the policy),
`can_approve`, and per run `owner_known`. **`GET /api/attention`** includes
pending requests for approvers as `kind: run_request`, rank 1 (decision).

Error codes added or changed:

| Code | Status | When |
| --- | --- | --- |
| `forbidden` | 403 | The caller lacks the start role (the message names the roles that may start), or an approver role for a decision. |
| `assurance_required` | 403 | A governed start or decision came without the digest the preview showed. |
| `stale_assurance` | 409 | The digest does not match the run as it is now (text, session, timeout or policy changed). |
| `reauthentication_required` | 403 | `reauthenticate` with no grant for this digest. The page parks the run and sends the person to sign in. |
| `no_security_key`, `physical_*`, `webauthn_*` | 403 | `physical` without a registered key, or a bad assertion. |
| `unexpected_webauthn` | 400 | `webauthn` sent at a level below physical. |
| `owner_command_refused` | 403 | A slash command other than `/coordinate` from a principal who is not the owner. |
| `quota_window_required` | 409 | `quota_required` with no active window. |
| `quota_unavailable` | 503 | The quota record cannot be read while `quota_required` is set. |
| `gate_policy_unavailable` | 503 | The gate policy cannot be verified, so runs are paused. |
| `self_approval_refused` | 403 | An approver deciding their own request. |
| `run_request_not_found` | 404 | No such request in this project. |
| `run_request_closed` | 409 | The request is no longer pending (decided, cancelled, expired or unconfirmed). |
| `run_request_not_yours` | 403 | Cancelling someone else's request. |
| `run_policy_changed` | 409 | The policy changed after the request was made. Reject it and ask again. |
| `agent_busy` | 409 | An approval met a busy service. The request stays pending. |
| `session_map_unavailable`, `run_requests_unavailable` | 503 | A record lock was busy for longer than `LOCK_WAIT_S`, or a record could not be read. |
| `run_requests_full` | 503 | Every stored request is pending and the store is at 500. |

Audit lines (`/api/runs/submit`, `/api/runs/requests/decide`,
`/api/runs/requests/cancel`) carry a `run` object with `outcome`, `approval`,
`level`, `policy_version`, `binding_digest`, `request_id`, `decision`,
`session`, `request_length` and `request_sha256`, and never the text.
Outcomes: `started`, `continued`, `replayed`, `refused`, `unconfirmed`,
`started_unrecorded`, `requested`, `request_replayed`, `approved`, `rejected`,
`cancelled`, `not_active`. A refusal before a plan exists is logged with its
status only.

### CLI

```bash
ozagia access policy set --project P --runs-preset team
ozagia access policy set --project P --runs-start contributor --runs-approval none \
    --runs-level physical --runs-quota-required
ozagia access policy set --project P --no-runs-quota-required
ozagia access policy show --project P        # ... runs: start=... approval=... level=... quota_required=...
ozagia access grant --issuer ... --subject ... --project P --role contributor
```

After a grant that gives a second principal access to a project still on
`single-user`, the grant prints one line, for example
`Runs on P still start only from the owner. To let a team send runs for approval, run: ozagia access policy set --project P --runs-preset team --root R`.
Nothing changes automatically. The hint stops once runs are not single-user.

### Site

The gate assurance editor has a "Who may start runs" group. Three radio buttons
fill the four fields, and each field has its own sentence. The line under the
fields states the effect, for example "Contributors and above may start runs;
an approver other than the requester decides each run at the Confirm level."
The dialog shows the run change and its required level like any other change.
The Runs page shows the policy summary from the server, and the composer
previews before it sends.

### Decisions where the brief was silent

1. **Journal shape.** `runs` is omitted when it holds the defaults, so journal
   lines without it keep their hashes. A line that writes the defaults
   explicitly is refused as non-canonical.
2. **Mixed changes.** A change that loosens one run field and tightens another
   counts as loosening. Moving team to single-user drops `approval` and tightens
   `start`, so it needs `reauthenticate`.
3. **Reject needs the level.** The brief said "approve or reject … at level", so
   rejecting also needs the decision's assurance. The site asks the same way.
4. **`unconfirmed` status.** An approval whose service answer timed out keeps
   its run and closes the request as `unconfirmed`. The brief listed five
   statuses. Without this status a second approval could start a second run.
5. **Busy approval** leaves the request pending, as the brief said.
6. **Replay keys.** An approved request uses `request-<id>` as its replay key,
   so two identical requests from one requester never replay each other. A test
   covers this; the first version of the code had the bug.
7. **Start role for continuing.** Continuing a run needs the start role, and also
   the existing ownership rule (own runs, or owner or system access for others').
8. **The requester's role is not re-checked at decision time.** Their role was
   checked when they asked. The approver decides on what they see.
9. **The local token console** is the single user. It is not governed, and it
   needs no assurance step. Its decisions still check the digest the console
   computed, so a stale request cannot be approved.
10. **Commands from the site.** Plain text and `/coordinate` are open to the start
    role. Every other slash command, including ones not named in the review, is
    owner-only.
11. **Eviction** (review item c). The map evicts the oldest finished entry of the
    principal with the most entries. A byte cap of 16 MiB is checked before the
    service is called, so a refusal does not come after acceptance. An evicted run
    is labelled "owner of this run unknown — older than the run history" when its
    record is older than `history_floor`, which the map keeps per eviction.
12. **Stream cap under pressure** (review item j). Each principal gets 4 streams.
    Once 16 of 32 are open, each principal gets 2. Map parses are cached by inode,
    size and mtime. The shared poll across streams is not built (see Not done).
13. **Time limit.** A stream that reaches its 10-minute limit now sends a
    `problem` event (`time_limit`) before closing, so the page says it is
    reconnecting. Before, it closed silently.
14. **Constants added.** `LOCK_WAIT_S` = 2 s (the same budget as the service call).
    `MAX_RUN_BODY` = 128 KiB: a non-BMP character escaped as JSON takes 12 bytes,
    so 8,000 of them need 96 KB. The requests file holds up to 500 requests in 16 MiB.
15. **Physical in the preview.** The preview reports a missing key as
    `no_security_key` before it asks for a digest, so a person without a key is
    told what to do.
16. **Existing R5 tests** started contributors under the default policy. The
    `service` fixture now records the `open` preset, so those tests keep meaning
    what they tested. New default-path tests carry `@pytest.mark.runs_default`.

### Review findings

| Item | Status | Where |
| --- | --- | --- |
| (a) availability to principals with no grant | Fixed. A principal with no role and no operator access gets `403 forbidden` before any service call. | `_admit` in `agent_bridge.py`. Test: `test_a_principal_with_no_role_learns_nothing_about_the_service`; HTTP test: `test_a_signed_in_principal_with_no_grant_learns_nothing_about_runs`. |
| (b) replay after the role check, and per session | Fixed. The start role is checked before any replay. A turn stores the session it was asked for, and a replay with another session is `409`. | `plan_start` runs first; `_start` compares `requested`. Tests: `test_a_revoked_principal_gets_no_replay`, `test_a_replay_must_name_the_same_session`. |
| (c) map eviction by bytes and by principal | Fixed. Largest principal first; bytes checked before the service call. | `_make_room`, `_victim`. Tests: `test_eviction_takes_from_the_principal_with_the_most_runs…`, `test_the_byte_cap_evicts…`. |
| (d) lock timeout | Fixed. The map and request locks wait at most 2 s, then `503`. | `requests_store.file_lock`. Test: `test_a_map_lock_held_by_another_process_is_refused…`. |
| (e) body limit for 8,000 characters | Fixed. 128 KiB for `/api/runs/*`. | `MAX_RUN_BODY`. HTTP test: `test_a_long_multibyte_request_is_admitted_over_http` (8,000 emoji, about 96 KB once the test client escapes them as JSON). |
| (f) end reason on the run page | Fixed. `turn_finished` shows finished, failed or interrupted; `access_ended`, `not_found`, `server_stopping` and `time_limit` each have their copy. A restart watches again. | `endCopy` in `web/src/lib/run-copy.ts`; `Run.svelte`. Unit tests in `run-policy.test.ts`. |
| (g) viewer note and the owner label | Fixed. The viewer note says what viewers see. Evicted runs read "owner of this run unknown — older than the run history". | `Runs.svelte`, `Run.svelte`, `ownerText`. |
| (h) host paths and terminal copy | Fixed on the server, before anything is stored in a view. Lines with `Workspace:`, `Journal:` or `Ctrl+` are dropped; absolute paths become `<path>`. | `browser_text` in `agent_bridge.py`. Test: `test_browser_text_drops_terminal_key_hints…`. |
| (i) write failure after the service accepted | Fixed. The result says the run started and could not be recorded, and the audit says `started_unrecorded`. | `_Txn.flush`. Test: `test_a_write_failure_after_the_service_accepted…`. |
| (j) SSE cost | Partly. The map parse is cached by file stat; the per-principal cap drops to 2 under pressure. Each open stream still makes one `status` and one `session` call per 0.5 s. | `SessionMap.read`, `StreamSlots`. Tests: `test_the_session_map_parse_is_reused…`, `test_the_stream_limit_drops…`. |

### Tests

Commands, run in the worktree, last lines of output:

- `.venv/bin/python -m pytest -q --deselect tests/test_eval_resumption.py --deselect tests/test_repo_shape.py`
  → `1 failed, 9023 passed, 60 skipped, 98 deselected, 8 warnings in 975.19s`.
  The failure is `tests/test_harness_opencode.py::test_sigint_to_the_harness_tears_everything_down`,
  the known flake. Rerun alone: `.venv/bin/python -m pytest -q tests/test_harness_opencode.py::test_sigint_to_the_harness_tears_everything_down`
  → `1 passed in 1.14s`.
- `.venv/bin/ruff check src tests` → `All checks passed!`
- `npm --prefix web run check` → `svelte-check found 0 errors and 0 warnings`
- `npm --prefix web run test` → `Tests 138 passed (138)` across 10 files
  (`run-policy.test.ts`: 7 new; `runs.test.ts` updated)
- `npm --prefix web run build` → `built in 1.21s`
- `npm --prefix web run verify-build` → `committed build matches a fresh build (5 files)`
- `npm --prefix web run e2e` → `68 passed (44.8s)`

New Python tests: 32 (`test_gate_policy_runs.py`), 43 (`test_agent_bridge_policy.py`),
19 (`test_console_run_policy.py`). Earlier R5 files: `test_agent_bridge.py`
collects 73 tests now (the first report said 71), and `test_console_runs.py` 19.

What the tests cover:

- **Policy:** defaults and their absence from the journal; old lines verify; presets;
  every invalid field; loosening versus tightening for each field and the mixed
  case; the level a change needs; the CLI flags, the show line, the grant hint and its
  silence after a change.
- **Bridge:** each start role, including system access refused without a role; the
  confirm digest (missing, stale, correct); owner-only slash commands; team
  requests, approve (requester owns the run, approver recorded on the turn),
  self-approval refused, reject, cancel by the requester only, expiry after 24 h,
  busy approval stays pending, unconfirmed approval keeps the owner and closes the
  request, a policy change makes a decision stale, identical requests each start
  their own run, the requester's and others' views, attention items, quota refused
  and unreadable, audit facts without the text, and every review fix above.
- **Console (HTTP):** preview for owner, contributor and viewer; digest echo;
  reauthenticate with its single-use grant; physical with the software key over the
  digest, and the challenge is single use; approval end to end over HTTP;
  self-approval and contributor decisions refused; cancel; attention for approvers
  only; CSRF and origin on the new routes; writes off; no-grant principals; an
  8,000-character multibyte request; the request audit line; the local operator
  approving a named contributor's request.
- **Web unit:** presets and the one-sentence effect; end copy; owner label; request
  status copy and tone; the existing stream and Runs tests.
- **Browser:**
  - `runs-policy.spec.ts` (signed in, owner of Working): the editor shows the
    single-user default; a team preview shows Re-authenticate; nothing is recorded.
  - `signed-runs.spec.ts` (single-user default): the owner starts a run in one
    click and it finishes.
  - `signed-runs-team.spec.ts` (team): the request waits, is listed, and can be
    cancelled; the owner does not see it in their approval queue.

The browser suite does not cover an approver approving. The fixture signs in one
person, who is the owner. Approval is covered at HTTP level, including the local
operator approving a named contributor's request.

Across the first e2e run, `shell.spec.ts` "dark is the default theme" failed once
with `pageerror: can't access property "count", ct.value.data is null`. It passed
in the next full run and in three isolated runs. I did not find the cause, and the
code path is not one this change touches. Flagged as an intermittent failure to
watch.

### Not done

- **Journal attribution** for writes made by site-started runs. Recorded as a
  follow-up in `docs/console.md`. The ownership record and the audit line name the
  principal.
- **Telling a contributor** when the owner continues their run. Follow-up.
- **Slash commands as owner** beyond the refusal. Commands that the owner may use
  from the site still run as the owner. Only the refusal is built.
- **Shared SSE poll** across streams. Each stream still calls the service twice per
  poll, once for `status` and once for `session`. Sharing would need a small
  registry of live polls; left for a later pass.
- **Approver's role re-check at decision time** (see decision 8).
- **Finished and failed runs in the attention inbox** (the Aware entry). Unchanged.
- **Chromium e2e** was not run (as in the first pass).
- **Real service and real model:** not used. No live agent run was started.
- **Deployment:** `--agent-service` is still not enabled on `ozagia.hrdwrbob.net`.
  The team preset should be set there before a second person is granted a role.

### Open questions

1. Should a team policy be the recommended default for projects that already have
   two or more principals granted? Today the grant prints a hint and does nothing.
2. Should the approver's role be re-checked when a request is decided (decision 8)?
   It costs one more grant lookup, and it closes the gap if a requester loses
   access while a request is waiting.
3. Is 128 KiB right for `MAX_RUN_BODY`, or should the request text be capped by
   bytes, which would make the limit match what the user sees?

## Third pass: review 2 fixes

Date: 2026-12-11. Same worktree and branch, still uncommitted. Fixes the
blocking findings (B1–B6) and the non-blocking findings (7–20) in
`docs/results/2026-12-11_r5_review_2.md`. The supervisor's three changes are kept: the
requester's grants are re-checked at decision time, `grant` offers the team
preset (and never fails the grant), and the owner sees "Switch runs to team".
No live model call was made, and the real agent service socket was never used.
Nothing is committed, and `REPO_SHAPE.md` was not regenerated.

### Owner decision applied: team means contributors ask

Under `approval: approver`, a person below the approver role sends a request. An
approver or owner starts the run directly at `level`, as under `approval: none`.
A single owner with only contributors is never blocked. The copy is changed in
one sentence everywhere it appears: `gate_policy.RUN_PRESET_TEXT` (the CLI offer
and `--runs-preset` help), `web/src/lib/run-policy.ts` (`PRESET_TEXT`,
`APPROVAL_TEXT`, `fieldsSentence`), the server's run summary (`_policy_sentence`),
and `docs/console.md`. The team preset text is: "Contributors send run requests
for an approver to decide; approvers and owners start runs directly, with a
Confirm step."

The overview gains `policy.sends_for_approval`, true only for a person below
approver under `approval: approver`. The Runs page labels its button "Send for
approval" from that flag, so an owner under team sees "Start run".

### Files

| File | Change |
| --- | --- |
| `src/ozagia/core/run_requests.py` | Statuses `approving` and `revoked`; `settle` (overdue pending rows become `expired`, `approving` older than 2 minutes become `unconfirmed`) on every transaction; a pending cap per requester and a rate limit at creation; eviction of closed rows oldest first by count and bytes; 1 MiB kept free for writes that close requests. |
| `src/ozagia/core/agent_bridge.py` | Ownership at creation and at approval (`_may_continue`, `_check_continue`); quota, start role and slash rule re-checked at approval; three-step approval (`approving`, service call with no request lock held, finish or release); per-decision digests with `purpose`; requester's grants read at decision time (`_requester_now`, `runs_unavailable` on a registry error); `requested` flag per actor (`StartPlan.requested`); replay only when the service has the turn (`_has_turn`); control and bidi refusal and a stored-size bound in `_submit_fields`; scope before any service call (`_scope`); continue control needs the start role; stream reserve for owners (`StreamSlots.acquire(owner=)`); `may_control_others`; the local operator sees mapping errors. |
| `src/ozagia/console.py` | Submit assures only direct starts (`plan.requested`); decide checks the digest the browser sent, in token mode too; stream slot owner flag. |
| `src/ozagia/access_cli.py` | `_after_grant`: the offer and the preset write run after the grant and never change its exit code (warning on stderr, exit 0). |
| `src/ozagia/core/gate_policy.py` | `RUN_PRESET_TEXT["team"]` one-sentence copy. |
| `web/src/lib/run-assure.ts` | New. `assureRun`, moved out of the Runs page so both pages assure a start the same way. |
| `web/src/lib/run-copy.ts` | `sendOutcome`, `requestedNotice`, `markHiddenCharacters`, `hasHiddenCharacters`, the `revoked` and `approving` copy. |
| `web/src/lib/run-api.ts`, `types.ts` | `startRun` returns a run or a request; `RunRequestView` gains `target`, `requester.short_id`, `hidden_characters`, `digests`; `RunRequestCreated`; `RunPolicySummary.sends_for_approval`. |
| `web/src/lib/run-policy.ts`, `runs.ts` | Team copy; `fieldsSentence`; `FOLLOW_UP_TIMEOUT_MAX_S`; `sendBlockedBy` says the start role blocks a starter. |
| `web/src/routes/Runs.svelte` | Decision uses `digests[decision]`; the approver card shows the time limit, the target run (and whose), the level, the requester label with short ID, hidden-character marks and a warning; stale requests can be approved and rejected; `assureRun`. |
| `web/src/routes/Run.svelte` | A follow-up is previewed, assured and sent as a start is; a time-limit field; an approver policy shows "Sent for approval" and the waiting request, and does not claim the run continued; resumes a parked follow-up. |
| `web/e2e/serve_signed_run_fixture.py`, `playwright.config.ts` | `--role` and `--seed-run` (one finished run, started as the owner under the default policy). The team server runs a contributor. |
| `web/e2e/signed-runs.spec.ts`, `signed-runs-team.spec.ts` | A signed-in follow-up under single-user (preview, Confirm, the turn is taken); a contributor's follow-up under team (sent for approval, run not continued); the team copy. |
| `docs/console.md` | Team row and copy; `approval` field; the three-step approval; the decision digest and `purpose`; request bounds; re-check at approval; slash commands (sent for owners only); follow-ups; audit outcome `requester_not_allowed`; limits; stream reserve; (a); grant exit code. The "approval path does not re-check" bullet is removed. |
| `tests/test_agent_bridge.py`, `test_agent_bridge_policy.py` | Updated for the new rules (see Tests). |
| `tests/test_agent_bridge_review2.py` | New, 24 tests. The review's six probes, as regression tests, plus one per other finding. |
| `tests/test_console_run_policy.py` | Local-operator approval grants the requester in the registry; `binding_digest` from the list's `digests`; self-approval test uses a promoted contributor; new token-mode digest test. |
| `tests/test_gate_policy_runs.py` | Two CLI tests: a failed offer or preset write exits 0. |
| `web/tests/run-outcome.test.ts` | New, 7 tests: request outcome, notice copy, revoked and approving copy, hidden-character marks. |
| `web/tests/run-policy.test.ts`, `runs.test.ts` | Copy expectations; the send-blocked message. |
| `src/ozagia/console_web/` | Rebuilt; `verify-build` passes. |

### Findings

| Item | Fix | Test |
| --- | --- | --- |
| B1 request for another's run or the owner's terminal session | Ownership checked at creation (`submit`, `_check_continue`) and again at approval, with the requester's current grants, inside the request lock (`decide`). | `test_a_request_cannot_continue_the_owners_terminal_session`; `test_a_request_cannot_continue_another_contributors_run`; `test_a_requester_may_ask_to_continue_their_own_run`. |
| B2 quota at approval | `_require_quota` in `decide`, before the request is marked `approving`. A closed window leaves the request pending. The policy version is re-read there and the request is re-bound to it. | `test_approval_refuses_when_the_quota_window_has_closed_and_keeps_the_request`. |
| B2 start role and slash rule at approval | Re-checked with the requester's grants inside the lock. A requester who lost the role is closed as `revoked` with `409 requester_not_allowed`. The slash rule is defensive: a below-owner requester cannot file a slash command, so no API path reaches it. | `test_a_requester_whose_role_lapsed_gets_a_revoked_request`. |
| B3 pending cap and rate limit | Five pending per requester (`MAX_PENDING_PER_REQUESTER`), six requests per hour (`SUBMIT_LIMIT`, `SUBMIT_WINDOW_S`), `429` with `Retry-After`. | `test_a_requester_has_a_cap_on_pending_requests_and_a_rate_limit`; `test_the_hourly_rate_limit_refuses_with_retry_after`. |
| B3 expiry in storage | `settle` runs in every store transaction; expired rows are `expired` in the file and evictable. | `test_expired_requests_are_settled_in_storage_and_then_evicted`. |
| B3 eviction by count and bytes | Closed rows evicted oldest first until the count and bytes fit `MAX_BYTES - WRITE_RESERVE_BYTES`; a store with no closed row refuses with `run_requests_full`. | `test_a_full_store_evicts_the_oldest_closed_request_and_refuses_when_none_is_closed`. |
| B3 text bounded by stored bytes | Control characters and bidi overrides refused (tab and newline allowed); stored size of the escaped text bounded at `REQUEST_STORED_MAX` (32 KiB). | `test_control_and_bidi_characters_are_refused_and_stored_size_is_bounded`. |
| B3 decide, reject and cancel near the cap | Creation keeps 1 MiB free; closing a row adds a few hundred bytes. | `test_the_byte_cap_fills_without_blocking_decide_or_cancel`. |
| B4 team semantics | `StartPlan.requested` is true only for a person below approver under `approval: approver`. Owners and approvers start at `level`. Copy changed everywhere (see above). | `test_under_team_approvers_and_owners_start_directly_and_contributors_ask`; `signed-runs-team.spec.ts`. |
| B5 suite red, docs, report | Test grants the requester; docs and this report state that the requester's role is re-checked at decision time. Decision 8 of the first pass is superseded. | `test_the_local_operator_approves_a_request_from_a_named_contributor` (passes). |
| B6 run page follow-up | `Run.svelte` previews, assures (`assureRun`), and branches on `requires`. A request shows "Sent for approval" and the waiting request, and does not say the run continued. Time limit is chosen on the page. | `signed-runs.spec.ts` (owner follow-up, Confirm); `signed-runs-team.spec.ts` (contributor follow-up sent for approval); `run-outcome.test.ts`. |
| 7 decision digest | `decision_binding`: `{kind: run_decision, purpose, request_id, requester_key, run}`. Each run binding and decision carries `purpose`. | `test_approve_reject_and_a_direct_start_have_different_digests`; `test_every_runs_digest_names_its_purpose`. |
| 8 approver card | Card shows time limit, new run or the continued run (owner session, or its starter), level, requester label and `short_id`. | `test_the_card_shows_the_time_limit_the_target_and_a_short_principal_id`. |
| 9 requester identity | Label and 8-character principal ID (`requester.short_id`). | Same test. |
| 10 hidden characters | Refused at submit. The card marks any that are stored (`markHiddenCharacters`) and warns. | `test_a_request_with_hidden_characters_on_file_is_flagged_for_the_approver`; `run-outcome.test.ts`. |
| 11 stale requests | Approve and reject re-bind to the current policy; the list's digests are current; `policy_current: false` is shown. | `test_a_policy_change_rebinds_a_pending_request_to_the_current_policy`; `test_a_stale_request_can_still_be_rejected`. |
| 12 token-mode digest | `decide` gets the browser's `binding_digest` in token mode too. | `test_the_local_operator_decision_is_checked_against_the_digest_the_browser_sent`. |
| 13 (a) | `_scope` runs before any service call. A principal without a role on the service's project gets `403 forbidden` and nothing else. Only the local operator sees `no_project` or `ambiguous_project`. | `test_a_role_elsewhere_gets_403_before_any_service_call`; updated `test_no_registered_project_for_the_service_root_is_said_plainly`. |
| 14 unconfirmed follow-up | `_has_turn` checks the service's record for a `You` message with the same text hash. A run that exists is not enough. | `test_an_unconfirmed_follow_up_is_not_reported_as_replayed`; `test_a_turn_the_service_has_is_reported_as_replayed`. |
| 15 Send below start role | `controls.continue` needs the start role (`_may_start`). `sendBlockedBy` explains it. | `test_continue_is_offered_only_to_people_who_meet_the_start_role`; `runs.test.ts`. |
| 16 closure label, AccessError | Distinct status `revoked`, copy "Closed: the requester no longer has access". A registry read error during decide is `503 runs_unavailable`. | `test_a_registry_read_error_during_a_decision_is_503_not_500`; `run-outcome.test.ts`. |
| 17 CLI grant exit | `_after_grant` catches the offer and the preset write errors, prints a warning and exits 0. | `test_a_failed_policy_write_after_the_offer_never_turns_the_grant_into_an_error`; `test_a_grant_with_a_preset_that_cannot_be_written_still_exits_zero_and_says_how_to_retry`. |
| 18 lock across RPCs | Approval: `approving` under the lock; the service call runs with no request lock held; `_finish_approval` or `_release_approval` after. A crash leaves `approving`, which becomes `unconfirmed` after 2 minutes (`APPROVING_STALE_MS`) on the next transaction. | `test_no_request_lock_is_held_while_the_service_is_called`; `test_an_approval_left_approving_after_a_crash_reads_as_unconfirmed`; `test_a_fresh_approving_request_cannot_be_decided_twice`. |
| 19 stream reserve | Non-owners stop at 28 of 32 streams; owners and operators (`may_control_others`) may use all 32. | `test_stream_slots_cap_each_principal_and_the_total` (updated). |
| 20 docs on slash commands | Owners only: `owner_command_refused` for anyone else, from a new run, a follow-up or a request. | `test_owner_only_slash_commands_are_refused_for_other_roles` (unchanged, passes); docs. |

Also changed: the request list gives `digests` in place of `binding_digest`
(API change, web updated); `requests` shows `target` and `hidden_characters`;
`preview` for a request still returns a start digest, which a request does not
use.

### Decisions where the brief was silent

1. **Status `revoked`.** The supervisor's wording was "closed as cancelled". The
   review asked for a distinct status or wording. A separate status keeps
   cancelled requests and revoked ones apart in the audit and the copy. The
   `409 requester_not_allowed` response is unchanged.
2. **Re-binding.** A pending request is decided under the policy in force when
   the approver acts. Approving sets the row's `policy_version` to that policy. A
   request is never undecidable because of a policy change.
3. **Decision digest.** The list gives the approver two digests, one per
   decision. The decide call sends the one for the button pressed.
4. **Owners' stream reserve.** "Owner" means system access or the owner role on
   the project (`may_control_others`), not the approver role.
5. **CLI.** A failed offer or preset write exits 0, as the brief says, with a
   warning and the retry command. An explicit `--runs-preset` that fails to write
   therefore also exits 0. See open question 2.
6. **Store and request constants added.** `MAX_PENDING_PER_REQUESTER = 5`,
   `APPROVING_STALE_MS = 2 minutes`, `WRITE_RESERVE_BYTES = 1 MiB`,
   `ROW_MAX_BYTES = 64 KiB`, `REQUEST_STORED_MAX = 32 KiB`, and
   `FOLLOW_UP_TIMEOUT_MAX_S = 3600` (web, matches the server). The first four were
   not in the design. Rule 4 asks for them to be flagged; see open question 1.
7. **Requests are rate limited by the submit limit.** Request creation reuses
   `SUBMIT_LIMIT` and `SUBMIT_WINDOW_S` (six an hour per requester).

### Tests

Commands and last lines, run in the worktree.

- `.venv/bin/python -m pytest -q --deselect tests/test_eval_resumption.py --deselect tests/test_repo_shape.py`
  → `1 failed, 9053 passed, 60 skipped, 98 deselected, 8 warnings in 993.78s (0:16:33)`.
  The failure is `tests/test_harness_opencode.py::test_sigint_to_the_harness_tears_everything_down`,
  the known flake. Rerun alone: `1 passed in 17.43s`. This full run started before the
  two CLI tests and the lock probe were added. Those ran in the next command.
- `.venv/bin/python -m pytest -q tests/test_agent_bridge.py tests/test_agent_bridge_policy.py tests/test_agent_bridge_review2.py tests/test_console_runs.py tests/test_console_run_policy.py tests/test_gate_policy_runs.py tests/test_console_oidc.py tests/test_gate_policy.py`
  → `366 passed in 24.81s`.
- `tests/test_agent_bridge_review2.py`: 24 new tests (the first pass added none of these).
- `tests/test_console_run_policy.py`: one new (`test_the_local_operator_decision_is_checked_against_the_digest_the_browser_sent`), updated three.
- `tests/test_gate_policy_runs.py`: two new (37 in the file).
- `.venv/bin/ruff check src tests` → `All checks passed!`
- `npm --prefix web run check` → `svelte-check found 0 errors and 0 warnings`
- `npm --prefix web run test` → `Tests 145 passed (145)` across 11 files (`run-outcome.test.ts`: 7 new).
- `npm --prefix web run build` → `built in 1.36s`
- `npm --prefix web run verify-build` → `committed build matches a fresh build (5 files)`
- `npm --prefix web run e2e` → `70 passed (57.2s)` (68 in the second pass: two new signed-in follow-up tests, one per signed-in fixture).

Not run: Chromium e2e (as before; the headless shell crashes on this host).

### Open questions

1. Approve the constants in decision 6. `WRITE_RESERVE_BYTES` and `ROW_MAX_BYTES`
   were chosen here, and `MAX_PENDING_PER_REQUESTER` is the brief's example of 5.
2. Should an explicit `--runs-preset` that cannot be written exit non-zero? The
   brief said exit 0 for the grant. The grant is recorded either way, so a script
   cannot tell that the runs step failed.
3. Replay check window. `_has_turn` looks at the service record's last 50 messages.
   If a later turn from anyone pushes an accepted turn out of that window, a retry
   with the same key finds no turn and sends it again, so the run can start twice.
   Fixing it needs the service to report the turn count or the turn's ID.
4. The hidden-character refusal also applies to direct starts. Anyone who sends a
   control character from the site now gets a 400 where it used to start a run.
5. Map lock. The session map still holds its lock across the service call (at
   most 2 seconds), as in the first pass. Only the request store was changed.
