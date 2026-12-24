# Native project inspection and decision owner probes · 24 December 2026

**N2 local owner fixes verified; cross-host qualification open. N3 partial: interactive disposable board and read-only local inspection.** No production writer or new authority is exposed.

## N2: decision serialization and exact retries

The existing console runs on loopback with its test OIDC provider, disposable owner state, real grants, CSRF and assurance previews. Two clients reject the same optional pending gate. A barrier immediately before the real `OutcomeStore.record_decision` makes both observe pending. It changes timing only.

| Scenario | Observed outcome |
|---|---|
| Two sessions, same actor and key | One new decision, same record identity, no attempt. |
| Two approvers, distinct keys | Previously two decisions (cursor 3 → 5). Now one 201 and one 409, one new record (3 → 4), no attempt. |
| Changed detail, changed key or another signed-in operator after success | Changed detail previously received 201 duplicate. All three cases now return 409 `project_decision_conflict` with unchanged journal. |
| Altered decision after preview, changed revision, revoked role, expired reauthentication | Refused; journal unchanged. Expiry uses the test provider's shortened grant lifetime. |
| Discard HTTP result | A fresh Python process reads the original journal by idempotency key. Actor, intent, gate, revision, decision and detail match. No retry or new attempt. |
| Reviewed repository theme | Fresh settings readers see `dark` after apply and `auto` after guarded rollback. The original process retains the rollback object. |

`decide_gate` now composes the caller's precondition with a fresh revision, gate identity, expiry and prior-decision check under the existing `OutcomeStore.record_decision` journal lock. The lower-level trusted store still supports superseding records. Duplicate lookups check supplied keys and detail; existing callers may omit those fields. The console requires both and checks the actor on signed-in duplicate receipts. Local TTY retries retain their original confirmation behavior.

This tests two clients on **one server**, with one local journal. It does not establish cross-host exclusion, retirement, authorized remote receipt lookup, network outage behavior, process death during commit, native input parity or a safe writer handoff. The fresh process is a trusted owner-side diagnostic. U2/U3 remain separate regression fixtures. No worker was launched; the tests check canonical journal changes and attempts, without external dispatch instrumentation.

## N3: human work

`ozagia.native_projects.project_view(root, project_id)` takes the trusted **local registry owner root** and an explicit active project ID. `planning_view` supports the backlog owner's grouping, text search and blocked filter. Both return a title and rows with project-local work IDs, labels and details. Keep project identity alongside selection when switching projects. Local operator access is assumed; these functions have no authenticated principal and must not serve remote or multi-user requests.

The adapter checks current revision, work project and active link against the journal at the backlog cursor. Shared intents alone cannot confer visibility. Foreign dependency IDs are withheld. Stale or torn snapshots are refused; bounded results show a partial warning. Only explicit links are displayed. Evidence is counted as unverified references; raw references, intent text and registry paths are omitted. Work titles, identities and blocker text remain operator data.

`demo_view()` builds a temporary registration, goal, two dependent tasks and synthetic memberships. A contributor assigns a viewer, sets priority, records a blocker and attaches evidence through exact reviewed owner proposals. The function returns the same projection and deletes the fixture. Tests also cover competing previews, contributor revocation, revision changes, self/forward dependency rejection and refusal of a direct queued → completed transition. No model is required or invoked by these flows.

### Interactive controller

Keep `demo_controller(stack)` inside a `contextlib.ExitStack` for the session. The stack removes the real temporary registry and journal on exit. `local_controller(root, project_id, group_by="state", query="", blocked=None)` exposes inspection only. Both return `view()` dictionaries, accept `open(row_id)` for a displayed row and return `None` from `back()` at the board. `/group` switches between state, kind, assignee, priority, blocked status, milestone and due date while retaining filters and the selected work ID. Card details link to dependencies within the filtered board. History shows planning changes, transitions, artifact evidence and review events for that card, newest first, at the same journal cursor. History is informational; it cannot authorize acceptance.

