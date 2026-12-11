# Follow-ups task report: run attention, protocol 1 additions, shared poll, R6 leftovers

Date: 2026-12-11. Worktree `.worktrees/followups` (branch `followups`, base `9d9a2b0`).
Nothing is committed. No live model call was made, and no test or script connected
to the real agent service socket. Tests use temporary sockets and the real
protocol-1 service with a scripted workflow (`tests/agent_harness.py`).

The forbidden files in the brief (`harness/agent_workflow.py`, `coordinator.py`,
`terminal.py`, `context_cost.py`, `context_handover.py`, `eval/context_continuity.py`,
`eval/coordinator_ablation.py`, `eval/coordinator_forks.py`, `tests/test_agent_terminal.py`,
`docs/eval_agent.md`, `docs/intent_to_outcomes_spec.md`, `REPO_SHAPE.md`) are unchanged.
Attribution reached the workflow through `Workspace`, which is not forbidden.

## Result

All requested items are done, with two stated exceptions: owner (terminal) runs in the
inbox, and continuations sent from the terminal. Both are listed under Not done.

Checks, all passing on the final code:

| Check | Result |
| --- | --- |
| `.venv/bin/python -m pytest -q --deselect tests/test_eval_resumption.py --deselect tests/test_repo_shape.py` | `9205 passed, 60 skipped, 98 deselected, 17 warnings in 953.79s (0:15:53)` |
| `.venv/bin/ruff check src tests` | `All checks passed!` |
| `npm --prefix web run check` | `svelte-check found 0 errors and 0 warnings` |
| `npm --prefix web run test` | `Tests 269 passed (269)` (13 files) |
| `npm --prefix web run build` | `✓ built in 1.40s` |
| `npm --prefix web run verify-build` | `committed build matches a fresh build (5 files)` |
| `npm --prefix web run e2e` | `256 passed (2.1m)` (run twice: once after the web changes, once on the final code) |

One test was renamed after the full run (`test_an_unlink_that_changes_the_link_reports_the_change`); `tests/test_console_research.py` was rerun alone and passes (52 passed).

The two excluded files were deselected as the brief asked. The SIGINT flake
(`test_sigint_to_the_harness_tears_everything_down`) did not recur in this run, so it was
not rerun alone. `REPO_SHAPE.md` was not regenerated.

New tests: 38 Python tests (9 in `tests/test_agent_service_protocol.py`, 22 in
`tests/test_agent_bridge_followups.py`, 4 in `tests/test_console_research.py`, 2 in
`tests/test_research_attention.py`, 1 in `tests/test_console_runs.py`). The existing
audit test in `tests/test_console_runs.py` changed by one expected key (`attributed`).
The affected suites before any change were 356 passed; they pass now with the new tests.

## Follow-ups: change and tests

### 1. Attention for runs

Change: `core/agent_bridge.py` `RunBridge.run_attention` (line ~1528), with
`_run_items` (~1578), `_cached_record` and `_requests_snapshot`. The console hook is
`_run_request_occurrences` in `console.py` (~2085), which turns the items into
attention occurrences. `core/attention.py` lists the new kinds in its coverage.

What the caller sees:

- Action (`kind: run`): a run they started whose latest turn failed or was interrupted.
  A cancel the caller made is not reported. The bridge records `cancelled_by_creator`
  on the turn in `_mark_cancelled` (~1661) when the cancel succeeds.
- Aware (`kind: run_update`): a run they started that finished.
- Aware (`kind: run_update`): "<label> continued your run" for each turn another principal sent
  within the seven-day Aware window (the window is `attention.AWARE_WINDOW_MS`).
- Aware (`kind: run_request_outcome`): each approved or rejected outcome of their own requests, once.

Derivation is read only: the ownership map, the service's record files and the request file.
Each file is re-read only when its stat changes. The service is never called, which a test checks.
Occurrence IDs are `run:<session>:<turn>:<outcome>` and `runrequest:<request>:<status>`. The
turn is the service turn ID, or the time and text hash for older turns, so IDs are stable per
session and turn. A `run_request` ID has an underscore and cannot be snoozed; that was already
true before this change and is not touched here.

Bounds: 50 newest runs (`ATTENTION_RUNS = LIST_LIMIT`), 50 newest requests, the Aware window.

