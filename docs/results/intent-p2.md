# P2 · Reviewed human work changes and shared-view consistency

**Scope:** focused core operation over the existing canonical `OutcomeStore` journal, using disposable `tmp_path` projects. No deployment, HTTP route, UI, SDK, model call, worker dispatch, project registration change, or commit.

## Delivered

`core.project_work_changes.change_project_work` appends human-only project work events for person assignment, priority, blocker reason, and evidence reference. Each event carries its work ID and revision hash. `OutcomeStore.append_event` checks that hash against the current intent revision inside its locked journal transaction, and each write supplies an idempotency key. `project_work_history` and `project_backlog` fold the same canonical journal events; the backlog exposes the latest assignee, priority and blocker, plus attached evidence references, only for current-revision work. No board-specific state is created.

This is a core owner operation, not a new authorization boundary. As with existing project workspace APIs, the caller must first resolve an authorized project registration and authorize the actor as a project contributor. The function does not derive identities, verify that a `person_ref` names a project member, or invent a grant. The `actor` argument records caller identity but is not itself proof of authority. Callers must keep the project root and actor behind the existing owner check.

P1 backlog projection remains read-only and retains the same canonical work ID, intent ID and revision hash in both tested grouping projections. Tests read each human field back from both event history and the backlog. A subsequent intent revision makes prior work/events ineligible: old-revision work is excluded by the existing projection, and old-revision human event payloads are ignored by the backlog fold and current history read.

**Concurrent same-intent fencing:** yes, for these event writes against intent revisions. The initial convenience precheck is not relied on for atomicity: the decisive expected-revision check runs inside `OutcomeStore._execute` while the journal lock is held. If another operation revises the intent before this append commits, the append fails stale with no project-work event. Two changes pinned to the same still-current revision may both commit sequentially; this is append-only history, not compare-and-swap on a per-field value, so last journal event wins for scalar projection fields. Idempotency prevents duplicate effects for the same request key. This does not make an arbitrary caller-provided actor/root authorized; owner checks remain required.

## Explicitly unsupported

- Generic human review completion remains unsupported: effect approval decisions are not task review.
- Work lifecycle completion is not provided by these operations and must not be treated as a board status transition.
- Human assignee membership authorization and cross-principal filtering need an existing project owner contract; this module does not create either.
- Evidence attachment records a reference as a project-work event; it does not replace `record_evidence`, validate evidence content, or claim verification.
- Browser confirmation/operation reconciliation remains gated by U2's documented assurance and durable operation-status gaps.

These gaps mean the full P0 acceptance sequence is not complete. In particular, do not enable a UI writer until the existing project owner invokes these operations after fresh principal, project, work, revision and contributor checks and the relevant host confirmation/recovery gate is satisfied.

## Verification

- `./.venv/bin/python -m pytest -q tests/test_intent_p2.py tests/test_intent_p1.py` — **6 passed**.
- `./.venv/bin/ruff check src/ozagia/core/project_work_changes.py src/ozagia/core/project_backlog.py tests/test_intent_p2.py tests/test_intent_p1.py` — passed.
- Tests cover all four supported event types, event-history/backlog readback, stable work identity across backlog groupings, old-revision exclusion, no duplicate work, stale revision rejection, wrong-work rejection, no-write-on-rejection and refusal to invent generic review.
