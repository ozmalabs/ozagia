# Native decision review across OIDC session changes

Run from the repository root with the web project's Playwright package and
Chromium already installed:

```sh
OZAGIA_NATIVE_OIDC_BROWSER=1 .venv/bin/python -m pytest -q tests/test_native_oidc.py tests/test_native_decision_owner.py
```

Result: 24 passed, 1 skipped (existing Qt display test). All four new cases
passed. Without the flag, the two HTTP fixture cases run and the two Chromium
cases skip. Ruff passed for the new file.

Two isolated Chromium contexts sign in separately as the same approver through
the loopback web fixture's identity provider. Each supplies its own console
session to a native `DecisionOwner` and workspace. Both review the same pending
gate and binding before the test changes authority. Chromium handles login,
session checks and logout; the test drives review and confirmation through the
native workspace controller. The console and outcome journal use a temporary
project.

- **Logout:** the first browser posts to `/auth/logout`. Its old cookie gets
  HTTP 401. Its pending confirmation fails, while the second session can still
  confirm its existing review.
- **Downgrade:** the local operator changes the approver to viewer in the access
  registry. Both sessions see viewer. The first confirmation fails. Restoring
  approver access before the second confirmation still leaves that review
  stale. A new owner and fresh review using the second session succeed.

Each refusal leaves the journal byte-identical, creates no reservation and
invalidates the confirmation action. Each scenario ends with one audited 201
for the reviewed binding, one rejection by the expected principal, no work
attempts and a verified receipt only for the successful owner.

Scope: console session logout and local access changes. The drill does not
exercise provider-initiated back-channel logout or a remote identity service.
