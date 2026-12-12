# Instruction IR I3: carry-forward, dispatch checks and run binding (task report, 2026-12-12)

Plan: [`docs/plans/2026-12-11_instruction_ir.md`](../plans/2026-12-11_instruction_ir.md). Design:
[`docs/instruction_map.md`](../instruction_map.md). Worktree `.worktrees/i3`, branch `instruction-ir-i3`,
base `4a5fefd`. Nothing was committed, staged, stashed or reset. No model call and no network request
was made. The forbidden files (coordinator, agent_workflow, terminal, the eval modules, and the rest of
the list) were not touched.

## Status

- Part 1 (carry-forward): done, with one deviation (below).
- Part 2 (site runs use the goal's map): done for the Runs page. The Run lens follow-up box is not
  done: its goal can be outside the project, and the run view does not say so (below).
- Part 3 (dispatch checks): done for confirmation, the CLI, runs and `brief_for_worker`. The coordinator
  does not call `brief_for_worker` (its file is blocked).
- Part 4 (tests and docs): done, with the test counts below.
- Plan status: per the supervisor's note, `docs/plans/2026-12-11_instruction_ir.md` is not edited here. The
  status for the phases table, to be applied on main: **I2: done.** **I3: done except the coordinator
  integration** (blocked: its worker briefs are in a file this task may not edit). I0, I1 and I4 are not
  changed by this task.

## Files

New:

- `src/ozagia/core/instruction_map.py` (changed, see below): `dispatch_check`, `decision_polarity`,
  `blocking`, `summarize`; `conflicts_with` on decisions; `brief_for_worker(..., scope_root=)`.
- `tests/test_instruction_dispatch.py`: 50 tests for the checks, the lexicon, the schema field and the worker brief.
- `tests/test_instruction_carry.py`: 22 tests for carry, confirm, the store-level refusals.
- `tests/test_instruction_carry_bridge.py`: 10 tests for run text, preview facts, length refusal, omit and the blocked refusal (real service).
- `tests/test_console_instruction_carry.py`: 6 tests for the revise route, the panel, one-step confirm, a blocked confirm, and the gate state.
- `tests/test_instruction_check_cli.py`: 12 tests for `ozagia instruction check`, the carry lines of `show`, and confirm of a carry.
- `web/src/components/RunInstructionNote.svelte`: the composer's map note and the "Send without the map" choice.
- `web/tests/run-instruction.test.ts`: 14 tests (note text, gate text, goal fields, the goal runs route, the note component).
- `web/e2e/carry.spec.ts`, `web/e2e/serve_carry_fixture.py`: one Playwright test for carry-forward confirm (port `port + 13`).
- `docs/results/2026-12-12_instruction_ir_i3_task_report.md`: this report.

Changed:

- `src/ozagia/core/instruction_store.py`: `Slot.derived_from`, `Carry`, `Status.carry`, `_carry`, `_changes`,
  `record_carry_forward`, `_write_carry`, `carry_for_run`, `carry_note_for_run`, `_refuse_on_blocks`,
  `InstructionError.details`, `scope_root` on `set_map`, `confirm`, `requirements_for_run`.
- `src/ozagia/core/agent_bridge.py`: `RunError.details`, `omit_instruction` (submit key), `_RunInstruction`,
  `_apply_instruction`, `_instruction_facts`, `_with_instruction(state=)`, `StartPlan.instruction`, the
  preview's `instruction` block and its refusals.
- `src/ozagia/console.py`: `_instruction_panel` (carry, findings, `can_confirm`), `_gate_instruction`,
  `_carry_forward_after_revision` (called after `/api/intent/revise`), `scope_root` on confirm.
- `src/ozagia/instruction_cli.py`: `check` (file or goal), carry lines in `show`, `scope_root` on set and confirm.
- `web/src/lib/instruction.ts`, `types.ts`, `run-api.ts` (`RunGoal`, `goalFields`, options on preview and
  start), `routes.ts` (`/p/:project/g/:goal/run`, `href.goalRun`), `App.svelte`, `routes/Runs.svelte` (goal
  context, live note, omit choice), `components/InstructionMap.svelte` (carry, "What changed", findings,
  "Confirm for this revision"), `components/GoalOverview.svelte` (link to the goal's runs),
  `components/ops/EvidenceAndGates.svelte` (gate instruction line), `web/tests/instruction.test.ts`
  (fixtures updated, 8 tests added), `web/e2e/playwright.config.ts`.
- `docs/console.md`: the "Goal instruction map" section only (replaced to the end of the file, the
  section's own heading onwards). `docs/instruction_map.md`: schema, carry, runs, gate, CLI, console,
  checks, and "Not yet" updated.
- `docs/reference/cli/ozagia.md`: regenerated for `instruction check`. `REPO_SHAPE.md`: not touched.
- `src/ozagia/console_web/`: rebuilt. The two old hashed assets were removed and two new ones added.

## Event use

No new event kinds. Two uses of the existing `instruction.map_set` and `instruction.map_confirmed`:

- `instruction.map_set`, `mode: proposal`, data `{revision_hash, digest, mode, derived_from:{revision_hash, digest}}`.
  Written by `record_carry_forward` (site revise route) and by `confirm` when the carry was not recorded.
  The idempotency key is `instruction-carry-<hash of intent, revision and digest>`.
- `instruction.map_confirmed` as before. It is written only after the dispatch checks pass.

The map body stays in the content store (`instruction_maps/<digest>.json`). Carry does not copy it.

## Carry-forward (Part 1)

- Recorded at once on the site: after `/api/intent/revise` succeeds, `record_carry_forward` runs. A failure
  is logged and does not undo the revision. The goal page then still offers the carry.
- Lazy: `status_for_state` computes `Carry` from the goal's revisions. The newest earlier revision with a
  confirmed map is the source. `Carry.recorded` is false until something journals it.
- Confirm: `confirm` on the carried digest runs the checks, then journals the proposal, then the confirmation.
  One request.
- `Carry.changes` lists the requested outcome (before and after), criteria added and removed, and changes to
  the project reference, interpretation and context refs. An unchanged goal reads "unchanged".
- While unconfirmed: the run text gets `No confirmed instruction map for this revision; the previous one
  (digest <12 chars>) is proposed and is not applied to this run. The run text says so.` The run binding
  carries no map digest (the digest is shown in the preview facts only). The gate binding carries none,
  and the gate preview says so. `ozagia instruction show` prints the carry and its confirm command.

**Deviation.** The brief says to record the carry "on the first view or confirm". Reading the panel records
nothing. The console's GET routes are read-only by contract, and a read-only console or a viewer would write
to the journal. The carry is recorded on the site revise route and on confirm. The panel and `show` show it
before then.

## Dispatch checks (Part 3)

`dispatch_check(map, *, scope_root=None, inherited=None)` returns `{code, severity, nodes, message}`.

| Code | Severity | Rule | Escape |
|---|---|---|---|
| `unverified_acceptance` | block | acceptance with empty `verified_by` | none (see below) |
| `unknown_check` | block | `verified_by` entry is neither a check id nor a `tests/` path | none (see below) |
| `scope_conflict` | block | write entry equals or glob-overlaps a forbidden entry; forbidden entry matches every write entry; write entry outside `scope_root` (only when given) | decision whose `conflicts_with` names all nodes of the finding |
| `decision_conflict` | block | two decisions share an `applies_to` target with opposite polarity | decision whose `conflicts_with` names both |
| `decision_conflict` | block (with `inherited`) | inherited invariant changes base text with no decision whose `applies_to` names it | decision with that `applies_to` |
| `dropped_inheritance` | block (with `inherited`) | base rule has no invariant with that `derived_from` | decision whose `conflicts_with` names the base rule id |
| `decision_conflict` | warn (without `inherited`) | inherited invariant with no decision `applies_to` it | decision, or pass `inherited` |
| `empty_goal` | warn | goal blank, or no acceptance | |
| `no_checks` | warn | no `checks` | |

Decision escapes use `conflicts_with`, the edge the SDK draft names for resolved conflicts. A resolving
decision is never one of the decisions it names. `conflicts_with` is validated as a list of non-empty
references (`validate`).

**Lexicon** (whole word, case-insensitive; implemented in `instruction_map.py`):

- forbid phrases: `must not`, `must never`, `may not`, `not allowed`, `not permitted`, `can't`, `cannot`,
  `do not`, `don't`, `never`, `forbidden`, `forbid`, `forbids`, `prohibit`, `prohibits`, `disallow`,
  `disallows`, `refuse`, `refuses`, `reject`, `rejects`.
- allow words, checked after the forbid phrases are removed: `allow`, `allows`, `allowed`, `permit`,
  `permits`, `permitted`, `must`, `may`, `required`, `requires`.
- polarity is forbid if only forbid phrases are present, allow if only allow words, and none if both or
  neither. Only opposite known polarities on a shared target are a conflict.

**Glob rule.** Overlap is `fnmatch` in either direction on the literal strings. `*` matches `/`, so a glob
can over-report. That is why every scope block has an escape.

**Enforcement points.** `confirm` and a confirmed `set_map` refuse blocks before anything is journaled
(`dispatch_blocked`, 409, with `details`). Warnings never refuse. `requirements_for_run` refuses a confirmed
map with a block (`instruction_blocked`, 409). The bridge's preview returns the findings. The CLI `check`
exits 1 on a block. `brief_for_worker` checks both the map and the narrowed worker scope.

**Not escapable (deviation).** The brief asks for a decision escape on every block. `unverified_acceptance`
and `unknown_check` have none. `validate` already refuses both at confirmation, so the only real fix is a
verifier or a check. A waiver decision would have to loosen that rule. This needs your decision.

## Binding and run text (Part 2)

- Runs page with a goal (`/p/<project>/g/<goal>/run`, linked from the goal's Overview): sends `intent_id`.
  The composer shows, as the person types (debounced preview), the map's digest, its rendered length, the
  combined length and the 8,000 limit.
- Over the limit: the preview returns `available: false`, `reason: instruction_too_long`, and `instruction`
  with `rendered_length`, `combined_length`, `limit`, `fits: false`. The submit route refuses too. The site
  offers "Send without the map", which sends `omit_instruction: true`. The preview then reports state
  `omitted`, the binding has no map digest, and the text is the person's message alone.
- A blocked goal map refuses (`instruction_blocked`), and the preview carries the findings.
- Gate preview: `instruction: {state, digest, carried_digest}`, shown as a line for decisions.

**Not done: Run lens follow-ups.** I first sent `intent_id` from the Run lens, and it broke follow-ups in
the e2e suite: "this goal is not in this project". A run's goal can belong to another project, the bridge
refuses it, and the run view does not report visibility. I reverted `Run.svelte` to base. A follow-up
therefore does not name the goal. This needs the run view to report whether the goal is visible in this
project.

**Omit note.** I first added a sentence to the text when the map was omitted. That sentence could push a
near-limit message over the limit, so the omit case now adds no text. The preview and the turn's lack of a
digest show the choice.

## What the coordinator still needs

The coordinator is blocked (`src/ozagia/harness/coordinator.py`, staged elsewhere). Once it can be edited:

1. Thread the goal id into `Coordinator.batch(...)` and `Coordinator.run(...)` (today they take none).
2. Load the map at dispatch: `status = instruction_store.status(store, intent_id)`, then
   `doc = instruction_store.read_map(store, status.effective_digest)` when it is not None.
3. In `run`, call `brief_for_worker(doc, {"write": edit_paths, "read_only": [...]}, scope_root=<project root>)`
   in place of `assignment.task`, and record the digest on the worker event.
4. Catch `InstructionMapError`. A worker whose paths widen the scope, or whose map has a block, is refused.

Without a confirmed map nothing changes.

## Checks

Run in the worktree with its own `.venv`. Full Python run:

- `.venv/bin/python -m pytest -q --ignore=tests/test_eval_resumption.py --ignore=tests/test_repo_shape.py`.
  Last line: `1 failed, 9687 passed, 63 skipped, 17 warnings in 961.13s (0:16:01)`.
  The failure is `tests/test_opencode_plugin.py::test_hello_is_sent_once_on_its_own_connection`, a hello
  ordering assertion that ran while the e2e suite was loading the machine. Run alone it passed 3 of 3
  (`1 passed in 0.18s`, `0.15s`, `0.16s`). The SIGINT resumption test was not run and was not needed.
  No toy-adder tests were deselected in this run.
- `.venv/bin/ruff check src tests`: `All checks passed!`
- `npm --prefix web run check`: `svelte-check found 0 errors and 0 warnings`.
- `npm --prefix web run test`: `Tests 305 passed (305)`, 15 files (283 before; +22 new).
- `npm --prefix web run build`: built; `npm --prefix web run verify-build`: `committed build matches a fresh build (5 files)`.
- `npm --prefix web run e2e` (final run, after the rebuild): `260 passed (1.9m)`. This includes the new
  `firefox-carry` test. An earlier run had 3 failures from the reverted Run lens change; the rebuild fixed them.
- `python scripts/docs/generate_docs.py --check`: `docs/reference is up to date (47 pages)`.

## Test counts

- New Python tests: 100 (dispatch 50, carry 22, carry bridge 10, console carry 6, check CLI 12).
- Existing instruction tests still pass: `test_instruction_map`, `_store`, `_bridge`, `_cli`, `console_instruction`
  (99 in the targeted run before the new tests were added).
- New Vitest: 22 in `instruction.test.ts` (14 before), 14 in `run-instruction.test.ts`.
- New Playwright: 1 (`carry.spec.ts`).

## Risks

- **False blocks.** The lexicon and the glob rule are conservative but not exact. A false block costs an
  override, and the only override is a decision with `conflicts_with`.
- **Carry is broad.** A revision that only rewords the goal still carries the map. The panel shows the
  changes, and the person decides.
- **Lazy carry costs a scan.** Each panel view replays the goal's instruction events once per earlier revision.
  Goals with many revisions will feel it. Not measured.
- **Gate previews.** A carried map makes a gate preview say "binds to no map", which could surprise an approver.
- **Content store is outside the journal.** A missing body still fails closed, as in I2.
- **Run lens has no goal** (above). A follow-up in a goal's run sends no map.
- **Unverified criteria have no decision escape** (above).
- **Coordinator** is not wired, so a coordinator run still ignores maps.
- **Flake.** The OpenCode plugin hello test failed once under load and passed alone.

## Open questions

1. Should `unverified_acceptance` and `unknown_check` get a waiver decision, which would loosen `validate`?
2. Should the run view report goal visibility, so the Run lens can send `intent_id`?
3. Should carry-forward be recorded on a read path (the brief's wording), against the console's read-only GET rule?
