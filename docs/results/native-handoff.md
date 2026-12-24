# U4/N2 · Connected client handoff · 24 December 2026

**Client process replacement exercised on loopback. U4 remains blocked.** This extends the
[single-owner fencing drill](native-fencing.md) with separate spawned desktop,
terminal and owner processes. The test checked four distinct PIDs including
the coordinator. All decisions used the existing `native_fencing._owner` and
`decide_gate` against the disposable Atlas project. No public API changed.

## What ran

The owner listens on `127.0.0.1` at an OS-assigned port for the duration of
the fixture. Each client receives only its own random key at spawn and answers
a fresh HMAC-SHA256 challenge over the nonce and client name. The owner binds
the authenticated identity to that socket. TCP carries bounded JSON lines for
review, confirmation and lookup. Private coordinator pipes drive the clients
and give the owner handoff, rollback and fault instructions.

| Exercise | Observation |
| --- | --- |
| Identity | Before desktop connected, a process claiming desktop with the terminal key failed authentication. The real desktop then connected and reviewed. Client requests for switch, rollback and reply suppression were denied. |
| Handoff | The owner paused desktop reads. Desktop completed `sendall` before the owner switched to terminal. The delayed confirmation was fenced on delivery and again after returning authority to desktop. Terminal could not use desktop's request. |
| Same generation | After another switch to terminal, both clients reviewed the same gate. Desktop was fenced; a changed identity failed binding. Journal bytes matched baseline until terminal confirmed. One cursor increment, one terminal decision and zero attempts followed. |
| Dropped reply | After desktop confirmation returned committed, the owner closed the socket without replying and disarmed the writer. Desktop observed EOF and reauthenticated. Exact lookup returned the journal record ID; foreign and changed requests failed. A deliberate stale confirmation was fenced. One desktop decision, one cursor increment and zero attempts were observed. |
| Rollback | Terminal received a new generation and reviewed the second gate. Rollback fenced that pending request. After restarting all three processes with fresh keys, both writer selections and confirmations of fresh reviews failed. The pending review remained unsubmitted and the receipt matched. Journal bytes stayed unchanged through recovery. |

## Independent recovery

In a separate run, the desktop process obtained its own review and saved the
exact request before sending confirmation. The owner suppressed the committed
reply. Desktop exited on EOF. The coordinator received only command names and
the disconnect indication. After switching authority to terminal, a new desktop
PID authenticated, loaded its checkpoint and sent **only `lookup`**. The
operation ID mapped to the sole desktop decision, with one cursor increment
and zero attempts. After rollback and owner replacement with fresh keys,
another desktop process recovered the same receipt. Journal bytes matched the
post-drop baseline throughout recovery.

`native_handoff._run` reserves one checkpoint per client in the temporary
fixture, outside the workspace and owner database. It syncs a mode-0600 file,
publishes it with a non-overwriting hard link and syncs the directory before
confirmation. No authentication key is stored. Even a successful lookup leaves
the checkpoint in place until fixture cleanup. A separate pre-send interruption
test observed `unsubmitted` and refused a second submission.

The client checks the fixture, issuer, client, project, gate, intent and both
registry revisions. Missing, truncated, foreign and wrong-gate checkpoints,
revocation and regrant stopped recovery before lookup. The owner rejected a
modified detail by exact request binding. Archiving and restoring the project
during lookup suppressed the result and blocked subsequent recovery. Writer
generation changes allow historical lookup and confer no write permission.

## Deterministic partition and revocation

Two keyless loopback relays passed the challenge and response between the
existing owner and independently authenticated clients (six distinct PIDs
including the coordinator). Each relay acknowledged arming, consumed a full
frame and acknowledged isolation. Both sockets stayed open until explicit
healing. No sleep, timeout or disconnect detection triggered the handoff.

1. Desktop sent a confirmation. Its relay discarded the request before owner
   delivery. While desktop was isolated, its fixture grant was revoked. The
   owner refused desktop selection and switched to terminal. Journal bytes
   still matched baseline after terminal reviewed the same gate.
2. Terminal confirmed. Its relay discarded the complete owner reply. With
   both clients isolated, the journal already showed exactly one cursor step,
   one terminal rejection bound to its operation ID and zero attempts.
3. Healing closed the old sessions and forced fresh challenges. Desktop
   reauthenticated while revoked; review, lookup and confirmation were denied.
   After regrant and reselection, owner lookup reported `unsubmitted` for the
   lost request. Its old confirmation was fenced. Desktop could not retrieve
   terminal's receipt.
4. Terminal recovered the exact committed record by lookup after reconnect.
   Explicit stale confirmation probes were fenced, including a desktop review
   of a still-pending second gate after switching away and back. Journal bytes
   stayed identical to the post-commit snapshot. Recovery never automatically
   resends a confirmation.

## Limits

This is a trusted Linux host fixture. The challenge authenticates clients only;
there is no TLS, server authentication, production identity provider or hostile
peer testing. The serialized owner assumes one outstanding request per client.
The relays simulate application-frame loss and isolation on loopback. No
multi-host partition, crash during append, power failure or real GUI ran here.
The replacement client reads local registry metadata and assumes trusted
storage. Revision checks bracket the RPC; they do not lock both registries
across the network call. The original reconnect exercise still retains its
request in the coordinator.

The advisory lock and generation cover cooperating drill owners only. Direct
store writers remain outside this scheme. Rollback persists a local decision
write prohibition in the same build; review and reconciliation can still write
SQLite metadata. Zero attempts describes the journal alone. Production writer
retirement, packaged rollback and host qualification remain open. External
qualification still requires independent hosts with authenticated transport,
real identity revocation propagation, sustained network outages and recovery,
and adapter-side dispatch observation. No live dispatcher was attached here.

## Reproduce from `ozagia/`

```sh
.venv/bin/python -m pytest -q tests/test_native_handoff*.py tests/test_native_fencing.py --tb=short
.venv/bin/ruff check src/ozagia/native_handoff*.py tests/test_native_handoff*.py scripts/native_handoff.py
```

Thirteen tests passed including six existing fencing tests. Ruff passed.
