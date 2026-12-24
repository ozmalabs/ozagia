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

## Restart drill

Before the POST, the owner exclusively creates `native-decision-owner.v1`
beside the registered outcome journal, then syncs the file and directory.
This consumes **one submission per disposable outcome store**, including
across competing owners, other principals and process restarts. The marker
stays in place even after verification. A crash before the POST may therefore
leave an unknown outcome indefinitely. Never delete the marker to retry.

After losing the host, reopen the same registration and registry and sign in
again with the original issuer and subject. In the fixture, use `sign_in`
directly: `_signed` grants access again and changes the registry revision.

```python
cookies, _, _ = host.sign_in(site, idp)
recovered = DecisionOwner(site, 'proj', cookies[host.console.SESSION_COOKIE])
receipt = recovered.readback()  # exact record ID or None
view = recovered().view()      # Check journal again is the only recovery action
```

The mode-0600 marker contains a schema, operation key, assurance policy
version and SHA-256 digest. The digest binds the request (including assurance
binding), gate record, registration paths, registry path and revision, exact
OIDC identity and journal actor. Session cookies, CSRF values and review text
stay out of the marker. Recovery reconstructs the request from the keyed
decision and current gate and instructions. It checks the live session and
approver access again before returning the receipt. A different principal,
any registry revision change, stale binding, or malformed or unsafe marker
prevents verification. Missing access can also prevent owner construction.

Use trusted local POSIX state with exclusive creation and directory sync.
The digest detects mismatches; it cannot protect against a local writer
forging, removing or rolling back the marker. Missing state is indistinguishable
from a new drill. This provides neither distributed fencing nor atomic
revocation through append. Keep this integration confined to disposable state.

## Verification

```sh
OZAGIA_NATIVE_TEST=1 xvfb-run -a .venv/bin/python -m pytest -q -rs tests/test_native_decision_owner.py tests/test_native_projects_decisions.py tests/test_native_workspace.py tests/test_console_oidc.py
OZAGIA_LIVE_LSP=1 .venv/bin/python -m pytest -q tests/test_native_workspace.py -k pyright
.venv/bin/ruff check src/ozagia/native_decision_owner.py tests/test_native_decision_owner.py
```

144 passed in the Qt and OIDC run. The skipped live Pyright test passed
separately. Ruff passed.

The process test exits a spawned console and host immediately before sending
or after the console commits, then uses another console and fresh sign-in on
the same state. Recovery forbids POSTs and checks journal bytes. Other tests
cover Qt keyboard activation, stale review, policy change, revocation and
regrant, expired reauthentication, disarm, competing operators and owners,
unsafe markers, sync failure, revision changes and temporary outages.