Tests (`tests/test_agent_bridge_followups.py`):
`test_a_finished_run_is_an_aware_entry_for_its_creator_only_and_its_id_is_stable`,
`test_a_failed_run_is_an_action_entry_and_an_interrupted_one_is_too`,
`test_a_run_the_creator_cancelled_is_not_reported_but_an_owner_cancel_is`,
`test_a_turn_someone_else_sends_on_my_run_is_an_aware_entry_naming_them`,
`test_a_requests_approval_and_rejection_are_each_one_aware_entry_for_the_requester`,
`test_attention_considers_at_most_the_run_list_bound_of_runs`,
`test_attention_is_read_only_and_never_calls_the_service`.
HTTP: `test_the_inbox_carries_the_run_outcomes_of_the_creator_over_http` (`tests/test_console_runs.py`).

Not done: runs the terminal started (owner sessions) are not in the inbox. Listing them
needs a read of every record file on each poll, so this stays out. The docs say so.

### 2. Telling the contributor when someone else continues their run

The aware entry above does this. The run page (`web/src/routes/Run.svelte`) now shows a
turn sent by someone else as "Sent by <name>, not you: N characters at …". The viewer's own
turns keep "You sent …", which the existing e2e checks.

Test: `test_a_turn_someone_else_sends_on_my_run_is_an_aware_entry_naming_them` also checks
that the viewer sees `mine: false` and `by: "Boss"` on that turn.

Not done: a continuation sent from the terminal. The bridge learns of a turn only when it is sent
through the site, so a terminal turn on a site run produces no entry.

### 3. Agent service protocol 1, backward compatible

Change: `harness/agent_service.py`. Protocol stays 1.

| Addition | Shape | Old client | Old service |
| --- | --- | --- | --- |
| `status` reply | adds `features: ["list", "turn_id", "requested_by"]` | ignored | no `features` key; bridge uses fallbacks |
| `list` op | `{ok, sessions: [{session, state, updated_at, turns, title}], truncated}`, newest first, at most 100 (`LIST_LIMIT`), `state` as the view shows it (`running` with no active turn reads `interrupted`), skips records of other workspaces | never sent | `Unknown agent service operation.` (never sent: the bridge checks `features` first) |
| `submit` field `turn_id` | optional, 32 hex. Used if given, generated otherwise. Returned in the reply and recorded on the session's `turns` | ignored | ignored |
| `submit` duplicate | a turn ID the session already has: `{ok, session, state, turn_id, duplicate: true}`, nothing starts. Checked before the busy check | n/a | n/a |
| `submit` field `requested_by` | optional text, 1 to 200 characters. Recorded on the turn, and passed to the workflow's `Workspace` as the journal actor | ignored | ignored |
| session record | adds `turns: [{turn_id, requested_by, at}]` (at most 200) and `turn_count` | extra keys | extra keys |

Compatibility, tested both ways:

- An old client (no new fields) submits and reads as before. Test:
  `test_a_submit_from_an_old_client_is_accepted_and_attributed_to_the_terminal`.
- A new bridge against an older service (`FEATURES` empty) lists from record files, sends no
  `turn_id`, and replays by the 50-message check. Tests:
  `test_an_older_service_without_features_is_listed_from_its_record_files`,
  `test_an_older_service_sends_no_turn_id_and_replays_by_the_message_check`.
- A new bridge against the new service lists with one `list` call and reads no record file.
  Test: `test_a_service_with_list_is_listed_by_one_list_call_and_no_record_file_is_read`.

"Old service" in these tests means the service code with its `FEATURES` constant
emptied, which is the reply an old service gives to `status`. I did not run the previous
released service code.

Service tests (`tests/test_agent_service_protocol.py`, 9): status features; a submit
without new fields; turn ID returned and recorded with `requested_by`; a supplied turn ID
reused and a repeat starting nothing (while running and after); a turn ID only duplicates
within its own session; refused bad IDs and attribution; `list` newest first and bounded;
`list` reports a dead running turn as interrupted and skips foreign workspaces; empty list.

### 4. Journal attribution for site-started runs

Mechanism: `Workspace(root, actor=...)` (`harness/terminal_workspace.py`, line ~68) builds its
`OutcomeStore` with that actor. The service builds the workspace per turn with the turn's
`requested_by`, so the workflow's writes through `workspace.store` carry it. The workflow is
unchanged.