In the demo, open `release`, choose `assign:reviewer`, then `approve`. Repeat with `priority:urgent`, `block` or `evidence`. Choices use synthetic people, a fixed blocker and numbered checklist references. Cancel or Back discards the proposal. Approval uses the original owner token and cursor; a competing journal append invalidates the proposal. `followup` → `create` adds a new task depending on the selected card through `OutcomeStore.add_work`, with a contributor check and revision guard. This creation path has no cursor guard. Existing edges cannot be rewritten.

### Saved board views · disposable Projects

Choose **Group by… / Timeline** → **Priority**, then **Saved views and filters** → **Filter by text…** and submit `installation`. Open **Saved views and filters** again and choose **Blocked only**. Each change returns to the board. Choose **Save current view…** and enter a name. Clear filters, change grouping and restore the named view to see the current matching tasks. Delete requires confirmation and leaves the active settings unchanged.

Controller actions: `/views` follows `/create`. Choose `query` then `submit(text)` (up to 256 characters, empty clears text), `blocked`, `unblocked`, `all` (both blocker statuses) or `clear` (reset both filters). Text matches title or description case-insensitively. Blocked includes unfinished dependencies. `/group` changes grouping. `/views` → `save` → `submit(name)` stores those three settings. Use the displayed `restore:<id>` or `delete:<id>` → `confirm`. Back or `cancel` discards a draft or pending deletion. Names are unique ignoring case, 1–64 printable characters without outer spaces.

By default each disposable controller holds up to 32 named views in memory and discards them on exit. Local inspection has no saved-view controls.

For cross-launch views, pass `demo_controller(stack, preferences=directory)` with an absolute `Path` to an existing, dedicated `0700` directory owned by the current user. Every launch starts with the unfiltered state board. Choose **Restore** to apply a saved view to the newly seeded backlog. Only explicit saves and confirmed deletions update `demo-projects-views.json` (`0600`). It contains the demo project ID, format version, view IDs and counter, names, grouping, text and blocker filters. Names and queries are plaintext. Cards, selection, timeline, workspace quick search and journal events stay out of preferences.

The controller refuses symlink paths, unsafe file types, multiple hard links, incorrect ownership or modes, and malformed or out-of-scope preferences. Writers lock the directory, compare the original file contents and directory identity, and atomically replace and sync the file. Reopen the demo after a competing update; an open menu keeps its launch snapshot plus its own successful changes. This assumes trusted local POSIX storage with directory `flock`, trusted ancestors and cooperating writers. It provides no cross-host coordination or protection against owner rollback. `tests/test_native_projects_preferences.py` covers interpreter restart, explicit restore, deletion, stale owners and unsafe storage.

### Planning changes and timeline

Open `review` → `due:2027-01-08` → `approve`, then `milestone:Draft` → `approve`. Back on the board, choose `/group` → `timeline`. Each row announces its date, milestone and title in text. Dated work appears chronologically, followed by unscheduled work. Opening a card and returning keeps focus on its ID after rescheduling. Only the disposable demo offers changes; it uses preset choices. Local timelines use the same read-only projection and filters.

| Reviewed operation | Journal event | Current-revision field and validation |
|---|---|---|
| `set_due_date` | `project_work.due_date_set` | `due_date`: exact `YYYY-MM-DD` calendar date without time or zone. |
| `set_milestone` | `project_work.milestone_set` | `milestone`: a nonempty single-line name up to 128 characters. No separate milestone registry. |
| `clear_blocker` | `project_work.blocker_cleared` | `resolution`: a nonempty single-line reason up to 2,000 characters. Requires an active manual blocker at preview and under the journal lock. |

The latest scheduled values replace prior values in the projection. The demo's `clear_blocker` → `approve` shows the recorded blocker and a preset resolution reason. A competing append makes the preview stale. Resolving the manual blocker leaves dependencies intact; a new blocker resets the current resolution. History retains earlier reasons. No lifecycle transitions, attempts or dispatch are involved. Production qualification remains open for keyboard interaction, iterations, estimates, labels, hierarchy, persistent saved views, membership UI, comments, notifications, comprehensive audit and acceptance.

