# N2/N8 · Local decision recovery drill · 24 December 2026

**Local checks passed. U4 and release qualification remain open.** The drill uses disposable state and the existing console test provider. No production configuration, writer or route changed.

## Owner race and recovery

Two independently spawned Python consoles on separate loopback ports shared one project journal. Each had its own OIDC client, session and CSRF state. Two approvers reviewed the same optional gate and submitted rejections with distinct keys. A process barrier delayed both calls immediately before the real `OutcomeStore.record_decision`. The winning console exited with code 73 when about to send HTTP 201, before writing the status line.

| Check | Observed result |
|---|---|
| Concurrent POSTs | One disconnected client, one HTTP 409 `project_decision_conflict`. Cursor advanced once. One decision matched the disconnected client's actor, key, intent, gate, revision hash, decision and detail. No attempts. |
| Stop remaining console and restart | Old session returned 401. After fresh sign-in, exact replay returned 201 with `duplicate=true` and the original record ID. Changed detail returned 409. Journal bytes stayed identical. |
| Retire approver on another pending gate | Revoked after preview. The delayed POST was denied both in the existing session and after process restart and fresh sign-in. |
| Roll back to read-only console | The other approver retained a grant and obtained a fresh preview. POST returned 403. The second gate remained pending, with identical journal bytes since its creation and no attempts. |

This extends [the single-server tests](native-projects.md). Recovery used authenticated exact replay after owner-side inspection. There is no separate remote receipt lookup in this drill. Retirement covers process shutdown and approver revocation; rollback starts the existing console with writes disabled. Neither proves durable fencing of an old host with valid credentials, revocation racing an in-flight append, or a binary downgrade. The crash occurred after commit. No separate machines, network filesystem, mid-append failure or external dispatch monitor were involved. No worker ran.

## Rust presentation comparison

The opt-in test reads the real `decision_queue` row from a registered temporary project and checks its pending revision against the owner snapshot. A test adapter puts that gate ID and revision into the existing U1 contract. Guards, context roles, phases, outcomes and capability cases come from the fixture. Cargo runs the locked offline Rust `intent-host` against this document. Its Ratatui test backend and Python `project_intent_views` agreed on all shared structured fields for ordinary presentation and unknown operation state. The former admitted presentation; the latter refused it. Both stayed read-only. Rendered target, revision, admission and read-only text matched; journal bytes were unchanged.

Rust omits Python's `context` field. This comparison excludes that field and checks rendered text separately. It does not cover direct queue ingestion, full accessible context, live terminal input, native Qt interaction or independent Rust authorization.

## Reproduce from `ozagia/`

Requires the development environment and cached Cargo dependencies. Without the opt-in variable pytest skips the Rust check.

```sh
OZAGIA_DRILL_RUST=1 .venv/bin/python -m pytest -q tests/test_native_recovery_drill.py tests/test_native_projects_decisions.py tests/test_intent_u4.py --tb=short
.venv/bin/ruff check tests/test_native_recovery_drill.py
```

Result: 21 passed, including both new tests. Ruff passed.
