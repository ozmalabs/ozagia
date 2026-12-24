# U4/N2 · Single-owner decision fencing · 24 December 2026

**Six local fencing tests passed. U4 remains blocked.** This extends the
[console recovery drill](native-recovery-drill.md) with an isolated owner and
two private client connections. No production route, switch, store change or
worker was added.

## What ran

The test process opened separate duplex pipes for desktop and terminal clients
and a third control pipe to a spawned Python owner. Client requests carry JSON;
the receiving endpoint determines identity. Only the control pipe can switch
writers or roll back. The fixture creates a temporary registered Atlas project,
two linked intents with optional gates and two project approver grants. Its only
decision is a fixed rejection through `decide_gate`.

An advisory file lock excludes a second cooperating owner. The owner serializes
commands, increments a SQLite generation at startup and handoff, and starts
disarmed. A review binds the full request to one principal, generation, registry
revision, gate record, intent revision, snapshot cursor and 60-second monotonic
deadline. Registry changes expire the writer conservatively across the project.
Confirmation holds the access registry lock through append. It checks authority
before `decide_gate` and again in the journal precondition because duplicate
resolution can skip that callback.

| Exercise | Observed |
| --- | --- |
| Partition and handoff | Paused reads from desktop, queued its confirmation, switched to terminal, then resumed delivery. The delayed request was fenced, including after switching back. A second owner failed to acquire the lock. |
| Competing confirmations | Both clients sent same-generation confirmations before waiting for replies. Only desktop committed. Cursor advanced once; one matching actor and key, zero attempts. Terminal subsequently committed on the other gate after handoff. Changed fields, cross-client receipt lookup and client-requested handoff failed. |
| Revocation and expiry | Revocation before delivery denied confirmation and lookup; restart preserved denial. Regrant required a new writer generation and fresh review. Advancing the review clock denied an expired confirmation. While paused inside the journal precondition, a competing nonblocking registry lock failed. Revocation after commit denied lookup. |
| Lost response | The owner persisted `submitted`, then exited immediately before `record_decision` (71) or after its real return (72). Both clients lost the owner. Journal deltas were zero and one respectively, with zero attempts. |
| Restart and rollback | A new owner rejected old confirmations even after reselecting the original writer. Rollback disarmed both clients before lookup. Exact lookup reported `absent` or the journal's committed record ID; changed detail and foreign identity failed. A further restart preserved lookup, distinguished an unsubmitted review and refused writer selection and fresh confirmations. Journal bytes stayed identical throughout recovery. |

SQLite stores the canonical request and phase under the temporary outcomes
directory. Lookup reads the journal by operation ID and checks actor, intent,
gate, current gate status, revision, decision and detail before acknowledging a
commit. Lookup never replays an append. `absent` describes the observed journal
after exclusive owner restart; it grants no retry authority. Read-only rollback
still permits local review and reconciliation metadata writes.

## Remaining limits

- Two client connections share one test process. Pausing delivery models one
  direction of a partition. No separate machines, network failure, real GUI,
  OIDC session or production assurance challenge ran here. The deadline covers
  drill review freshness only. Clients retained requests across owner failure;
  client crash recovery remains untested.
- The lock coordinates this harness only. Existing direct store callers and
  other interfaces do not honor its generation. Production writer retirement,
  distributed fencing and atomic coordination with project registration changes
  remain open. The lock probe establishes exclusion at the precondition; it
  does not measure fairness or cancellation of an append already admitted.
- SQLite and the journal are separate commits. No torn append, power loss,
  missing or restored database, divergent storage, superseded receipt or binary
  downgrade was exercised. Rollback persists a local write prohibition in the
  same build. No external dispatch monitor ran; zero attempts is journal evidence.
- P2/A4 integration, supported host traces, accessibility and packaged rollback
  still require independent qualification.

## Reproduce from `ozagia/`

Linux development environment with cached Cargo dependencies:

```sh
OZAGIA_DRILL_RUST=1 .venv/bin/python -m pytest -q tests/test_native_fencing.py tests/test_native_recovery_drill.py tests/test_native_projects_decisions.py tests/test_intent_u4.py --tb=short
.venv/bin/ruff check src/ozagia/native_fencing.py tests/test_native_fencing.py
```

27 passed including the existing opt-in Rust comparison. Ruff passed.