Only the root board advertises `searchable=True`. The local Done page reads the projection only.

In the demo `due:custom`, `milestone:custom`, `block:custom` and (with an active blocker) `clear:custom` expose `view()["input"]` with a label and initial value. `submit(value)` accepts 1–1024 printable characters on one line without outer spaces. The owner still enforces calendar and milestone limits. Submission opens the usual proposal; approval writes the change. Changes during editing require opening the input again.

### Iteration planning · cycle 8

In `demo_controller(stack)`, open `review` → `iteration:custom` → `submit("Sprint A")` → `approve`. On the same card choose `estimate:custom` → `submit("3")` → `approve`. Each review shows the previous and proposed value, actor, project, goal, task, revision and cursor. `cancel` or Back discards the proposal. To remove a value choose `iteration:clear` or `estimate:clear` and approve separately. Completed tasks keep their planning history and cannot be edited.

Iteration names are case-sensitive, 1–64 printable characters without outer spaces. Estimates use whole points from 0 through 999, ASCII digits without leading zeros. Zero counts as estimated. The separate [capacity view](native-workspace-ninth.md) supports reviewed planning limits. No iteration calendar or velocity forecast is implied.

- Back → `/group` → `iteration` groups the filtered board and keeps focus on the work ID. Saved views can store this grouping. `local_controller(..., group_by="iteration")` and `planning_view(..., group_by="iteration")` support read-only inspection.
- `/group` → `iterations` shows **Iteration totals** for all visible tasks, then each visible iteration including **No iteration** when present. Each row reports completed/total tasks, completed/total known points, unestimated count and blocked count. In this example the board starts with 0/2 tasks completed, 0/3 estimated points completed and one unestimated task. Empty filters give a zero total; bounded snapshots retain the partial warning. Counts follow the board filters, independent of workspace quick search.
- Existing grouping and card actions retain their positions. Iteration and estimate controls follow the evidence action. The two new grouping choices follow Milestone summary. Task details, history and summary rows expose names and counts as text. Controller tests check this order; desktop assistive technology requires a separate host run.

Only the disposable controller writes `project_work.iteration_set` and `project_work.estimate_set`. The native projection folds matching `ozagia.task_planning.v1` data from the same journal snapshot, scoped to task, project, link, intent and current revision. Null clears the field. History retains earlier changes. The owner shares the comment approval guards below, including the contributor check, editing cursor and locked proposal reconstruction. Planning events are informational and confer no acceptance authority. They can invalidate a pending acceptance review. Closing the stack removes the journal; persisted view settings contain no task estimates or iteration assignments.

Regression: `.venv/bin/python -m pytest -q tests/test_native_projects_iterations.py --tb=short` covers review, cancel, clear, replay on owner reopen, filtered totals, completion, local refusal, malformed planning values, stale edits, competing writes, revision changes, permission changes and tampering.

### Labels and parent tasks · cycle 9

In the disposable controller, open `release` → `labels:custom` → `submit("Docs, Publication")` → `approve`. This replaces the list. Enter up to 12 comma-separated labels, each 1–48 printable characters after trimming spaces. Labels preserve spelling and order; duplicates ignoring case are refused. Choose `labels:clear` and approve to remove all labels.

On `release`, choose `parent:custom` → `submit("review")` → `approve`. Choose `inspect:review` to open the parent, then `inspect:release` to return to its child. These links appear only for cards in the current results. Details and cycle checks use the whole scoped project, including tasks outside the current filter. Each task can have one parent in the same project, link, goal and current revision. A missing task, self-link or longer cycle is refused. Submit a different ID to move the task or approve `parent:clear` to detach it. The hierarchy organizes tasks independently of dependency, blocker and Done rules.

New controls follow the iteration and estimate actions. Each proposal displays the current and proposed values and uses the comment approval guards below. Cancel or Back discards the change. Completed cards and local inspection offer read-only details and navigation. **Human change history** on the edited card shows previous and new values, actor and UTC time. Replay validates `ozagia.task_taxonomy.v1` data for `project_work.labels_set` and `project_work.parent_set` in journal order, skipping malformed, out-of-scope and cyclic changes. These informational events stay in the disposable journal and confer no acceptance authority.

