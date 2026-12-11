# Brief: automatic gates (automatic-v1)

Owner: the project owner. Maintainer: the person who reviews policy changes.
Branch `automatic-gates`, worktree `.worktrees/automatic-gates`. Do not commit. The
supervisor reviews your output and makes the commit.

## Goal

Let a gate pass without a person in the loop, but only when the evidence in the graph and
the working tree supports it. The gate policy named `automatic-v1` lets an evaluator pass a
gate. The evaluator checks five conditions and passes the gate only when all of them hold.
Anything the evaluator cannot read counts as not passing.

## Scope

You may write these files:

- `src/ozagia/core/auto_gates.py`
- `tests/test_auto_gates.py`
- `docs/auto_gates.md` (new)

You may read these files, but you must not change them:

- `src/ozagia/core/gate_policy.py`
- `src/ozagia/core/journal.py`

These paths are forbidden. Do not touch them, in any form:

- `src/ozagia/core/outcomes/**`
- `tests/fixtures/**`
- `.ozagia/**`, which is the state directory. The evaluator reads it through the journal
  module only.

Anything outside these lists is out of scope. Report it instead of changing it.

## The five conditions

The evaluator passes a gate only when all five of these hold:

a. Every linked target of the goal is present in the graph.
b. No blocking review finding names a linked target.
c. The working tree is clean for the linked targets.
d. The test record is newer than the last edit to each target.
e. The gate's policy is `automatic-v1`.

If any condition cannot be read, the gate stays pending. Unknown is not passing. The
evaluator does not guess, and it does not fall back to a person's approval.

## Behaviour rules

The evaluator ticks every 15 seconds. Each tick reads the state and writes its result only
through the journal. It never writes a file of its own.

A person who decides an automatic gate uses the Confirm write path. This is decision d1.
It applies to acceptance criterion a2. The audit line keeps `assurance_level: automatic`,
and it records the person as the actor.

Evidence has no automatic form. A person records evidence at confirm. The owner decided
this, and it is decision d2. It applies to criterion a3.

An automatic per-gate override is valid only when the decision level is also automatic.
That rule is invariant i3. A per-gate override may not be looser than the decision level
it sits under. Criterion a4 covers this.

The maintainer decided that the reauthenticate floor applies to every setting, including
per-gate overrides. This is decision d3, and it applies to criterion a4. The floor applies
even when the setting is an evidence level, which is stricter than the decision alone
would require.

## Acceptance

- All five conditions a to e must hold for the evaluator to pass a gate. The test
  `tests/test_auto_gates.py::test_all_five_conditions_needed` shows it.
- A person deciding an automatic gate is recorded at confirm with `assurance_level` set to
  automatic. The test `tests/test_auto_gates.py::test_person_decision_uses_confirm` shows it.
- Evidence at the automatic level is refused, with a message that a person records it at
  confirm. Check `c1` must pass.
- A per-gate override looser than its decision level is refused. Check `c1` must pass.

## Checks

Both must pass before you report:

- `.venv/bin/python -m pytest -q tests/test_auto_gates.py`
- `.venv/bin/ruff check src tests`

## Open question

Should the evaluator's tick interval become a setting? Leave the interval at 15 seconds and
note the question in your report.

## Background

Before this change, a gate could only be passed by a person. The evaluator was added to
move the routine gates along. The risk is a gate that passes because the evaluator could not
see a problem. The five conditions are the answer to that risk. Each one reads a fact that
a person could otherwise forget to check.

The policy version in the journal is part of condition e. A gate that is later moved to a
different version stops being automatic, even if all the other conditions still hold.

Keep the evaluator cheap. It runs on every tick, so a gate whose policy is not automatic
should stop at condition e and read nothing else. Do not add a budget condition. The design
does not include one.

## Reporting

Report the files you changed, the output of both checks with their last lines, and each
place where the brief did not say what to do. Name the tests you added for conditions a to
e, because the supervisor will check each one.