Verified by reading the code: the workflow's journal writes go through
`workspace.store`, and the store's write methods (`submit_intent`, `add_work`,
`start_attempt`, `finish_attempt`, `transition_work`, `record_evidence`, `append_event`)
default to the store's actor. The workflow constructs no other store. Test:
`test_a_signed_in_requester_is_attributed_on_the_turn_and_in_the_workflow_journal_actor`
checks the actor the workflow receives, and the console test checks the audit line.

Attributed: every journal write the workflow makes for a turn that carries `requested_by`,
which for a site start is the requester (`oidc:<subject>@<issuer>` or `local-token`).

Not attributed, and why:

- Terminal turns keep `local-terminal-operator`. The TUI sends no `requested_by`.
- Turns from an older service carry no `requested_by`, so they keep the terminal name.
- An approved request is attributed to the person who asked. The approver is recorded on
  the turn (`approved_by`) and in the audit line, not in the journal, because the workflow
  has no approver field.
- Runs that predate this change keep their old actor. Journal records are not rewritten.
- The journal's `principal` field defaults to the actor, so it is attributed the same way.
  No workflow path sets it separately.

The audit line for a start records `attributed: true` when the service reports
`requested_by`. Otherwise it is absent (the `_RUN_AUDIT_FIELDS` whitelist).

Risk: code that reads journal actors (for example the outcomes review checks that compare
`reviewer` and `actor`) now sees requester names for workflow writes. I checked that the
workflow path does not call those checks. The workflow's `prompt` callback refuses, so it
records no gate decisions. I did not trace every other caller.

### 5. One shared poll per session for live streams

Change: `core/agent_bridge.py`: `SharedPolls` and `_Poll` (~426-470). `RunBridge.events` joins
the session's poll and reads its result each tick. `view()` is now `_authorize` (no service
call) plus `_fetch` (status and record, one read) plus `_render_fetched`. Each stream keeps
its own `_authorize` check every tick and the existing 60-second re-resolution of the caller.
Streams still take the same `StreamSlots` caps. `console._stream_run` closes the generator in
`finally`, so a stream leaves the poll as soon as it stops.

Behaviour: one poller thread per watched session, named `run-poll-<session prefix>`. It fetches
once per 0.5 seconds for all streams and publishes the result. Each stream renders its own
view. The poller stops when the last stream leaves, and a new stream starts a new one. A
failed fetch is published to the streams as a problem, not raised in the poller.

Tests:

- `test_every_watcher_of_a_session_shares_one_poller_that_stops_with_the_last`: one poller,
  one fetch per generation, and no thread after the last leaves.
- `test_a_failing_fetch_is_published_to_the_watchers_not_raised_in_the_poller`.
- `test_streams_on_one_session_share_a_poll_both_get_the_end_and_no_thread_is_left`: three
  streams, at most four `session` reads in 0.6 seconds, all three end with `turn_finished`,
  and no poll thread remains.
- `test_a_stream_whose_access_ends_stops_and_the_others_keep_going`: a revoked stream ends
  with `access_ended`, and the other keeps going.
- `test_the_poller_starts_again_for_a_later_stream_and_nothing_accumulates`.

Not load-tested on a host.

### 6. R6 leftovers

6a. Investigation header. `GET /api/research/investigation?project_id&investigation`
(`console.py` `_research_investigation_payload`, ~1397). It returns the investigation's
summary (without conditions) and its linked goals, for one file. The Investigation page
(`web/src/routes/Investigation.svelte`) uses it. An unknown investigation is `404
missing_investigation`, which the page shows as "not found". Tests:
`test_the_investigation_header_reads_one_investigation_and_not_the_project_listing` (the
listing function is never called), `test_the_investigation_header_needs_a_role_on_its_project`.
The Investigation spec in `web/e2e/research.spec.ts` passes.

6b. Attention link cache. `research_links.replay_by_intent_cached` (~118) keys the replayed
links by the journal's stat (inode, size, mtime). The attention module takes the signature
before it reads the snapshot, so a cached value is never older than its key. The cache holds
at most 64 projects (`_LINK_CACHE_MAX`). Tests:
`test_linked_goals_are_replayed_once_until_the_journal_changes` (replay runs once for three
polls, and again after a journal write) and
`test_a_link_written_after_a_cached_read_is_seen_on_the_next_poll`.

