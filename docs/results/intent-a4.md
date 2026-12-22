# A4 settings transaction result

**Status: partial settings-owner slice; no production activation.**

Implemented `core.intent_settings` as a narrow adapter over the real
`core.settings` registry and repository transaction owner. Proposals are typed
by the existing registry and carry exact preimage/proposal SHA-256 digests and
the reviewable unified diff. The review step verifies the exact diff, base
revision, and a fresh preview. Apply uses `set_values_if_digest`, which checks
both the preimage and rendered proposal under the settings owner's cooperative
lock. Readback uses `settings.get`. Rollback uses the owner's conditional,
atomic byte restoration and refuses to overwrite a later revision.

All tests use temporary repository config/state. Verified cases: unreviewed
apply refused; preserved unrelated comment; reviewed apply and effective
readback; exact rollback; stale review refused; rollback after a later edit
refused. Focused command:

```text
./.venv/bin/python -m pytest -q tests/test_intent_a4.py tests/test_intent_a1.py tests/test_intent_a3.py
13 passed
./.venv/bin/ruff check src/ozagia/core/intent_settings.py tests/test_intent_a4.py
All checks passed
```

## Coverage boundary / U4 handoff

This does **not** demonstrate the full A4/A3+U2 gate. No sandboxed code edit,
independent review, approvals for edits, tool execution, mesh delegation,
concurrent worker budget, restart-durable settings transaction journal, or
live-owner bridge parity was attempted. No live dispatch, remote fallback,
fabricated authority, or production activation occurred. Existing settings
owner locking is cooperative; its own contract explicitly cannot fence an
uncooperative external process in the final check-to-replace window. The
settings conditional primitive currently supports repository scope only; user
scope needs an equivalent owner contract before applying this path there.

U4 should independently qualify the real U2 bridge and trace, packaging,
rollback/recovery, accessible review binding and all supported scopes before
calling this a released settings journey. Keep the production switch off.
