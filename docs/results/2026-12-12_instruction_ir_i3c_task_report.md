# Instruction IR I3c: coordinator worker briefs from the confirmed map (task report, 2026-12-12)

Plan: [`docs/plans/2026-12-11_instruction_ir.md`](../plans/2026-12-11_instruction_ir.md), row I3c. Design:
[`docs/instruction_map.md`](../instruction_map.md). Worktree `.worktrees/i3c`, branch `instruction-ir-i3c`, base
`6275cae`. Nothing was committed, staged, stashed, reset or rebased. No model call, no agent service and no
network request was made. The plan doc was not edited, and `REPO_SHAPE.md` was not regenerated.

## Status

Built and verified. The coordinator now builds each worker's brief from the goal's confirmed map when there
is one. Without a confirmed map the worker prompt is byte-for-byte the one the committed coordinator builds.
The live OpenCode path was not run, so the write grant's effect on a real agent is unverified (see Risks).

## Files

Changed:

- `src/ozagia/harness/coordinator.py`
  - New `instruction_brief(store, intent_id, revision_hash, assignment, kind, edit_paths)` (lines 44-82). It
    returns `(task, digest, write)` and raises `InstructionRefused`.
  - New `InstructionRefused` (line 40) and `NO_CONFIRMED_MAP_NOTE` (line 34).
  - `batch(...)` takes `intent_id=None, revision_hash=None` and passes them to each `run` (lines 409-414).
  - `run(...)` takes the same two optional parameters (lines 472-473). It builds the brief before the prompt
    (lines 588-600), refuses a worker with `Blocked` before any admission, sends the brief in the prompt
    (line 607), uses the map's write grant for the worker's permissions (lines 600, 640), and writes
    `instruction_digest` to the worker record when a map applies (lines 508, and 475 for the initial value).
- `src/ozagia/harness/agent_workflow.py`: the two goal-bearing `batch` calls, in the follow-up path (lines 71-72)
  and the main dispatch (lines 184-185), pass `intent_id=admission.intent_id, revision_hash=admission.revision`.
- `tests/test_agent_terminal.py`: two `batch` test stubs (lines 294 and 433) accept `**_kwargs`. Their
  assertions are unchanged, because the workflow now passes two more keyword arguments.
- `docs/console.md`: one new subsection, "Worker briefs", at the end of "Goal instruction map" (line 1614 on).

New:

- `tests/test_coordinator_instruction.py`: 10 tests.

Not changed: `src/ozagia/core/instruction_map.py`, `instruction_store.py`, `harness/coordinator_admission.py`,
`terminal.py`, and the outcomes schema.

## Behaviour without a confirmed map

- Neither `intent_id` nor `revision_hash` given (all current callers outside the workflow): no store read. The
  brief is `assignment.task`, as before.
- Goal given, no confirmed map, no proposal: the brief is `assignment.task`. The grant is the edit paths given,
  as before. No digest is recorded.
- Goal given, no confirmed map, a proposal exists (carried forward or recorded): the brief is
  `assignment.task`, a blank line, and `Note: no confirmed instruction map for this revision.`. The proposal is
  not applied. The grant is unchanged.
- The prompt for the no-goal case is identical to the base commit's. Proof: `capture_prompts.py` ran the committed
  `6275cae` coordinator and the worktree with `run_turn` faked, for investigation, implementation and estimate
  kinds. The JSON output of both is identical (`cmp` gave no difference). The test
  `test_without_a_confirmed_map_the_brief_is_byte_for_byte_the_committed_one` pins the investigation prompt's
  SHA-256 prefix (`b56c464ac41cf048`) against the base output and checks that a goal with no map gives the same
  prompt.

## Behaviour with a confirmed map

- The brief is the assignment's task on the first line, a blank line, and the map's `brief_for_worker` text
  (`Goal: ...`, then the numbered `Requirements:`). The worker's scope is its edit paths, or for an implementation
  worker the map's write scope. Read-only paths are the map's. Forbidden paths are the map's.
- The worker's edit permission is the same write scope, so `environment(...)` grants `edit` only on those paths.
  Before this change an implementation worker without explicit paths had `edit` on `*`.
- Refusals. Each returns `(title, "Blocked", message, worker_id)`. No work item or attempt is created, and no
  model step is taken:
  - blocking findings from `dispatch_check`. Message: "The goal's instruction map has blocking findings, so no
    worker started: <code>: <message>; ...".
  - explicit edit paths wider than the map's write scope. Message names the paths.
  - an implementation worker when the map's write scope is empty. Message: "The instruction map allows no write
    path, so no editing worker started."
  - a revision that moved after planning. Message: "The goal changed after this work was planned, so no worker
    started."
  - an unreadable or altered map body, or an unknown goal. Message: "The instruction map refused this worker: ...".
- The digest is written to the worker record, `<store>/coordinator-workers/<worker id>.json`, as
  `instruction_digest`. It is written only when a confirmed map applied.

## Acceptance against the brief

1. Goal and revision threaded into `batch` and `run` as optional keyword arguments with `None` defaults.
   Evidence: `test_agent_terminal.py` (40 tests, all passing) calls `run` and `batch` without them.
   `test_batch_threads_the_goal_and_revision_to_each_worker` passes them through `batch`.
2. The confirmed map is loaded at dispatch through `instruction_store.status` and `read_map`. A carried or proposed
   map is never treated as confirmed. Evidence: `test_a_proposal_only_adds_one_note_and_is_never_applied`
   (prompt has no `Requirements:` or `Goal:`, and edit permission stays `*`).
