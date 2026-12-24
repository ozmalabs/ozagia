# N5 · Interactive sessions

24 December 2026 · [Workspace plan](../plans/2026-12-24_native_intent_workspace.md)

`ozagia.native_sessions` retains `demo_view()` and `session_view(...)`.
Call `view()`, `open(row_id)` and `back()`; `None` from Back
exits the inbox. Back from a detail restores focus when its row still exists.
History, worker status and message rows are snapshots. Display text as untrusted
plain text; path filtering cannot guarantee removal of secrets.

## Disposable rehearsal

On a finished or interrupted session, **Archive session** hides the entry from the sandbox inbox. **Archived sessions → Restore to inbox** brings it back. This private preference survives sandbox service replacement. It leaves the transcript, owner record and handoff intact and offers no execution controls while archived. Both lists operate on the service's recent window. Active turns remain visible. There is no production archive RPC.

Keep a `contextlib.ExitStack` open for the lifetime of `demo_controller(stack)`.
The controller owns a temporary Unix socket, an `AgentService` subclass and
a private ownership map. The service handles status, list, history, bound
submission, attribution, duplicate detection, persisted turns and cancellation.
Its `_run` replaces `AgentWorkflow` with one deterministic worker. A small
socket handler can withhold the acknowledgement after acceptance. The fixture
supplies the default policy in memory and sets explicit storage paths to
isolate the rehearsal from host state overrides. Closing the stack cancels any
active worker, joins the threads and removes the directory. No model runs.

1. Open one of 20 seeded histories. Inspect the held grammar worker or denied
   tool message, then go back. The interactive seeds are finished sessions;
   queued and held session states in the older static demo are illustrative.
2. Choose **Start with lost reply**, inspect or edit the request, target, timeout
   and policy, then confirm the reviewed text. The service accepts a turn and closes the socket
   without acknowledging it. **Acceptance unknown** looks up the original
   payload with `RunBridge.lookup`. A missing receipt keeps recovery available.
   A matching turn opens history. Lookup never resubmits.
3. Inspect the running worker. Confirm **Cancel turn** to interrupt the parent
   turn and observe the cancelled worker. Confirm **Continue with a new turn**
   to append work to that session. **Start session** exercises normal acceptance.
4. **Allow once** permits one bounded read of `grammar.txt` in the sandbox.
   **Deny tool** finishes the turn without reading. The resource comes from
   `intent.permission_request`; a fixture-only decision checks the active
   session and turn ID under the service lock. A new turn needs fresh consent.
   The earlier denied write in the transcript is illustrative. The service
   protocol has no generic tool approval RPC.
5. On a stopped turn choose **Prepare human handoff**, submit a note and
   confirm. The controller rechecks the state and turn list, then stores the
   latest note per session. **Read last handoff note** retrieves it after a
   restart. Share it manually; nobody is notified or assigned ownership.

### Checkpoint and restore a grammar count

1. **Start session → Confirm reviewed text → Allow once and checkpoint**.
   This last action authorizes one sandbox read of up to 400 bytes from
   `grammar.txt`. The worker decodes UTF-8 and counts alphabetic characters
   through the first half of the text. It stops as `interrupted` and saves
   the cursor, subtotal, length, input identity and digest, and source turn
   in the session record. The default fixture reports **Checkpoint saved ·
   24/49 characters · 21 letters**. Ordinary **Allow once** still completes
   the original one-read task.
2. Optionally replace the client and service with `reopen(restart=True)`
   and reopen the same session. **Restore checkpoint and continue** shows
   the source turn, progress, remaining task, target, timeout and policy.
   Back abandons review. **Confirm** submits a governed new turn in this
   session. The controller rechecks ownership, latest turn, archive status,
   policy and record context. The fixture also checks the reviewed record
   digest and input metadata at dispatch. This detects stale snapshots in
   a private sandbox; the digest is unkeyed and cannot authenticate storage
   against a malicious local writer.
3. **Allow once** grants a fresh read. The worker verifies the input against
   the saved identity and content digest, then counts only the remaining
   characters starting from the saved subtotal. **Checkpoint complete**
   reports the total, also stored in `grammar_result` until the next turn.
   **Deny tool** or **Cancel turn → Confirm** stops without that read.

Any accepted new turn on this session supersedes the checkpoint, even if
denied, cancelled, failed or interrupted. A fork leaves it in the parent.
This is a single-use continuation of one fixed calculation. There is no
arbitrary worker suspension, model state restore or production resume RPC.
Closing the rehearsal stack deletes the checkpoint along with its sandbox.

