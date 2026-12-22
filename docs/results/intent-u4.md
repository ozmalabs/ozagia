# U4 · Independent qualification, packaging and rollback

**Disposition: BLOCKED — no release or writer enablement.** This is qualification
evidence only; no production code, route, generated asset, SDK pin, lockfile,
deployment setting, or persistent project state was changed.

## Evidence reviewed

- U3 (`intent-u3.md`) reports local host-presentation pilots, but explicitly
  says no production integration, no shared cross-language application trace,
   and no end-to-end project decision trace parity. The U3 retry passed static
   rendering on Rust 1.89. Browser behavior remains unverified.
- P2 (`intent-p2.md`) exercises canonical work changes, but expressly leaves
  caller authorization, generic review, and browser confirmation/reconciliation
  outside its contract. It says not to enable a UI writer pending owner checks.
- A4 (`intent-a4.md`) qualifies only a narrow settings-owner transaction; it
  does not demonstrate the full A4 execution/bridge gate or durable restart
  journal. No evidence closes these boundaries.

## Checks added and run

`tests/test_intent_u4.py` checks fail-closed interpretation of the upstream
reports, imports for the Python console/intent packaging surface, stale and
non-confirmation events, revocation during rollback, and rejection of a
mismatched owner receipt. Tests create no persistent state and do not call a
production route.

```text
./.venv/bin/python -m pytest -q tests/test_intent_u4.py — 8 passed
./.venv/bin/ruff check tests/test_intent_u4.py — passed
```

## Packaging / rollback assessment

Follow-up: `uv build --wheel --offline` and installation of the wheel into a
fresh Python 3.13 environment passed. From outside the checkout, `python -I`
imported the console, intent views, preview, assignment, bridge, settings and
project modules. The bundled console index was present and a preview with no
catalog returned blocked with zero calls. This smoke check predates U5 and
does not exercise the served assets. There is no U4-owned packaged cross-host journey
or production switch to exercise. `IntentBridge.revoke()` disarms its local
instance, but cannot retire another surface's writer, reconcile an unresolved
owner operation, restore a fresh authorized snapshot, or prove rollback across
process restart. Therefore this is not a successful release rollback drill.

## U5 handoff

Before release qualification can pass: provide a real shared U1 application/owner trace across supported
hosts; close P2 authorization and A4 scope/restart gaps; test clean-install
artifacts and packaged console assets; and drill rollback with unknown/lost
replies, writer retirement, reconciliation, and preserved restrictions. Keep
the server-controlled switch off until those prerequisites and U4's complete
accessibility/trace/rollback evidence pass. U5 must not interpret these pilot
passes as upstream gate closure.
