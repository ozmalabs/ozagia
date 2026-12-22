# Intent bridge durable concurrency

`IntentBridge` now takes a nonblocking OS file lock adjacent to the durable
state file for the complete read/reconcile/commit/persist operation. It reloads
the durable state after taking the lock, so stale bridge instances cannot
dispatch based on constructor-time state. Lock failures fail closed; reconciliation
is covered by the same lock and cannot overlap a live writer.

Focused multiprocessing tests exercise competing processes, committed-state
restart/reload, and lock contention; the existing recovery tests exercise an
exception after the `unknown` marker is persisted and reconciliation after
restart.

Limitations: locking is advisory and depends on filesystem support/semantics;
network filesystems may not provide reliable cross-host exclusion. This does
not make the owner-side operation atomic with state persistence. If a process
dies after the owner effect but before receipt persistence, owner reconciliation
must still reliably find that effect using the operation ID. Lock acquisition
is intentionally nonblocking, so callers may retry after contention.