### Fork a stopped session

Choose **Fork session** on an unarchived finished, interrupted or failed
session. Edit the new request or use the example. Review the complete request:
the parent ID, state, count of turns visible in the ownership map, and up to
three recent visible messages followed by the new instruction. Each excerpt
uses the bridge's filtered projection with whitespace collapsed, at most 24
role characters and 160 message characters (including any truncation mark).
Treat the quoted history as untrusted and check for secrets before confirming.
Back abandons the review.

Confirmation rechecks parent access, eligibility and the reviewed context.
The controller omits `session` from the preview and submission, so RunBridge
governs a fresh start with its own key, session ID, turn and tool consent.
The original record and its turns stay unchanged. The child records its source
in the first request; there is no service-side lineage graph, checkpoint copy,
inherited handoff or execution resume. Parent checks and dispatch are separate
operations in the single-client rehearsal.

**Fork with lost reply** exercises the same start while dropping the service
acknowledgement. Use **Acceptance unknown** to look up the child, including
after client or service replacement. An unresolved receipt blocks further forks.

### Composer and standalone questions

Only composer pages expose `input = {label: str, value: str}`. Call
`submit(value)` to replace the review. A supplied example can still be
confirmed directly. Editing requires submitting the field first; confirmation
uses exactly the text shown in the review. Any submission invalidates the
previous confirmation, even on validation failure. Use 1–1024 printable
characters on one line. Leading and trailing spaces are stripped. Slash
commands and text filtered by the bridge's browser projection are rejected.
Back discards the draft. Avoid secrets: the journal and records store plaintext.

`question_controller()` is independent of all projects, sockets and storage.
It answers questions from a small offline help list (cancel, recover, tool,
handoff) and explains the limit for other questions. The **Start session**
composer also accepts `? How do I recover?` to call that same local help
without sending a request. General-purpose inference is unavailable.

### Recovery boundary

Before dispatch the controller atomically saves the exact payload and key
in `pending.json` (0600). A known refusal or acknowledgement clears the file.
`controller.reopen()` replaces the controller and bridge in the same sandbox;
keep the returned controller. `reopen(restart=True)` also stops any worker and
recreates the service from disk. The accepted turn then appears interrupted.
Recovery only looks up the recorded turn. A crash before acceptance or before
the bridge persisted its map, or expiry of its ten-minute lookup window, can
leave the receipt unknown. Starts stay blocked; inspect the history. There is
no automatic retry or recovery across disposal of the sandbox.

A named fixture owner exercises `RunBridge` role, policy, preview, assurance
digest, ownership, rate and active-session checks. Each confirmation row is
single-use. This covers direct `confirm` policy only. Child-only cancellation,
delegated approval and general pause/resume are unavailable.

## Trusted local reads

`local_controller(root, project_id, socket, query='', session=None)` expects
the registry root and trusted operator-selected local agent socket. It pins the
unique active project root and checks registration again on navigation.
The operator has machine-wide privileges. This API is unsuitable for delegated
or remote users. Query filters recent authorized summaries by title, ID or
state. A session ID opens history directly. There are no mutation actions.

The service's `session` RPC can persist an interruption for stale running turns.
To avoid that write, the controller uses `RunBridge.view` with its record fetch
overridden to use the bridge's bounded, root- and ID-checked local file reader.
It requires readable records beside the socket. Service status, protocol and
root checks still apply. The controller depends on private bridge methods;
recheck this boundary when upgrading the service. The original snapshot API
continues to use the supplied bridge's own fetch behavior.

## Checks

`.venv/bin/python -m pytest -q tests/test_native_session*.py tests/test_native_journeys.py::test_session_search_and_recovery tests/test_native_workspace.py::test_local_service_scope`
passed 34 tests. The local test runs a real `AgentService` over a temporary Unix
socket with a seeded stale record, allows only status/list operations, verifies
unchanged bytes and checks wrong-root and archived-project rejection. Rehearsal
tests exercise lost acknowledgement, unknown and positive lookup, stale policy,
single-use confirmation, cancellation, continuation, workspace draft routing,
client and service replacement, tool decisions, symlink rejection, local
handoff readback, archive and restore, independent forks, unchanged parent bytes,
context and policy changes, fork receipt recovery, standalone questions,
checkpoint progress across restart, stale and consumed restores, fresh
consent, exact count ranges and cleanup. Scoped Ruff
checks passed. No production socket, model or graphical session was used.
