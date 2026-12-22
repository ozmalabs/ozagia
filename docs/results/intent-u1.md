# U1 versioned project-decision intent

Implemented `ozagia.interface_intent.project_decision.v1` in
`src/ozagia/core/interface_intent.py`, with a reusable pure validator and host
admission check. The fixture binds the `project.decision.record` task to a
stable gate target and revision, declares owner-relevant control guards, and
requires scope, target, decision and consequences in accessible context.

Admission checks reject malformed schema/task/identity/revision, missing or
unknown guards, incomplete context, unstable host identity, inaccessible
required context, and hosts that cannot demonstrate visible controls and a
keyboard path. An operation whose state is unknown is explicitly refused as
read-only. Positive and negative examples are in `tests/test_intent_u1.py`.

## API

- `validate_intent(intent) -> tuple[str, ...]`: stable error codes; empty means
  the versioned document is structurally valid.
- `admit_host(intent, host) -> Admission`: returns `admitted`, `reasons`, and
  always-false `writable`. Admission means presentable only, not authorized to
  commit a project decision.

## U2 handoff and limitations

U2 can consume this contract to test the isolated bridge, but must still bind
the live principal, instance, exact gate/revision, normalized decision and
idempotency identity at the owner. The U0 owner has no demonstrated dedicated
status/reconciliation API for ambiguous outcomes; until that exists, unknown
operations stay read-only and retries must not change arguments or key. A
generic browser confirmation is not equivalent to terminal phrase or signed
OIDC assurance. These fixture checks do not establish real accessibility,
authorization, SDK conformance, cross-host parity, or owner receipts, and they
do not enable a production writer.

## Test

Run `.venv/bin/python -m pytest -q tests/test_intent_u1.py` from `ozagia`:
5 passed. `.venv/bin/ruff check src/ozagia/core/interface_intent.py
tests/test_intent_u1.py`: passed.
