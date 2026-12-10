# Automatic gate assurance (R4b-3): task report

Branch `r4b3-automatic`, worktree `.worktrees/r4b3`, on top of `e557ceb`. Nothing
is committed. No model or live agent was called. The canonical checkout and
`REPO_SHAPE.md` were not touched.

## What changed

Automatic is now an available level for gates. The gate policy approves a
pending gate when every condition of `automatic-v1` holds, records the
approval as a journaled decision attributed to `policy:<project>@<version>`,
and audits it. A person may still decide an automatic gate at Confirm. A
switch to automatic needs a fresh sign-in. The Needs you inbox shows
policy approvals as quiet aware entries for seven days.

Files:

- `src/ozagia/core/auto_gates.py` (new, ~265 lines). `CONDITIONS`
  (line 45), `actor_for` and `policy_version_of` (59, 64),
  `idempotency_key` (71), `_conditions` (80-119), `_audit` (128),
  `_decide` (150-192), `evaluate` (195-258), `MIN_INTERVAL_S = 15`.
- `src/ozagia/core/gate_policy.py`:
  - `AUTOMATIC` and `REAUTHENTICATE` constants.
  - `required_level` (177-207): a change that makes any level automatic needs at
    least `reauthenticate`.
  - `decision_binding` (210-219), moved from the console so the evaluator and
    the console compute the same digest.
  - `held_effective` (415-425): the verified policy, read under the policy lock.
- `src/ozagia/console.py`:
  - Level tables (around line 1499): `automatic` joins `_SIGNED_IN_LEVELS` and
    loses its refusal.
  - `_decision_binding` delegates to `gate_policy.decision_binding`.
  - `AutoDecider` class (261-308): `tick()`, `start()`, `stop()`, and the
    daemon loop.
  - `_checked_auto_decide_interval` (311-326).
  - `create_server(..., auto_decide_interval)` (line 416; validation at 495,
    attached at the end).
  - `serve(..., auto_decide_interval)` (523; starts and stops the thread).
  - `--auto-decide-interval` in the parser, passed through `main` (6721).
- `src/ozagia/access_cli.py`: `ozagia access policy decide [--project ID]
  [--dry-run]` (`_decide_main`, line 133).
- `src/ozagia/core/attention.py`: `RANK_AWARE = 6` (after `RANK_STALE`),
  `AWARE_WINDOW_MS` (seven days), `_automatic_approvals` (160-173),
  `derive(projects, now_ms=None)`, and the `aware` coverage entry.
- `web/src/lib/assurance.ts`: `AUTOMATIC_CONDITIONS`, `automaticNote()` and
  `actorLabel()`.
- `web/src/components/ops/EvidenceAndGates.svelte`: the automatic note in the
  preview.
- `web/src/components/ops/GatePolicy.svelte`: when automatic is chosen, the
  conditions and the sign-in requirement are shown in the change dialog.
- `web/src/components/GoalHistory.svelte`: the actor shows as "Gate policy
  proj.v3" for policy decisions. The raw value stays in the tooltip.
