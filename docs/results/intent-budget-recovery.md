# Intent budget recovery

`LocalAssignmentOwner.reconcile(assignment_id, owner_lookup=...)` is the
explicit integration point for host-owned durable readback. The host callback
receives the assignment id and returns a trusted receipt dictionary or `None`.
The receipt must bind `assignment_id`, `task_id`, `principal`, and
`policy_revision`, prove `read_only: true`, and include a finite non-negative
`actual_spend` no larger than the persisted reservation. Only then does
reconciliation mark the entry completed and replace its budget hold with
validated actual spend. Revoked assignments retain their revoked status; only
the budget is settled, and no result content is restored.

Absence, callback errors, uncertain data, and binding failures leave reserved,
unknown, or revoked entries charged at their full reservation. There is no
automatic dispatch or replay. `recover()` is durable readback and now includes
`budget_amount` and `budget_state` alongside the receipt. The host is
responsible for the trustworthiness and durability of its lookup source.

This is a local opt-in API change only; it does not activate production
dispatch.
