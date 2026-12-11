# Brief: who may start runs, with run policy presets

Owner: the project owner. Reviewer: the maintainer. Branch `run-policy`, worktree
`.worktrees/run-policy`. Leave the work uncommitted for the supervisor.

## Goal

The owner's direction was that no single answer should decide who may start an agent run.
Each project chooses. The default is one person, and switching to a team is one command or
one choice in the editor. This brief adds the run part of the gate policy, the request
store for team runs, and the bridge changes that read the policy.

## Scope

You may write these files:

- `src/ozagia/core/gate_policy.py`, which gains an optional `runs` object
- `src/ozagia/core/run_requests.py` (new), the store for run requests
- `src/ozagia/core/agent_bridge.py`
- `tests/test_gate_policy_runs.py` (new)
- `docs/console.md`

You may read these files and must not change them:

- `src/ozagia/access_cli.py`, which the policy command uses; its flags are not part of this brief
- `src/ozagia/core/attention.py`, which shows run requests in the inbox

These paths are forbidden:

- `src/ozagia/core/outcomes/**`
- `web/e2e/**`
- `.ozagia/**`, the state directory

## Invariants

Run policy presets only write fields. A preset is a shorthand for four field values, and
a field flag given on the command line overrides the preset.

Loosening a run field needs at least reauthenticate. A field loosens when the start role
moves down, when approval drops from approver to none, when the level drops, or when quota
checking is turned off.

Tests never use the real agent service socket. The test fixtures record a preset instead.

A run request expires after 24 hours. An expired request cannot be decided.

## Decisions

The owner decided that the single-user preset is the default, so a project with no run
policy is run by one person. This is decision d1, and it applies to criterion a1.

The owner decided that each project chooses its run policy, and that there is no single
answer for who may start runs. Decision d2 applies to criteria a1 and a4.

The owner decided that under the team preset, an approver other than the requester decides
each request. Decision d3 applies to criterion a2.

The reviewer decided that automatic and terminal are refused as run levels, because a run
is started by a person and not by an evaluator, and a terminal confirmation is not offered
for site runs. Decision d4 applies to criterion a3.

The owner decided the three presets, which are defined in the table below. This is decision
d5. It applies to rule i1.

| Preset | start | approval | level | quota_required |
|---|---|---|---|---|
| single-user (default) | owner | none | confirm | false |
| team | contributor | approver | confirm | false |
| open | contributor | none | confirm | false |

All three presets set the level to confirm and leave quota checking off.

## Acceptance

- A project with no run policy behaves as single-user. The test
  `tests/test_gate_policy_runs.py::test_default_is_single_user` shows it.
- Under team, a request is decided only by an approver other than its requester. The test
  `tests/test_gate_policy_runs.py::test_requester_cannot_approve_own_request` shows it.
- A run level of automatic is refused with a reason. Check `c1` must pass.
- Loosening a run field at confirm is refused. Check `c1` must pass.

## Checks

These must pass before you report:

- `.venv/bin/python -m pytest -q tests/test_gate_policy_runs.py`
- `.venv/bin/ruff check src tests`

## Open question

Should contributors be able to cancel another person's request? The owner has not decided.
Do not add that behaviour. List it in the report.

## Background

Runs start agents that edit repositories, so the start role is the main control. Approval
is the second control. A request waits in the store until an approver decides it, and a
request that is not decided within 24 hours expires. The store is private and locked, and
writes are atomic. A requester can cancel their own request while it is still pending.

The policy reader must treat a missing `runs` object as the single-user default, so that
policies written before this change still load. The journal line keeps its previous hash
when the new object is absent, because the object is written only when a field differs
from its default.

Keep the bridge simple. It reads the policy, then either starts the run or creates a
request. It should not decide who the approver is. The approver is whoever is not the
requester and holds the approver role.

## Reporting

List the files you changed, the check output with the last lines, and every choice you
made where this brief was silent. Do not refactor the console routes. Route changes are a
separate brief.
