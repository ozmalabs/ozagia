# Shared intent budget reservations

`LocalAssignmentOwner.assign` now records durable per-principal, per-policy-revision
reservations in SQLite. Mandatory effective budget caps are enforced under an
`IMMEDIATE` transaction, so concurrent owners cannot reserve beyond the shared
aggregate. The deployment's declared maximum cost must be finite, nonnegative,
and no greater than the caller's `max_cost` upper bound.

Reservations in reserved, unknown, and completed states count against the cap.
Unknown outcomes remain charged across restart: this deliberately favors
under-utilization over duplicate spend. A successful explicit revoke releases
no budget allocation: a revocation may race an in-flight effect, so the
reservation remains charged. Late driver success cannot overwrite the revoked
state or issue a success receipt. Decimal strings are summed with `Decimal`
for exact aggregate comparisons at fractional boundaries. This module remains an assignment owner and
does not implement production dispatch.

Interface remains `assign(...) -> AssignmentResult`. With no mandatory budget
cap, calls retain prior unbudgeted accounting behavior while validating the
caller upper bound against the selected deployment cost.
