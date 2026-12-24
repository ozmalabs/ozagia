# Needs you: authenticated console decision drill

On 2026-12-24 the Qt host drove a disposable OIDC console through Needs you,
gate selection, review and explicit rejection. The console wrote one decision
as the signed-in approver. The native controller verified it in the project
journal. The test identity provider is fake; the console server, session,
access registry, assurance, HTTP requests, audit and journal are real.

## Trusted embedding API

Use the running loopback `site` and `idp` fixtures from `test_console_oidc`
in a disposable test. Keep session material in the trusted process.

```python
import test_console_oidc as host
from ozagia.native_decision_owner import DecisionOwner
from ozagia.native_navigation import Workspace

host._gate(site)
cookies = host._signed(site, idp)
owner = DecisionOwner(site, 'proj', cookies[host.console.SESSION_COOKIE])
shell = Workspace({}, 'Disposable OIDC', factories={'decisions': owner}, demo=True)
try:
    for label in ('Needs you', 'goal · gate-review', 'Review rejection', 'Confirm rejection'):
        row, = [r for r in shell.current['rows'] if r['label'] == label]
        shell.open(row['id'])
    assert owner.readback()
finally:
    owner.disarm()
```

`demo=True` labels temporary data in Qt. The trusted factory supplies the
capability. No public flag, new route, session import UI or local workspace
writer was added. Public local inspection still uses its registration guard.

## Boundaries and recovery

- A review lasts at most 60 seconds. Selection, review and confirmation
  recheck session, grant revision, project link, gate, revision, journal
  cursor and the console's assurance binding. Only confirmation or an already
  satisfied digest-specific reauthentication is accepted. Other assurance
  levels and oversized summaries fail closed. Only rejection is supported.
- Cancel, Back and re-entry drop the review. A confirmation consumes the
  owner before sending `POST /api/decision/record` with Origin and CSRF.
  Disarm is irreversible for this instance and waits for in-flight submission.
  It cannot undo a committed decision.
- `readback()` returns a verified record ID or `None`. It checks access again,
  looks up the operation key and compares actor, gate and decision references,
  intent, revision, decision and detail. A missing or mismatched record, lost
  authorization or unavailable journal leaves the result unknown. Check
  journal again only reads. No retry occurs, even after reopening the view.
- The operation key is held in memory. This drill does not establish durable
  recovery across host restart, distributed fencing, or atomic revocation
  through append. The console retains its own authorization and concurrency
  semantics. Keep this integration confined to disposable state.

## Verification

```sh
OZAGIA_NATIVE_TEST=1 xvfb-run -a .venv/bin/python -m pytest -q tests/test_native_decision_owner.py tests/test_native_projects_decisions.py tests/test_native_workspace.py
.venv/bin/ruff check src/ozagia/native_decision_owner.py tests/test_native_decision_owner.py
```

46 passed; the separate live Pyright test was skipped. Ruff passed. Coverage
includes Qt keyboard activation, stale review, policy change, revocation and
regrant, expired reauthentication, disarm, competing operator, dropped reply
before and after append, and delayed readback after a temporary outage.