6c. Racing links. `research_links.set_link` (~169) now reports `changed` from journal order:
after the append it replays the journal up to the new event (`_linked_before`, ~245). The
first request reports `changed: true`. A request that finds the link already in the state it
asked for reports `changed: false, duplicate: true`. Test:
`test_two_racing_links_report_one_change_and_the_second_as_a_duplicate`. Two threads pass the
check together, a barrier holds both before the append, and each then appends. The journal
keeps both events, and replay counts the link once. An unlink that changes the link is checked by
`test_an_unlink_that_changes_the_link_reports_the_change`, which runs sequentially and
checks `changed: true`. No test races two unlinks; the same replay check applies to them.

## Protocol additions and compatibility

See the table in item 3. In short: `status` gains `features`; `submit` gains optional
`turn_id` and `requested_by`; a new `list` op; session records gain `turns` and
`turn_count`. Nothing is removed or renamed, and the protocol number is still 1.

## What the running service needs

The service is a long-running host process started 2026-12-08. It runs the old code, and
none of the additions are live until it restarts. Until then the bridge takes its fallback
paths: no listing op, no turn IDs, and no attribution. Nothing breaks.

To pick up the changes:

1. Restart the agent service after its active turn ends. Check the turn first:
   `python -m ozagia.harness.agent_service status --root REPO`. Then drain it, wait for
   `active_session` to be null, and stop it (`stop` refuses while a turn is active). SIGTERM
   cancels an active turn, so do not restart it mid-turn. The owner decides when.
2. Start it again with its usual launch command. `status` should then show
   `"features": ["list", "turn_id", "requested_by"]`.
3. Restart the console (`python -m ozagia.console … --agent-service …`) to load the new bridge,
   the new routes and the rebuilt bundle (`src/ozagia/console_web/`, verified by `verify-build`).

Order does not matter for correctness. A console that is updated first uses the fallbacks,
and a service that is updated first is ignored until the console is.

Things that change on the host:

- Session records under `<state>/agent-service/` gain `turns` and `turn_count`. The old
  console ignores them.
- `<state>/access/agent_sessions.json` turns gain `turn_id` and `cancelled_by_creator`. The
  schema check in `agent_bridge._check_map` only reads `project_id` and `turns`, so an older
  console still reads the file.
- The run list's `list` op makes the service read up to 100 record files per call, instead of
  the console reading up to 50. The Runs page refreshes every five seconds.

## Decisions where the brief was silent

1. The Action and Aware kinds map to inbox ranks 2 and 6. A run item's group is its session,
   and a request outcome's group is its request (or the session it started).
2. A cancel is "by the creator" when the caller owns the run's ownership entry. An owner's
   cancel of a contributor's run is reported as a stop.
3. The bridge sends `requested_by` on every start, including to an old service, which
   ignores it. The audit line records `attributed` only when the service reports the feature.
4. A creator's retry after an unconfirmed submit keeps the same session and turn ID when the
   service supports turn IDs (before, it could create a new session). Tests check both the
   replay and the resend.
5. Attention considers only runs the caller owns, not every run they can see. Terminal runs
   are left out (see Not done).

## Constants and bounds (rule 4)

The brief asked for bounded entries without numbers. These are the bounds I chose. Please
review them:

| Name | Value | Where | Basis |
| --- | --- | --- | --- |
| `LIST_LIMIT` (service) | 100 | `harness/agent_service.py` | new: the `list` op's bound |
| `TURN_HISTORY_LIMIT` | 200 | `harness/agent_service.py` | new: turns kept per session record |
| `REQUESTED_BY_MAX` | 200 | `harness/agent_service.py` | the brief's limit |
| `TITLE_MAX` (service) | 120 | `harness/agent_service.py` | matches the bridge's `TITLE_MAX` |
| `ATTENTION_RUNS`, `ATTENTION_REQUESTS`, `RECORD_CACHE_MAX` | `LIST_LIMIT` (50) | `core/agent_bridge.py` | reuse the run list's bound |
| `ATTENTION_WINDOW_MS` | `attention.AWARE_WINDOW_MS` (7 days) | `core/agent_bridge.py` | reuse the Aware window |
| `_LINK_CACHE_MAX` | 64 | `core/research_links.py` | new: projects whose links are cached |

## Test counts

