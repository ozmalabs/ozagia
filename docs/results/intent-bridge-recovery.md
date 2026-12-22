# Intent bridge durable recovery

The opt-in `state_path` mode records an operation binding and its dispatch state
atomically. A process restart that observes an `unknown` state will not dispatch
again until an explicit `reconcile(operation_id)` callback returns either the
owner's matching receipt or `None` as owner evidence of absence. Receipts are
identity checked before being accepted and persisted. Without a state path the
legacy in-memory pilot behavior is unchanged.

This remains a harness primitive: no production route or default owner was
added. Callers must provide an authoritative reconciliation callback; `None`
must mean a real owner-side absence check, not a timeout or unavailable query.
The file is a local single-host journal and does not provide cross-host locking,
directory fsync guarantees, or a distributed transaction with the owner. Owner
idempotency remains necessary for the crash window between owner commit and
receipt persistence.