`tests/test_native_projects_taxonomy.py` covers control order, editing, clearing, cancellation, navigation, history, cycle rejection, scope, malformed replay, local refusal and approval races. Desktop AT-SPI validation requires a separate host run.

### Task comments: disposable demo only

On an unfinished card choose `comment:custom`, enter 1–1024 printable single-line characters without outer spaces and submit. Review the exact text, actor, project, goal, task, revision and cursor. `approve` appends one `project_work.comment_added` event. Cancel or Back discards the draft. History reads comments newest first with actor and UTC time, including after reopening the owner. Only matching `ozagia.task_comment.v1` data for the visible task, project link and current revision is displayed. Local inspection omits comment bodies and offers no comment action.

The demo checks the editing cursor on submission and reconstructs the proposal under the journal lock, including contributor access, registry revisions, registration, task scope and journal head. A competing append or revoke/regrant invalidates approval. The separate registries and journal have no shared transaction. Comments are informational operator text; they confer no evidence or approval and trigger no notifications. Like any journal append, a comment can invalidate a pending acceptance review. The fixture provides no production writer, authenticated authorship guarantee or cross-host coordination.

### Human completion: disposable owner only

Open `review`. Choose each action below and **approve each separately**. Cancel leaves the journal unchanged.

1. `assign:editor` and `clear_blocker` (or enter a resolution with `clear:custom`). The original assignee is a viewer.
2. `human:start` transitions queued → running as the assigned editor. The task stays running through verification and review.
3. `human:verify` reads the task's bounded, regular text file from the disposable state directory. The owner compares its SHA-256 with the expected bytes pinned at fixture creation. Approval records canonical evidence referencing the start. The preview shows the text and digest.
4. `human:review` uses the separate auditor principal with project approver access. Approval records `project_work.artifact_approved` with the start and evidence IDs and digest.
5. `human:complete` requires a second explicit auditor approval. The running → completed transition cites all three records. Return to the board and repeat on `release`, which has no manual blocker. Added follow-ups have no pinned deliverables and cannot use this path.

`HumanAcceptance` binds each operation to the principal, active registration and link, task, current revision, journal cursor and head hash. Under the journal lock the owner reconstructs the proposal, rechecks grants, assignment, blockers, dependency completion receipts and state, and rereads the deliverable for verification, review and acceptance. `transition_work` and `record_evidence` accept optional preconditions through the existing locked write path. The normal state machine and quota/effect checks remain active. A journal append between verification and review or between review and completion requires fresh verification and review. The demonstration uses no model, attempt or worker.

The host simulates both identities. The demo verifies file integrity against a fixture manifest; it cannot establish that real installation or publication occurred. Grants and files have separate storage from the journal, so there is no cross-store transaction or cross-host exclusion. Local controllers stay read-only pending U4.

### Reopen and lost replies

After step 4 choose `reopen` (**Reopen acceptance owner**) on the card. The controller replaces its owner and store, reads the existing journal and opens Done. Check for **Review recorded**, go Back and approve `human:complete`. Reopen again and return to the board to start `release`. Reopening does not seed data, restore permissions, repin file contents or submit commands. This action recreates the owner in-process. The process-death test below runs two separate Python interpreters against the same disposable state. Closing the fixture's `ExitStack` still deletes that state.

The owner keeps private files under its own `.ozagia/human-acceptance/` (directory `0700`, receipts `0600`), outside the registered project. The scope includes owner, registration and journal location, project, intent, revision, both principals, trusted artifact manifest and both registry revisions. Any registry edit conservatively invalidates the scope, including revoke followed by regrant. The pilot may require a new fixture after such a change. It assumes trusted local owner storage, a trusted host and an append-only journal. It does not defend against rollback of the stores or an attacker with owner filesystem privileges.