- New Python tests: 38 (listed above). Changed: 1 expectation in an existing test.
- Full suite: 9205 passed, 60 skipped (the two excluded files deselected).
- Affected suites before the change: 356 passed. They pass with the new tests.
- Web unit: 269 passed in 13 files. Browser e2e: 256 passed.

## Not done

- Runs started in the terminal (owner sessions) in the inbox. Reason: a read of every record
  file on each poll. Documented in `docs/console.md`.
- Continuations sent from the terminal are not told to the creator. The bridge only sees
  turns sent through the site.
- Journal attribution for terminal turns, older services and approvers (see item 4).
- Browser coverage of the new inbox entries and the "Sent by" copy. The Python tests check
  the payload, and the existing e2e suite passes. No new browser test was written.
- Load testing of the shared poll and the `list` op.
- The worker transcript, plan wording, and other R5 "not done" items are unchanged.

## Risks

- The `list` op reads up to 100 record files per call. On a host with many sessions this costs
  more than the old console-side read of 50 files. Measure it after the restart.
- Journal actors change for site-run writes. Any report or filter that keys on
  `local-terminal-operator` will see the requester's name for those writes. There is no
  migration, and old records keep their actor.
- `requested_by` is a label the bridge sets. The service trusts it because the socket is
  owner-only, as it already trusts `session`.
- A service restart mid-turn ends the turn as interrupted. Such a run then appears in its
  creator's inbox as "The run was interrupted", which is correct under the rule and expected.
- The shared poll adds one thread per watched session. The per-principal and total stream caps
  still bound how many threads there can be.
- The link race test forces the interleaving with a barrier. Real races still append two
  events. Replay counts the link once, but the journal keeps both.
- Changes to `web/src/routes/Run.svelte` and `InboxItem.svelte` have no new browser test. The
  Investigation page does have e2e coverage through the existing research spec.

## Files changed

- `src/ozagia/harness/agent_service.py`: `FEATURES`, `_list`, `handle` (status features, `list`,
  submit `turn_id`, `requested_by`, duplicate reply), `_run` attribution, CLI `list`.
- `src/ozagia/harness/terminal_workspace.py`: `Workspace(root, *, actor=None)`.
- `src/ozagia/core/agent_bridge.py`: `RunBridge` (`_status`, `_candidates`, `_list`, `_list_row`,
  `view`/`_authorize`/`_fetch`/`_render_fetched`, `events` on the shared poll, `_turn_accepted`,
  `_start` replay and turn IDs, `_mark_cancelled`, `run_attention`, `_run_items`,
  `_cached_record`, `_requests_snapshot`), `SharedPolls` and `_Poll`, and helpers
  (`_requested_by`, `_turn_key`, `_features`, `_first_request`, `_state_value`, `_outcome`).
- `src/ozagia/core/attention.py`: `derive` passes the cached links; `_project_research` takes them;
  coverage lists the run kinds.
- `src/ozagia/core/research_links.py`: `set_link` reports `changed` from journal order,
  `_linked_before`, `journal_signature`, `replay_by_intent_cached`.
- `src/ozagia/console.py`: `_run_request_occurrences` (run items), the new
  `/api/research/investigation` route and `_research_investigation_payload`, `attributed` in the audit whitelist,
  `_stream_run` closes the stream generator.
- `web/src/routes/Investigation.svelte`, `web/src/components/InboxItem.svelte`,
  `web/src/routes/Run.svelte`, `web/src/lib/types.ts`, `web/src/lib/attention.ts`.
- `src/ozagia/console_web/` rebuilt (the hashed `index-*.js` changed; `index.html` updated).
- `tests/agent_harness.py`: records the workflow's journal actor per turn.
- New: `tests/test_agent_service_protocol.py`, `tests/test_agent_bridge_followups.py`.
- Changed: `tests/test_console_research.py`, `tests/test_research_attention.py`, `tests/test_console_runs.py`.
- Docs: `docs/console.md` (Run lens section and its endpoint rows; a new "Research" section placed
  before "Endpoints", since the file had no Research heading; the research rows in the endpoints
  table for the new route and the link replies), `docs/plans/2026-12-10_web_console_redesign.md`
  (the R5 follow-up list now has status, plus the R6 leftovers), and this report.

Nothing outside the worktree was changed. No commit, push, stash or reset was run.