3. With a confirmed map:
   - brief from `brief_for_worker`, task first: `test_brief_is_built_from_the_confirmed_map_and_grants_only_its_write_scope`
     and `test_the_agent_workflow_dispatches_its_worker_under_the_goals_confirmed_map` (the second goes through
     `AgentWorkflow.submit("/implement ...")`).
   - digest recorded: `test_the_digest_is_recorded_on_the_worker_record`, and the workflow test checks it.
   - scope refusal: `test_worker_edit_paths_wider_than_the_map_are_refused_before_any_work_is_admitted`.
   - block refusal: `test_map_with_blocking_findings_refuses_dispatch`.
4. No map, unchanged: `test_without_a_confirmed_map_the_brief_is_byte_for_byte_the_committed_one`, and the
   `capture_prompts.py` comparison described above.
5. Proposal-only note: `test_a_proposal_only_adds_one_note_and_is_never_applied`.
6. Tests: the six cases are covered. The file also has the revision-moved case, the empty-write case and the
   workflow case.
7. Docs: `docs/console.md`, "Worker briefs" only.

## Checks

Run in the worktree with `.venv/bin/python`, `cwd` set to the worktree.

- `.venv/bin/python -m pytest -q --ignore=tests/test_eval_resumption.py --ignore=tests/test_repo_shape.py`
  Last line: `9749 passed, 75 skipped, 17 warnings in 1017.27s (0:16:57)`. Exit 0. This run was before I tidied the
  import order and one blank line in `coordinator.py`, which I did afterwards. After the tidy I reran
  `tests/test_coordinator_instruction.py` and `tests/test_agent_terminal.py` (`50 passed in 7.04s`), and the prompt
  comparison (`PROMPTS_IDENTICAL_TO_BASE`).
- `.venv/bin/ruff check src tests`: `All checks passed!` (after the tidy as well).
- `.venv/bin/python scripts/docs/generate_docs.py --check`: `docs/reference is up to date (47 pages)`. Exit 0.
  The first attempt used the system Python and failed on `import ozagia`, so I reran it with the venv.
- `tests/test_eval_resumption.py`, alone (deselected in the full run): `70 passed, 15 skipped in 7.85s`.
- `tests/test_repo_shape.py`, alone (deselected in the full run): `2 failed, 11 passed in 28.26s`. Both failures are
  in `test_this_repository_*`. One asserts the title `# ozagia — repository shape`, but this checkout's directory is
  `i3c`, so the generated title is `# i3c — repository shape`. The other asserts `stable_same is True`. I did not
  find the cause of that one, and I did not run it against the base commit. I did not run it in the main checkout,
  which another session is using. I did not regenerate `REPO_SHAPE.md`.
- Flakes: none recurred in the full run.

Test counts: 10 new tests in `tests/test_coordinator_instruction.py`, all passing. `tests/test_agent_terminal.py`
(40) passes, and the related `test_instruction_carry.py` and `test_instruction_dispatch.py` pass too.

## Risks and gaps

- **Digest is not in the journal.** It is on the worker record only. The brief allowed either the attempt or the
  worker record. Putting it on the journaled work item needs a change to `harness/coordinator_admission.py`
  (`Admission.start`), which was not in the named file list. Refused dispatches are not journaled either.
- **The scope refusal is not reached from the terminal workflow.** `AgentWorkflow` gives workers no edit paths, so
  an implementation worker gets the map's whole write scope, and the "wider than" refusal only triggers when a
  caller passes `edit_paths`. The project runner passes `edit_paths` but has no goal, so it never gets a map. The
  refusal is tested through `run()` directly.
- **Write grant is a behaviour change under a map, and it is not verified live.** An implementation worker without
  explicit paths gets `edit` on the map's write globs. The glob semantics of OpenCode's permission `resource` were
  taken from the existing code and not run against a model.
- **Handover prompt.** The tools-off progress handover (`context_handover`) still summarises `assignment.task` only.
  A successor's prompt includes the brief, so it gets the requirements. The handover summary may not reflect them.
- **Roadmap-review and project-plan workers get no map.** They are dispatched by other paths in the workflow, and I
  did not thread them.
- **Note also for a recorded, non-carried proposal.** The brief's note appears for any proposal on the revision,
  not only a carried one. I read "only a carried-forward proposal" as "no confirmed map, and a proposal". If you want
  the carried case only, that is a one-line change in `instruction_brief`.
- **Stale text outside the allowed scope.** `instruction_map.py` (`brief_for_worker` docstring, "Not called yet") and
  `docs/instruction_map.md` ("Not yet") still say the coordinator is not wired. Neither file was in the write scope,
  so I left them for the supervisor.
- **Refusal output.** A refused worker appears as a `Blocked` report line with the message. The worker's transcript
  log still shows the assignment's own task, not the brief.

## Open questions

1. May `harness/coordinator_admission.py` be edited, so the digest and the refusal are journaled on the work item
   and the attempt?
2. Should roadmap-review and project-plan workers get the map too?
3. Should the planner's edit paths be parsed from its plan, so the scope refusal is reachable from the terminal?
4. Is a note for every proposal intended, or only for a carried one?
5. Should `brief_for_worker`'s "Not called yet" docstring and the two "Not yet" lines in `docs/instruction_map.md`
   be updated in this task or the supervisor's?