Under the existing journal lock, `AcceptanceStore` wraps the single-record builder in `OutcomeStore._execute`. After the approval guard and builder succeed, it prepares the expected hash with the actual timestamp, previous hash and a fresh random idempotency key. It atomically replaces and syncs the private expectation before the journal append. A receipt requires both this expectation and the exact validated journal record at its sequence. A missing write, forged actor, copied proposal token or unrelated append cannot supply it. The adapter depends on the store's internal builder contract; the restart tests cover all four record types/operations.

`HumanAcceptance.reconcile(principal, preview, approval_token)` checks the original proposal against its journal prefix and current authority. It returns the original record, including after later appends, or `None` if the approved sequence is still absent. Conflicts fail closed. This lookup never writes to the journal. An explicit exact `approve` retry can return `duplicate=True` while the original record is still the head. Later appends invalidate the retry. Historical reconciliation cannot authorize a stale next step.

`tests/test_native_projects_restart.py` injects `os._exit` immediately before or after the real review append. A fresh interpreter either finds no record or recovers the exact review and completes the task once. Additional cases cover failed receipt sync, missing and exposed receipts, a forged review following process death, changed deliverable, stale revision, both principals' revocation, regrant, exact retries and read-only local refusal.

Restart regression: `.venv/bin/python -m pytest -q tests/test_native_projects*.py tests/test_native_workspace.py tests/test_intent_work_owner.py tests/test_intent_p1.py tests/test_intent_p2.py --tb=short` — 78 passed, 2 skipped. `.venv/bin/ruff check src/ozagia/human_acceptance.py src/ozagia/native_projects*.py tests/test_native_projects*.py` passed.

### Legacy refusal checks

In the disposable board open `review` → `evidence` → `approve` → `done`. Two text references are attached to a task assigned to the reviewer. A fresh journal read finds zero canonical evidence records. The demo asks the work owner for previews of `review_work` and `complete_work`. Both proposals are unsupported. Opening `release` → `done` still reports the unfinished dependency. No approval is attempted by the drill.

The regression also grants a distinct auditor contributor access. Their free-text previews receive the same refusals; passing an empty blocker reason fails validation. `OutcomeStore.transition_work` rejects queued → completed with `OutcomeTransitionError`. Both tests compare journal bytes before and after the refusal paths. `OutcomeStore.record_evidence` leaves source authentication to the caller. Neither matching actor names nor raw journal records supply the owner receipts required by the separate acceptance flow.

Third-cycle regression run: `.venv/bin/python -m pytest -q tests/test_native_projects*.py tests/test_intent_work_owner.py tests/test_intent_p{1,2}.py tests/test_intent_backlog_cli.py tests/test_native_workspace.py tests/test_outcomes.py tests/test_outcomes_e2e.py tests/test_outcomes_effects.py tests/test_outcomes_reachability.py tests/test_outcomes_settings_skill.py --tb=short` — 204 passed, 2 skipped. Covers both dependent deliveries, custom inputs, local refusal, revoked access, forged records, missing and changed files, stale review after blocker resolution and a competing append immediately before each locked write.

## Reproduction from `ozagia/`

```sh
.venv/bin/python -m pytest -q tests/test_native_projects*.py tests/test_intent_work_owner.py tests/test_intent_p2.py tests/test_intent_a4.py tests/test_intent_u2.py tests/test_intent_u3.py tests/test_auto_gates.py tests/test_console.py tests/test_console_oidc.py tests/test_outcomes_e2e.py tests/test_outcomes_effects.py tests/test_outcomes_reachability.py tests/test_outcomes_settings_skill.py tests/test_outcomes.py --tb=short
.venv/bin/python -m pytest -q tests/test_native_projects*.py tests/test_native_workspace.py tests/test_auto_gates.py tests/test_intent_u2.py --tb=short
.venv/bin/ruff check src/ozagia/native_projects.py src/ozagia/core/outcomes/gates.py src/ozagia/console.py tests/test_native_projects*.py
```

Owner and console regressions: 315 passed. Overlapping native workspace follow-up: 55 passed, 1 skipped (opt-in SDK + Qt display). Both former expected failures are regular passing tests. Ruff passed.
