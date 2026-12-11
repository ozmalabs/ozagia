# Brief: gate assurance levels for policy changes

Owner: the project owner. Branch `gate-assurance`, worktree `.worktrees/gate-assurance`.
Do not commit from the worktree. The supervisor reviews your output and makes the commit.

## Goal

Policy changes for decisions, evidence and gate overrides must meet the assurance level
that their direction requires. A change that makes a gate stricter is easy to accept. A
change that makes a gate looser needs a fresh reauthentication, and a change that would
lower a physical setting needs a physical assertion. The goal is that one confirm click
cannot quietly weaken a gate, because a confirm click is the lowest level the console
offers.

## Scope

You may write these files:

- `src/ozagia/core/gate_policy.py`
- `tests/test_gate_policy.py`
- `docs/console.md`

You may read these files, but you must not change them:

- `src/ozagia/core/assurance.py`
- `src/ozagia/core/journal.py`

These paths are forbidden. Do not edit, create or delete anything under them:

- `src/ozagia/core/outcomes/**`
- `src/ozagia/core/webauthn.py`
- `tests/fixtures/**`

Anything that is not in one of these lists is out of scope. If you think you need a change
outside the write list, stop and say so in your report. Do not make the change.

## Rules that hold throughout

Fail closed. If the policy file cannot be read, the change is refused. It is never
replaced by a default policy, because a default could be looser than the one on disk.

Physical is never downgraded without a physical assertion. A physical assertion is a
security key signature over the change. A change that lowers a physical setting without
one is refused, whatever grant the requester holds.

Existing journal lines keep their hashes. New policy fields are written only when they
differ from their defaults, so a journal written before this change still verifies.

## Decisions

These were made by the owner and the maintainer. Do not reopen them in the code.

1. The owner decided that a change that loosens a decision or evidence level needs at
   least reauthenticate. A change that tightens needs only confirm. Decision d1 applies to
   the acceptance criteria a1 and a2.
2. The owner decided that a gate override may not be looser than the decision level it sits
   under. The override is refused with a reason. Decision d2 applies to criterion a3.
3. The maintainer decided that policy changes go through the journal only. Nobody edits the
   policy file in place. Decision d3 applies to rule i3.

## Acceptance

Each criterion below must hold before the work is reported as done.

- A loosening change without a reauthenticate grant is refused. The test
  `tests/test_gate_policy.py::test_loosening_needs_reauthenticate` shows it.
- A tightening change is accepted at confirm. The test
  `tests/test_gate_policy.py::test_tightening_needs_confirm` shows it.
- An override looser than its decision level is refused with a reason. The check
  `.venv/bin/python -m pytest -q tests/test_gate_policy.py` must pass.

## Checks

Both commands must pass before you report:

- `.venv/bin/python -m pytest -q tests/test_gate_policy.py`
- `.venv/bin/ruff check src tests`

## Open question

Whether the terminal path must follow the same loosening rule is not decided. Leave the
terminal path unchanged and list the question in your report.

## Background

The console has three places where a policy can be changed: the decision level, the
evidence level and the per-gate overrides. Each one has a level that the person must meet
before the change is written. Before this brief, the check on the level looked only at the
new value. A loosening that was requested with a confirm grant was therefore accepted, and
nothing in the journal showed that the level had dropped. That is the gap this brief closes.

Several earlier reviews found the same pattern: a brief claimed that a gate was enforced,
and nothing checked the claim. Write tests that would fail if the loosening rule were
removed from `gate_policy.py`. A test that only checks the accepted case is not enough.

## Reporting

Your report should list the files you changed, the output of both checks with their last
lines, and every place where the brief was silent. Keep the change small. Do not refactor
the policy reader, and do not change the web console. The only documentation change is in
`docs/console.md`, and it should describe the loosening rule in one paragraph.