- `web/src/components/InboxItem.svelte`: the `aware` kind ("Approved
  automatically") renders with the `ambient` row token, which is the lowest
  existing attention style. It never notifies, because only `urgent` items cue.
- `web/src/lib/types.ts`: the `aware` kind is documented.
- `docs/console.md`: Automatic section, option row, policy CLI, attention row.
- The committed bundle under `src/ozagia/console_web/` is rebuilt
  (`index-D5xlf69F.js`, `index-47ZesmnY.css`; the old files are removed).

Tests and fixtures:

- `tests/auto_gate_fixtures.py` (new): a repository with a real applied effect
  and a passing validation, plus an owner policy helper.
- `tests/test_auto_gates.py` (new, 19 tests).
- `tests/test_console_auto_gates.py` (new, 11 tests).
- `tests/test_console_oidc.py`: 3 new signed-in tests. The automatic case
  moved out of the refusal parametrisation.
- `tests/test_attention.py`: 5 new aware tests. The `derive` monkeypatch now
  takes `now_ms`.
- `tests/test_gate_policy.py`: 7 new `required_level` cases and 1 new test.
- `web/tests/assurance.test.ts` (+2), `web/tests/inbox.test.ts` (+1),
  `web/tests/aware_item.test.ts` (new, +2).
- `web/e2e/automatic.spec.ts` (new, 2 Firefox tests). The fixture
  (`web/e2e/serve_oidc_fixture.py`) gains a `policy` project. Its first gate
  is approved by the evaluator before the server starts. Its second gate is
  still pending for the preview. `web/e2e/playwright.config.ts` runs the spec in
  `firefox-signin`.

## Interfaces

CLI, decide pass:

```text
ozagia access policy decide [--root OWNER] [--project ID] [--dry-run]
```

Output has one line per gate: `approved P I G as policy:P@V`, `would approve ...
(dry run)`, `left pending P I G: <unmet conditions>`, or `error: ...`. A summary
line follows. Exit 0, or 2 when an error row exists, when no projects are
registered, or when `--project` names an unknown project. It needs no terminal.

Console flag:

```text
python -m ozagia.console ... --auto-decide-interval SECONDS
```

- Off by default.
- Refused below 15, for booleans and non-integers, on a public read-only
  console, and where the console does not accept writes (a remote token console,
  or OIDC without `--allow-remote-writes`). Every refusal is a `ConsoleError`
  (exit 2 from `main`).
- Runs `AutoDecider.tick()` in a daemon thread. It logs approvals at INFO,
  errors at WARNING, and skipped gates at DEBUG. It stops when `serve()`
  returns.

No HTTP endpoints were added. The access audit line for each decision:

```json
{"route":"policy:auto-decide","issuer":"ozagia-policy","subject":"proj.v1",
 "project_id":"proj","intent_id":"...","gate_id":"...","assurance_level":"automatic",
 "assurance_policy_version":"proj.v1","binding_digest":"<64 hex>",
 "status":201,"record_id":"or-...","duplicate":false}
```

Status is 201 for a new decision, 200 for a duplicate, 409 for a stale write
and 503 for another outcomes error.

## How each condition is evaluated

Evaluation happens in `auto_gates._conditions`, against
`OutcomeStore.materialize()`. The decision path then repeats it on a fresh read.

| Condition | Evaluated with |
| --- | --- |
| a. pending, current, required, current revision | `gates.gate_status()`. Its `required`, `status` and `reason` fields are used. The revision is compared with `intent.revision_hash`. |
| b. active intent, linked to the project | `intent.state in records.ACTIVE_INTENT_STATES`. The link check is `state.project_links_for()` filtered by `project_id`. Unlinked goals are skipped with no row. |
| c. refs resolve to current passed validation | `gates._validation_records(store, state, intent, refs, revision_hash, target)`, the function `gate_status` and the satisfaction path use. No refs means unmet. |
| d. no unresolved effects | `store._unresolved_effects(state, intent_id)`. |
| e. policy still says automatic | `gate_policy.held_effective()` on the decision path, which is the same verified read as `effective()`. |

Private helper imports: `_validation_records` (gates.py) and
`_unresolved_effects` (store.py). `worker.py` and `portable_checkpoint.py`
already import `_unresolved_effects` the same way. Neither module was edited.

## Write path and race handling

1. `evaluate` lists gates on linked goals. It skips decided gates. A gate whose
   policy is not automatic gets only the policy reason, with no target reads.
   For automatic gates it runs `gate_status` and `_conditions`.
2. `_decide` takes `gate_policy.held_effective()`, which holds the policy lock
   for the rest of the call. It runs `_conditions` again on a fresh read.
3. `decide_gate(..., revision_hash=current, actor=policy:…, detail=…,
   idempotency_key=auto-<digest>)` records the decision. The outcomes store
   checks the revision under its own lock.
4. The audit line is appended under an `flock` on `access/audit.jsonl`.

The policy lock covers the check and the write. A policy change from the CLI or
the site takes the same lock, so the two cannot interleave. The revision race is
covered by the store's fence: a decision for a stale revision raises
`OutcomeStaleError`, the audit records 409, and nothing is recorded.

## Decisions where the brief was silent

1. A person deciding an automatic gate uses the Confirm write path. The
   preview says `automatic`, `available: true`. The audit line keeps
   `assurance_level: automatic`, the level in force, and the actor identifies the
   person.
2. Evidence has no automatic form. A person records it at Confirm. The preview
   for evidence at automatic says so. This is the reading of "humans record it at
   Confirm".
3. The reauthenticate floor applies to any setting. That covers the decision
   level, the evidence level and per-gate overrides. The brief named the first
   two. The evidence case follows the same rule, and it is a stricter choice.
4. `automatic-v1` has five conditions, a to e, as the design lists them. The
   brief's example also mentioned a budget. There is no budget condition, because
   the design's list does not include one.
5. For a gate whose policy is not automatic, the evaluator reports only the policy
   reason. It does not read targets or run the other conditions. This keeps the
   15-second tick cheap, and the dry run is less detailed for those gates.
6. Unlinked goals are not considered, so they produce no row.
7. An aware entry's item title is the goal's title. Its member label is "Approved
   automatically by policy <version>". The row uses the `ambient` token.
8. The composer test expectation changed from `['Working']` to
   `['Working', 'Policy']`. The e2e user gets the approver role on the new policy
   project, and the composer lists every project where the user can create goals.
   The order follows registration order.
9. An automatic gate override is valid only when the decision level is also
   automatic. That follows the existing rule that an override may not be looser
   than the decision level, so `normalize_policy` refuses the other combinations.

## Checks

Results from the final run in the worktree:

- `.venv/bin/ruff check src tests`: `All checks passed!`
- `.venv/bin/python -m pytest -q --deselect tests/test_eval_resumption.py --deselect tests/test_repo_shape.py`:
  `8832 passed, 60 skipped, 98 deselected in 871.57s`. The two deselected files
  fail here on a missing `docs/results/intent_to_outcomes_stage3_v5_…md`, which
  exists only in the canonical checkout. Both are deselected per the brief.
- `npm --prefix web run check`: `svelte-check found 0 errors and 0 warnings`.
- `npm --prefix web run test`: 116 passed (8 files).
- `npm --prefix web run build`: built, bundle rewritten.
- `npm --prefix web run verify-build`: `committed build matches a fresh build (5 files)`.
- `npm --prefix web run e2e`: 57 passed (`firefox`, `firefox-signin`; the
  Chromium project is off, as before).

Targeted runs: `test_auto_gates.py` 19 passed, `test_console_auto_gates.py` 11
passed, `test_attention.py` 21 passed, `test_gate_policy.py` 57 passed,
`test_console_oidc.py` 88 passed.

## Not done

- Gate effect classes and per-class defaults. Gates have no effect class yet.
- Budgets as a condition.
- Finalizing a goal after an automatic approval. The decision is recorded, but
  satisfaction is still a separate step, as it is for a person.
- A real hosted run. The flag is not added to `~/code/setup`, and the hosted
  service has not been started with it.
- `REPO_SHAPE.md`, which the brief said not to regenerate.
- The plan's R4b-3 checkpoint. The supervisor owns that.
- Capabilities catalogue entry. The catalogue tests pass without one.

## Risks and open questions

- **Private imports.** `auto_gates.py` imports `_validation_records` and
  `_unresolved_effects`. A rename in outcomes breaks the module at import time.
  Tests catch that. Making them public would be a small outcomes change, which
  this task did not allow.
- **Evaluator cost.** Each automatic pending gate calls `gate_status` and the
  validation resolution, and each call replays the journal. The pass is
  O(gates × journal size) every interval. Nothing was measured on a large
  journal.
- **Audit growth.** The evaluator appends to `access/audit.jsonl` and does not
  rotate it. The console's own `_audit` rotates at 10 MiB. A decision that keeps
  failing at the write fence would add one 409 or 503 line per pass. That should
  be rare, but nothing caps it.
- **Policy lock held across the store write.** A policy read on the site waits
  for the lock during a decision write, which includes an fsync. Short, but
  visible under load.
- **Automatic is not a person.** Its decisions do not check the approver's
  Physical or Re-authenticate levels. Only the policy level and the conditions
  govern them. That is the design. An owner who wants a person in the loop
  should leave the gate at Confirm.
- **Open question for the owner:** should an automatic approval also finalize
  the goal? The brief and the design say no.
- **Open question for the owner:** is treating a person's decision at an
  automatic gate as a Confirm-level decision correct, with the audit line saying
  `automatic`? Alternatively the audit could record `confirm`.
- **Open question for the owner:** the evidence level set to automatic needs a
  fresh sign-in. The brief named only the decision level, so this is stricter
  than the brief required.

## Supervisor follow-up after review

The review (`2026-12-11_r4b3_review.md`) gave approve-with-fixes.

- **B1 (a rejection overwritten by an automatic approval).**
  - `record_decision` and `decide_gate` take an optional `precondition`. It runs
    under the journal lock as the decision is appended.
  - The evaluator uses it to refuse when the gate was decided meanwhile, the
    revision moved, the goal stopped being active or linked, or an effect needs
    reconciliation.
  - A first attempt that refused every second decision in the store broke
    designed behaviour: a later rejection supersedes an approval
    (`test_outcomes_settings_skill.py`). It was reverted.
  - The store change is opt-in, and the outcomes journal schema is unchanged.
- **B2 (contributor self-approval with borrowed validation).**
  - The console refuses evidence with the validator's source.
  - `automatic-v1` also needs an applied effect on the goal that matches the
    gate's target and action digest.
  - A per-gate override now applies to every gate for the same target and
    action digest, for people as well as the evaluator. This closes the
    route of re-requesting under a new gate ID.
  - The policy dialog and `docs/console.md` state that no approver is
    involved at Automatic.
- **Non-blocking fixes made:**
  - The evaluator decides only gates labelled `stage1-policy.v1` or
    `project-operator.v1`.
  - Expiry is checked at write time.
  - Aware entries are capped at 50 per project and excluded from the Needs-you
    count (`aware_count` is reported separately).
  - The goal page shows who decided each gate.
  - A person's decision at an automatic gate is reported and audited as
    `confirm`.
  - Audit writes rotate at 10 MiB.
- **Left open:**
  - The audit line is lost if its write fails after the decision.
  - Rotation can race between two writers.
  - The policy lock is held during the target hashing.
  - The cost per tick is unmeasured on large journals.

  The background evaluator stays off by default.
